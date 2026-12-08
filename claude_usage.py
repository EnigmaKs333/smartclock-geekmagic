"""claude_usage.py - Claude-Verbrauch (Abo-Limits) fuer Uhr und Widget.

Quelle ist die offizielle Statuszeile von Claude Code: Claude Code gibt einem Statuszeilen-Skript nach jeder Antwort
"rate_limits" mit (5-Stunden-Fenster und Woche, je Prozent + Reset-Zeit). Dieses Skript ist so ein Statuszeilen-Skript:
es legt die Werte in cache/claude_usage.json ab und gibt eine kurze Zeile fuer die Statuszeile aus.
Kein Login-Token, keine inoffizielle Schnittstelle, kein Netzwerkzugriff.

  py claude_usage.py --install     in ~/.claude/settings.json als Statuszeile eintragen (alte Statuszeile wird weitergereicht)
  py claude_usage.py --uninstall   wieder austragen, alte Statuszeile zurueck
  py claude_usage.py --status      zeigt, was zuletzt angekommen ist
  py claude_usage.py --ping        eine Auto-Abfrage jetzt (Mini-Anfrage an Claude Code, ca. 1.000 Tokens)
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


_RAW = {"mtime": None, "data": None}


def _read_usage_raw():
    """Datei nur neu lesen, wenn sie sich geaendert hat (das Widget fragt bei jedem Bild)."""
    try:
        mtime = os.path.getmtime(USAGE_FILE)
    except OSError:
        return None
    if mtime != _RAW["mtime"]:
        _RAW["mtime"], _RAW["data"] = mtime, _read_json(USAGE_FILE)
    return _RAW["data"]


def read_usage(now=None):
    """Letzter Stand oder None. Ist ein Fenster abgelaufen, steht es bis zur naechsten Nutzung auf 0 % (neues Fenster)."""
    raw = _read_usage_raw()
    if not isinstance(raw, dict) or not raw.get("updated"):
        return None
    now = now or time.time()
    out = {"updated": float(raw["updated"]), "age": max(0.0, now - float(raw["updated"])),
           "history": raw.get("history") or []}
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


LEVELS = ((20, (80, 200, 110)), (40, (170, 210, 70)), (60, (240, 200, 50)), (80, (245, 140, 45)), (101, (235, 70, 60)))


def level_color(pct):
    """Farbe nach Verbrauch in 20-%-Stufen: gruen, gelbgruen, gelb, orange, rot."""
    if pct is None:
        return (120, 120, 130)
    for limit, col in LEVELS:
        if pct < limit:
            return col
    return LEVELS[-1][1]


MODES = ("normal", "alternate", "auto", "pin")


def mode(cu):
    """Rotations-Modus aus der Einstellung: normal | alternate (jede 2. Seite) | auto (nach Verbrauch) | pin (fest).
    Aeltere Einstellung "pin": true gilt als "pin"."""
    m = (cu or {}).get("mode")
    if m in MODES:
        return m
    return "pin" if (cu or {}).get("pin") else "normal"


def level(usage):
    """Hoechster Verbrauch aus Session und Woche in Prozent, None ohne Werte."""
    vals = [w["pct"] for w in ((usage or {}).get(k) for k in WINDOWS) if w and w.get("pct") is not None]
    return max(vals) if vals else None


def _auto_level(cu, usage):
    if not usage or usage["age"] > float((cu or {}).get("max_age_hours", 24)) * 3600:
        return None
    return level(usage)


def pinned(cu, usage=None):
    """Uhr bleibt fest auf der Claude-Seite: Modus "pin", oder "auto" ab auto_pin_pct (Standard 80 %)."""
    m = mode(cu)
    if m == "pin":
        return True
    if m == "auto":
        lv = _auto_level(cu, usage if usage is not None else read_usage())
        return lv is not None and lv >= float(cu.get("auto_pin_pct", 80))
    return False


def interleave(cu, usage=None):
    """Claude-Seite nach jeder anderen Seite: Modus "alternate", oder "auto" ab auto_alt_pct (Standard 60 %)."""
    m = mode(cu)
    if m == "alternate":
        return True
    if m == "auto":
        lv = _auto_level(cu, usage if usage is not None else read_usage())
        return lv is not None and lv >= float(cu.get("auto_alt_pct", 60))
    return False


def cell_color(i, cells):
    """Farbe einer Akku-Zelle nach ihrer Lage (Zelle 1 gruen ... letzte rot) - der Balken zeigt so alle Stufen."""
    return level_color((i + 0.5) * 100.0 / cells)


# ---------------------------------------------------------------- Verlauf und Tempo (aus den offiziellen Prozentwerten)

HISTORY_DAYS = 8
WINDOW_SECONDS = {"five_hour": 5 * 3600, "seven_day": 7 * 86400}
PACE_LOOKBACK = {"five_hour": 3600, "seven_day": 86400}     # Tempo aus der letzten Stunde bzw. dem letzten Tag


def _add_history(rec, found, now):
    hist = [h for h in (rec.get("history") or []) if isinstance(h, list) and len(h) == 3 and h[0] > now - HISTORY_DAYS * 86400]
    point = [round(now), found.get("five_hour", {}).get("pct"), found.get("seven_day", {}).get("pct")]
    if not hist or hist[-1][1:] != point[1:] or now - hist[-1][0] >= 600:
        hist.append(point)
    rec["history"] = hist[-3000:]


def pace(usage, key, now=None):
    """Tempo-Schaetzung fuer ein Fenster: ('ok', None) = reicht bis zum Reset, ('empty', Sekunden) = vorher leer,
    None = zu wenig Verlauf. Nur Werte aus dem laufenden Fenster zaehlen."""
    w = (usage or {}).get(key)
    if not w or not w.get("resets_at"):
        return None
    now = now or time.time()
    start = w["resets_at"] - WINDOW_SECONDS[key]
    idx = 1 if key == "five_hour" else 2
    pts = [(h[0], h[idx]) for h in (usage.get("history") or []) if h[idx] is not None and h[0] >= start
           and h[0] >= now - PACE_LOOKBACK[key]]
    if len(pts) < 2 or pts[-1][0] - pts[0][0] < 600:
        return None
    rate = (pts[-1][1] - pts[0][1]) / float(pts[-1][0] - pts[0][0])      # Prozent pro Sekunde
    if rate <= 0:
        return ("ok", None)
    left = (100.0 - w["pct"]) / rate
    if now + left >= w["resets_at"]:
        return ("ok", None)
    return ("empty", left)


# ---------------------------------------------------------------- Tokens aus den lokalen Claude-Code-Logs (Schaetzung)

TOKENS_CACHE = os.path.join(DATA_DIR, "cache", "claude_tokens.json")
_FILES = {}
_TS = {"at": 0.0, "key": None, "data": {}}           # Ergebnis im Speicher (10 s)           # Pfad -> (groesse, mtime, [(zeit, tokens, schluessel)])


def _project_dirs():
    roots = []
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    if env:
        roots += [p.strip() for p in env.split(",") if p.strip()]
    home = os.path.expanduser("~")
    roots += [os.path.join(home, ".claude"), os.path.join(home, ".config", "claude")]
    return [os.path.join(r, "projects") for r in roots if os.path.isdir(os.path.join(r, "projects"))]


def _parse_ts(value):
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def _scan_file(path):
    out = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"usage"' not in line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            m = d.get("message") if isinstance(d, dict) else None
            u = m.get("usage") if isinstance(m, dict) else None
            ts = _parse_ts(d.get("timestamp")) if u else None
            if not isinstance(u, dict) or ts is None:
                continue
            # Cache-Lesezugriffe nicht mitzaehlen: sie machen die Summe riesig, sagen aber wenig ueber das Limit
            tok = sum(int(u.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens"))
            out.append((ts, tok, f"{m.get('id')}:{d.get('requestId')}"))
    return out


def scan_tokens(since):
    """Tokens aus allen Claude-Code-Logs ab Zeitpunkt 'since' -> Liste (zeit, tokens), doppelte Eintraege entfernt."""
    seen, rows = set(), []
    for root in _project_dirs():
        for folder, _dirs, files in os.walk(root):
            for name in files:
                if not name.endswith(".jsonl"):
                    continue
                path = os.path.join(folder, name)
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                if st.st_mtime < since:
                    continue
                cached = _FILES.get(path)
                if not cached or cached[0] != st.st_size or cached[1] != st.st_mtime:
                    try:
                        cached = (st.st_size, st.st_mtime, _scan_file(path))
                    except OSError:
                        continue
                    _FILES[path] = cached
                for ts, tok, key in cached[2]:
                    if ts >= since and key not in seen:
                        seen.add(key)
                        rows.append((ts, tok))
    return rows


def token_summary(usage, now=None, max_age=90):
    """{'five_hour': {'used': n, 'left': n|None}, 'seven_day': ...} - zwischengespeichert, damit Uhr und Widget nicht
    staendig alle Logs lesen. 'left' ist eine grobe Schaetzung aus Tokens pro Prozent."""
    now = now or time.time()
    key = (usage or {}).get("updated")
    if _TS["key"] == key and now - _TS["at"] < 10:
        return _TS["data"]
    cached = _read_json(TOKENS_CACHE)
    if isinstance(cached, dict) and now - float(cached.get("at") or 0) < max_age \
            and cached.get("updated") == (usage or {}).get("updated"):
        _TS.update(at=now, key=key, data=cached.get("data") or {})
        return _TS["data"]
    data = {}
    starts = {k: (usage[k]["resets_at"] - WINDOW_SECONDS[k]) for k in WINDOWS
              if usage and usage.get(k) and usage[k].get("resets_at")}
    if starts:
        try:
            rows = scan_tokens(min(starts.values()))
        except Exception:
            rows = []
        for key, start in starts.items():
            used = sum(t for ts, t in rows if ts >= start)
            pct = usage[key]["pct"]
            left = int(used * (100.0 - pct) / pct) if used and pct >= 5 else None   # unter 5 % zu ungenau
            data[key] = {"used": used, "left": left}
    _TS.update(at=now, key=key, data=data)
    try:
        _write_json(TOKENS_CACHE, {"at": now, "updated": (usage or {}).get("updated"), "data": data})
    except Exception:
        pass
    return data


def fmt_tokens(n):
    if n is None:
        return "–"
    n = int(n)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1000:
        return f"{n / 1000:.0f}k"
    return str(n)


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


def _store(found):
    old = _read_json(USAGE_FILE) or {}
    rec = {k: old[k] for k in WINDOWS if isinstance(old.get(k), dict)}
    rec["history"] = old.get("history") or []   # fehlt ein Fenster gerade, altes behalten
    rec.update(found)
    rec["updated"] = time.time()
    _add_history(rec, {k: rec[k] for k in WINDOWS if k in rec}, rec["updated"])
    try:
        _write_json(USAGE_FILE, rec)
    except Exception:
        pass


def statusline_main():
    stdin_bytes = sys.stdin.buffer.read() if sys.stdin else b""
    try:
        data = json.loads(stdin_bytes.decode("utf-8", "replace") or "{}")
    except Exception:
        data = {}
    found = _extract(data)
    if found:
        _store(found)
    line = _run_prev(stdin_bytes)
    out = line if line else _own_line(data, found)
    try:
        sys.stdout.buffer.write(out.encode("utf-8"))
        sys.stdout.flush()
    except Exception:
        pass


# ---------------------------------------------------------------- Auto-Abfrage (haelt die Werte frisch, auch bei Nutzung auf Handy/Web)
# Eine Mini-Anfrage an Claude Code (kleinstes Modell, eigener Mini-Systemprompt, keine Werkzeuge, keine Projektdateien).
# Claude Code meldet dabei offiziell "rate_limit_event" mit Session und Woche. Kostet je Abfrage etwa 1.000 Tokens.

PING_FILE = os.path.join(DATA_DIR, "cache", "claude_ping.json")
PING_DIR = os.path.join(DATA_DIR, "cache", "claude_ping")        # leerer Arbeitsordner: keine Projektdateien als Kontext


def find_claude():
    """claude auf dem PATH, sonst das Claude Code aus der Desktop-App (neueste Version)."""
    exe = shutil.which("claude")
    if exe:
        return exe
    root = os.path.join(os.environ.get("APPDATA", ""), "Claude", "claude-code")
    best = None
    for folder, _dirs, files in os.walk(root) if os.path.isdir(root) else ():
        if "claude.exe" in files:
            p = os.path.join(folder, "claude.exe")
            if not best or os.path.getmtime(p) > os.path.getmtime(best):
                best = p
    return best


def _parse_ping(text):
    found, usage, err = {}, None, None
    for line in text.splitlines():
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("type") == "rate_limit_event":
            info = d.get("rate_limit_info") or {}
            for key, w in (info.get("unifiedWindows") or {}).items():
                if key in WINDOWS and isinstance(w, dict) and w.get("utilization") is not None:
                    found[key] = {"pct": float(w["utilization"]) * 100.0, "resets_at": float(w.get("resetsAt") or 0)}
        elif d.get("type") == "result":
            u = d.get("usage") or {}
            usage = sum(int(u.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens",
                                                       "cache_read_input_tokens"))
            if d.get("is_error"):
                err = str(d.get("result") or d.get("api_error") or "Fehler")[:120]
    return found, usage, err


def ping():
    """Eine Abfrage. Rueckgabe (ok, Meldung). Schreibt Werte und Abfrage-Verbrauch."""
    exe = find_claude()
    if not exe:
        return False, tr("Claude Code nicht gefunden.")
    os.makedirs(PING_DIR, exist_ok=True)
    cmd = [exe, "-p", "ok", "--output-format", "stream-json", "--verbose", "--model", "haiku", "--max-turns", "1",
           "--strict-mcp-config", "--system-prompt", "Antworte nur mit ok.", "--tools", ""]   # ohne Werkzeuge: ~900 statt ~22.000 Tokens
    try:
        r = subprocess.run(cmd, cwd=PING_DIR, capture_output=True, timeout=90,
                           creationflags=0x08000000 if os.name == "nt" else 0)
        found, tokens, err = _parse_ping(r.stdout.decode("utf-8", "replace"))
    except Exception as e:
        found, tokens, err = {}, None, str(e)[:120]
    now = time.time()
    st = _read_json(PING_FILE) or {}
    day = time.strftime("%Y-%m-%d")
    if st.get("day") != day:
        st.update(day=day, count=0, tokens=0)
    st["last_at"] = now
    if found:
        _store(found)
        st["count"] = int(st.get("count") or 0) + 1
        st["tokens"] = int(st.get("tokens") or 0) + int(tokens or 0)
        st.update(last_tokens=tokens, last_error=None)
    else:
        st["last_error"] = err or tr("Keine Werte erhalten.")
    _write_json(PING_FILE, st)
    if not found:
        return False, st["last_error"]
    return True, tr("Abfrage ok:") + f" {fmt_tokens(tokens)} Tokens"


def ping_stats():
    """{'count','tokens','last_tokens','last_at','last_error'} fuer heute oder None."""
    st = _read_json(PING_FILE)
    if not isinstance(st, dict) or st.get("day") != time.strftime("%Y-%m-%d"):
        return None
    return st


def ping_text():
    st = ping_stats()
    if not st:
        return None
    if st.get("last_error"):
        return tr("Auto-Abfrage:") + " " + st["last_error"]
    if not st.get("count"):
        return None
    return (tr("Auto-Abfrage:") + f" {fmt_tokens(st.get('last_tokens'))} Tokens " + tr("je Abfrage") +
            f" · {tr('heute')} {st['count']}× = {fmt_tokens(st.get('tokens'))}")


def ping_due(minutes, now=None):
    """Faellig, wenn eingeschaltet und seit 'minutes' weder Abfrage noch Statuszeile frische Werte brachte."""
    if not minutes or minutes <= 0:
        return False
    now = now or time.time()
    last = float((_read_json(PING_FILE) or {}).get("last_at") or 0)
    raw = _read_usage_raw() or {}
    last = max(last, float(raw.get("updated") or 0))
    return now - last >= minutes * 60


def start_ping_thread(get_minutes, log=None):
    """Hintergrund: prueft jede Minute, ob eine Abfrage faellig ist. get_minutes() liest die aktuelle Einstellung."""
    import threading

    def loop():
        while True:
            try:
                if ping_due(float(get_minutes() or 0)):
                    ok, msg = ping()
                    if log:
                        log(f"Claude-Verbrauch Auto-Abfrage: {msg}")
            except Exception as e:
                if log:
                    log(f"Claude-Verbrauch Auto-Abfrage Fehler: {e}")
            time.sleep(60)

    threading.Thread(target=loop, daemon=True, name="claude_ping").start()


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
            line = f"{tr(name)}: {w['pct']:.0f} %  · {tr('Reset in')} {left}"
            tk = token_summary(u).get(key) or {}
            if tk.get("used"):
                line += f"  · {fmt_tokens(tk['used'])} Tokens"
                if tk.get("left"):
                    line += f", ≈ {fmt_tokens(tk['left'])} {tr('übrig (geschätzt)')}"
            p = pace(u, key, now)
            if p:
                line += "  · " + (tr("Tempo reicht") if p[0] == "ok" else tr("Tempo: leer in") + " ~" + fmt_left(p[1]))
            lines.append(line)
    lines.append(f"{tr('Stand:')} {tr(fmt_age(u['age']))}")
    pt = ping_text()
    if pt:
        lines.append(pt)
    return "\n".join(lines)


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--install" in args:
        print(install())
    elif "--uninstall" in args:
        print(uninstall())
    elif "--ping" in args:
        print(ping()[1])
    elif "--status" in args:
        print(status_text())
    else:
        statusline_main()
