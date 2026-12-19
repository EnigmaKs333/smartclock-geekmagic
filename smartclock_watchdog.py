"""SmartClock-Watchdog: startet smartclock_start.py und startet es neu, wenn es abstuerzt oder haengt.

Haengen = die Heartbeat-Datei wurde laenger als HANG_MINUTES nicht aktualisiert.
Wird von start_hidden_singleton.py gestartet; stop_smartclock.py beendet Watchdog und Skript.
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime

try:  # EXE: Daten unter %LOCALAPPDATA%\\SmartClock, als Skript: dieser Ordner
    from sc_paths import DATA_DIR as BASE_DIR, FROZEN as _FROZEN
except ImportError:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    _FROZEN = False
TARGET = os.path.join(BASE_DIR, "smartclock_start.py")
HEARTBEAT = os.path.join(BASE_DIR, "smartclock_heartbeat.json")
LOG = os.path.join(BASE_DIR, "smartclock_debug.log")
CHECK_SECONDS = 15
HANG_MINUTES = 10          # Musik-/Gaming-Schleifen melden sich alle paar Sekunden - 10 min sind grosszuegig
START_GRACE_SECONDS = 120  # nach dem Start Zeit lassen (Imports, NVML, WinRT)


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] [watchdog] {msg}\n")
    except Exception:
        pass


def pythonw():
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        return exe
    cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
    return cand if os.path.exists(cand) else exe


def start_child():
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    cmd = [sys.executable, "--run"] if _FROZEN else [pythonw(), TARGET]
    return subprocess.Popen(cmd, cwd=BASE_DIR, creationflags=flags,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)


def heartbeat_age():
    try:
        with open(HEARTBEAT, "r", encoding="utf-8") as f:
            return time.time() - float(json.load(f).get("ts", 0))
    except Exception:
        return None


CRASH_CODES = {3221225477: "0xC0000005 Speicherzugriffsfehler", 3221226356: "0xC0000374 Heap beschaedigt",
               3221225725: "0xC00000FD Stack-Ueberlauf", 3221226505: "0xC0000409 Stack-Pruefung"}


def main():
    backoff = 5
    misses = 0  # Neustart erst nach zwei schlechten Pruefungen hintereinander
    child = start_child()
    started = time.time()
    log(f"Skript gestartet (PID {child.pid})")
    last_tick = time.time()
    while True:
        time.sleep(CHECK_SECONDS)
        now = time.time()
        if now - last_tick > CHECK_SECONDS * 4:
            # PC war im Standby: Heartbeat ist alt, das Skript aber gesund -> Schonfrist neu starten
            log(f"Standby erkannt ({int(now - last_tick)} s) - kein Neustart, Schonfrist laeuft")
            started = now
        last_tick = now
        code = child.poll()
        if code is not None:
            hint = f" = Absturz ({CRASH_CODES[code]}), Details in smartclock_crash.log" if code in CRASH_CODES else ""
            wait = 5 if code == 0 else backoff   # Code 0 = gewollter Neustart (Update) -> sofort, Wartezeit bleibt
            log(f"Skript beendet (Code {code}{hint}) - Neustart in {wait} s")
            time.sleep(wait)
            if code != 0:
                backoff = min(backoff * 2, 300)  # bei Dauerabsturz nicht im Sekundentakt neu starten
            child, started = start_child(), time.time()
            log(f"Skript neu gestartet (PID {child.pid})")
            continue
        if time.time() - started > 600:
            backoff = 5  # lief stabil -> Wartezeit zuruecksetzen
        age = heartbeat_age()
        bad = time.time() - started > START_GRACE_SECONDS and (age is None or age > HANG_MINUTES * 60)
        misses = misses + 1 if bad else 0
        if misses >= 2:
            misses = 0
            why = "Heartbeat-Datei nicht lesbar" if age is None else f"seit {int(age)} s"
            log(f"Kein Lebenszeichen ({why}) - Skript wird neu gestartet")
            try:
                child.kill()
                child.wait(timeout=10)
            except Exception:
                pass
            child, started = start_child(), time.time()
            log(f"Skript neu gestartet (PID {child.pid})")


if __name__ == "__main__":
    main()
