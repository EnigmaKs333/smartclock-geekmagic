import os
import signal
import subprocess
import sys


NO_WINDOW = 0x08000000 if os.name == 'nt' else 0  # kein aufblitzendes Fenster (EXE ohne Konsole)
EXE_ROLES = (' --run', ' --watchdog', ' --launch')  # installierte SmartClock.exe


def main():
    target_keywords = [
        'smartclock_watchdog.py',
        'smartclock_start.py',
        'geekmagic-smartclock-project',
        'geekmagic-smartclock-project-v2'
    ]

    killed = []

    # wmic.exe is deprecated/removed on current Windows builds, so it silently found nothing here
    # (stop_smartclock.py was a no-op as a result). Get-CimInstance is the modern replacement.
    try:
        ps_cmd = (
            "Get-CimInstance Win32_Process | "
            "Select-Object CommandLine, ProcessId | "
            "ConvertTo-Csv -NoTypeInformation"
        )
        ps = subprocess.run(
            ['powershell', '-NoProfile', '-NonInteractive', '-Command', ps_cmd],
            capture_output=True,
            text=True,
            check=False,
            shell=False,
            creationflags=NO_WINDOW
        )
        lines = ps.stdout.splitlines()
    except Exception as e:
        print(f'powershell error: {e}')
        lines = []

    # Watchdog zuerst beenden, sonst startet er das Hauptskript sofort wieder
    lines = sorted(lines, key=lambda l: 0 if ('smartclock_watchdog.py' in l.lower() or ' --watchdog' in l.lower()) else 1)
    for line in lines:
        lower = line.lower()
        is_script = 'python' in lower and any(k.lower() in lower for k in target_keywords)
        is_exe = 'smartclock.exe' in lower and any(r in lower for r in EXE_ROLES)
        if not (is_script or is_exe):
            continue

        parts = [p.strip().strip('"') for p in line.split(',')]
        if not parts:
            continue
        pid = parts[-1]
        if not pid.isdigit():
            continue
        pid_int = int(pid)
        if pid_int == os.getpid():
            continue

        try:
            subprocess.run(['taskkill', '/PID', str(pid_int), '/F'], check=False, capture_output=True, text=True,
                           creationflags=NO_WINDOW)
            killed.append(pid_int)
        except Exception:
            pass

    if killed:
        print('Beendet:', ', '.join(map(str, killed)))
    else:
        print('Keine laufenden SmartClock-Prozesse gefunden.')


if __name__ == '__main__':
    main()
