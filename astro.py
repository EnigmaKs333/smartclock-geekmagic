# -*- coding: utf-8 -*-
"""
astro.py - Himmel heute fuer SmartClock (Uhr + Desktop-Widget), rein lokal, ohne Pakete/Internet.

  moon(now)                    -> Phase, Beleuchtung, Name, naechster Voll-/Neumond
  sun_altitude(lat, lon, t)    -> Hoehe der Sonne in Grad
  is_dark(lat, lon, now)       -> True, wenn die Sonne unter -3 Grad steht (Abend/Nacht)
  planets_tonight(lat, lon, now) -> sichtbare helle Planeten heute Abend/Nacht mit Richtung und bester Zeit
  meteor_showers(now)          -> aktive / naechste Meteorstroeme (Maximum, ZHR)
  sky_summary(lat, lon, now)   -> alles zusammen fuer die Anzeige

Planeten: Keplersche Naeherungselemente (JPL, E. M. Standish, gueltig 1800-2050), Genauigkeit
im Bereich von Bogenminuten - mehr als genug fuer "steht im Suedosten, gut sichtbar ab 19 Uhr".
"""
import math
import time
from datetime import datetime, timedelta, timezone

# ------------------------------------------------------------------ Mond
SYNODIC_MONTH = 29.530588853
_NEW_MOON_REF = datetime(2000, 1, 6, 18, 14, tzinfo=timezone.utc)


def _utc(now=None):
    now = now or datetime.now()
    if now.tzinfo is None:
        now = now.astimezone()
    return now.astimezone(timezone.utc)


def moon_phase_name(p):
    for limit, name in ((0.03, "Neumond"), (0.22, "Zunehmende Sichel"), (0.28, "Erstes Viertel"),
                        (0.47, "Zunehmender Mond"), (0.53, "Vollmond"), (0.72, "Abnehmender Mond"),
                        (0.78, "Letztes Viertel"), (0.97, "Abnehmende Sichel")):
        if p < limit:
            return name
    return "Neumond"


def moon(now=None):
    days = (_utc(now) - _NEW_MOON_REF).total_seconds() / 86400
    phase = (days % SYNODIC_MONTH) / SYNODIC_MONTH
    illum = (1 - math.cos(2 * math.pi * phase)) / 2
    to_full = ((0.5 - phase) % 1) * SYNODIC_MONTH
    to_new = ((1.0 - phase) % 1) * SYNODIC_MONTH
    nxt = ("Vollmond", to_full) if to_full <= to_new else ("Neumond", to_new)
    return {"phase": phase, "illum": illum, "name": moon_phase_name(phase),
            "next": nxt[0], "next_days": nxt[1]}


def when_text(days):
    if days < 1:
        return "heute"
    if days < 2:
        return "morgen"
    return "in %d Tagen" % int(days)


# ------------------------------------------------------------------ Meteorstroeme (Maximum Monat, Tag, ZHR, aktiv von/bis)
SHOWERS = [
    ("Quadrantiden", 1, 3, 110, (12, 28), (1, 12)),
    ("Lyriden", 4, 22, 18, (4, 14), (4, 30)),
    ("Eta-Aquariiden", 5, 6, 50, (4, 19), (5, 28)),
    ("Delta-Aquariiden", 7, 30, 25, (7, 12), (8, 23)),
    ("Perseiden", 8, 12, 100, (7, 17), (8, 24)),
    ("Draconiden", 10, 8, 10, (10, 6), (10, 10)),
    ("Orioniden", 10, 21, 20, (10, 2), (11, 7)),
    ("Leoniden", 11, 17, 15, (11, 6), (11, 30)),
    ("Geminiden", 12, 14, 150, (12, 4), (12, 20)),
    ("Ursiden", 12, 22, 10, (12, 17), (12, 26)),
]


def _date_in_year(year, md):
    return datetime(year, md[0], md[1])


def meteor_showers(now=None):
    """-> {'active': [...], 'next': {...}} ; Eintraege: name, peak (date), days (bis Maximum), zhr."""
    now = (now or datetime.now()).replace(tzinfo=None)
    today = datetime(now.year, now.month, now.day)
    active, upcoming = [], []
    for name, m, d, zhr, start, end in SHOWERS:
        for y in (today.year - 1, today.year, today.year + 1):
            peak = datetime(y, m, d)
            s = _date_in_year(y if start[0] <= m else y - 1, start)
            e = _date_in_year(y if end[0] >= m else y + 1, end)
            item = {"name": name, "peak": peak, "days": (peak - today).days, "zhr": zhr}
            if s <= today <= e:
                active.append(item)
            if peak >= today:
                upcoming.append(item)
    upcoming.sort(key=lambda i: i["peak"])
    active.sort(key=lambda i: abs(i["days"]))
    return {"active": active, "next": upcoming[0] if upcoming else None}


# ------------------------------------------------------------------ Planeten (Standish, J2000 + Rate/Jahrhundert)
# a [AE], e, I, L, Laenge Perihel, Laenge aufst. Knoten [Grad]
_ELEM = {
    "Merkur": ((0.38709927, 0.20563593, 7.00497902, 252.25032350, 77.45779628, 48.33076593),
               (0.00000037, 0.00001906, -0.00594749, 149472.67411175, 0.16047689, -0.12534081)),
    "Venus": ((0.72333566, 0.00677672, 3.39467605, 181.97909950, 131.60246718, 76.67984255),
              (0.00000390, -0.00004107, -0.00078890, 58517.81538729, 0.00268329, -0.27769418)),
    "Erde": ((1.00000261, 0.01671123, -0.00001531, 100.46457166, 102.93768193, 0.0),
             (0.00000562, -0.00004392, -0.01294668, 35999.37244981, 0.32327364, 0.0)),
    "Mars": ((1.52371034, 0.09339410, 1.84969142, -4.55343205, -23.94362959, 49.55953891),
             (0.00001847, 0.00007882, -0.00813131, 19140.30268499, 0.44441088, -0.29257343)),
    "Jupiter": ((5.20288700, 0.04838624, 1.30439695, 34.39644051, 14.72847983, 100.47390909),
                (-0.00011607, -0.00013253, -0.00183714, 3034.74612775, 0.21252668, 0.20469106)),
    "Saturn": ((9.53667594, 0.05386179, 2.48599187, 49.95424423, 92.59887831, 113.66242448),
               (-0.00125060, -0.00050991, 0.00193609, 1222.49362201, -0.41897216, -0.28867794)),
    "Uranus": ((19.18916464, 0.04725744, 0.77263783, 313.23810451, 170.95427630, 74.01692503),
               (-0.00196176, -0.00004397, -0.00242939, 428.48202785, 0.40805281, 0.04240589)),
    "Neptun": ((30.06992276, 0.00859048, 1.77004347, -55.12002969, 44.96476227, 131.78422574),
               (0.00026291, 0.00005105, 0.00035372, 218.45945325, -0.32241464, -0.00508664)),
}
SOLAR_ORDER = ["Merkur", "Venus", "Erde", "Mars", "Jupiter", "Saturn", "Uranus", "Neptun"]


def solar_positions(t_utc):
    """Heliozentrische Lage aller Planeten (x, y in AE, Ekliptik) - fuer die Sonnensystem-Animation."""
    T = (_jd(t_utc) - 2451545.0) / 36525.0
    out = {}
    for n in SOLAR_ORDER:
        x, y, _z = _helio(n, T)
        out[n] = (x, y, _ELEM[n][0][0])
    return out
# grobe Helligkeit fuer die Reihenfolge (kleiner = heller) und Mindesthoehe ueber dem Horizont
_PLANET_RANK = {"Venus": 0, "Jupiter": 1, "Mars": 2, "Saturn": 3, "Merkur": 4}
_MIN_ALT = {"Venus": 5, "Jupiter": 8, "Mars": 10, "Saturn": 10, "Merkur": 6}
_OBL = math.radians(23.43928)


def _jd(t_utc):
    return t_utc.timestamp() / 86400.0 + 2440587.5


def _helio(name, T):
    el, rate = _ELEM[name]
    a, e, I, L, wbar, node = [el[i] + rate[i] * T for i in range(6)]
    w = wbar - node
    M = math.radians((L - wbar) % 360)
    E = M + e * math.sin(M)
    for _ in range(8):
        E -= (E - e * math.sin(E) - M) / (1 - e * math.cos(E))
    xp = a * (math.cos(E) - e)
    yp = a * math.sqrt(1 - e * e) * math.sin(E)
    w, node, I = math.radians(w), math.radians(node), math.radians(I)
    cw, sw, cO, sO, cI, sI = math.cos(w), math.sin(w), math.cos(node), math.sin(node), math.cos(I), math.sin(I)
    x = (cw * cO - sw * sO * cI) * xp + (-sw * cO - cw * sO * cI) * yp
    y = (cw * sO + sw * cO * cI) * xp + (-sw * sO + cw * cO * cI) * yp
    z = (sw * sI) * xp + (cw * sI) * yp
    return x, y, z


def _radec_from_ecl(x, y, z):
    xe = x
    ye = y * math.cos(_OBL) - z * math.sin(_OBL)
    ze = y * math.sin(_OBL) + z * math.cos(_OBL)
    ra = math.atan2(ye, xe)
    dec = math.atan2(ze, math.hypot(xe, ye))
    return ra, dec


def _altaz(ra, dec, lat, lon, t_utc):
    jd = _jd(t_utc)
    gmst = (280.46061837 + 360.98564736629 * (jd - 2451545.0)) % 360
    ha = math.radians((gmst + lon) % 360) - ra
    la = math.radians(lat)
    sin_alt = math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(ha)
    alt = math.asin(max(-1, min(1, sin_alt)))
    az = math.atan2(-math.sin(ha) * math.cos(dec),
                    math.cos(la) * math.sin(dec) - math.sin(la) * math.cos(dec) * math.cos(ha))
    return math.degrees(alt), math.degrees(az) % 360


def body_altaz(name, lat, lon, t_utc):
    T = (_jd(t_utc) - 2451545.0) / 36525.0
    ex, ey, ez = _helio("Erde", T)
    if name == "Sonne":
        gx, gy, gz = -ex, -ey, -ez
    else:
        px, py, pz = _helio(name, T)
        gx, gy, gz = px - ex, py - ey, pz - ez
    ra, dec = _radec_from_ecl(gx, gy, gz)
    return _altaz(ra, dec, lat, lon, t_utc)


def sun_altitude(lat, lon, now=None):
    return body_altaz("Sonne", lat, lon, _utc(now))[0]


def is_dark(lat, lon, now=None, limit=-3.0):
    return sun_altitude(lat, lon, now) < limit


COMPASS = ["N", "NO", "O", "SO", "S", "SW", "W", "NW"]


def compass(az):
    return COMPASS[int((az + 22.5) % 360 // 45)]


def planets_tonight(lat, lon, now=None, until_hour=1):
    """Helle Planeten, die zwischen jetzt (bzw. Ende der Daemmerung) und until_hour Uhr gut stehen.
    -> Liste {name, az, dir, alt, best (datetime lokal), rank}, hellste zuerst."""
    now = (now or datetime.now()).astimezone()
    end = now.replace(hour=until_hour, minute=0, second=0, microsecond=0)
    if end <= now:
        end += timedelta(days=1)
    if (end - now).total_seconds() > 16 * 3600:      # tagsueber: Blick auf den kommenden Abend
        start = now
    else:
        start = now
    out = []
    for name in ("Venus", "Jupiter", "Mars", "Saturn", "Merkur"):
        best = None
        t = start
        while t <= end:
            tu = t.astimezone(timezone.utc)
            if body_altaz("Sonne", lat, lon, tu)[0] < -8:
                alt, az = body_altaz(name, lat, lon, tu)
                if alt >= _MIN_ALT[name] and (best is None or alt > best[0]):
                    best = (alt, az, t)
            t += timedelta(minutes=20)
        if best:
            # Richtung "jetzt bzw. sobald es dunkel ist": erster sichtbarer Zeitpunkt
            first = None
            t = start
            while t <= end:
                tu = t.astimezone(timezone.utc)
                if body_altaz("Sonne", lat, lon, tu)[0] < -8:
                    alt, az = body_altaz(name, lat, lon, tu)
                    if alt >= _MIN_ALT[name]:
                        first = (alt, az, t)
                        break
                t += timedelta(minutes=20)
            alt, az, t0 = first or best
            out.append({"name": name, "alt": round(alt), "az": round(az), "dir": compass(az),
                        "from": t0, "best": best[2], "best_alt": round(best[0]), "rank": _PLANET_RANK[name]})
    out.sort(key=lambda p: p["rank"])
    return out


def sky_summary(lat, lon, now=None):
    now = now or datetime.now()
    return {"moon": moon(now), "planets": planets_tonight(lat, lon, now), "showers": meteor_showers(now),
            "dark": is_dark(lat, lon, now)}


def shower_text(sh, short=False):
    """'Geminiden in 20 Tagen' / 'Geminiden heute Nacht' / 'Leoniden aktiv'."""
    if not sh:
        return ""
    a = sh.get("active") or []
    if a and abs(a[0]["days"]) <= 1:
        return "%s %s" % (a[0]["name"], "heute Nacht" if a[0]["days"] == 0 else
                          ("morgen Nacht" if a[0]["days"] == 1 else "gestern Max."))
    n = sh.get("next")
    if not n:
        return ""
    if a and a[0]["days"] < 0:          # Maximum vorbei, aber noch aktiv -> lieber das naechste nennen
        pass
    if n["days"] <= 1:
        return "%s %s" % (n["name"], "heute Nacht" if n["days"] == 0 else "morgen Nacht")
    return "%s in %d Tagen" % (n["name"], n["days"]) if short else \
        "%s in %d Tagen (bis %d/h)" % (n["name"], n["days"], n["zhr"])


# ------------------------------------------------------------------ Seltene Ereignisse + Erklaerungen
# Finsternisse mit Sichtbarkeit in Deutschland (Quellen: NASA/GSFC ueber AGfDK, timeanddate, sterngucker.de;
# Zeiten = Maximum, Ortszeit). Sonnenfinsternis 2027: Werte fuer die Mitte Deutschlands (Mitte Deutschlands).
RARE = [
    ("2027-02-20 23:14", "Halbschatten-Mondfinsternis", "lunar_pen",
     "Der Mond streift nur den Halbschatten der Erde und wirkt etwas grauer. Mit blossem Auge kaum zu sehen."),
    ("2027-08-02 11:08", "Partielle Sonnenfinsternis", "solar",
     "Der Mond schiebt sich vor ca. 40 % der Sonne (ca. 10:05-12:10 Uhr). Nur mit Finsternisbrille hinsehen!"),
    ("2028-01-12 04:14", "Partielle Mondfinsternis", "lunar_part",
     "Der Mond beruehrt den Kernschatten der Erde nur am Rand - eine kleine dunkle Delle."),
    ("2028-12-31 16:53", "Totale Mondfinsternis", "lunar_total",
     "Blutmond zu Silvester: Der Mond liegt ganz im Erdschatten und leuchtet kupferrot. Totalitaet kurz nach Mondaufgang."),
    ("2029-06-26 03:23", "Totale Mondfinsternis", "lunar_total",
     "Der Mond wird kupferrot, geht bei uns aber waehrend der Totalitaet unter - freie Sicht nach Suedwesten noetig."),
    ("2029-12-20 22:43", "Totale Mondfinsternis", "lunar_total",
     "Blutmond hoch am Abendhimmel - in Deutschland perfekt zu sehen."),
    ("2030-06-15 18:34", "Partielle Mondfinsternis", "lunar_part",
     "Etwa die Haelfte des Mondes taucht in den Erdschatten ein."),
]

SHOWER_INFO = {
    "Quadrantiden": "Kurzes, kraeftiges Maximum von wenigen Stunden. Herkunft: Asteroid 2003 EH1.",
    "Lyriden": "Einer der aeltesten bekannten Stroeme, Staub des Kometen Thatcher.",
    "Eta-Aquariiden": "Staub des Halleyschen Kometen, bei uns nur tief am Morgenhimmel.",
    "Delta-Aquariiden": "Schwacher Sommerstrom, am besten in der zweiten Nachthaelfte.",
    "Perseiden": "Staubspur des Kometen Swift-Tuttle - der bekannteste Sommerstrom mit vielen schnellen Sternschnuppen.",
    "Draconiden": "Meist schwach, am besten am fruehen Abend. Komet Giacobini-Zinner.",
    "Orioniden": "Der zweite Strom aus Staub des Halleyschen Kometen, sehr schnelle Meteore.",
    "Leoniden": "Sehr schnelle Meteore vom Kometen Tempel-Tuttle, etwa alle 33 Jahre manchmal Meteorstuerme.",
    "Geminiden": "Staub des Asteroiden Phaethon verglueht in der Luft - der staerkste Strom des Jahres, oft helle, langsame Meteore.",
    "Ursiden": "Kleiner Strom kurz vor Weihnachten, Staub des Kometen Tuttle.",
}
TIP = "Tipp: weg von Lichtern, 20 Min. an die Dunkelheit gewoehnen, den ganzen Himmel ueberblicken."

# Ausfuehrlichere Angaben fuers Detailfenster des Widgets
SHOWER_BEST = {
    "Quadrantiden": "Beste Zeit: 2-6 Uhr morgens, Blick nach Nordosten.",
    "Lyriden": "Beste Zeit: nach Mitternacht bis zur Dämmerung, Radiant in der Leier (Osten).",
    "Eta-Aquariiden": "Beste Zeit: ca. 3:30 Uhr bis zur Dämmerung, tief im Osten.",
    "Delta-Aquariiden": "Beste Zeit: 1-4 Uhr, Blick nach Süden.",
    "Perseiden": "Beste Zeit: ab 23 Uhr, am stärksten gegen Morgen. Radiant im Nordosten.",
    "Draconiden": "Beste Zeit: früher Abend (19-23 Uhr), Blick nach Norden.",
    "Orioniden": "Beste Zeit: 1-5 Uhr, Radiant im Orion (Südosten).",
    "Leoniden": "Beste Zeit: 1-6 Uhr, Radiant im Löwen (Osten).",
    "Geminiden": "Beste Zeit: ab ca. 22 Uhr, am stärksten gegen 2 Uhr. Radiant in den Zwillingen, gegen 2 Uhr hoch im Süden.",
    "Ursiden": "Beste Zeit: zweite Nachthälfte, Blick nach Norden (Kleiner Bär).",
}
RARE_PLAN = {
    "2027-08-02 11:08": "Beginn ca. 10:05 · Maximum ca. 11:08 · Ende ca. 12:10 (MESZ, Mitte Deutschlands)",
}
KIND_TIPS = {
    "meteor": ["Weg von Straßenlicht, am besten Liegestuhl", "20 Min. Augen an die Dunkelheit gewöhnen, kein Handy-Licht",
               "Ganzen Himmel überblicken - Meteore kommen überall vor"],
    "solar": ["Nur mit Finsternisbrille (ISO 12312-2) in die Sonne sehen", "Nie durch Fernglas/Kamera ohne Sonnenfilter",
              "Lochkamera: Lichtflecken unter Bäumen werden zu Sicheln"],
    "lunar_total": ["Ohne Hilfsmittel völlig ungefährlich", "Fernglas lohnt sich: Farbverlauf im Schatten",
                    "Freie Sicht zum Horizont prüfen (Mondstellung)"],
    "lunar_part": ["Ohne Hilfsmittel ungefährlich", "Fernglas zeigt den Rand des Erdschattens gut"],
    "lunar_pen": ["Nur ein leichter Grauschleier - mit Fernglas am ehesten erkennbar"],
}
# Umlaute fuer die Anzeige
_UML = (("ae", "ä"), ("oe", "ö"), ("ue", "ü"), ("Ae", "Ä"), ("Oe", "Ö"), ("Ue", "Ü"), ("bloss", "bloß"))
_KEEP = ("Aquariiden", "Phaethon", "Tuttle", "Quadrantiden", "Perseiden", "Draconiden", "Orioniden",
         "Leoniden", "Geminiden", "Ursiden", "Lyriden", "Giacobini", "Zinner", "Thatcher", "Swift", "neue", "Steuer")


def _de(text):
    """Umlaute einsetzen (Quelltext bleibt ASCII), Eigennamen unangetastet lassen."""
    out = []
    for word in text.split(" "):
        if any(k in word for k in _KEEP):
            out.append(word)
            continue
        for a, b in _UML:
            word = word.replace(a, b)
        out.append(word)
    return " ".join(out)


def events(now=None):
    """Alle kommenden Ereignisse (Meteorstrom-Maxima + Finsternisse), Zeiten lokal (aware)."""
    now = (now or datetime.now()).astimezone()
    out = []
    for t, title, kind, text in RARE:
        when = datetime.fromisoformat(t).astimezone()
        out.append({"title": title, "kind": kind, "when": when, "explain": _de(text), "rare": True,
                    "detail": when.strftime("%d.%m.%Y, %H:%M Uhr"),
                    "plan": RARE_PLAN.get(t) or "Maximum " + when.strftime("%d.%m.%Y, %H:%M Uhr"),
                    "tips": KIND_TIPS.get(kind, [])})
    for name, m, d, zhr, start, end in SHOWERS:
        for y in (now.year, now.year + 1):
            when = (datetime(y, m, d, 22, 0) - timedelta(days=1)).astimezone()   # Nacht VOR dem Maximumsdatum, ab ca. 22 Uhr
            mo = moon(when)
            if mo["illum"] >= 0.6:
                cond = "Mond stört (%d %%)" % round(mo["illum"] * 100)
            elif mo["illum"] <= 0.25:
                cond = "dunkler Himmel"
            else:
                cond = "Mond %d %%" % round(mo["illum"] * 100)
            out.append({"title": name + "-Maximum", "name": name, "kind": "meteor", "when": when, "rare": False,
                        "zhr": zhr, "cond": cond,
                        "detail": "Nacht %d./%s · bis %d/h · %s" % (when.day, (when + timedelta(days=1)).strftime("%d.%m."),
                                                                  zhr, cond),
                        "explain": _de(SHOWER_INFO.get(name, "")) + " " + _de(TIP),
                        "about": _de(SHOWER_INFO.get(name, "")),
                        "plan": SHOWER_BEST.get(name, "Beste Zeit: nach Mitternacht bis zur Dämmerung."),
                        "tips": KIND_TIPS["meteor"]})
    out = [e for e in out if (e["when"] - now).total_seconds() > -3 * 3600]   # laufende noch 3 h zeigen
    out.sort(key=lambda e: e["when"])
    return out


def next_event(now=None, rare_first_days=14):
    """Naechstes Ereignis; eine Finsternis in den naechsten 14 Tagen hat Vorrang vor Meteorstroemen."""
    evs = events(now)
    if not evs:
        return None
    now = (now or datetime.now()).astimezone()
    for e in evs:
        if e["rare"] and (e["when"] - now).total_seconds() < rare_first_days * 86400:
            return e
    return evs[0]


def next_rare(now=None):
    for e in events(now):
        if e["rare"]:
            return e
    return None


def countdown(e, now=None, live=True):
    """'noch 20 T 2 h' / 'noch 5:42:13' (unter 48 h, sekundengenau) / 'läuft gerade'."""
    now = (now or datetime.now()).astimezone()
    sec = int((e["when"] - now).total_seconds())
    if sec <= 0:
        return "läuft gerade"
    if sec < 48 * 3600 and live:
        return "noch %d:%02d:%02d" % (sec // 3600, sec % 3600 // 60, sec % 60)
    d, h = sec // 86400, sec % 86400 // 3600
    if d >= 60:
        return "noch %d Monate" % round(d / 30.4)
    return "noch %d T %d h" % (d, h)


def event_short(e, now=None):
    """Kurzzeile fuer die Uhr: 'Geminiden in 20 Tagen' / 'Mondfinsternis in 5 Std.'"""
    now = (now or datetime.now()).astimezone()
    sec = (e["when"] - now).total_seconds()
    name = e.get("name") or e["title"].replace("Halbschatten-", "").replace("Partielle ", "").replace("Totale ", "")
    if sec <= 0:
        return "%s läuft" % name
    if sec < 3600:
        return "%s in %d Min." % (name, sec // 60)
    if sec < 36 * 3600:
        return "%s in %d Std." % (name, sec // 3600)
    return "%s in %d Tagen" % (name, sec // 86400)


# ------------------------------------------------------------------ Monats-Highlights (Sonnensystem-Ring)
_HL = {}


def _lon(x, y):
    return math.degrees(math.atan2(y, x)) % 360


def _wrap180(a):
    return (a + 180) % 360 - 180


def month_highlights(year, month):
    """Was es im Monat am Himmel Besonderes gibt - fuer das Sonnensystem im Widget.
    Liste von dicts {day, date, kind, prio, text, col_key} nach Wichtigkeit sortiert (rein gerechnet, keine Netzabfrage).
    kind: eclipse, meteor, opposition, elongation, season, fullmoon"""
    key = (year, month)
    if key in _HL:
        return _HL[key]
    first = datetime(year, month, 1, tzinfo=timezone.utc)
    nxt = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=timezone.utc)
    ndays = (nxt - first).days
    out = []
    # Finsternisse (in Deutschland sichtbare, aus RARE)
    for when, title, kind, _txt in RARE:
        dt = datetime.strptime(when, "%Y-%m-%d %H:%M")
        if dt.year == year and dt.month == month:
            short = ("Sonnenfinsternis" if kind == "solar" else "Blutmond" if kind == "lunar_total" else "Mondfinsternis")
            out.append({"day": dt.day, "kind": "eclipse", "sub": kind, "prio": 0,
                        "text": "%s %d.%d." % (title, dt.day, month), "short": "%s %d.%d." % (short, dt.day, month)})
    # Meteorstroeme (Maximum in diesem Monat)
    for name, mm, dd, zhr, _a, _b in SHOWERS:
        if mm == month:
            peak = datetime(year, mm, dd, 22, tzinfo=timezone.utc)
            ill = moon(peak)["illum"]
            txt = "%s %d.%d. · bis %d/h" % (name, dd, mm, zhr)
            if ill >= 0.6:
                txt += " (Mond stört)"
            out.append({"day": dd, "kind": "meteor", "prio": 1 if zhr >= 50 else 4, "text": txt,
                        "short": "%s %d.%d." % (name, dd, mm), "moon": ill})
    # taeglich rechnen: Oppositionen, groesste Elongation Venus/Merkur, Jahreszeiten, Vollmond
    days = [first + timedelta(days=i - 1) for i in range(ndays + 2)]          # ein Tag Rand je Seite
    T = [(_jd(t) - 2451545.0) / 36525.0 for t in days]
    earth = [_helio("Erde", t) for t in T]
    elon = {"Venus": [], "Merkur": []}
    for i, t in enumerate(T):
        ex, ey, ez = earth[i]
        sun_lon = _lon(-ex, -ey)
        for n in ("Venus", "Merkur"):
            px, py, pz = _helio(n, t)
            gl = _lon(px - ex, py - ey)
            elon[n].append(_wrap180(gl - sun_lon))
    for i in range(1, ndays + 1):
        d0, d1 = days[i], days[i + 1]
        if d0.month != month:
            continue
        e0, e1 = earth[i], earth[i + 1]
        le0, le1 = _lon(e0[0], e0[1]), _lon(e1[0], e1[1])
        for n, txt in (("Mars", "Mars in Opposition – hell, die ganze Nacht"),
                       ("Jupiter", "Jupiter in Opposition – die ganze Nacht"),
                       ("Saturn", "Saturn in Opposition – Ringe im Fernrohr")):
            p0, p1 = _helio(n, T[i]), _helio(n, T[i + 1])
            a0, a1 = _wrap180(_lon(p0[0], p0[1]) - le0), _wrap180(_lon(p1[0], p1[1]) - le1)
            if a0 * a1 <= 0 and abs(a0) < 20:
                out.append({"day": d0.day, "kind": "opposition", "planet": n, "prio": 2,
                            "text": "%s (%d.%d.)" % (txt, d0.day, month), "short": "%s-Opposition %d.%d." % (n, d0.day, month)})
        prec = 1.3969713 * T[i]                                             # Ekliptik des Datums statt J2000
        sun0, sun1 = (le0 + 180 + prec) % 360, (le1 + 180 + prec) % 360
        for target, name in ((0, "Frühlingsanfang"), (90, "Sommeranfang"), (180, "Herbstanfang"), (270, "Winteranfang")):
            if _wrap180(sun0 - target) < 0 <= _wrap180(sun1 - target):
                out.append({"day": d0.day, "kind": "season", "prio": 5, "text": "%s %d.%d." % (name, d0.day, month),
                            "short": "%s %d.%d." % (name, d0.day, month)})
        for n, lim, prio in (("Venus", 30, 3), ("Merkur", 15, 3)):
            v_prev, v, v_next = abs(elon[n][i - 1]), abs(elon[n][i]), abs(elon[n][i + 1])
            if v >= lim and v >= v_prev and v > v_next:
                side = "Abendstern" if elon[n][i] > 0 else "Morgenstern"
                if n == "Venus":
                    txt = "Venus als %s am weitesten von der Sonne (%d.%d.)" % (side, d0.day, month)
                    short = "Venus %s %d.%d." % (side, d0.day, month)
                else:
                    evening = elon[n][i] > 0
                    # bei uns nur im Fruehjahr abends bzw. im Herbst morgens gut (steile Ekliptik)
                    if (evening and month not in (1, 2, 3, 4, 5, 6)) or (not evening and month not in (8, 9, 10, 11, 12)):
                        continue
                    txt = "Merkur gut zu sehen, %s (%d.%d.)" % ("abends" if evening else "morgens", d0.day, month)
                    short = "Merkur %s %d.%d." % ("abends" if evening else "morgens", d0.day, month)
                out.append({"day": d0.day, "kind": "elongation", "planet": n, "prio": prio, "text": txt, "short": short})
        m0, m1 = moon(d0)["phase"], moon(d1)["phase"]
        if m0 < 0.5 <= m1:
            out.append({"day": d0.day, "kind": "fullmoon", "prio": 6, "text": "Vollmond %d.%d." % (d0.day, month),
                        "short": "Vollmond %d.%d." % (d0.day, month)})
    out.sort(key=lambda h: (h["prio"], h["day"]))
    _HL[key] = out
    return out


# ------------------------------------------------------------------ Mond-Position, Auf-/Untergaenge, Fotozeiten
def moon_altaz(lat, lon, t_utc):
    """Mond: Hoehe/Azimut in Grad (Naeherung nach Astronomical Almanac, ~0,3 Grad genau)."""
    T = (_jd(t_utc) - 2451545.0) / 36525.0
    r = math.radians
    Lp = 218.316 + 481267.881 * T
    Mp = r(134.963 + 477198.867 * T)
    M = r(357.529 + 35999.050 * T)
    D = r(297.850 + 445267.111 * T)
    F = r(93.272 + 483202.018 * T)
    lam = Lp + 6.289 * math.sin(Mp) + 1.274 * math.sin(2 * D - Mp) + 0.658 * math.sin(2 * D) \
        + 0.214 * math.sin(2 * Mp) - 0.186 * math.sin(M) - 0.114 * math.sin(2 * F)
    bet = 5.128 * math.sin(F) + 0.281 * math.sin(Mp + F) + 0.278 * math.sin(Mp - F) + 0.173 * math.sin(2 * D - F)
    lam, bet = r(lam % 360), r(bet)
    x, y, z = math.cos(bet) * math.cos(lam), math.cos(bet) * math.sin(lam), math.sin(bet)
    ra, dec = _radec_from_ecl(x, y, z)
    return _altaz(ra, dec, lat, lon, t_utc)


def _crossings(f, t0, t1, level, step_min=10):
    """Zeitpunkte zwischen t0 und t1, an denen f(t) den Wert level kreuzt: [(t, 'auf'|'ab'), ...]."""
    out = []
    t = t0
    v = f(t) - level
    while t < t1:
        tn = min(t1, t + timedelta(minutes=step_min))
        vn = f(tn) - level
        if v == 0 or v * vn < 0:
            a, b, va = t, tn, v
            for _ in range(12):
                m = a + (b - a) / 2
                vm = f(m) - level
                if va * vm <= 0:
                    b = m
                else:
                    a, va = m, vm
            out.append((a + (b - a) / 2, "auf" if vn > v else "ab"))
        t, v = tn, vn
    return out


def moon_rise_set(lat, lon, now=None, hours=36):
    """Naechster Mondaufgang und -untergang (lokale Zeit) in den kommenden Stunden."""
    t0 = _utc(now)
    res = {"rise": None, "set": None}
    for t, kind in _crossings(lambda t: moon_altaz(lat, lon, t)[0], t0, t0 + timedelta(hours=hours), 0.125):
        key = "rise" if kind == "auf" else "set"
        if res[key] is None:
            res[key] = t.astimezone()
    return res


def photo_times(lat, lon, now=None, hours=30):
    """Blaue Stunde (Sonne -6..-4 Grad) und goldene Stunde (-4..+6 Grad), naechste Abschnitte.
    -> Liste {kind: 'blau'|'gold', start, end, part: 'morgens'|'abends'} (lokal), zeitlich sortiert."""
    t0 = _utc(now) - timedelta(hours=1)
    t1 = t0 + timedelta(hours=hours)
    f = lambda t: body_altaz("Sonne", lat, lon, t)[0]
    marks = []
    for lvl in (-6.0, -4.0, 6.0):
        for t, kind in _crossings(f, t0, t1, lvl, 15):
            marks.append((t, lvl, kind))
    marks.sort()
    out = []
    for i, (t, lvl, kind) in enumerate(marks):
        nxt = marks[i + 1] if i + 1 < len(marks) else None
        if not nxt:
            break
        if kind == "auf" and lvl == -6.0 and nxt[1] == -4.0:
            out.append({"kind": "blau", "start": t, "end": nxt[0], "part": "morgens"})
        elif kind == "auf" and lvl == -4.0 and nxt[1] == 6.0:
            out.append({"kind": "gold", "start": t, "end": nxt[0], "part": "morgens"})
        elif kind == "ab" and lvl == 6.0 and nxt[1] == -4.0:
            out.append({"kind": "gold", "start": t, "end": nxt[0], "part": "abends"})
        elif kind == "ab" and lvl == -4.0 and nxt[1] == -6.0:
            out.append({"kind": "blau", "start": t, "end": nxt[0], "part": "abends"})
    now_u = _utc(now)
    return [dict(o, start=o["start"].astimezone(), end=o["end"].astimezone()) for o in out if o["end"] > now_u]


def sky_positions(lat, lon, now=None):
    """Fuer die Himmelskarte: Mond und helle Planeten mit Hoehe/Azimut (auch unter dem Horizont)."""
    t = _utc(now)
    out = [{"name": "Mond", "alt": moon_altaz(lat, lon, t)[0], "az": moon_altaz(lat, lon, t)[1]}]
    for n in ("Venus", "Jupiter", "Mars", "Saturn", "Merkur"):
        alt, az = body_altaz(n, lat, lon, t)
        out.append({"name": n, "alt": alt, "az": az})
    return out


if __name__ == "__main__":
    lat, lon = 51.1634, 10.4477
    s = sky_summary(lat, lon)
    m = s["moon"]
    print("Sonne:", round(sun_altitude(lat, lon), 1), "Grad, dunkel:", s["dark"])
    print("Mond:", m["name"], "%d %%" % round(m["illum"] * 100), "-", m["next"], when_text(m["next_days"]))
    for p in s["planets"]:
        print("  %-8s %-3s Hoehe %2d  ab %s, am besten %s (%d Grad)" % (
            p["name"], p["dir"], p["alt"], p["from"].strftime("%H:%M"), p["best"].strftime("%H:%M"), p["best_alt"]))
    print("Meteore:", shower_text(s["showers"]))
    e = next_event()
    print("Naechstes Ereignis:", e["title"], e["detail"], countdown(e))
    print("  ", e["explain"])
    r = next_rare()
    print("Naechste Finsternis:", r["title"], r["detail"], countdown(r))
