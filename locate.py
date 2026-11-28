# -*- coding: utf-8 -*-
"""
locate.py - Standort automatisch bestimmen (Windows-Standortdienst) und in die SmartClock-Config schreiben.

  python locate.py            Schnelltest: zeigt den ermittelten Standort, schreibt nichts
  python locate.py --json     eine Abfrage, Ergebnis als JSON auf stdout (wird vom Hauptskript genutzt)
  python locate.py --apply    abfragen und bei Ortswechsel die Config aktualisieren

Voraussetzungen unter Windows:
  - Paket:   py -m pip install winrt-Windows.Devices.Geolocation   (steht in install_winrt_media_deps.bat)
  - Windows: Einstellungen -> Datenschutz und Sicherheit -> Standort -> Standortdienste EIN
             und "Desktop-Apps Zugriff auf Ihren Standort erlauben" EIN
Ohne GPS schaetzt Windows ueber WLAN-Netze in der Umgebung (meist auf 20-500 m genau).

Bewusst KEIN Rueckfall auf IP-Ortung: die liegt oft beim Provider (z. B. Frankfurt) und waere
schlechter als die fest eingetragenen Koordinaten.
Ortsname per OpenStreetMap/Nominatim (hoechstens alle paar Stunden eine Anfrage, mit eigener Kennung).
"""
import json
import math
import os
import shutil
import sys
import time

try:
    from sc_paths import DATA_DIR
except Exception:
    DATA_DIR = os.path.dirname(os.path.abspath(__file__))

CONFIG_FILE = os.path.join(DATA_DIR, "geekmagic_app_config.json")
STATE_FILE = os.path.join(DATA_DIR, "cache", "location.json")
BACKUP_DIR = os.path.join(DATA_DIR, "backups", "config")
USER_AGENT = "SmartClock-Desktop/1.0 (private Wetteruhr)"

MAX_ACCURACY_M = 3000        # ungenauere Ortungen ignorieren
MOVE_KM = 1.0                # erst ab diesem Abstand die Config aendern


def distance_km(a_lat, a_lon, b_lat, b_lon):
    r = 6371.0
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dphi, dl = p2 - p1, math.radians(b_lon - a_lon)
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


# ------------------------------------------------------------------ Windows-Standortdienst
async def _windows_async(timeout):
    import asyncio
    from winrt.windows.devices.geolocation import Geolocator, GeolocationAccessStatus
    status = await Geolocator.request_access_async()
    allowed = getattr(GeolocationAccessStatus, "ALLOWED", None)
    if allowed is not None and status != allowed:
        raise PermissionError("Standortzugriff in Windows nicht erlaubt (Einstellungen -> Datenschutz -> Standort)")
    loc = Geolocator()
    try:
        loc.desired_accuracy_in_meters = 50
    except Exception:
        pass
    pos = await asyncio.wait_for(loc.get_geoposition_async(), timeout)
    c = pos.coordinate
    p = c.point.position
    return {"lat": float(p.latitude), "lon": float(p.longitude), "accuracy": float(c.accuracy or 0),
            "source": "Windows"}


def windows_location(timeout=25):
    import asyncio
    return asyncio.run(_windows_async(timeout))


# ------------------------------------------------------------------ Ortsname
def place_name(lat, lon):
    """Ortsname (z. B. 'Stadt-Stadtteil') aus OpenStreetMap; None, wenn nicht erreichbar."""
    try:
        import requests
        r = requests.get("https://nominatim.openstreetmap.org/reverse",
                         params={"format": "jsonv2", "lat": "%.5f" % lat, "lon": "%.5f" % lon,
                                 "zoom": 14, "accept-language": "de"},
                         headers={"User-Agent": USER_AGENT}, timeout=10)
        a = (r.json() or {}).get("address") or {}
    except Exception:
        return None
    city = a.get("city") or a.get("town") or a.get("village") or a.get("municipality") or ""
    part = a.get("suburb") or a.get("city_district") or a.get("quarter") or ""
    if city and part and part != city:
        return "%s-%s" % (city, part)
    return city or part or None


# ------------------------------------------------------------------ Config aktualisieren
def _load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _backup_config():
    try:
        os.makedirs(BACKUP_DIR, exist_ok=True)
        dst = os.path.join(BACKUP_DIR, "geekmagic_app_config.json.bak_%s_ort" % time.strftime("%Y%m%d_%H%M%S"))
        shutil.copy2(CONFIG_FILE, dst)
    except Exception:
        pass


def apply_location(loc, log=print):
    """Schreibt Koordinaten + Ortsnamen in die Config, wenn sich der Ort spuerbar geaendert hat.
    -> 'changed' / 'same' / 'ignored'"""
    if not loc or (loc.get("accuracy") or 0) > MAX_ACCURACY_M:
        return "ignored"
    cfg = _load(CONFIG_FILE)
    w = cfg.setdefault("weather", {})
    if not w.get("auto_location", True):
        return "ignored"
    old_lat, old_lon = float(w.get("latitude", 0) or 0), float(w.get("longitude", 0) or 0)
    moved = distance_km(old_lat, old_lon, loc["lat"], loc["lon"])
    info = "%s, ±%d m, %s" % (loc.get("source", "?"), round(loc.get("accuracy") or 0), time.strftime("%d.%m. %H:%M"))
    if moved < MOVE_KM:
        w["location_auto_info"] = info + " (unverändert)"
        status = "same"
    else:
        name = place_name(loc["lat"], loc["lon"])
        _backup_config()
        w["latitude"] = round(loc["lat"], 4)
        w["longitude"] = round(loc["lon"], 4)
        if name:
            w["location_label"] = name
        w["location_auto_info"] = info
        status = "changed"
        log("Ort: %s (%.4f, %.4f, %s) - %.1f km vom alten Ort" % (name or "?", loc["lat"], loc["lon"], info, moved))
    tmp = CONFIG_FILE + ".tmp_ort"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_FILE)
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(dict(loc, at=time.time(), status=status), f)
    except Exception:
        pass
    return status


# ------------------------------------------------------------------ Hintergrund (vom Hauptskript gestartet)
def query_isolated(timeout=40):
    """Ortung in einem eigenen Python-Prozess: haengt oder crasht Windows dort, bleibt die SmartClock heil.
    In der EXE (kein Python daneben) im eigenen Thread."""
    if getattr(sys, "frozen", False):
        return windows_location()
    import subprocess
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        cand = exe[:-11] + "python.exe"
        if os.path.exists(cand):
            exe = cand
    flags = 0x08000000 if os.name == "nt" else 0      # CREATE_NO_WINDOW
    r = subprocess.run([exe, os.path.abspath(__file__), "--json"], capture_output=True, text=True,
                       timeout=timeout, creationflags=flags)
    out = (r.stdout or "").strip().splitlines()
    data = json.loads(out[-1]) if out else {}
    if data.get("error"):
        raise RuntimeError(data["error"])
    return data


def start_background(log=print, every_hours=6, first_delay=60):
    """Startet einmal pro Programmlauf einen Hintergrund-Thread: erste Ortung nach first_delay s,
    danach alle every_hours Stunden. Schaltbar ueber weather.auto_location in der Config."""
    import threading

    def run():
        time.sleep(first_delay)
        last_err = None
        while True:
            try:
                if _load(CONFIG_FILE).get("weather", {}).get("auto_location", True):
                    apply_location(query_isolated(), log)
                    last_err = None
            except Exception as e:
                msg = str(e) or e.__class__.__name__
                if msg != last_err:
                    log("Ort automatisch: nicht verfügbar (%s)" % msg[:160])
                last_err = msg
            time.sleep(every_hours * 3600)

    t = threading.Thread(target=run, name="auto-location", daemon=True)
    t.start()
    return t


if __name__ == "__main__":
    if "--json" in sys.argv:
        try:
            print(json.dumps(windows_location()))
        except Exception as e:
            print(json.dumps({"error": "%s: %s" % (e.__class__.__name__, e)}))
        sys.exit(0)
    try:
        loc = windows_location()
        print("Standort: %.5f, %.5f (±%d m, %s)" % (loc["lat"], loc["lon"], loc["accuracy"], loc["source"]))
        print("Ortsname:", place_name(loc["lat"], loc["lon"]))
        if "--apply" in sys.argv:
            print("Config:", apply_location(loc))
    except ImportError:
        print("Paket fehlt: py -m pip install winrt-Windows.Devices.Geolocation")
    except Exception as e:
        print("Ortung fehlgeschlagen:", e)
    if "--apply" not in sys.argv:
        try:
            input("\nEnter zum Beenden ...")
        except EOFError:
            pass
