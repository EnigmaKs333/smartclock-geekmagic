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
STOP_SCRIPT = os.path.join(BASE_DIR, 'stop_smartclock.py')
MAIN_SCRIPT = os.path.join(BASE_DIR, 'smartclock_start.py')
# Watchdog startet das Hauptskript und startet es bei Absturz/Haenger neu
WATCHDOG_SCRIPT = os.path.join(BASE_DIR, 'smartclock_watchdog.py')
TARGET_SCRIPT = WATCHDOG_SCRIPT if os.path.exists(WATCHDOG_SCRIPT) else MAIN_SCRIPT
LOG = os.path.join(BASE_DIR, 'smartclock_debug.log')


def log(msg):
    try:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] [start] {msg}\n")
    except Exception:
        pass


def parse_delay(argv):
    # --delay N: beim Windows-Autostart erst warten, bis WLAN/Treiber/Audio bereit sind
    if '--delay' in argv:
        try:
            return max(0, min(int(argv[argv.index('--delay') + 1]), 600))
        except (IndexError, ValueError):
            return 30
    return 0


def ensure_pythonw():
    exe = sys.executable.lower()
    if exe.endswith('pythonw.exe'):
        return sys.executable
    folder = os.path.dirname(sys.executable)
    pythonw = os.path.join(folder, 'pythonw.exe')
    return pythonw if os.path.exists(pythonw) else sys.executable


def main():
    delay = parse_delay(sys.argv)
    if delay:
        log(f'Autostart: warte {delay} s nach der Anmeldung')
        time.sleep(delay)
    if _FROZEN:
        import stop_smartclock  # in der EXE direkt aufrufen
        stop_smartclock.main()
        time.sleep(1.5)
    elif os.path.exists(STOP_SCRIPT):
        # python.exe mit verstecktem Konsolenfenster: sonst blitzen powershell/taskkill beim Anmelden kurz auf
        py = sys.executable
        if py.lower().endswith('pythonw.exe'):
            cand = os.path.join(os.path.dirname(py), 'python.exe')
            py = cand if os.path.exists(cand) else py
        subprocess.run([py, STOP_SCRIPT], check=False, creationflags=0x08000000 if os.name == 'nt' else 0,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.5)

    python_bin = ensure_pythonw()
    cmd = [sys.executable, '--watchdog'] if _FROZEN else [python_bin, TARGET_SCRIPT]

    if not _FROZEN and not os.path.exists(TARGET_SCRIPT):
        print(f'Fehlt: {TARGET_SCRIPT}')
        sys.exit(1)

    creationflags = 0
    if os.name == 'nt':
        creationflags = 0x08000000

    subprocess.Popen(
        cmd,
        cwd=BASE_DIR,
        creationflags=creationflags,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        close_fds=True
    )
    log('Autostart: SmartClock gestartet' if delay else 'Start/Neustart ausgeloest')


if __name__ == '__main__':
    main()
