"""Gemeinsame Pfade fuer SmartClock - Python-Skripte UND installierte EXE.

Als Skript (py/pyw aus dem Projektordner): DATA_DIR = Ordner dieses Skripts -> alles bleibt wie bisher.
Als EXE (PyInstaller, per Setup installiert): DATA_DIR = %LOCALAPPDATA%\\SmartClock
(Config, Logs, Cache, eigene_bilder, spiele_cover). Programmdateien liegen getrennt unter
%LOCALAPPDATA%\\Programs\\SmartClock und werden bei Updates ersetzt, die Daten bleiben.
"""
import os
import shutil
import sys

FROZEN = bool(getattr(sys, "frozen", False))
EXE = sys.executable

if FROZEN:
    DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "SmartClock")
else:
    DATA_DIR = os.path.dirname(os.path.abspath(__file__))

# Beim ersten Start der EXE Einstellungen und Bilder aus einem alten Skript-Ordner uebernehmen
# (Umgebungsvariable SMARTCLOCK_IMPORT_DIR, z. B. setx SMARTCLOCK_IMPORT_DIR "D:\\SmartClock")
LEGACY_DIRS = [p for p in (os.environ.get("SMARTCLOCK_IMPORT_DIR"),) if p]
IMPORT_FILES = ("geekmagic_app_config.json", "appointments.json", "gaming_sessions.json",
                "cover_cache.jpg", "cover_track_cache.json", "fallback.jpg", "studio_links.json",
                "widget_config.json")
IMPORT_DIRS = ("eigene_bilder", "spiele_cover", "assets", "cache")
IMPORT_MARKER = ".import_done"

# Rollen der EXE (SmartClock.exe <schalter>)
ROLE_ARGS = {"run": "--run", "watchdog": "--watchdog", "launch": "--launch", "stop": "--stop", "widget": "--widget"}


def exe_cmd(role, *extra):
    """Befehlszeile, um eine Rolle der installierten EXE zu starten."""
    return [EXE, ROLE_ARGS[role], *extra]


def first_run_import(log=None):
    """Nur EXE: einmalig Config und Bilder aus dem alten Projektordner kopieren (nichts ueberschreiben)."""
    if not FROZEN:
        return []
    os.makedirs(DATA_DIR, exist_ok=True)
    marker = os.path.join(DATA_DIR, IMPORT_MARKER)
    if os.path.exists(marker):
        return []
    copied = []
    for src_dir in LEGACY_DIRS:
        if not os.path.isfile(os.path.join(src_dir, "geekmagic_app_config.json")):
            continue
        for name in IMPORT_FILES:
            src, dst = os.path.join(src_dir, name), os.path.join(DATA_DIR, name)
            if os.path.isfile(src) and not os.path.exists(dst):
                try:
                    shutil.copy2(src, dst)
                    copied.append(name)
                except OSError:
                    pass
        for name in IMPORT_DIRS:
            src, dst = os.path.join(src_dir, name), os.path.join(DATA_DIR, name)
            if os.path.isdir(src) and not (os.path.isdir(dst) and os.listdir(dst)):
                try:
                    shutil.copytree(src, dst, dirs_exist_ok=True)
                    copied.append(name + "\\")
                except OSError:
                    pass
        if copied and log:
            log(f"Erster Start: aus {src_dir} uebernommen: {', '.join(copied)}")
        break
    try:
        with open(marker, "w", encoding="utf-8") as f:
            f.write("\n".join(copied) or "nichts gefunden")
    except OSError:
        pass
    return copied


def prepare():
    """Datenordner anlegen und als Arbeitsverzeichnis setzen (nur EXE)."""
    if FROZEN:
        os.makedirs(os.path.join(DATA_DIR, "eigene_bilder"), exist_ok=True)
        os.makedirs(os.path.join(DATA_DIR, "cache"), exist_ok=True)
        os.chdir(DATA_DIR)
