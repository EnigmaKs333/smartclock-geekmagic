# -*- mode: python ; coding: utf-8 -*-
# PyInstaller-Spec fuer SmartClock (onedir, ohne Konsole). Aufruf ueber build_setup.bat.
import os
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
BUILD_TMP = os.path.join(SPECPATH, "_tmp")  # enthaelt smartclock_studio.py (Kopie der .pyw)

datas, binaries, hidden = [], [], []
for pkg in ("customtkinter", "winrt"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hidden += h
    except Exception as e:
        print("collect_all", pkg, "->", e)

hidden += [
    "smartclock_start", "smartclock_watchdog", "start_hidden_singleton", "stop_smartclock",
    "smartclock_autostart", "stream_client", "smartclock_studio", "sc_paths", "mic_overlay", "notify_overlay",
    "astro", "locate", "winrt.windows.devices.geolocation", "envdata", "smartclock_widget", "solar_art", "widgetdata", "deps_doctor", "setup_wizard", "i18n", "i18n_studio", "sgp4", "sgp4.api",
    "weather_station", "hid",          # lokale Wetterstation per USB (optional, Schalter im Widget)
    "winrt.windows.media.control", "winrt.windows.storage.streams",
    "winrt.windows.foundation", "winrt.windows.foundation.collections",
    "psutil", "pynvml", "pycaw", "pycaw.pycaw", "comtypes", "comtypes.client", "winreg",
]
for pkg in ("pycaw", "comtypes"):
    try:
        hidden += collect_submodules(pkg)
    except Exception as e:
        print("collect_submodules", pkg, "->", e)

# Stream-Firmware: Anleitung + neueste .bin ins Setup (Projektordner "Firmware/smartclock_stream" oder Repo "firmware/smartclock-stream")
import glob
fw_datas = []
for fw_dir, guide in ((os.path.join(ROOT, "Firmware", "smartclock_stream"), "ANLEITUNG.md"),
                      (os.path.join(ROOT, "firmware", "smartclock-stream"), "README.md")):
    if os.path.exists(os.path.join(fw_dir, guide)):
        fw_datas.append((os.path.join(fw_dir, guide), "Firmware/smartclock_stream"))
        bins = sorted(glob.glob(os.path.join(fw_dir, "smartclock-stream-v*.bin")), key=os.path.getmtime)
        if bins:
            fw_datas.append((bins[-1], "Firmware/smartclock_stream"))
        break
print("Firmware im Setup:", [os.path.basename(d[0]) for d in fw_datas])

a = Analysis(
    [os.path.join(SPECPATH, "smartclock_app.py")],
    pathex=[ROOT, BUILD_TMP],
    binaries=binaries,
    datas=datas + fw_datas + [(os.path.join(ROOT, "assets", "smartclock.ico"), "assets")],
    hiddenimports=hidden,
    excludes=["matplotlib", "scipy", "pandas", "IPython", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="SmartClock",
    icon=os.path.join(ROOT, "assets", "smartclock.ico"),
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="SmartClock")
