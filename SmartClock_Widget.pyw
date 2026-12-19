# -*- coding: utf-8 -*-
"""
SmartClock Widget - die SmallTV-Uhr als Fenster auf dem PC (laeuft parallel zur echten Uhr).

Zwei Ansichten (Rechtsklick -> Ansicht):
  Leiste (PC)          Querformat, wird in Fenstergroesse gezeichnet -> scharf in jeder Groesse
                       Uhrzeit, Meldungen, Wetter jetzt, naechste Stunden bzw. Musik
  Uhr (wie Small TV)   exakt das Bild der SmallTV-Uhr (240 px, hochgerechnet)

Daten kommen vom Hauptskript (smartclock_start.py): cache\\widget_state.json und cache\\widget_frame.png.

Bedienung:
  linke Maustaste ziehen         -> verschieben (rastet an Monitorraendern ein)
  rechte untere Ecke ziehen      -> Groesse (Seitenverhaeltnis bleibt)
  Mausrad                        -> groesser / kleiner
  Rechtsklick -> Rahmenlos          -> Fensterrahmen ein/aus (Doppelklick blaettert nur noch weiter)
  Rechtsklick                    -> Menue (Ansicht, Andocken, Groesse, Autostart, ...)
"""

import os
import sys
import json
import time
import math
import threading
import tkinter as tk
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageTk, ImageDraw, ImageFont, ImageFilter

try:                                     # Sprache (Deutsch/Englisch): Texte werden erst beim Zeichnen uebersetzt
    import i18n
    tr = i18n.tr
except Exception:
    i18n = None

    def tr(t):
        return t


def _install_i18n():
    """Alle gezeichneten und Tk-Texte laufen durch tr() - so bleibt der Code deutsch und schlank."""
    if getattr(ImageDraw.ImageDraw, "_sc_tr", False):
        return
    _text, _len = ImageDraw.ImageDraw.text, ImageDraw.ImageDraw.textlength
    ImageDraw.ImageDraw.text = lambda self, xy, text, *a, **k: _text(self, xy, tr(text), *a, **k)
    ImageDraw.ImageDraw.textlength = lambda self, text, *a, **k: _len(self, tr(text), *a, **k)
    ImageDraw.ImageDraw._sc_tr = True
    if i18n:
        i18n.install_tk(tk)


_install_i18n()

# Ohne DPI-Bewusstsein skaliert Windows das Fenster bei 125/150 % Anzeige selbst hoch -> unscharf
try:
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        ctypes.windll.user32.SetProcessDPIAware()
except Exception:
    pass

try:
    from sc_paths import DATA_DIR
except Exception:
    DATA_DIR = os.path.dirname(os.path.abspath(__file__))

try:
    import claude_usage                  # Claude-Verbrauch (Statuszeile von Claude Code)
except Exception:
    claude_usage = None

SCRIPT = os.path.abspath(__file__)
FRAME_FILE = os.path.join(DATA_DIR, "cache", "widget_frame.png")
STATE_FILE = os.path.join(DATA_DIR, "cache", "widget_state.json")
CONFIG_FILE = os.path.join(DATA_DIR, "widget_config.json")
SC_CONFIG_FILE = os.path.join(DATA_DIR, "geekmagic_app_config.json")
ALERTS_FILE = os.path.join(DATA_DIR, "cache", "dwd_alerts.json")
POLLEN_FILE = os.path.join(DATA_DIR, "cache", "dwd_pollen.json")
DEALS_FILE = os.path.join(DATA_DIR, "cache", "deals.json")
COMMENT_FILE = os.path.join(DATA_DIR, "cache", "claude_comment.json")
HEARTBEAT_FILE = os.path.join(DATA_DIR, "smartclock_heartbeat.json")
DISMISS_FILE = os.path.join(DATA_DIR, "cache", "notify_dismiss.json")   # Klick auf Meldungszahl -> gelesen
ALIVE_FILE = os.path.join(DATA_DIR, "cache", "widget_alive.json")       # Lebenszeichen (Studio-Selbsttest)
CMD_FILE = os.path.join(DATA_DIR, "cache", "widget_cmd.json")           # Befehle von Studio / neuer Instanz
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "SmartClockWidget"

SQUARE = 240
BAR_W, BAR_H = 640, 168          # Grundmass des Inhalts der Leiste (23.11.: schlanker, vorher 200)
DESIGN_H = 200                   # Zeichenraster des Inhalts (Koordinaten in den draw_*-Funktionen)
DIV1, DIV2 = 218, 466            # (24.11.: links breiter, vorher 196/452) Spaltengrenzen im Raster: links Wetter, Mitte Regen/Infos, rechts Sonnensystem
HEAD = 28                        # Kopfzeile (Uhrzeit, Datum, Meldungen) ueber dem Inhalt (vorher 34)
MINI_H = 34                      # minimiert: nur die Kopfzeile (Rasterhoehe)
STALE_SECONDS = 15 * 60
SNAP = 24
GRIP = 22
MIN_BAR_W = 560                  # Leiste nie kleiner (sonst unlesbar)
KEY = (2, 3, 4)                  # Farbe ausserhalb der runden Ecken -> durchsichtig (Windows)
KEY_HEX = "#020304"
PANEL = (0, 0, 0)            # wie die Uhr: Icons sind fuer schwarzen Grund gezeichnet
GOLD = (201, 164, 92)                  # Akzentfarbe - wird vom gewaehlten Skin ueberschrieben (apply_skin)
GOLD_LIGHT = (240, 210, 140)           # helle Variante des Akzents
WHITE = (240, 240, 242)
GREY = (150, 150, 158)
DIM = (95, 95, 105)

# Skins: Name -> (Anzeigename, Akzentfarbe). Weitere Skins kommen mit Updates einfach hier dazu.
SKINS = {
    "gold": ("Gold (Standard)", (201, 164, 92)),
    "silber": ("Silber", (186, 194, 210)),
    "eisblau": ("Eisblau", (110, 178, 255)),
    "smaragd": ("Smaragd", (78, 196, 138)),
    "rubin": ("Rubin", (228, 92, 104)),
    "violett": ("Violett", (168, 132, 255)),
    "kupfer": ("Kupfer", (214, 128, 78)),
    "neon": ("Neon-Cyan", (60, 226, 226)),
    "sakura": ("Sakura", (250, 150, 188)),
    "limette": ("Limette", (170, 220, 80)),
}


def _hex_rgb(h):
    h = str(h).lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) if len(h) == 6 else None


def apply_skin(cfg):
    """Akzentfarbe aus cfg['skin'] setzen: Skin-Name oder eigene Farbe '#rrggbb'."""
    global GOLD, GOLD_LIGHT
    sk = (cfg or {}).get("skin") or "gold"
    col = SKINS[sk][1] if sk in SKINS else (_hex_rgb(sk) or SKINS["gold"][1])
    GOLD = tuple(int(c) for c in col)
    GOLD_LIGHT = tuple(int(c + (255 - c) * 0.45) for c in GOLD)


DEFAULTS = {
    "version": 4,
    "mode": "bar",                 # bar | square
    "geometry_bar": "800x292+100+40",
    "geometry_square": "480x480+100+100",
    "topmost": False,
    "borderless": True,
    "smooth": True,
    "snap": True,
    "margin": 8,
    "opacity": 1.0,
    "bg_opacity": 0.7,             # Deckkraft des Hintergrunds (Schrift bleibt voll sichtbar)
    "rounded": True,
    "autostart": True,
    "rotate_seconds": 15,          # 0 = keine Rotation (23.11.: 8 s war zu schnell)
    "rotate_pages": ["hours", "hints", "sky", "event", "solar", "tomorrow", "alerts", "pollen", "deals", "comment", "claude_usage"],
    "hotkey": True,                # Strg+Alt+W blendet das Widget ein/aus
    "volume_wheel": True,          # Mausrad ueber "Now Playing" = Lautstaerke (Zoom dann mit Strg+Mausrad)
    "astro_every_minutes": 10,
    "solar_seconds": 45,           # (nur ohne solar_home) so lange bleibt das Sonnensystem stehen
    "solar_home": True,            # Sonnensystem ist das Dauerbild rechts; Wechsel nur bei starken Ereignissen
    "strong_every_minutes": 5,     # starke Ereignisse (Polarlicht, Gewitter, Meteore < 3 T, Finsternis < 14 T) so oft zeigen
    "other_every_minutes": 30,     # alles andere (Gratisspiele, Kommentar, Himmel heute ...) so oft, reihum; 0 = nie
    "solar_days_per_second": 1.0,  # ganz langsam: ein Jahr in gut 6 Minuten (Monatsring ab aktuellem Monat)
    "panel_close_seconds": 8,      # aufgeklappte Ansicht klappt so viele Sekunden nach dem Verlassen der Maus zu
    "start_centered": True,        # beim Start mittig auf dem Monitor
    "start_width": 1000,           # Startbreite der Leiste in Pixeln (hoechstens 80 % des Monitors)     # Himmel heute / Ereignis hoechstens so oft, immer nur eine (Sonnensystem in jeder Runde)
    "animations": True,            # weiche Seitenwechsel, Puls bei neuer Meldung, Ampel blinkt
    "notify_open": {               # Klick auf die Meldungszahl: erstes Ziel, das sich oeffnen laesst
        "Instagram": ["ms-phone:", "https://www.instagram.com/direct/inbox/"],
        "WhatsApp": ["whatsapp:", "ms-phone:"],
    },
}


# ------------------------------------------------------------------ Hilfen
def load_cfg():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            old = json.load(f)
        if old.get("version", 1) < 3:   # Umstieg auf v3: Leiste + rahmenlos + Autostart als Standard
            if old.get("geometry"):
                cfg["geometry_square"] = old["geometry"]
            for k in ("topmost", "smooth", "snap"):
                if k in old:
                    cfg[k] = old[k]
        else:
            cfg.update(old)
        if old.get("version", 1) < 4:
            cfg["version"] = 4
            try:
                import re
                m = re.match(r"(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)", cfg.get("geometry_bar", ""))
                if m:
                    w, h, x, y = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
                    if w < 780:
                        nw = 800
                        nh = int(round(nw * (BAR_H + HEAD) / BAR_W))
                        cfg["geometry_bar"] = "%dx%d+%d+%d" % (nw, nh, x - (nw - w) // 2, y)
            except Exception:
                pass
    except Exception:
        pass
    for k in ("night_mode", "night_dim"):      # Nachtabdunkelung am 23.11. wieder entfernt
        cfg.pop(k, None)
    if cfg.get("version", 1) < 5:              # v5: Seite "Himmel heute" in die Rotation aufnehmen
        pages = list(cfg.get("rotate_pages") or DEFAULTS["rotate_pages"])
        if "sky" not in pages:
            pages.insert(min(1, len(pages)), "sky")
        cfg["rotate_pages"] = pages
        cfg["version"] = 5
    if cfg.get("version", 1) < 6:              # v6: Seite "Himmelsereignis" (Countdown + Erklaerung)
        pages = list(cfg.get("rotate_pages") or DEFAULTS["rotate_pages"])
        if "event" not in pages:
            pages.insert(pages.index("sky") + 1 if "sky" in pages else min(1, len(pages)), "event")
        cfg["rotate_pages"] = pages
        cfg["version"] = 6
    if cfg.get("version", 1) < 7:              # v7: Sonnensystem-Animation, Himmelsseiten seltener
        pages = list(cfg.get("rotate_pages") or DEFAULTS["rotate_pages"])
        if "solar" not in pages:
            pages.insert(pages.index("event") + 1 if "event" in pages else min(1, len(pages)), "solar")
        cfg["rotate_pages"] = pages
        cfg.setdefault("astro_every_minutes", 10)
        cfg["version"] = 7
    if cfg.get("version", 1) < 8:              # v8: Seite "Hinweise" (Frost, Gewitter, UV, Luft, ISS, Polarlicht)
        pages = list(cfg.get("rotate_pages") or DEFAULTS["rotate_pages"])
        if "hints" not in pages:
            pages.insert(pages.index("hours") + 1 if "hours" in pages else 0, "hints")
        cfg["rotate_pages"] = pages
        cfg["version"] = 8
    if cfg.get("version", 1) < 9:              # v9: ruhiger - Seitenwechsel 15 s statt 8 s
        if int(cfg.get("rotate_seconds", 8)) < 15 and int(cfg.get("rotate_seconds", 8)) != 0:
            cfg["rotate_seconds"] = 15
        cfg["version"] = 9
    if cfg.get("version", 1) < 10:             # v10: Monatsring -> 5 Tage/s, Start gross + mittig
        if float(cfg.get("solar_days_per_second", 2.0)) <= 2.0:
            cfg["solar_days_per_second"] = 5.0
        cfg.setdefault("start_centered", True)
        cfg.setdefault("start_width", 1000)
        cfg["version"] = 10
    if cfg.get("version", 1) < 11:             # v11: Wetter in der Mitte, Sonnensystem laenger
        cfg.setdefault("solar_seconds", 45)
        cfg["version"] = 11
    if cfg.get("version", 1) < 12:             # v12: Sonnensystem als Dauerbild, ganz langsam (1 Tag/s = 1 Jahr in 6 min)
        cfg["solar_days_per_second"] = 1.0
        cfg.setdefault("solar_home", True)
        cfg["version"] = 12
    if cfg.get("version", 1) < 13:             # v13: Seite "Claude-Verbrauch" in die Rotation aufnehmen
        pages = list(cfg.get("rotate_pages") or DEFAULTS["rotate_pages"])
        if "claude_usage" not in pages:
            pages.append("claude_usage")
        cfg["rotate_pages"] = pages
        cfg["version"] = 13
    return cfg


def save_cfg(cfg):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass


_FONTS = {}


def font(size, bold=True):
    size = max(6, int(size))
    key = (size, bold)
    if key in _FONTS:
        return _FONTS[key]
    names = (["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"] if bold
             else ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"])
    f = None
    for n in names:
        for p in (os.path.join("C:\\Windows\\Fonts", n), n, os.path.join("/usr/share/fonts/truetype/dejavu", n)):
            try:
                f = ImageFont.truetype(p, size)
                break
            except Exception:
                continue
        if f:
            break
    _FONTS[key] = f or ImageFont.load_default()
    return _FONTS[key]


def rgb(v, fallback=WHITE):
    try:
        if isinstance(v, str):
            h = v.lstrip("#")
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
        return tuple(int(x) for x in v[:3])
    except Exception:
        return fallback


def fit(d, text, f, max_w):
    text = tr(str(text or ""))
    if d.textlength(text, font=f) <= max_w:
        return text
    while text and d.textlength(text + "…", font=f) > max_w:
        text = text[:-1]
    return text + "…"


def wrap(d, text, f, max_w, max_lines):
    words, lines, cur = tr(str(text or "")).split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) <= max_w:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = fit(d, lines[-1] + " …", f, max_w)
    return [fit(d, l, f, max_w) for l in lines]


# Wetter-Icons: die Zeichenfunktionen der SmartClock wiederverwenden
_ICONS = {"mod": None, "tried": False}


def icon(itype, size, bg):
    size = max(8, int(size))
    if not _ICONS["tried"]:
        _ICONS["tried"] = True
        try:
            sys.path.insert(0, os.path.dirname(SCRIPT))
            import smartclock_start as sc
            _ICONS["mod"] = sc
        except Exception:
            _ICONS["mod"] = None
    sc = _ICONS["mod"]
    canvas = Image.new("RGB", (140, 140), bg)
    if sc is not None:
        try:
            sc.ICON_DRAWERS.get(itype, sc.ICON_DRAWERS["cloudy"])(ImageDraw.Draw(canvas), 70, 70)
        except Exception:
            ImageDraw.Draw(canvas).ellipse([40, 40, 100, 100], fill=(210, 213, 220))
    else:
        ImageDraw.Draw(canvas).ellipse([40, 40, 100, 100], fill=(210, 213, 220))
    return canvas.resize((size, size), Image.LANCZOS)


def read_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


_STATION = {"t": 0.0, "m": None, "uhr": 0.0}
STATION_MAX_ABW = 8          # Grad: weicht der Aussenwert so weit vom Wettermodell ab, liegt der Sensor wohl drinnen


def station_aussen_ok(m, modell):
    """False, wenn der Aussensensor offensichtlich nicht draussen misst (z. B. 21 Grad bei 0 Grad laut Modell)."""
    try:
        return modell is None or m.get("temp") is None or abs(float(m["temp"]) - float(modell)) <= STATION_MAX_ABW
    except (TypeError, ValueError):
        return True


STATION_VERLAUF = os.path.join(DATA_DIR, "cache", "station_druck.json")


def druck_verlauf_merken(druck):
    """Absoluten Druck alle 5 min mit PC-Zeit merken (24 h). Die Konsole liefert selbst keinen Zeitstempel."""
    v = _STATION.get("verlauf")
    if v is None:
        v = [p for p in (read_json(STATION_VERLAUF) or []) if isinstance(p, list) and len(p) == 2]
    now = time.time()
    if v and now - v[-1][0] < 300:
        _STATION["verlauf"] = v
        return
    _verlauf_speichern(v + [[round(now), round(float(druck), 1)]])


def _verlauf_speichern(v):
    now = time.time()
    v = [p for p in v if now - p[0] <= 86400]
    _STATION["verlauf"] = v
    try:
        tmp = STATION_VERLAUF + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(v, f)
        os.replace(tmp, STATION_VERLAUF)
    except OSError:
        pass


def druck_verlauf_konsole(wsl):
    """Verlauf aus dem Konsolenspeicher holen (misst auch, wenn der PC aus war) und vor eigene Werte setzen."""
    if not hasattr(wsl, "druck_verlauf"):
        return
    k = wsl.druck_verlauf()
    if not k:
        return
    eigen = _STATION.get("verlauf")
    if eigen is None:
        eigen = [p for p in (read_json(STATION_VERLAUF) or []) if isinstance(p, list) and len(p) == 2]
    _verlauf_speichern([p for p in eigen if p[0] < k[0][0] - 60] + k)


def druck_trend(v, stunden=3):
    """(Aenderung in hPa ueber ~3 h, Text, Farbe) oder (None, None, None), solange der Verlauf nicht reicht.
    Faustregel Barometer: faellt der Druck um 1-3 hPa in 3 h, wird es eher unbestaendig, ab 3 hPa oft deutlich."""
    if not v or len(v) < 2:
        return None, None, None
    now, jetzt = v[-1]
    alt = [p for p in v if stunden * 3600 - 900 <= now - p[0] <= stunden * 3600 + 5400]
    if not alt:                                     # zu kurz gelaufen oder Luecke (Widget war aus)
        return None, None, None
    d = jetzt - alt[-1][1]
    if d <= -3:
        return d, "fällt stark", (240, 80, 60)
    if d <= -1:
        return d, "fällt", (240, 200, 60)
    if d >= 1:
        return d, "steigt", (120, 200, 110)
    return d, "stabil", None


STATION_EXPORT = os.path.join(DATA_DIR, "cache", "station_aktuell.json")
_STATION_DA = {"t": 0.0, "da": False}


def station_vorhanden():
    """True, wenn eine unterstuetzte Wetterstation per USB steckt (hoechstens alle 5 min nachsehen)."""
    if time.time() - _STATION_DA["t"] > 300:
        _STATION_DA["t"] = time.time()
        try:
            import hid
            import weather_station as wsl
            _STATION_DA["da"] = bool(hid.enumerate(wsl.VID, wsl.PID))
        except Exception:
            _STATION_DA["da"] = False
    return _STATION_DA["da"]


def station_export():
    """Letzte Stationswerte + Drucktrend fuer die Uhr ablegen (smartclock_start liest sie, max. 10 min alt)."""
    m = _STATION.get("m")
    if not m:
        return
    d, trend, _c = druck_trend(_STATION.get("verlauf") or [])
    data = dict({k: v for k, v in m.items() if k != "zeit"}, t=round(time.time()), trend=trend,
                trend_d=None if d is None else round(d, 1))
    try:
        tmp = STATION_EXPORT + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, STATION_EXPORT)
    except OSError:
        pass


def druck_relativ(p_abs, hoehe, temp=None):
    """Absoluten Stationsdruck auf Meereshoehe umrechnen (barometrische Hoehenformel, wie Wetterdienste/Apps)."""
    if not hoehe:
        return p_abs
    t = 10.0 if temp is None else float(temp)
    return p_abs * (1 - 0.0065 * hoehe / (t + 0.0065 * hoehe + 273.15)) ** -5.257


def station_merge(st, cfg):
    """Lokale Wetterstation (Urageuxy) ueber die Modellwerte legen, wenn im Menue eingeschaltet."""
    w = (st or {}).get("weather")
    if not cfg.get("station_enabled") or not isinstance(w, dict):
        return
    if time.time() - _STATION["t"] > 60:          # Konsole hoechstens einmal pro Minute per USB lesen
        _STATION["t"] = time.time()

        def _hole():
            try:
                import weather_station as wsl
                if time.time() - _STATION["uhr"] > 86400 and wsl.uhr_stellen():   # Konsolenuhr 1x taeglich auf PC-Zeit
                    _STATION["uhr"] = time.time()
                _STATION["m"] = wsl.letzte_messung()
                if _STATION["m"] and _STATION["m"].get("druck_abs"):
                    if time.time() - _STATION.get("konsole", 0) > 1800:      # alle 30 min ganzen Verlauf lesen
                        _STATION["konsole"] = time.time()
                        druck_verlauf_konsole(wsl)
                    druck_verlauf_merken(_STATION["m"]["druck_abs"])
                    station_export()
            except Exception:
                _STATION["m"] = None
        threading.Thread(target=_hole, daemon=True).start()   # USB-Lesen blockiert die Oberflaeche nicht
    m = _STATION["m"]
    if not m or m.get("temp") is None:              # keine frischen Stationswerte -> Modell bleibt
        return
    ok = station_aussen_ok(m, w.get("temp"))
    w["station"] = dict({k: v for k, v in m.items() if k != "zeit"}, aussen_ok=ok)
    if not ok:                                      # Sensor drinnen/gestoert -> Modelltemperatur bleibt sichtbar
        return
    w["temp"] = round(float(m["temp"]))
    if m.get("gefuehlt") is not None:
        w["feels"] = round(float(m["gefuehlt"]))
    w["desc"] = (w.get("desc") or "") + " · Station"
    # schlank: Regen-Monat/Gesamt aus w["station"] noch nicht gezeichnet


# ------------------------------------------------------------------ Leiste zeichnen
_JCACHE = {}


def read_json(path):
    """JSON mit mtime-Cache (die Cache-Dateien der SmartClock aendern sich selten)."""
    try:
        m = os.path.getmtime(path)
        c = _JCACHE.get(path)
        if c and c[0] == m:
            return c[1]
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        _JCACHE[path] = (m, data)
        return data
    except Exception:
        return None


SEV_ORDER = {"minor": 1, "moderate": 2, "severe": 3, "extreme": 4}
SEV_COLOR = {"minor": (255, 210, 60), "moderate": (255, 150, 40), "severe": (240, 60, 50), "extreme": (200, 70, 220)}
POLLEN_LABEL = {"Graeser": "Gräser", "Beifuss": "Beifuß"}


def _local(iso):
    try:
        dt = datetime.fromisoformat(iso)
        return dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt
    except Exception:
        return None


def _dm(dt):
    if not dt:
        return ""
    today = datetime.now().date()
    if dt.date() == today:
        return dt.strftime("%H:%M")
    if (dt.date() - today).days == 1:
        return "morgen " + dt.strftime("%H:%M")
    return dt.strftime("%d.%m. %H:%M")


def data_alerts():
    sc = (read_json(SC_CONFIG_FILE) or {}).get("weather", {})
    if not sc.get("alerts_enabled", True):
        return []
    minsev = SEV_ORDER.get(sc.get("alerts_min_severity", "moderate"), 2)
    now = datetime.now()
    out = []
    for a in (read_json(ALERTS_FILE) or {}).get("alerts", []):
        exp = _local(a.get("expires") or "")
        if exp and exp < now:
            continue
        if SEV_ORDER.get(a.get("severity"), 1) < minsev:
            continue
        out.append(a)
    return out


def _pollen_level(v):
    try:
        parts = [float(x) for x in str(v).split("-") if x.strip() != ""]
        return sum(parts) / len(parts) if parts else 0.0
    except Exception:
        return 0.0


def data_pollen():
    sc = (read_json(SC_CONFIG_FILE) or {}).get("weather", {})
    if not sc.get("pollen_enabled", True):
        return []
    pid = int(sc.get("pollen_partregion_id", 0) or 0)
    if not pid:                                     # 0 = automatisch nach Ort, gleiche Regel wie auf der Uhr
        try:
            pid = _sc_mod().pollen_region_id({"weather": sc, "latitude": sc["latitude"], "longitude": sc["longitude"]})
        except Exception:
            pid = 91
    wanted = set(sc.get("pollen_types") or [])
    minlvl = float(sc.get("pollen_min_level", 1.0))
    for c in (read_json(POLLEN_FILE) or {}).get("content", []):
        if c.get("partregion_id") == pid or (pid == c.get("region_id") and c.get("partregion_id") == -1):
            items = []
            for name, d in (c.get("Pollen") or {}).items():
                if wanted and name not in wanted:
                    continue
                lvl = _pollen_level(d.get("today"))
                if lvl >= minlvl:
                    items.append((name, lvl, d.get("today")))
            return sorted(items, key=lambda x: -x[1])
    return []


def data_deals():
    items = (read_json(DEALS_FILE) or {}).get("items", [])
    order = {"free": 0, "soon": 1, "sale": 2}
    return sorted([i for i in items if i.get("kind") in order], key=lambda i: order[i["kind"]])


def data_claude_usage():
    """Claude-Verbrauch (aus der Statuszeile von Claude Code) oder None."""
    try:
        return claude_usage.read_usage() if claude_usage else None
    except Exception:
        return None


def claude_pinned():
    """Rechts immer der Claude-Verbrauch, sobald die Claude-Seite nicht nur normal mitrotiert (fest, im Wechsel, nach Verbrauch)."""
    if claude_usage is None:
        return False
    return claude_usage.mode((read_json(SC_CONFIG_FILE) or {}).get("claude_usage") or {}) != "normal"


def data_comment():
    c = read_json(COMMENT_FILE) or {}
    if c.get("text") and c.get("day") == datetime.now().strftime("%Y-%m-%d"):
        return c
    return None


_SKY = {"at": 0.0, "data": None, "mod": None}


def _astro():
    if _SKY["mod"] is None:
        try:
            sys.path.insert(0, os.path.dirname(SCRIPT))
            import astro
            _SKY["mod"] = astro
        except Exception:
            _SKY["mod"] = False
    return _SKY["mod"] or None


def _latlon():
    w = (read_json(SC_CONFIG_FILE) or {}).get("weather", {})
    return float(w.get("latitude", 51.1634)), float(w.get("longitude", 10.4477))


def _cams(wd=None):
    """Webcams: widget_config.json 'webcams' > geekmagic_app_config.json widget.webcams > neutrale Vorgabe
    (Webcam-Karte um den eigenen Ort). Keine Orte im Code - das Setup laeuft auch auf fremden PCs."""
    own = list(CAMS_CFG) or list(((read_json(SC_CONFIG_FILE) or {}).get("widget") or {}).get("webcams") or [])
    if not wd:
        return own
    lat, lon = _latlon()
    near = [dict(c, url=c["url"].replace("{lat}", "%.2f" % lat).replace("{lon}", "%.2f" % lon))
            for c in getattr(wd, "DEFAULT_CAMS", [])]
    astro = list(getattr(wd, "ASTRO_CAMS", []))
    # mit Vorschaubild zuerst, dann eigene ohne Bild; Karte "in deiner Naehe" nur ohne eigene Cams
    out = [c for c in own if c.get("image")] + astro + [c for c in own if not c.get("image")] + ([] if own else near)
    return out[:9]


def data_sky():
    """Mond, Planeten, Meteore - alle 5 min neu gerechnet (rein lokal)."""
    a = _astro()
    if not a:
        return None
    if _SKY["data"] is None or time.time() - _SKY["at"] > 300:
        try:
            lat, lon = _latlon()
            _SKY["data"] = a.sky_summary(lat, lon)
        except Exception:
            _SKY["data"] = None
        _SKY["at"] = time.time()
    return _SKY["data"]


def data_event():
    a = _astro()
    if not a:
        return None
    try:
        return a.next_event()
    except Exception:
        return None


def event_wanted():
    """Seite 'Himmelsereignis': bis 7 Tage vorher immer, abends schon bis 60 Tage vorher."""
    e = data_event()
    if not e:
        return False
    days = (e["when"] - datetime.now().astimezone()).total_seconds() / 86400
    return days <= 7 or (days <= 60 and sky_wanted())


_HINTS = {"at": 0.0, "data": [], "busy": False}


def data_hints(st=None):
    """Hinweisliste aus envdata.hints() - alle 5 min im Hintergrund neu, nie im Zeichen-Thread warten."""
    if not _HINTS["busy"] and time.time() - _HINTS["at"] > 300:
        _HINTS["busy"] = True
        w = ((st or {}).get("weather") or {}) if is_fresh(st) else {}

        def work():
            try:
                sys.path.insert(0, os.path.dirname(SCRIPT))
                import envdata
                lat, lon = _latlon()
                _HINTS["data"] = envdata.hints(lat, lon, {"storm": w.get("storm")})
            except Exception:
                pass
            _HINTS["at"] = time.time()
            _HINTS["busy"] = False
        threading.Thread(target=work, name="widget-hints", daemon=True).start()
    return _HINTS["data"]


HINT_COLOR = {"frost": (150, 200, 255), "storm": (255, 200, 80), "aurora": (120, 255, 170), "iss": (230, 230, 240),
              "uv": (255, 170, 60), "air": (210, 165, 120)}


def draw_r_hints(img, d, S, x3, right, w):
    items = data_hints()
    _title(d, S, x3, "HINWEISE")
    y = S(46)
    narrow = (right - x3) < S(200)
    f = font(S(12) if narrow else S(13))
    lh = S(15)
    for kind, text in items[:4]:
        col = HINT_COLOR.get(kind, WHITE)
        lines = wrap(d, text, f, right - x3 - S(12), 2)
        if y + lh * len(lines) > S(166):          # nicht in die Punkte unten laufen
            break
        d.ellipse([x3, y + S(5), x3 + S(6), y + S(11)], fill=col)
        for ln in lines:
            d.text((x3 + S(12), y), ln, font=f, fill=(225, 225, 230))
            y += lh
        y += S(5)


def strong_pages():
    """Seiten, die das Sonnensystem unterbrechen duerfen: Polarlicht/Gewitter (Hinweise),
    Meteorstrom-Maximum in 3 Tagen oder Finsternis in 14 Tagen (Himmelsereignis)."""
    out = []
    if any(k in ("aurora", "storm") for k, _t in (_HINTS.get("data") or [])):
        out.append("hints")
    ev = data_event()
    if ev:
        days = (ev["when"] - datetime.now().astimezone()).total_seconds() / 86400
        if days <= (14 if ev.get("rare") else 3):
            out.append("event")
    return out


def sky_wanted():
    """Seite 'Himmel heute' nur abends/nachts (Sonne unter -3 Grad)."""
    sky = data_sky()
    return bool(sky and sky.get("dark"))


def _sc_mod():
    icon("cloudy", 8, PANEL)          # laedt smartclock_start einmalig (Icons, Mondscheibe)
    return _ICONS["mod"]


def is_fresh(st):
    return bool(st) and time.time() - st.get("ts", 0) < STALE_SECONDS


HB_COLOR = {"ok": (90, 200, 110), "warn": (240, 190, 60), "dead": (235, 70, 60)}
HITS = {}          # Klickflaechen der letzten Zeichnung in Fensterpixeln: {"notify": {name: box}, "mic": box}


def heartbeat():
    """Lebenszeichen des Hauptskripts -> ('ok'|'warn'|'dead', Alter in s oder None)."""
    try:
        with open(HEARTBEAT_FILE, "r", encoding="utf-8") as f:
            ts = float(json.load(f).get("ts", 0))
    except Exception:
        return "dead", None
    age = max(0.0, time.time() - ts)
    return ("ok" if age < 120 else "warn" if age < 600 else "dead"), age


def draw_mic_icon(d, cx, cy, h, col, muted):
    """Kleines Mikrofon (wie auf der Uhr), bei stumm durchgestrichen."""
    w = max(5, int(h * 0.46))
    top = cy - h // 2
    lw = max(2, h // 9)
    d.rounded_rectangle([cx - w // 2, top, cx + w // 2, top + int(h * 0.6)], radius=w // 2, fill=col)
    d.arc([cx - w + 1, top + int(h * 0.22), cx + w - 1, top + int(h * 0.78)], start=0, end=180, fill=col, width=lw)
    d.line([cx, top + int(h * 0.78), cx, top + h], fill=col, width=lw)
    d.line([cx - w // 2, top + h, cx + w // 2, top + h], fill=col, width=lw)
    if muted:
        d.line([cx - w, top - 1, cx + w, top + h], fill=(20, 20, 20), width=lw + 3)
        d.line([cx - w, top - 1, cx + w, top + h], fill=col, width=lw)


def draw_rain_strip(d, S, x0, x1, y, vals, thr, col):
    """Regen in den naechsten 2 h: 8 Balken a 15 min, Strich bei +1 h."""
    n = len(vals)
    if not n:
        return
    gap = max(1, S(2))
    bw = (x1 - x0 - gap * (n - 1)) / n
    hmax = S(14)
    for i, v in enumerate(vals):
        v = float(v or 0)
        bx = int(x0 + i * (bw + gap))
        if v >= thr:
            bh = max(S(3), int(hmax * min(1.0, 0.25 + v / 1.2)))   # 1 mm / 15 min = kraeftig
            d.rounded_rectangle([bx, y + hmax - bh, int(bx + bw), y + hmax], radius=S(1.5), fill=col)
        else:
            d.rounded_rectangle([bx, y + hmax - S(2), int(bx + bw), y + hmax], radius=S(1), fill=(55, 55, 64))
    if n >= 8:
        mx = int(x0 + 4 * (bw + gap) - gap / 2)
        d.line([mx, y + hmax - S(18), mx, y + hmax + S(1)], fill=(90, 90, 100), width=max(1, S(1)))


def busy_with(st):
    """'music' / 'game', wenn das rechte Feld belegt ist - dann rotiert die Mitte."""
    if not is_fresh(st):
        return None
    if st.get("game"):
        return "game"
    tr = st.get("track")
    if tr and str(tr.get("status", "")).lower() in ("playing", "4", "spielt"):
        return "music"
    return None


WEATHER_PAGES = ("now", "rain", "hours", "tomorrow", "alerts", "pollen")   # Wetter -> mittlere Kachel
ASTRO_PAGES = ("sky",)                  # nur "Himmel heute" selten; Ereignis + Sonnensystem in jeder Runde


def rotation_pages(st, cfg, astro_due=True, astro_pick=0):
    """Welche Seiten gerade etwas zu zeigen haben (rechts, bzw. in der Mitte wenn rechts belegt)."""
    w = (st or {}).get("weather") or {}
    have = {
        "hours": bool(w.get("hours")),
        "tomorrow": bool(w.get("tomorrow")),
        "alerts": bool(data_alerts()),
        "pollen": bool(data_pollen()),
        "deals": bool(data_deals()),
        "comment": bool(data_comment()),
        "claude_usage": bool(data_claude_usage()),
        "sky": sky_wanted(),
        "event": event_wanted(),
        "solar": bool(_astro()),
        "hints": bool(data_hints(st)),
    }
    pages = [p for p in cfg.get("rotate_pages", DEFAULTS["rotate_pages"]) if have.get(p)]
    if claude_pinned() and not busy_with(st):
        pages = [p for p in pages if p != "claude_usage"]     # steht schon dauerhaft rechts (ausser bei Musik/Spiel)
    # Himmelsseiten nicht staendig: hoechstens alle astro_every_minutes eine davon, reihum
    astro = [p for p in pages if p in ASTRO_PAGES]
    keep = astro[astro_pick % len(astro)] if (astro and astro_due) else None
    pages = [p for p in pages if p not in ASTRO_PAGES or p == keep]
    if w:
        pages.insert(0, "now")      # Wetter jetzt: erste Seite der Wetter-Rotation
        if busy_with(st):
            pages.insert(1, "rain") # bei Musik/Spiel ist links keine feste Regenvorschau -> rotiert mit
    return pages


def paste_icon(layer, ic, xy):
    """Wetter-Icon (auf Schwarz gezeichnet) ohne schwarzen Kasten einsetzen."""
    mask = ic.convert("L").point(lambda v: 0 if v < 6 else min(255, v * 4))
    layer.paste(ic, xy, mask)


_EVENT_BOXES = []      # Ereignisseite im Inhalt (lokale Koordinaten) -> Klick oeffnet das Detailfenster


def render_content(W, H, st, extras=None):
    """Inhalt unter der Kopfzeile (RGBA, transparenter Grund)."""
    _EVENT_BOXES.clear()
    _SOLAR_BOXES.clear()
    _MUSIC_BOXES.clear()
    s = H / DESIGN_H
    S = lambda v: int(round(v * s))
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    now = datetime.now()
    fresh = st and time.time() - st.get("ts", 0) < STALE_SECONDS
    pad = S(26)

    div1 = S(DIV1)
    d.line([div1, S(28), div1, H - S(28)], fill=(48, 44, 36), width=max(1, S(1.2)))

    w = (st or {}).get("weather") if fresh else None
    game = (st or {}).get("game") if fresh else None
    x2 = div1 + S(18)
    div2 = S(DIV2)
    x3 = div2 + S(18)
    right = W - pad
    page = (extras or {}).get("page")

    busy = busy_with(st)
    dots = (extras or {}).get("dots")

    def draw_dots(x_right):
        if dots and dots[1] > 1:
            i, n = dots
            dx = S(9)
            x0 = x_right - (n - 1) * dx
            for k in range(n):
                rr = S(2.6) if k == i else S(1.8)
                c = GOLD if k == i else (70, 64, 52)
                d.ellipse([x0 + k * dx - rr, H - S(22) - rr, x0 + k * dx + rr, H - S(22) + rr], fill=c)

    x1 = pad
    wpage = (extras or {}).get("left_page") or "now"    # links: Wetter (rotiert)
    mid_right = div2 - S(14)
    # links
    if w:
        if wpage == "now":
            draw_now(img, d, S, x1, div1 - S(14), w, strips=False)
        else:
            PAGE_DRAW.get(wpage, draw_r_hours)(img, d, S, x1, div1 - S(14), w)
    else:
        d.text((x1, S(80)), "Wetter", font=font(S(18)), fill=GREY)
        d.text((x1, S(106)), "wartet auf SmartClock …", font=font(S(13), False), fill=DIM)
    # Mitte: Grundbild (Regen; bei Musik/Spiel Sonnensystem) oder eine Unterbrechung
    if page == "event":
        _EVENT_BOXES.append((div1, 0, div2, H))
    if page and (w or page in ("solar", "event", "sky", "deals", "comment", "hints", "claude_usage")):
        PAGE_DRAW.get(page, draw_r_rain)(img, d, S, x2, mid_right, w or {})
        draw_dots(mid_right)
    d.line([div2, S(28), div2, H - S(28)], fill=(48, 44, 36), width=max(1, S(1.2)))
    # rechts
    if busy == "game":                  # Spiel und Musik gehen vor, Claude rotiert dann in der Mitte mit
        draw_game_compact(img, d, S, x3, right, game)
    elif busy:
        draw_music(img, d, S, x3, right, st, st.get("track"))
    elif claude_pinned():
        draw_r_claude(img, d, S, x3, right, w or {})
    else:
        draw_r_solar(img, d, S, x3, right, w or {})

    if not fresh:
        d.text((W - pad, H - S(18)), "SmartClock läuft nicht", font=font(S(11), False), fill=(200, 120, 60), anchor="rb")
    return img


def _halo(img, cx, cy, r, col, alpha):
    """Weicher Lichthof (fuer Puls/Blinken), wird unter die Schrift gelegt."""
    if alpha <= 0 or r <= 0:
        return
    lay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(lay).ellipse([cx - r, cy - r, cx + r, cy + r], fill=tuple(col) + (int(alpha),))
    img.alpha_composite(lay.filter(ImageFilter.GaussianBlur(max(1, r // 3))))


def draw_header(img, S, W, hh, st, pad, extras=None):
    """Kopfzeile: Uhrzeit · Datum · Status-Ampel links, Mikro + farbige Meldungszahlen rechts."""
    ex = extras or {}
    d = ImageDraw.Draw(img)
    now = datetime.now()
    cy = hh // 2 + S(3)
    ft, fd = font(S(16)), font(S(14), False)
    t = now.strftime("%H:%M")
    d.text((pad, cy), t, font=ft, fill=WHITE, anchor="lm")
    wd = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"][now.weekday()]
    dtxt = f"{wd} {now.strftime('%d.%m.')}"                     # kurz: Platz fuer die Reiter
    xd = pad + d.textlength(t, font=ft) + S(10)
    d.text((xd, cy), dtxt, font=fd, fill=GREY, anchor="lm")

    # Status-Ampel: Lebenszeichen des Hauptskripts
    hb, age = ex.get("hb") or ("ok", 0)
    hc = HB_COLOR.get(hb, GREY)
    ax = int(xd + d.textlength(dtxt, font=fd) + S(14))
    r = max(2, S(3.6))
    if hb != "ok":
        _halo(img, ax, cy, S(9), hc, 150 * float(ex.get("blink", 1.0)))
        d = ImageDraw.Draw(img)
    d.ellipse([ax - r, cy - r, ax + r, cy + r], fill=hc)
    # Status-Texte kommen erst nach den Reitern in den freien Platz (Reiter haben Vorrang)
    status = []
    if hb != "ok":
        mins = "" if age is None else " %d min" % (age // 60)
        status.append((["SmartClock steht" + (" seit" + mins if mins else ""), "steht" + mins, "steht"] if hb == "dead"
                       else ["SmartClock reagiert langsam", "langsam"], hc))
    if ex.get("quiet"):
        status.append((["Ruhemodus bis %s" % ex["quiet"], "Ruhe bis %s" % ex["quiet"], "Ruhe"], GREY))

    # Ticker: Himmelsereignis in weniger als 24 h -> Countdown in der Mitte der Kopfzeile
    countdown = ex.get("ticker")          # (text, farbe) - steht im Reiter "Himmel"
    left_end = ax + r + S(8)

    # rechts: Meldungen (von rechts nach links), davor das Mikro
    HITS.clear()
    HITS["notify"] = {}
    x = W - pad
    notify = ((st or {}).get("notify") or []) if (is_fresh(st) and not ex.get("quiet")) else []
    hidden = ex.get("dismissed") or ()
    pulse = ex.get("pulse") or {}
    HITS["btn"] = {}
    if not ex.get("panel"):              # Knoepfe ganz rechts: minimieren / Reiter ein-aus
        bc, lw = (150, 140, 118), max(1, S(1.6))
        bx = x - S(6)
        if ex.get("mini"):
            d.rectangle([bx - S(5), cy - S(4), bx + S(5), cy + S(4)], outline=bc, width=lw)
        else:
            d.line([bx - S(5), cy + S(4), bx + S(5), cy + S(4)], fill=bc, width=lw)
        HITS["btn"]["mini"] = (int(bx - S(10)), 0, int(bx + S(10)), hh + S(2))
        x = bx - S(18)
        if not ex.get("mini"):
            bx = x - S(6)
            tc = GOLD if ex.get("tabs_hidden") else bc
            for k in (-4, 0, 4):
                d.line([bx - S(6), cy + S(k), bx + S(6), cy + S(k)], fill=tc, width=lw)
            HITS["btn"]["tabs"] = (int(bx - S(10)), 0, int(bx + S(10)), hh + S(2))
            x = bx - S(20)
    fn, fl = font(S(17)), font(S(11))
    for n in reversed(notify):
        if n["name"] in hidden or not n.get("count"):
            continue
        col = rgb(n.get("color"))
        lab = n.get("short") or n["name"][:2]
        num = "9+" if n["count"] > 9 else str(n["count"])
        x_end = x
        wl, wn = d.textlength(lab, font=fl), d.textlength(num, font=fn)
        x_num = x - wl - S(4)
        p = float(pulse.get(n["name"], 0))
        if p > 0:      # neue Meldung: Lichthof waechst und verblasst
            _halo(img, int(x_num - wn / 2), cy, int(S(9) + S(9) * (1 - p)), col, 170 * p)
            d = ImageDraw.Draw(img)
        d.text((x, cy + S(1)), lab, font=fl, fill=col, anchor="rm")
        d.text((x_num, cy), num, font=fn, fill=col, anchor="rm")
        x_start = x_num - wn
        HITS["notify"][n["name"]] = (int(x_start - S(6)), 0, int(x_end + S(6)), hh + S(2))
        x = x_start - S(16)
    mic = ex.get("mic")
    if mic and mic.get("active"):
        muted = bool(mic.get("muted"))
        mc = (235, 70, 60) if muted else (90, 210, 110)
        cxm = int(x - S(7))
        draw_mic_icon(d, cxm, cy, S(15), mc, muted)
        HITS["mic"] = (cxm - S(13), 0, cxm + S(13), hh + S(2))
    x_right = min(x - S(10), (HITS["mic"][0] - S(6)) if HITS.get("mic") else x)
    show_tabs = bool(ex.get("panel")) or not (ex.get("tabs_hidden") or ex.get("mini"))
    # PC-Werte (CPU/GPU-Temperatur, im Spiel FPS): nur so viel, wie neben den Reitern Platz ist
    HITS["pc"] = None
    segs = ex.get("pc") or []
    if segs:
        need = S(40)
        if show_tabs:                     # Reiter duerfen schrumpfen (kleinere Schrift, kurze Namen), aber nicht verschwinden
            fm = font(S(8))
            labs = [{"Leiste": "Start", "Regen": "Radar"}.get(t, lab) for t, lab in HEADER_TABS]
            need = sum(d.textlength(l, font=fm) for l in labs) + len(labs) * 2 * S(4) + (len(labs) - 1) * S(2) + S(6)
        # erst kleinere Schrift, dann macht das Datum Platz, zuletzt nur der wichtigste Wert
        # (links, Datum weg, Werte, Schrift, uebereinander)
        tries = [(left_end, False, segs, f, False) for f in (13, 12, 11)]
        if len(segs) > 1:
            tries.append((left_end, False, segs, 10, True))
        if show_tabs:
            nodate = int(xd + 2 * r + S(8))
            tries += [(nodate, True, segs, 10, True)] if len(segs) > 1 else []
            tries += [(nodate, True, segs[:1], 11, False)]
        for lft, drop_date, variant, fsz, stack in tries:
            fp, gap = font(S(fsz)), S(9)
            if stack:
                wv = max(d.textlength(t, font=fp) for t, _c in variant[:2])
            else:
                wv = sum(d.textlength(t, font=fp) for t, _c in variant) + gap * (len(variant) - 1)
            if x_right - wv - lft < need:
                continue
            if drop_date:                 # Datum weg, Statuspunkt rueckt an die Uhrzeit
                d.rectangle([xd - S(2), 0, left_end, hh - S(1)], fill=(0, 0, 0, 0))
                ax = int(xd + r)
                d.ellipse([ax - r, cy - r, ax + r, cy + r], fill=hc)
                left_end = lft
            xs = x_right
            if stack:                     # klein uebereinander: oben FPS/CPU, unten GPU
                for (t, c), dy in zip(variant[:2], (-S(5.5), S(6))):
                    d.text((xs, cy + dy), t, font=fp, fill=c, anchor="rm")
            else:
                for t, c in reversed(variant):
                    d.text((xs, cy), t, font=fp, fill=c, anchor="rm")
                    xs -= d.textlength(t, font=fp) + gap
            HITS["pc"] = (int(x_right - wv - S(4)), 0, int(x_right + S(4)), hh + S(2))
            x_right = int(x_right - wv - S(14))
            break
    # Reiter brauchen Platz; steht ein Status an, ihm etwas Mindestplatz lassen
    if show_tabs:
        draw_header_tabs(d, S, W, hh, cy, left_end, x_right, countdown, ex.get("ov_tab"), align="right" if status else "center",
                         alt=(xd, r, hc))
    else:
        HITS["tabs"] = {}
    tabs_x = min([b[0] for b in (HITS.get("tabs") or {}).values()] or [x_right])
    sx = ax + r + S(7)
    fs = font(S(12))
    for variants, col in status:
        for txt in variants:
            if sx + d.textlength(txt, font=fs) <= tabs_x - S(8):
                d.text((sx, cy), txt, font=fs, fill=col, anchor="lm")
                sx += d.textlength(txt, font=fs) + S(10)
                break
    if not ex.get("mini"):
        d.line([pad, hh, W - pad, hh], fill=(48, 44, 36), width=max(1, S(1.2)))


def pc_badge(st):
    """Kopfzeile rechts: im Spiel FPS + GPU-Temperatur, sonst CPU- und GPU-Temperatur -> [(text, farbe)]."""
    wd = _wd()
    pc = (wd.DATA.get("pc") if wd else None) or {}
    if time.time() - pc.get("_ts", 0) > 60:
        pc = {}

    def tcol(t):
        return (235, 80, 60) if t >= 85 else (240, 170, 60) if t >= 75 else (205, 200, 188)
    g = (st or {}).get("game") if is_fresh(st) else None
    segs = []
    ct, gt = pc.get("cpu_temp"), pc.get("gpu_temp")
    if g:
        gt = (g.get("stats") or {}).get("gpu_temp", gt) or gt
        fps = g.get("fps")
        if fps:
            acc = rgb(g.get("accent"), (60, 255, 94))
            segs.append(("%d FPS" % round(fps), (235, 80, 60) if fps < 30 else (240, 170, 60) if fps < 55 else acc))
    if ct is not None and not (g and g.get("fps")):
        segs.append(("CPU %d°" % round(ct), tcol(ct)))
    elif ct is None and not g and pc.get("cpu") is not None:
        segs.append(("CPU %s %%" % ("<1" if pc["cpu"] < 0.5 else round(pc["cpu"])), (205, 200, 188)))
    if gt is not None:
        segs.append(("GPU %d°" % round(gt), tcol(gt)))
    return segs


HEADER_TABS = [("Leiste", "Übersicht"), ("Wetter", "Wetter"), ("Regen", "Regen"), ("Himmel", "Himmel"), ("Angebote", "Spiele"),
               ("Hinweise", "Infos"), ("Cams", "Cams"), ("Studio", "Claude")]


def draw_header_tabs(d, S, W, hh, cy, x_min, x_max, countdown=None, active=None, align="center", alt=None):
    """Reiter direkt in der Kopfzeile: ein Klick oeffnet die Uebersicht auf diesem Reiter.
    Steht ein Himmelsereignis in < 24 h an, zeigt der Reiter 'Himmel' den Countdown (gekuerzt, wenn es eng wird).
    Wird es eng: kleinere Schrift, dann kurze Namen ('Start') und engere Abstaende - die Reiter verschwinden nie."""
    HITS["tabs"] = {}
    pw = precip()[0]                            # Reiter heisst wie der erwartete Niederschlag (Schnee, Regen, Hagel ...)
    short_names = {"Leiste": "Start", "Regen": "Radar" if pw == "Niederschlag" else pw.replace("Glatteisregen", "Glatteis")}
    tabs_now = [(t, pw if t == "Regen" else lab) for t, lab in HEADER_TABS]
    cds = []
    if countdown:
        short = countdown[0].split(" · ")[-1].replace("noch ", "")
        name = countdown[0].split(" · ")[0]
        cds = [countdown[0], "%s %s" % (name, short), "★ " + short, "★ Himmel"]
    variants = []
    for names, padx, gap in ((False, 6, 4), (True, 5, 3), (True, 4, 2), (True, 3, 2)):
        for fs in ((11, 10, 9, 8) if padx > 3 else (8, 7)):
            for cd in cds + [None]:
                variants.append((names, padx, gap, fs, cd))
    chosen = None
    for names, padx, gap, fs, cd in variants:
        f = font(S(fs))
        labels = [(t, cd if (t == "Himmel" and cd) else (short_names.get(t, lab) if names else lab)) for t, lab in tabs_now]
        widths = [d.textlength(lab, font=f) + 2 * S(padx) for _t, lab in labels]
        total = sum(widths) + S(gap) * (len(widths) - 1)
        if total <= x_max - x_min:
            chosen = (labels, widths, total, f, S(gap), cd)
            break
    if not chosen:
        if alt:                                 # letzter Ausweg: Datum weicht, Uhrzeit + Statuspunkt bleiben
            xd, r, hc = alt
            d.rectangle([xd - S(2), 0, x_min, hh - S(1)], fill=(0, 0, 0, 0))
            d.ellipse([xd, cy - r, xd + 2 * r, cy + r], fill=hc)
            draw_header_tabs(d, S, W, hh, cy, xd + 2 * r + S(8), x_max, countdown, active, align)
        return
    labels, widths, total, f, gap, cd = chosen
    x = max(x_min, (W - total) / 2) if align == "center" else x_max - total
    if x + total > x_max:
        x = x_max - total
    h2 = S(9)
    active = active or "Leiste"                 # zugeklappt = normale Uebersicht ist aktiv
    for (t, lab), wdt in zip(labels, widths):
        on = t == active
        cdon = t == "Himmel" and cd
        col = countdown[1] if cdon else (GOLD if on else (150, 140, 118))
        fillc, outl = ((48, 40, 24) if on else (22, 20, 18)), (col if (on or cdon) else (62, 56, 44))
        if t == "Studio":                       # eigener blauer Reiter
            col, fillc, outl = WHITE if on else (170, 200, 255), (40, 70, 130) if on else (22, 34, 60), (70, 140, 255)
        d.rounded_rectangle([x, cy - h2, x + wdt, cy + h2], radius=h2, fill=fillc, outline=outl, width=max(1, S(1)))
        d.text((x + wdt / 2, cy), lab, font=f, fill=col, anchor="mm")
        HITS["tabs"][t] = (int(x), 0, int(x + wdt), hh + S(2))
        x += wdt + gap


def render_bar(W, H, st, rounded=True, bg_alpha=255, extras=None):
    """Liefert RGBA: Panel mit bg_alpha, Kopfzeile + Inhalt voll deckend, ausserhalb der Ecken durchsichtig."""
    mini = bool((extras or {}).get("mini"))
    s = H / (MINI_H if mini else BAR_H + HEAD)
    S = lambda v: int(round(v * s))
    Hc = 0 if mini else max(10, int(round(BAR_H * s)))
    hh = H - S(6) if mini else H - Hc
    panel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel)
    r = min(S(26), H // 2 - 1) if rounded else 0
    pd.rounded_rectangle([0, 0, W - 1, H - 1], radius=r, fill=PANEL + (max(1, int(bg_alpha)),),
                         outline=tuple(int(c * 0.45) for c in GOLD) + (max(120, int(bg_alpha)),), width=max(1, S(1.5)))
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw_header(img, S, W, hh, st, S(26), extras)
    if mini:
        HITS["event"], HITS["solar"], HITS["music"] = [], [], []
    else:
        content = render_content(W, Hc, st, extras)
        oy = hh - S(4) if hh > S(4) else hh
        img.alpha_composite(content, (0, oy))
        HITS["event"] = [(x0, y0 + oy, x1, y1 + oy) for (x0, y0, x1, y1) in _EVENT_BOXES]
        HITS["solar"] = [(x0, y0 + oy, x1, y1 + oy) for (x0, y0, x1, y1) in _SOLAR_BOXES]
        HITS["music"] = [(x0, y0 + oy, x1, y1 + oy) for (x0, y0, x1, y1) in _MUSIC_BOXES]
    if bg_alpha < 215:   # durchsichtiger Hintergrund: weicher Schatten haelt Schrift lesbar
        a = img.getchannel("A").filter(ImageFilter.GaussianBlur(max(1, S(2.5))))
        strength = (215 - bg_alpha) / 215
        shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        shadow.putalpha(a.point(lambda v: int(min(255, v * 1.6) * strength)))
        panel = Image.alpha_composite(panel, shadow)
    return Image.alpha_composite(panel, img)


def _title(d, S, x, text, right=None):
    f = font(S(12))
    if right is not None and d.textlength(text, font=f) > right - x:
        text = text.replace(" STUNDEN", " H")              # schmale Spalte: "NIEDERSCHLAG · 12 H"
        text = fit(d, text, f, right - x)
    d.text((x, S(24)), text, font=f, fill=GOLD)


def draw_r_hours(img, d, S, x3, right, w):
    hours = (w.get("hours") or [])[:5]
    _title(d, S, x3, "NÄCHSTE STUNDEN")
    if not hours:
        return
    col = (right - x3) / len(hours)
    if col < S(36):
        hours = hours[:4]
        col = (right - x3) / len(hours)
    for i, h in enumerate(hours):
        cx = int(x3 + col * i + col / 2)
        d.text((cx, S(52)), h["h"], font=font(S(14), False), fill=GREY, anchor="ma")
        paste_icon(img, icon(h["itype"], S(34), PANEL), (cx - S(17), S(76)))
        tc = rgb(w.get("rain_color"), (110, 170, 255)) if h.get("wet") else WHITE
        d.text((cx, S(118)), f"{h['temp']}°", font=font(S(15)), fill=tc, anchor="ma")


def draw_r_tomorrow(img, d, S, x3, right, w):
    t = w.get("tomorrow") or {}
    _title(d, S, x3, "MORGEN")
    paste_icon(img, icon(t.get("itype", "cloudy"), S(62), PANEL), (x3 - S(4), S(46)))
    tx = x3 + S(68)
    hi = f"{t.get('tmax')}°"
    fs = 34
    lo_w = d.textlength(f"/ {t.get('tmin')}°", font=font(S(16), False)) + S(8)
    while fs > 22 and d.textlength(hi, font=font(S(fs))) + lo_w > right - tx:
        fs -= 2
    d.text((tx, S(48) + S((34 - fs) * 0.5)), hi, font=font(S(fs)), fill=WHITE)
    d.text((tx + d.textlength(hi, font=font(S(fs))) + S(8), S(64)), f"/ {t.get('tmin')}°",
           font=font(S(16), False), fill=GREY)
    rp = t.get("rain_prob") or 0
    ptxt = f"{precip(w, tomorrow=True)[0]} {rp} %"
    px, py = (tx, S(92)) if d.textlength(ptxt, font=font(S(14))) <= right - tx else (x3, S(112))   # schmal: unter das Icon
    d.text((px, py), fit(d, ptxt, font(S(14)), right - px), font=font(S(14)),
           fill=rgb(w.get("rain_color"), (110, 170, 255)) if rp >= 50 else GREY)
    if t.get("sunrise") or t.get("sunset"):
        d.text((x3, S(134) if py > S(100) else S(128)), fit(d, f"Sonne {t.get('sunrise') or '–'} – {t.get('sunset') or '–'}",
                                 font(S(13), False), right - x3), font=font(S(13), False), fill=(220, 180, 100))


def draw_r_alerts(img, d, S, x3, right, w):
    alerts = data_alerts()
    if not alerts:
        return
    a = alerts[0]
    col = SEV_COLOR.get(a.get("severity"), (255, 180, 60))
    _title(d, S, x3, "UNWETTER" + (f"  (+{len(alerts) - 1})" if len(alerts) > 1 else ""))
    d.rounded_rectangle([x3, S(46), x3 + S(5), S(120)], radius=S(3), fill=col)
    tx = x3 + S(14)
    d.text((tx, S(44)), fit(d, (a.get("event_de") or "Warnung").title(), font(S(20)), right - tx),
           font=font(S(20)), fill=col)
    y = S(72)
    for ln in wrap(d, a.get("description_de") or a.get("headline_de"), font(S(12), False), right - tx, 3):
        d.text((tx, y), ln, font=font(S(12), False), fill=(215, 215, 220))
        y += S(15)
    on, ex = _local(a.get("onset") or ""), _local(a.get("expires") or "")
    d.text((tx, S(128)), fit(d, f"{_dm(on)} – {_dm(ex)}", font(S(12)), right - tx), font=font(S(12)), fill=GREY)


def draw_r_pollen(img, d, S, x3, right, w):
    items = data_pollen()[:3]
    _title(d, S, x3, "POLLENFLUG HEUTE")
    y = S(50)
    for name, lvl, raw in items:
        col = (120, 200, 110) if lvl < 1.5 else (240, 200, 60) if lvl < 2.5 else (240, 80, 60)
        d.text((x3, y), POLLEN_LABEL.get(name, name), font=font(S(15)), fill=WHITE)
        bx = x3 + S(78)
        d.rounded_rectangle([bx, y + S(5), right, y + S(13)], radius=S(4), fill=(45, 45, 52))
        d.rounded_rectangle([bx, y + S(5), bx + int((right - bx) * min(1, lvl / 3)), y + S(13)],
                            radius=S(4), fill=col)
        y += S(28)


_THUMBS = {}


def _deal_thumb(item, w, h, r):
    """Cover aus cache/deals (vom Hauptskript geladen, wie auf der Uhr), zugeschnitten und abgerundet."""
    import hashlib
    from PIL import ImageOps
    path = os.path.join(os.path.dirname(DEALS_FILE), "deals",
                        hashlib.md5((item.get("image") or "").encode("utf-8")).hexdigest() + ".jpg")
    try:
        key = (path, os.path.getmtime(path), w, h)
    except OSError:
        return None
    if key not in _THUMBS:
        try:
            im = ImageOps.fit(Image.open(path).convert("RGB"), (w, h), Image.LANCZOS).convert("RGBA")
            m = Image.new("L", (w * 3, h * 3), 0)
            ImageDraw.Draw(m).rounded_rectangle([0, 0, w * 3 - 1, h * 3 - 1], radius=r * 3, fill=255)
            im.putalpha(m.resize((w, h), Image.LANCZOS))
            if len(_THUMBS) > 40:
                _THUMBS.clear()
            _THUMBS[key] = im
        except Exception:
            _THUMBS[key] = None
    return _THUMBS[key]


def draw_r_deals(img, d, S, x3, right, w):
    """Gratisspiele (Epic/Steam) und Rabatte von der Steam-Wunschliste - bis zu drei Eintraege mit Cover."""
    items = data_deals()
    order = {"free": 0, "sale": 1, "soon": 2}                 # gratis > Wunschliste > bald gratis
    items = sorted(items, key=lambda i: (order.get(i.get("kind"), 9), -(i.get("pct") or 0)))[:3]
    _title(d, S, x3, "SPIELE-ANGEBOTE")
    if not items:
        d.text((x3, S(56)), "Gerade nichts gratis", font=font(S(15)), fill=GREY)
        d.text((x3, S(78)), "und keine Wunschliste im Angebot.", font=font(S(12), False), fill=DIM)
        return
    tw, th = S(78), S(36)                                     # Steam-Header-Format ~2,15 : 1
    y = S(44)
    for it in items:
        kind = it.get("kind")
        if kind == "free":
            end = _local(it.get("end") or "")
            sub, col = "gratis bis " + (end.strftime("%d.%m.") if end else "?"), (110, 210, 120)
        elif kind == "soon":
            start = _local(it.get("start") or "")
            sub, col = "ab " + (start.strftime("%d.%m.") if start else "?") + " gratis", GOLD
        else:
            pct = it.get("pct")
            sub = ("−%d %% · " % pct if pct else "") + (it.get("final") or it.get("price") or "")
            col = (110, 170, 255)
        store = "Steam-Wunschliste" if kind == "sale" else it.get("store", "")
        th_img = _deal_thumb(it, tw, th, S(5))
        tx = x3
        if th_img is not None:
            img.alpha_composite(th_img, (int(x3), int(y)))
            d.rounded_rectangle([x3, y, x3 + tw, y + th], radius=S(5), outline=col + (150,) if len(col) == 3 else col,
                                width=max(1, S(1)))
            tx = x3 + tw + S(9)
        d.text((tx, y - S(1)), fit(d, it.get("title"), font(S(13)), right - tx), font=font(S(13)), fill=WHITE)
        d.text((tx, y + S(14)), fit(d, sub, font(S(11)), right - tx), font=font(S(11)), fill=col)
        d.text((tx, y + S(27)), fit(d, store, font(S(10), False), right - tx), font=font(S(10), False), fill=DIM)
        y += S(43)


def draw_r_comment(img, d, S, x3, right, w):
    c = data_comment() or {}
    _title(d, S, x3, "KOMMENTAR")
    d.rounded_rectangle([x3, S(48), x3 + S(4), S(122)], radius=S(2), fill=GOLD)
    y = S(48)
    for ln in wrap(d, c.get("text"), font(S(16)), right - x3 - S(14), 4):
        d.text((x3 + S(14), y), ln, font=font(S(16)), fill=GOLD_LIGHT)
        y += S(20)
    if c.get("source"):
        d.text((x3 + S(14), S(132)), f"{c.get('source')} · {c.get('made', '')}", font=font(S(11), False), fill=DIM)


def _planet_text(planets, limit=3):
    """'Saturn SO · Jupiter ab 23:55 · Mars ab 0:15' - was jetzt schon steht, zuerst."""
    now = datetime.now().astimezone()
    soon = now + timedelta(minutes=20)
    ordered = sorted(planets, key=lambda p: (p["from"] > soon, p["from"] if p["from"] > soon else now, p["rank"]))
    parts = []
    for p in ordered[:limit]:
        if p["from"] <= soon:
            parts.append("%s %s" % (p["name"], p["dir"]))
        else:
            parts.append("%s ab %d:%02d" % (p["name"], p["from"].hour, p["from"].minute))
    return " · ".join(parts)


def draw_r_sky(img, d, S, x3, right, w):
    sky = data_sky()
    if not sky:
        return
    a = _astro()
    m = sky["moon"]
    _title(d, S, x3, "HIMMEL HEUTE")
    narrow = (right - x3) < S(200)
    r = S(18) if narrow else S(22)
    cx, cy = x3 + r, S(48) + r
    sc = _sc_mod()
    try:
        sc.draw_moon_disc(img, cx, cy, r, m["phase"])
    except Exception:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(196, 190, 168))
    d = ImageDraw.Draw(img)
    tx = x3 + 2 * r + S(10)
    mw = right - tx
    info = "%d %% · %s %s" % (round(m["illum"] * 100), m["next"], a.when_text(m["next_days"]))
    if m["illum"] >= 0.6:
        info += " · Mond stört Sternsicht"
    if narrow:     # schmale Spalte: Name zweizeilig neben dem Mond, Prozent darunter
        y = S(48)
        for ln in wrap(d, m["name"], font(S(13)), mw, 2):
            d.text((tx, y), ln, font=font(S(13)), fill=WHITE)
            y += S(16)
        d.text((x3, S(90)), fit(d, info, font(S(11), False), right - x3), font=font(S(11), False), fill=GREY)
        y = S(108)
    else:
        d.text((tx, S(50)), fit(d, m["name"], font(S(16)), mw), font=font(S(16)), fill=WHITE)
        d.text((tx, S(72)), fit(d, info, font(S(12), False), mw), font=font(S(12), False), fill=GREY)
        y = S(104)
    pt = _planet_text(sky.get("planets") or [], 2 if narrow else 3)
    fp = font(S(12) if narrow else S(13))
    if pt:
        for ln in wrap(d, pt, fp, right - x3, 2):
            d.text((x3, y), ln, font=fp, fill=(225, 200, 140))
            y += S(16 if narrow else 17)
    else:
        d.text((x3, y), "keine hellen Planeten", font=font(S(12), False), fill=DIM)
        y += S(16)
    ev = data_event()
    st = a.event_short(ev) if ev else a.shower_text(sky.get("showers"), short=narrow)
    if st:
        fs = font(S(11) if narrow else S(12))
        d.text((x3, y + S(3)), fit(d, st, fs, right - x3), font=fs, fill=(150, 175, 255))


_SOLAR_BOXES = []
PLANET_LOOK = {"Merkur": ((175, 165, 155), 2.0), "Venus": ((235, 205, 145), 3.0), "Erde": ((95, 155, 255), 3.4),
               "Mars": ((225, 105, 65), 2.6), "Jupiter": ((225, 185, 135), 5.2), "Saturn": ((230, 205, 145), 4.4),
               "Uranus": ((155, 225, 235), 3.4), "Neptun": ((95, 125, 245), 3.4)}


def draw_r_solar(img, d, S, x3, right, w):
    """Statischer Teil der Sonnensystem-Seite; die Planeten zeichnet render_solar() je Animationsbild."""
    _title(d, S, x3, "SONNENSYSTEM")
    if right - x3 > S(40):           # beim Start ist das Fenster kurz winzig -> keine (negative) Flaeche
        _SOLAR_BOXES.append((x3, S(40), right, S(176)))


_STARS = {}


def _starfield(W, H, s):
    """Fester Sternenhimmel je Groesse (gleiche Sterne in jedem Bild)."""
    key = (W, H)
    if key not in _STARS:
        import random
        rnd = random.Random(42)
        _STARS[key] = [(rnd.uniform(0, W), rnd.uniform(0, H), rnd.uniform(0.3, 1.0), rnd.uniform(0, 6.28))
                       for _ in range(int(W * H / (260 * s * s)) + 10)]
    return _STARS[key]


_ART = {}


def render_solar(W, H, days, s=1.0, t=None, start=None):
    """Ein Bild der Sonnensystem-Animation (solar_art.py): Monatsring ab dem aktuellen Monat, Kugel-Planeten,
    Sternenhimmel, Korona. days = Zeitraffer-Tage ab dem 1. des aktuellen Monats."""
    a = _astro()
    W, H = max(1, int(W)), max(1, int(H))
    if not a or W < 60 or H < 30:              # zu klein fuer die Grafik -> leer statt Fehler
        return Image.new("RGBA", (W, H), (0, 0, 0, 0))
    from datetime import timezone
    key = (int(W), int(H), round(s, 2))
    art = _ART.get(key)
    if art is None:
        sys.path.insert(0, os.path.dirname(SCRIPT))
        import solar_art
        _ART.clear()
        art = _ART[key] = solar_art.SolarArt(W, H, s)
    if start is None:
        n = datetime.now(timezone.utc)
        start = datetime(n.year, n.month, 1, tzinfo=timezone.utc)
    return art.frame(start, days, time.time() if t is None else t, a, font=font)


EVENT_COLOR = {"meteor": (150, 175, 255), "solar": (255, 190, 80), "lunar_total": (235, 110, 80),
               "lunar_part": (220, 160, 120), "lunar_pen": (190, 185, 170)}


def draw_r_event(img, d, S, x3, right, w):
    """Naechstes Himmelsereignis: Name, Termin, Countdown (unter 48 h sekundengenau), kurze Erklaerung."""
    a, e = _astro(), data_event()
    if not (a and e):
        return
    col = EVENT_COLOR.get(e["kind"], GOLD)
    narrow = (right - x3) < S(200)
    _title(d, S, x3, "SELTENES EREIGNIS" if e.get("rare") else "HIMMELSEREIGNIS")
    mw = right - x3
    ft = font(S(15) if narrow else S(17))
    title = (e.get("name") or e["title"]) if narrow else e["title"]
    d.text((x3, S(44)), fit(d, title, ft, mw), font=ft, fill=col)
    d.text((x3, S(66)), fit(d, e["detail"], font(S(11), False), mw), font=font(S(11), False), fill=GREY)
    cd = a.countdown(e)
    fc = font(S(19) if narrow else S(22))
    d.text((x3, S(84)), fit(d, cd, fc, mw), font=fc, fill=WHITE)
    y = S(116)
    fe = font(S(11), False)
    for ln in wrap(d, e.get("explain"), fe, mw, 2 if narrow else 3):
        d.text((x3, y), ln, font=fe, fill=(200, 200, 208))
        y += S(14)


_PRECIP = {"key": None, "val": None}


def precip(w=None, tomorrow=False):
    """(Wort, Farbe, Schluessel) fuer den erwarteten Niederschlag: Regen / Schnee / Schneeregen / Hagel / Glatteisregen,
    ohne Erwartung neutral 'Niederschlag'. Quelle: widgetdata (Open-Meteo-Stundenwerte)."""
    rc = rgb((w or {}).get("rain_color"), (110, 170, 255))
    try:
        wd = _wd()
        xw = (wd.DATA.get("weather") if wd else None) or {}
        if tomorrow:
            days = wd.daily_rows(xw) if wd and xw else []
            k = wd.kind_from_code(days[1].get("weather_code"), days[1].get("temperature_2m_max")) if len(days) > 1 else None
            if k == "rain" and len(days) > 1 and (days[1].get("snowfall_sum") or 0) >= 0.5:
                k = "sleet"
        else:
            key = (xw.get("_ts"), datetime.now().hour)
            if _PRECIP["key"] != key:
                _PRECIP.update(key=key, val=wd.precip_kind(xw) if wd and xw else None)
            k = _PRECIP["val"]
        if k:
            word, col = wd.PRECIP_KIND[k]
            return word, (rc if k == "rain" else col), k
    except Exception:
        pass
    return "Niederschlag", rc, None


def draw_rain_outlook(d, S, x0, x1, y, hours, thr, col):
    """Dezente 24-h-Vorschau: duenne Balken (Hoehe = Regenwahrscheinlichkeit), Strich um Mitternacht."""
    n = len(hours)
    if not n:
        return
    gap = max(1, S(1))
    bw = (x1 - x0 - gap * (n - 1)) / n
    hmax = S(12)
    dim = tuple(int(c * 0.75) for c in col)
    for i, h in enumerate(hours):
        p = float(h.get("p") or 0) / 100.0
        wet = float(h.get("mm") or 0) >= thr
        bx = int(x0 + i * (bw + gap))
        bh = max(S(1.5), int(hmax * p))
        c = col if wet else (dim if p >= 0.3 else (55, 55, 64))
        d.rectangle([bx, y + hmax - bh, max(bx, int(bx + bw) - 1), y + hmax], fill=c)
        if h.get("h") == "00" and i:
            d.line([bx - 1, y - S(2), bx - 1, y + hmax + S(1)], fill=(110, 110, 120), width=max(1, S(1)))


def draw_now(img, d, S, x2, right, w, strips=True):
    acc = rgb(w.get("accent"), GOLD)
    paste_icon(img, icon(w.get("itype"), S(78), PANEL), (x2 - S(4), S(20)))
    tt, fs = f"{w['temp']}°", 54
    while fs > 28 and d.textlength(tt, font=font(S(fs))) > right - (x2 + S(80)):
        fs -= 2                                             # z. B. "-12°" darf nicht ueber den Trenner laufen
    d.text((x2 + S(80), S(18) + S((54 - fs) * 0.6)), tt, font=font(S(fs)), fill=WHITE)
    mw = right - x2
    d.text((x2, S(104)), fit(d, w.get("desc"), font(S(18)), mw), font=font(S(18)), fill=acc)
    line2 = f"{w['tmin']}° / {w['tmax']}°"
    if w.get("feels") is not None and abs(w["feels"] - w["temp"]) >= 3:
        line2 += f" · gefühlt {w['feels']}°"
    d.text((x2, S(130)), fit(d, line2, font(S(14), False), mw), font=font(S(14), False), fill=GREY)
    hc = rgb(w.get("rain_color"), (110, 170, 255)) if w.get("wet") else (140, 205, 150)
    hint = w.get("hint") or ""
    if not strips and not any(k in hint for k in ("Frost", "Glätte", "Gewitter")):
        # Regen steht links gross -> hier das naechste Himmelsereignis (immer sichtbar)
        try:
            ev, a = data_event(), _astro()
            if ev and a:
                hint, hc = a.event_short(ev), EVENT_COLOR.get(ev["kind"], GOLD)
        except Exception:
            pass
    d.text((x2, S(152)), fit(d, hint, font(S(14)), mw), font=font(S(14)), fill=hc)
    rs = (w.get("rain15") or [])[:8]
    thr = float(w.get("rain_thr") or 0.1)
    rc = rgb(w.get("rain_color"), (110, 170, 255))
    r24 = (w.get("rain24") or [])[:24]
    if not strips:
        return
    if any(float(v or 0) >= thr for v in rs):       # Regen in 2 h: genaue 15-min-Balken
        draw_rain_strip(d, S, x2, min(right, x2 + S(168)), S(174), rs, thr, rc)
    elif any(float(h.get("p") or 0) >= 40 or float(h.get("mm") or 0) >= thr for h in r24):
        draw_rain_outlook(d, S, x2, min(right, x2 + S(168)), S(176), r24, thr, rc)   # dezent: naechste 24 h


def draw_r_rain(img, d, S, x0, right, w):
    """Grosse Regenvorschau: Regen in 2 h -> 15-min-Balken mit Menge, sonst 12 h Regenwahrscheinlichkeit."""
    word, rc, _k = precip(w)
    thr = float(w.get("rain_thr") or 0.1)
    rs = [float(v or 0) for v in (w.get("rain15") or [])[:8]]
    r24 = (w.get("rain24") or [])[:12]
    soon = any(v >= thr for v in rs)
    hint = w.get("hint") or ""
    wet_any = soon or any(float(h.get("mm") or 0) >= thr or float(h.get("p") or 0) >= 40 for h in r24)
    if not wet_any:
        word = "Niederschlag"                       # im gezeigten Zeitraum nichts erwartet -> neutral
    _title(d, S, x0, ("%s · 2 STUNDEN" if soon else "%s · 12 STUNDEN") % word.upper(), right)
    hc = rc if wet_any else (140, 205, 150)
    if not wet_any and not hint.startswith(("Trocken", "Kein")):
        hint = "bleibt trocken"
    d.text((x0, S(44)), fit(d, hint, font(S(15)), right - x0), font=font(S(15)), fill=hc)
    top, base = S(70), S(150)
    hmax = base - top
    d.line([x0, base, right, base], fill=(70, 66, 56), width=max(1, S(1)))
    if soon:
        vals, n = rs, len(rs)
        gap = S(4)
        bw = (right - x0 - gap * (n - 1)) / n
        vmax = max(1.2, max(vals))
        for i, v in enumerate(vals):
            bx = int(x0 + i * (bw + gap))
            bh = int(hmax * min(1.0, v / vmax)) if v >= thr else S(2)
            col = rc if v >= thr else (55, 55, 64)
            d.rounded_rectangle([bx, base - bh, int(bx + bw), base], radius=S(2), fill=col)
            if v >= thr and bh > S(16):
                d.text((bx + bw / 2, base - bh + S(3)), ("%.1f" % v).replace(".", ","), font=font(S(9)),
                       fill=(15, 20, 35), anchor="ma")
        for i, lab in ((0, "jetzt"), (4, "+1 h"), (7, "+2 h")):
            bx = x0 + i * (bw + gap) + (bw if i == 7 else 0)
            d.text((bx, base + S(6)), lab, font=font(S(10), False), fill=GREY, anchor="ra" if i == 7 else "la")
        d.text((x0, S(178)), "mm je 15 min", font=font(S(9), False), fill=DIM)
    else:
        n = max(1, len(r24))
        gap = S(2)
        bw = (right - x0 - gap * (n - 1)) / n
        y40 = base - int(hmax * 0.4)
        for xx in range(int(x0), int(right), max(2, S(5))):
            d.line([xx, y40, xx + max(1, S(2)), y40], fill=(60, 60, 70), width=1)
        for i, h in enumerate(r24):
            p = float(h.get("p") or 0) / 100.0
            wet = float(h.get("mm") or 0) >= thr
            bx = int(x0 + i * (bw + gap))
            bh = max(S(2), int(hmax * p))
            col = rc if wet else (tuple(int(c * 0.6) for c in rc) if p >= 0.3 else (60, 62, 72))
            d.rounded_rectangle([bx, base - bh, int(bx + bw), base], radius=S(2), fill=col)
            if i % 3 == 0:
                d.text((bx + bw / 2, base + S(6)), h.get("h", ""), font=font(S(10), False), fill=GREY, anchor="ma")
        d.text((x0, S(178)), "Wahrscheinlichkeit, Linie = 40 %", font=font(S(9), False), fill=DIM)


def draw_game_compact(img, d, S, x3, right, g):
    """Rechte Spalte beim Spielen: Name, Sitzung, FPS und Leistungsbalken."""
    acc = rgb(g.get("accent"), (60, 255, 94))
    st = g.get("stats") or {}
    mins = int(max(0, time.time() - (g.get("start") or time.time())) // 60)
    d.text((x3, S(22)), fit(d, (g.get("name") or "Spiel").upper(), font(S(12)), right - x3), font=font(S(12)), fill=acc)
    info = "%d:%02d h" % (mins // 60, mins % 60) + (f"  ·  {int(g['fps'])} FPS" if g.get("fps") else "")
    d.text((x3, S(38)), fit(d, info, font(S(14)), right - x3), font=font(S(14)), fill=WHITE)
    rows = []
    t = st.get("gpu_temp")
    if t is not None:
        tc = (110, 210, 120) if t < 70 else (240, 200, 60) if t < 80 else (240, 70, 60)
        rows.append(("GPU-Temp", f"{int(t)} °C", t / 95, tc))
    if st.get("gpu_percent") is not None:
        rows.append(("GPU", f"{int(st['gpu_percent'])} %", st["gpu_percent"] / 100, acc))
    if st.get("cpu_percent") is not None:
        rows.append(("CPU", f"{int(st['cpu_percent'])} %", st["cpu_percent"] / 100, acc))
    if st.get("gpu_mem_used") is not None and st.get("gpu_mem_total"):
        rows.append(("VRAM", f"{st['gpu_mem_used']:.1f}/{st['gpu_mem_total']:.0f} GB",
                     st["gpu_mem_used"] / st["gpu_mem_total"], acc))
    y = S(62)
    for label, val, frac, col in rows[:4]:
        d.text((x3, y), label, font=font(S(11), False), fill=GREY)
        d.text((right, y), val, font=font(S(12)), fill=WHITE, anchor="ra")
        d.rounded_rectangle([x3, y + S(15), right, y + S(20)], radius=S(3), fill=(45, 45, 52))
        d.rounded_rectangle([x3, y + S(15), x3 + int((right - x3) * max(0, min(1, frac))), y + S(20)],
                            radius=S(3), fill=col)
        y += S(28)


def _battery(d, S, x0, y0, x1, y1, pct, col, cells=10):
    """Akku-Balken mit Zellen, gefuellt nach Verbrauch."""
    nub = S(4)
    if x1 - nub - x0 < S(30):           # beim Start ist das Fenster kurz zu schmal
        return
    d.rounded_rectangle([x0, y0, x1 - nub, y1], radius=S(3), outline=(150, 150, 158), width=max(1, S(1.5)))
    d.rectangle([x1 - nub + 1, y0 + (y1 - y0) // 3, x1, y1 - (y1 - y0) // 3], fill=(150, 150, 158))
    ix0, iy0, ix1, iy1 = x0 + S(3.5), y0 + S(3.5), x1 - nub - S(3.5), y1 - S(3.5)
    gap = max(1, S(2))
    cw = (ix1 - ix0 - gap * (cells - 1)) / float(cells)
    full = (pct or 0) / 100.0 * cells
    for i in range(cells):
        cx0, cx1 = int(ix0 + i * (cw + gap)), int(ix0 + i * (cw + gap) + cw)
        col = claude_usage.cell_color(i, cells) if claude_usage else col     # Stufen gruen -> rot
        if i + 1 <= full:
            d.rectangle([cx0, iy0, cx1, iy1], fill=col)
        elif i < full:
            d.rectangle([cx0, iy0, cx0 + max(1, int((cx1 - cx0) * (full - i))), iy1], fill=col)
        else:
            d.rectangle([cx0, iy0, cx1, iy1], fill=(34, 34, 40))


def draw_r_claude(img, d, S, x3, right, w):
    """Claude-Verbrauch: Session (5 h) und Woche als Akku, Tokens (geschaetzt), Restzeit und Tempo."""
    u = data_claude_usage()
    _title(d, S, x3, "CLAUDE")
    if not u:
        d.text((x3, S(50)), "Noch keine Daten", font=font(S(15)), fill=WHITE)
        for i, ln in enumerate(wrap(d, "Claude Code öffnen und eine Nachricht schicken.", font(S(12), False), right - x3, 3)):
            d.text((x3, S(72) + i * S(15)), ln, font=font(S(12), False), fill=GREY)
        return
    now = time.time()
    try:
        tokens = claude_usage.token_summary(u, now)
    except Exception:
        tokens = {}
    y = S(44)
    for key, label in (("five_hour", "Session"), ("seven_day", "Woche")):
        wv = u.get(key)
        pct = wv["pct"] if wv else None
        col = claude_usage.level_color(pct)
        d.text((x3, y + S(5)), label, font=font(S(12), False), fill=GREY)
        d.text((right, y), f"{pct:.0f}%" if pct is not None else "–", font=font(S(20)), fill=col, anchor="ra")
        _battery(d, S, x3, y + S(22), right, y + S(36), pct, col)
        lines = []
        if wv and wv.get("resets_at"):
            lines.append("Reset in " + claude_usage.fmt_left(wv["resets_at"] - now))
        tk = tokens.get(key) or {}
        if tk.get("used"):
            lines.append(claude_usage.fmt_tokens(tk["used"]) + " Tokens"
                         + (f" · ≈{claude_usage.fmt_tokens(tk['left'])} übrig" if tk.get("left") else ""))
        for i, line in enumerate(lines[:2]):
            d.text((x3, y + S(39) + i * S(12)), fit(d, line, font(S(10), False), right - x3), font=font(S(10), False), fill=DIM)
        y += S(64)
    p = claude_usage.pace(u, "five_hour", now)
    note, ncol = None, DIM
    if u["age"] > 15 * 60:
        note, ncol = "Stand " + claude_usage.fmt_age(u["age"]), (200, 150, 70)
    elif p:
        note, ncol = (("Tempo reicht", (80, 200, 110)) if p[0] == "ok"
                      else ("leer in ~" + claude_usage.fmt_left(p[1]), (235, 70, 60)))
    if note:
        f = font(S(10), False)
        d.text((right, S(26)), fit(d, note, f, right - x3 - S(62)), font=f, fill=ncol, anchor="ra")


PAGE_DRAW = {"hours": draw_r_hours, "tomorrow": draw_r_tomorrow, "alerts": draw_r_alerts,
             "pollen": draw_r_pollen, "deals": draw_r_deals, "comment": draw_r_comment, "sky": draw_r_sky,
             "event": draw_r_event, "solar": draw_r_solar, "hints": draw_r_hints, "claude_usage": draw_r_claude,
             "rain": lambda img, d, S, x, r, w: draw_r_rain(img, d, S, x, r, w)}


_MUSIC_BOXES = []
_VOLUME = {"show": None}        # (wert 0..1, bis) - wird beim Mausrad gesetzt


def draw_music(img, d, S, x3, right, st, tr):
    d.text((x3, S(24)), "NOW PLAYING", font=font(S(12)), fill=GOLD)
    _MUSIC_BOXES.append((x3 - S(8), S(16), right + S(8), S(176)))
    vs = _VOLUME["show"]
    if vs and time.time() < vs[1]:
        txt = "Lautstärke %d %%" % round(vs[0] * 100)
        fv = font(S(11))
        tw = d.textlength(txt, font=fv)
        d.rounded_rectangle([right - tw - S(16), S(20), right, S(38)], radius=S(9), fill=(40, 36, 28), outline=GOLD)
        d.text((right - S(8), S(29)), txt, font=fv, fill=GOLD, anchor="rm")
    tx = x3
    cov = (st or {}).get("cover")
    if cov and os.path.exists(cov):
        try:
            with Image.open(cov) as c:
                c = c.convert("RGB").resize((S(70), S(70)), Image.LANCZOS)
            img.paste(c, (x3, S(46)))
            tx = x3 + S(80)
        except Exception:
            pass
    tw = right - tx
    y = S(46)
    for ln in wrap(d, tr.get("title"), font(S(17)), tw, 2):
        d.text((tx, y), ln, font=font(S(17)), fill=WHITE)
        y += S(21)
    d.text((tx, y + S(2)), fit(d, tr.get("artist"), font(S(14), False), tw), font=font(S(14), False), fill=GREY)
    dur = tr.get("duration") or 0
    if dur and right - x3 > S(20):      # beim Start ist das Fenster kurz zu schmal
        pos = (tr.get("position") or 0) + max(0, time.time() - (tr.get("pos_at") or time.time()))
        pos = min(pos, dur)
        yb = S(150)
        d.rounded_rectangle([x3, yb, right, yb + S(5)], radius=S(3), fill=(50, 50, 58))
        d.rounded_rectangle([x3, yb, x3 + int((right - x3) * pos / dur), yb + S(5)], radius=S(3), fill=GOLD)
        mmss = lambda v: "%d:%02d" % (int(v) // 60, int(v) % 60)
        d.text((x3, yb + S(10)), mmss(pos), font=font(S(11), False), fill=DIM)
        d.text((right, yb + S(10)), "-" + mmss(dur - pos), font=font(S(11), False), fill=DIM, anchor="ra")


def draw_game(img, d, S, x2, x3, div2, right, H, g):
    acc = rgb(g.get("accent"), (60, 255, 94))
    st = g.get("stats") or {}
    d.text((x2, S(24)), "GAMING", font=font(S(12)), fill=acc)
    y = S(44)
    for ln in wrap(d, g.get("name") or "Spiel", font(S(20)), div2 - x2 - S(14), 2):
        d.text((x2, y), ln, font=font(S(20)), fill=WHITE)
        y += S(24)
    mins = int(max(0, time.time() - (g.get("start") or time.time())) // 60)
    d.text((x2, S(104)), "%d:%02d h" % (mins // 60, mins % 60), font=font(S(30)), fill=WHITE)
    d.text((x2, S(142)), "Sitzung", font=font(S(12), False), fill=GREY)
    if g.get("fps"):
        d.text((div2 - S(14), S(104)), f"{int(g['fps'])}", font=font(S(30)), fill=acc, anchor="ra")
        d.text((div2 - S(14), S(142)), "FPS", font=font(S(12), False), fill=GREY, anchor="ra")
    d.line([div2, S(28), div2, H - S(28)], fill=(48, 44, 36), width=max(1, S(1.2)))

    rows = []
    t = st.get("gpu_temp")
    if t is not None:
        tc = (110, 210, 120) if t < 70 else (240, 200, 60) if t < 80 else (240, 70, 60)
        rows.append(("GPU-Temp", f"{int(t)} °C", t / 95, tc))
    if st.get("gpu_percent") is not None:
        rows.append(("GPU", f"{int(st['gpu_percent'])} %", st["gpu_percent"] / 100, acc))
    if st.get("cpu_percent") is not None:
        rows.append(("CPU", f"{int(st['cpu_percent'])} %", st["cpu_percent"] / 100, acc))
    if st.get("gpu_mem_used") is not None and st.get("gpu_mem_total"):
        rows.append(("VRAM", f"{st['gpu_mem_used']:.1f}/{st['gpu_mem_total']:.0f} GB",
                     st["gpu_mem_used"] / st["gpu_mem_total"], acc))
    y = S(26)
    for label, val, frac, col in rows[:4]:
        d.text((x3, y), label, font=font(S(12), False), fill=GREY)
        d.text((right, y), val, font=font(S(13)), fill=WHITE, anchor="ra")
        d.rounded_rectangle([x3, y + S(18), right, y + S(24)], radius=S(3), fill=(45, 45, 52))
        d.rounded_rectangle([x3, y + S(18), x3 + int((right - x3) * max(0, min(1, frac))), y + S(24)],
                            radius=S(3), fill=col)
        y += S(36)


DETAIL_W, DETAIL_H = 410, None          # Grundmass Detailfenster (Hoehe = Leiste)


def render_detail(W, H, ev, bg_alpha=255, rounded=True):
    """Detailfenster zum Himmelsereignis: ausfuehrliche Erklaerung, Zeitplan, Tipps, Countdown."""
    a = _astro()
    s = H / (BAR_H + HEAD)
    S = lambda v: int(round(v * s))
    panel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(panel).rounded_rectangle([0, 0, W - 1, H - 1], radius=S(22) if rounded else 0,
                                            fill=PANEL + (max(1, int(bg_alpha)),),
                                            outline=tuple(int(c * 0.45) for c in GOLD) + (max(120, int(bg_alpha)),), width=max(1, S(1.5)))
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = S(16)
    x, right = pad, W - pad
    mw = right - x
    col = EVENT_COLOR.get(ev["kind"], GOLD)
    y = S(12)
    d.text((x, y), "SELTENES EREIGNIS" if ev.get("rare") else "HIMMELSEREIGNIS", font=font(S(10)), fill=GOLD)
    d.text((right, y), "Klick = schließen", font=font(S(9), False), fill=DIM, anchor="ra")
    y += S(15)
    d.text((x, y), fit(d, ev["title"], font(S(15)), mw), font=font(S(15)), fill=col)
    y += S(19)
    cdt = a.countdown(ev)
    d.text((x, y), cdt, font=font(S(11)), fill=WHITE)
    cx = x + d.textlength(cdt, font=font(S(11))) + S(10)
    d.text((cx, y + S(1)), fit(d, ev["detail"], font(S(10), False), right - cx), font=font(S(10), False), fill=GREY)
    y += S(16)
    d.line([x, y, right, y], fill=(48, 44, 36), width=max(1, S(1)))
    y += S(6)
    f = font(S(10), False)
    for ln in wrap(d, ev.get("about") or ev.get("explain"), f, mw, 3):
        d.text((x, y), ln, font=f, fill=(205, 205, 212))
        y += S(13)
    y += S(3)
    for ln in wrap(d, ev.get("plan"), font(S(10)), mw, 3):
        d.text((x, y), ln, font=font(S(10)), fill=(225, 200, 140))
        y += S(13)
    y += S(3)
    for tip in (ev.get("tips") or [])[:3]:
        lines = wrap(d, tip, f, mw - S(8), 2)
        if y + S(13) * len(lines) > H - S(8):
            break
        d.ellipse([x, y + S(5), x + S(3), y + S(8)], fill=col)
        for ln in lines:
            d.text((x + S(8), y), ln, font=f, fill=(185, 185, 195))
            y += S(13)
    if bg_alpha < 215:
        al = img.getchannel("A").filter(ImageFilter.GaussianBlur(max(1, S(2.5))))
        strength = (215 - bg_alpha) / 215
        shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        shadow.putalpha(al.point(lambda v: int(min(255, v * 1.6) * strength)))
        panel = Image.alpha_composite(panel, shadow)
    return Image.alpha_composite(panel, img)


# ------------------------------------------------------------------ Uebersichtsfenster (Reiter)
OV_TABS = ["Wetter", "Regen", "Himmel", "Angebote", "Hinweise", "Cams", "Studio"]
OV_W, OV_H = 900, 560                     # Grundmass, wird auf die Fenstergroesse skaliert
OV_HITS = {}
OV_LINKS = []                             # [(box, url)] im Uebersichts-Raster -> Klick oeffnet den Browser
CAMS_CFG = []                             # Webcams aus widget_config.json ("webcams")
_WD = {"mod": None}
_RADAR_CACHE = {}
MONTHS_DE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
             "November", "Dezember"]


def _ov_head(d, S, x, y, text):
    d.text((x, y), text, font=font(S(13)), fill=GOLD)


def _wd():
    """widgetdata-Modul (Zusatzdaten fuers aufgeklappte Widget) oder None."""
    if _WD["mod"] is None:
        try:
            sys.path.insert(0, os.path.dirname(SCRIPT))
            import widgetdata
            widgetdata.warm_from_cache()
            _WD["mod"] = widgetdata
        except Exception:
            _WD["mod"] = False
    return _WD["mod"] or None


def _card(d, S, x0, y0, x1, y1, title=None):
    d.rounded_rectangle([x0, y0, x1, y1], radius=S(10), fill=(14, 14, 18), outline=(46, 42, 34), width=max(1, S(1)))
    if title:
        d.text((x0 + S(12), y0 + S(9)), title, font=font(S(11)), fill=GOLD)


def _link(box, url):
    OV_LINKS.append((tuple(int(v) for v in box), url))


def _bar(d, S, x, y, w, frac, col, h=7):
    d.rounded_rectangle([x, y, x + w, y + S(h)], radius=S(h / 2), fill=(42, 42, 50))
    if frac > 0:
        d.rounded_rectangle([x, y, x + max(S(h), int(w * min(1.0, frac))), y + S(h)], radius=S(h / 2), fill=col)


def _lvl_col(v, good, bad):
    if v is None:
        return GREY
    return (120, 200, 110) if v < good else (240, 200, 60) if v < bad else (240, 80, 60)


def _hm(dt):
    return dt.strftime("%H:%M") if dt else "–"


WEEKDAYS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]


def ov_weather(img, d, S, W, H, st):
    w = ((st or {}).get("weather") or {}) if is_fresh(st) else {}
    wd = _wd()
    xw = (wd.DATA.get("weather") if wd else None) or {}
    cur = xw.get("current") or {}
    if not w and not cur:
        d.text((S(30), S(90)), "Noch keine Wetterdaten – läuft die SmartClock?", font=font(S(18)), fill=GREY)
        return
    sc = _sc_mod()
    # --- jetzt
    temp = w.get("temp", round(cur.get("temperature_2m", 0)))
    paste_icon(img, icon(w.get("itype") or "cloudy", S(84), PANEL), (S(22), S(60)))
    d.text((S(112), S(58)), f"{temp}°", font=font(S(58)), fill=WHITE)
    d.text((S(30), S(140)), fit(d, w.get("desc") or "", font(S(19)), S(300)), font=font(S(19)), fill=rgb(w.get("accent"), GOLD))
    line = f"{w.get('tmin', '–')}° / {w.get('tmax', '–')}°" + (f"  ·  gefühlt {w['feels']}°" if w.get("feels") is not None else "")
    d.text((S(30), S(164)), line, font=font(S(14), False), fill=GREY)
    hum = (wd.hourly_rows(xw, 1) or [{}])[0].get("relative_humidity_2m") if wd and xw else None
    if cur.get("dew_point_2m") is not None:
        d.text((S(30), S(184)), "Taupunkt %d°" % round(cur["dew_point_2m"]) + (" · Feuchte %d %%" % hum if hum is not None else ""),
               font=font(S(13), False), fill=GREY)
    t = w.get("today") or {}
    d.text((S(30), S(202)), "Sonne %s – %s" % (t.get("sunrise", "–"), t.get("sunset", "–")), font=font(S(13), False),
           fill=(220, 180, 100))
    # --- 7 Tage
    days = wd.daily_rows(xw)[:7] if wd and xw else []
    x0 = S(340)
    d.text((x0, S(62)), "7 TAGE", font=font(S(12)), fill=GOLD)
    # --- Schalter lokale Wetterstation (USB), rechts oben
    on = bool((read_json(CONFIG_FILE) or {}).get("station_enabled"))
    stw = w.get("station") or {}
    lab = "Station: aus"
    if on:
        lab = "Station: an" if stw.get("innen_temp") is not None else "Station: an · keine Daten"
    xr = W - S(30)
    pills = ([(lab, "station-toggle:")] if on or station_vorhanden() else [])     # ohne Station kein Schalter
    for txt, url in pills + ([("Max/Min löschen", "station-maxmin:")] if on else []):
        lw = d.textlength(txt, font=font(S(10)))
        d.rounded_rectangle([xr - lw - S(12), S(56), xr, S(74)], radius=S(8),
                            fill=tuple(int(c * (0.3 if on and url == "station-toggle:" else 0.14)) for c in GOLD),
                            outline=tuple(int(c * 0.45) for c in GOLD))
        d.text((xr - S(6), S(65)), txt, font=font(S(10)), fill=GOLD_LIGHT, anchor="rm")
        _link((xr - lw - S(12), S(56), xr, S(74)), url)
        xr -= lw + S(20)
    if not days:
        d.text((x0, S(90)), "lädt …", font=font(S(13), False), fill=DIM)
    colw = (W - S(30) - x0) / 7
    for i, dy in enumerate(days):
        cx = int(x0 + colw * i + colw / 2)
        lab = "Heute" if i == 0 else WEEKDAYS[dy["day"].weekday()]
        d.text((cx, S(84)), lab, font=font(S(12), i == 0), fill=WHITE if i == 0 else GREY, anchor="ma")
        it = "cloudy"
        try:
            it = sc.icon_type_for_code(int(dy.get("weather_code") or 3), True)
        except Exception:
            pass
        paste_icon(img, icon(it, S(38), PANEL), (cx - S(19), S(102)))
        d.text((cx, S(144)), "%d°" % round(dy.get("temperature_2m_max") or 0), font=font(S(15)), fill=WHITE, anchor="ma")
        d.text((cx, S(163)), "%d°" % round(dy.get("temperature_2m_min") or 0), font=font(S(12), False), fill=GREY, anchor="ma")
        rp = dy.get("precipitation_probability_max") or 0
        d.text((cx, S(181)), "%d %%" % rp, font=font(S(11), False), fill=(110, 170, 255) if rp >= 50 else DIM, anchor="ma")
        sn = dy.get("snowfall_sum") or 0
        if sn >= 0.5:
            d.text((cx, S(196)), "❄ %d cm" % round(sn), font=font(S(10)), fill=(200, 225, 255), anchor="ma")
    # --- Wind | Glaette | Schnee
    rows = wd.hourly_rows(xw, 24) if wd and xw else []
    y0, y1 = S(226), S(358)
    tw = (W - S(60) - S(20)) / 3
    xs = [S(30) + k * (tw + S(10)) for k in range(3)]
    # Wind
    _card(d, S, xs[0], y0, xs[0] + tw, y1, "WIND")
    cx, cy, r = xs[0] + S(52), y0 + S(78), S(34)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(70, 64, 50), width=max(1, S(1.2)))
    for k, lab in enumerate("NOSW"):
        a = math.radians(k * 90)
        d.text((cx + math.sin(a) * (r + S(9)), cy - math.cos(a) * (r + S(9))), lab, font=font(S(10)), fill=DIM, anchor="mm")
    if cur.get("wind_direction_10m") is not None:
        a = math.radians(cur["wind_direction_10m"] + 180)          # Pfeil zeigt, wohin der Wind weht
        tip = (cx + math.sin(a) * r * 0.85, cy - math.cos(a) * r * 0.85)
        tail = (cx - math.sin(a) * r * 0.6, cy + math.cos(a) * r * 0.6)
        d.line([tail, tip], fill=GOLD, width=max(2, S(3)))
        for side in (-0.45, 0.45):
            b = a + math.pi + side
            d.line([tip, (tip[0] + math.sin(b) * S(11), tip[1] - math.cos(b) * S(11))], fill=GOLD, width=max(2, S(3)))
        d.text((xs[0] + S(112), y0 + S(40)), "%d km/h" % round(cur.get("wind_speed_10m") or 0), font=font(S(18)), fill=WHITE)
        comp = ["N", "NO", "O", "SO", "S", "SW", "W", "NW"][int(((cur["wind_direction_10m"] % 360) + 22.5) // 45) % 8]
        d.text((xs[0] + S(112), y0 + S(64)), "Böen %d · aus %s" % (round(cur.get("wind_gusts_10m") or 0), comp),
               font=font(S(13), False), fill=GREY)
    if rows:
        gmax = max(30, max((r.get("wind_gusts_10m") or 0) for r in rows[:12]))
        bx, bw = xs[0] + S(112), (tw - S(124)) / 12
        for i, rr in enumerate(rows[:12]):
            g = (rr.get("wind_gusts_10m") or 0) / gmax
            v = (rr.get("wind_speed_10m") or 0) / gmax
            xx = int(bx + i * bw)
            d.rectangle([xx, y1 - S(14) - int(S(26) * g), xx + max(1, int(bw) - 2), y1 - S(14)], fill=(70, 66, 56))
            d.rectangle([xx, y1 - S(14) - int(S(26) * v), xx + max(1, int(bw) - 2), y1 - S(14)], fill=GOLD)
        d.text((bx, y1 - S(12)), "12 h", font=font(S(9), False), fill=DIM)
    # Glaette
    _card(d, S, xs[1], y0, xs[1] + tw, y1, "GLÄTTE")
    lvl, why = wd.ice_risk(rows) if rows else (None, "lädt …")
    lc = {0: (120, 200, 110), 1: (240, 200, 60), 2: (245, 140, 50), 3: (240, 70, 60)}.get(lvl, GREY)
    d.ellipse([xs[1] + S(14), y0 + S(36), xs[1] + S(30), y0 + S(52)], fill=lc)
    for i, ln in enumerate(wrap(d, why, font(S(13)), tw - S(50), 2)):
        d.text((xs[1] + S(38), y0 + S(34) + i * S(17)), ln, font=font(S(13)), fill=lc)
    if rows:
        r0 = rows[0]
        vals = [("Luft", r0.get("temperature_2m")), ("Boden", r0.get("soil_temperature_0cm")), ("Taupunkt", r0.get("dew_point_2m"))]
        for i, (lab, v) in enumerate(vals):
            yy = y0 + S(76) + i * S(18)
            d.text((xs[1] + S(14), yy), lab, font=font(S(12), False), fill=GREY)
            d.text((xs[1] + tw - S(14), yy), "–" if v is None else "%.1f°" % v, font=font(S(13)),
                   fill=(150, 200, 255) if (v is not None and v <= 0) else WHITE, anchor="ra")
    # Schnee
    _card(d, S, xs[2], y0, xs[2] + tw, y1, "SCHNEE")
    if rows:
        new24 = sum((r.get("snowfall") or 0) for r in rows[:24])
        depth = cur.get("snow_depth")
        fl = [r.get("freezing_level_height") for r in rows[:12] if r.get("freezing_level_height") is not None]
        items = [("Neuschnee 24 h", "%.0f cm" % new24 if new24 >= 0.5 else "–"),
                 ("Schneehöhe", "%.0f cm" % (depth * 100) if depth else "–"),
                 ("Schneefallgrenze", "%d m" % (round(min(fl) / 50) * 50) if fl else "–")]
        hdr = ("❄ Schnee in Sicht", (200, 225, 255)) if new24 >= 0.5 else ("kein Schnee in Sicht", (140, 205, 150))
        d.text((xs[2] + S(14), y0 + S(36)), hdr[0], font=font(S(14)), fill=hdr[1])
        for i, (lab, v) in enumerate(items):
            yy = y0 + S(66) + i * S(20)
            d.text((xs[2] + S(14), yy), lab, font=font(S(12), False), fill=GREY)
            d.text((xs[2] + tw - S(14), yy), v, font=font(S(13)), fill=WHITE, anchor="ra")
    # --- Luft + UV | Warnungen + Pollen
    y0, y1 = S(370), S(548)
    xl1 = S(30) + 2 * tw + S(10)
    _card(d, S, S(30), y0, xl1, y1, "LUFT & UV")
    air = (wd.DATA.get("air") if wd else None) or {}
    ac = air.get("current") or {}
    if ac:
        aqi = ac.get("european_aqi")
        if aqi is not None:
            txt, col = ("gut", (120, 200, 110)) if aqi <= 40 else ("mäßig", (240, 200, 60)) if aqi <= 60 else ("schlecht", (240, 80, 60))
            d.text((xl1 - S(14), y0 + S(9)), "Luftqualität %s (%d)" % (txt, aqi), font=font(S(12)), fill=col, anchor="ra")
        rows_a = [("Feinstaub PM2,5", ac.get("pm2_5"), 50, 10, 25), ("Feinstaub PM10", ac.get("pm10"), 100, 20, 50),
                  ("Ozon", ac.get("ozone"), 240, 100, 180), ("Stickstoffdioxid", ac.get("nitrogen_dioxide"), 200, 40, 120),
                  ("Saharastaub", ac.get("dust"), 200, 50, 100)]
        lw = S(130)
        bw = (xl1 - S(30)) * 0.46 - lw
        for i, (lab, v, mx, good, bad) in enumerate(rows_a):
            yy = y0 + S(34) + i * S(26)
            d.text((S(44), yy), lab, font=font(S(12), False), fill=GREY)
            _bar(d, S, S(44) + lw, yy + S(4), bw, (v or 0) / mx, _lvl_col(v, good, bad))
            d.text((S(44) + lw + bw + S(8), yy), "–" if v is None else "%d" % round(v), font=font(S(12)), fill=WHITE)
        # UV-Kurve heute
        hx0 = S(30) + (xl1 - S(30)) * 0.56
        hx1 = xl1 - S(16)
        hy0, hy1 = y0 + S(56), y1 - S(24)
        d.text((hx0, y0 + S(34)), "UV heute · jetzt %.0f" % (ac.get("uv_index") or 0), font=font(S(11)), fill=(255, 170, 60))
        hh = (air.get("hourly") or {})
        ts, uv = hh.get("time") or [], hh.get("uv_index") or []
        today = datetime.now().strftime("%Y-%m-%d")
        pts = [(int(t[11:13]), u or 0) for t, u in zip(ts, uv) if t.startswith(today) and 6 <= int(t[11:13]) <= 20]
        if pts:
            umax = max(4.0, max(u for _h, u in pts))
            poly = [(hx0 + (h - 6) / 14 * (hx1 - hx0), hy1 - (u / umax) * (hy1 - hy0)) for h, u in pts]
            d.polygon([(poly[0][0], hy1)] + poly + [(poly[-1][0], hy1)], fill=(80, 55, 20))
            d.line(poly, fill=(255, 170, 60), width=max(1, S(2)))
            d.line([hx0, hy1, hx1, hy1], fill=(60, 56, 46), width=1)
            for h in (6, 12, 18):
                d.text((hx0 + (h - 6) / 14 * (hx1 - hx0), hy1 + S(3)), "%d" % h, font=font(S(9), False), fill=DIM, anchor="ma")
            nh = datetime.now().hour + datetime.now().minute / 60
            if 6 <= nh <= 20:
                nx = hx0 + (nh - 6) / 14 * (hx1 - hx0)
                d.line([nx, hy0, nx, hy1], fill=(150, 140, 118), width=1)
    else:
        d.text((S(44), y0 + S(40)), "Luftdaten laden …", font=font(S(13), False), fill=DIM)
    kompakt = bool(on and stw.get("innen_temp") is not None)
    if kompakt:                                     # Wetterstation oben, Warnungen + Pollen kompakt darunter
        ym = y0 + S(96)
        _card(d, S, xl1 + S(10), y0, W - S(30), ym, "WETTERSTATION")
        aok = stw.get("aussen_ok", True)
        p = stw.get("druck_abs")

        def tf(t, h):
            return "–" if t is None else ("%.1f° · %d %%" % (t, h or 0)).replace(".", ",")
        cells = [("Innen", tf(stw.get("innen_temp"), stw.get("innen_feuchte")), WHITE),
                 ("Außen" if aok else "Außen · prüfen", tf(stw.get("temp"), stw.get("feuchte")),
                  WHITE if aok else (245, 140, 50)),
                 ("Luftdruck", "%d hPa" % round(druck_relativ(p, xw.get("elevation"), cur.get("temperature_2m")))
                  if p else "–", WHITE),
                 ("Regen Woche", ("%.1f mm" % stw["regen_woche"]).replace(".", ",")
                  if stw.get("regen_woche") is not None else "–", WHITE)]
        verlauf = _STATION.get("verlauf") or []
        _d, trend, tcol = druck_trend(verlauf)
        cw = (W - S(30) - xl1 - S(10) - S(28)) / 2
        for i, (lab, val, col) in enumerate(cells):
            cx, cy = xl1 + S(24) + (i % 2) * cw, y0 + S(30) + (i // 2) * S(32)
            lc = GREY if col == WHITE else col
            if i == 2 and trend:
                lab, lc = "Luftdruck · " + trend, tcol or GREY
            d.text((cx, cy), lab, font=font(S(10), False), fill=lc)
            d.text((cx, cy + S(13)), val, font=font(S(14)), fill=col)
            if i == 2 and len(verlauf) >= 3:        # Mini-Kurve der letzten 24 h rechts neben dem Wert
                kx0 = cx + d.textlength(val, font=font(S(14))) + S(8)
                kx1, ky0, ky1 = cx + cw - S(10), cy + S(15), cy + S(29)
                if kx1 - kx0 > S(24):
                    t1 = verlauf[-1][0]
                    lo, hi = min(p[1] for p in verlauf), max(p[1] for p in verlauf)
                    mid, span = (lo + hi) / 2, max(4.0, hi - lo)      # mind. 4 hPa Spanne, sonst wirkt Rauschen dramatisch
                    pts = [(kx1 - (t1 - t) / 86400 * (kx1 - kx0), (ky0 + ky1) / 2 - (p - mid) / span * (ky1 - ky0))
                           for t, p in verlauf]
                    d.line([kx0, ky1, kx1, ky1], fill=(48, 44, 36), width=1)
                    d.line(pts, fill=tcol or GOLD, width=max(1, S(1.6)))
        y0 = ym + S(10)
    _card(d, S, xl1 + S(10), y0, W - S(30), y1, "WARNUNGEN & POLLEN")
    xx, yy = xl1 + S(24), y0 + S(34)
    al = data_alerts()
    if kompakt:                                     # je eine Zeile, damit beides in die halbe Kachel passt
        yy = y0 + S(30)
        if al:
            a = al[0]
            t = (a.get("event_de") or "Warnung").title() + (" +%d" % (len(al) - 1) if len(al) > 1 else "")
            d.text((xx, yy), fit(d, t, font(S(13)), W - S(44) - xx), font=font(S(13)),
                   fill=SEV_COLOR.get(a.get("severity"), (255, 180, 60)))
        else:
            d.text((xx, yy), "keine Warnungen", font=font(S(13), False), fill=(140, 205, 150))
        pol = data_pollen()
        if pol:
            mx = max(lvl for _n, lvl, _r in pol)
            t = "Pollen: " + ", ".join(POLLEN_LABEL.get(n, n) for n, _l, _r in pol[:4])
            col = (120, 200, 110) if mx < 1.5 else (240, 200, 60) if mx < 2.5 else (240, 80, 60)
        else:
            t, col = "Pollen: keine Belastung", (140, 205, 150)
        d.text((xx, yy + S(20)), fit(d, t, font(S(12), False), W - S(44) - xx), font=font(S(12), False), fill=col)
        return
    if not al:
        d.text((xx, yy), "keine Warnungen", font=font(S(13), False), fill=(140, 205, 150))
        yy += S(22)
    for a in al[:2]:
        col = SEV_COLOR.get(a.get("severity"), (255, 180, 60))
        d.text((xx, yy), fit(d, (a.get("event_de") or "Warnung").title(), font(S(13)), W - S(44) - xx), font=font(S(13)), fill=col)
        yy += S(20)
    yy += S(6)
    pol = data_pollen()[:4]
    if not pol:
        d.text((xx, yy), "Pollen: keine Belastung", font=font(S(12), False), fill=(140, 205, 150))
    for name, lvl, raw in pol:
        col = (120, 200, 110) if lvl < 1.5 else (240, 200, 60) if lvl < 2.5 else (240, 80, 60)
        d.text((xx, yy), POLLEN_LABEL.get(name, name), font=font(S(12), False), fill=WHITE)
        _bar(d, S, xx + S(70), yy + S(4), W - S(44) - xx - S(70), lvl / 3, col)
        yy += S(20)


RADAR_BOX = {"box": None}


def ov_rain(img, d, S, W, H, st):
    w = ((st or {}).get("weather") or {}) if is_fresh(st) else {}
    wd = _wd()
    word, rc, _k = precip(w)
    # --- Radar links
    x0, y0, x1, y1 = S(30), S(60), S(560), S(548)
    _card(d, S, x0, y0, x1, y1, "NIEDERSCHLAGSRADAR · LETZTE 90 MIN")
    RADAR_BOX["box"] = (x0 + S(10), y0 + S(30), x1 - S(10), y1 - S(28))
    rd = (wd.DATA.get("radar") if wd else None) or {}
    if not rd.get("frames"):
        err = (wd.DATA["errors"].get("radar") if wd else None) or ""
        d.text((x0 + S(20), y0 + S(60)), "Radar lädt …" if not err else "Radar nicht verfügbar", font=font(S(15)), fill=GREY)
        if err:
            for i, ln in enumerate(wrap(d, err, font(S(11), False), x1 - x0 - S(40), 3)):
                d.text((x0 + S(20), y0 + S(86) + i * S(15)), ln, font=font(S(11), False), fill=DIM)
    d.text((x1 - S(12), y1 - S(10)), "Radar: Deutscher Wetterdienst", font=font(S(9), False), fill=DIM, anchor="rb")
    # --- rechts: 2 h und 24 h
    xr = S(580)
    d.text((xr, S(62)), fit(d, w.get("hint") or "", font(S(17)), W - S(30) - xr), font=font(S(17)),
           fill=rc if w.get("wet") else (140, 205, 150))
    thr = float(w.get("rain_thr") or 0.1)
    rs = [float(v or 0) for v in (w.get("rain15") or [])[:8]]
    d.text((xr, S(96)), "NÄCHSTE 2 STUNDEN · mm/15 min", font=font(S(11)), fill=GOLD)
    base, hmax = S(196), S(70)
    n = max(1, len(rs))
    gap = S(4)
    bw = (W - S(30) - xr - gap * (n - 1)) / n
    vmax = max(1.2, max(rs or [0]))
    for i, v in enumerate(rs):
        bx = int(xr + i * (bw + gap))
        bh = int(hmax * min(1.0, v / vmax)) if v >= thr else S(3)
        d.rounded_rectangle([bx, base - bh, int(bx + bw), base], radius=S(2), fill=rc if v >= thr else (55, 55, 64))
        if i in (0, 4, 7):
            d.text((bx + bw / 2, base + S(5)), "jetzt" if i == 0 else "+%d min" % (i * 15), font=font(S(10), False), fill=GREY, anchor="ma")
    r24 = (w.get("rain24") or [])[:24]
    d.text((xr, S(236)), "NÄCHSTE 24 STUNDEN · Wahrscheinlichkeit", font=font(S(11)), fill=GOLD)
    base, hmax = S(400), S(140)
    n = max(1, len(r24))
    gap = S(2)
    bw = (W - S(30) - xr - gap * (n - 1)) / n
    for k in (0.5, 1.0):
        yy = base - int(hmax * k)
        d.line([xr, yy, W - S(30), yy], fill=(40, 40, 48), width=1)
        d.text((W - S(30), yy - S(2)), "%d %%" % (k * 100), font=font(S(9), False), fill=DIM, anchor="rb")
    for i, h in enumerate(r24):
        p = float(h.get("p") or 0) / 100.0
        wet = float(h.get("mm") or 0) >= thr
        bx = int(xr + i * (bw + gap))
        bh = max(S(2), int(hmax * p))
        col = rc if wet else (tuple(int(c * 0.6) for c in rc) if p >= 0.3 else (60, 62, 72))
        d.rectangle([bx, base - bh, int(bx + bw), base], fill=col)
        if i % 4 == 0:
            d.text((bx + bw / 2, base + S(5)), h.get("h", ""), font=font(S(10), False), fill=GREY, anchor="ma")
    # Summe heute/morgen aus den 7-Tage-Daten
    xw = (wd.DATA.get("weather") if wd else None) or {}
    days = wd.daily_rows(xw)[:2] if wd and xw else []
    yy = S(440)
    for i, dy in enumerate(days):
        d.text((xr, yy), ("Heute" if i == 0 else "Morgen"), font=font(S(13)), fill=WHITE)
        d.text((W - S(30), yy), "%.1f mm · %d %%" % (dy.get("precipitation_sum") or 0, dy.get("precipitation_probability_max") or 0),
               font=font(S(13), False), fill=GREY, anchor="ra")
        yy += S(24)


def _radar_base_lines(im):
    """DWD-Grundkarte (Warngebiete, flaechig gefuellt) -> nur feine Grenzlinien: haeufigste Farbe = Flaeche
    wird durchsichtig, alles andere hellgrau."""
    small = im.convert("RGB").resize((160, 120))
    fill = max(small.getcolors(160 * 120) or [(0, (0, 0, 0))])[1]
    r, g, b, a = im.split()
    rgb_ = Image.merge("RGB", (r, g, b))
    from PIL import ImageChops
    dist = ImageChops.difference(rgb_, Image.new("RGB", im.size, fill)).convert("L")
    mask = dist.point(lambda v: 255 if v > 40 else 0)
    mask = ImageChops.multiply(mask, a)
    out = Image.new("RGBA", im.size, (120, 122, 132, 0))
    out.putalpha(mask.point(lambda v: int(v * 0.75)))
    return out


def radar_compose(size):
    """Ein Radarbild (Grundkarte + Radar + Standort) fuer die Animation; None, wenn keine Daten."""
    wd = _wd()
    rd = (wd.DATA.get("radar") if wd else None) or {}
    frames = rd.get("frames") or []
    if not frames:
        return None
    W, H = max(10, int(size[0])), max(10, int(size[1]))
    key = (W, H, tuple(f["path"] for f in frames), rd.get("base"))
    if _RADAR_CACHE.get("key") != key:
        imgs = []
        base = None
        try:
            if rd.get("base") and os.path.exists(rd["base"]):
                base = _radar_base_lines(Image.open(rd["base"]).convert("RGBA")).resize((W, H), Image.LANCZOS)
        except Exception:
            base = None
        lat, lon = _latlon()
        for f in frames:
            try:
                fr = Image.open(f["path"]).convert("RGBA").resize((W, H), Image.LANCZOS)
            except Exception:
                continue
            im = Image.new("RGBA", (W, H), (20, 26, 34, 255))
            if base is not None:
                im.alpha_composite(base)
            im.alpha_composite(fr)
            dd = ImageDraw.Draw(im)
            cx, cy = W / 2, H / 2                                   # Standort = Bildmitte
            rr = max(4, W // 90)
            dd.ellipse([cx - rr * 2.2, cy - rr * 2.2, cx + rr * 2.2, cy + rr * 2.2], outline=GOLD + (255,), width=2)
            dd.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=GOLD + (255,))
            try:
                t = datetime.fromisoformat(f["time"]).astimezone()
                lab = t.strftime("%H:%M")
            except Exception:
                lab = ""
            fz = font(max(10, W // 30))
            dd.rounded_rectangle([8, 8, 8 + dd.textlength(lab, font=fz) + 16, 8 + fz.size + 12], radius=6, fill=(0, 0, 0, 170))
            dd.text((16, 14), lab, font=fz, fill=WHITE)
            imgs.append(im)
        _RADAR_CACHE.update(key=key, imgs=imgs)
    imgs = _RADAR_CACHE.get("imgs") or []
    if not imgs:
        return None
    n = len(imgs)
    k = int(time.time() * 2) % (n + 3)                              # am Ende kurz stehen bleiben
    im = imgs[min(k, n - 1)].copy()
    dd = ImageDraw.Draw(im)
    pw = W - 20
    dd.rectangle([10, H - 8, 10 + pw, H - 5], fill=(60, 60, 70, 255))
    dd.rectangle([10, H - 8, 10 + int(pw * (min(k, n - 1) + 1) / n), H - 5], fill=GOLD + (255,))
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, W - 1, H - 1], radius=max(4, W // 60), fill=255)
    im.putalpha(mask)
    return im


def _iss_week(lat, lon):
    wd = _wd()
    return (wd.DATA.get("iss") if wd else None) or []


def ov_sky(img, d, S, W, H, st):
    a = _astro()
    if not a:
        d.text((S(30), S(90)), "Himmelsdaten nicht verfügbar (astro.py fehlt).", font=font(S(18)), fill=GREY)
        return
    wd = _wd()
    lat, lon = _latlon()
    sky = data_sky()
    # ---------------- Spalte A: heute Nacht, Sternsicht, Fotozeiten
    xa, xa1 = S(30), S(300)
    d.text((xa, S(60)), "HEUTE NACHT", font=font(S(12)), fill=GOLD)
    y = S(80)
    m = (sky or {}).get("moon") or a.moon()
    r = S(20)
    try:
        _sc_mod().draw_moon_disc(img, xa + r, y + r, r, m["phase"])
        d = ImageDraw.Draw(img)
    except Exception:
        d.ellipse([xa, y, xa + 2 * r, y + 2 * r], fill=(196, 190, 168))
    d.text((xa + S(50), y + S(1)), fit(d, m["name"], font(S(15)), xa1 - xa - S(50)), font=font(S(15)), fill=WHITE)
    d.text((xa + S(50), y + S(21)), "%d %% · %s %s" % (round(m["illum"] * 100), m["next"], a.when_text(m["next_days"])),
           font=font(S(11), False), fill=GREY)
    y += S(52)
    xw = (wd.DATA.get("weather") if wd else None) or {}
    rows = wd.hourly_rows(xw, 30) if wd and xw else []
    score, clouds = wd.star_score(rows, m["illum"]) if rows else (None, [])
    if score is not None:
        txt, col = ("lohnt sich", (120, 210, 120)) if score >= 60 else ("mittel", (240, 200, 60)) if score >= 30 else ("lohnt sich nicht", (240, 90, 70))
        d.ellipse([xa, y + S(3), xa + S(14), y + S(17)], fill=col)
        d.text((xa + S(22), y), "Sternsicht: " + txt, font=font(S(14)), fill=col)
        y += S(24)
        bw = (xa1 - xa) / max(1, len(clouds))
        for i, (t, c) in enumerate(clouds):
            bx = int(xa + i * bw)
            bh = int(S(30) * c / 100)
            d.rectangle([bx + 1, y + S(30) - bh, int(bx + bw) - 2, y + S(30)], fill=(120, 128, 145))
            d.text((bx + bw / 2, y + S(33)), t.strftime("%H"), font=font(S(9), False), fill=DIM, anchor="ma")
        d.text((xa1, y - S(2)), "Wolken", font=font(S(9), False), fill=DIM, anchor="ra")
        y += S(52)
    else:
        d.text((xa, y), "Sternsicht: Wolkendaten laden …", font=font(S(12), False), fill=DIM)
        y += S(24)
    d.text((xa, y), "FOTO-ZEITEN", font=font(S(12)), fill=GOLD)
    y += S(20)
    try:
        pts = a.photo_times(lat, lon)[:4]
    except Exception:
        pts = []
    for p in pts:
        col = (120, 160, 255) if p["kind"] == "blau" else (240, 190, 90)
        day = "heute" if p["start"].date() == datetime.now().date() else WEEKDAYS[p["start"].weekday()]
        lab = "%s · %s Stunde" % (day, "Blaue" if p["kind"] == "blau" else "Goldene")
        d.text((xa, y), fit(d, lab, font(S(12), False), S(160)), font=font(S(12), False), fill=col)
        d.text((xa1, y), "%s–%s" % (_hm(p["start"]), _hm(p["end"])), font=font(S(12)), fill=WHITE, anchor="ra")
        y += S(18)
    try:
        mr = a.moon_rise_set(lat, lon)
        y += S(4)
        d.text((xa, y), "Mond auf %s · unter %s" % (_hm(mr["rise"]), _hm(mr["set"])), font=font(S(12), False), fill=(200, 195, 175))
    except Exception:
        pass
    # ---------------- Spalte B: Himmelskarte, ISS, Polarlicht
    xb, xb1 = S(320), S(570)
    d.line([xb - S(10), S(62), xb - S(10), H - S(14)], fill=(40, 38, 32), width=1)
    face = int((read_json(CONFIG_FILE) or {}).get("sky_facing", 0)) % 360      # Blickrichtung am PC (0 = Norden)
    dirn = {0: "Norden", 90: "Osten", 180: "Süden", 270: "Westen"}
    d.text((xb, S(60)), "HIMMEL VOR DIR", font=font(S(12)), fill=GOLD)
    lab = "Blick: %s ↻" % dirn.get(face, "%d°" % face)
    lw = d.textlength(lab, font=font(S(10)))
    d.rounded_rectangle([xb1 - lw - S(12), S(56), xb1, S(74)], radius=S(8), fill=tuple(int(c * 0.14) for c in GOLD), outline=tuple(int(c * 0.45) for c in GOLD))
    d.text((xb1 - S(6), S(65)), lab, font=font(S(10)), fill=GOLD_LIGHT, anchor="rm")
    _link((xb1 - lw - S(12), S(56), xb1, S(74)), "sky-face:")
    # Panorama: Mitte = vor dir, Raender = hinter dir; oben = senkrecht ueber dir, Linie = Horizont
    px0, px1 = xb, xb1
    top, hz = S(82), S(82) + S(128)
    cxp = (px0 + px1) / 2
    for k in range(hz - top):                                   # Himmel: oben dunkel, zum Horizont heller
        f = k / max(1, hz - top)
        d.line([px0, top + k, px1, top + k], fill=(int(8 + 14 * f), int(12 + 18 * f), int(26 + 30 * f)))
    d.rectangle([px0, hz, px1, hz + S(16)], fill=(22, 20, 16))
    d.line([px0, hz, px1, hz], fill=(110, 96, 64), width=max(1, S(1.2)))
    for alt in (30, 60):
        yy = hz - alt / 90 * (hz - top)
        d.line([px0, yy, px1, yy], fill=(30, 36, 52), width=1)
        d.text((px0 + S(2), yy - S(1)), "%d°" % alt, font=font(S(8), False), fill=(70, 78, 96), anchor="lb")
    comp = ["N", "NO", "O", "SO", "S", "SW", "W", "NW"]
    for rel, word in ((-180, "↶"), (-90, "←"), (0, "VOR DIR"), (90, "→"), (180, "↷")):
        x = cxp + rel / 180 * (px1 - px0) / 2
        if abs(rel) < 180:
            d.line([x, top, x, hz], fill=(40, 46, 64) if rel else (70, 76, 100), width=1)
        c = comp[int(((face + rel) % 360) / 45 + 0.5) % 8]
        anc = "la" if rel == -180 else "ra" if rel == 180 else "ma"
        t = {-180: "%s %s", -90: "%s %s", 90: "%s %s", 180: "%s %s"}.get(rel, "%s · %s") % ((word, c) if rel < 0 or rel == 0 else (c, word))
        d.text((x, hz + S(2)), t, font=font(S(10), rel == 0),
               fill=GOLD_LIGHT if rel == 0 else GREY, anchor=anc)
    d.polygon([(cxp, hz - S(7)), (cxp - S(5), hz), (cxp + S(5), hz)], fill=GOLD_LIGHT)
    try:
        objs = a.sky_positions(lat, lon)
    except Exception:
        objs = []
    try:
        salt, saz = a.body_altaz("Sonne", lat, lon, a._utc())
        objs = [{"name": "Sonne", "alt": salt, "az": saz}] + list(objs)
    except Exception:
        pass
    pcol = {"Sonne": (255, 210, 90), "Mond": (235, 230, 210), "Venus": (240, 215, 160), "Jupiter": (230, 190, 140),
            "Mars": (230, 110, 70), "Saturn": (230, 205, 145), "Merkur": (180, 170, 160)}
    below, used, marks = [], [], []
    day = next((o["alt"] for o in objs if o["name"] == "Sonne"), -90) > -4
    for o in sorted(objs, key=lambda o: -o["alt"]):
        if o["alt"] <= 0:
            below.append(o["name"])
            continue
        rel = (o["az"] - face + 180) % 360 - 180
        x = cxp + rel / 180 * (px1 - px0) / 2
        y0 = hz - min(90, o["alt"]) / 90 * (hz - top)
        s0 = S(7) if o["name"] in ("Sonne", "Mond") else S(4)
        col = pcol.get(o["name"], WHITE)
        if day and o["name"] not in ("Sonne", "Mond"):
            col = tuple(int(c * 0.55) for c in col)              # tagsueber nicht mit blossem Auge
        if o["name"] == "Sonne":
            d.ellipse([x - s0 - S(4), y0 - s0 - S(4), x + s0 + S(4), y0 + s0 + S(4)], fill=(80, 64, 28))
        d.ellipse([x - s0, y0 - s0, x + s0, y0 + s0], fill=col)
        used.append((x - s0 - S(4), x + s0 + S(4), y0))
        marks.append((o, x, y0, s0, col))
    for o, x, y0, s0, col in marks:                             # Beschriftungen nach allen Punkten, ohne Ueberlappung
        txt = "%s %d°" % (o["name"], round(o["alt"]))
        tw = d.textlength(txt, font=font(S(10)))
        best = None
        for lx in ((x + s0 + S(3), x - s0 - S(3) - tw) if x < px1 - S(60) else (x - s0 - S(3) - tw, x + s0 + S(3))):
            lx = max(px0 + S(2), min(px1 - tw - S(2), lx))
            for dy in (0, -S(12), S(12), -S(24), S(24), -S(36), S(36), -S(48)):
                ly = y0 + dy
                if top + S(6) < ly < hz - S(5) and not any(abs(ly - uy) < S(11) and lx < ux1 and lx + tw > ux0
                                                          for ux0, ux1, uy in used):
                    best = (lx, ly)
                    break
            if best:
                break
        lx, ly = best or (max(px0 + S(2), min(px1 - tw - S(2), x - s0 - S(3) - tw)), y0)
        used.append((lx, lx + tw, ly))
        d.text((lx, ly), txt, font=font(S(10)), fill=col, anchor="lm")
    d.text(((px0 + px1) / 2, hz + S(18)), "Mitte = vor dir · Ränder = hinter dir" + (" · Planeten nur nachts" if day else ""),
           font=font(S(9), False),
           fill=DIM, anchor="ma")
    if below:
        d.text(((px0 + px1) / 2, hz + S(30)), fit(d, "unter dem Horizont: " + ", ".join(below), font(S(9), False), xb1 - xb),
               font=font(S(9), False), fill=DIM, anchor="ma")
    y = hz + S(46)
    d.text((xb, y), "ISS – NÄCHSTE ÜBERFLÜGE", font=font(S(12)), fill=GOLD)
    y += S(18)
    passes = _iss_week(lat, lon)
    if not passes:
        d.text((xb, y), "keine sichtbaren in den nächsten Tagen" if wd and wd.DATA.get("iss") == [] else "wird berechnet …",
               font=font(S(11), False), fill=DIM)
        y += S(16)
    for p in passes[:3]:
        try:
            st0 = datetime.fromisoformat(p["start"]) if isinstance(p["start"], str) else p["start"]
            d.text((xb, y), "%s %s" % (WEEKDAYS[st0.weekday()], st0.strftime("%d.%m. %H:%M")), font=font(S(11)), fill=WHITE)
            d.text((xb1, y), "%d° · %s→%s" % (round(p["max_alt"]), p["from_dir"], p["to_dir"]), font=font(S(11), False),
                   fill=GREY, anchor="ra")
            y += S(16)
        except Exception:
            continue
    # Polarlicht
    kp = (wd.DATA.get("kp") if wd else None) or []
    y = max(y + S(8), H - S(70))
    d.text((xb, y), "POLARLICHT · Kp nächste Tage", font=font(S(11)), fill=GOLD)
    y += S(16)
    if kp:
        vals = [float(k.get("kp") or 0) for k in kp][:24]
        bw = (xb1 - xb) / max(1, len(vals))
        for i, v in enumerate(vals):
            bx = int(xb + i * bw)
            bh = int(S(34) * min(1.0, v / 9))
            col = (120, 255, 170) if v >= 7 else (240, 200, 60) if v >= 5 else (90, 120, 110)
            d.rectangle([bx + 1, y + S(34) - bh, int(bx + bw) - 1, y + S(34)], fill=col)
        y7 = y + S(34) - int(S(34) * 7 / 9)
        d.line([xb, y7, xb1, y7], fill=(120, 255, 170), width=1)
        d.text((xb1, y7 - S(1)), "ab 7 bei uns", font=font(S(8), False), fill=(120, 255, 170), anchor="rb")
    else:
        d.text((xb, y), "lädt …", font=font(S(11), False), fill=DIM)
    # ---------------- Spalte C: Ereignis + 12 Monate
    xc = S(590)
    d.line([xc - S(10), S(62), xc - S(10), H - S(14)], fill=(40, 38, 32), width=1)
    ev = data_event()
    y = S(60)
    if ev:
        col = EVENT_COLOR.get(ev["kind"], GOLD)
        d.text((xc, y), "NÄCHSTES EREIGNIS", font=font(S(12)), fill=GOLD)
        y += S(18)
        d.text((xc, y), fit(d, ev["title"], font(S(15)), W - S(30) - xc), font=font(S(15)), fill=col)
        y += S(20)
        d.text((xc, y), fit(d, a.countdown(ev) + " · " + ev["detail"], font(S(11), False), W - S(30) - xc), font=font(S(11), False), fill=GREY)
        y += S(24)
    d.text((xc, y), "BESONDERES · 12 MONATE", font=font(S(12)), fill=GOLD)
    y += S(18)
    now = datetime.now()
    yy, mm = now.year, now.month
    rowh = (H - S(16) - y) / 12
    kcol = {"eclipse": (240, 120, 85), "meteor": (150, 180, 255), "season": (205, 205, 215)}
    look = {"Mars": (225, 105, 65), "Jupiter": (225, 185, 135), "Saturn": (230, 205, 145), "Venus": (235, 205, 145),
            "Merkur": (175, 165, 155)}
    fi = font(S(10), False)
    for k in range(12):
        items = [h for h in (a.month_highlights(yy, mm) if hasattr(a, "month_highlights") else []) if h["kind"] != "fullmoon"]
        d.text((xc, y), MONTHS_DE[mm - 1][:3], font=font(S(11)), fill=(240, 200, 120) if k == 0 else (190, 170, 125))
        tx = xc + S(34)
        for h in sorted(items, key=lambda h: h["day"]):
            txt = h.get("short") or h["text"]
            tw = d.textlength(txt, font=fi)
            if tx + tw > W - S(30):
                break
            col = look.get(h.get("planet")) or kcol.get(h["kind"], (220, 185, 110))
            d.text((tx, y + S(1)), txt, font=fi, fill=col)
            tx += tw + S(9)
        y += rowh
        mm += 1
        if mm > 12:
            mm, yy = 1, yy + 1


def _gaming_week():
    path = os.path.join(DATA_DIR, "gaming_sessions.json")
    data = read_json(path) or []
    ref = datetime.now()
    monday = (ref - timedelta(days=ref.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    days, games, total, prev = [0] * 7, {}, 0, 0
    for s in data if isinstance(data, list) else []:
        try:
            start = datetime.strptime(s["start"], "%Y-%m-%d %H:%M")
            dur = int(s.get("duration_s") or 0)
        except Exception:
            continue
        if dur < 180:
            continue
        if monday <= start < monday + timedelta(days=7):
            days[start.weekday()] += dur
            n = s.get("game") or s.get("exe") or "?"
            games[n] = games.get(n, 0) + dur
            total += dur
        elif monday - timedelta(days=7) <= start < monday:
            prev += dur
    return {"days": days, "top": sorted(games.items(), key=lambda kv: -kv[1])[:4], "total": total, "prev": prev}


def _gaming_month():
    """Monatsbilanz aus gaming_sessions.json: Summe, Sitzungen, laengste Sitzung, Spieltage, Serie."""
    data = read_json(os.path.join(DATA_DIR, "gaming_sessions.json")) or []
    now = datetime.now()
    first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total, n, longest, days, games = 0, 0, (0, ""), set(), {}
    for s_ in data if isinstance(data, list) else []:
        try:
            start = datetime.strptime(s_["start"], "%Y-%m-%d %H:%M")
            dur = int(s_.get("duration_s") or 0)
        except Exception:
            continue
        if dur < 180 or start < first:
            continue
        g = s_.get("game") or s_.get("exe") or "?"
        total += dur
        n += 1
        days.add(start.date())
        games[g] = games.get(g, 0) + dur
        if dur > longest[0]:
            longest = (dur, g)
    streak, dd = 0, now.date()
    if dd not in days:
        dd -= timedelta(days=1)
    while dd in days:
        streak += 1
        dd -= timedelta(days=1)
    return {"total": total, "n": n, "longest": longest, "days": len(days), "streak": streak, "games": len(games)}


def ov_deals(img, d, S, W, H, st):
    data = read_json(DEALS_FILE) or {}
    items = data_deals()
    wd = _wd()
    low = (wd.DATA.get("lowest") if wd else None) or {}
    # ---------------- links oben: gratis / bald gratis
    xl1 = S(560)
    free = [i for i in items if i.get("kind") in ("free", "soon")]
    free.sort(key=lambda i: 0 if i.get("kind") == "free" else 1)
    d.text((S(30), S(60)), "GRATIS & BALD GRATIS", font=font(S(12)), fill=GOLD)
    y = S(80)
    for it in free[:3]:
        th = _deal_thumb(it, S(112), S(52), S(6))
        if th is not None:
            img.alpha_composite(th, (S(30), int(y)))
        tx = S(152)
        if it.get("kind") == "free":
            end = _local(it.get("end") or "")
            sub, col = "gratis bis " + (end.strftime("%d.%m., %H Uhr") if end else "?"), (110, 210, 120)
        else:
            stt = _local(it.get("start") or "")
            sub, col = "gratis ab " + (stt.strftime("%d.%m., %H Uhr") if stt else "?"), GOLD
        d.text((tx, y + S(4)), fit(d, it.get("title"), font(S(14)), xl1 - tx), font=font(S(14)), fill=WHITE)
        d.text((tx, y + S(24)), fit(d, "%s · %s" % (it.get("store", ""), sub), font(S(12)), xl1 - tx), font=font(S(12)), fill=col)
        store = (it.get("store") or "").lower()
        url = it.get("url") or ("https://store.epicgames.com/de/free-games" if "epic" in store else
                                "https://gaming.amazon.com/home" if "prime" in store or "amazon" in store else
                                "https://www.gog.com/de/partner/free_games" if "gog" in store else
                                ("https://store.steampowered.com/app/%s" % it["appid"]) if it.get("appid") else None)
        if url:
            _link((S(30), y, xl1, y + S(52)), url)
        y += S(60)
    if not free:
        d.text((S(30), y), "gerade nichts gratis", font=font(S(13), False), fill=DIM)
        y += S(24)
    # ---------------- links unten: komplette Wunschliste im Angebot
    y += S(8)
    wl = data.get("wishlist_all") or [i for i in items if i.get("kind") == "sale"]
    d.text((S(30), y), "STEAM-WUNSCHLISTE IM ANGEBOT (%d)" % len(wl), font=font(S(12)), fill=GOLD)
    y += S(20)
    rowh = S(26)
    fits = max(1, int((H - S(30) - y) // rowh))
    for it in wl[:fits]:
        th = _deal_thumb(it, S(46), S(21), S(3))
        if th is not None:
            img.alpha_composite(th, (S(30), int(y)))
        tx = S(84)
        pct = it.get("pct") or 0
        d.text((tx, y + S(2)), fit(d, it.get("title"), font(S(12)), S(250)), font=font(S(12)), fill=WHITE)
        d.text((S(340), y + S(2)), "−%d %%" % pct, font=font(S(12)), fill=(110, 170, 255) if pct < 75 else (110, 230, 140))
        d.text((S(392), y + S(2)), it.get("final") or "", font=font(S(12)), fill=WHITE)
        lo = low.get(str(it.get("appid"))) or {}
        if lo.get("usd"):
            d.text((xl1, y + S(3)), "Tief $%s" % lo["usd"], font=font(S(10), False), fill=DIM, anchor="ra")
        if it.get("appid"):
            _link((S(30), y - S(2), xl1, y + rowh - S(4)), "https://store.steampowered.com/app/%s" % it["appid"])
        y += rowh
    if not wl:
        cnt = data.get("wishlist_count")
        d.text((S(30), y), ("%d Spiele beobachtet – gerade keins stark genug reduziert" % cnt) if cnt else
               "nichts mit genug Rabatt (Wunschliste muss öffentlich sein)", font=font(S(12), False), fill=DIM)
        y += S(18)
        d.text((S(30), y), "Steam-Wunschliste öffnen ↗", font=font(S(12)), fill=(110, 170, 255))
        _link((S(30), y - S(2), S(260), y + S(16)), "https://store.steampowered.com/wishlist/")
    # ---------------- rechts: Gaming diese Woche
    xr = S(590)
    d.line([xr - S(12), S(62), xr - S(12), H - S(14)], fill=(40, 38, 32), width=1)
    gw = _gaming_week()
    d.text((xr, S(60)), "GAMING DIESE WOCHE", font=font(S(12)), fill=GOLD)
    hm = lambda s: "%d:%02d h" % (s // 3600, (s % 3600) // 60)
    d.text((xr, S(80)), hm(gw["total"]), font=font(S(30)), fill=WHITE)
    diff = gw["total"] - gw["prev"]
    d.text((xr, S(118)), ("%s%s als letzte Woche" % ("+" if diff >= 0 else "−", hm(abs(diff)))) if gw["prev"] else "Vorwoche: –",
           font=font(S(12), False), fill=GREY)
    base, hmax = S(250), S(90)
    dmax = max(3600, max(gw["days"]))
    bw = (W - S(30) - xr) / 7
    today = datetime.now().weekday()
    for i, v in enumerate(gw["days"]):
        bx = int(xr + i * bw)
        bh = int(hmax * v / dmax) if v else S(2)
        d.rounded_rectangle([bx + S(4), base - bh, int(bx + bw) - S(4), base], radius=S(3),
                            fill=(60, 255, 94) if i == today else (70, 130, 85))
        d.text((bx + bw / 2, base + S(5)), WEEKDAYS[i], font=font(S(10), i == today), fill=WHITE if i == today else GREY, anchor="ma")
    y = S(282)
    d.text((xr, y), "MEISTGESPIELT", font=font(S(11)), fill=GOLD)
    y += S(18)
    if not gw["top"]:
        d.text((xr, y), "diese Woche noch nichts", font=font(S(12), False), fill=DIM)
    for name, secs in gw["top"]:
        d.text((xr, y), fit(d, name, font(S(13)), S(190)), font=font(S(13)), fill=WHITE)
        d.text((W - S(30), y), hm(secs), font=font(S(12), False), fill=GREY, anchor="ra")
        y += S(20)
    gm = _gaming_month()
    y = max(y + S(10), S(390))
    if y < H - S(110):
        d.text((xr, y), "%s IM ÜBERBLICK" % MONTHS_DE[datetime.now().month - 1].upper(), font=font(S(11)), fill=GOLD)
        y += S(18)
        rows = [("Gesamt", "%s · %d Sitzungen" % (hm(gm["total"]), gm["n"])),
                ("Spieltage", "%d · Serie %d %s" % (gm["days"], gm["streak"], "Tag" if gm["streak"] == 1 else "Tage")),
                ("Längste Runde", ("%s · %s" % (hm(gm["longest"][0]), gm["longest"][1])) if gm["longest"][0] else "–"),
                ("Verschiedene Spiele", str(gm["games"]))]
        for lab, val in rows:
            d.text((xr, y), lab, font=font(S(11), False), fill=GREY)
            d.text((W - S(30), y), fit(d, val, font(S(11)), W - S(30) - xr - S(110)), font=font(S(11)), fill=WHITE, anchor="ra")
            y += S(16)
    foot = []
    if data.get("wishlist_count") is not None:
        foot.append("Wunschliste: %d Spiele" % data["wishlist_count"])
    if data.get("time"):
        foot.append("Stand " + str(data["time"])[-5:])
    d.text((xr, H - S(30)), "  ·  ".join(foot), font=font(S(11), False), fill=DIM)
    if low:
        d.text((xr, H - S(16)), "Tief = bisher günstigster Preis (USD, CheapShark)", font=font(S(9), False), fill=DIM)


NOTIFY_LOG = []          # [(zeit, name, +n)], vom Widget gefuellt


def _easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d_, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d_ - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    mo = (h + l_ - 7 * m + 114) // 31
    return datetime(y, mo, (h + l_ - 7 * m + 114) % 31 + 1).date()


def _holidays(y):
    """Bundesweite Feiertage (ohne Landesfeiertage - das Setup kennt das Bundesland nicht)."""
    e = _easter(y)
    out = [(datetime(y, 1, 1).date(), "Neujahr"), (e - timedelta(days=2), "Karfreitag"), (e + timedelta(days=1), "Ostermontag"),
           (datetime(y, 5, 1).date(), "Tag der Arbeit"), (e + timedelta(days=39), "Christi Himmelfahrt"),
           (e + timedelta(days=50), "Pfingstmontag"), (datetime(y, 10, 3).date(), "Tag der Deutschen Einheit"),
           (datetime(y, 12, 25).date(), "1. Weihnachtstag"), (datetime(y, 12, 26).date(), "2. Weihnachtstag")]
    return sorted(out)


def next_holiday(today=None):
    today = today or datetime.now().date()
    for y in (today.year, today.year + 1):
        for dt, name in _holidays(y):
            if dt >= today:
                return dt, name
    return None, None


_SUNDAY = {}


def sun_day(lat, lon, day):
    """(Aufgang, Untergang) als lokale datetimes fuer einen Tag; zwischengespeichert."""
    key = (round(lat, 2), round(lon, 2), day)
    if key not in _SUNDAY:
        a = _astro()
        res = (None, None)
        try:
            t0 = datetime(day.year, day.month, day.day).astimezone().astimezone(timezone.utc)
            cr = a._crossings(lambda t: a.body_altaz("Sonne", lat, lon, t)[0], t0, t0 + timedelta(hours=24), -0.833)
            up = next((t for t, k in cr if k == "auf"), None)
            dn = next((t for t, k in cr if k == "ab"), None)
            res = (up.astimezone() if up else None, dn.astimezone() if dn else None)
        except Exception:
            pass
        _SUNDAY[key] = res
    return _SUNDAY[key]


FACTS = [
    "Das Licht der Sonne braucht gut 8 Minuten bis zur Erde – du siehst sie immer ein bisschen „von gestern“.",
    "Die ISS umrundet die Erde etwa alle 90 Minuten – rund 16 Sonnenaufgänge am Tag.",
    "Venus dreht sich rückwärts: Dort geht die Sonne im Westen auf.",
    "Ein Tag auf der Venus dauert länger als ihr Jahr.",
    "Jupiter ist so groß, dass alle anderen Planeten zusammen in ihn hineinpassen würden.",
    "Der Mond entfernt sich jedes Jahr etwa 3,8 cm von der Erde.",
    "Wir sehen vom Mond immer dieselbe Seite – er dreht sich genau einmal pro Umlauf.",
    "Schneeflocken sind fast immer sechseckig, weil Wassermoleküle so ins Eisgitter passen.",
    "Ein Gewitter ist so viele Kilometer entfernt, wie Sekunden zwischen Blitz und Donner vergehen, geteilt durch 3.",
    "Polarlichter entstehen, wenn Teilchen der Sonne in 100–300 km Höhe auf die Lufthülle treffen.",
    "Der Kp-Index reicht von 0 bis 9 – in Mitteleuropa werden Polarlichter meist erst ab etwa 6–7 sichtbar.",
    "Sternschnuppen sind meist nur sandkorngroße Staubteilchen, die in der Atmosphäre verglühen.",
    "Die Perseiden im August stammen vom Kometen Swift-Tuttle.",
    "Bei klarem, dunklem Himmel sieht man mit bloßem Auge etwa 2000–3000 Sterne gleichzeitig.",
    "Die Milchstraße hat schätzungsweise 100 bis 400 Milliarden Sterne.",
    "Der Polarstern steht fast genau über dem Nordpol – deshalb scheint er sich nicht zu bewegen.",
    "Saturn hätte eine geringere Dichte als Wasser.",
    "Auf dem Mars ist der Sonnenuntergang bläulich, tagsüber ist der Himmel eher rötlich.",
    "Die „blaue Stunde“ entsteht, weil nach Sonnenuntergang vor allem kurzwelliges blaues Licht gestreut wird.",
    "Ein Regentropfen fällt mit etwa 20–30 km/h – Hagelkörner können über 100 km/h schnell werden.",
    "Nebel ist nichts anderes als eine Wolke, die den Boden berührt.",
    "Gefühlte Temperatur: Wind kühlt, weil er die warme Luftschicht direkt an der Haut wegträgt.",
    "Der kürzeste Tag des Jahres ist um den 21. Dezember – danach werden die Tage wieder länger.",
    "Die Erde ist Anfang Januar der Sonne am nächsten – Winter ist es trotzdem, wegen der Neigung der Erdachse.",
    "Ein Komet besteht vor allem aus Eis und Staub – sein Schweif zeigt immer von der Sonne weg.",
    "Licht vom nächsten Stern nach der Sonne, Proxima Centauri, ist gut 4 Jahre unterwegs.",
    "Ein Vollmond ist rund 400 000-mal schwächer als die Sonne.",
    "Die Mondfinsternis färbt den Mond rötlich – das Licht aller Sonnenauf- und -untergänge der Erde fällt auf ihn.",
    "Planeten funkeln kaum, Sterne schon – Sterne sind punktförmig, Planeten kleine Scheibchen.",
    "Die ISS ist das hellste Objekt am Nachthimmel nach Mond und Venus.",
]


def ov_hints(img, d, S, W, H, st):
    xl1 = S(440)
    now = datetime.now()
    today = now.date()
    # ---------------- HEUTE: Datum, Sonne, Feiertag, Wochenende
    d.text((S(30), S(60)), "HEUTE", font=font(S(12)), fill=GOLD)
    y = S(78)
    day_names = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
    d.text((S(30), y), "%s, %d. %s" % (day_names[today.weekday()], today.day, MONTHS_DE[today.month - 1]),
           font=font(S(17)), fill=WHITE)
    doy = today.timetuple().tm_yday
    ylen = 366 if today.year % 4 == 0 and (today.year % 100 or today.year % 400 == 0) else 365
    d.text((xl1, y + S(3)), "KW %d · Tag %d/%d" % (today.isocalendar()[1], doy, ylen), font=font(S(11), False),
           fill=GREY, anchor="ra")
    y += S(26)
    lat, lon = _latlon()
    up, dn = sun_day(lat, lon, today)
    if up and dn:
        lenm = int((dn - up).total_seconds() // 60)
        u2, d2 = sun_day(lat, lon, today - timedelta(days=1))
        diff = lenm - int((d2 - u2).total_seconds() // 60) if u2 and d2 else 0
        d.text((S(30), y), "☀ %s – %s · %d h %02d min" % (_hm(up), _hm(dn), lenm // 60, lenm % 60), font=font(S(12)),
               fill=(240, 200, 120))
        d.text((xl1, y), ("%+d min zu gestern" % diff) if diff else "wie gestern", font=font(S(11), False),
               fill=(120, 200, 140) if diff > 0 else GREY, anchor="ra")
        y += S(19)
    hd, hn = next_holiday(today)
    bits = []
    if hd:
        n = (hd - today).days
        bits.append("%s %s" % (hn, "heute" if n == 0 else "morgen" if n == 1 else "in %d Tagen" % n))
    wk = today.weekday()
    bits.append("Wochenende!" if wk >= 5 else "Wochenende morgen" if wk == 4 else "Wochenende in %d Tagen" % (5 - wk))
    d.text((S(30), y), fit(d, " · ".join(bits), font(S(12), False), xl1 - S(30)), font=font(S(12), False), fill=(200, 200, 210))
    y += S(26)
    # ---------------- Hinweise
    d.text((S(30), y), "HINWEISE", font=font(S(12)), fill=GOLD)
    y += S(20)
    items = data_hints(st)
    if not items:
        d.text((S(30), y), "Gerade nichts Besonderes.", font=font(S(13), False), fill=GREY)
        y += S(24)
    for kind, text in items[:4]:
        col = HINT_COLOR.get(kind, WHITE)
        lines = wrap(d, text, font(S(13), False), xl1 - S(60), 2)
        d.ellipse([S(30), y + S(5), S(39), y + S(14)], fill=col)
        for ln in lines:
            d.text((S(48), y), ln, font=font(S(13), False), fill=(225, 225, 230))
            y += S(17)
        y += S(5)
    # ---------------- Kommentar des Tages + fruehere + Situations-Sprueche
    craw = read_json(COMMENT_FILE) or {}
    c = data_comment()
    y += S(8)
    d.text((S(30), y), "KOMMENTAR DES TAGES", font=font(S(12)), fill=GOLD)
    if c and c.get("source"):
        d.text((xl1, y + S(1)), "%s · %s" % (c.get("source"), c.get("made", "")), font=font(S(10), False), fill=DIM, anchor="ra")
    y += S(20)
    if c:
        y0 = y
        for ln in wrap(d, c.get("text"), font(S(15)), xl1 - S(46), 3):
            d.text((S(44), y), ln, font=font(S(15)), fill=GOLD_LIGHT)
            y += S(20)
        d.rounded_rectangle([S(30), y0 + S(2), S(34), y - S(2)], radius=S(2), fill=GOLD)
    else:
        d.text((S(44), y), "noch keiner heute", font=font(S(12), False), fill=DIM)
        y += S(20)
    older = [h for h in (craw.get("history") or [])[::-1] if not c or h != c.get("text")][:2]
    ctx = craw.get("ctx") or {}
    extra = [("Musik", (ctx.get("musik") or {}).get("text")), ("Gaming", (ctx.get("gaming") or {}).get("text"))]
    for lab, txt in [("vorhin", t) for t in older] + [(k, t) for k, t in extra if t]:
        if y > H - S(88):
            break
        d.text((S(44), y + S(2)), lab, font=font(S(10)), fill=DIM)
        d.text((S(100), y), fit(d, txt, font(S(12), False), xl1 - S(100)), font=font(S(12), False), fill=(190, 185, 170))
        y += S(17)
    # ---------------- Wusstest du?
    fact = FACTS[doy % len(FACTS)]
    fy = min(y + S(16), H - S(70))
    d.text((S(30), fy), "WUSSTEST DU?", font=font(S(11)), fill=(150, 180, 255))
    for k, ln in enumerate(wrap(d, fact, font(S(12), False), xl1 - S(30), 3)):
        d.text((S(30), fy + S(17) + k * S(15)), ln, font=font(S(12), False), fill=(200, 205, 220))
    # ---------------- rechts: PC-Status, Dienste, Meldungen
    xr = S(470)
    d.line([xr - S(14), S(62), xr - S(14), H - S(14)], fill=(40, 38, 32), width=1)
    wd = _wd()
    pc = (wd.DATA.get("pc") if wd else None) or {}
    d.text((xr, S(60)), "PC", font=font(S(12)), fill=GOLD)
    y = S(80)
    rows = []
    if pc.get("cpu") is not None:
        rows.append(("CPU", "%d %%" % pc["cpu"], pc["cpu"] / 100, _lvl_col(pc["cpu"], 60, 85)))
    if pc.get("ram") is not None:
        rows.append(("RAM", "%.1f / %.0f GB" % (pc.get("ram_used", 0), pc.get("ram_total", 0)), pc["ram"] / 100, _lvl_col(pc["ram"], 70, 90)))
    if pc.get("gpu_temp") is not None:
        rows.append(("GPU-Temp", "%d °C" % pc["gpu_temp"], pc["gpu_temp"] / 95, _lvl_col(pc["gpu_temp"], 70, 82)))
    if pc.get("gpu") is not None:
        rows.append(("GPU", "%d %%" % pc["gpu"], pc["gpu"] / 100, _lvl_col(pc["gpu"], 70, 92)))
    if pc.get("vram_used") is not None:
        rows.append(("VRAM", "%.1f / %.0f GB" % (pc["vram_used"], pc["vram_total"]), pc["vram_used"] / max(1, pc["vram_total"]), GOLD))
    if pc.get("disk_free") is not None:
        rows.append(("Laufwerk C:", "%.0f GB frei" % pc["disk_free"], pc.get("disk_pct", 0) / 100, _lvl_col(pc.get("disk_pct"), 80, 92)))
    if not rows:
        d.text((xr, y), "wird gelesen …", font=font(S(12), False), fill=DIM)
        y += S(20)
    for lab, val, frac, col in rows:
        d.text((xr, y), lab, font=font(S(12), False), fill=GREY)
        d.text((W - S(30), y), val, font=font(S(12)), fill=WHITE, anchor="ra")
        _bar(d, S, xr, y + S(17), W - S(30) - xr, frac, col, 5)
        y += S(30)
    if pc.get("uptime_h") is not None:
        d.text((xr, y), "läuft seit %d h %02d min" % (int(pc["uptime_h"]), int(pc["uptime_h"] % 1 * 60)), font=font(S(11), False), fill=DIM)
        y += S(20)
    y += S(4)
    d.text((xr, y), "DIENSTE", font=font(S(12)), fill=GOLD)
    y += S(20)
    hb, age = heartbeat()
    svc = [("SmartClock", "läuft" if hb == "ok" else ("langsam" if hb == "warn" else "steht"), HB_COLOR.get(hb, GREY))]
    cl = (wd.DATA.get("clock") if wd else None) or {}
    if cl:
        svc.append(("Uhr", cl["text"], {"ok": HB_COLOR["ok"], "aus": GREY}.get(cl["state"], HB_COLOR["dead"])))
    net = wd.DATA.get("net_ok") if wd else None
    svc.append(("Internet", "ok" if net and time.time() - net < 1800 else "unbekannt", HB_COLOR["ok"] if net and time.time() - net < 1800 else GREY))
    for lab, txt, col in svc:
        d.ellipse([xr, y + S(4), xr + S(9), y + S(13)], fill=col)
        d.text((xr + S(16), y), lab, font=font(S(12), False), fill=GREY)
        d.text((W - S(30), y), fit(d, txt, font(S(12)), S(220)), font=font(S(12)), fill=WHITE, anchor="ra")
        y += S(19)
    y += S(8)
    d.text((xr, y), "LETZTE MELDUNGEN", font=font(S(12)), fill=GOLD)
    y += S(20)
    if not NOTIFY_LOG:
        d.text((xr, y), "seit dem Start keine neuen", font=font(S(12), False), fill=DIM)
    for t, name, n in list(reversed(NOTIFY_LOG))[:max(1, int((H - S(16) - y) // S(18)))]:
        d.text((xr, y), t.strftime("%H:%M"), font=font(S(12), False), fill=GREY)
        d.text((xr + S(52), y), "%s +%d" % (name, n), font=font(S(12)), fill=WHITE)
        y += S(18)


def ov_cams(img, d, S, W, H, st):
    wd = _wd()
    cams = _cams(wd)
    d.text((S(30), S(60)), "LIVE-CAMS · HIMMEL & WELTRAUM · Klick öffnet die Quelle", font=font(S(12)), fill=GOLD)
    n = max(1, len(cams))
    cols = 2 if n <= 4 else 3
    rows_n = (n + cols - 1) // cols
    gx, gy = S(14), S(14)
    cw = (W - S(60) - gx * (cols - 1)) / cols
    ch = (H - S(96) - gy * (rows_n - 1)) / max(1, rows_n)
    for i, cam in enumerate(cams[:9]):
        x0 = S(30) + (i % cols) * (cw + gx)
        y0 = S(84) + (i // cols) * (ch + gy)
        x1, y1 = x0 + cw, y0 + ch
        _card(d, S, x0, y0, x1, y1)
        shown = False
        if cam.get("image") and wd:
            p = wd.cam_image_path(cam)
            try:
                if os.path.exists(p):
                    from PIL import ImageOps
                    src = Image.open(p).convert("RGB")
                    box = (int(cw - S(16)), int(ch - S(44)))
                    if 0.75 < src.width / max(1, src.height) < 1.33:     # Sonne & Co.: ganz zeigen statt abschneiden
                        im = Image.new("RGB", box, (0, 0, 0))
                        sm = ImageOps.contain(src, box, Image.LANCZOS)
                        im.paste(sm, ((box[0] - sm.width) // 2, (box[1] - sm.height) // 2))
                    else:
                        im = ImageOps.fit(src, box, Image.LANCZOS)
                    img.alpha_composite(im.convert("RGBA"), (int(x0 + S(8)), int(y0 + S(8))))
                    age = (time.time() - os.path.getmtime(p)) / 60
                    d.text((x1 - S(14), y0 + S(14)), "vor %d min" % age if age >= 1 else "live", font=font(S(10)),
                           fill=WHITE, anchor="ra")
                    shown = True
            except Exception:
                pass
        if not shown:                                         # Kamera-Symbol
            cx, cy = (x0 + x1) / 2, y0 + (ch - S(36)) / 2
            bw2, bh2 = S(34), S(22)
            d.rounded_rectangle([cx - bw2, cy - bh2, cx + bw2 - S(10), cy + bh2], radius=S(5), outline=(110, 100, 80), width=max(1, S(2)))
            d.polygon([(cx + bw2 - S(8), cy - S(8)), (cx + bw2 + S(10), cy - S(16)), (cx + bw2 + S(10), cy + S(16)),
                       (cx + bw2 - S(8), cy + S(8))], outline=(110, 100, 80))
            d.ellipse([cx - S(9) - S(5), cy - S(9), cx + S(9) - S(5), cy + S(9)], outline=GOLD, width=max(1, S(2)))
        d.text((x0 + S(12), y1 - S(30)), fit(d, cam.get("name", "Webcam"), font(S(14)), cw - S(24)), font=font(S(14)), fill=WHITE)
        d.text((x0 + S(12), y1 - S(13)), "▶ öffnen" if shown else ("Bild lädt …" if cam.get("image") else "▶ im Browser öffnen"),
               font=font(S(10), False), fill=GOLD)
        if cam.get("url"):
            _link((x0, y0, x1, y1), cam["url"])
    if len(cams) < 9:
        d.text((W - S(30), H - S(12)), "Eigene Cams: widget_config.json → \"webcams\" (name, url, image)", font=font(S(9), False),
               fill=DIM, anchor="rb")











STUDIO_FILE = os.path.join(DATA_DIR, "studio_links.json")   # {"Projektname": "https://claude.ai/project/<id>", ...}
STUDIO_BLUE = (70, 140, 255)
# Keine Projektnamen im Code (Datenschutz: das Setup laeuft auch auf fremden PCs).
# Gruppen und Projekte stehen nur in studio_links.json ('_gruppen') und werden im Widget angelegt.
STUDIO_GROUPS = []
# Neutrale Vorschlaege fuer die Gruppen-Auswahl (erscheinen im Studio-Reiter erst, wenn ein Projekt drin ist)
GROUP_SUGGEST = ["Arbeit", "Medien", "Organisation", "Technik", "Finanzen", "Lifestyle", "Lernen", "Kreativ",
                 "Haushalt", "Freizeit"]
USAGE_URL = "https://claude.ai/settings/usage"


def studio_links():
    return read_json(STUDIO_FILE) or {}


GROUP_COLORS = [(70, 140, 255), (170, 120, 255), (90, 200, 170), (220, 180, 90), (230, 110, 130),
                (120, 200, 90), (100, 190, 230), (200, 200, 210)]


def studio_groups(links=None):
    """Gruppen [{'name','farbe','projekte'}] aus studio_links.json ('_gruppen').
    Fehlt das (alter Stand): alle vorhandenen Projekte in 'Eigene'; frische Installation: keine Gruppen."""
    links = studio_links() if links is None else links
    gs = links.get("_gruppen")
    if isinstance(gs, list) and gs:
        out = []
        for i, g in enumerate(gs):
            if isinstance(g, dict) and g.get("name"):
                col = g.get("farbe")
                col = tuple(col) if isinstance(col, (list, tuple)) and len(col) == 3 else GROUP_COLORS[i % len(GROUP_COLORS)]
                out.append({"name": str(g["name"]), "farbe": col,
                            "projekte": [n for n in (g.get("projekte") or []) if isinstance(n, str)]})
        if out:
            return out
    out = []
    own = [n for n in (links.get("_eigene") or []) if isinstance(n, str)]
    loose = [k for k in links if not k.startswith("_") and k not in own]   # alte Dateien ohne Gruppen
    if own or loose:
        out.append({"name": "Eigene", "farbe": (200, 200, 210), "projekte": own + loose})
    return out


def studio_save(data):
    """studio_links.json atomar schreiben (Farben als Listen)."""
    data = dict(data)
    if "_gruppen" in data:
        data["_gruppen"] = [{"name": g["name"], "farbe": list(g["farbe"]), "projekte": g["projekte"]}
                            for g in data["_gruppen"]]
    tmp = STUDIO_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STUDIO_FILE)


def _short_project(name):
    n = name.split("|")[0].strip()
    # Optionale Kuerzungen aus widget_config.json: "project_prefixes": [["Praefix - ", "Ersatz"], ...]
    for a, b in ((read_json(CONFIG_FILE) or {}).get("project_prefixes") or []):
        if n.startswith(a) and len(n) > len(a) + 2:
            n = b + n[len(a):]
    return n.replace("\\", "/")


def ov_studio(img, d, S, W, H, st):
    """Blauer Reiter: Gruppen mit den eigenen Claude-Projekten (Kopfzeile klickbar = ein-/ausklappen),
    Knoepfe 'Projekte hinzufuegen' und 'Claude-Nutzung'."""
    links = studio_links()
    groups = studio_groups(links)
    closed = set(links.get("_zu") or [])
    d.text((S(30), S(60)), "CLAUDE · PROJEKTE & AUFGABEN", font=font(S(12)), fill=STUDIO_BLUE)
    bx0, by0, bx1, by1 = W - S(250), S(52), W - S(30), S(86)
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=S(10), fill=(20, 34, 60), outline=STUDIO_BLUE, width=max(1, S(1.5)))
    d.text(((bx0 + bx1) / 2, (by0 + by1) / 2), "Claude-Nutzung ansehen ↗", font=font(S(13)), fill=WHITE, anchor="mm")
    _link((bx0, by0, bx1, by1), USAGE_URL)
    ax1, ax0 = bx0 - S(10), bx0 - S(10) - S(200)
    d.rounded_rectangle([ax0, by0, ax1, by1], radius=S(10), fill=(14, 18, 26), outline=(90, 110, 150), width=max(1, S(1)))
    d.text(((ax0 + ax1) / 2, (by0 + by1) / 2), "+ Projekte / Gruppen", font=font(S(13)), fill=STUDIO_BLUE, anchor="mm")
    _link((ax0, by0, ax1, by1), "studio-add:")
    mx1, mx0 = ax0 - S(10), ax0 - S(10) - S(120)
    d.rounded_rectangle([mx0, by0, mx1, by1], radius=S(10), fill=(14, 18, 26), outline=(90, 110, 150), width=max(1, S(1)))
    d.text(((mx0 + mx1) / 2, (by0 + by1) / 2), "⚙ Verwalten", font=font(S(13)), fill=(200, 210, 230), anchor="mm")
    _link((mx0, by0, mx1, by1), "studio-manage:")
    y = S(96)
    tasks = [t for t in (links.get("_aufgaben") or []) if isinstance(t, dict) and t.get("name")]
    if tasks:
        d.text((S(30), y), "AUFGABEN", font=font(S(12)), fill=(120, 200, 255))
        x = S(30) + d.textlength("AUFGABEN", font=font(S(12))) + S(14)
        for k, t in enumerate(tasks):
            lab = "▶ " + t["name"]
            tw = d.textlength(lab, font=font(S(12)))
            if x + tw + S(20) > W - S(30):
                break
            d.rounded_rectangle([x, y - S(5), x + tw + S(20), y + S(17)], radius=S(10), fill=(18, 40, 70),
                                outline=(90, 160, 255), width=max(1, S(1)))
            d.text((x + S(10), y + S(6)), lab, font=font(S(12)), fill=WHITE, anchor="lm")
            _link((x, y - S(5), x + tw + S(20), y + S(17)), "studio-task:%d" % k)
            x += tw + S(30)
        y += S(28)
    cols = 4
    gx = S(10)
    cw = (W - S(60) - gx * (cols - 1)) / cols
    ch = S(40)
    bottom = H - S(24)
    missing = hidden = 0
    if not groups:                                          # frische Installation: noch nichts angelegt
        x0, x1, y0, y1 = S(30), W - S(30), S(110), S(250)
        d.rounded_rectangle([x0, y0, x1, y1], radius=S(14), fill=(14, 18, 26), outline=(90, 110, 150),
                            width=max(1, S(1.2)))
        cx = (x0 + x1) / 2
        d.text((cx, y0 + S(36)), "Noch keine Claude-Projekte eingerichtet", font=font(S(17)), fill=WHITE, anchor="mm")
        d.text((cx, y0 + S(70)), "Hier klicken → Projektadressen aus claude.ai einfügen und in Gruppen ordnen",
               font=font(S(12), False), fill=GREY, anchor="mm")
        d.text((cx, y0 + S(98)), "Alles bleibt nur auf diesem PC (studio_links.json).", font=font(S(10), False),
               fill=DIM, anchor="mm")
        _link((x0, y0, x1, y1), "studio-add:")
    for g in groups:
        gname, gcol, names = g["name"], g["farbe"], g["projekte"]
        if y + S(16) > bottom:
            hidden += len(names)
            continue
        zu = gname in closed
        head = ("▸ " if zu else "▾ ") + gname.upper() + "  (%d)" % len(names)
        d.text((S(30), y), head, font=font(S(12)), fill=gcol)
        _link((S(24), y - S(3), W - S(24), y + S(15)), "studio-toggle:" + gname)
        y += S(18)
        if zu or not names:
            y += S(4)
            continue
        rows = (len(names) + cols - 1) // cols
        for i, name in enumerate(names):
            r = i // cols
            yy = y + r * (ch + S(8))
            if yy + ch > bottom:
                hidden += 1
                continue
            x0 = S(30) + (i % cols) * (cw + gx)
            url = links.get(name)
            if not url:
                missing += 1
            d.rounded_rectangle([x0, yy, x0 + cw, yy + ch], radius=S(9), fill=(16, 22, 34) if url else (16, 16, 20),
                                outline=gcol if url else (60, 60, 70), width=max(1, S(1.2)))
            d.rectangle([x0 + S(1), yy + S(8), x0 + S(4), yy + ch - S(8)], fill=gcol)
            for k, ln in enumerate(wrap(d, _short_project(name), font(S(12)), cw - S(22), 2)):
                d.text((x0 + S(12), yy + S(7) + k * S(15)), ln, font=font(S(12)), fill=WHITE if url else GREY)
            if not url:
                d.text((x0 + cw - S(8), yy + ch - S(6)), "Liste", font=font(S(8), False), fill=DIM, anchor="rb")
            _link((x0, yy, x0 + cw, yy + ch), "studio:" + name)
        y += rows * (ch + S(8)) + S(4)
    if hidden:
        foot = "%d weitere nicht sichtbar – Gruppe anklicken zum Einklappen" % hidden
    else:
        foot = "Gruppenname anklicken = ein-/ausklappen" + (" · %d ohne Adresse → Projektliste" % missing if missing else "")
    d.text((S(30), H - S(14)), foot, font=font(S(10), False), fill=(220, 160, 80) if hidden else DIM)


OV_DRAW = {"Wetter": ov_weather, "Regen": ov_rain, "Himmel": ov_sky, "Angebote": ov_deals, "Hinweise": ov_hints,
           "Cams": ov_cams, "Studio": ov_studio}


def render_overview(W, H, tab, st, tabs=True, bg=(8, 8, 10, 255)):
    """Uebersicht mit Reitern (RGB). Klickflaechen der Reiter in OV_HITS.
    tabs=False, bg=None: nur der Inhalt auf durchsichtigem Grund (RGBA) - fuer das aufgeklappte Widget."""
    W, H = max(200, int(W)), max(150, int(H))
    s = min(W / OV_W, H / OV_H)
    S = lambda v: int(round(v * s))
    img = Image.new("RGBA", (W, H), bg or (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    OV_HITS.clear()
    OV_LINKS.clear()
    RADAR_BOX["box"] = None
    x = S(24)
    for t in (OV_TABS if tabs else []):
        f = font(S(15))
        lab_t = {"Studio": "Claude"}.get(t, t)
        tw = d.textlength(lab_t, font=f)
        on = t == tab
        box = (x, S(14), x + tw + S(28), S(46))
        d.rounded_rectangle(box, radius=S(15), fill=(48, 40, 24) if on else (20, 20, 24),
                            outline=GOLD if on else (50, 46, 38), width=max(1, S(1.3)))
        d.text((x + S(14), S(30)), lab_t, font=f, fill=GOLD if on else GREY, anchor="lm")
        OV_HITS[t] = box
        x = box[2] + S(10)
    if tabs:
        d.text((W - S(24), S(30)), datetime.now().strftime("%H:%M"), font=font(S(15), False), fill=DIM, anchor="rm")
        d.line([S(24), S(56), W - S(24), S(56)], fill=(48, 44, 36), width=max(1, S(1)))
    try:
        OV_DRAW.get(tab, ov_weather)(img, d, S, W, H, st)
    except Exception as e:
        ImageDraw.Draw(img).text((S(30), S(90)), "Fehler beim Zeichnen: %r" % e, font=font(S(13), False), fill=(235, 90, 70))
    return img.convert("RGB") if bg else img


OV_CUT = 50                               # so viel vom Uebersichts-Raster oben weglassen (dort sass die Reiterleiste)
PANEL_RATIO = HEAD / BAR_W + (OV_H - OV_CUT) / OV_W     # Hoehe/Breite des aufgeklappten Widgets


def render_panel(W, H, st, tab, rounded=True, bg_alpha=255, extras=None):
    """Aufgeklapptes Widget: Kopfzeile mit Reitern wie in der Leiste, darunter der Inhalt des Reiters."""
    s = W / BAR_W
    S = lambda v: int(round(v * s))
    hh = int(round(HEAD * s))
    panel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    r = S(26) if rounded else 0
    ImageDraw.Draw(panel).rounded_rectangle([0, 0, W - 1, H - 1], radius=r, fill=PANEL + (max(1, int(bg_alpha)),),
                                           outline=tuple(int(c * 0.45) for c in GOLD) + (max(120, int(bg_alpha)),), width=max(1, S(1.5)))
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw_header(img, S, W, hh, st, S(26), dict(extras or {}, ov_tab=tab, panel=True))
    HITS["event"], HITS["solar"], HITS["music"] = [], [], []
    ovh = int(round(W * OV_H / OV_W))
    cut = int(round(OV_CUT * W / OV_W))
    ov = render_overview(W, ovh, tab, st, tabs=False, bg=None)
    img.alpha_composite(ov.crop((0, cut, W, min(ovh, cut + H - hh))), (0, hh))
    dy = hh - cut
    HITS["links"] = [((b[0], b[1] + dy, b[2], b[3] + dy), url) for b, url in OV_LINKS]
    rb = RADAR_BOX.get("box")
    HITS["radar"] = (rb[0], rb[1] + dy, rb[2], rb[3] + dy) if rb else None
    if bg_alpha < 215:
        a = img.getchannel("A").filter(ImageFilter.GaussianBlur(max(1, S(2.5))))
        strength = (215 - bg_alpha) / 215
        shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        shadow.putalpha(a.point(lambda v: int(min(255, v * 1.6) * strength)))
        panel = Image.alpha_composite(panel, shadow)
    return Image.alpha_composite(panel, img)


def render_square(src, side, smooth=True, rounded=True):
    if smooth:
        img = src.resize((side, side), Image.LANCZOS)
        f = side / SQUARE
        if f > 1.4:
            img = img.filter(ImageFilter.UnsharpMask(radius=min(2.5, 0.6 * f), percent=80, threshold=2))
    else:
        img = src.resize((side, side), Image.NEAREST)
    img = img.convert("RGBA")
    if rounded:
        mask = Image.new("L", (side, side), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, side - 1, side - 1], radius=int(side * 0.07), fill=255)
        img.putalpha(mask)
    return img


def flatten(img_rgba):
    """Fallback ohne Pro-Pixel-Transparenz: auf Schluesselfarbe (durchsichtig) bzw. Schwarz legen."""
    a = img_rgba.getchannel("A")
    solid = Image.alpha_composite(Image.new("RGBA", img_rgba.size, PANEL + (255,)), img_rgba).convert("RGB")
    out = Image.new("RGB", img_rgba.size, KEY)
    out.paste(solid, (0, 0), a.point(lambda v: 255 if v > 0 else 0))
    return out


class Layered:
    """Echte Pro-Pixel-Transparenz unter Windows (UpdateLayeredWindow). Nur fuer rahmenlose Fenster."""

    def __init__(self, root):
        self.root = root
        self.ok = False
        self.hwnd = None
        try:
            from ctypes import wintypes
            self.wt = wintypes
            self.u = ctypes.windll.user32
            self.g = ctypes.windll.gdi32
            self.ok = True
        except Exception:
            self.ok = False

    def enable(self):
        if not self.ok:
            return False
        try:
            self.root.update_idletasks()
            self.hwnd = int(self.root.wm_frame(), 16)
            GWL_EXSTYLE, WS_EX_LAYERED = -20, 0x00080000
            get = self.u.GetWindowLongW
            setl = self.u.SetWindowLongW
            ex = get(self.hwnd, GWL_EXSTYLE)
            setl(self.hwnd, GWL_EXSTYLE, ex & ~WS_EX_LAYERED)   # Reset (Tk -alpha / -transparentcolor)
            setl(self.hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)
            return True
        except Exception:
            self.ok = False
            return False

    def disable(self):
        """WS_EX_LAYERED entfernen, damit Tk (Rahmen, -transparentcolor) wieder normal zeichnet."""
        if not (self.ok and self.hwnd):
            return
        try:
            GWL_EXSTYLE, WS_EX_LAYERED = -20, 0x00080000
            ex = self.u.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
            self.u.SetWindowLongW(self.hwnd, GWL_EXSTYLE, ex & ~WS_EX_LAYERED)
            self.u.RedrawWindow(self.hwnd, None, None, 0x0001 | 0x0004 | 0x0080 | 0x0100)  # INVALIDATE|ERASE|ALLCHILDREN|FRAME
        except Exception:
            pass
        self.hwnd = None

    def show(self, img_rgba, alpha=255):
        if not (self.ok and self.hwnd):
            return False
        wt = self.wt
        u, g = self.u, self.g
        W, H = img_rgba.size

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                        ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                        ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                        ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]

        class BLENDFUNCTION(ctypes.Structure):
            _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                        ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]

        r, gr, b, a = img_rgba.convert("RGBa").split()          # vormultipliziert
        data = Image.merge("RGBA", (b, gr, r, a)).tobytes()      # BGRA-Reihenfolge
        hdc_screen = u.GetDC(None)
        hdc = g.CreateCompatibleDC(hdc_screen)
        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth, bmi.biHeight = W, -H                        # top-down
        bmi.biPlanes, bmi.biBitCount, bmi.biCompression = 1, 32, 0
        bits = ctypes.c_void_p()
        g.CreateDIBSection.restype = ctypes.c_void_p
        g.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                                       ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.c_uint]
        g.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        g.SelectObject.restype = ctypes.c_void_p
        g.DeleteObject.argtypes = [ctypes.c_void_p]
        g.DeleteDC.argtypes = [ctypes.c_void_p]
        u.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        u.UpdateLayeredWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                          ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p, wt.DWORD]
        hbmp = g.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        ok = False
        if hbmp and bits:
            ctypes.memmove(bits, data, len(data))
            old = g.SelectObject(hdc, hbmp)
            size = wt.SIZE(W, H)
            src = wt.POINT(0, 0)
            blend = BLENDFUNCTION(0, 0, max(0, min(255, int(alpha))), 1)   # AC_SRC_OVER, AC_SRC_ALPHA
            ok = bool(u.UpdateLayeredWindow(self.hwnd, hdc_screen, None, ctypes.byref(size), hdc,
                                            ctypes.byref(src), 0, ctypes.byref(blend), 2))  # ULW_ALPHA
            g.SelectObject(hdc, old)
            g.DeleteObject(hbmp)
        g.DeleteDC(hdc)
        u.ReleaseDC(None, hdc_screen)
        return ok


def inside_ticker(b, x, y):
    return bool(b) and b[0] <= x <= b[2] and b[1] <= y <= b[3]


def placeholder(text):
    img = Image.new("RGB", (SQUARE, SQUARE), (0, 0, 0))
    d = ImageDraw.Draw(img)
    d.text((SQUARE / 2, SQUARE / 2 - 12), "SmartClock", font=font(22), fill=GOLD, anchor="mm")
    d.text((SQUARE / 2, SQUARE / 2 + 18), text, font=font(13), fill=GREY, anchor="mm")
    return img


def work_area(root, x=None, y=None):
    """Arbeitsbereich (ohne Taskleiste) des Monitors unter dem Punkt bzw. dem Fenster."""
    try:
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        user32 = ctypes.windll.user32
        if x is None:
            x = root.winfo_rootx() + root.winfo_width() // 2
            y = root.winfo_rooty() + root.winfo_height() // 2
        mon = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
            r = mi.rcWork
            return r.left, r.top, r.right, r.bottom
    except Exception:
        pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


# ------------------------------------------------------------------ Autostart
def autostart_command():
    if getattr(sys, "frozen", False):          # installierte SmartClock.exe
        return f'"{sys.executable}" --widget'
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        w = exe[:-10] + "pythonw.exe"
        if os.path.exists(w):
            exe = w
    return f'"{exe}" "{SCRIPT}"'


def set_autostart(on):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, autostart_command())
            else:
                try:
                    winreg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


# ------------------------------------------------------------------ Fenster
class Widget:
    def __init__(self):
        self.cfg = load_cfg()
        apply_skin(self.cfg)
        self.root = tk.Tk()
        self.root.title("SmartClock")
        self.root.configure(bg=KEY_HEX)
        self.root.minsize(80, 16)                # 16: minimiert ist nur die Kopfzeile da
        try:
            ico = os.path.join(DATA_DIR, "assets", "smartclock.ico")
            if os.path.exists(ico):
                self.root.iconbitmap(ico)
        except Exception:
            pass
        self.can_round = sys.platform == "win32"
        self.layered = Layered(self.root)
        self.per_pixel = False      # wird in apply_flags eingeschaltet (nur rahmenlos)

        self.canvas = tk.Canvas(self.root, bg=KEY_HEX, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)

        self.src = placeholder("warte auf erstes Bild …")
        self.src_mtime = 0.0
        self.state = None
        self.state_mtime = 0.0
        self.tk_img = None
        self.last_key = None
        self.drag = None
        self.resizing = None
        self._aspect_job = None
        self.rot_idx = 0
        self.rot_at = time.time()
        self.mid_idx = 0
        self.mid_at = time.time() + 4      # Wetter-Kachel versetzt zur rechten Kachel wechseln
        self.hovering = False
        self.press_at = None
        self.dismissed = {}          # name -> bis wann lokal ausgeblendet (Klick auf Meldungszahl)
        self.mic_override = None     # (stumm?, bis) - sofortige Anzeige nach Klick aufs Mikro
        self.mic_click_at = 0.0
        self.pulse = {}              # name -> Startzeit des Pulses bei neuer Meldung
        self.prev_counts = None
        self.last_img = None
        self.last_pages = None
        self.fade = None             # laufende Ueberblendung: [alt, neu, schritt]
        self.anim_job = None
        self.astro_last = 0.0        # wann zuletzt eine Himmelsseite zu sehen war
        self.astro_pick = 0          # welche Himmelsseite als naechste dran ist
        self.astro_showing = None
        self.force_page = None       # (seite, bis) - Rechtsklick -> Seite zeigen
        self.quiet_until = 0.0       # Ruhemodus: keine Meldungen, keine Animationen
        self.vol_acc = 0.0           # gesammelte Mausrad-Schritte fuer die Lautstaerke
        self.vol_busy = False
        self.hidden = False          # per Tastenkuerzel ausgeblendet
        self.started = time.time()
        self.cmd_seen = 0.0
        self.cfg_mtime = 0.0
        self.solar = None            # laufende Sonnensystem-Animation: {"base", "box", "t0", "s"}
        self.solar_job = None
        self.detail = None           # Detailfenster zum Himmelsereignis
        self.ov = None               # (altes) eigenes Uebersichtsfenster
        self.panel = None            # aufgeklapptes Widget: {"tab", "bar", "dy", "seen"}
        self.auto_opened = set()     # Ereignisse, fuer die das Fenster schon von selbst aufging

        self.v_mode = tk.StringVar(value=self.cfg.get("mode", "bar"))
        self.v_top = tk.BooleanVar(value=bool(self.cfg["topmost"]))
        self.v_border = tk.BooleanVar(value=bool(self.cfg["borderless"]))
        self.v_smooth = tk.BooleanVar(value=bool(self.cfg["smooth"]))
        self.v_snap = tk.BooleanVar(value=bool(self.cfg.get("snap", True)))
        self.v_round = tk.BooleanVar(value=bool(self.cfg.get("rounded", True)))
        self.v_auto = tk.BooleanVar(value=bool(self.cfg.get("autostart", True)))
        self.v_bg = tk.DoubleVar(value=float(self.cfg.get("bg_opacity", 0.7)))
        self.v_rot = tk.IntVar(value=int(self.cfg.get("rotate_seconds", 15)))
        self.v_anim = tk.BooleanVar(value=bool(self.cfg.get("animations", True)))
        self.v_quiet = tk.IntVar(value=0)
        self.build_menu()

        self.root.geometry(self.cfg.get("geometry_" + self.v_mode.get(), DEFAULTS["geometry_bar"]))
        self.canvas.bind("<Configure>", self.on_configure)
        self.canvas.bind("<Button-3>", self.show_menu)
        # Kein Doppelklick-Rahmen mehr: schnelles Weiterklicken der Rotation hat ihn ausgeloest.
        # Rahmen gibt es nur noch ueber Rechtsklick -> Rahmenlos.
        self.canvas.bind("<Double-Button-1>", self.release_double)
        self.canvas.bind("<ButtonPress-1>", self.start_drag)
        self.canvas.bind("<B1-Motion>", self.do_drag)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.canvas.bind("<Enter>", lambda e: setattr(self, "hovering", True))
        self.canvas.bind("<Leave>", lambda e: setattr(self, "hovering", False))
        self.canvas.bind("<Motion>", self.hover)
        self.canvas.bind("<MouseWheel>", self.on_wheel)
        self.canvas.bind("<Button-4>", lambda e: self.zoom(1.1))
        self.canvas.bind("<Button-5>", lambda e: self.zoom(1 / 1.1))
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.root.bind("<Escape>", lambda e: self.close_panel())

        self.apply_flags(save=False)
        self._saved_geo = self.cfg.get("geometry_" + self.v_mode.get(), "")
        self.root.after(150, self.restore_geometry)
        self.root.after(1200, self.restore_geometry)
        self.root.after(1500, lambda: setattr(self, "_placed", True))   # danach gilt wieder die gespeicherte Lage
        if self.v_auto.get():
            set_autostart(True)
        self.announce()
        self.start_hotkey()
        self.root.after(100, self.poll)

    def build_menu(self):
        m = tk.Menu(self.root, tearoff=0)
        view = tk.Menu(m, tearoff=0)
        view.add_radiobutton(label="Leiste (PC, scharf)", value="bar", variable=self.v_mode, command=self.switch_mode)
        view.add_radiobutton(label="Uhr (wie Small TV)", value="square", variable=self.v_mode, command=self.switch_mode)
        view.add_separator()
        self.v_tabs = tk.BooleanVar(value=not self.cfg.get("tabs_hidden", False))
        view.add_checkbutton(label="Reiter anzeigen", variable=self.v_tabs, command=lambda: self.toggle_tabs(self.v_tabs.get()))
        self.v_mini = tk.BooleanVar(value=bool(self.cfg.get("mini")))
        view.add_checkbutton(label="Minimiert (nur Kopfzeile)", variable=self.v_mini,
                             command=lambda: self.set_mini(self.v_mini.get()))
        m.add_cascade(label="Ansicht", menu=view)
        dock = tk.Menu(m, tearoff=0)
        for label, pos in (("Oben links", "nw"), ("Oben mittig", "n"), ("Oben rechts", "ne"),
                           ("Links mittig", "w"), ("Rechts mittig", "e"),
                           ("Unten links", "sw"), ("Unten mittig", "s"), ("Unten rechts", "se")):
            dock.add_command(label=label, command=lambda p=pos: self.dock(p))
        m.add_cascade(label="Andocken", menu=dock)
        size = tk.Menu(m, tearoff=0)
        for label, f in (("Klein", 0.75), ("Normal", 1.0), ("Groß", 1.5), ("Sehr groß", 2.0)):
            size.add_command(label=label, command=lambda f=f: self.set_scale(f))
        m.add_cascade(label="Größe", menu=size)
        bgm = tk.Menu(m, tearoff=0)
        for label, v in (("Deckend (100 %)", 1.0), ("85 %", 0.85), ("70 %", 0.7), ("55 %", 0.55),
                         ("40 %", 0.4), ("25 %", 0.25), ("Fast durchsichtig (10 %)", 0.1)):
            bgm.add_radiobutton(label=label, value=v, variable=self.v_bg, command=self.set_bg)
        m.add_cascade(label="Hintergrund", menu=bgm)
        skin = tk.Menu(m, tearoff=0)
        self.v_skin = tk.StringVar(value=self.cfg.get("skin") or "gold")
        for key, (label, _c) in SKINS.items():
            skin.add_radiobutton(label=label, value=key, variable=self.v_skin, command=self.set_skin)
        skin.add_separator()
        skin.add_command(label="Eigene Farbe …", command=self.pick_skin_color)
        m.add_cascade(label="Farbe / Skin", menu=skin)
        rot = tk.Menu(m, tearoff=0)
        for label, v in (("Aus (nur Stunden)", 0), ("alle 8 s", 8), ("alle 12 s", 12), ("alle 15 s", 15),
                         ("alle 20 s", 20), ("alle 30 s", 30)):
            rot.add_radiobutton(label=label, value=v, variable=self.v_rot, command=self.save)
        m.add_cascade(label="Rotation rechts", menu=rot)
        show = tk.Menu(m, tearoff=0)
        for label, pg in (("Sonnensystem", "solar"), ("Himmel heute", "sky"), ("Himmelsereignis", "event"),
                          ("Nächste Stunden", "hours"), ("Morgen", "tomorrow")):
            show.add_command(label=label, command=lambda pg=pg: self.show_page(pg))
        m.add_cascade(label="Seite zeigen", menu=show)
        m.add_command(label="Übersicht …", command=lambda: self.open_overview("Himmel"))
        quiet = tk.Menu(m, tearoff=0)
        for label, mins in (("Aus", 0), ("1 Stunde", 60), ("2 Stunden", 120), ("4 Stunden", 240), ("bis morgen 7 Uhr", -1)):
            quiet.add_radiobutton(label=label, value=mins, variable=self.v_quiet, command=lambda mm=mins: self.set_quiet(mm))
        m.add_cascade(label="Ruhemodus", menu=quiet)
        m.add_command(label="Ausblenden (Strg+Alt+W)", command=self.toggle_hidden)
        m.add_separator()
        m.add_checkbutton(label="Am Rand einrasten", variable=self.v_snap, command=self.save)
        m.add_checkbutton(label="Immer im Vordergrund", variable=self.v_top, command=self.apply_flags)
        m.add_checkbutton(label="Rahmenlos", variable=self.v_border, command=self.apply_flags)
        m.add_checkbutton(label="Runde Ecken", variable=self.v_round, command=self.redraw_force)
        m.add_checkbutton(label="Weich skalieren (Uhr-Ansicht)", variable=self.v_smooth, command=self.redraw_force)
        m.add_checkbutton(label="Animationen", variable=self.v_anim, command=self.set_extras)
        self.v_center = tk.BooleanVar(value=bool(self.cfg.get("start_centered", True)))
        m.add_checkbutton(label="Beim Start groß und mittig", variable=self.v_center,
                          command=lambda: (self.cfg.update(start_centered=bool(self.v_center.get())), self.save()))
        m.add_separator()
        m.add_checkbutton(label="Mit Windows starten", variable=self.v_auto, command=self.toggle_autostart)
        lang = tk.Menu(m, tearoff=0)
        self.v_lang = tk.StringVar(value=getattr(i18n, "LANG", "de") if i18n else "de")
        for code, label in (getattr(i18n, "LANGUAGES", None) or [("de", "Deutsch")]):
            lang.add_radiobutton(label=label, value=code, variable=self.v_lang, command=self.set_language)
        m.add_cascade(label="Sprache / Language", menu=lang)
        m.add_command(label="Beenden", command=self.quit)
        self.menu = m

    # ---------------------------------------------------------- Fenster-Logik
    def aspect(self):
        if self.v_mode.get() == "bar" and getattr(self, "panel", None):
            return 1.0 / PANEL_RATIO                 # aufgeklappt
        if self.v_mode.get() == "bar" and self.cfg.get("mini"):
            return BAR_W / MINI_H                    # minimiert: nur Kopfzeile
        return BAR_W / (BAR_H + HEAD) if self.v_mode.get() == "bar" else 1.0

    def restore_geometry(self):
        """Gespeicherte Position/Groesse wiederherstellen (auch auf dem zweiten Monitor)."""
        import re
        geo = self.cfg.get("geometry_" + self.v_mode.get(), DEFAULTS["geometry_" + self.v_mode.get()])
        m = re.match(r"(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)", geo)
        if not m:
            return
        w, h, x, y = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
        if self.v_mode.get() == "bar" and w < MIN_BAR_W:
            w = MIN_BAR_W
            h = int(round(w / self.aspect()))
        if self.v_mode.get() == "bar" and self.cfg.get("start_centered", True) and not getattr(self, "_placed", False):
            # Beim Start: etwas groesser und mittig auf dem Monitor, auf dem die Leiste zuletzt war
            L, T, R, B = work_area(self.root, x + w // 2, y + h // 2)
            w = min(int(self.cfg.get("start_width", 1000)), int((R - L) * 0.8))
            w = max(w, MIN_BAR_W)
            h = int(round(w / self.aspect()))
            x, y = L + (R - L - w) // 2, T + (B - T - h) // 2
            self._start_geo = (w, h, x, y)
        # Liegt die Position auf keinem Monitor mehr (z. B. zweiter Monitor aus), auf den naechsten holen
        L, T, R, B = work_area(self.root, x + w // 2, y + h // 2)
        x = max(L, min(x, R - w))
        y = max(T, min(y, B - h))
        self.root.geometry("%dx%d+%d+%d" % (w, h, x, y))
        if self.per_pixel:
            self.redraw_force()

    def apply_flags(self, save=True):
        self.cfg["topmost"] = bool(self.v_top.get())
        self.cfg["borderless"] = bool(self.v_border.get())
        self.root.attributes("-topmost", self.cfg["topmost"])
        if self.root.winfo_ismapped() and self.root.winfo_width() > 50:
            geo = self.root.geometry()
        else:
            geo = self.cfg.get("geometry_" + self.v_mode.get(), DEFAULTS["geometry_" + self.v_mode.get()])
        self.root.overrideredirect(self.cfg["borderless"])
        self.root.geometry(geo)
        was_pp = self.per_pixel
        self.per_pixel = False
        if self.cfg["borderless"] and self.layered.ok:
            self.per_pixel = self.layered.enable()
        elif was_pp:
            self.layered.disable()
        if not self.per_pixel and self.can_round:
            try:
                self.root.attributes("-transparentcolor", KEY_HEX)
                self.root.attributes("-alpha", float(self.cfg.get("opacity", 1.0)))
            except Exception:
                pass
        try:
            self.redraw_force()
        except Exception as e:     # ein Zeichenfehler darf den Fensteraufbau nie abbrechen
            self.log_error("apply_flags", e)
        if save:
            self.save()

    def set_bg(self):
        self.cfg["bg_opacity"] = float(self.v_bg.get())
        self.redraw_force()
        self.save()

    # ---------------------------------------------------------- Ruhemodus / Ausblenden / Lautstaerke
    def quiet(self):
        return time.time() < self.quiet_until

    def set_quiet(self, mins):
        now = datetime.now()
        if mins == 0:
            self.quiet_until = 0.0
        elif mins < 0:
            t = (now + timedelta(days=1 if now.hour >= 7 else 0)).replace(hour=7, minute=0, second=0, microsecond=0)
            self.quiet_until = t.timestamp()
        else:
            self.quiet_until = time.time() + mins * 60
        if self.detail and self.quiet():
            self.close_detail()
        self.redraw_force()

    def toggle_hidden(self):
        try:
            if self.hidden:
                self.root.deiconify()
                self.hidden = False
                self.apply_flags(save=False)
            else:
                if self.detail:
                    self.close_detail()
                self.root.withdraw()
                self.hidden = True
        except Exception as e:
            self.log_error("hide", e)

    def start_hotkey(self):
        """Strg+Alt+W systemweit (RegisterHotKey in eigenem Thread mit Nachrichtenschleife)."""
        if not self.cfg.get("hotkey", True) or sys.platform != "win32":
            return

        def loop():
            try:
                from ctypes import wintypes
                user32 = ctypes.windll.user32
                if not user32.RegisterHotKey(None, 0x5343, 0x0002 | 0x0001 | 0x4000, 0x57):   # CTRL|ALT|NOREPEAT, 'W'
                    return
                msg = wintypes.MSG()
                while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
                    if msg.message == 0x0312:                                               # WM_HOTKEY
                        self.hotkey_hit = True       # Tk nur aus dem Hauptthread anfassen
            except Exception:
                pass
        threading.Thread(target=loop, name="widget-hotkey", daemon=True).start()
        self.root.after(150, self._hotkey_check)

    def _hotkey_check(self):
        if getattr(self, "hotkey_hit", False):
            self.hotkey_hit = False
            self.toggle_hidden()
        try:
            self.root.after(150, self._hotkey_check)
        except Exception:
            pass

    def on_wheel(self, e):
        ctrl = bool(e.state & 0x0004)
        over_music = any(b[0] <= e.x <= b[2] and b[1] <= e.y <= b[3] for b in HITS.get("music") or [])
        if over_music and not ctrl and self.cfg.get("volume_wheel", True):
            self.vol_acc += 0.02 if e.delta > 0 else -0.02
            if not self.vol_busy:
                self._volume_apply()
            return
        self.zoom(1.1 if e.delta > 0 else 1 / 1.1)

    def _volume_apply(self):
        delta, self.vol_acc = self.vol_acc, 0.0
        if not delta:
            return
        self.vol_busy = True

        def job():
            try:
                sys.path.insert(0, os.path.dirname(SCRIPT))
                import mic_overlay
                v = mic_overlay.master_volume(delta)
                _VOLUME["show"] = (v, time.time() + 1.6)
            except Exception as ex:
                self.log_error("volume", ex)
            self.vol_busy = False            # Tk nur aus dem Hauptthread: _volume_wait schaut nach
        threading.Thread(target=job, name="widget-volume", daemon=True).start()
        self.root.after(60, self._volume_wait)

    def _volume_wait(self):
        if self.vol_busy:
            self.root.after(60, self._volume_wait)
            return
        self.redraw_force()
        if self.vol_acc:
            self._volume_apply()

    def announce(self):
        """Nur eine Widget-Instanz: eine alte bekommt 'quit' und beendet sich."""
        try:
            os.makedirs(os.path.dirname(CMD_FILE), exist_ok=True)
            with open(CMD_FILE, "w", encoding="utf-8") as f:
                json.dump({"cmd": "quit", "pid": os.getpid(), "ts": time.time()}, f)
            self.cmd_seen = os.path.getmtime(CMD_FILE)
        except Exception:
            pass

    def check_commands(self):
        try:
            m = os.path.getmtime(CMD_FILE)
        except Exception:
            m = 0
        if m and m != self.cmd_seen:
            self.cmd_seen = m
            try:
                c = read_json(CMD_FILE) or {}
            except Exception:
                c = {}
            if c.get("cmd") == "quit" and c.get("pid") != os.getpid() and c.get("ts", 0) > self.started - 1:
                self.quit()
                return
            if c.get("cmd") == "reload":
                self.reload_cfg()
            if c.get("cmd") == "overview":
                self.open_overview(c.get("tab") or "Himmel")
        try:
            cm = os.path.getmtime(CONFIG_FILE)
            if self.cfg_mtime == 0:
                self.cfg_mtime = cm
        except Exception:
            pass

    def reload_cfg(self):
        """Einstellungen aus Studio uebernehmen (Fensterposition bleibt)."""
        new = load_cfg()
        for k in ("geometry_bar", "geometry_square", "mode"):
            new[k] = self.cfg.get(k, new.get(k))
        self.cfg = new
        apply_skin(new)
        if i18n:
            i18n.load_lang()
        if hasattr(self, "v_skin"):
            self.v_skin.set(new.get("skin") or "gold")
        self.v_rot.set(int(new.get("rotate_seconds", 8)))
        self.v_anim.set(bool(new.get("animations", True)))
        self.v_bg.set(float(new.get("bg_opacity", 0.7)))
        self.v_auto.set(bool(new.get("autostart", True)))
        set_autostart(bool(new.get("autostart", True)))
        self.redraw_force()

    def write_alive(self):
        try:
            os.makedirs(os.path.dirname(ALIVE_FILE), exist_ok=True)
            with open(ALIVE_FILE, "w", encoding="utf-8") as f:
                json.dump({"ts": time.time(), "pid": os.getpid(), "version": self.cfg.get("version")}, f)
        except Exception:
            pass

    def show_page(self, pg):
        """Seite sofort zeigen und doppelt so lange stehen lassen wie sonst."""
        secs = max(8, int(self.v_rot.get() or 8))
        self.force_page = (pg, time.time() + 2 * secs)
        self.redraw()

    def station_maxmin(self):
        from tkinter import messagebox
        if not messagebox.askyesno("Wetterstation", "Höchst- und Tiefstwerte an der Konsole jetzt löschen?", parent=self.root):
            return
        try:
            import weather_station as wsl
            ok = wsl.maxmin_loeschen()
        except Exception:
            ok = False
        messagebox.showinfo("Wetterstation", "Gelöscht." if ok else
                            "Hat nicht geklappt – USB steckt? Urageuxy-Software geschlossen?", parent=self.root)

    def set_extras(self):
        self.cfg["animations"] = bool(self.v_anim.get())
        self.redraw_force()
        self.save()

    def toggle_border(self, _e=None):
        self.v_border.set(not self.v_border.get())
        self.apply_flags()

    def toggle_autostart(self):
        self.cfg["autostart"] = bool(self.v_auto.get())
        set_autostart(self.cfg["autostart"])
        self.save()

    def switch_mode(self):
        if self.detail:
            self.close_detail()
        old = "square" if self.v_mode.get() == "bar" else "bar"
        self.cfg["geometry_" + old] = self.root.geometry()
        self.root.geometry(self.cfg.get("geometry_" + self.v_mode.get(), DEFAULTS["geometry_" + self.v_mode.get()]))
        self.cfg["mode"] = self.v_mode.get()
        self.redraw_force()
        self.save()

    def resize_to(self, h):
        a = self.aspect()
        h = max(16 if self.cfg.get("mini") else 60, min(1600, int(h)))
        if self.v_mode.get() == "bar":
            h = max(h, int(MIN_BAR_W / a))
        w = int(h * a)
        self.root.geometry("%dx%d+%d+%d" % (w, h, self.root.winfo_x(), self.root.winfo_y()))

    def set_scale(self, f):
        base_h = (BAR_H + HEAD) if self.v_mode.get() == "bar" else 2 * SQUARE
        self.resize_to(base_h * f)
        self.root.after(80, self.save)

    def zoom(self, factor):
        self.resize_to(self.root.winfo_height() * factor)
        self.root.after(80, self.save)

    def hover(self, e):
        if self.panel:
            self.panel["moved"] = self.panel["seen"] = time.time()
        w, h = self.root.winfo_width(), self.root.winfo_height()
        if e.x > w - GRIP and e.y > h - GRIP:
            cur = "size_nw_se"
        elif self.hit_at(e.x, e.y) or (self.v_mode.get() == "bar" and not self.panel and e.y > h * HEAD / (BAR_H + HEAD)) \
                or (self.panel and any(b[0] <= e.x <= b[2] and b[1] <= e.y <= b[3] for b, _u in HITS.get("links") or [])):
            cur = "hand2"
        else:
            cur = "fleur" if self.v_border.get() else ""
        self.canvas.configure(cursor=cur)

    # ---------------------------------------------------------- Detailfenster (sacht einblenden)
    def detail_geometry(self):
        """Neben der Leiste, auf der Seite mit Platz; gleiche Hoehe."""
        self.root.update_idletasks()
        x, y = self.root.winfo_rootx(), self.root.winfo_rooty()
        w, h = self.root.winfo_width(), self.root.winfo_height()
        dw = int(h * DETAIL_W / (BAR_H + HEAD))
        L, T, R, B = work_area(self.root)
        gap = max(6, int(h * 0.03))
        dx = x + w + gap if x + w + gap + dw <= R else max(L, x - gap - dw)
        return dw, h, dx, y

    def toggle_detail(self):
        if self.detail:
            self.close_detail()
        else:
            self.open_detail()

    def open_detail(self, auto=False):
        ev = data_event()
        if not ev or self.detail:
            return
        dw, dh, dx, dy = self.detail_geometry()
        top = tk.Toplevel(self.root)
        top.overrideredirect(True)
        top.configure(bg=KEY_HEX)
        top.attributes("-topmost", True)
        top.geometry("%dx%d+%d+%d" % (dw, dh, dx, dy))
        cv = tk.Canvas(top, bg=KEY_HEX, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)
        lay = Layered(top)
        pp = self.per_pixel and lay.enable()
        if not pp:
            try:
                top.attributes("-transparentcolor", KEY_HEX)
            except Exception:
                pass
        cv.bind("<Button-1>", lambda e: self.close_detail())
        cv.bind("<Enter>", lambda e: self.detail and self.detail.update(seen=time.time()))
        cv.bind("<Motion>", lambda e: self.detail and self.detail.update(seen=time.time()))
        self.detail = {"top": top, "cv": cv, "lay": lay, "pp": pp, "ev": ev, "seen": time.time(),
                       "alpha": 0, "img": None, "tk": None, "closing": False, "auto": auto}
        self.render_detail_now()
        self._detail_fade(+1)

    def render_detail_now(self):
        dt = self.detail
        if not dt:
            return
        top = dt["top"]
        w, h = top.winfo_width(), top.winfo_height()
        if w < 10:
            w, h = self.detail_geometry()[:2]
        ev = data_event() or dt["ev"]
        bg = int(255 * float(self.v_bg.get())) if dt["pp"] else 255
        dt["img"] = render_detail(w, h, ev, bg, bool(self.v_round.get()) and self.can_round)
        self._detail_show()

    def _detail_show(self):
        dt = self.detail
        if not dt or dt["img"] is None:
            return
        if dt["pp"] and dt["lay"].show(dt["img"], dt["alpha"]):
            return
        img = flatten(dt["img"])
        dt["tk"] = ImageTk.PhotoImage(img)
        dt["cv"].delete("all")
        dt["cv"].create_image(0, 0, image=dt["tk"], anchor="nw")
        try:
            dt["top"].attributes("-alpha", max(0.05, dt["alpha"] / 255))
        except Exception:
            pass

    def _detail_fade(self, direction):
        """Sacht ein-/ausblenden: ~0,35 s in 10 Schritten."""
        dt = self.detail
        if not dt:
            return
        if not self.anim_on():
            dt["alpha"] = 255 if direction > 0 else 0
        else:
            dt["alpha"] = max(0, min(255, dt["alpha"] + direction * 26))
        self._detail_show()
        if direction > 0 and dt["alpha"] < 255:
            self.root.after(35, lambda: self._detail_fade(+1))
        elif direction < 0:
            if dt["alpha"] > 0:
                self.root.after(30, lambda: self._detail_fade(-1))
            else:
                try:
                    dt["top"].destroy()
                except Exception:
                    pass
                self.detail = None

    def close_detail(self):
        if self.detail and not self.detail["closing"]:
            self.detail["closing"] = True
            self._detail_fade(-1)

    def detail_tick(self):
        """Jede Sekunde: Countdown aktualisieren, nach 30 s ohne Maus schliessen,
        bei Ereignis in < 1 h einmal von selbst oeffnen."""
        dt = self.detail
        now = time.time()
        if dt and not dt["closing"]:
            try:
                px, py = dt["top"].winfo_pointerxy()
                if dt["top"].winfo_rootx() <= px < dt["top"].winfo_rootx() + dt["top"].winfo_width() \
                        and dt["top"].winfo_rooty() <= py < dt["top"].winfo_rooty() + dt["top"].winfo_height():
                    dt["seen"] = now
            except Exception:
                pass
            if now - dt["seen"] > (60 if dt["auto"] else 30):
                self.close_detail()
            else:
                dw, dh, dx, dy = self.detail_geometry()
                if dt["top"].geometry() != "%dx%d+%d+%d" % (dw, dh, dx, dy):
                    dt["top"].geometry("%dx%d+%d+%d" % (dw, dh, dx, dy))
                self.render_detail_now()
        elif not dt and self.v_mode.get() == "bar" and not self.quiet():
            ev = data_event()
            if ev:
                key = (ev["title"], ev["when"].isoformat())
                secs = (ev["when"] - datetime.now().astimezone()).total_seconds()
                if 0 < secs < 3600 and key not in self.auto_opened:
                    self.auto_opened.add(key)
                    self.open_detail(auto=True)

    # ---------------------------------------------------------- Uebersicht mit Reitern
    def open_overview(self, tab="Wetter"):
        """Klick auf einen Reiter: das Widget selbst klappt auf (kein eigenes Fenster)."""
        self.open_panel(tab)

    # ---------------------------------------------------------- aufgeklapptes Widget
    def open_panel(self, tab):
        if self.v_mode.get() != "bar":
            return
        if tab == "Leiste":                      # Reiter "Übersicht" = normale Leiste
            self.close_panel()
            return
        if self.cfg.get("mini"):
            self.set_mini(False)
        if self.panel:
            if self.panel["tab"] == tab:
                self.close_panel()
            else:
                self.panel["tab"] = tab
                self.panel["seen"] = time.time()
                self.redraw_force()
            return
        try:
            self.root.update_idletasks()
            w, h = self.root.winfo_width(), self.root.winfo_height()
            x, y = self.root.winfo_x(), self.root.winfo_y()
            nh = int(round(w * PANEL_RATIO))
            L, T, R, B = work_area(self.root)
            ny = y if y + nh <= B else max(T, y + h - nh)          # unten kein Platz -> nach oben aufklappen
            if self.detail:
                self.close_detail()
            self.panel = {"tab": tab, "bar": (w, h), "dy": y - ny, "seen": time.time(), "moved": time.time()}
            self.solar = None
            self.root.geometry("%dx%d+%d+%d" % (w, nh, x, ny))
            self.redraw_force()
        except Exception as e:
            self.log_error("panel", e)
            self.panel = None

    def studio_task(self, k):
        """Aufgabe: Auftrag in die Zwischenablage, Projekt in Claude oeffnen, kurzer Hinweis."""
        tasks = [t for t in (studio_links().get("_aufgaben") or []) if isinstance(t, dict) and t.get("name")]
        if not 0 <= k < len(tasks):
            return
        t = tasks[k]
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(t.get("prompt") or "")
        except Exception as ex:
            self.log_error("studio_task", ex)
        self.open_link("studio:" + t["projekt"] if t.get("projekt") else "https://claude.ai/new")
        try:
            tip = tk.Toplevel(self.root)
            tip.overrideredirect(True)
            tip.attributes("-topmost", True)
            tip.configure(bg="#12305a")
            tk.Label(tip, text="„%s“ ist in der Zwischenablage – in Claude mit Strg+V einfügen und abschicken." % t["name"],
                     bg="#12305a", fg="white", font=("Segoe UI", 11), padx=16, pady=10).pack()
            tip.update_idletasks()
            tip.geometry("+%d+%d" % (self.root.winfo_rootx() + 40, max(0, self.root.winfo_rooty() - tip.winfo_height() - 8)))
            tip.after(6000, tip.destroy)
        except Exception:
            pass

    def studio_manage(self):
        """Fenster 'Studio verwalten': Gruppen (Name, Farbe, Reihenfolge), Projekte (umbenennen, Gruppe, loeschen),
        Aufgaben (Name, Projekt, vorbereiteter Auftrag)."""
        from tkinter import ttk, colorchooser
        if getattr(self, "manage_win", None):
            try:
                self.manage_win.lift()
                self.manage_win.focus_force()
                return
            except Exception:
                self.manage_win = None
        BG, FG, FIELD, BLUE = "#0c0f16", "#e8e8ee", "#151b27", "#468cff"
        data = dict(studio_links())
        groups = [dict(g, farbe=tuple(g["farbe"]), old=g["name"]) for g in studio_groups(data)]
        projects = [(n, g["name"]) for g in groups for n in g["projekte"]]
        tasks = [dict(t) for t in (data.get("_aufgaben") or []) if isinstance(t, dict)]
        top = tk.Toplevel(self.root)
        self.manage_win = top
        top.title("Claude-Projekte verwalten")
        top.configure(bg=BG)
        top.attributes("-topmost", True)
        try:
            L_, T_, R_, B_ = work_area(self.root)
            top.geometry("800x620+%d+%d" % (max(L_, min(self.root.winfo_rootx() + 60, R_ - 820)),
                                            max(T_, min(self.root.winfo_rooty() + 40, B_ - 640))))
        except Exception:
            top.geometry("800x620")
        sty = ttk.Style(top)
        try:
            sty.theme_use("clam")
        except Exception:
            pass
        sty.configure("SC.TNotebook", background=BG, borderwidth=0)
        sty.configure("SC.TNotebook.Tab", background=FIELD, foreground=FG, padding=(14, 6), font=("Segoe UI", 10, "bold"))
        sty.map("SC.TNotebook.Tab", background=[("selected", "#1d3a66")])
        sty.configure("SC.TCombobox", fieldbackground=FIELD, background=FIELD, foreground=FG, arrowcolor=FG,
                      bordercolor=FIELD, lightcolor=FIELD, darkcolor=FIELD)
        sty.map("SC.TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", FG)],
                selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", FG)])
        nb = ttk.Notebook(top, style="SC.TNotebook")
        nb.pack(fill="both", expand=True, padx=12, pady=(12, 4))

        def page(title):
            outer = tk.Frame(nb, bg=BG)
            nb.add(outer, text=title)
            cv = tk.Canvas(outer, bg=BG, highlightthickness=0)
            sb = tk.Scrollbar(outer, orient="vertical", command=cv.yview)
            inner = tk.Frame(cv, bg=BG)
            inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
            cv.create_window((0, 0), window=inner, anchor="nw")
            cv.configure(yscrollcommand=sb.set)
            cv.pack(side="left", fill="both", expand=True)
            sb.pack(side="right", fill="y")
            cv.bind("<Enter>", lambda e: cv.bind_all("<MouseWheel>", lambda ev: cv.yview_scroll(-ev.delta // 120, "units")))
            cv.bind("<Leave>", lambda e: cv.unbind_all("<MouseWheel>"))
            return inner

        def ent(parent, var, width):
            return tk.Entry(parent, textvariable=var, bg=FIELD, fg=FG, insertbackground=FG, relief="flat",
                            font=("Segoe UI", 10), width=width)

        hexcol = lambda c: "#%02x%02x%02x" % tuple(int(v) for v in c)
        # ---------- Gruppen
        pg = page("Gruppen")
        gvars = []

        def draw_groups():
            for w in pg.winfo_children():
                w.destroy()
            tk.Label(pg, text="Name ändern, Farbe anklicken, mit ▲▼ sortieren. Leere Gruppen verschwinden beim Speichern.",
                     bg=BG, fg="#9aa0ad", font=("Segoe UI", 10)).pack(anchor="w", pady=(8, 6))
            gvars.clear()
            for i, g in enumerate(groups):
                fr = tk.Frame(pg, bg=BG)
                fr.pack(fill="x", pady=2)
                v = tk.StringVar(value=g["name"])
                gvars.append(v)
                v.trace_add("write", lambda *a, g=g, v=v: g.__setitem__("name", v.get().strip() or g["old"]))
                ent(fr, v, 26).pack(side="left", ipady=3)

                def pick(g=g):
                    c = colorchooser.askcolor(color=hexcol(g["farbe"]), parent=top, title="Farbe für " + g["name"])
                    if c and c[0]:
                        g["farbe"] = tuple(int(x) for x in c[0])
                        draw_groups()
                tk.Button(fr, text="   ", bg=hexcol(g["farbe"]), activebackground=hexcol(g["farbe"]), relief="flat",
                          command=pick, width=3).pack(side="left", padx=8)

                def move(i=i, dlt=-1):
                    j = i + dlt
                    if 0 <= j < len(groups):
                        groups[i], groups[j] = groups[j], groups[i]
                        draw_groups()
                tk.Button(fr, text="▲", command=lambda i=i: move(i, -1), bg=FIELD, fg=FG, relief="flat", width=2).pack(side="left")
                tk.Button(fr, text="▼", command=lambda i=i: move(i, 1), bg=FIELD, fg=FG, relief="flat", width=2).pack(side="left", padx=(2, 8))
                n = sum(1 for _p, gn in projects if gn == g["old"])
                tk.Label(fr, text="%d Projekt%s" % (n, "" if n == 1 else "e"), bg=BG, fg="#6c7280",
                         font=("Segoe UI", 9)).pack(side="left")
        draw_groups()
        # ---------- Projekte
        pp = page("Projekte")
        tk.Label(pp, text="Umbenennen, Gruppe wechseln oder löschen (Haken). Adressen bleiben beim Umbenennen erhalten.",
                 bg=BG, fg="#9aa0ad", font=("Segoe UI", 10)).pack(anchor="w", pady=(8, 6))
        prow = []
        for name, gname in projects:
            fr = tk.Frame(pp, bg=BG)
            fr.pack(fill="x", pady=2)
            vdel = tk.BooleanVar(value=False)
            tk.Checkbutton(fr, variable=vdel, bg=BG, activebackground=BG, selectcolor="#e8e8ee").pack(side="left")
            tk.Label(fr, text="löschen", bg=BG, fg="#e07060", font=("Segoe UI", 8)).pack(side="left", padx=(0, 6))
            vn = tk.StringVar(value=name)
            ent(fr, vn, 34).pack(side="left", ipady=3)
            vg = tk.StringVar(value=gname)
            cb = ttk.Combobox(fr, textvariable=vg, width=16, style="SC.TCombobox", font=("Segoe UI", 10))
            cb.pack(side="left", padx=8)
            cb.bind("<FocusIn>", lambda e, c=cb: c.configure(values=[g["name"] for g in groups] + GROUP_SUGGEST))
            tk.Label(fr, text="✓ Adresse" if data.get(name) else "ohne Adresse", bg=BG,
                     fg="#6c9c70" if data.get(name) else "#d0a050", font=("Segoe UI", 9)).pack(side="left")
            prow.append((name, gname, vn, vg, vdel))
        if not projects:
            tk.Label(pp, text="Noch keine Projekte – über „+ Projekte / Gruppen“ hinzufügen.", bg=BG, fg="#6c7280").pack(anchor="w")
        # ---------- Aufgaben
        pa = page("Aufgaben")
        tk.Label(pa, justify="left", bg=BG, fg="#9aa0ad", font=("Segoe UI", 10),
                 text="Ein Klick auf eine Aufgabe im Studio-Reiter legt den Auftrag in die Zwischenablage und öffnet das Projekt.\n"
                      "Dort nur noch Strg+V und Enter. Leerer Name = Aufgabe wird gelöscht.").pack(anchor="w", pady=(8, 6))
        arow = []
        abox = tk.Frame(pa, bg=BG)
        abox.pack(fill="x")

        def add_task(t=None):
            t = t or {"name": "", "projekt": "", "prompt": ""}
            fr = tk.Frame(abox, bg="#111621", padx=8, pady=6)
            fr.pack(fill="x", pady=4)
            row1 = tk.Frame(fr, bg="#111621")
            row1.pack(fill="x")
            tk.Label(row1, text="Name", bg="#111621", fg="#9aa0ad", font=("Segoe UI", 9)).pack(side="left")
            vn = tk.StringVar(value=t.get("name", ""))
            ent(row1, vn, 22).pack(side="left", padx=(4, 12), ipady=2)
            tk.Label(row1, text="Projekt", bg="#111621", fg="#9aa0ad", font=("Segoe UI", 9)).pack(side="left")
            vp = tk.StringVar(value=t.get("projekt", ""))
            ttk.Combobox(row1, textvariable=vp, width=34, style="SC.TCombobox", state="readonly", font=("Segoe UI", 10),
                         values=[""] + [n for n, _g in projects]).pack(side="left", padx=4)
            tx = tk.Text(fr, height=3, bg=FIELD, fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 10), wrap="word")
            tx.pack(fill="x", pady=(6, 0))
            tx.insert("1.0", t.get("prompt", ""))
            arow.append((vn, vp, tx))
        for t in tasks:
            add_task(t)
        tk.Button(pa, text="+ Aufgabe", command=add_task, bg=FIELD, fg="#9cc4ff", relief="flat",
                  font=("Segoe UI", 10, "bold"), padx=10, pady=4).pack(anchor="w", pady=8)
        info = tk.Label(top, text="", bg=BG, fg="#9aa0ad", font=("Segoe UI", 10))

        def close():
            self.manage_win = None
            try:
                top.destroy()
            except Exception:
                pass

        def save():
            try:
                cur = dict(studio_links())
                ren = {g["old"]: g["name"] for g in groups}
                newg = [{"name": g["name"], "farbe": g["farbe"], "projekte": []} for g in groups]
                byname = {g["name"].lower(): g for g in newg}
                tmap = {}
                for old, gold, vn, vg, vdel in prow:
                    url = cur.pop(old, None)
                    if vdel.get():
                        tmap[old] = ""
                        continue
                    new = vn.get().strip() or old
                    tmap[old] = new
                    if url:
                        cur[new] = url
                    gname = vg.get().strip() or ren.get(gold, gold)
                    gname = ren.get(gname, gname)
                    tg = byname.get(gname.lower())
                    if not tg:
                        tg = {"name": gname, "farbe": GROUP_COLORS[len(newg) % len(GROUP_COLORS)], "projekte": []}
                        newg.append(tg)
                        byname[gname.lower()] = tg
                    if new not in tg["projekte"]:
                        tg["projekte"].append(new)
                cur["_gruppen"] = [g for g in newg if g["projekte"]]
                cur["_zu"] = [ren.get(z, z) for z in (cur.get("_zu") or [])]
                cur["_aufgaben"] = [{"name": vn.get().strip(), "projekt": tmap.get(vp.get(), vp.get()),
                                     "prompt": tx.get("1.0", "end").strip()} for vn, vp, tx in arow if vn.get().strip()]
                cur.pop("_eigene", None)
                studio_save(cur)
            except Exception as ex:
                self.log_error("studio_manage", ex)
                info.configure(text="Speichern fehlgeschlagen: %s" % ex, fg="#e07060")
                return
            close()
            self.redraw_force()

        bar = tk.Frame(top, bg=BG)
        bar.pack(fill="x", padx=12, pady=(4, 12))
        info.pack(in_=bar, side="left")
        tk.Button(bar, text="Speichern", command=save, bg=BLUE, fg="white", activebackground="#2f6fe0", relief="flat",
                  font=("Segoe UI", 11, "bold"), padx=16, pady=6).pack(side="right")
        tk.Button(bar, text="Abbrechen", command=close, bg=FIELD, fg=FG, relief="flat", font=("Segoe UI", 10),
                  padx=12, pady=6).pack(side="right", padx=8)
        top.protocol("WM_DELETE_WINDOW", close)
        top.bind("<Escape>", lambda e: close())

    def studio_add(self):
        """Fenster 'Projekte hinzufuegen': eine oder viele claude.ai-Projektadressen einfuegen (optional 'Name | Adresse'),
        Namen pruefen, mit einem Klick alle speichern (studio_links.json, Gruppe 'Eigene')."""
        import re
        if getattr(self, "add_win", None):
            try:
                self.add_win.lift()
                self.add_win.focus_force()
                return
            except Exception:
                self.add_win = None
        BG, FG, FIELD, BLUE = "#0c0f16", "#e8e8ee", "#151b27", "#468cff"
        pat = re.compile(r"(?:https?://)?claude\.ai/project/([0-9a-fA-F-]{20,})")
        top = tk.Toplevel(self.root)
        self.add_win = top
        top.title("Projekte hinzufügen / Gruppen")
        top.configure(bg=BG)
        top.attributes("-topmost", True)
        try:
            L_, T_, R_, B_ = work_area(self.root)
            gx = max(L_, min(self.root.winfo_rootx() + 60, R_ - 780))
            gy = max(T_, min(self.root.winfo_rooty() + 40, B_ - 620))
            top.geometry("760x600+%d+%d" % (gx, gy))
        except Exception:
            top.geometry("760x600")
        top.minsize(600, 460)
        try:
            from tkinter import ttk
            sty = ttk.Style(top)
            sty.theme_use("clam")
            sty.configure("SC.TCombobox", fieldbackground=FIELD, background=FIELD, foreground=FG, arrowcolor=FG,
                          bordercolor=FIELD, lightcolor=FIELD, darkcolor=FIELD)
        except Exception:
            ttk = None
        tk.Label(top, text="Claude-Projekte hinzufügen", bg=BG, fg=BLUE, font=("Segoe UI", 14, "bold")).pack(anchor="w", padx=16, pady=(14, 2))
        tk.Label(top, justify="left", bg=BG, fg="#9aa0ad", font=("Segoe UI", 10),
                 text="Adressen einfügen – eine pro Zeile, z. B. aus der Adresszeile von claude.ai.\n"
                      "Optional mit Namen:  Marketing | https://claude.ai/project/…\n"
                      "Gruppe: aus der Liste wählen oder neuen Namen eintippen – neue Gruppe entsteht automatisch.\n"
                      "Schon vorhandene Projekte anhaken, um sie umzubenennen oder in eine andere Gruppe zu schieben."
                 ).pack(anchor="w", padx=16)
        txt = tk.Text(top, height=7, bg=FIELD, fg=FG, insertbackground=FG, relief="flat", font=("Consolas", 10), wrap="none")
        txt.pack(fill="x", padx=16, pady=(8, 6))
        try:
            clip = self.root.clipboard_get()
            if pat.search(clip or ""):
                txt.insert("1.0", clip.strip() + "\n")
        except Exception:
            pass
        groups = studio_groups()
        gnames = lambda: [g["name"] for g in groups] + [n for n in GROUP_SUGGEST
                                                         if n.lower() not in {g["name"].lower() for g in groups}]
        where = {n: g["name"] for g in groups for n in g["projekte"]}
        hdr = tk.Frame(top, bg=BG)
        hdr.pack(fill="x", padx=16)
        info = tk.Label(hdr, text="", bg=BG, fg="#9aa0ad", font=("Segoe UI", 10))
        info.pack(side="left")
        var_all = tk.StringVar(value="")

        def combo(parent, var, width=18):
            if ttk:
                return ttk.Combobox(parent, textvariable=var, values=gnames(), width=width, style="SC.TCombobox",
                                    font=("Segoe UI", 10))
            return tk.Entry(parent, textvariable=var, bg=FIELD, fg=FG, insertbackground=FG, relief="flat", width=width)

        cb_all = combo(hdr, var_all)
        cb_all.pack(side="right")
        tk.Label(hdr, text="Gruppe für alle:", bg=BG, fg="#9aa0ad", font=("Segoe UI", 10)).pack(side="right", padx=6)
        box = tk.Frame(top, bg=BG)
        box.pack(fill="both", expand=True, padx=16, pady=6)
        rows = []                                           # [(var_name, var_on, project_id, var_group)]
        existing = {v.rstrip("/").split("/project/")[-1]: k for k, v in studio_links().items()
                    if isinstance(v, str) and "/project/" in v}

        def parse(_e=None):
            for w in box.winfo_children():
                w.destroy()
            rows.clear()
            seen = set()
            lines = txt.get("1.0", "end").splitlines()
            n = 0
            for ln in lines:
                for m in pat.finditer(ln):
                    pid = m.group(1).lower()
                    if pid in seen:
                        continue
                    seen.add(pid)
                    label = ln[:m.start()].strip(" |\t-:;,")
                    label = re.sub(r"^https?://\S*$", "", label).strip()
                    n += 1
                    known = existing.get(pid)
                    var_n = tk.StringVar(value=label or known or "Projekt %d" % n)
                    var_on = tk.BooleanVar(value=not known)
                    var_g = tk.StringVar(value=var_all.get().strip() or where.get(known or "", "") or "Eigene")
                    fr = tk.Frame(box, bg=BG)
                    fr.pack(fill="x", pady=2)
                    tk.Checkbutton(fr, variable=var_on, bg=BG, activebackground=BG, selectcolor="#e8e8ee").pack(side="left")
                    tk.Entry(fr, textvariable=var_n, bg=FIELD, fg=FG, insertbackground=FG, relief="flat",
                             font=("Segoe UI", 10), width=28).pack(side="left", padx=(2, 6), ipady=3)
                    cb = combo(fr, var_g, 16)
                    cb.pack(side="left", padx=(0, 8))
                    if ttk:
                        cb.bind("<FocusIn>", lambda e, c=cb: c.configure(values=gnames()))
                    var_g.trace_add("write", lambda *a, o=var_on: o.set(True))
                    tk.Label(fr, text=("schon vorhanden: %s" % known) if known else "…" + pid[-12:], bg=BG,
                             fg="#d0a050" if known else "#6c7280", font=("Segoe UI", 9)).pack(side="left")
                    rows.append((var_n, var_on, pid, var_g))
            info.configure(text=("%d Projekt(e) erkannt" % len(rows)) if rows else
                           "Noch keine Projektadresse erkannt (Form: https://claude.ai/project/…)")

        txt.bind("<<Modified>>", lambda e: (txt.edit_modified(False), top.after(150, parse)))
        txt.bind("<KeyRelease>", lambda e: top.after(150, parse))

        def set_all(*_a):
            g = var_all.get().strip()
            if g:
                for _n, on, _p, vg in rows:
                    if on.get():                            # nur angehakte (neue) Projekte
                        vg.set(g)
        var_all.trace_add("write", set_all)

        def save():
            chosen = [(v.get().strip(), pid, (g.get().strip() or "Eigene")) for v, on, pid, g in rows
                      if on.get() and v.get().strip()]
            if not chosen:
                info.configure(text="Nichts ausgewählt.", fg="#e07060")
                return
            try:
                data = dict(studio_links())
                gs = studio_groups(data)
                for name, pid, gname in chosen:
                    old = existing.get(pid)
                    if old and old != name:                 # umbenannt -> alten Eintrag ersetzen
                        data.pop(old, None)
                    for g in gs:
                        g["projekte"] = [n for n in g["projekte"] if n not in (name, old)]
                    data[name] = "https://claude.ai/project/" + pid
                    tgt = next((g for g in gs if g["name"].lower() == gname.lower()), None)
                    if not tgt:
                        tgt = {"name": gname, "farbe": GROUP_COLORS[len(gs) % len(GROUP_COLORS)], "projekte": []}
                        gs.append(tgt)
                    tgt["projekte"].append(name)
                data["_gruppen"] = [g for g in gs if g["projekte"]]
                data.pop("_eigene", None)
                studio_save(data)
            except Exception as ex:
                self.log_error("studio_add", ex)
                info.configure(text="Speichern fehlgeschlagen: %s" % ex, fg="#e07060")
                return
            close()
            self.redraw_force()

        def close():
            self.add_win = None
            try:
                top.destroy()
            except Exception:
                pass

        bar = tk.Frame(top, bg=BG)
        bar.pack(fill="x", padx=16, pady=(4, 14))
        tk.Button(bar, text="Übernehmen", command=save, bg=BLUE, fg="white", activebackground="#2f6fe0",
                  relief="flat", font=("Segoe UI", 11, "bold"), padx=16, pady=6).pack(side="right")
        tk.Button(bar, text="Abbrechen", command=close, bg=FIELD, fg=FG, relief="flat", font=("Segoe UI", 10),
                  padx=12, pady=6).pack(side="right", padx=8)
        top.protocol("WM_DELETE_WINDOW", close)
        top.bind("<Escape>", lambda e: close())
        top.bind("<Control-Return>", lambda e: save())
        txt.focus_set()
        parse()

    def open_link(self, url):
        """Links aus der aufgeklappten Ansicht. 'studio:<Projekt>' -> Projekt in der Claude-App (claude://),
        ohne gespeicherte Adresse die Projektliste; sonst Browser."""
        if url == "studio-add:":
            self.studio_add()
            return
        if url == "studio-manage:":
            self.studio_manage()
            return
        if url.startswith("studio-task:"):
            self.studio_task(int(url[12:]))
            return
        if url == "station-toggle:":
            self.cfg["station_enabled"] = not self.cfg.get("station_enabled")
            _STATION.update(t=0.0, m=None)
            self.state_mtime = 0
            save_cfg(self.cfg)
            self.redraw_force()
            return
        if url == "station-maxmin:":
            self.station_maxmin()
            return
        if url == "sky-face:":
            self.cfg["sky_facing"] = (int(self.cfg.get("sky_facing", 0)) + 90) % 360
            save_cfg(self.cfg)
            self.redraw_force()
            return
        if url.startswith("studio-toggle:"):
            try:
                data = dict(studio_links())
                zu = [n for n in (data.get("_zu") or []) if isinstance(n, str)]
                g = url[14:]
                data["_zu"] = [n for n in zu if n != g] if g in zu else zu + [g]
                studio_save(data)
            except Exception as ex:
                self.log_error("studio_toggle", ex)
            self.redraw_force()
            return
        targets = [url]
        if url.startswith("studio:"):
            link = studio_links().get(url[7:])
            if link and "/project/" in link:
                targets = ["claude://claude.ai/project/" + link.rstrip("/").split("/project/")[1], link]
            else:
                targets = ["https://claude.ai/projects"]
        for t in targets:
            try:
                os.startfile(t)
                return
            except Exception as ex:
                self.log_error("link", ex)

    def data_tick(self):
        """Zusatzdaten fuers aufgeklappte Widget im Hintergrund holen (widgetdata.py)."""
        wd = _wd()
        if not wd:
            return
        try:
            tab = (self.panel or {}).get("tab")
            if self.panel:
                self.panel_last = time.time()
            recent = time.time() - getattr(self, "panel_last", 0) < 600       # Radar nur rund ums Aufklappen
            want = ["weather", "air", "sky"]
            if recent:
                want.append("radar")
            want.append("pc")                       # Kopfzeile zeigt CPU/GPU-Temperatur immer
            CAMS_CFG[:] = list(self.cfg.get("webcams") or [])
            cams = _cams(wd) if tab == "Cams" else None
            deals = read_json(DEALS_FILE) or {}
            wl = deals.get("wishlist_all") or []
            dev = (read_json(SC_CONFIG_FILE) or {}).get("device") or {}
            lat, lon = _latlon()
            wd.tick(lat, lon, want=tuple(want), cams=cams,
                    appids=[i.get("appid") for i in wl if i.get("appid")] if tab == "Angebote" else None,
                    clock=(dev.get("clock_ip", "192.168.1.50"), bool(dev.get("widget_only"))) if tab == "Hinweise" else None,
                    covers=wl if tab == "Angebote" else None)
        except Exception as e:
            self.log_error("data", e)

    def radar_frame(self, base):
        box = HITS.get("radar")
        if not box:
            return base
        try:
            fr = radar_compose((box[2] - box[0], box[3] - box[1]))
        except Exception as e:
            self.log_error("radar", e)
            fr = None
        if fr is None:
            return base
        img = base.copy()
        img.alpha_composite(fr, (int(box[0]), int(box[1])))
        return img

    def _radar_tick(self):
        self.radar_job = None
        if not (self.panel and self.panel.get("tab") == "Regen" and getattr(self, "radar_base", None) is not None):
            return
        try:
            if not self.fade:
                self.present(self.radar_frame(self.radar_base), keep=False)
        except Exception as e:
            self.log_error("radar", e)
        self.radar_job = self.root.after(500, self._radar_tick)

    def toggle_tabs(self, show=None):
        """Reiter in der Kopfzeile ein-/ausblenden (bleibt gespeichert)."""
        show = self.cfg.get("tabs_hidden", False) if show is None else bool(show)
        self.cfg["tabs_hidden"] = not show
        if getattr(self, "v_tabs", None) is not None:
            self.v_tabs.set(show)
        self.redraw_force()
        self.save()

    def set_mini(self, on):
        """Minimiert = nur noch die Kopfzeile (Uhrzeit, PC-Werte, Meldungen). Breite und Lage bleiben."""
        on = bool(on)
        if getattr(self, "v_mini", None) is not None:
            self.v_mini.set(on)
        if self.v_mode.get() != "bar" or on == bool(self.cfg.get("mini")):
            return
        try:
            if on and self.panel:
                self.close_panel()
            if self.detail:
                self.close_detail()
            self.root.update_idletasks()
            w, x, y = self.root.winfo_width(), self.root.winfo_x(), self.root.winfo_y()
            self.cfg["mini"] = on
            h = int(round(w / self.aspect()))
            L, T, R, B = work_area(self.root, x + w // 2, y)
            y = max(T, min(y, B - h))
            self.root.geometry("%dx%d+%d+%d" % (w, h, x, y))
        except Exception as e:
            self.log_error("mini", e)
        self.redraw_force()
        self.root.after(300, self.save)

    def close_panel(self):
        p = self.panel
        if not p:
            return
        self.panel = None
        try:
            w = self.root.winfo_width()
            bw, bh = p["bar"]
            bh = int(round(w / (BAR_W / (BAR_H + HEAD))))              # Breite kann sich geaendert haben
            x, y = self.root.winfo_x(), self.root.winfo_y()
            self.root.geometry("%dx%d+%d+%d" % (w, bh, x, y + p["dy"]))
            self._saved_geo = ""
            self.root.after(300, self.save)
        except Exception as e:
            self.log_error("panel", e)
        self.redraw_force()

    def open_overview_window(self, tab="Wetter"):
        """(alt) Eigenes Fenster mit Reitern (Wetter, Regen, Himmel, Angebote, Hinweise); oeffnet bzw. wechselt den Reiter."""
        ov = getattr(self, "ov", None)
        if ov:
            ov["tab"] = tab
            try:
                ov["top"].deiconify()
                ov["top"].lift()
                ov["top"].focus_force()
            except Exception:
                pass
            self.render_overview_now()
            return
        top = tk.Toplevel(self.root)
        top.title("SmartClock – Übersicht")
        top.configure(bg="#08080a")
        try:
            ico = os.path.join(DATA_DIR, "assets", "smartclock.ico")
            if os.path.exists(ico):
                top.iconbitmap(ico)
        except Exception:
            pass
        geo = self.cfg.get("overview_geometry")
        if not geo:
            L, T, R, B = work_area(self.root)
            w = min(int((R - L) * 0.7), 1080)
            h = int(w * OV_H / OV_W)
            geo = "%dx%d+%d+%d" % (w, h, L + (R - L - w) // 2, T + (B - T - h) // 2)
        top.geometry(geo)
        top.minsize(450, 280)
        cv = tk.Canvas(top, bg="#08080a", highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)
        self.ov = {"top": top, "cv": cv, "tab": tab, "tk": None, "job": None, "size": None}
        cv.bind("<Button-1>", self._ov_click)
        cv.bind("<Configure>", lambda e: self.render_overview_now())
        top.bind("<Escape>", lambda e: self.close_overview())
        for i, t in enumerate(OV_TABS):
            top.bind(str(i + 1), lambda e, t=t: self._ov_tab(t))       # Tasten 1-5 wechseln den Reiter
        top.bind("<Left>", lambda e: self._ov_step(-1))
        top.bind("<Right>", lambda e: self._ov_step(+1))
        top.protocol("WM_DELETE_WINDOW", self.close_overview)
        top.after(60, self.render_overview_now)
        self.ov["job"] = top.after(30000, self._ov_tick)

    def _ov_tab(self, t):
        if self.ov:
            self.ov["tab"] = t
            self.render_overview_now()
            self.redraw_force()

    def _ov_step(self, k):
        if self.ov:
            i = OV_TABS.index(self.ov["tab"]) if self.ov["tab"] in OV_TABS else 0
            self._ov_tab(OV_TABS[(i + k) % len(OV_TABS)])

    def _ov_click(self, e):
        for t, b in OV_HITS.items():
            if b[0] <= e.x <= b[2] and b[1] <= e.y <= b[3]:
                self._ov_tab(t)
                return

    def _ov_tick(self):
        ov = getattr(self, "ov", None)
        if not ov:
            return
        self.render_overview_now()
        ov["job"] = ov["top"].after(30000, self._ov_tick)        # Daten (Countdown, Uhrzeit) alle 30 s neu

    def render_overview_now(self):
        ov = getattr(self, "ov", None)
        if not ov:
            return
        try:
            w, h = ov["cv"].winfo_width(), ov["cv"].winfo_height()
            if w < 200 or h < 150:
                return
            img = render_overview(w, h, ov["tab"], self.state)
            ov["tk"] = ImageTk.PhotoImage(img)
            ov["cv"].delete("all")
            ov["cv"].create_image(0, 0, image=ov["tk"], anchor="nw")
        except Exception as ex:
            self.log_error("overview", ex)

    def close_overview(self):
        ov = getattr(self, "ov", None)
        if not ov:
            return
        try:
            self.cfg["overview_geometry"] = ov["top"].geometry()
            self.save()
        except Exception:
            pass
        try:
            if ov.get("job"):
                ov["top"].after_cancel(ov["job"])
            ov["top"].destroy()
        except Exception:
            pass
        self.ov = None
        try:
            self.redraw_force()
        except Exception:
            pass

    # ---------------------------------------------------------- Meldungen + Mikro
    def open_notify(self, name):
        now = time.time()
        if self.dismissed.get(name, 0) > now:      # Doppelklick -> nicht zweimal oeffnen
            return
        for target in (self.cfg.get("notify_open") or {}).get(name) or ["ms-phone:"]:
            try:
                os.startfile(target)
                break
            except Exception:
                continue
        # als gelesen markieren: Hauptskript blendet Meldungen bis jetzt aus (Uhr + Widget)
        try:
            data = read_json(DISMISS_FILE) or {}
            data = dict(data)
            data[name] = now
            tmp = DISMISS_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, DISMISS_FILE)
        except Exception:
            pass
        self.dismissed[name] = now + 60            # bis das Hauptskript nachgezogen hat
        self.redraw_force()

    def current_mic(self):
        st = self.state
        mic = dict((st or {}).get("mic") or {}) if is_fresh(st) else {}
        if self.mic_override:
            muted, until = self.mic_override
            if time.time() > until or (mic and bool(mic.get("muted")) == muted):
                self.mic_override = None
            else:
                mic["muted"] = muted
        return mic

    def toggle_mic(self):
        now = time.time()
        mic = self.current_mic()
        if not mic.get("active") or now - self.mic_click_at < 0.8:
            return
        self.mic_click_at = now
        target = not bool(mic.get("muted"))
        self.mic_override = (target, now + 30)
        self.redraw_force()

        def job():
            try:
                sys.path.insert(0, os.path.dirname(SCRIPT))
                import mic_overlay
                cfg = {"mic_overlay": (read_json(SC_CONFIG_FILE) or {}).get("mic_overlay") or {}}
                if not mic_overlay.set_mute(target, cfg):
                    self.mic_override = None
            except Exception:
                self.mic_override = None   # pycaw fehlt o. Ae. -> wieder echten Zustand zeigen
        threading.Thread(target=job, name="widget-mic", daemon=True).start()

    def release_double(self, e):
        # zweiter Klick eines schnellen Doppelklicks = ebenfalls weiterblaettern
        self.press_at = (e.x_root, e.y_root)
        self.release(e)

    def hit_at(self, x, y):
        """'mic', 'event', Name einer Meldungs-App oder None."""
        def inside(b):
            return b and b[0] <= x <= b[2] and b[1] <= y <= b[3]
        if self.v_mode.get() != "bar":
            return None
        for name, b in (HITS.get("btn") or {}).items():
            if inside(b):
                return "btn:" + name
        if inside(HITS.get("pc")):
            return "pc"
        if inside(HITS.get("mic")):
            return "mic"
        for t, b in (HITS.get("tabs") or {}).items():
            if inside(b):
                return "tab:" + t
        if inside(HITS.get("ticker")) or any(inside(b) for b in HITS.get("event") or []):
            return "event"
        for name, b in (HITS.get("notify") or {}).items():
            if inside(b):
                return name
        return None

    def release(self, e):
        click = self.press_at and abs(e.x_root - self.press_at[0]) < 4 and abs(e.y_root - self.press_at[1]) < 4 \
            and not self.resizing and self.v_mode.get() == "bar"
        hit = self.hit_at(e.x, e.y) if click else None
        if hit == "btn:mini":
            self.set_mini(not self.cfg.get("mini"))
        elif hit == "btn:tabs":
            self.toggle_tabs()
        elif hit == "pc":
            self.open_panel("Hinweise")                            # PC-Werte ausfuehrlich im Reiter Infos
        elif hit and hit.startswith("tab:"):
            self.open_panel(hit[4:])                               # gleicher Reiter nochmal -> zuklappen
        elif hit == "mic":
            self.toggle_mic()
        elif hit == "event" and inside_ticker(HITS.get("ticker"), e.x, e.y):
            self.toggle_detail()                                   # Countdown oben: kleines Detailfenster
        elif hit == "event":
            self.open_overview("Himmel")
        elif hit:
            self.open_notify(hit)
        elif click and self.panel:
            self.panel["seen"] = time.time()
            for b, url in HITS.get("links") or []:                 # Cam / Spiel / Projekt -> oeffnen
                if b[0] <= e.x <= b[2] and b[1] <= e.y <= b[3]:
                    self.open_link(url)
                    break
        elif click and not self.cfg.get("mini"):
            cw = self.canvas.winfo_width()
            d1 = cw * (DIV1 * BAR_H / DESIGN_H) / BAR_W
            d2 = cw * (DIV2 * BAR_H / DESIGN_H) / BAR_W
            busy = busy_with(self.state)
            # Klick = Details in der Uebersicht, passend zu dem, was dort gerade steht
            if e.x < d1:
                self.open_overview("Regen" if getattr(self, "_cur_w", "") == "rain" else "Wetter")
            elif e.x < d2:
                pg = getattr(self, "_cur_o", "rain")
                self.open_overview({"rain": "Regen", "deals": "Angebote", "event": "Himmel", "sky": "Himmel",
                                    "solar": "Himmel", "hints": "Hinweise", "comment": "Hinweise"}.get(pg, "Regen"))
            elif not busy:
                self.open_overview("Himmel")                       # Sonnensystem -> 12 Monate Himmel
        self.press_at = None
        self.drag = None
        self.resizing = None
        self.save()

    def start_drag(self, e):
        self.press_at = (e.x_root, e.y_root)
        w, h = self.root.winfo_width(), self.root.winfo_height()
        if e.x > w - GRIP and e.y > h - GRIP:
            self.resizing = (e.x_root, e.y_root, w, h)
            self.drag = None
            return
        self.resizing = None
        self.drag = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

    def do_drag(self, e):
        if self.resizing:
            x0, y0, w0, h0 = self.resizing
            a = self.aspect()
            nh = max(h0 + (e.y_root - y0), (w0 + (e.x_root - x0)) / a)
            self.resize_to(nh)
            return
        if not (self.drag and self.v_border.get()):
            return
        x, y = e.x_root - self.drag[0], e.y_root - self.drag[1]
        if self.v_snap.get():
            w, h = self.root.winfo_width(), self.root.winfo_height()
            L, T, R, B = work_area(self.root, e.x_root, e.y_root)
            m = int(self.cfg.get("margin", 8))
            cx = (L + R - w) // 2
            if abs(x - (L + m)) < SNAP:
                x = L + m
            elif abs(x + w - (R - m)) < SNAP:
                x = R - m - w
            elif abs(x - cx) < SNAP:
                x = cx
            if abs(y - (T + m)) < SNAP:
                y = T + m
            elif abs(y + h - (B - m)) < SNAP:
                y = B - m - h
        self.root.geometry("+%d+%d" % (x, y))

    def dock(self, pos):
        if not self.v_border.get():
            self.v_border.set(True)
            self.apply_flags()
        self.root.update_idletasks()
        w, h = self.root.winfo_width(), self.root.winfo_height()
        L, T, R, B = work_area(self.root)
        m = int(self.cfg.get("margin", 8))
        x = L + m if "w" in pos else (R - m - w if "e" in pos else (L + R - w) // 2)
        y = T + m if "n" in pos else (B - m - h if "s" in pos else (T + B - h) // 2)
        self.root.geometry("+%d+%d" % (x, y))
        self.root.after(80, self.save)

    def show_menu(self, e):
        try:
            self.menu.tk_popup(e.x_root, e.y_root)
        finally:
            self.menu.grab_release()

    def on_configure(self, _e=None):
        self.redraw()
        if self._aspect_job:
            self.root.after_cancel(self._aspect_job)
        self._aspect_job = self.root.after(250, self.fix_aspect)

    def fix_aspect(self):
        self._aspect_job = None  # fertig
        w, h = self.root.winfo_width(), self.root.winfo_height()
        a = self.aspect()
        if abs(w - h * a) > 2:
            self.resize_to(w / a)      # Breite behalten, Hoehe anpassen

    def save(self):
        try:
            if self.root.winfo_ismapped() and self.root.winfo_width() > 50 and not getattr(self, "panel", None):
                self.cfg["geometry_" + self.v_mode.get()] = self.root.geometry()
        except Exception:
            pass
        self.cfg.update({"mode": self.v_mode.get(), "smooth": bool(self.v_smooth.get()),
                         "bg_opacity": float(self.v_bg.get()), "rotate_seconds": int(self.v_rot.get()),
                         "snap": bool(self.v_snap.get()), "rounded": bool(self.v_round.get()),
                         "autostart": bool(self.v_auto.get()), "version": 12,
                         "animations": bool(self.v_anim.get())})
        save_cfg(self.cfg)

    def quit(self):
        self.save()
        self.root.destroy()

    # ---------------------------------------------------------- Daten + Zeichnen
    def pointer_inside(self):
        """Maus wirklich ueber der Leiste? (<Leave> kommt bei durchsichtigen Fenstern nicht immer an)"""
        try:
            px, py = self.root.winfo_pointerxy()
            x, y = self.root.winfo_rootx(), self.root.winfo_rooty()
            return x <= px < x + self.root.winfo_width() and y <= py < y + self.root.winfo_height()
        except Exception:
            return False

    def log_error(self, where, exc):
        """Fehler in widget_error.log festhalten (pythonw hat keine Konsole), jeden nur einmal."""
        msg = "%s: %r" % (where, exc)
        if msg == getattr(self, "_last_err", None):
            return
        self._last_err = msg
        try:
            import traceback
            with open(os.path.join(DATA_DIR, "widget_error.log"), "a", encoding="utf-8") as f:
                f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + msg + "\n" + traceback.format_exc() + "\n")
        except Exception:
            pass

    def poll(self):
        try:
            self._poll()
        except Exception as e:
            self.log_error("poll", e)
            self.fade = None          # nie in einer haengenden Ueberblendung stecken bleiben
        finally:
            self.root.after(1000, self.poll)

    def _poll(self):
        self.check_commands()
        if i18n and int(time.time()) % 10 == 0:          # Sprache im Studio/Assistenten umgestellt?
            old = i18n.LANG
            if i18n.load_lang() != old:
                self.v_lang.set(i18n.LANG)
                self.build_menu()
                self.redraw_force()
        if int(time.time()) % 30 == 0 or not getattr(self, "_alive_once", False):
            self._alive_once = True
            self.write_alive()
        if self.hidden:
            return
        if self.hovering and not self.pointer_inside():
            self.hovering = False
        self.data_tick()
        if self.panel:
            # zurueck zur Leiste: einige Sekunden nach dem Verlassen bzw. nach 60 s ohne Mausbewegung darueber
            now = time.time()
            if self.pointer_inside() or getattr(self, "add_win", None) or getattr(self, "manage_win", None):
                self.panel["seen"] = self.panel["moved"] = now
            wait = max(2.0, float(self.cfg.get("panel_close_seconds", 8)))
            if now - self.panel["seen"] > wait or now - self.panel.get("moved", now) > max(60.0, wait):
                self.close_panel()
        try:
            self.detail_tick()
        except Exception as e:
            self.log_error("detail", e)
        try:
            m = os.path.getmtime(FRAME_FILE)
            if m != self.src_mtime:
                with Image.open(FRAME_FILE) as im:
                    im.load()
                    self.src = im.convert("RGB")
                self.src_mtime = m
                if time.time() - m > STALE_SECONDS:
                    self.src = placeholder("kein neues Bild seit %d min" % ((time.time() - m) // 60))
        except Exception:
            pass
        try:
            m = os.path.getmtime(STATE_FILE)
            if m != self.state_mtime:
                st = read_state()
                if st:
                    station_merge(st, self.cfg)
                    self.state, self.state_mtime = st, m
        except Exception:
            pass
        self.redraw()
        try:
            geo = self.root.geometry()
            if geo != self._saved_geo and self.drag is None and not self.resizing \
                    and self.root.winfo_width() > 50:
                self._saved_geo = geo
                self.save()
        except Exception:
            pass

    def set_language(self):
        if not i18n:
            return
        try:
            i18n.set_lang(self.v_lang.get())
        except Exception as ex:
            self.log_error("language", ex)
        self.build_menu()                       # Menue in der neuen Sprache
        self.redraw_force()

    def set_skin(self, value=None):
        self.cfg["skin"] = value or self.v_skin.get()
        apply_skin(self.cfg)
        save_cfg(self.cfg)
        self.redraw_force()

    def pick_skin_color(self):
        try:
            from tkinter import colorchooser
            c = colorchooser.askcolor(color="#%02x%02x%02x" % GOLD, parent=self.root, title="Eigene Akzentfarbe")
        except Exception as ex:
            self.log_error("skin", ex)
            return
        if c and c[1]:
            self.v_skin.set(c[1])
            self.set_skin(c[1])

    def redraw_force(self):
        self.last_key = None
        self.fade = None
        self.last_pages = None          # bei erzwungenem Neuzeichnen nicht ueberblenden
        self.redraw()

    def anim_on(self):
        return bool(self.cfg.get("animations", True)) and not self.quiet()

    def header_extras(self):
        now = time.time()
        st = self.state
        counts = {n["name"]: n.get("count", 0) for n in ((st or {}).get("notify") or [])} if is_fresh(st) else {}
        if self.prev_counts is not None:
            for name, c in counts.items():
                if c > self.prev_counts.get(name, 0):
                    NOTIFY_LOG.append((datetime.now(), name, c - self.prev_counts.get(name, 0)))
                    del NOTIFY_LOG[:-40]
                    if self.anim_on():
                        self.pulse[name] = now
        self.prev_counts = counts
        pulse = {}
        for name, t0 in list(self.pulse.items()):
            p = 1.0 - (now - t0) / 2.4
            if p <= 0:
                del self.pulse[name]
            else:
                pulse[name] = 0.5 + 0.5 * math.cos((1 - p) * math.pi * 3) * p if p < 1 else 1.0
        self.dismissed = {k: v for k, v in self.dismissed.items() if v > now}
        hb = heartbeat()
        blink = (0.35 + 0.65 * (int(now) % 2)) if self.anim_on() else 1.0
        ticker = None
        try:
            ev = data_event()
            if ev and -3 * 3600 < (ev["when"] - datetime.now().astimezone()).total_seconds() < 24 * 3600:
                name = ev.get("name") or ev["title"]
                ticker = ("%s · %s" % (name, _astro().countdown(ev)), EVENT_COLOR.get(ev["kind"], GOLD))
        except Exception:
            ticker = None
        quiet = datetime.fromtimestamp(self.quiet_until).strftime("%H:%M") if self.quiet() else None
        return {"ov_tab": (self.panel or {}).get("tab"), "hb": hb, "blink": blink, "mic": self.current_mic(),
                "dismissed": set(self.dismissed), "pulse": {} if quiet else pulse, "ticker": ticker, "quiet": quiet,
                "pc": pc_badge(self.state), "mini": bool(self.cfg.get("mini")), "tabs_hidden": bool(self.cfg.get("tabs_hidden"))}

    def redraw(self):
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if w < 4 or h < 4:
            return
        if self.fade:              # Ueberblendung laeuft gerade -> nicht dazwischenfunken
            return
        if self.v_mode.get() == "bar" and (w < 200 or h < (16 if self.cfg.get("mini") else 60)):
            return                 # Fenster beim Start noch winzig -> erst zeichnen, wenn es seine Groesse hat
        rounded = bool(self.v_round.get()) and self.can_round
        bg_alpha = int(255 * float(self.v_bg.get())) if self.per_pixel else 255
        turn = None
        if self.v_mode.get() == "bar" and self.panel:
            hx = self.header_extras()
            now = datetime.now()
            key = ("panel", w, h, self.state_mtime, now.strftime("%H:%M"), now.second // (4 if self.panel["tab"] == "Hinweise" else 10),
                   rounded, bg_alpha,
                   self.per_pixel, self.panel["tab"], hx["hb"][0], tuple(sorted(hx["dismissed"])),
                   (hx["mic"] or {}).get("active"), (hx["mic"] or {}).get("muted"), (hx.get("ticker") or ("",))[0],
                   tuple(hx["pc"]))
            if key == self.last_key:
                return
            img = render_panel(w, h, self.state, self.panel["tab"], rounded, bg_alpha, hx)
            turn = ("panel", self.panel["tab"])
            self.solar = None
            self.radar_base = img if (self.panel["tab"] == "Regen" and HITS.get("radar")) else None
            if self.radar_base is not None:
                img = self.radar_frame(img)
                if getattr(self, "radar_job", None) is None:
                    self.radar_job = self.root.after(500, self._radar_tick)
        elif self.v_mode.get() == "bar":
            secs = int(self.v_rot.get())
            every = float(self.cfg.get("astro_every_minutes", 10)) * 60
            due = time.time() - self.astro_last >= every or self.astro_showing is not None
            pages = rotation_pages(self.state, self.cfg, due, self.astro_pick) if secs > 0 \
                else (["now"] if busy_with(self.state) else ["hours"])
            busy = busy_with(self.state)
            wpages = [p for p in pages if p in WEATHER_PAGES] or ["now"]
            opages = [p for p in pages if p not in WEATHER_PAGES] or ["hours"]
            fp = self.force_page
            if fp and time.time() < fp[1]:
                grp = wpages if fp[0] in WEATHER_PAGES else opages
                if fp[0] not in grp:
                    grp.append(fp[0])
                if grp is wpages:
                    self.mid_idx, self.mid_at = grp.index(fp[0]), time.time()
                else:
                    self.rot_idx, self.rot_at = grp.index(fp[0]), time.time()
            elif fp:
                self.force_page = None
            # Aktuelle Seite beim Namen festhalten: aendert sich die Liste (z. B. "Himmel heute" faellt weg),
            # darf nichts verrutschen
            if getattr(self, "_cur_o", None) in opages:
                self.rot_idx = opages.index(self._cur_o)
            if getattr(self, "_cur_w", None) in wpages:
                self.mid_idx = wpages.index(self._cur_w)
            if not (fp and time.time() < fp[1]):
                home = "solar" if busy else "rain"                  # Grundbild der Mitte
                rest = [p for p in opages if p not in ("solar", "rain")]
                opages = [self.home_page(rest, secs, home)]
                self.rot_idx = 0
            cur_o = opages[self.rot_idx % len(opages)]
            dur_o = int(self.cfg.get("solar_seconds", 45)) if cur_o == "solar" else secs
            if secs and not self.hovering and time.time() - self.rot_at >= dur_o:
                self.rot_idx += 1
                self.rot_at = time.time()
            if secs and not self.hovering and time.time() - getattr(self, "mid_at", 0) >= secs:
                self.mid_idx = getattr(self, "mid_idx", 0) + 1
                self.mid_at = time.time()
            n = len(opages)
            page = opages[self.rot_idx % n]
            wp = wpages[getattr(self, "mid_idx", 0) % len(wpages)]
            self._cur_o, self._cur_w = page, wp
            left, mid = wp, None                                   # Wetter immer links
            hx = self.header_extras()
            shown = page if page in ASTRO_PAGES else None
            if shown and self.astro_showing != shown:
                self.astro_showing = shown
            elif not shown and self.astro_showing:          # Himmelsseite ist durch -> Pause, naechste reihum
                self.astro_showing = None
                self.astro_last = time.time()
                self.astro_pick += 1
            extras = dict(hx, page=page, left_page=left, mid_page=mid, dots=((self.rot_idx % n), n) if n else None)
            key = ("bar", w, h, self.state_mtime, datetime.now().strftime("%H:%M:%S"), rounded, bg_alpha,
                   self.per_pixel, page, left, mid, hx["hb"][0], round(hx["blink"], 2), tuple(sorted(hx["dismissed"])),
                   tuple(sorted((a, round(b, 2)) for a, b in hx["pulse"].items())),
                   (hx["mic"] or {}).get("active"), (hx["mic"] or {}).get("muted"), hx.get("ov_tab"),
                   (hx.get("ticker") or ("",))[0], tuple(hx["pc"]), hx["mini"], hx["tabs_hidden"])
            if key == self.last_key:
                return
            img = render_bar(w, h, self.state, rounded, bg_alpha, extras)
            turn = (page, left, mid)
            self.solar_prepare(img, h)
            if hx["pulse"] and self.anim_job is None:      # Puls fluessig abspielen (~12 Bilder/s)
                self.anim_job = self.root.after(80, self._anim_tick)
        else:
            side = min(w, h)
            key = ("sq", w, h, self.src_mtime, bool(self.v_smooth.get()), rounded, self.per_pixel)
            if key == self.last_key:
                return
            img = render_square(self.src, side, bool(self.v_smooth.get()), rounded)
        self.last_key = key
        old = self.last_img
        changed_page = turn is not None and self.last_pages is not None and turn != self.last_pages
        self.last_pages = turn
        if self.solar and self.solar["base"] is img:
            img = self.solar_frame(img)
        if changed_page and self.anim_on() and old is not None and old.size == img.size:
            self.fade = [old, img, 0]
            self._fade_step()
            return
        self.present(img)

    # ---------------------------------------------------------- Sonnensystem als Dauerbild
    def home_page(self, opages, secs, home="solar"):
        """Mittlere Kachel: Grundbild (home), ausser es steht eine Unterbrechung an (Warteschlange abarbeiten).
        Starke Ereignisse alle strong_every_minutes, alles andere reihum alle other_every_minutes."""
        now = time.time()
        q = getattr(self, "home_queue", [])
        if q and now - self.home_shown >= max(8, secs or 15):
            q.pop(0)
            self.home_shown = now
        if not q and now >= getattr(self, "home_next_strong", 0):
            strong = [p for p in strong_pages() if p in opages]
            if strong:
                q.extend(strong)
                self.home_next_strong = now + float(self.cfg.get("strong_every_minutes", 5)) * 60
            else:
                self.home_next_strong = now + 60                         # in einer Minute wieder schauen
            self.home_shown = now
        other_every = float(self.cfg.get("other_every_minutes", 30)) * 60
        if not hasattr(self, "home_last_other"):
            self.home_last_other = now - other_every + 60                # erste Runde 1 min nach dem Start
        if not q and other_every > 0 and now - self.home_last_other >= other_every:
            # alle uebrigen Seiten nacheinander (je eine Rotationsdauer), Angebote zuerst
            others = [p for p in opages if p not in ("solar", "rain")]
            others.sort(key=lambda p: 0 if p == "deals" else 1)
            if others:
                q.extend(others)
                self.home_shown = now
            self.home_last_other = now
        self.home_queue = q
        return q[0] if q else home

    # ---------------------------------------------------------- Sonnensystem-Animation (~10 Bilder/s)
    def solar_prepare(self, base, h):
        boxes = HITS.get("solar") or []
        if not boxes:
            self.solar = None
            return
        s = h / (BAR_H + HEAD) * (BAR_H / DESIGN_H)
        t0 = self.solar["t0"] if self.solar else time.time()
        self.solar = {"base": base, "box": boxes[0], "t0": t0, "s": s * 1.0}
        if self.solar_job is None:
            self.solar_job = self.root.after(80, self._solar_tick)

    def solar_frame(self, base=None):
        sl = self.solar
        x0, y0, x1, y1 = sl["box"]
        if x1 - x0 < 8 or y1 - y0 < 8:
            return (base or sl["base"])
        if not hasattr(self, "solar_epoch"):
            self.solar_epoch = time.time()                       # einmal je Programmstart: Zeitraffer laeuft weiter
        el = time.time() - self.solar_epoch
        speed = float(self.cfg.get("solar_days_per_second", 1.0))
        from datetime import timezone
        n = datetime.now(timezone.utc)
        start = datetime(n.year, n.month, 1, tzinfo=timezone.utc)
        today = (n - start).total_seconds() / 86400
        # ab dem 1. des Monats durch die naechsten 12 Monate; ohne Animation: heute
        days = (el * speed) % 365 if self.anim_on() else today
        frame = render_solar(int(x1 - x0), int(y1 - y0), days, sl["s"] * 1.25, start=start)
        img = (base or sl["base"]).copy()
        img.alpha_composite(frame, (int(x0), int(y0)))
        return img

    def _solar_tick(self):
        self.solar_job = None
        if not self.solar or self.v_mode.get() != "bar":
            return
        try:
            if not self.fade:
                self.present(self.solar_frame(), keep=False)
        except Exception as e:
            self.log_error("solar", e)
        if self.anim_on():
            self.solar_job = self.root.after(80, self._solar_tick)

    def _anim_tick(self):
        self.anim_job = None
        try:
            self.redraw()
        except Exception as e:
            self.log_error("anim", e)

    def _fade_step(self):
        try:
            self._fade_step_inner()
        except Exception as e:
            self.log_error("fade", e)
            self.fade = None

    def _fade_step_inner(self):
        """Weicher Seitenwechsel: 7 Zwischenbilder in ~0,25 s."""
        if not self.fade:
            return
        old, new, i = self.fade
        i += 1
        steps = 7
        if i >= steps:
            self.fade = None
            self.present(new)
            return
        self.fade[2] = i
        t = i / steps
        t = t * t * (3 - 2 * t)                       # sanft rein und raus
        self.present(Image.blend(old, new, t), keep=False)
        self.root.after(35, self._fade_step)

    def present(self, img, keep=True):
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if keep:
            self.last_img = img
        if self.per_pixel:
            if img.size != (w, h):
                full = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                full.paste(img, ((w - img.size[0]) // 2, (h - img.size[1]) // 2))
                img = full
            if self.layered.show(img):
                return
            self.per_pixel = False          # klappt nicht -> Rueckfall auf normale Darstellung
            self.layered.disable()
            try:
                self.root.attributes("-transparentcolor", KEY_HEX)
            except Exception:
                pass
        img = flatten(img)
        self.tk_img = ImageTk.PhotoImage(img)
        self.canvas.delete("all")
        self.canvas.create_image(w // 2, h // 2, image=self.tk_img, anchor="center")

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    # pythonw hat keine Konsole: Startfehler und harte Abstuerze in widget_error.log / widget_crash.log festhalten
    try:
        import faulthandler
        _fh = open(os.path.join(DATA_DIR, "widget_crash.log"), "a", encoding="utf-8")
        _fh.write("\n=== Start %s PID %d ===\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), os.getpid()))
        _fh.flush()
        faulthandler.enable(file=_fh, all_threads=True)
    except Exception:
        pass
    try:
        Widget().run()
    except Exception:
        import traceback
        try:
            with open(os.path.join(DATA_DIR, "widget_error.log"), "a", encoding="utf-8") as f:
                f.write("\n=== Startfehler %s ===\n" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                traceback.print_exc(file=f)
        except Exception:
            pass
        raise
