"""SmartClock-Autostart: startet SmartClock (Watchdog + Hauptskript) automatisch bei der Windows-Anmeldung.

Umsetzung ueber den Registry-Schluessel HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run
- keine Adminrechte noetig
- laeuft in der Benutzersitzung (wichtig fuer Musik/WinRT, Gaming und Sperr-Erkennung)
- erscheint im Task-Manager unter "Autostart-Apps" und laesst sich dort auch deaktivieren

Aufruf ohne App:  py smartclock_autostart.py on [verzoegerung_s] | off | status
"""
import os
import re
import subprocess
import sys

try:  # EXE: Daten unter %LOCALAPPDATA%\\SmartClock, als Skript: dieser Ordner
    from sc_paths import DATA_DIR as BASE_DIR, FROZEN as _FROZEN
except ImportError:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    _FROZEN = False
LAUNCHER = os.path.join(BASE_DIR, "start_hidden_singleton.py")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
VALUE_NAME = "SmartClock"
DEFAULT_DELAY = 30

try:
    import winreg  # nur unter Windows vorhanden
except ImportError:  # pragma: no cover
    winreg = None


def pythonw_exe():
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        return exe
    cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
    return cand if os.path.exists(cand) else exe


def build_command(delay=DEFAULT_DELAY):
    delay = max(0, min(int(delay), 600))
    if _FROZEN:
        return f'"{sys.executable}" --launch --delay {delay}'
    return f'"{pythonw_exe()}" "{LAUNCHER}" --delay {delay}'


def _read_value():
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, VALUE_NAME)[0]
    except OSError:
        return None


def _disabled_in_taskmanager():
    """Task-Manager 'Deaktivieren' setzt hier ein Flag, der Run-Eintrag bleibt aber stehen."""
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY) as k:
            data = winreg.QueryValueEx(k, VALUE_NAME)[0]
            return bool(data) and data[0] % 2 == 1  # 02/06 = an, 03/07 = aus
    except OSError:
        return False


def _clear_taskmanager_flag():
    if winreg is None:
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, VALUE_NAME)
    except OSError:
        pass


def legacy_entries():
    """Alte Autostart-Wege finden (Startup-Ordner, Aufgabenplanung), damit nichts doppelt startet."""
    found = []
    startup = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup")
    if os.path.isdir(startup):
        for name in os.listdir(startup):
            path = os.path.join(startup, name)
            try:
                with open(path, "rb") as f:
                    raw = f.read(200000)
            except OSError:
                continue
            blob = raw.lower() + raw.decode("utf-16-le", "ignore").lower().encode("utf-8", "ignore")
            if any(s in blob or s in name.lower().encode() for s in (b"smartclock", b"small tv", b"geekmagic")):
                found.append(f"Autostart-Ordner: {name}")
    if os.name == "nt":
        try:
            out = subprocess.run(["schtasks", "/Query", "/FO", "CSV", "/V"], capture_output=True, text=True,
                                 timeout=15, creationflags=0x08000000, errors="ignore").stdout
            for line in out.splitlines():
                low = line.lower()
                if "smartclock" in low or "small tv" in low:
                    task = line.split('","')[1] if '","' in line else line[:60]
                    entry = f"Aufgabenplanung: {task.strip(chr(34))}"
                    if entry not in found:
                        found.append(entry)
        except Exception:
            pass
    return found


def status():
    cmd = _read_value()
    delay = None
    if cmd:
        m = re.search(r"--delay\s+(\d+)", cmd)
        delay = int(m.group(1)) if m else 0
    return {
        "enabled": bool(cmd) and not _disabled_in_taskmanager(),
        "registered": bool(cmd),
        "blocked_by_taskmanager": bool(cmd) and _disabled_in_taskmanager(),
        "delay": delay if delay is not None else DEFAULT_DELAY,
        "command": cmd or "",
        "outdated": bool(cmd) and ((sys.executable.lower() not in cmd.lower()) if _FROZEN else
                                    (LAUNCHER.lower() not in cmd.lower() or not os.path.exists(pythonw_exe()))),
    }


def enable(delay=DEFAULT_DELAY):
    if winreg is None:
        raise RuntimeError("Autostart geht nur unter Windows")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        winreg.SetValueEx(k, VALUE_NAME, 0, winreg.REG_SZ, build_command(delay))
    _clear_taskmanager_flag()
    return status()


def disable():
    if winreg is None:
        raise RuntimeError("Autostart geht nur unter Windows")
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, VALUE_NAME)
    except OSError:
        pass
    _clear_taskmanager_flag()
    return status()


def main(argv):
    action = (argv[1] if len(argv) > 1 else "status").lower()
    if action in ("on", "an", "ein", "enable"):
        st = enable(int(argv[2]) if len(argv) > 2 else DEFAULT_DELAY)
        print(f"Autostart EIN (Start {st['delay']} s nach der Anmeldung)")
    elif action in ("off", "aus", "disable"):
        disable()
        print("Autostart AUS")
    else:
        st = status()
        print("Autostart:", "EIN" if st["enabled"] else ("im Task-Manager deaktiviert" if st["registered"] else "AUS"))
        if st["registered"]:
            print("Verzoegerung:", st["delay"], "s")
            print("Befehl:", st["command"])
    for e in legacy_entries():
        print("Achtung, alter Autostart gefunden ->", e)


if __name__ == "__main__":
    main(sys.argv)
