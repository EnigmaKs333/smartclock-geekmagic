# -*- coding: utf-8 -*-
"""
envdata.py - Zusatzdaten fuer SmartClock (Uhr + Desktop-Widget), mit Datei-Cache unter cache\\:

  air(lat, lon)            Luftqualitaet (Europaeischer AQI, Feinstaub) + UV-Index heute   (Open-Meteo, 60 min)
  aurora(now)              Polarlicht-Chance aus dem Kp-Vorhersage-Index der NOAA            (3 h)
  iss_passes(lat, lon)     sichtbare ISS-Ueberfluege der naechsten 24 h                      (Bahndaten CelesTrak, 12 h)
  hints(lat, lon, state)   alles Auffaellige als kurze Hinweisliste fuer die Widget-Seite "Hinweise"

Jede Quelle darf ausfallen: dann gibt es einfach keinen Hinweis. ISS braucht das Paket sgp4
(py -m pip install sgp4, steht in install_winrt_media_deps.bat).
"""
import json
import math
import os
import time
from datetime import datetime, timedelta, timezone

try:
    from sc_paths import DATA_DIR
except Exception:
    DATA_DIR = os.path.dirname(os.path.abspath(__file__))

CACHE = os.path.join(DATA_DIR, "cache")
UA = {"User-Agent": "SmartClock-Desktop/1.0 (private Wetteruhr)"}


# ------------------------------------------------------------------ Cache-Helfer
def _cached(name, max_age, fetch):
    """Datei-Cache: frische Daten aus cache/<name>, sonst fetch(); bei Fehler alte Daten (bis 3x max_age)."""
    path = os.path.join(CACHE, name)
    old = None
    try:
        with open(path, "r", encoding="utf-8") as f:
            old = json.load(f)
        if time.time() - old.get("_ts", 0) < max_age:
            return old.get("data")
    except Exception:
        pass
    try:
        data = fetch()
        os.makedirs(CACHE, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"_ts": time.time(), "data": data}, f)
        os.replace(tmp, path)
        return data
    except Exception:
        if old and time.time() - old.get("_ts", 0) < 3 * max_age:
            return old.get("data")
        return None


def _get(url, params=None, timeout=10, text=False):
    import requests
    r = requests.get(url, params=params, headers=UA, timeout=timeout)
    r.raise_for_status()
    return r.text if text else r.json()


# ------------------------------------------------------------------ Luft + UV
AQI_TEXT = [(20, "sehr gut"), (40, "gut"), (60, "mäßig"), (80, "schlecht"), (100, "sehr schlecht"), (999, "extrem schlecht")]


def air(lat, lon):
    def fetch():
        j = _get("https://air-quality-api.open-meteo.com/v1/air-quality",
                 {"latitude": lat, "longitude": lon, "current": "european_aqi,pm2_5,pm10,uv_index",
                  "hourly": "uv_index", "forecast_days": 1, "timezone": "Europe/Berlin"})
        cur = j.get("current") or {}
        hrs = j.get("hourly") or {}
        uv = [(t, v) for t, v in zip(hrs.get("time") or [], hrs.get("uv_index") or []) if v is not None]
        tmax, vmax = max(uv, key=lambda x: x[1]) if uv else (None, None)
        return {"aqi": cur.get("european_aqi"), "pm25": cur.get("pm2_5"), "pm10": cur.get("pm10"),
                "uv_now": cur.get("uv_index"), "uv_max": vmax, "uv_max_time": (tmax or "")[-5:]}
    return _cached("air_quality.json", 3600, fetch)


def aqi_text(v):
    for limit, t in AQI_TEXT:
        if v is not None and v <= limit:
            return t
    return "?"


# ------------------------------------------------------------------ Polarlicht (NOAA Kp-Vorhersage)
def kp_forecast():
    def fetch():
        j = _get("https://services.swpc.noaa.gov/products/noaa-planetary-k-index-forecast.json")
        rows = []
        if j and isinstance(j[0], list):                 # [["time_tag","kp","observed","noaa_scale"], ...]
            head = j[0]
            for r in j[1:]:
                rows.append(dict(zip(head, r)))
        else:                                            # neueres Format: Liste von Objekten
            rows = list(j or [])
        out = []
        for r in rows:
            try:
                out.append({"t": str(r.get("time_tag")).replace(" ", "T")[:19], "kp": float(r.get("kp")),
                            "kind": r.get("observed") or r.get("kind") or ""})
            except Exception:
                continue
        return out
    return _cached("kp_forecast.json", 3 * 3600, fetch)


def aurora(now=None, lat=51.3):
    """Hoechster vorhergesagter Kp in den naechsten 24 h waehrend der Dunkelheit (18-6 Uhr Ortszeit).
    Mitteldeutschland (~51 Grad N): ab Kp 6 tief im Norden mit Kamera, ab Kp 7 oft mit blossem Auge.
    -> None oder {"kp", "when", "level"}"""
    rows = kp_forecast() or []
    now = (now or datetime.now()).astimezone()
    best = None
    for r in rows:
        try:
            t = datetime.fromisoformat(r["t"]).replace(tzinfo=timezone.utc).astimezone()
        except Exception:
            continue
        if not (now - timedelta(hours=3) <= t <= now + timedelta(hours=24)):
            continue
        if not (t.hour >= 18 or t.hour < 6):
            continue
        if best is None or r["kp"] > best["kp"]:
            best = {"kp": r["kp"], "when": t}
    need = 6.0 if lat < 55 else 5.0
    if not best or best["kp"] < need:
        return None
    best["level"] = "wahrscheinlich" if best["kp"] >= need + 1 else "möglich"
    return best


# ------------------------------------------------------------------ ISS
def _iss_tle():
    def fetch():
        txt = _get("https://celestrak.org/NORAD/elements/gp.php", {"CATNR": 25544, "FORMAT": "TLE"}, text=True)
        lines = [l.strip() for l in txt.splitlines() if l.strip()]
        l1 = next(l for l in lines if l.startswith("1 "))
        l2 = next(l for l in lines if l.startswith("2 "))
        return [l1, l2]
    return _cached("iss_tle.json", 12 * 3600, fetch)


def _gmst(jd):
    return math.radians((280.46061837 + 360.98564736629 * (jd - 2451545.0)) % 360)


def _sun_unit(t_utc):
    """Richtung zur Sonne (aequatorial, geozentrisch) als Einheitsvektor."""
    import astro
    T = (astro._jd(t_utc) - 2451545.0) / 36525.0
    ex, ey, ez = astro._helio("Erde", T)
    ra, dec = astro._radec_from_ecl(-ex, -ey, -ez)
    return math.cos(dec) * math.cos(ra), math.cos(dec) * math.sin(ra), math.sin(dec)


def iss_passes(lat, lon, now=None, hours=24, tle=None, min_alt=10.0):
    """Sichtbare Ueberfluege: ISS ueber min_alt, von der Sonne beschienen, Beobachter im Dunkeln (Sonne < -6 Grad).
    -> Liste {start, max_time, end (lokal), max_alt, from_dir, to_dir, bright}"""
    try:
        from sgp4.api import Satrec, jday
    except Exception:
        return None                                   # Paket fehlt
    import astro
    tle = tle or _iss_tle()
    if not tle:
        return None
    sat = Satrec.twoline2rv(tle[0], tle[1])
    now = (now or datetime.now()).astimezone()
    la, lo = math.radians(lat), math.radians(lon)
    a, e2, h = 6378.137, 0.00669438, 0.2
    N = a / math.sqrt(1 - e2 * math.sin(la) ** 2)
    ox, oy, oz = (N + h) * math.cos(la) * math.cos(lo), (N + h) * math.cos(la) * math.sin(lo), (N * (1 - e2) + h) * math.sin(la)
    passes, cur = [], None
    t = now.astimezone(timezone.utc)
    end = t + timedelta(hours=hours)
    step = timedelta(seconds=20)
    while t <= end:
        jd, fr = jday(t.year, t.month, t.day, t.hour, t.minute, t.second + t.microsecond / 1e6)
        err, r, _v = sat.sgp4(jd, fr)
        if err == 0:
            th = _gmst(jd + fr)
            c, s = math.cos(th), math.sin(th)
            px, py, pz = ox * c - oy * s, ox * s + oy * c, oz            # Beobachter im Inertialsystem
            rx, ry, rz = r[0] - px, r[1] - py, r[2] - pz
            lst = th + lo
            S = math.sin(la) * math.cos(lst) * rx + math.sin(la) * math.sin(lst) * ry - math.cos(la) * rz
            E = -math.sin(lst) * rx + math.cos(lst) * ry
            Z = math.cos(la) * math.cos(lst) * rx + math.cos(la) * math.sin(lst) * ry + math.sin(la) * rz
            rng = math.sqrt(rx * rx + ry * ry + rz * rz)
            alt = math.degrees(math.asin(Z / rng))
            az = math.degrees(math.atan2(E, -S)) % 360
            if alt >= min_alt:
                sx, sy, sz = _sun_unit(t)
                dot = r[0] * sx + r[1] * sy + r[2] * sz
                perp = math.sqrt(max(0.0, r[0] ** 2 + r[1] ** 2 + r[2] ** 2 - dot * dot))
                lit = dot > 0 or perp > 6371.0                             # nicht im Erdschatten
                dark = astro.sun_altitude(lat, lon, t) < -6
                if cur is None:
                    cur = {"start": t, "from_az": az, "max_alt": alt, "max_time": t, "visible": False}
                if alt > cur["max_alt"]:
                    cur["max_alt"], cur["max_time"] = alt, t
                cur["end"], cur["to_az"] = t, az
                cur["visible"] = cur["visible"] or (lit and dark)
            elif cur is not None:
                if cur["visible"]:
                    passes.append(cur)
                cur = None
        t += step
    out = []
    for p in passes:
        out.append({"start": p["start"].astimezone(), "max_time": p["max_time"].astimezone(),
                    "end": p["end"].astimezone(), "max_alt": round(p["max_alt"]),
                    "from_dir": astro.compass(p["from_az"]), "to_dir": astro.compass(p["to_az"]),
                    "bright": p["max_alt"] >= 40})
    return out


def iss_cached(lat, lon):
    """ISS-Ueberfluege hoechstens alle 30 min neu rechnen (dauert ~1 s)."""
    path = os.path.join(CACHE, "iss_passes.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            c = json.load(f)
        if time.time() - c["_ts"] < 1800 and abs(c["lat"] - lat) < 0.05 and abs(c["lon"] - lon) < 0.05:
            return [dict(p, start=datetime.fromisoformat(p["start"]), max_time=datetime.fromisoformat(p["max_time"]),
                         end=datetime.fromisoformat(p["end"])) for p in c["passes"]]
    except Exception:
        pass
    ps = iss_passes(lat, lon)
    if ps is None:
        return None
    try:
        os.makedirs(CACHE, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"_ts": time.time(), "lat": lat, "lon": lon,
                       "passes": [dict(p, start=p["start"].isoformat(), max_time=p["max_time"].isoformat(),
                                       end=p["end"].isoformat()) for p in ps]}, f)
    except Exception:
        pass
    return ps


def iss_text(p):
    return "ISS %s Uhr, %s → %s, %s" % (p["start"].strftime("%H:%M"), p["from_dir"], p["to_dir"],
                                         "sehr hell" if p["bright"] else "max. %d°" % p["max_alt"])


# ------------------------------------------------------------------ Hinweisliste
def hints(lat, lon, weather=None, now=None):
    """Kurze Hinweise, nur wenn etwas auffaellig ist. -> Liste (kind, text), wichtigste zuerst.
    weather = Widget-Wetter aus widget_state.json (frost, storm)."""
    now = (now or datetime.now()).astimezone()
    out = []
    w = weather or {}
    if w.get("frost"):
        out.append(("frost", w["frost"]))
    if w.get("storm"):
        out.append(("storm", w["storm"]))
    try:
        au = aurora(now, lat)
        if au:
            out.append(("aurora", "Polarlicht %s (Kp %.0f, %s Uhr) – Blick nach Norden" %
                        (au["level"], au["kp"], au["when"].strftime("%H"))))
    except Exception:
        pass
    try:
        ps = iss_cached(lat, lon) or []
        nxt = [p for p in ps if p["end"] > now and p["start"] < now + timedelta(hours=12)]
        if nxt:
            out.append(("iss", iss_text(nxt[0])))
    except Exception:
        pass
    try:
        a = air(lat, lon) or {}
        if a.get("uv_max") is not None and a["uv_max"] >= 6 and now.hour < 17:
            out.append(("uv", "UV-Index bis %.0f um %s Uhr – Sonnenschutz" % (a["uv_max"], a.get("uv_max_time") or "?")))
        if a.get("aqi") is not None and a["aqi"] > 60:
            out.append(("air", "Luftqualität %s (Index %d)" % (aqi_text(a["aqi"]), a["aqi"])))
    except Exception:
        pass
    return out


if __name__ == "__main__":
    lat, lon = 51.1634, 10.4477
    print("Luft/UV:", air(lat, lon))
    print("Polarlicht:", aurora(lat=lat))
    ps = iss_passes(lat, lon)
    print("ISS:", "Paket sgp4 fehlt" if ps is None else ([iss_text(p) for p in ps] or "kein sichtbarer Überflug in 24 h"))
    print("Hinweise:", hints(lat, lon))
    try:
        input("\nEnter zum Beenden ...")
    except EOFError:
        pass
