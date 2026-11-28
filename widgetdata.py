# -*- coding: utf-8 -*-
"""
Zusatzdaten fuer das aufgeklappte Desktop-Widget (SmartClock_Widget.pyw).

Alles laeuft in einem Hintergrund-Thread (tick() alle paar Sekunden aufrufen) und wird unter cache\\widgetdata\\
zwischengespeichert. Die Zeichenfunktionen lesen nur die Ergebnisse in DATA - sie warten nie auf das Netz.

Quellen (kostenlos, ohne Schluessel):
  Open-Meteo Forecast      Wind, Boeen, Schnee, Schneefallgrenze, Taupunkt, Bodentemperatur, Wolken, 7 Tage
  Open-Meteo Air Quality   Feinstaub, Ozon, NO2, Saharastaub, UV
  DWD GeoServer (WMS)      Regenradar; Layer werden aus GetCapabilities gewaehlt -> cache\\widgetdata\\radar_info.json
  CheapShark               bisher niedrigster Preis (USD) fuer Steam-Wunschliste
  psutil / pynvml          PC-Status
"""
import os
import io
import re
import json
import time
import socket
import hashlib
import threading
from datetime import datetime, timedelta

try:
    from sc_paths import DATA_DIR
except Exception:
    DATA_DIR = os.path.dirname(os.path.abspath(__file__))

CACHE = os.path.join(DATA_DIR, "cache", "widgetdata")
UA = {"User-Agent": "SmartClock-Widget/1.1 (privat, Desktop-Widget)"}

DATA = {"weather": None, "air": None, "radar": None, "cams": {}, "lowest": {}, "pc": None, "clock": None,
        "iss": None, "kp": None, "net_ok": None, "errors": {}}
_STATE = {"busy": False, "last": {}, "lock": threading.Lock()}


def _path(name):
    os.makedirs(CACHE, exist_ok=True)
    return os.path.join(CACHE, name)


def _save(name, obj):
    try:
        tmp = _path(name) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        os.replace(tmp, _path(name))
    except Exception:
        pass


def _load(name):
    try:
        with open(_path(name), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _get(url, params=None, timeout=12, raw=False):
    import requests
    r = requests.get(url, params=params, timeout=(5, timeout), headers=UA)
    r.raise_for_status()
    DATA["net_ok"] = time.time()
    return r.content if raw else r.json()


def _due(key, every):
    return time.time() - _STATE["last"].get(key, 0) >= every


def _err(key, e):
    DATA["errors"][key] = "%s: %s" % (type(e).__name__, str(e)[:160])


# ------------------------------------------------------------------ Wetter-Details
def fetch_weather(lat, lon):
    j = _get("https://api.open-meteo.com/v1/forecast", {
        "latitude": lat, "longitude": lon, "timezone": "Europe/Berlin", "forecast_days": 7,
        "wind_speed_unit": "kmh",
        "current": "temperature_2m,dew_point_2m,wind_speed_10m,wind_direction_10m,wind_gusts_10m,cloud_cover,"
                   "snow_depth,weather_code,is_day",
        "hourly": "temperature_2m,dew_point_2m,soil_temperature_0cm,wind_speed_10m,wind_direction_10m,"
                  "wind_gusts_10m,snowfall,snow_depth,freezing_level_height,cloud_cover,cloud_cover_low,"
                  "cloud_cover_mid,cloud_cover_high,precipitation,relative_humidity_2m,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum,"
                 "snowfall_sum,wind_gusts_10m_max,uv_index_max,sunrise,sunset",
    })
    j["_ts"] = time.time()
    return j


def fetch_air(lat, lon):
    j = _get("https://air-quality-api.open-meteo.com/v1/air-quality", {
        "latitude": lat, "longitude": lon, "timezone": "Europe/Berlin", "forecast_days": 2,
        "current": "european_aqi,pm2_5,pm10,ozone,nitrogen_dioxide,dust,uv_index",
        "hourly": "uv_index,pm2_5,dust",
    })
    j["_ts"] = time.time()
    return j


def hourly_rows(w, hours=48, start=None):
    """Open-Meteo-Stundenwerte als Liste von dicts ab jetzt."""
    h = (w or {}).get("hourly") or {}
    times = h.get("time") or []
    now = (start or datetime.now()).replace(minute=0, second=0, microsecond=0)
    out = []
    for i, t in enumerate(times):
        try:
            dt = datetime.fromisoformat(t)
        except Exception:
            continue
        if dt < now:
            continue
        out.append({k: (v[i] if isinstance(v, list) and i < len(v) else None) for k, v in h.items()} | {"dt": dt})
        if len(out) >= hours:
            break
    return out


def daily_rows(w):
    d = (w or {}).get("daily") or {}
    out = []
    for i, t in enumerate(d.get("time") or []):
        try:
            day = datetime.fromisoformat(t)
        except Exception:
            continue
        out.append({k: (v[i] if isinstance(v, list) and i < len(v) else None) for k, v in d.items()} | {"day": day})
    return out


def ice_risk(rows):
    """Glaette-Einschaetzung aus den naechsten 12 h: (stufe 0..3, text).
    Boden <= 0 Grad und (Niederschlag oder Taupunkt nahe Lufttemperatur = Reif/Nebelfrost)."""
    worst, why = 0, "keine Glätte erwartet"
    for r in rows[:12]:
        t, dp, soil = r.get("temperature_2m"), r.get("dew_point_2m"), r.get("soil_temperature_0cm")
        pr = r.get("precipitation") or 0
        if t is None:
            continue
        ground = soil if soil is not None else t
        if ground <= 0 and pr >= 0.1:
            lvl, txt = 3, "Glatteis/Schneeglätte möglich (%s Uhr)" % r["dt"].strftime("%H")
        elif ground <= 0 and dp is not None and t - dp <= 1.5:
            lvl, txt = 2, "Reifglätte möglich (%s Uhr)" % r["dt"].strftime("%H")
        elif ground <= 1 or t <= 1:
            lvl, txt = 1, "Bodenfrost – vereinzelt glatt"
        else:
            continue
        if lvl > worst:
            worst, why = lvl, txt
    return worst, why


PRECIP_KIND = {"rain": ("Regen", (110, 170, 255)), "snow": ("Schnee", (220, 232, 255)), "sleet": ("Schneeregen", (165, 205, 255)),
               "hail": ("Hagel", (205, 175, 255)), "freezing": ("Glatteisregen", (120, 215, 255))}


def kind_from_code(code, temp=None):
    """WMO-Wettercode (+ Temperatur) -> rain/snow/sleet/hail/freezing oder None (kein Niederschlag)."""
    try:
        c = int(code)
    except Exception:
        return None
    if c in (71, 73, 75, 77, 85, 86):
        return "snow"
    if c in (96, 99):
        return "hail"
    if c in (56, 57, 66, 67):
        return "freezing"
    if c in (51, 53, 55, 61, 63, 65, 80, 81, 82, 95):
        return "sleet" if (temp is not None and temp <= 1.0 and c not in (95,)) else "rain"
    return None


def precip_kind(w, hours=24):
    """Art des naechsten Niederschlags in den kommenden Stunden (die haeufigste) -> Schluessel oder None."""
    count = {}
    for r in hourly_rows(w, hours):
        if (r.get("precipitation") or 0) < 0.05 and (r.get("snowfall") or 0) <= 0:
            continue
        k = kind_from_code(r.get("weather_code"), r.get("temperature_2m"))
        if (r.get("snowfall") or 0) > 0 and k in (None, "rain", "sleet"):
            k = "snow" if (r.get("temperature_2m") or 0) <= 0.5 else "sleet"
        if k:
            count[k] = count.get(k, 0) + 1
    if not count:
        return None
    if "hail" in count:
        return "hail"                                      # Hagel immer zuerst nennen
    return max(count.items(), key=lambda kv: kv[1])[0]


def star_score(rows, moon_illum=0.0):
    """Sternsicht heute Nacht (20-02 Uhr): mittlere Wolkendecke + Mondlicht -> (0..100, Stunden-Wolken)."""
    now = datetime.now()
    start = now.replace(hour=20, minute=0, second=0, microsecond=0)
    if now.hour < 6:
        start -= timedelta(days=1)                       # nach Mitternacht: die laufende Nacht
    end = start + timedelta(hours=7)                     # 20-03 Uhr
    night = [r for r in rows if start <= r["dt"] < end and r["dt"] >= now.replace(minute=0, second=0, microsecond=0)]
    if not night:
        return None, []
    clouds = [(r["dt"], r.get("cloud_cover") or 0) for r in night]
    mean = sum(c for _t, c in clouds) / len(clouds)
    score = max(0, 100 - mean) * (1 - 0.45 * moon_illum)
    return int(round(score)), clouds


# ------------------------------------------------------------------ Regenradar (DWD WMS)
RADAR_PREF = ["Niederschlagsradar", "WN-Produkt", "RV-Produkt", "RADOLAN-RY", "RX-Produkt", "Radar"]
BASE_PREF = ["Warngebiete_Kreise", "Kreise", "Landkreise", "Warngebiete_Bundeslaender", "Bundeslaender", "Laender",
             "Natural_Earth_Map", "Warngebiete_Gemeinden"]
WMS = "https://maps.dwd.de/geoserver/dwd/wms"


def radar_caps():
    """Layer aus GetCapabilities waehlen (einmal am Tag). Namen kommen ohne 'dwd:'-Vorsatz."""
    c = _load("radar_caps.json")
    if c and c.get("v") == 2 and c.get("radar") and time.time() - c.get("_ts", 0) < 86400:
        return c
    xml = _get(WMS, {"service": "WMS", "version": "1.1.1", "request": "GetCapabilities"}, timeout=30, raw=True)
    s = xml.decode("utf-8", "ignore")
    names = re.findall(r"<Layer[^>]*>\s*<Name>([^<]+)</Name>\s*<Title>([^<]*)</Title>", s)
    allnames = [n for n, _t in names]
    bare = {n.split(":")[-1]: n for n in allnames}
    pick = lambda prefs: next((bare[p.split(":")[-1]] for p in prefs if p.split(":")[-1] in bare), None)
    radar = pick(RADAR_PREF)
    base = [bare[p.split(":")[-1]] for p in BASE_PREF if p.split(":")[-1] in bare][:2]
    times = []
    if radar:
        i = s.find("<Name>%s</Name>" % radar)
        blk = s[i:]
        nxt = blk.find("<Layer", 10)
        blk = blk[:nxt if nxt > 0 else 20000]
        m = re.search(r'<Extent[^>]*name="time"[^>]*>([^<]+)</Extent>', blk) or \
            re.search(r'<Dimension[^>]*name="time"[^>/]*>([^<]+)</Dimension>', blk)
        if m and m.group(1).strip():
            times = m.group(1).strip().split(",")
    c = {"v": 2, "_ts": time.time(), "radar": radar, "base": base, "time_extent": times[-3:] if times else [],
         "candidates": [n for n, t in names if re.search(r"radar|RADOLAN", n + t, re.I)][:20],
         "maps": [n for n in allnames if re.search(r"grenz|kreis|land|laender|gemeind|natural|staat|world|europ|deutschland",
                                                   n, re.I)][:40]}
    _save("radar_caps.json", c)
    _save("radar_info.json", c)
    return c


def _radar_times(caps, n=10, step=10):
    """Die letzten n Zeitpunkte (alle step min) bis jetzt minus 10 min (auf 5 min gerundet).
    Die Zeitangabe aus GetCapabilities ist bis zu 24 h alt gespeichert - sie bremst nur, wenn sie frisch ist."""
    from datetime import timezone
    now = datetime.now(timezone.utc) - timedelta(minutes=10)
    end = now.replace(minute=now.minute - now.minute % 5, second=0, microsecond=0)
    ext = caps.get("time_extent") or []
    if ext and time.time() - caps.get("_ts", 0) < 900:
        last = ext[-1].split("/")
        cand = last[1] if len(last) >= 2 else last[0]
        try:
            ext_end = datetime.fromisoformat(cand.replace("Z", "+00:00"))
            if ext_end < end:
                end = ext_end
        except Exception:
            pass
    return [end - timedelta(minutes=step * k) for k in range(n - 1, -1, -1)]


def radar_bbox(lat, lon, w_km=320, h_km=240):
    import math
    dlat = h_km / 2 / 111.0
    dlon = w_km / 2 / (111.0 * math.cos(math.radians(lat)))
    return lon - dlon, lat - dlat, lon + dlon, lat + dlat


def fetch_radar(lat, lon, size=(640, 480)):
    caps = radar_caps()
    if not caps.get("radar"):
        raise RuntimeError("kein Radar-Layer gefunden")
    bbox = ",".join("%.4f" % v for v in radar_bbox(lat, lon))
    common = {"service": "WMS", "version": "1.1.1", "request": "GetMap", "srs": "EPSG:4326", "bbox": bbox,
              "width": size[0], "height": size[1], "format": "image/png", "transparent": "true", "styles": ""}
    frames = []
    for t in _radar_times(caps):
        ts = t.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        name = "radar_%s.png" % t.strftime("%Y%m%d%H%M")
        p = _path(name)
        if not os.path.exists(p):
            try:
                data = _get(WMS, dict(common, layers=caps["radar"], time=ts), timeout=20, raw=True)
                if data[:4] != b"\x89PNG":
                    continue
                with open(p, "wb") as f:
                    f.write(data)
            except Exception as e:
                _err("radar_frame", e)
                continue
        frames.append({"time": t.isoformat(), "path": p})
    if not frames:                                       # Zeitangabe passt nicht -> wenigstens das aktuelle Bild
        from datetime import timezone
        p = _path("radar_now.png")
        try:
            data = _get(WMS, dict(common, layers=caps["radar"]), timeout=20, raw=True)
            if data[:4] == b"\x89PNG":
                with open(p, "wb") as f:
                    f.write(data)
                frames.append({"time": datetime.now(timezone.utc).isoformat(), "path": p})
            else:
                _err("radar_frame", RuntimeError(data[:200].decode("utf-8", "ignore")))
        except Exception as e:
            _err("radar_frame", e)
    base = None
    if caps.get("base"):
        bp = _path("radar_base_%s.png" % hashlib.md5(bbox.encode()).hexdigest()[:10])
        if not os.path.exists(bp):
            try:
                data = _get(WMS, dict(common, layers=",".join(caps["base"])), timeout=20, raw=True)
                if data[:4] == b"\x89PNG":
                    with open(bp, "wb") as f:
                        f.write(data)
            except Exception as e:
                _err("radar_base", e)
        base = bp if os.path.exists(bp) else None
    # alte Bilder aufraeumen (aelter als 3 h)
    try:
        for fn in os.listdir(CACHE):
            if fn.startswith("radar_2") and time.time() - os.path.getmtime(_path(fn)) > 3 * 3600:
                os.remove(_path(fn))
    except Exception:
        pass
    res = {"_ts": time.time(), "frames": frames, "base": base, "bbox": bbox, "layer": caps["radar"],
           "base_layers": caps.get("base")}
    _save("radar_info.json", dict(caps, last=res))
    return res


# ------------------------------------------------------------------ Webcams
# Neutral (Setup laeuft auch auf fremden PCs): Webcam-Karte rund um den eigenen Ort + Sternwarten-/Himmelscams.
# Eigene Cams: widget_config.json "webcams" oder geekmagic_app_config.json "widget" -> "webcams".
DEFAULT_CAMS = [
    {"name": "Webcams in deiner Nähe (Karte)", "url": "https://www.windy.com/-Webcams/webcams?{lat},{lon},10"},
]
# Himmel & Weltraum mit Vorschaubild (direkte Bild-Adressen, offiziell und frei abrufbar; geprueft 24.11.2026)
ASTRO_CAMS = [
    {"name": "Sonne live · Sonnenflecken (SDO)", "image": "https://soho.nascom.nasa.gov/data/realtime/hmi_igr/512/latest.jpg",
     "url": "https://soho.nascom.nasa.gov/data/realtime-images.html"},
    {"name": "Sonne im UV-Licht (SDO 193)", "image": "https://sdo.gsfc.nasa.gov/assets/img/latest/latest_512_0193.jpg",
     "url": "https://sdo.gsfc.nasa.gov/data/"},
    {"name": "Sonnenwind & Korona (SOHO C3)", "image": "https://soho.nascom.nasa.gov/data/realtime/c3/512/latest.jpg",
     "url": "https://soho.nascom.nasa.gov/data/realtime-images.html"},
    {"name": "Polarlicht-Vorhersage (NOAA)", "image": "https://services.swpc.noaa.gov/images/animations/ovation/north/latest.jpg",
     "url": "https://www.spaceweather.gov/products/aurora-30-minute-forecast"},
    {"name": "Zugspitze · Gipfel-Cam", "image": "https://www.foto-webcam.eu/webcam/zugspitze/current/1200.jpg",
     "url": "https://www.foto-webcam.eu/webcam/zugspitze/"},
]


def cam_image_path(cam):
    return _path("cam_%s.jpg" % hashlib.md5((cam.get("image") or "").encode()).hexdigest()[:12])


def fetch_cams(cams):
    from PIL import Image
    for cam in cams:
        url = cam.get("image")
        if not url:
            continue
        try:
            data = _get(url, timeout=15, raw=True)
            im = Image.open(io.BytesIO(data)).convert("RGB")
            im.thumbnail((640, 480))
            im.save(cam_image_path(cam), "JPEG", quality=88)
            DATA["cams"][url] = time.time()
        except Exception as e:
            _err("cam " + cam.get("name", "?"), e)


# ------------------------------------------------------------------ Tiefstpreise (CheapShark, USD)
def fetch_lowest(appids):
    cache = _load("lowest.json") or {}
    todo = [a for a in appids if str(a) not in cache or time.time() - cache[str(a)].get("_ts", 0) > 86400][:12]
    for aid in todo:
        try:
            lst = _get("https://www.cheapshark.com/api/1.0/games", {"steamAppID": aid}, timeout=12)
            gid = lst[0]["gameID"] if lst else None
            info = {"_ts": time.time()}
            if gid:
                g = _get("https://www.cheapshark.com/api/1.0/games", {"id": gid}, timeout=12)
                ce = (g or {}).get("cheapestPriceEver") or {}
                info.update(usd=ce.get("price"), date=ce.get("date"))
            cache[str(aid)] = info
            time.sleep(1.2)
        except Exception as e:
            _err("lowest", e)
            break
    _save("lowest.json", cache)
    DATA["lowest"] = cache


# ------------------------------------------------------------------ ISS (Woche), Polarlicht, Cover
def fetch_iss_week(lat, lon):
    import envdata
    ps = envdata.iss_passes(lat, lon, hours=7 * 24)
    if ps is None:
        return None
    out = [dict(p, start=p["start"].isoformat(), max_time=p["max_time"].isoformat(), end=p["end"].isoformat()) for p in ps]
    _save("iss_week.json", {"_ts": time.time(), "lat": lat, "lon": lon, "passes": out})
    return out


def fetch_kp():
    import envdata
    rows = envdata.kp_forecast() or []
    now = datetime.utcnow()
    out = []
    for r in rows:
        try:
            t = (r.get("t") or r.get("time")) if isinstance(r, dict) else None
            kp = r.get("kp") if isinstance(r, dict) else None
            if t and kp is not None:
                tt = t if isinstance(t, datetime) else datetime.fromisoformat(str(t).replace("Z", "").replace(" ", "T"))
                if tt.tzinfo is not None:
                    tt = tt.replace(tzinfo=None)
                if tt >= now - timedelta(hours=3):
                    out.append({"time": tt.isoformat(), "kp": float(kp)})
        except Exception:
            continue
    return out


def fetch_covers(items):
    """Cover der Wunschliste wie das Hauptskript ablegen (cache\\deals\\<md5(url)>.jpg)."""
    from PIL import Image
    ddir = os.path.join(DATA_DIR, "cache", "deals")
    n = 0
    for it in items:
        url = it.get("image")
        if not url:
            continue
        p = os.path.join(ddir, hashlib.md5(url.encode("utf-8")).hexdigest() + ".jpg")
        if os.path.exists(p):
            continue
        try:
            data = _get(url, timeout=15, raw=True)
            im = Image.open(io.BytesIO(data)).convert("RGB")
            im.thumbnail((480, 480))
            os.makedirs(ddir, exist_ok=True)
            im.save(p, "JPEG", quality=88)
            n += 1
            if n >= 8:
                break
            time.sleep(0.3)
        except Exception as e:
            _err("cover", e)


# ------------------------------------------------------------------ PC-Status
_NV = {"ok": None, "h": None}
_CPU_T = {"at": 0.0, "val": None, "src": None, "miss": 0}
# Windows liefert die CPU-Temperatur nicht von selbst: LibreHardwareMonitor muss laufen
# (WMI-Namespace root/LibreHardwareMonitor; alternativ dessen Webserver auf Port 8085).
_PS_CPU = ("$s=$null;foreach($n in 'root/LibreHardwareMonitor','root/OpenHardwareMonitor'){"
           "$s=Get-CimInstance -Namespace $n -ClassName Sensor -ErrorAction SilentlyContinue;if($s){break}};"
           "$s|?{$_.SensorType -eq 'Temperature' -and $_.Identifier -like '*cpu*'}|%{$_.Name+'|'+$_.Value}")


def _cpu_temp_web():
    import urllib.request
    with urllib.request.urlopen("http://127.0.0.1:8085/data.json", timeout=0.6) as r:
        root = json.loads(r.read().decode("utf-8", "replace"))
    found = []

    def walk(n, cpu=False):
        cpu = cpu or "cpu" in str(n.get("ImageURL", "")).lower()
        val = str(n.get("Value", ""))
        if cpu and "°C" in val:
            try:
                found.append((str(n.get("Text", "")), float(val.replace("°C", "").replace(",", ".").strip())))
            except ValueError:
                pass
        for c in n.get("Children") or []:
            walk(c, cpu)
    walk(root)
    return found


def _cpu_temp_wmi():
    import subprocess
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_CPU],
                         capture_output=True, text=True, timeout=8, creationflags=0x08000000)
    found = []
    for line in out.stdout.splitlines():
        name, _s, v = line.rpartition("|")
        try:
            found.append((name.strip(), float(v.replace(",", "."))))
        except ValueError:
            pass
    return found


def _pick_cpu(found):
    vals = [(n.lower(), v) for n, v in found if 5 < v < 120]
    for key in ("package", "tctl", "tdie", "core max", "core average"):
        for n, v in vals:
            if key in n:
                return v
    return max((v for _n, v in vals), default=None)


def cpu_temp():
    """CPU-Temperatur in °C oder None. Gefunden: alle 10 s; nicht gefunden: seltener nachsehen (bis 5 min)."""
    now = time.time()
    wait = 10 if _CPU_T["val"] is not None else min(300, 30 * (1 + _CPU_T["miss"]))
    if _CPU_T["at"] and now - _CPU_T["at"] < wait:
        return _CPU_T["val"]
    _CPU_T["at"] = now
    val = None
    if os.name == "nt":
        for src, fn in (("web", _cpu_temp_web), ("wmi", _cpu_temp_wmi)):
            try:
                val = _pick_cpu(fn())
            except Exception:
                val = None
            if val is not None:
                _CPU_T["src"] = src
                break
    _CPU_T["val"] = val
    _CPU_T["miss"] = 0 if val is not None else _CPU_T["miss"] + 1
    return val


def pc_status():
    out = {"_ts": time.time()}
    try:
        import psutil
        out["cpu"] = psutil.cpu_percent(interval=0.5)   # echtes Messfenster; ohne Intervall liefert Windows oft 0
        vm = psutil.virtual_memory()
        out["ram"] = vm.percent
        out["ram_used"] = vm.used / 1e9
        out["ram_total"] = vm.total / 1e9
        try:
            du = psutil.disk_usage("C:\\" if os.name == "nt" else "/")
            out["disk_free"] = du.free / 1e9
            out["disk_pct"] = du.percent
        except Exception:
            pass
        out["uptime_h"] = (time.time() - psutil.boot_time()) / 3600
    except Exception:
        pass
    try:
        out["cpu_temp"] = cpu_temp()
    except Exception:
        out["cpu_temp"] = None
    try:
        if _NV["ok"] is None:
            import pynvml
            pynvml.nvmlInit()
            _NV["h"] = pynvml.nvmlDeviceGetHandleByIndex(0)
            _NV["ok"] = True
        if _NV["ok"]:
            import pynvml
            h = _NV["h"]
            out["gpu_temp"] = pynvml.nvmlDeviceGetTemperature(h, 0)
            out["gpu"] = pynvml.nvmlDeviceGetUtilizationRates(h).gpu
            mem = pynvml.nvmlDeviceGetMemoryInfo(h)
            out["vram_used"], out["vram_total"] = mem.used / 1e9, mem.total / 1e9
            try:
                name = pynvml.nvmlDeviceGetName(h)
                out["gpu_name"] = name.decode() if isinstance(name, bytes) else name
            except Exception:
                pass
    except Exception:
        _NV["ok"] = False
    return out


def clock_status(ip, widget_only):
    if widget_only:
        return {"state": "aus", "text": "nicht benutzt (nur Widget)"}
    try:
        with socket.create_connection((ip, 80), timeout=1.5):
            return {"state": "ok", "text": "erreichbar (%s)" % ip}
    except Exception:
        return {"state": "fehler", "text": "keine Antwort (%s)" % ip}


# ------------------------------------------------------------------ Hintergrund
def tick(lat, lon, want=("weather", "air", "radar", "pc"), cams=None, appids=None, clock=None, covers=None):
    """Startet hoechstens einen Hintergrund-Abruf; erledigt nur, was faellig ist."""
    if _STATE["busy"]:
        return
    _STATE["busy"] = True

    def work():
        try:
            if "pc" in want and _due("pc", 4):
                DATA["pc"] = pc_status()
                _STATE["last"]["pc"] = time.time()
            if clock and _due("clock", 60):
                DATA["clock"] = clock_status(*clock)
                _STATE["last"]["clock"] = time.time()
            if "weather" in want and _due("weather", 900):
                _STATE["last"]["weather"] = time.time()
                try:
                    DATA["weather"] = fetch_weather(lat, lon)
                    _save("weather.json", DATA["weather"])
                except Exception as e:
                    _err("weather", e)
                    DATA["weather"] = DATA["weather"] or _load("weather.json")
            if "air" in want and _due("air", 1800):
                _STATE["last"]["air"] = time.time()
                try:
                    DATA["air"] = fetch_air(lat, lon)
                    _save("air.json", DATA["air"])
                except Exception as e:
                    _err("air", e)
                    DATA["air"] = DATA["air"] or _load("air.json")
            if "radar" in want and _due("radar", 300):
                _STATE["last"]["radar"] = time.time()
                try:
                    DATA["radar"] = fetch_radar(lat, lon)
                except Exception as e:
                    _err("radar", e)
                    info = _load("radar_info.json") or {}
                    info["error"] = DATA["errors"].get("radar")
                    _save("radar_info.json", info)
            if cams and _due("cams", 120):
                _STATE["last"]["cams"] = time.time()
                fetch_cams(cams)
            if "sky" in want and _due("iss", 6 * 3600):
                _STATE["last"]["iss"] = time.time()
                try:
                    DATA["iss"] = fetch_iss_week(lat, lon)
                except Exception as e:
                    _err("iss", e)
            if "sky" in want and _due("kp", 3600):
                _STATE["last"]["kp"] = time.time()
                try:
                    DATA["kp"] = fetch_kp()
                except Exception as e:
                    _err("kp", e)
            if covers and _due("covers", 1800):
                _STATE["last"]["covers"] = time.time()
                fetch_covers(covers)
            if appids and _due("lowest", 3600):
                _STATE["last"]["lowest"] = time.time()
                fetch_lowest(appids)
        except Exception as e:
            _err("tick", e)
        finally:
            _STATE["busy"] = False
    threading.Thread(target=work, name="widgetdata", daemon=True).start()


def warm_from_cache():
    """Beim Start: letzte Werte sofort zeigen, bis frische da sind."""
    DATA["weather"] = DATA["weather"] or _load("weather.json")
    DATA["air"] = DATA["air"] or _load("air.json")
    DATA["lowest"] = DATA["lowest"] or (_load("lowest.json") or {})
    iss = _load("iss_week.json") or {}
    if iss.get("passes") is not None and time.time() - iss.get("_ts", 0) < 12 * 3600:
        DATA["iss"] = iss["passes"]
    info = _load("radar_info.json") or {}
    if info.get("last") and not DATA["radar"]:
        DATA["radar"] = info["last"]
