"""deps_doctor.py - prueft beim Start, ob die Windows-Pakete (WinRT fuer Musik + Ortung, sgp4 fuer ISS) laden,
und repariert sie bei Bedarf selbst (nur in der Skript-Fassung; die EXE bringt ihre Pakete fertig mit).

Hintergrund: Werden die winrt-Pakete einzeln oder zu verschiedenen Zeiten installiert, passen ihre Versionen nicht
zusammen -> "_C_API"-Fehler, Musik und Ortung fallen aus. Abhilfe: alle in EINEM pip-Aufruf aktualisieren.

Benutzung im Hauptskript:   deps_doctor.start_background(log=debug_log, on_fixed=<Neustart ausloesen>)
Schnelltest von Hand:        python deps_doctor.py           (nur pruefen)
                             python deps_doctor.py --fix     (pruefen und reparieren)
"""
import json
import os
import subprocess
import sys
import threading
import time

PACKAGES = ["winrt-runtime", "winrt-Windows.Foundation", "winrt-Windows.Foundation.Collections",
            "winrt-Windows.Media.Control", "winrt-Windows.Storage.Streams", "winrt-Windows.Devices.Geolocation", "sgp4"]
CHECK_CODE = ("import winrt.windows.foundation, winrt.windows.media.control, winrt.windows.storage.streams, "
              "winrt.windows.devices.geolocation, sgp4")
RETRY_HOURS = 24            # hoechstens ein Reparaturversuch pro Tag
FROZEN = bool(getattr(sys, "frozen", False))
try:
    from sc_paths import DATA_DIR
except Exception:
    DATA_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(DATA_DIR, "cache", "deps_doctor.json")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _python():
    """python.exe statt pythonw.exe (pythonw hat keine Konsole, pip-Ausgabe ginge verloren)."""
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        cand = exe[:-len("pythonw.exe")] + "python.exe"
        if os.path.exists(cand):
            return cand
    return exe


def _state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save(st):
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def check(timeout=60):
    """(ok, fehlertext). Prueft in einem frischen Prozess - ein fehlgeschlagener Import im laufenden
    Programm bliebe sonst haengen."""
    if FROZEN:
        try:
            exec(CHECK_CODE, {})
            return True, ""
        except Exception as e:
            return False, "%s: %s" % (type(e).__name__, e)
    try:
        r = subprocess.run([_python(), "-c", CHECK_CODE], capture_output=True, text=True, timeout=timeout,
                           creationflags=NO_WINDOW)
    except Exception as e:
        return False, "Pruefung nicht moeglich: %s" % e
    if r.returncode == 0:
        return True, ""
    lines = [ln for ln in (r.stderr or "").strip().splitlines() if ln.strip()]
    return False, (lines[-1] if lines else "Exitcode %s" % r.returncode)[:300]


def fix(timeout=600):
    """Alle Pakete in einem Aufruf aktualisieren. (ok, kurzer Text)."""
    cmd = [_python(), "-m", "pip", "install", "--upgrade", "--disable-pip-version-check"] + PACKAGES
    try:
        subprocess.run([_python(), "-m", "pip", "uninstall", "-y", "winsdk"], capture_output=True, text=True,
                       timeout=120, creationflags=NO_WINDOW)    # altes Paket stoert die neuen winrt-Pakete
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)
    except Exception as e:
        return False, "pip nicht ausfuehrbar: %s" % e
    tail = [ln for ln in (r.stdout + "\n" + r.stderr).strip().splitlines() if ln.strip()][-1:] or [""]
    return r.returncode == 0, tail[0][:200]


def run_once(log=print, on_fixed=None, force=False):
    """Pruefen; wenn kaputt und erlaubt: reparieren, erneut pruefen, bei Erfolg on_fixed() (z. B. Neustart)."""
    ok, err = check()
    st = _state()
    st.update({"checked": time.strftime("%Y-%m-%d %H:%M"), "ok": ok, "error": err})
    if ok:
        if st.get("broken_since"):
            log("Pakete: WinRT/sgp4 laden wieder")
        st.pop("broken_since", None)
        _save(st)
        return "ok"
    st.setdefault("broken_since", st["checked"])
    log("Pakete: WinRT/sgp4 laden nicht (%s)" % err)
    if FROZEN:
        _save(st)
        log("Pakete: EXE-Fassung - bitte Setup neu bauen/neu installieren (die EXE repariert sich nicht selbst)")
        return "broken_exe"
    if not force and time.time() - float(st.get("last_fix_at") or 0) < RETRY_HOURS * 3600:
        _save(st)
        log("Pakete: Reparatur heute schon versucht - naechster Versuch in spaetestens %d h" % RETRY_HOURS)
        return "waiting"
    log("Pakete: repariere automatisch (pip, alle WinRT-Pakete in einem Schritt) ...")
    st["last_fix_at"] = time.time()
    _save(st)
    fok, msg = fix()
    ok2, err2 = check()
    st.update({"fix_ok": fok, "fix_msg": msg, "ok": ok2, "error": err2, "fixed_at": time.strftime("%Y-%m-%d %H:%M")})
    if ok2:
        st.pop("broken_since", None)
    _save(st)
    if ok2:
        log("Pakete: repariert (%s) - Neustart, damit Musik und Ortung sie laden" % msg)
        if on_fixed:
            try:
                on_fixed()
            except Exception as e:
                log("Pakete: Neustart-Ausloeser fehlgeschlagen: %s" % e)
        return "fixed"
    log("Pakete: Reparatur ohne Erfolg (%s / %s) - install_winrt_media_deps.bat von Hand ausfuehren" % (msg, err2))
    return "failed"


def start_background(log=print, on_fixed=None, delay=20):
    """Im Hintergrund nach kurzer Wartezeit einmal pruefen (blockiert den Start nicht)."""
    def run():
        time.sleep(delay)
        try:
            run_once(log=log, on_fixed=on_fixed)
        except Exception as e:
            log("Pakete: Pruefung fehlgeschlagen: %s" % e)
    t = threading.Thread(target=run, name="deps_doctor", daemon=True)
    t.start()
    return t


if __name__ == "__main__":
    if "--fix" in sys.argv:
        print(run_once(force=True))
    else:
        print(check())
