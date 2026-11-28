# Startet die Einstellungs-App SmartClock Studio aus dem Projektordner (Doppelklick).
import os, runpy, sys, traceback
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(os.path.dirname(HERE), "SmartClock_Settings.pyw")
sys.path.insert(0, os.path.dirname(APP))
os.chdir(os.path.dirname(APP))
try:
    runpy.run_path(APP, run_name="__main__")
except Exception:
    with open(os.path.join(HERE, "startfehler.txt"), "w", encoding="utf-8") as f:
        f.write(traceback.format_exc())
