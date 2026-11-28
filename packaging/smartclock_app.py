"""Einstiegspunkt der installierten SmartClock.exe (PyInstaller).

SmartClock.exe                  -> SmartClock Studio (Einstellungen)
SmartClock.exe --launch [--delay N] -> alte Instanzen beenden, Watchdog starten (Autostart nutzt das)
SmartClock.exe --watchdog       -> Watchdog (startet --run und haelt es am Leben)
SmartClock.exe --run            -> Hauptschleife (Rendering + Upload zur Uhr)
SmartClock.exe --stop           -> alles beenden
SmartClock.exe --widget         -> Desktop-Widget (Leiste auf dem PC)
SmartClock.exe --widget-only [on|off] -> Modus "nur Desktop-Widget, keine Uhr" setzen (Setup-Aufgabe)
SmartClock.exe --autostart-on [N] / --autostart-off
"""
import sys

sys.coinit_flags = 0  # COM als MTA - muss vor jedem comtypes/pycaw-Import stehen (siehe Musik-Fix)

import os  # noqa: E402
import traceback  # noqa: E402
from datetime import datetime  # noqa: E402

import sc_paths  # noqa: E402


def log(msg):
    try:
        with open(os.path.join(sc_paths.DATA_DIR, "smartclock_debug.log"), "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] [exe] {msg}\n")
    except Exception:
        pass


def arg_int(args, flag, default):
    try:
        return int(args[args.index(flag) + 1])
    except (ValueError, IndexError):
        return default


def main():
    args = sys.argv[1:]
    sc_paths.prepare()
    sc_paths.first_run_import(log)

    if "--run" in args:
        import smartclock_start
        smartclock_start.main()
    elif "--watchdog" in args:
        import smartclock_watchdog
        smartclock_watchdog.main()
    elif "--launch" in args:
        import start_hidden_singleton
        start_hidden_singleton.main()
    elif "--widget-only" in args:
        # Setup-Aufgabe "Nur Desktop-Widget": Uhr nie ansteuern (Zweit-PC). --widget-only off schaltet zurueck.
        import json
        i = args.index("--widget-only")
        on = not (i + 1 < len(args) and args[i + 1].lower() in ("off", "aus", "0"))
        path = os.path.join(sc_paths.DATA_DIR, "geekmagic_app_config.json")
        try:
            with open(path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
        cfg.setdefault("device", {})["widget_only"] = on
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        log("Modus nur Desktop-Widget: %s" % ("an" if on else "aus"))
    elif "--widget" in args:
        import smartclock_widget
        try:
            smartclock_widget.Widget().run()
        except Exception:
            import traceback
            try:
                with open(os.path.join(smartclock_widget.DATA_DIR, "widget_error.log"), "a", encoding="utf-8") as f:
                    f.write("\n=== Startfehler (EXE) ===\n")
                    traceback.print_exc(file=f)
            except Exception:
                pass
            raise
    elif "--setup" in args or "--einrichtung" in args:      # --einrichtung = alter Name
        import setup_wizard
        setup_wizard.run()
    elif "--stop" in args:
        import stop_smartclock
        stop_smartclock.main()
    elif "--autostart-on" in args:
        import smartclock_autostart
        smartclock_autostart.enable(arg_int(args, "--autostart-on", smartclock_autostart.DEFAULT_DELAY))
        log("Autostart eingeschaltet (Setup)")
    elif "--autostart-off" in args:
        import smartclock_autostart
        smartclock_autostart.disable()
        log("Autostart ausgeschaltet")
    else:
        try:
            import setup_wizard                     # erster Start nach der Installation: Assistent vor dem Studio
            if setup_wizard.needs_setup():
                setup_wizard.run()
        except Exception:
            log("Einrichtung:\n" + traceback.format_exc())
        import smartclock_studio
        smartclock_studio.SmartClockStudio().mainloop()


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        log("Absturz:\n" + traceback.format_exc())
        if not any(a in sys.argv for a in ("--run", "--watchdog", "--launch", "--stop")):
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(None, "SmartClock konnte nicht starten.\nDetails in "
                                                 + os.path.join(sc_paths.DATA_DIR, "smartclock_debug.log"),
                                                 "SmartClock", 0x10)
            except Exception:
                pass
        sys.exit(1)
