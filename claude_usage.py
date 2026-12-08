"""claude_usage.py - Claude-Verbrauch (Abo-Limits) fuer Uhr und Widget.

Quelle ist die offizielle Statuszeile von Claude Code: Claude Code gibt einem Statuszeilen-Skript nach jeder Antwort
"rate_limits" mit (5-Stunden-Fenster und Woche, je Prozent + Reset-Zeit). Dieses Skript ist so ein Statuszeilen-Skript:
es legt die Werte in cache/claude_usage.json ab und gibt eine kurze Zeile fuer die Statuszeile aus.
Kein Login-Token, keine inoffizielle Schnittstelle, kein Netzwerkzugriff.

  py claude_usage.py --install     in ~/.claude/settings.json als Statuszeile eintragen (alte Statuszeile wird weitergereicht)
  py claude_usage.py --uninstall   wieder austragen, alte Statuszeile zurueck
  py claude_usage.py --status      zeigt, was zuletzt angekommen ist
  (ohne Schalter)                  Statuszeilen-Modus: JSON von Claude Code auf stdin
"""
import json
import os
import shutil
import subprocess
import sys
import time

try:
    from sc_paths import DATA_DIR
except Exception:
    DATA_DIR = os.path.dirname(os.path.abspath(__file__))

try:
    from i18n import tr
except Exception:
    def tr(t):
        return t

USAGE_FILE = os.path.join(DATA_DIR, "cache", "claude_usage.json")
PREV_FILE = os.path.join(DATA_DIR, "cache", "claude_statusline_prev.json")   # vorherige Statuszeile (zum Weiterreichen)
SETTINGS_FILE = os.path.join(os.path.expanduser("~"), ".claude", "settings.json")
MARK = "claude_usage.py"
WINDOWS = ("five_hour", "seven_day")


# ---------------------------------------------------------------- Lesen (Uhr, Widget, Studio)

def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_usage(now=None):
    """Letzter Stand oder None. Ist ein Fenster abgelaufen, steht es bis zur naechsten Nutzung auf 0 % (neues Fenster)."""
    raw = _read_json(USAGE_FILE)
    if not isinstance(raw, dict) or not raw.get("updated"):
        return None
    now = now or time.time()
    out = {"updated": float(raw["updated"]), "age": max(0.0, now - float(raw["updated"]))}
    for key in WINDOWS:
        w = raw.get(key)
        if not isinstance(w, dict) or w.get("pct") is None:
            out[key] = None
            continue
        reset = float(w.get("resets_at") or 0)
        if reset and reset <= now:
            out[key] = {"pct": 0.0, "resets_at": None, "expired": True}
        else:
            out[key] = {"pct": max(0.0, min(100.0, float(w["pct"]))), "resets_at": reset or None, "expired": False}
    if not out["five_hour"] and not out["seven_day"]:
        return None
    return out


def fmt_left(seconds):
    """Restzeit kurz: '2h 14m', '3d 5h', '12m'."""
    if seconds is None:
        return "–"
    s = max(0, int(seconds))
    d, h, m = s // 86400, (s % 86400) // 3600, (s % 3600) // 60
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m:02d}m"
    return f"{m}m"


def fmt_age(seconds):
    s = max(0, int(seconds))
    if s < 90:
        return "gerade eben"
    if s < 3600:
        return f"vor {s // 60} min"
    if s < 86400:
        return f"vor {s // 3600} h"
    return f"vor {s // 86400} Tagen"


def level_color(pct):
    """Gruen bis 50 %, Gold bis 80 %, dann Rot."""
    if pct is None:
        return (120, 120, 130)
    if pct < 50:
        return (90, 200, 120)
    if pct < 80:
        return (226, 178, 84)
    return (235, 80, 70)


# ---------------------------------------------------------------- Statuszeilen-Modus (Claude Code ruft das auf)

def _extract(data):
    rl = (data or {}).get("rate_limits") or {}
    out = {}
    for key in WINDOWS:
        w = rl.get(key) or {}
        if w.get("used_percentage") is not None:
            out[key] = {"pct": float(w["used_percentage"]), "resets_at": float(w.get("resets_at") or 0)}
    return out


def _own_line(data, found):
    parts = []
    model = ((data or {}).get("model") or {}).get("display_name")
    if model:
        parts.append(f"[{model}]")
    names = {"five_hour": "5h", "seven_day": "7d"}
    for key in WINDOWS:
        if key in found:
            parts.append(f"{names[key]}: {found[key]['pct']:.0f}%")
    return " ".join(parts) or "SmartClock"


def _run_prev(stdin_bytes):
    prev = (_read_json(PREV_FILE) or {}).get("statusLine") or {}
    cmd = prev.get("command") if isinstance(prev, dict) else None
    if not cmd:
        return None
    try:
        r = subprocess.run(cmd, input=stdin_bytes, shell=True, capture_output=True, timeout=5)
        return r.stdout.decode("utf-8", "replace").rstrip("\n")
    except Exception:
        return None


def statusline_main():
    stdin_bytes = sys.stdin.buffer.read() if sys.stdin else b""
    try:
        data = json.loads(stdin_bytes.decode("utf-8", "replace") or "{}")
    except Exception:
        data = {}
    found = _extract(data)
    if found:
        old = _read_json(USAGE_FILE) or {}
        rec = {k: old[k] for k in WINDOWS if isinstance(old.get(k), dict)}   # fehlt ein Fenster gerade, altes behalten
        rec.update(found)
        rec["updated"] = time.time()
        try:
            _write_json(USAGE_FILE, rec)
        except Exception:
            pass
    line = _run_prev(stdin_bytes)
    out = line if line else _own_line(data, found)
    try:
        sys.stdout.buffer.write(out.encode("utf-8"))
        sys.stdout.flush()
    except Exception:
        pass


# ---------------------------------------------------------------- Ein-/Austragen in Claude Code

def _python_for_statusline():
    """python.exe statt pythonw.exe - die Statuszeile braucht eine Ausgabe."""
    exe = sys.executable or "python"
    folder, name = os.path.split(exe)
    if name.lower() == "pythonw.exe" and os.path.exists(os.path.join(folder, "python.exe")):
        exe = os.path.join(folder, "python.exe")
    return exe


def statusline_command():
    script = os.path.abspath(__file__)
    q = lambda p: '"' + p.replace("\\", "/") + '"'     # Schraegstriche: klappt in Git Bash und cmd
    return f"{q(_python_for_statusline())} {q(script)}"


def is_installed():
    st = ((_read_json(SETTINGS_FILE) or {}).get("statusLine") or {})
    return isinstance(st, dict) and MARK in str(st.get("command", ""))


def install():
    """Traegt die Statuszeile ein. Rueckgabe: Meldungstext."""
    if getattr(sys, "frozen", False):
        return tr("Nur in der Skript-Fassung verfügbar.")
    settings = _read_json(SETTINGS_FILE) if os.path.exists(SETTINGS_FILE) else {}
    if settings is None:
        return tr("~/.claude/settings.json ist kein gültiges JSON – bitte erst reparieren.")
    os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
    if os.path.exists(SETTINGS_FILE):
        shutil.copy2(SETTINGS_FILE, SETTINGS_FILE + ".bak_smartclock_" + time.strftime("%Y%m%d_%H%M%S"))
    current = settings.get("statusLine")
    if current and MARK not in str((current or {}).get("command", "")):
        _write_json(PREV_FILE, {"statusLine": current})          # eigene Statuszeile bleibt sichtbar (wird weitergereicht)
    settings["statusLine"] = {"type": "command", "command": statusline_command(), "padding": 0}
    _write_json(SETTINGS_FILE, settings)
    return tr("Eingetragen. Ab der nächsten Antwort in Claude Code kommen die Werte an.")


def uninstall():
    settings = _read_json(SETTINGS_FILE)
    if not isinstance(settings, dict) or not is_installed():
        return tr("War nicht eingetragen.")
    shutil.copy2(SETTINGS_FILE, SETTINGS_FILE + ".bak_smartclock_" + time.strftime("%Y%m%d_%H%M%S"))
    prev = (_read_json(PREV_FILE) or {}).get("statusLine")
    if prev:
        settings["statusLine"] = prev
    else:
        settings.pop("statusLine", None)
    _write_json(SETTINGS_FILE, settings)
    try:
        os.remove(PREV_FILE)
    except OSError:
        pass
    return tr("Ausgetragen, alte Statuszeile wiederhergestellt." if prev else "Ausgetragen.")


def status_text():
    lines = [tr("In Claude Code eingetragen:") + " " + tr("ja" if is_installed() else "nein")]
    u = read_usage()
    if not u:
        lines.append(tr("Noch keine Werte. Claude Code öffnen und eine Nachricht schicken."))
        return "\n".join(lines)
    now = time.time()
    for key, name in (("five_hour", "Session (5 h)"), ("seven_day", "Woche")):
        w = u.get(key)
        if w:
            left = fmt_left(w["resets_at"] - now) if w.get("resets_at") else "–"
            lines.append(f"{tr(name)}: {w['pct']:.0f} %  · {tr('Reset in')} {left}")
    lines.append(f"{tr('Stand:')} {tr(fmt_age(u['age']))}")
    return "\n".join(lines)


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--install" in args:
        print(install())
    elif "--uninstall" in args:
        print(uninstall())
    elif "--status" in args:
        print(status_text())
    else:
        statusline_main()
