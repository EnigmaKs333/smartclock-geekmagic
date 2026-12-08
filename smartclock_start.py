import sys
# COM im Hauptthread als MTA: comtypes (pycaw, Mikro-Check) wuerde sonst STA setzen,
# dann kommen WinRT-Aufrufe (Musik/GSMTC) im Hintergrundprozess nie zurueck -> Haenger.
sys.coinit_flags = 0
import asyncio
import base64
import concurrent.futures
import ctypes
import hashlib
import io
import json
import math
import os
import re
import socket
import struct
import textwrap
import time
from ctypes import Structure, byref, c_uint, sizeof
try:
    from ctypes import windll                # nur Windows
except ImportError:                          # Linux / Raspberry Pi / macOS
    windll = None
IS_WINDOWS = os.name == "nt"
from datetime import datetime, timedelta

import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

try:                                     # Sprache Deutsch/Englisch: Texte werden erst beim Zeichnen uebersetzt (i18n.py)
    import i18n
    tr = i18n.tr
    if not getattr(ImageDraw.ImageDraw, "_sc_tr", False):
        _pil_text, _pil_len = ImageDraw.ImageDraw.text, ImageDraw.ImageDraw.textlength
        ImageDraw.ImageDraw.text = lambda self, xy, text, *a, **k: _pil_text(self, xy, tr(text), *a, **k)
        ImageDraw.ImageDraw.textlength = lambda self, text, *a, **k: _pil_len(self, tr(text), *a, **k)
        ImageDraw.ImageDraw._sc_tr = True
    try:
        import tkinter as _tk                # Overlays (Mikrofon, Nachrichten) laufen in diesem Prozess
        i18n.install_tk(_tk)
    except Exception:
        pass
except Exception:
    i18n = None

    def tr(t):
        return t

try:
    import psutil
except Exception:
    psutil = None

try:
    import claude_usage                 # Claude-Verbrauch aus der Statuszeile von Claude Code
except Exception:
    claude_usage = None

try:
    import pynvml
except Exception:
    pynvml = None

try:  # EXE: Daten unter %LOCALAPPDATA%\\SmartClock, als Skript: dieser Ordner
    from sc_paths import DATA_DIR as SCRIPT_DIR, FROZEN as _FROZEN
except ImportError:
    SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
    _FROZEN = False
CONFIG_FILE = os.path.join(SCRIPT_DIR, "geekmagic_app_config.json")
APPOINTMENTS_FILE = os.path.join(SCRIPT_DIR, "appointments.json")
DEBUG_LOG = os.path.join(SCRIPT_DIR, "smartclock_debug.log")
COVER_CACHE_FILE = os.path.join(SCRIPT_DIR, "cover_cache.jpg")
TRACK_CACHE_FILE = os.path.join(SCRIPT_DIR, "cover_track_cache.json")
HEARTBEAT_FILE = os.path.join(SCRIPT_DIR, "smartclock_heartbeat.json")
CRASH_LOG = os.path.join(SCRIPT_DIR, "smartclock_crash.log")


def _enable_crash_log():
    """Harte Abstuerze (z. B. 0xC0000005 in COM/NVML/WinRT) beenden Python ohne Fehlermeldung.
    faulthandler schreibt dann den Python-Stack aller Threads in smartclock_crash.log."""
    try:
        import faulthandler
        if os.path.exists(CRASH_LOG) and os.path.getsize(CRASH_LOG) > 1024 * 1024:
            os.replace(CRASH_LOG, CRASH_LOG + ".1")
        fh = open(CRASH_LOG, "a", encoding="utf-8")
        fh.write(f"\n=== Start {datetime.now():%Y-%m-%d %H:%M:%S} PID {os.getpid()} ===\n")
        fh.flush()
        faulthandler.enable(file=fh, all_threads=True)
        globals()["_CRASH_FH"] = fh  # Datei muss offen bleiben
    except Exception:
        pass


_enable_crash_log()
WARNINGS_CACHE_FILE = os.path.join(SCRIPT_DIR, "cache", "dwd_alerts.json")
POLLEN_CACHE_FILE = os.path.join(SCRIPT_DIR, "cache", "dwd_pollen.json")

IMG_SIZE = (240, 240)
BG_COLOR = (0, 0, 0)
UPLOAD_TIMEOUT = (3, 8)   # (Verbindungsaufbau, Antwort) in Sekunden - vorher 30 s, die Uhr wirkte dann eingefroren
UPLOAD_RETRIES = 1
REACHABILITY_TIMEOUT = 3
SPOTIFY_TOKEN = {"access_token": None, "expires_at": 0}

DEFAULT_CONFIG = {
    "device": {
        "widget_only": False,           # nur Desktop-Widget: Daten sammeln, aber keine SmartClock-Uhr ansteuern (Zweit-PC)
        "clock_ip": "192.168.1.50",
        "day_brightness": 70,
        "night_brightness": 20,
        "night_start_hour": 22,
        "night_end_hour": 7,
        "backend": "stock",
        "stream_port": 7777,
        # Abwesenheit: PC gesperrt oder lange keine Eingabe
        "away_enabled": True,
        "away_on_lock": True,
        "away_idle_minutes": 20,
        "away_mode": "clock",          # clock = eingebaute Uhr der SmallTV, dim = Rotation gedimmt, dark = Anzeige schwarz
        "away_theme": 1,
        "home_theme": 3,
        "away_brightness": 10,
        # Helligkeit: feste Uhrzeiten (hours) oder nach Sonnenauf-/-untergang (sun)
        "brightness_mode": "sun",
        "sun_evening_offset_minutes": 30,   # Nacht beginnt so viele Minuten nach Sonnenuntergang
        "sun_morning_offset_minutes": 0,    # Nacht endet so viele Minuten nach Sonnenaufgang
        "twilight_minutes": 40,             # weicher Uebergang Tag <-> Nacht (0 = hart umschalten)
        # Standby / Herunterfahren des PCs
        "standby_mode": "clock",            # clock = eingebaute Uhr, dark = Helligkeit 0, none = nichts tun
        # Uhr im Netz suchen, wenn sie unter der IP nicht antwortet
        "auto_discover": True,
        "discover_after_failures": 4,
        "discover_interval_minutes": 10,
    },
    "calendars": {"show_location": True, "max_items_today": 5},
    "weather": {
        "location_label": "Ort wird ermittelt …",   # neutral: Auto-Ort (locate.py) setzt den echten Ort
        "latitude": 51.1634,                         # Mitte Deutschlands, bis der Ort bestimmt ist
        "longitude": 10.4477,
        "show_wind": True,
        "show_rain": True,
        "show_humidity": False,
        "show_min_max": True,
        "accent_sunny": "#ffc84a",
        "accent_cloudy": "#bec3cd",
        "accent_rain": "#5a96e6",
        "accent_snow": "#e1ebf5",
        "accent_fog": "#9696a0",
        "accent_thunder": "#ffdc3c",
        "model": "icon_seamless",
        "refresh_minutes": 10,
        "stale_minutes": 30,
        "smart_day_pages": True,
        "tomorrow_from_hour": 17,
        "feels_like_min_diff": 3,
        "gust_warn_kmh": 40,
        "uv_warn_index": 5,
        "hourly_strip_hours": 5,
        "rain_threshold_mm": 0.1,
        "night_dim_text": True,
        "sun_times": True,
        "rain_alarm_enabled": True,
        "rain_alarm_minutes": 15,           # Vorwarnzeit
        "rain_alarm_seconds": 10,
        "rain_alarm_cooldown_minutes": 60,
        "station_on_clock": True,           # lokale Wetterstation (nur wenn das Widget Werte ablegt)
        "pressure_alarm_enabled": True,     # Hinweis, wenn der Luftdruck in 3 h um 3 hPa oder mehr faellt
        "pressure_alarm_seconds": 10,
        "pressure_alarm_cooldown_minutes": 180,
        "frost_hint": True,                 # morgens/abends Glaette- und Frosthinweis
        "auto_location": True,              # Ort per Windows-Standortdienst bestimmen (locate.py), alle 6 h
        "alerts_enabled": True,
        "alerts_min_severity": "moderate",   # minor / moderate / severe / extreme
        "alerts_refresh_minutes": 10,
        "alert_seconds": 15,
        "alerts_max_pages": 3,
        "pollen_enabled": True,
        "pollen_partregion_id": 0,           # DWD-Teilregion, 0 = automatisch nach Ort (91 = Nordhessen)
        "pollen_min_level": 1.0,             # 0..3, Seite erscheint erst ab dieser Belastung
        "pollen_types": ["Hasel", "Erle", "Esche", "Birke", "Graeser", "Roggen", "Beifuss", "Ambrosia"],
        "pollen_refresh_minutes": 60,
        "pollen_seconds": 12,
    },
    "music": {
        "priority": True,
        "show_seconds": 120,
        "poll_seconds": 3,
        "spotify_only": False,              # veraltet, ersetzt durch source_* (wird ignoriert)
        "source_spotify": True,
        "source_youtube_music": True,       # YouTube-Music-Desktop-App (th-ch u. ae.)
        "source_apple_music": True,
        "source_vlc": True,
        "source_browser": True,             # Chrome, Edge, Firefox, Opera, Brave
        "browser_music_only": True,         # Browser nur mit Album-Angabe (YouTube Music ja, normale YouTube-Videos nein)
        "source_other": False,              # alle uebrigen Apps (Media Player, Deezer, Tidal ...)
        "show_cover": True,
        "layout_mode": "balanced",
        "cover_mode": "auto",
        "cover_cache": True,
        "cover_size": 110,
        "prefer_spotify_fallback": True,
        "spotify_client_id": "",
        "spotify_client_secret": "",
        "compact_header_text": "NOW PLAYING",
        "show_music_icon": False,
        "music_icon_style": "none",
        "show_source_label": True,
        "show_progress": True,
        "progress_refresh_seconds": 5,
        "title_font_size": 24,
        "artist_font_size": 18,
        "album_font_size": 12,
        "title_width": 18,
        "title_lines": 3,
        "artist_width": 24,
        "artist_lines": 2,
        "layout_presets": {
            "balanced": {
                "header_y": 60,
                "title_y": 84,
                "title_font_size": 24,
                "title_width": 18,
                "title_lines": 3,
                "divider_y": 158,
                "artist_y": 170,
                "artist_font_size": 18,
                "artist_width": 24,
                "artist_lines": 2,
                "album_y": 214,
                "left_padding": 16
            },
            "title_focus": {
                "header_y": 56,
                "title_y": 78,
                "title_font_size": 26,
                "title_width": 17,
                "title_lines": 4,
                "divider_y": 164,
                "artist_y": 176,
                "artist_font_size": 16,
                "artist_width": 24,
                "artist_lines": 2,
                "album_y": 216,
                "left_padding": 16
            },
            "minimal": {
                "header_y": 58,
                "title_y": 88,
                "title_font_size": 22,
                "title_width": 19,
                "title_lines": 3,
                "divider_y": 154,
                "artist_y": 166,
                "artist_font_size": 17,
                "artist_width": 25,
                "artist_lines": 2,
                "album_y": 212,
                "left_padding": 16
            }
        }
    },
    "gaming": {
        "enabled": True,
        "priority_over_music": True,
        "poll_seconds": 3,
        "min_vram_mb": 300,
        "show_process_name": True,
        "show_gpu_temp": True,
        "show_gpu_power": False,
        "accent_color": "#ff5a3c",
        "display_mode": "now_gaming",
        "alternate_seconds": 15,
        "exit_grace_seconds": 20,
        "footer_refresh_seconds": 30,
        "stream_poll_seconds": 1,
        "stream_footer_refresh_seconds": 1,
        "show_cover": True,
        "game_names": {},
        "game_whitelist": [],
        "game_folders": [],
        "rtss_enabled": True,
        "mic_warning": True,
        "warnings_enabled": True,
        "warn_gpu_temp_c": 85,
        "warn_ram_percent": 92,
        "warn_vram_percent": 95,
        "warn_fps_below": 0,
        "warn_hold_seconds": 10,
        "warn_show_seconds": 8,
        "warn_cooldown_minutes": 5,
        "break_reminder": True,
        "break_after_minutes": 120,
        "break_repeat_minutes": 60,
        "break_show_seconds": 15,
        "session_summary": True,
        "summary_min_minutes": 5,
        "summary_seconds": 120,
        "week_summary": True,
        "week_seconds": 60,
        "week_min_session_minutes": 3,
        "week_top_games": 3,
        "checkpoint_minutes": 5,
        "exclude_processes": [
            "chrome.exe", "msedge.exe", "firefox.exe", "discord.exe",
            "explorer.exe", "dwm.exe", "obs64.exe", "obs32.exe",
            "SearchHost.exe", "StartMenuExperienceHost.exe", "TextInputHost.exe",
            "Spotify.exe", "EpicGamesLauncher.exe", "Steam.exe", "steamwebhelper.exe",
            "GalaxyClient.exe", "Battle.net.exe", "EADesktop.exe", "RiotClientServices.exe",
            "ApplicationFrameHost.exe", "widgets.exe", "SystemSettings.exe",
            "wallpaper32.exe", "wallpaper64.exe", "webwallpaper32.exe", "vrserver.exe", "vrmonitor.exe",
            "EpicWebHelper.exe", "EpicOnlineServices.exe", "EpicOnlineServicesHost.exe", "EpicOnlineServicesUserHelper.exe",
            "UnrealCEFSubProcess.exe", "CrashReportClient.exe", "EABackgroundService.exe", "EALocalHostSvc.exe",
            "UbisoftConnect.exe", "upc.exe", "UplayWebCore.exe", "GalaxyClient Helper.exe", "RiotClientUx.exe",
            "RiotClientUxRender.exe", "Agent.exe", "steamservice.exe", "gameoverlayui.exe", "gameoverlayui64.exe",
            "GameBarPresenceWriter.exe", "GameBar.exe", "XboxPcApp.exe",
        ],
    },
    "claude": {
        "comment_enabled": True,            # Kommentar-Seite an/aus (Sprueche gehen auch ohne KI und Internet)
        "source": "auto",                   # auto = lokale KI, wenn installiert, sonst Sprueche; ollama; library; claude
        "fallback_library": True,           # faellt die Quelle aus, kommt ein Spruch aus der Bibliothek
        "ollama_url": "http://127.0.0.1:11434",
        "ollama_model": "qwen2.5:3b",
        "ollama_keep_alive": 0,             # Modell sofort wieder entladen (Arbeitsspeicher/Grafikkarte frei)
        "api_key_env": "ANTHROPIC_API_KEY",
        "model": "claude-haiku-5-5",
        "comment_tone": "locker",           # locker / trocken / frech / motivierend / sachlich
        "comment_max_chars": 70,
        "comment_refresh_minutes": 30,
        "daily_request_limit": 60,          # Sicherheitsgrenze pro Tag
        "placement": "page",                # page = eigene Seite nach "Jetzt", weather_now = statt Stundenleiste
        "comment_seconds": 12,
        "idle_after_minutes": 5,            # so lange ohne Maus/Tastatur gilt als "nicht aktiv"
        "show_every_active_minutes": 10,    # Wetter-Kommentar-Seite: haeufiger, wenn du am PC bist
        "show_every_idle_minutes": 45,      # ... seltener, wenn du nicht am PC bist
        "refresh_active_minutes": 20,       # neuer Text: aktiv
        "refresh_idle_minutes": 60,         # neuer Text: inaktiv
        "gaming_comment": True,             # Spruch nach jeder Gaming-Session
        "music_comment": True,              # gelegentlich ein Spruch, waehrend Musik laeuft
        "music_comment_active_minutes": 15,
        "music_comment_idle_minutes": 45,
        "music_comment_seconds": 8,
        "accent_color": "#d97757",
    },
    "deals": {
        "enabled": True,                    # Seite "Gratisspiele & Angebote"
        "epic": True,                       # Epic-Gratisspiele
        "steam_free": True,                 # Steam-Spiele zu 100 % reduziert
        "show_upcoming": True,              # "bald gratis" (naechste Epic-Woche)
        "wishlist": True,                   # Rabatte auf der Steam-Wunschliste (muss oeffentlich sein)
        "steam_id": "",                     # leer = automatisch aus Steam
        "min_discount": 30,
        "max_wishlist": 6,
        "refresh_hours": 3,
        "show_every_minutes": 60,           # neue Angebote kommen sofort, bekannte hoechstens so oft
        "per_round": 2,
        "seconds": 10,
    },
    "maintenance": {
        "enabled": True,                    # Sicherungen regelmaessig aufraeumen
        "interval_hours": 24,
        "keep_days": 30,                    # aelter -> Monats-ZIP unter backups/archiv
    },
    "design": {
        "theme": "classic",                 # classic = bunte Akzente, gold = Gold auf Schwarz
        "gold_keep_photos": True,         # Album-/Spielcover in Originalfarben
        "gold_keep_warnings": True,       # Unwetter, Pollen, Gaming-Warnung, MIC AUS behalten ihre Warnfarben
        "gold_keep_weather": True,        # Wetterseiten behalten ihre wetterabhaengigen Farben
        "gold_saturation": 0.85,
        "animate_weather": False,           # Wetterseiten als GIF mit bewegten Icons
        "anim_frames": 8,
        "anim_frame_ms": 150,
        "moon_page": True,
        "moon_only_night": True,
        "moon_seconds": 15,
        "solar_page": True,            # nachts abwechselnd Mond / Sonnensystem
    },
    "notify": {
        "enabled": True,
        "backend": "auto",                  # auto | db | listener (Windows-Benachrichtigungscenter)
        "poll_seconds": 5,
        "privacy": "count",                 # count = nur Anzahl, sender = Absender, full = mit Text
        "show_notice": True,                # Vollbild-Hinweis bei neuer Meldung
        "notice_seconds": 6,
        "page": False,                      # eigene Seite "Nachrichten" in der Rotation (nur wenn Meldungen offen)
        "page_seconds": 10,
        "banner": True,                     # zusaetzlich Anzeige ueber jeder Seite (nicht auf der Nachrichten-Seite)
        "banner_style": "numbers",          # numbers = nur farbige Zahlen, circles = Zahlenkreise, frame, badges, bar
        "banner_opacity": 0.55,             # nur bar: 0 durchsichtig ... 1 deckend
        "banner_position": "bottom",        # nur bar; Mikro-Banner liegt oben
        "max_age_hours": 12,
    },
    "mic_overlay": {
        "enabled": True,
        "trigger": "device",                # device = beim Einstecken pruefen, usage = App nutzt Mikro, both
        "devices": [],                      # leer = alle Mikros, sonst Namensteile
        "ignore_devices": [],
        "ignore_virtual": True,             # Steam Streaming Microphone, Voicemeeter, NVIDIA Broadcast ... ignorieren
        "notice_seconds": 6,
        "notice_on_start": True,
        "min_level": 0.0,
        "on_text": "MIC AN",
        "off_text": "MIC AUS",
        "on_color": "#2FA84F",              # gruen = an
        "off_color": "#E0242B",             # rot = aus
        "banner_when_muted": True,
        "style": "badge",                   # badge (klein, Standard seit 24.11.) | banner | frame | full
        "position": "top",
        "show_app_name": True,
        "poll_seconds": 1.5,
        "off_delay_seconds": 3,
        "ignore_apps": [],
        "away_notice": True,                # Hinweis beim Einstecken auch im Abwesenheitsmodus
    },
    "claude_usage": {
        "pin": False,                       # Uhr bleibt dauerhaft auf der Claude-Verbrauchsseite (Spiel/Abwesenheit gehen vor)
        "seconds": 15,                      # Anzeigedauer in der normalen Rotation
        "max_age_hours": 24,                # aeltere Werte in der Rotation nicht mehr zeigen
        # "mode": normal | alternate (jede 2. Seite) | auto (nach Verbrauch) | pin (fest); fehlt er, gilt "pin" oben
        "auto_alt_pct": 60,                 # auto: ab hier im Wechsel
        "auto_pin_pct": 80,                 # auto: ab hier fest
        "ping_minutes": 0,                # Auto-Abfrage an Claude Code alle n Minuten (0 = aus), ca. 1.000 Tokens je Abfrage
    },
    "pages": {
        "order": ["weather_alerts", "music", "weather_now", "claude_usage", "messages", "claude", "weather_today", "weather_tomorrow", "deals", "pollen", "moon"],
        "weather_now_seconds": 20,
        "appointment_seconds": 15,
        "weather_today_seconds": 12,
        "weather_tomorrow_seconds": 12,
    },
}

WEATHER_CODES = {
    0: "Klar", 1: "Meist klar", 2: "Teilw. bewölkt", 3: "Bewölkt",
    45: "Nebel", 48: "Reifnebel", 51: "Nieselregen", 53: "Nieselregen",
    55: "Starker Niesel", 56: "Gefr. Niesel", 57: "Gefr. Niesel",
    61: "Leichter Regen", 63: "Regen", 65: "Starker Regen",
    66: "Gefr. Regen", 67: "Gefr. Regen",
    71: "Leichter Schnee", 73: "Schnee", 75: "Starker Schnee", 77: "Schneegriesel",
    80: "Regenschauer", 81: "Regenschauer", 82: "Starke Schauer",
    85: "Schneeschauer", 86: "Schneeschauer",
    95: "Gewitter", 96: "Gewitter + Hagel", 99: "Gewitter + Hagel",
}

class LASTINPUTINFO(Structure):
    _fields_ = [("cbSize", c_uint), ("dwTime", c_uint)]


MAX_LOG_BYTES = 2 * 1024 * 1024  # cap smartclock_debug.log at ~2 MB so it can't grow forever


def debug_log(message):
    try:
        if os.path.exists(DEBUG_LOG) and os.path.getsize(DEBUG_LOG) > MAX_LOG_BYTES:
            try:
                # Rotation: altes Log wird zu smartclock_debug.log.1 (eine Generation reicht)
                os.replace(DEBUG_LOG, DEBUG_LOG + ".1")
            except Exception:
                pass
        with open(DEBUG_LOG, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}\n")
    except Exception:
        pass


_HEARTBEAT = {"at": 0.0}


def heartbeat(state=""):
    """Lebenszeichen fuer den Watchdog (hoechstens alle 10 s geschrieben)."""
    now = time.time()
    if now - _HEARTBEAT["at"] < 10:
        return
    _HEARTBEAT["at"] = now
    try:
        # atomar schreiben: erst Temp-Datei, dann ersetzen - der Watchdog liest nie eine halbe Datei
        tmp = HEARTBEAT_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ts": now, "pid": os.getpid(), "state": state,
                       "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}, f)
        os.replace(tmp, HEARTBEAT_FILE)
    except Exception:
        _HEARTBEAT["at"] = 0.0  # z. B. Datei gerade vom Watchdog geoeffnet -> beim naechsten Aufruf erneut


def update_config_file(section, key, value):
    """Aendert genau einen Wert in der Config-Datei (mit Sicherung), alles andere bleibt unangetastet."""
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        backup = CONFIG_FILE + ".bak_auto"
        with open(backup, "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False, indent=2)
        raw.setdefault(section, {})[key] = value
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        debug_log(f"config write error: {e}")
        return False


def deep_merge(base, current):
    if isinstance(base, dict) and isinstance(current, dict):
        out = dict(base)
        for k, v in current.items():
            out[k] = deep_merge(base.get(k), v)
        return out
    return current if current is not None else base


def migrate_config(raw):
    """Alte Schluesselnamen auf neue umstellen (Farbschema enigma -> gold)."""
    d = raw.get("design") if isinstance(raw, dict) else None
    if isinstance(d, dict):
        if d.get("theme") == "enigma":
            d["theme"] = "gold"
        for k in list(d):
            if k.startswith("enigma_"):
                d.setdefault("gold_" + k[7:], d.pop(k))
    return raw


def load_config():
    if i18n:
        i18n.load_lang()
    if not os.path.exists(CONFIG_FILE):
        return json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return deep_merge(DEFAULT_CONFIG, migrate_config(json.load(f)))
    except Exception as e:
        debug_log(f"config load error: {e}")
        return json.loads(json.dumps(DEFAULT_CONFIG))


def get_runtime(cfg):
    return {
        "clock_ip": cfg["device"]["clock_ip"],
        "base_url": f"http://{cfg['device']['clock_ip']}",
        "upload_url": f"http://{cfg['device']['clock_ip']}/doUpload?dir=/image/",
        "device": cfg["device"],
        "weather": cfg["weather"],
        "music": cfg["music"],
        "gaming": cfg["gaming"],
        "pages": cfg["pages"],
        "calendars": cfg["calendars"],
        "design": cfg.get("design", {}),
        "claude": cfg.get("claude", {}),
        "claude_usage": cfg.get("claude_usage", {}),
        "maintenance": cfg.get("maintenance", {}),
        "deals": cfg.get("deals", {}),
        "mic_overlay": cfg.get("mic_overlay", {}),
        "notify": cfg.get("notify", {}),
        "latitude": cfg["weather"]["latitude"],
        "longitude": cfg["weather"]["longitude"],
        "location_label": cfg["weather"]["location_label"],
    }


_FONT_CACHE = {}


def _font(size, bold=False):
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    names = (("arialbd.ttf", "segoeuib.ttf", "calibrib.ttf", "LiberationSans-Bold.ttf", "DejaVuSans-Bold.ttf")
             if bold else ("arial.ttf", "segoeui.ttf", "calibri.ttf", "LiberationSans-Regular.ttf", "DejaVuSans.ttf"))
    font = None
    for name in names:
        try:
            font = ImageFont.truetype(name, size)
            break
        except Exception:
            pass
    if font is None:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def wrap_lines(text, width=18, max_lines=3):
    if not text:
        return []
    return textwrap.wrap(tr(str(text)), width=width)[:max_lines]


def widget_only(rt):
    """Modus 'nur Desktop-Widget': alles laeuft wie sonst (Wetter, Musik, Angebote ...), nur die Uhr wird nie angesprochen."""
    return bool((rt.get("device") or {}).get("widget_only"))


def is_clock_reachable(rt):
    if widget_only(rt):
        return True                 # Rotation laeuft weiter und liefert die Daten fuers Widget
    try:
        with socket.create_connection((rt["clock_ip"], 80), timeout=REACHABILITY_TIMEOUT):
            return True
    except OSError:
        return False


def sun_times_for(lat, lon, day=None):
    """Sonnenauf- und -untergang (lokale Zeit) nach der NOAA-Naeherung, ohne Internet.
    Genauigkeit etwa +-2 min. Rueckgabe (aufgang, untergang) als datetime oder (None, None) bei Polartag/-nacht."""
    day = day or datetime.now().date()
    n = day.timetuple().tm_yday
    gamma = 2 * math.pi / 365 * (n - 1)
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma)
                       - 0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma))
    decl = (0.006918 - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma) - 0.006758 * math.cos(2 * gamma)
            + 0.000907 * math.sin(2 * gamma) - 0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma))
    lat_r = math.radians(lat)
    cos_ha = (math.cos(math.radians(90.833)) / (math.cos(lat_r) * math.cos(decl))) - math.tan(lat_r) * math.tan(decl)
    if not -1 <= cos_ha <= 1:
        return None, None
    ha = math.degrees(math.acos(cos_ha))
    base = datetime(day.year, day.month, day.day)
    # Zeitzonen-Versatz fuer genau diesen Tag (Sommer-/Winterzeit)
    offset = (datetime(day.year, day.month, day.day, 12).astimezone().utcoffset() or timedelta(0)).total_seconds() / 60
    rise = base + timedelta(minutes=720 - 4 * (lon + ha) - eqtime + offset)
    sset = base + timedelta(minutes=720 - 4 * (lon - ha) - eqtime + offset)
    return rise, sset


def night_factor(rt, now=None):
    """0.0 = voller Tag, 1.0 = volle Nacht, dazwischen Daemmerung (weicher Uebergang)."""
    d = rt["device"]
    now = now or datetime.now()
    if d.get("brightness_mode", "hours") == "sun":
        rise, sset = sun_times_for(rt["latitude"], rt["longitude"], now.date())
        if rise and sset:
            night_start = sset + timedelta(minutes=int(d.get("sun_evening_offset_minutes", 30)))
            night_end = rise + timedelta(minutes=int(d.get("sun_morning_offset_minutes", 0)))
            fade = max(0, int(d.get("twilight_minutes", 40))) * 60
            if now >= night_start or now < night_end:
                return 1.0
            to_night = (night_start - now).total_seconds()      # Abend: Uebergang endet bei night_start
            if fade and to_night < fade:
                return 1.0 - to_night / fade
            since_end = (now - night_end).total_seconds()        # Morgen: Uebergang beginnt bei night_end
            if fade and since_end < fade:
                return 1.0 - since_end / fade
            return 0.0
    hour = now.hour
    return 1.0 if (hour >= d["night_start_hour"] or hour < d["night_end_hour"]) else 0.0


def current_brightness(rt):
    d = rt["device"]
    if _AWAY["active"]:
        return int(d.get("away_brightness", 10))
    f = night_factor(rt)
    return int(round(d["day_brightness"] + (d["night_brightness"] - d["day_brightness"]) * f))


_BRIGHTNESS_SENT = {"value": None, "at": 0.0}


def apply_brightness(rt, force=False):
    """Setzt die Helligkeit; unveraenderte Werte werden hoechstens alle 5 min erneut gesendet."""
    if widget_only(rt):
        return True
    value = current_brightness(rt)
    now = time.time()
    if not force and value == _BRIGHTNESS_SENT["value"] and now - _BRIGHTNESS_SENT["at"] < 300:
        return True
    if not force and now - _BRIGHTNESS_SENT.get("fail_at", 0) < 60:
        return False  # Uhr gerade nicht erreichbar - nicht jede Sekunde neu versuchen
    try:
        requests.get(f"{rt['base_url']}/set?brt={value}", timeout=3)
        _BRIGHTNESS_SENT.update(value=value, at=now, fail_at=0)
        return True
    except Exception:
        _BRIGHTNESS_SENT["fail_at"] = now
        return False


def hex_to_rgb(value, fallback):
    try:
        value = value.strip().lstrip("#")
        if len(value) == 6:
            return tuple(int(value[i:i+2], 16) for i in (0, 2, 4))
    except Exception:
        pass
    return fallback


def get_accents(rt):
    w = rt["weather"]
    return {
        "sunny": hex_to_rgb(w.get("accent_sunny", "#ffc84a"), (255, 200, 60)),
        "cloudy": hex_to_rgb(w.get("accent_cloudy", "#bec3cd"), (190, 195, 205)),
        "rain": hex_to_rgb(w.get("accent_rain", "#5a96e6"), (90, 150, 230)),
        "snow": hex_to_rgb(w.get("accent_snow", "#e1ebf5"), (225, 235, 245)),
        "fog": hex_to_rgb(w.get("accent_fog", "#9696a0"), (150, 150, 160)),
        "thunder": hex_to_rgb(w.get("accent_thunder", "#ffdc3c"), (255, 220, 60)),
    }


def icon_type_for_code(code, is_day=True):
    if code in (0, 1):
        return "sunny" if is_day else "clear_night"
    if code == 2:
        return "partly" if is_day else "partly_night"
    if code == 3: return "cloudy"
    if code in (45, 48): return "fog"
    if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82): return "rain"
    if code in (71, 73, 75, 77, 85, 86): return "snow"
    if code in (95, 96, 99): return "thunder"
    return "cloudy"


def accent_for(rt, icon_type):
    acc = get_accents(rt)
    alias = {"partly": "sunny", "partly_night": "cloudy", "clear_night": "cloudy"}
    return acc.get(icon_type) or acc.get(alias.get(icon_type, "cloudy"), (200, 200, 205))


def draw_sun(draw, cx, cy, r=22):
    turn = anim_phase() * 36 if _anim_on() else 0   # Strahlen drehen sich genau einen Strahl weiter -> nahtlose Schleife
    for i in range(10):
        a = i * 36 + turn
        x1 = cx + (r + 7) * math.cos(math.radians(a))
        y1 = cy + (r + 7) * math.sin(math.radians(a))
        x2 = cx + (r + 17) * math.cos(math.radians(a))
        y2 = cy + (r + 17) * math.sin(math.radians(a))
        draw.line((x1, y1, x2, y2), fill=(255, 210, 70), width=4)
    draw.ellipse((cx-r, cy-r, cx+r, cy+r), fill=(255, 210, 70))


def draw_moon(draw, cx, cy, r=24):
    draw.ellipse((cx-r, cy-r, cx+r, cy+r), fill=(235, 228, 190))
    off = int(r * 0.55)
    draw.ellipse((cx-r+off, cy-r-off//2, cx+r+off, cy+r-off//2), fill=BG_COLOR)
    if _anim_on():  # funkelnde Sterne neben der Sichel
        for i, (sx, sy) in enumerate(((cx + r + 10, cy - r + 4), (cx + r + 2, cy + 6), (cx + r + 16, cy + r - 8))):
            b = int(110 + 120 * (0.5 + 0.5 * math.sin(2 * math.pi * (anim_phase() + i / 3))))
            draw.line((sx - 3, sy, sx + 3, sy), fill=(b, b, b - 20), width=1)
            draw.line((sx, sy - 3, sx, sy + 3), fill=(b, b, b - 20), width=1)


def draw_cloud(draw, cx, cy, color=(210, 213, 220)):
    if _anim_on():
        cx += round(2.5 * math.sin(2 * math.pi * anim_phase()))  # Wolke schwebt sanft hin und her
    r1, r2, r3 = 18, 25, 15
    draw.ellipse((cx-r2-11, cy-r1//2, cx-11, cy+r1), fill=color)
    draw.ellipse((cx-r2+14, cy-r2, cx+r2+14, cy+r2), fill=color)
    draw.ellipse((cx+22, cy-r3//2, cx+22+r3*2, cy+r3), fill=color)
    draw.rectangle((cx-r2, cy, cx+r2+22, cy+r2), fill=color)


def draw_partly(draw, cx, cy):
    draw_sun(draw, cx - 16, cy - 16, r=18)
    draw_cloud(draw, cx - 6, cy + 6)


def draw_partly_night(draw, cx, cy):
    draw_moon(draw, cx - 14, cy - 18, r=20)
    draw_cloud(draw, cx - 6, cy + 6, color=(170, 175, 190))


def draw_rain(draw, cx, cy):
    if _anim_on():
        # Tropfen fallen: zwei versetzte Reihen, nach einer Schleife wieder am Anfang
        for j, dx in enumerate((-27, -7, 14, 36)):
            for row in (0, 1):
                t = (anim_phase() + row * 0.5 + j * 0.25) % 1.0
                y0 = cy + 8 + t * 34
                draw.line((cx + dx + 2 - t * 8, y0, cx + dx - 3 - t * 8, y0 + 13), fill=(90, 150, 230), width=4)
        draw_cloud(draw, cx, cy - 18, color=(190, 195, 205))
        return
    draw_cloud(draw, cx, cy - 18, color=(190, 195, 205))
    for dx in (-27, -7, 14, 36):
        draw.line((cx+dx, cy+12, cx+dx-7, cy+36), fill=(90, 150, 230), width=4)


def draw_snow(draw, cx, cy):
    draw_cloud(draw, cx, cy - 18, color=(190, 195, 205))
    for j, dx in enumerate((-27, 0, 27)):
        sx, sy = cx + dx, cy + 26
        if _anim_on():  # Flocken sinken und pendeln leicht
            t = (anim_phase() + j / 3) % 1.0
            sx += 3 * math.sin(2 * math.pi * t)
            sy = cy + 12 + t * 28
        for a in (0, 60, 120):
            x1 = sx + 6 * math.cos(math.radians(a))
            y1 = sy + 6 * math.sin(math.radians(a))
            x2 = sx - 6 * math.cos(math.radians(a))
            y2 = sy - 6 * math.sin(math.radians(a))
            draw.line((x1, y1, x2, y2), fill=(225, 235, 245), width=2)


def draw_fog(draw, cx, cy):
    for i, dy in enumerate((-12, 3, 18, 33)):
        w = 55 - i * 5
        shift = round(6 * math.sin(2 * math.pi * (anim_phase() + i / 4))) if _anim_on() else 0
        draw.line((cx-w+shift, cy+dy, cx+w+shift, cy+dy), fill=(150, 150, 160), width=5)


def draw_thunder(draw, cx, cy):
    draw_cloud(draw, cx, cy - 18, color=(150, 150, 165))
    if _anim_on() and anim_phase() >= 0.25:
        return  # Blitz zuckt kurz auf (ein Viertel der Schleife sichtbar)
    draw.line([(cx, cy+6), (cx-10, cy+26), (cx, cy+22), (cx-7, cy+42)], fill=(255, 220, 60), width=5)

ICON_DRAWERS = {
    "sunny": lambda d, x, y: draw_sun(d, x, y),
    "clear_night": lambda d, x, y: draw_moon(d, x, y),
    "partly": draw_partly,
    "partly_night": draw_partly_night,
    "cloudy": lambda d, x, y: draw_cloud(d, x - 10, y),
    "rain": lambda d, x, y: draw_rain(d, x - 5, y),
    "snow": lambda d, x, y: draw_snow(d, x - 5, y),
    "fog": draw_fog,
    "thunder": lambda d, x, y: draw_thunder(d, x - 5, y),
}


def paste_icon(img, icon_type, cx, cy, size, tight=False):
    """Zeichnet das Icon auf einer 140er-Leinwand und skaliert es sauber (auch fuer Mini-Icons)."""
    canvas = Image.new("RGB", (140, 140), BG_COLOR)
    ICON_DRAWERS.get(icon_type, ICON_DRAWERS["cloudy"])(ImageDraw.Draw(canvas), 70, 70)
    if tight:
        canvas = canvas.crop((18, 18, 122, 122))
    if canvas.size != (size, size):
        canvas = canvas.resize((size, size), Image.LANCZOS)
    img.paste(canvas, (int(cx - size // 2), int(cy - size // 2)))


def _is_night(rt):
    return night_factor(rt) >= 0.5


def _white(rt):
    # Nachts kein reines Weiss - blendet auch bei niedriger Helligkeit.
    if rt["weather"].get("night_dim_text", True) and _is_night(rt):
        return (205, 205, 205)
    return (255, 255, 255)


def _header(draw, title, sub=None, sub_color=(120, 120, 130)):
    draw.text((14, 8), datetime.now().strftime("%H:%M"), font=_font(22, bold=True), fill=(255, 255, 255))
    draw.text((14, 34), datetime.now().strftime("%d.%m.%Y"), font=_font(12), fill=(150, 150, 160))
    draw.text((226, 10), title, font=_font(16), fill=(200, 200, 205), anchor="ra")
    if sub:
        draw.text((226, 34), sub, font=_font(11), fill=sub_color, anchor="ra")


# ---------------------------------------------------------------- Wetterdaten

_WEATHER_CACHE = {"data": None, "fetched_at": 0.0}


def _num(value, default=None):
    return default if value is None else value


def _weather_request(rt, with_model=True):
    w = rt["weather"]
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={rt['latitude']}&longitude={rt['longitude']}"
        "&current=temperature_2m,apparent_temperature,weather_code,relative_humidity_2m,"
        "wind_speed_10m,wind_gusts_10m,is_day,precipitation"
        "&minutely_15=precipitation&forecast_minutely_15=12"
        "&hourly=temperature_2m,weather_code,precipitation_probability,precipitation,is_day"
        "&daily=temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max,"
        "precipitation_sum,uv_index_max,wind_gusts_10m_max,sunrise,sunset"
        "&forecast_days=3&timezone=Europe%2FBerlin"
    )
    model = (w.get("model") or "").strip()
    if with_model and model:
        url += f"&models={model}"
    resp = requests.get(url, timeout=10)
    resp.raise_for_status()
    return resp.json()


def _hhmm(iso):
    try:
        return iso[11:16] if iso else None
    except Exception:
        return None


def _fill_missing(primary, fallback, section, key):
    """Ersetzt None-Werte (z. B. Regenwahrscheinlichkeit, die ICON nicht liefert) durch best_match."""
    try:
        p = primary[section][key]
        f = fallback[section][key]
        if len(p) == len(f):
            primary[section][key] = [a if a is not None else b for a, b in zip(p, f)]
    except Exception:
        pass


def _fetch_weather_raw(rt):
    try:
        data = _weather_request(rt, with_model=True)
    except Exception as e:
        debug_log(f"weather model request failed, retry best_match: {e}")
        data = _weather_request(rt, with_model=False)
    needs_fallback = any(
        v is None for v in data.get("hourly", {}).get("precipitation_probability", [None])
    ) or any(v is None for v in data.get("daily", {}).get("uv_index_max", [None]))
    if needs_fallback and (rt["weather"].get("model") or "").strip():
        try:
            fb = _weather_request(rt, with_model=False)
            for section, key in (("hourly", "precipitation_probability"), ("daily", "precipitation_probability_max"),
                                 ("daily", "uv_index_max"), ("daily", "wind_gusts_10m_max")):
                _fill_missing(data, fb, section, key)
        except Exception as e:
            debug_log(f"weather fallback request failed: {e}")

    current, daily, hourly = data["current"], data["daily"], data["hourly"]
    now_hour = datetime.now().strftime("%Y-%m-%dT%H:00")
    try:
        idx = hourly["time"].index(now_hour)
    except ValueError:
        idx = 0

    def day(i, label):
        return {
            "label": label,
            "date": daily["time"][i],
            "code": daily["weather_code"][i],
            "tmax": round(daily["temperature_2m_max"][i]),
            "tmin": round(daily["temperature_2m_min"][i]),
            "rain_prob": round(_num(daily["precipitation_probability_max"][i], 0)),
            "rain_sum": round(_num(daily["precipitation_sum"][i], 0.0), 1),
            "uv": _num((daily.get("uv_index_max") or [None] * 3)[i]),
            "gust": _num((daily.get("wind_gusts_10m_max") or [None] * 3)[i]),
            "sunrise": _hhmm((daily.get("sunrise") or [None] * 3)[i]),
            "sunset": _hhmm((daily.get("sunset") or [None] * 3)[i]),
        }

    hours = []
    for i, t in enumerate(hourly["time"]):
        hours.append({
            "time": datetime.strptime(t, "%Y-%m-%dT%H:%M"),
            "temp": round(_num(hourly["temperature_2m"][i], 0)),
            "code": hourly["weather_code"][i],
            "prob": _num(hourly["precipitation_probability"][i]),
            "mm": _num(hourly["precipitation"][i], 0.0),
            "is_day": bool(_num(hourly["is_day"][i], 1)),
        })
    minutely = []
    m15 = data.get("minutely_15") or {}
    for t, mm in zip(m15.get("time", []), m15.get("precipitation", [])):
        minutely.append({"time": datetime.strptime(t, "%Y-%m-%dT%H:%M"), "mm": _num(mm, 0.0)})

    return {
        "temp": round(current["temperature_2m"]),
        "feels": round(_num(current.get("apparent_temperature"), current["temperature_2m"])),
        "code": current["weather_code"],
        "is_day": bool(_num(current.get("is_day"), 1)),
        "humidity": round(_num(current.get("relative_humidity_2m"), 0)),
        "wind": round(_num(current.get("wind_speed_10m"), 0)),
        "gust": round(_num(current.get("wind_gusts_10m"), 0)),
        "precip_now": _num(current.get("precipitation"), 0.0),
        "tmax": round(daily["temperature_2m_max"][0]),
        "tmin": round(daily["temperature_2m_min"][0]),
        "rain_prob_now": round(_num(hourly["precipitation_probability"][idx], 0)),
        "hours": hours,
        "minutely": minutely,
        "today": day(0, "Heute"),
        "tomorrow": day(1, "Morgen"),
    }


def fetch_weather(rt, force=False):
    """Holt Wetter hoechstens alle refresh_minutes; bei Fehler wird der letzte Stand weiterverwendet."""
    refresh = max(1, int(rt["weather"].get("refresh_minutes", 10))) * 60
    cached = _WEATHER_CACHE["data"]
    if not force and cached and time.time() - _WEATHER_CACHE["fetched_at"] < refresh:
        return cached
    try:
        data = _fetch_weather_raw(rt)
        data["fetched_at"] = time.time()
        _WEATHER_CACHE.update(data=data, fetched_at=data["fetched_at"])
        return data
    except Exception as e:
        debug_log(f"weather fetch error: {e}")
        if cached:
            return cached
        raise


def _stamp(rt, weather):
    fetched = weather.get("fetched_at") or time.time()
    age_min = (time.time() - fetched) / 60
    text = "Stand " + datetime.fromtimestamp(fetched).strftime("%H:%M")
    stale = age_min > int(rt["weather"].get("stale_minutes", 30))
    return text, ((255, 140, 60) if stale else (110, 110, 120))


def _rain_hint_base(rt, weather):
    """Kurzer, nuetzlicher Regenhinweis: 'Regen ab 14:30', 'Regen bis ca. 16 Uhr', 'Trocken bis 20 Uhr'."""
    thr = float(rt["weather"].get("rain_threshold_mm", 0.1))
    now = datetime.now()
    mins = [m for m in weather.get("minutely", []) if m["time"] >= now.replace(second=0, microsecond=0) - timedelta(minutes=15)]
    hours = [h for h in weather.get("hours", []) if h["time"] >= now.replace(minute=0, second=0, microsecond=0)][:13]

    def wet_hour(h):
        return h["mm"] >= thr or (h["prob"] is not None and h["prob"] >= 60)

    raining = weather.get("precip_now", 0) >= thr or (mins and mins[0]["mm"] >= thr)
    if raining:
        for i in range(1, len(mins) - 1):
            if mins[i]["mm"] < thr and mins[i + 1]["mm"] < thr:
                return f"Regen bis ca. {mins[i]['time'].strftime('%H:%M')}", True
        for h in hours[1:]:
            if not wet_hour(h):
                return f"Regen bis ca. {h['time'].strftime('%H')} Uhr", True
        return "Regen haelt an", True
    for m in mins[1:]:
        if m["mm"] >= thr:
            return f"Regen ab {m['time'].strftime('%H:%M')}", True
    for h in hours[1:]:
        if wet_hour(h):
            return f"Regen ab ca. {h['time'].strftime('%H')} Uhr", True
    if hours:
        return f"Trocken bis {hours[-1]['time'].strftime('%H')} Uhr", False
    return "Kein Regen in Sicht", False


def frost_info(rt, weather, now=None):
    """Glaette-/Frosthinweis: morgens (4-11 Uhr) fuer die Stunden bis 11 Uhr, abends (17-24 Uhr) fuer die Nacht.
    -> Text oder None. Glaette, wenn es um 0 Grad herum nass ist (Regen/Schnee in den letzten 6 h oder im Fenster)."""
    if not (rt.get("weather") or {}).get("frost_hint", True):
        return None
    now = now or datetime.now()
    hours = weather.get("hours") or []
    if 4 <= now.hour < 11:
        end, evening = now.replace(hour=11, minute=0, second=0, microsecond=0), False
    elif now.hour >= 17:
        end, evening = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0), True
    else:
        return None
    win = [h for h in hours if now - timedelta(hours=1) <= h["time"] <= end]
    temps = [h["temp"] for h in win] + ([weather.get("temp")] if not evening else [])
    temps = [t for t in temps if t is not None]
    if not temps or min(temps) > 0:
        return None
    tmin = min(temps)
    thr = float(rt["weather"].get("rain_threshold_mm", 0.1))
    wet = any((h.get("mm") or 0) >= thr for h in hours if now - timedelta(hours=6) <= h["time"] <= end)
    if evening:
        return f"Nachtfrost bis {tmin}°" + (" · Glättegefahr" if wet else "")
    return "Glättegefahr – vorsichtig fahren" if wet else f"Frost {tmin}° – Scheiben kratzen"


def storm_info(weather, now=None):
    """Gewitterrisiko in den naechsten 6 h (Wettercode 95-99 im Modell). -> Text oder None."""
    now = now or datetime.now()
    if (weather.get("code") or 0) >= 95:
        return "Gewitter in der Nähe"
    for h in weather.get("hours") or []:
        if now <= h["time"] <= now + timedelta(hours=6) and (h.get("code") or 0) >= 95:
            return "Gewitterrisiko ab %s Uhr" % h["time"].strftime("%H")
    return None


def rain_hint(rt, weather):
    """Regenhinweis; ist es trocken und frostig, steht dort stattdessen der Glaette-/Frosthinweis."""
    text, wet = _rain_hint_base(rt, weather)
    if not wet:
        try:
            fr = frost_info(rt, weather)
            if fr:
                return fr, True
        except Exception as e:
            debug_log(f"frost hint error: {e}")
    return text, wet


def _fit_parts(draw, parts, font, max_width):
    """Nimmt nur so viele Infos auf, wie in eine Zeile passen."""
    out = []
    for p in map(tr, parts):
        candidate = " · ".join(out + [p])
        if draw.textlength(candidate, font=font) <= max_width:
            out.append(p)
    return " · ".join(out)


# ---------------------------------------------------------------- Wetterseiten

def build_weather_now_image(rt, weather):
    w = rt["weather"]
    white = _white(rt)
    itype = icon_type_for_code(weather["code"], weather.get("is_day", True))
    accent = accent_for(rt, itype)
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    paste_icon(img, itype, 180, 92, 112)
    stamp, stamp_color = _stamp(rt, weather)
    _header(draw, "Jetzt", stamp, stamp_color)
    temp_text = f"{weather['temp']}°"
    size = 66
    while size > 40 and draw.textlength(temp_text, font=_font(size, bold=True)) > 110:
        size -= 4
    draw.text((12, 50 + (66 - size) // 2), temp_text, font=_font(size, bold=True), fill=white)
    draw.text((14, 124), WEATHER_CODES.get(weather["code"], "Unbekannt"), font=_font(17, bold=True), fill=accent)

    # Zeile 2: Min/Max immer, Zusatzinfos nur wenn sie etwas bedeuten
    parts = []
    if w.get("show_min_max", True):
        parts.append(f"{weather['tmin']}° / {weather['tmax']}°")
    st = station_data(rt)                             # lokale Wetterstation: nur ergaenzen, nichts ersetzen
    if st and st.get("innen_temp") is not None:
        parts.append(("innen %.1f°" % float(st["innen_temp"])).replace(".", ","))
    if abs(weather.get("feels", weather["temp"]) - weather["temp"]) >= int(w.get("feels_like_min_diff", 3)):
        parts.append(f"gefühlt {weather['feels']}°")
    if w.get("show_wind", True) and weather.get("gust", 0) >= int(w.get("gust_warn_kmh", 40)):
        parts.append(f"Böen {weather['gust']} km/h")
    if w.get("show_humidity", False):
        parts.append(f"{weather['humidity']}% rF")
    f14 = _font(14)
    draw.text((14, 147), _fit_parts(draw, parts, f14, 212), font=f14, fill=(175, 175, 185))

    # Zeile 3: Regenhinweis
    if w.get("show_rain", True):
        hint, wet = rain_hint(rt, weather)
        draw.text((14, 167), hint, font=_font(15, bold=True), fill=accent_for(rt, "rain") if wet else (140, 205, 150))

    # Stundenleiste (oder Claude-Kommentar, wenn so eingestellt)
    draw.line((14, 185, 226, 185), fill=(45, 45, 55), width=1)
    comment = claude_comment_text(rt) if (rt.get("claude") or {}).get("placement") == "weather_now" else None
    if comment:
        f13 = _font(13, bold=True)
        lines = _wrap_px(draw, comment, f13, 212, 3)
        y = 192 + (3 - len(lines)) * 8
        for line in lines:
            draw.text((14, y), line, font=f13, fill=(225, 205, 160))
            y += 16
        img.info["weather_page"] = True
        return img
    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    n = max(3, min(6, int(w.get("hourly_strip_hours", 5))))
    upcoming = [h for h in weather.get("hours", []) if h["time"] > now][:n]
    if upcoming:
        col = 212 / len(upcoming)
        for i, h in enumerate(upcoming):
            cx = 14 + col * i + col / 2
            wet = h["mm"] >= float(w.get("rain_threshold_mm", 0.1)) or (h["prob"] or 0) >= 50
            paste_icon(img, icon_type_for_code(h["code"], h["is_day"]), cx, 207, 22, tight=True)
            draw.text((cx, 187), h["time"].strftime("%H"), font=_font(12), fill=(130, 130, 140), anchor="ma")
            draw.text((cx, 219), f"{h['temp']}°", font=_font(13, bold=True),
                      fill=accent_for(rt, "rain") if wet else white, anchor="ma")
    img.info["weather_page"] = True
    return img


def _day_hours(weather, day):
    if day.get("label") == "Heute":
        now = datetime.now().replace(minute=0, second=0, microsecond=0)
        return [h for h in weather.get("hours", []) if h["time"] >= now][:12]
    date = day.get("date")
    return [h for h in weather.get("hours", []) if h["time"].strftime("%Y-%m-%d") == date and 6 <= h["time"].hour <= 21]


def draw_sun_times(draw, x, y, sunrise, sunset):
    """Kleine Sonnenauf-/-untergangszeile: Pfeil hoch + Zeit, Pfeil runter + Zeit."""
    gold, dim = (235, 185, 80), (190, 150, 90)
    f = _font(12)

    def arrow(ax, up, color):
        if up:
            draw.polygon([(ax, y + 9), (ax + 8, y + 9), (ax + 4, y + 3)], fill=color)
        else:
            draw.polygon([(ax, y + 3), (ax + 8, y + 3), (ax + 4, y + 9)], fill=color)
        draw.line((ax - 1, y + 11, ax + 9, y + 11), fill=color, width=1)

    arrow(x, True, gold)
    draw.text((x + 11, y), sunrise, font=f, fill=gold)
    x2 = x + 11 + int(draw.textlength(sunrise, font=f)) + 8
    arrow(x2, False, dim)
    draw.text((x2 + 11, y), sunset, font=f, fill=dim)


def build_weather_day_image(rt, day, weather=None):
    w = rt["weather"]
    white = _white(rt)
    itype = icon_type_for_code(day["code"], True)
    accent = accent_for(rt, itype)
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    paste_icon(img, itype, 66, 94, 112)
    stamp, stamp_color = (_stamp(rt, weather) if weather else (None, None))
    _header(draw, day["label"], stamp, stamp_color)
    draw.text((132, 54), f"{day['tmax']}°", font=_font(44, bold=True), fill=white)
    draw.text((134, 102), f"min {day['tmin']}°", font=_font(16), fill=(160, 160, 170))
    if w.get("sun_times", True) and day.get("sunrise") and day.get("sunset"):
        draw_sun_times(draw, 134, 121, day["sunrise"], day["sunset"])
    draw.text((14, 132), WEATHER_CODES.get(day["code"], "Unbekannt"), font=_font(17, bold=True), fill=accent)

    parts = [f"Regen {day['rain_prob']}%"]
    if day["rain_sum"] >= 0.1:
        parts.append(f"{day['rain_sum']:g} mm")
    if day.get("uv") is not None and day["uv"] >= float(w.get("uv_warn_index", 5)):
        parts.append(f"UV {round(day['uv'])}")
    if w.get("show_wind", True) and day.get("gust") is not None and day["gust"] >= int(w.get("gust_warn_kmh", 40)):
        parts.append(f"Böen {round(day['gust'])}")
    f14 = _font(14)
    draw.text((14, 155), _fit_parts(draw, parts, f14, 212), font=f14, fill=(175, 175, 185))

    # Mini-Diagramm Regenrisiko pro Stunde
    hours = _day_hours(weather or {}, day)
    base, top = 213, 176
    draw.line((14, base, 226, base), fill=(55, 55, 65), width=1)
    if hours:
        rain_col = accent_for(rt, "rain")
        dim_col = tuple(int(c * 0.45) for c in rain_col)
        thr = float(w.get("rain_threshold_mm", 0.1))
        bw = 212 / len(hours)
        for i, h in enumerate(hours):
            prob = h["prob"] if h["prob"] is not None else min(100, h["mm"] * 50)
            x0 = 14 + i * bw + 1
            x1 = 14 + (i + 1) * bw - 2
            hgt = max(1, (base - top) * prob / 100)
            draw.rectangle((x0, base - hgt, x1, base - 1), fill=rain_col if h["mm"] >= thr else dim_col)
        f11 = _font(11)
        for i in sorted({0, len(hours) // 2, len(hours) - 1}):
            cx = 14 + i * bw + bw / 2
            draw.text((cx, 216), hours[i]["time"].strftime("%H"), font=f11, fill=(120, 120, 130), anchor="ma")
    img.info["weather_page"] = True
    return img


# ---------------------------------------------------------------- DWD-Unwetterwarnungen & Pollenflug

SEVERITY_RANK = {"minor": 1, "moderate": 2, "severe": 3, "extreme": 4}
SEVERITY_STYLE = {
    # Farben wie beim DWD: gelb, orange, rot, violett
    1: {"color": (255, 205, 40), "text": (20, 20, 20), "label": "WETTERWARNUNG"},
    2: {"color": (255, 130, 20), "text": (20, 20, 20), "label": "MARKANTES WETTER"},
    3: {"color": (220, 35, 35), "text": (255, 255, 255), "label": "UNWETTER"},
    4: {"color": (150, 30, 170), "text": (255, 255, 255), "label": "EXTREMES UNWETTER"},
}
_ALERTS_CACHE = {"data": None, "fetched_at": 0.0}
_POLLEN_CACHE = {"data": None, "fetched_at": 0.0}
WEEKDAYS_DE = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]


def _parse_iso(value):
    """ISO-Zeit (mit Zeitzone) -> lokale naive datetime."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone().replace(tzinfo=None)
        return dt
    except Exception:
        return None


def _write_json_cache(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass


def _read_json_cache(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def fetch_weather_alerts(rt, force=False):
    """Amtliche DWD-Warnungen fuer die Koordinaten (ueber Bright Sky, kostenlos, ohne Key).
    Rueckgabe: Liste aktiver Warnungen ab der eingestellten Mindeststufe, schwerste zuerst."""
    w = rt["weather"]
    if not w.get("alerts_enabled", True):
        return []
    refresh = max(2, int(w.get("alerts_refresh_minutes", 10))) * 60
    raw = _ALERTS_CACHE["data"]
    if force or raw is None or time.time() - _ALERTS_CACHE["fetched_at"] >= refresh:
        try:
            resp = requests.get("https://api.brightsky.dev/alerts",
                                params={"lat": rt["latitude"], "lon": rt["longitude"]}, timeout=10)
            resp.raise_for_status()
            raw = resp.json().get("alerts", []) or []
            _ALERTS_CACHE.update(data=raw, fetched_at=time.time())
            _write_json_cache(WARNINGS_CACHE_FILE, {"fetched_at": time.time(), "alerts": raw})
        except Exception as e:
            debug_log(f"alerts fetch error: {e}")
            _ALERTS_CACHE["fetched_at"] = time.time() - refresh + 120  # in 2 min erneut versuchen
            if raw is None:
                cached = _read_json_cache(WARNINGS_CACHE_FILE) or {}
                raw = cached.get("alerts", [])
    min_rank = SEVERITY_RANK.get(str(w.get("alerts_min_severity", "moderate")).lower(), 2)
    now = datetime.now()
    out = []
    first, second = ("_en", "_de") if i18n and i18n.LANG == "en" else ("_de", "_en")   # DWD liefert beide Sprachen
    for a in raw or []:
        rank = SEVERITY_RANK.get(str(a.get("severity", "")).lower(), 0)
        if rank < min_rank:
            continue
        if str(a.get("status", "actual")).lower() not in ("actual", ""):
            continue
        expires = _parse_iso(a.get("expires"))
        if expires and expires < now:
            continue
        out.append({
            "rank": rank,
            "event": (a.get("event" + first) or a.get("event" + second) or "Warnung").strip(),
            "headline": (a.get("headline" + first) or a.get("headline" + second) or "").strip(),
            "description": (a.get("description" + first) or a.get("description" + second) or "").strip(),
            "onset": _parse_iso(a.get("onset") or a.get("effective")),
            "expires": expires,
        })
    out.sort(key=lambda x: (-x["rank"], x["onset"] or now))
    return out[: max(1, int(w.get("alerts_max_pages", 3)))]


def _fmt_when(dt, now):
    if dt is None:
        return ""
    if dt.date() == now.date():
        return dt.strftime("%H:%M")
    if dt.date() == (now + timedelta(days=1)).date():
        return "morgen " + dt.strftime("%H:%M")
    return f"{WEEKDAYS_DE[dt.weekday()]} {dt.strftime('%H:%M')}"


def _wrap_px(draw, text, font, max_width, max_lines):
    """Wortumbruch nach echter Pixelbreite."""
    words, lines, cur = tr(str(text)).split(), [], ""
    for word in words:
        cand = (cur + " " + word).strip()
        if draw.textlength(cand, font=font) <= max_width:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = word
        if len(lines) >= max_lines:
            break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if len(lines) == max_lines and " ".join(lines) != " ".join(words):
        last = lines[-1]
        while last and draw.textlength(last + "…", font=font) > max_width:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"
    return lines


def build_alert_image(rt, alert, index=1, total=1):
    style = SEVERITY_STYLE.get(alert["rank"], SEVERITY_STYLE[2])
    col = style["color"]
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    # Kopfband mit Warndreieck
    draw.rectangle((0, 0, 240, 46), fill=col)
    tri = [(14, 36), (38, 36), (26, 12)]
    draw.polygon(tri, outline=style["text"], width=3)
    draw.line((26, 20, 26, 28), fill=style["text"], width=3)
    draw.ellipse((24, 31, 28, 34), fill=style["text"])
    draw.text((132, 23), style["label"], font=_fit_font(draw, style["label"], 176, 20, 12), fill=style["text"], anchor="mm")

    # Ereignis gross
    event = alert["event"].upper()
    ev_font = _fit_font(draw, event, 212, 30, 16)
    ev_lines = [event] if draw.textlength(event, font=ev_font) <= 212 else _wrap_px(draw, event, _font(18, True), 212, 2)
    y = 58
    for line in ev_lines:
        f = ev_font if len(ev_lines) == 1 else _font(18, True)
        draw.text((14, y), line, font=f, fill=col)
        y += (f.size if hasattr(f, "size") else 20) + 4

    # Zeitraum
    now = datetime.now()
    onset, expires = alert.get("onset"), alert.get("expires")
    if onset and onset > now:
        when = f"ab {_fmt_when(onset, now)}"
        if expires and expires.date() == onset.date():
            when += f" bis {expires.strftime('%H:%M')}"
        elif expires:
            when += f" bis {_fmt_when(expires, now)}"
    elif expires:
        when = f"bis {_fmt_when(expires, now)}"
    else:
        when = "aktiv"
    draw.text((14, y + 2), when, font=_fit_font(draw, when, 212, 17, 11), fill=_white(rt))
    y += 28
    draw.line((14, y, 226, y), fill=(55, 55, 65), width=1)
    y += 8

    # Beschreibung (DWD-Text, gekuerzt)
    text = alert.get("description") or alert.get("headline") or ""
    f13 = _font(13)
    for line in _wrap_px(draw, text, f13, 212, max(1, (212 - y) // 16)):
        draw.text((14, y), line, font=f13, fill=(185, 185, 195))
        y += 16

    draw.text((14, 226), "DWD", font=_font(11, bold=True), fill=(110, 110, 120), anchor="ls")
    draw.text((120, 226), datetime.now().strftime("%H:%M"), font=_font(11), fill=(110, 110, 120), anchor="ms")
    if total > 1:
        draw.text((226, 226), f"{index}/{total}", font=_font(11, bold=True), fill=col, anchor="rs")
    return _skip_theme(img)


def show_weather_alerts(rt):
    """Zeigt aktive Warnungen nacheinander. True = abgebrochen (Musik/Gaming/Abwesend)."""
    alerts = fetch_weather_alerts(rt)
    for i, alert in enumerate(alerts, 1):
        if upload_image(rt, build_alert_image(rt, alert, i, len(alerts)), "weather_alert.jpg"):
            if sleep_interruptible(int(rt["weather"].get("alert_seconds", 15))):
                return True
    return False


# DWD-Pollenflug-Gefahrenindex (opendata.dwd.de, taeglich ca. 11 Uhr aktualisiert)
POLLEN_NAMES = {"Hasel": "Hasel", "Erle": "Erle", "Esche": "Esche", "Birke": "Birke", "Graeser": "Gräser",
                "Roggen": "Roggen", "Beifuss": "Beifuß", "Ambrosia": "Ambrosia"}
POLLEN_LEVELS = {"0": 0.0, "0-1": 0.5, "1": 1.0, "1-2": 1.5, "2": 2.0, "2-3": 2.5, "3": 3.0}
POLLEN_TEXT = {0.0: "keine", 0.5: "gering", 1.0: "gering", 1.5: "mittel", 2.0: "mittel", 2.5: "hoch", 3.0: "hoch"}
POLLEN_REGIONS = {
    91: "Nordhessen und hess. Mittelgebirge",
    92: "Rhein-Main",
}


def _pollen_color(level):
    if level >= 2.5:
        return (230, 50, 45)
    if level >= 1.5:
        return (255, 140, 30)
    if level >= 0.5:
        return (240, 205, 60)
    return (90, 180, 110)


POLLEN_REGION_ORTE = {          # je DWD-Teilregion typische Orte (Breite, Laenge) fuer "automatisch nach Ort"
    11: [(54.5, 9.0), (53.9, 9.1)], 12: [(53.55, 10.0), (54.3, 10.1)], 20: [(53.8, 12.2), (54.1, 13.4)],
    31: [(53.1, 8.2), (52.3, 7.9)], 32: [(52.4, 9.9), (52.9, 10.5)], 41: [(51.5, 7.0), (51.0, 6.9), (51.95, 7.6)],
    42: [(52.0, 8.6)], 43: [(50.9, 8.0), (51.3, 8.3)], 50: [(52.5, 13.4), (52.4, 13.0), (51.8, 14.3)],
    61: [(52.1, 11.6), (51.5, 11.95)], 62: [(51.8, 10.8)], 71: [(51.0, 11.0), (51.3, 10.5)], 72: [(50.6, 10.7), (50.5, 11.4)],
    81: [(51.3, 12.4), (51.05, 13.74), (51.2, 14.4)], 82: [(50.6, 13.0), (50.45, 12.2)],
    91: [(51.3, 9.5), (50.6, 9.7), (50.6, 8.7)], 92: [(50.1, 8.7), (49.9, 8.65)], 101: [(50.0, 8.2), (49.75, 6.65), (49.3, 8.2)],
    102: [(50.45, 7.8), (50.2, 6.8), (49.7, 7.4)], 103: [(49.25, 7.0)], 111: [(49.45, 8.6), (49.0, 8.4), (48.0, 7.8)],
    112: [(48.8, 9.2), (49.15, 9.8), (47.9, 9.6)], 113: [(48.35, 8.25), (48.4, 9.3), (49.5, 9.0)],
    121: [(48.15, 11.6), (47.7, 10.3), (49.0, 13.2)], 122: [(49.0, 12.1), (48.75, 11.4), (48.4, 10.9)],
    123: [(49.45, 11.1), (49.95, 11.6), (49.6, 12.3)], 124: [(49.8, 9.95), (50.0, 10.25)],
}


def pollen_region_id(rt):
    """Eingestellte DWD-Teilregion, bei 0 die mit dem naechstgelegenen Bezugsort.
    schlank: grobe Naeherung - an Regionsgrenzen kann die Nachbarregion gewaehlt werden, dann im Studio fest einstellen."""
    pid = int(rt["weather"].get("pollen_partregion_id", 0) or 0)
    if pid:
        return pid
    lat, lon = float(rt["latitude"]), float(rt["longitude"])
    k = math.cos(math.radians(lat))
    return min(POLLEN_REGION_ORTE, key=lambda r: min((a - lat) ** 2 + ((b - lon) * k) ** 2 for a, b in POLLEN_REGION_ORTE[r]))


def fetch_pollen(rt, force=False):
    """Liefert {'region':..., 'today': {typ: stufe}, 'tomorrow': {...}} oder None."""
    w = rt["weather"]
    if not w.get("pollen_enabled", True):
        return None
    refresh = max(15, int(w.get("pollen_refresh_minutes", 60))) * 60
    raw = _POLLEN_CACHE["data"]
    if force or raw is None or time.time() - _POLLEN_CACHE["fetched_at"] >= refresh:
        try:
            resp = requests.get("https://opendata.dwd.de/climate_environment/health/alerts/s31fg.json", timeout=15)
            resp.raise_for_status()
            raw = resp.json()
            _POLLEN_CACHE.update(data=raw, fetched_at=time.time())
            _write_json_cache(POLLEN_CACHE_FILE, raw)
        except Exception as e:
            debug_log(f"pollen fetch error: {e}")
            _POLLEN_CACHE["fetched_at"] = time.time() - refresh + 600
            if raw is None:
                raw = _read_json_cache(POLLEN_CACHE_FILE)
    if not raw:
        return None
    pid = pollen_region_id(rt)
    entry = None
    for c in raw.get("content", []):
        if int(c.get("partregion_id", -1)) == pid or (pid == int(c.get("region_id", -2)) and int(c.get("partregion_id", -1)) == -1):
            entry = c
            break
    if not entry:
        debug_log(f"pollen: Region {pid} nicht gefunden")
        return None
    wanted = set(w.get("pollen_types") or POLLEN_NAMES.keys())
    out = {"region": entry.get("partregion_name") or entry.get("region_name") or "", "today": {}, "tomorrow": {}}
    for typ, vals in (entry.get("Pollen") or {}).items():
        if typ not in wanted:
            continue
        out["today"][typ] = POLLEN_LEVELS.get(str(vals.get("today", "0")), 0.0)
        out["tomorrow"][typ] = POLLEN_LEVELS.get(str(vals.get("tomorrow", "0")), 0.0)
    return out


def build_pollen_image(rt, pollen, which="today"):
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    _header(draw, "Pollen", "Heute" if which == "today" else "Morgen")
    levels = sorted(((v, k) for k, v in pollen[which].items() if v > 0), reverse=True)
    if not levels:
        draw.text((120, 120), "Keine Belastung", font=_font(20, bold=True), fill=(90, 180, 110), anchor="mm")
        return _skip_theme(img)
    rows = levels[:6]
    step = min(28, 160 // len(rows))
    y = 60
    for level, typ in rows:
        col = _pollen_color(level)
        draw.text((14, y + 8), POLLEN_NAMES.get(typ, typ), font=_font(16, bold=True), fill=_white(rt), anchor="lm")
        # drei Segmente fuer Stufe 1..3, halbe Stufen als halbes Segment
        for seg in range(3):
            x0 = 96 + seg * 26
            draw.rounded_rectangle((x0, y + 3, x0 + 22, y + 13), radius=3, fill=(40, 40, 48))
            fill = max(0.0, min(1.0, level - seg))
            if fill > 0:
                draw.rounded_rectangle((x0, y + 3, x0 + max(6, int(22 * fill)), y + 13), radius=3, fill=col)
        draw.text((226, y + 8), POLLEN_TEXT.get(level, ""), font=_font(13), fill=col, anchor="rm")
        y += step
    region = pollen.get("region", "")
    if region:
        draw.text((120, 226), region[:34], font=_font(11), fill=(110, 110, 120), anchor="ms")
    return _skip_theme(img)


def pollen_page_data(rt):
    """(daten, 'today'|'tomorrow') wenn die Seite gezeigt werden soll, sonst (None, None)."""
    pollen = fetch_pollen(rt)
    if not pollen:
        return None, None
    w = rt["weather"]
    which = "tomorrow" if datetime.now().hour >= int(w.get("tomorrow_from_hour", 17)) else "today"
    threshold = float(w.get("pollen_min_level", 1.0))
    if max(pollen[which].values() or [0]) < threshold:
        return None, None
    return pollen, which


def show_pollen(rt):
    pollen, which = pollen_page_data(rt)
    if not pollen:
        return False
    if upload_image(rt, build_pollen_image(rt, pollen, which), "pollen.jpg"):
        if sleep_interruptible(int(rt["weather"].get("pollen_seconds", 12))):
            return True
    return False


def load_appointments():
    if not os.path.exists(APPOINTMENTS_FILE):
        return []
    try:
        with open(APPOINTMENTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def get_next_appointment():
    now = datetime.now()
    entries = []
    for item in load_appointments():
        try:
            start = datetime.strptime(item["start"], "%Y-%m-%d %H:%M")
            if start >= now:
                entries.append({"title": item.get("title", "Termin"), "start": start, "location": item.get("location", "")})
        except Exception:
            continue
    entries.sort(key=lambda x: x["start"])
    return entries[0] if entries else None


def format_relative_day(dt):
    diff = (dt.date() - datetime.now().date()).days
    if diff == 0: return "Heute"
    if diff == 1: return "Morgen"
    return dt.strftime("%a %d.%m.")


def build_appointment_image(rt, appointment):
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    accent = (120, 220, 140)
    _header(draw, "Termin")
    if not appointment:
        draw.text((120, 92), "Kein", font=_font(28), fill=(255, 255, 255), anchor="ma")
        draw.text((120, 122), "naechster Termin", font=_font(24), fill=(255, 255, 255), anchor="ma")
        return img
    start = appointment["start"]
    draw.text((18, 60), format_relative_day(start), font=_font(18), fill=accent)
    draw.text((18, 86), start.strftime("%H:%M Uhr"), font=_font(30), fill=(255, 255, 255))
    draw.line((14, 124, 226, 124), fill=(60, 60, 70), width=1)
    y = 138
    for line in wrap_lines(appointment["title"], width=18, max_lines=3):
        draw.text((18, y), line, font=_font(18), fill=(255, 255, 255))
        y += 22
    if rt["calendars"].get("show_location", True) and appointment.get("location"):
        draw.text((18, 214), appointment["location"][:28], font=_font(12), fill=(170, 170, 180))
    return img


async def _read_thumbnail_bytes(props):
    try:
        thumb = getattr(props, "thumbnail", None)
        if not thumb:
            return None
        from winrt.windows.storage.streams import Buffer, InputStreamOptions, DataReader
        stream = await thumb.open_read_async()
        size = getattr(stream, "size", 0) or 0
        buf = Buffer(int(size) if size and int(size) > 0 else 500000)
        read_buf = await stream.read_async(buf, buf.capacity, InputStreamOptions.READ_AHEAD)
        if not read_buf:
            return None
        reader = DataReader.from_buffer(read_buf)
        length = reader.unconsumed_buffer_length
        if not length:
            return None
        out_buf = bytearray(length)
        reader.read_bytes(out_buf)  # WinRT DataReader.ReadBytes fills a buffer, it does not return one
        return bytes(out_buf)
    except Exception as e:
        debug_log(f"thumbnail error: {e}")
        return None


def _span_seconds(value):
    """WinRT-TimeSpan -> Sekunden (je nach Paket timedelta, Objekt mit .duration in 100 ns oder Zahl)."""
    if value is None:
        return None
    if isinstance(value, timedelta):
        return value.total_seconds()
    dur = getattr(value, "duration", None)
    if dur is not None:
        return float(dur) / 1e7
    try:
        return float(value)
    except Exception:
        return None


def _read_timeline(session):
    """Aktuelle Wiedergabeposition und Laenge. Windows meldet die Position nur bei Ereignissen,
    deshalb wird die seit last_updated_time vergangene Zeit dazugerechnet."""
    try:
        tl = session.get_timeline_properties()
        start = _span_seconds(getattr(tl, "start_time", None)) or 0.0
        end = _span_seconds(getattr(tl, "end_time", None))
        pos = _span_seconds(getattr(tl, "position", None))
        if not end or end <= start or pos is None:
            return None, None
        updated = getattr(tl, "last_updated_time", None)
        elapsed = 0.0
        if isinstance(updated, datetime):
            ref = datetime.now(updated.tzinfo) if updated.tzinfo else datetime.utcnow()
            elapsed = (ref - updated).total_seconds()
        elif getattr(updated, "universal_time", None):
            elapsed = time.time() - (updated.universal_time - 116444736000000000) / 1e7
        if not (0 <= elapsed < 6 * 3600):
            elapsed = 0.0
        duration = end - start
        return max(0.0, min(duration, pos - start + elapsed)), duration
    except Exception as e:
        debug_log(f"timeline error: {e}")
        return None, None


MEDIA_SOURCES = (
    # (Art, Erkennungsmerkmale in der App-ID, Anzeige, Akzentfarbe, Rang)
    ("spotify", ("spotify",), "Spotify", (30, 215, 96), 0),
    ("youtube_music", ("youtube-music", "youtubemusic", "youtube music", "th-ch"), "YT Music", (255, 60, 60), 1),
    ("apple_music", ("applemusic", "apple music", "itunes"), "Apple Music", (250, 60, 90), 2),
    ("vlc", ("vlc", "videolan"), "VLC", (255, 136, 0), 3),
    ("browser", ("chrome", "chromium", "msedge", "edge", "iexplore", "firefox", "308046b0af4a39cb", "waterfox", "librewolf", "floorp", "zen.exe", "zenbrowser", "opera", "brave", "vivaldi", "thebrowser", "yandex", "torbrowser"), None, (255, 60, 60), 4),
)
_BROWSER_NAMES = (("msedge", "Edge"), ("edge", "Edge"), ("iexplore", "IE"), ("thebrowser", "Arc"), ("yandex", "Yandex"), ("firefox", "Firefox"), ("308046b0af4a39cb", "Firefox"), ("opera", "Opera"),
                  ("brave", "Brave"), ("vivaldi", "Vivaldi"), ("chrome", "Chrome"))


_VIDEO_NOISE = re.compile(r"\s*[\(\[][^\)\]]*(official|video|audio|lyric|visuali[sz]er|clip|4k|hd|hq|prod\.?|live|remaster)[^\)\]]*[\)\]]",
                          re.IGNORECASE)


def parse_video_title(raw):
    """YouTube-Videotitel wie 'Akim x Donika - Ich glaub dir nicht | RAW Season (Official Video)'
    -> ('Akim x Donika', 'Ich glaub dir nicht'). None, wenn kein 'Kuenstler - Titel'-Muster."""
    text = re.split(r"\s+[|｜]\s+", raw or "")[0]
    text = _VIDEO_NOISE.sub("", text).strip()
    m = re.match(r"^(.+?)\s+[-–—]\s+(.+)$", text)
    if not m:
        return None
    artist, title = m.group(1).strip(" \"'"), m.group(2).strip(" \"'")
    if not artist or not title or len(artist) > 60:
        return None
    return artist, title


def classify_media_source(app_id):
    """Ordnet die Windows-App-ID einer Quelle zu (Spotify, YT Music, Apple Music, VLC, Browser, Sonstige)."""
    low = (app_id or "").lower()
    for kind, keys, label, accent, rank in MEDIA_SOURCES:
        if any(k in low for k in keys):
            if kind == "browser":
                label = next((n for k, n in _BROWSER_NAMES if k in low), "Browser")
            return {"kind": kind, "label": label, "accent": accent, "rank": rank}
    known = {"zunemusic": "Media Player", "deezer": "Deezer", "tidal": "Tidal", "amazon": "Amazon Music", "foobar": "foobar2000"}
    name = next((n for k, n in known.items() if k in low), None) \
        or re.split(r"[!\\/]", app_id or "")[-1].replace(".exe", "") or "Audio"
    return {"kind": "other", "label": name[:12], "accent": (180, 160, 255), "rank": 9}


async def _get_now_playing_async(rt):
    try:
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as MediaManager
    except Exception as e:
        debug_log(f"winrt import error: {e}")
        return None
    try:
        manager = await MediaManager.request_async()
        sessions = list(manager.get_sessions())
        music = rt["music"]
        ranked = sorted(((classify_media_source(str(getattr(x, "source_app_user_model_id", "") or "")), x)
                         for x in sessions), key=lambda t: t[0]["rank"])
        for info, session in ranked:
            try:
                source = str(getattr(session, "source_app_user_model_id", "") or "")
                if not music.get(f"source_{info['kind']}", info["kind"] == "spotify"):
                    continue
                playback = session.get_playback_info()
                status = str(getattr(playback, "playback_status", "") or "")
                if status != "4":
                    continue
                props = await session.try_get_media_properties_async()
                title = getattr(props, "title", "") or ""
                artist = getattr(props, "artist", "") or ""
                album = getattr(props, "album_title", "") or ""
                if not title:
                    continue
                if info["kind"] == "browser" and not album:
                    parsed = parse_video_title(title)
                    if parsed:
                        artist, title = parsed  # "Kuenstler - Titel | Kanal (Official Video)" -> sauber getrennt
                    elif music.get("browser_music_only", True):
                        continue  # normales Video im Browser, keine Musik
                thumb_bytes = await _read_thumbnail_bytes(props)
                position, duration = _read_timeline(session)
                return {"title": title, "artist": artist, "album": album, "status": status, "source": source,
                        "source_kind": info["kind"], "source_label": info["label"], "accent": info["accent"],
                        "thumb_bytes": thumb_bytes, "position": position, "duration": duration, "pos_at": time.time()}
            except Exception as e:
                debug_log(f"session read error: {e}")
        return None
    except Exception as e:
        debug_log(f"media manager error: {e}")
        return None


_MEDIA_POOL = {"ex": None}
MEDIA_TIMEOUT_SECONDS = 8


def _now_playing_mpris(rt):
    """Linux (z. B. Raspberry Pi): laufende Wiedergabe ueber MPRIS mit dem Programm playerctl.
    Ohne playerctl oder ohne laufende Wiedergabe: None (dann einfach keine Musikseite)."""
    import shutil
    import subprocess
    if not shutil.which("playerctl"):
        return None
    sep = "\x1f"
    fmt = sep.join(("{{status}}", "{{title}}", "{{artist}}", "{{album}}", "{{playerName}}",
                    "{{position}}", "{{mpris:length}}", "{{mpris:artUrl}}"))
    try:
        out = subprocess.run(["playerctl", "--all-players", "metadata", "--format", fmt],
                             capture_output=True, text=True, timeout=3).stdout
    except Exception:
        return None
    music = rt["music"]
    for line in out.splitlines():
        p = line.split(sep)
        if len(p) < 8 or p[0] != "Playing" or not p[1]:
            continue
        title, artist, album, player = p[1], p[2], p[3], p[4]
        info = classify_media_source(player)
        if not music.get(f"source_{info['kind']}", info["kind"] == "spotify"):
            continue
        if info["kind"] == "browser" and not album:
            parsed = parse_video_title(title)
            if parsed:
                artist, title = parsed
            elif music.get("browser_music_only", True):
                continue
        thumb = None
        art = p[7].strip()
        try:
            if art.startswith("file://"):
                from urllib.parse import unquote
                with open(unquote(art[7:]), "rb") as f:
                    thumb = f.read()
            elif art.startswith(("http://", "https://")):
                r = requests.get(art, timeout=5)
                thumb = r.content if r.ok else None
        except Exception:
            thumb = None
        def _f(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return None
        pos, dur = _f(p[5]), _f(p[6])
        return {"title": title, "artist": artist, "album": album, "status": "4", "source": player,
                "source_kind": info["kind"], "source_label": info["label"], "accent": info["accent"], "thumb_bytes": thumb,
                "position": pos / 1e6 if pos else None, "duration": dur / 1e6 if dur else None, "pos_at": time.time()}
    return None


def _run_now_playing(rt):
    if not IS_WINDOWS:
        return _now_playing_mpris(rt)
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(_get_now_playing_async(rt))
    finally:
        loop.close()


def get_now_playing(rt):
    """WinRT-Abfrage in eigenem Worker-Thread mit Timeout: ein haengender Windows-Aufruf
    blockiert so nie mehr das ganze Skript (vorher fror die Uhr auf dem letzten Bild ein)."""
    ex = _MEDIA_POOL["ex"]
    if ex is None:
        ex = _MEDIA_POOL["ex"] = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="media")
    try:
        track = ex.submit(_run_now_playing, rt).result(timeout=MEDIA_TIMEOUT_SECONDS)
        _WIDGET["track"], _WIDGET["track_at"] = track, time.time()
        return track
    except concurrent.futures.TimeoutError:
        debug_log(f"media timeout: Windows-Medienabfrage > {MEDIA_TIMEOUT_SECONDS} s, Worker wird ersetzt")
        _MEDIA_POOL["ex"] = None
        ex.shutdown(wait=False)
        return None
    except Exception as e:
        debug_log(f"media error: {e}")
        return None


def save_cover_cache(img, track=None):
    try:
        img.save(COVER_CACHE_FILE, format="JPEG", quality=92)
        if track:
            with open(TRACK_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump({"title": track.get("title", ""), "artist": track.get("artist", ""), "album": track.get("album", "")}, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def load_cover_cache(size, track=None):
    if not os.path.exists(COVER_CACHE_FILE):
        return None
    try:
        if track and os.path.exists(TRACK_CACHE_FILE):
            with open(TRACK_CACHE_FILE, "r", encoding="utf-8") as f:
                info = json.load(f)
            if info.get("title") != track.get("title") or info.get("artist") != track.get("artist"):
                return None
        return ImageOps.fit(Image.open(COVER_CACHE_FILE).convert("RGB"), (size, size), method=Image.LANCZOS)
    except Exception:
        return None


def spotify_get_access_token(rt):
    client_id = (os.environ.get("SPOTIFY_CLIENT_ID") or rt["music"].get("spotify_client_id") or "").strip()
    client_secret = (os.environ.get("SPOTIFY_CLIENT_SECRET") or rt["music"].get("spotify_client_secret") or "").strip()
    if not client_id or not client_secret:
        return None
    now = time.time()
    if SPOTIFY_TOKEN["access_token"] and SPOTIFY_TOKEN["expires_at"] > now + 60:
        return SPOTIFY_TOKEN["access_token"]
    try:
        raw = f"{client_id}:{client_secret}".encode("utf-8")
        basic = base64.b64encode(raw).decode("ascii")
        resp = requests.post("https://accounts.spotify.com/api/token", headers={"Authorization": f"Basic {basic}"}, data={"grant_type": "client_credentials"}, timeout=10)
        data = resp.json()
        SPOTIFY_TOKEN["access_token"] = data["access_token"]
        SPOTIFY_TOKEN["expires_at"] = now + int(data.get("expires_in", 3600))
        return SPOTIFY_TOKEN["access_token"]
    except Exception as e:
        debug_log(f"spotify token error: {e}")
        return None


def _clean_title_for_search(title):
    """Strip noise like '(feat. X)', '- Remastered 2011', '[Live]' so Spotify search hits the right track."""
    if not title:
        return ""
    cleaned = re.sub(r"[\(\[][^\)\]]*(feat\.?|ft\.?|remaster|live|edit|version|mono|stereo|deluxe|bonus)[^\)\]]*[\)\]]", "", title, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*-\s*[^-]*(remaster(ed)?|live|edit|mono|stereo|deluxe)[^-]*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.strip()
    return cleaned or title


def spotify_search_cover(rt, track):
    token = spotify_get_access_token(rt)
    if not token:
        return None
    raw_title = (track.get("title") or "").strip()
    artist = (track.get("artist") or "").strip()
    if not raw_title:
        return None
    title = _clean_title_for_search(raw_title)
    queries = []
    if artist:
        queries.append(f"track:{title} artist:{artist}")
    queries.append(f"{title} {artist}".strip())
    for query in queries:
        try:
            resp = requests.get("https://api.spotify.com/v1/search", headers={"Authorization": f"Bearer {token}"}, params={"q": query, "type": "track", "limit": 1}, timeout=10)
            items = resp.json().get("tracks", {}).get("items", [])
            if not items:
                continue
            images = items[0].get("album", {}).get("images", [])
            if not images:
                continue
            image_url = images[0].get("url")
            if not image_url:
                continue
            img_resp = requests.get(image_url, timeout=10)
            if img_resp.status_code == 200 and img_resp.content:
                return img_resp.content
        except Exception as e:
            debug_log(f"spotify cover error ({query}): {e}")
    return None


def _cover_from_track(rt, track):
    size = int(rt["music"].get("cover_size", 110))
    cover_mode = rt["music"].get("cover_mode", "auto")
    allow_cache = rt["music"].get("cover_cache", True)
    allow_spotify = rt["music"].get("prefer_spotify_fallback", True)
    thumb_bytes = track.get("thumb_bytes")
    if thumb_bytes and cover_mode in ("auto", "winrt_only", "spotify_fallback"):
        try:
            fitted = ImageOps.fit(Image.open(io.BytesIO(thumb_bytes)).convert("RGB"), (size, size), method=Image.LANCZOS)
            if allow_cache: save_cover_cache(fitted, track)
            return fitted
        except Exception:
            pass
    if allow_spotify and cover_mode in ("auto", "spotify_fallback"):
        spotify_bytes = spotify_search_cover(rt, track)
        if spotify_bytes:
            try:
                fitted = ImageOps.fit(Image.open(io.BytesIO(spotify_bytes)).convert("RGB"), (size, size), method=Image.LANCZOS)
                if allow_cache: save_cover_cache(fitted, track)
                return fitted
            except Exception:
                pass
    if allow_cache and cover_mode in ("auto", "spotify_fallback", "cache_only"):
        return load_cover_cache(size, track)
    return None


def get_music_layout(rt):
    music = rt["music"]
    presets = music.get("layout_presets", {})
    selected = music.get("layout_mode", "balanced")
    preset = presets.get(selected, presets.get("balanced", {}))
    layout = {
        "header_y": preset.get("header_y", 60),
        "title_y": preset.get("title_y", 84),
        "title_font_size": music.get("title_font_size", preset.get("title_font_size", 24)),
        "title_width": music.get("title_width", preset.get("title_width", 18)),
        "title_lines": music.get("title_lines", preset.get("title_lines", 3)),
        "divider_y": preset.get("divider_y", 158),
        "artist_y": preset.get("artist_y", 170),
        "artist_font_size": music.get("artist_font_size", preset.get("artist_font_size", 18)),
        "artist_width": music.get("artist_width", preset.get("artist_width", 24)),
        "artist_lines": music.get("artist_lines", preset.get("artist_lines", 2)),
        "album_y": preset.get("album_y", 214),
        "album_font_size": music.get("album_font_size", 12),
        "left_padding": preset.get("left_padding", 16),
    }
    return layout


def draw_music_icon(draw, x, y, accent, style):
    if style == "none":
        return
    if style == "note":
        draw.text((x, y), "♪", font=_font(18), fill=(220, 220, 225), anchor="la")
    elif style == "bars":
        for i, h in enumerate((10, 16, 7, 13)):
            xx = x + i * 6
            draw.rounded_rectangle((xx, y + 18 - h, xx + 3, y + 18), radius=1, fill=(220, 220, 225))
    elif style == "disc":
        draw.ellipse((x, y, x + 16, y + 16), outline=(220, 220, 225), width=2)
        draw.ellipse((x + 6, y + 6, x + 10, y + 10), fill=(220, 220, 225))


def build_now_playing_image(rt, track):
    """Render the NOW PLAYING page. Cover art (WinRT thumbnail, else Spotify search) now works with
    every layout preset (balanced / title_focus / minimal), not just a separate hardcoded 'cover' mode.
    If a cover is shown, title/artist font size and wrap width shrink to fit the narrower text column
    so nothing gets clipped -- if there's truly no room, the cover box itself shrinks first."""
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    info = classify_media_source(track.get("source", ""))
    accent = tuple(track.get("accent") or info["accent"])
    music_cfg = rt["music"]
    source_label = None
    if music_cfg.get("show_source_label", True):
        source_label = track.get("source_label") or info["label"]
    _header(draw, "Musik", source_label, accent)
    show_progress = bool(music_cfg.get("show_progress", True)) and (track.get("duration") or 0) > 0
    bottom_limit = 204 if show_progress else 232

    layout = get_music_layout(rt)
    left = layout["left_padding"]

    cover = _cover_from_track(rt, track) if music_cfg.get("show_cover", True) else None

    text_x = left
    cover_box = 0
    if cover:
        requested = int(music_cfg.get("cover_size", 96))
        min_text_width = 82  # never let the cover crowd text below this many pixels
        max_cover = max(40, (224 - left - 12) - min_text_width)
        cover_box = max(40, min(requested, max_cover, 140))
        if cover.size != (cover_box, cover_box):
            cover = cover.resize((cover_box, cover_box), Image.LANCZOS)
        cx, cy = left, layout["header_y"] - 2
        img.paste(cover, (cx, cy))
        _protect(img, (cx, cy, cx + cover_box, cy + cover_box))
        draw.rounded_rectangle((cx, cy, cx + cover_box, cy + cover_box), radius=10, outline=(60, 60, 70), width=1)
        text_x = cx + cover_box + 12

    available_width = 224 - text_x
    header_text = music_cfg.get("compact_header_text", "NOW PLAYING")
    show_icon = music_cfg.get("show_music_icon", False) and not cover
    icon_style = music_cfg.get("music_icon_style", "none") if show_icon else "none"

    if icon_style != "none":
        draw_music_icon(draw, text_x, layout["header_y"] - 2, accent, icon_style)
        draw.text((text_x + 22, layout["header_y"]), header_text, font=_font(11), fill=accent)
    else:
        draw.text((text_x, layout["header_y"]), header_text, font=_font(11), fill=accent)

    title_font_size = min(layout["title_font_size"], 18) if cover else layout["title_font_size"]
    artist_font_size = min(layout["artist_font_size"], 14) if cover else layout["artist_font_size"]
    title_width = max(6, int(available_width / (title_font_size * 0.52))) if cover else layout["title_width"]
    artist_width = max(8, int(available_width / (artist_font_size * 0.5))) if cover else layout["artist_width"]
    title_lines = min(layout["title_lines"] + 1, 4) if cover else layout["title_lines"]
    title_gap = title_font_size + (1 if cover else 1)
    artist_gap = artist_font_size + (2 if cover else 2)

    y = layout["title_y"]
    for line in wrap_lines(track.get("title", ""), width=title_width, max_lines=title_lines):
        draw.text((text_x, y), line, font=_font(title_font_size), fill=(255, 255, 255))
        y += title_gap

    divider_y = max(layout["divider_y"], y + 6) if cover else layout["divider_y"]
    draw.line((text_x, divider_y, 224, divider_y), fill=(60, 60, 70), width=1)

    y = max(layout["artist_y"], divider_y + 10) if cover else layout["artist_y"]
    artist = track.get("artist") or "Unbekannter Interpret"
    for line in wrap_lines(artist, width=artist_width, max_lines=layout["artist_lines"]):
        if y + artist_font_size > bottom_limit:
            break
        draw.text((text_x, y), line, font=_font(artist_font_size), fill=(210, 210, 215))
        y += artist_gap

    album = track.get("album") or ""
    if album:
        if cover:
            album_y = min(layout["album_y"], y + 4)
            if y < 200 and album_y + 12 <= bottom_limit:  # nur wenn wirklich Platz ist
                draw.text((text_x, album_y), album[:max(10, int(title_width * 1.2))],
                          font=_font(max(10, layout["album_font_size"] - 1)), fill=(150, 150, 160))
        else:
            album_y = layout["album_y"] if not show_progress else max(y + 4, 0)
            if album_y + layout["album_font_size"] <= bottom_limit:
                draw.text((text_x, album_y), album[:30], font=_font(layout["album_font_size"]), fill=(150, 150, 160))

    if show_progress:
        draw_music_progress(draw, track, accent)
    return img


def _fmt_mmss(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def draw_music_progress(draw, track, accent):
    """Fortschrittsbalken ueber die ganze Breite + vergangene Zeit links, Restzeit rechts."""
    duration = float(track.get("duration") or 0)
    pos = float(track.get("position") or 0)
    if track.get("pos_at"):
        pos += max(0.0, time.time() - track["pos_at"])
    pos = min(pos, duration)
    x0, x1, y = 16, 224, 210
    draw.rounded_rectangle((x0, y, x1, y + 4), radius=2, fill=(45, 45, 55))
    fx = x0 + int((x1 - x0) * (pos / duration if duration else 0))
    if fx > x0 + 3:
        draw.rounded_rectangle((x0, y, fx, y + 4), radius=2, fill=accent)
    draw.ellipse((fx - 4, y - 2, fx + 4, y + 6), fill=(235, 235, 240))
    f = _font(11)
    draw.text((x0, 229), _fmt_mmss(pos), font=f, fill=(150, 150, 160), anchor="ls")
    draw.text((x1, 229), "-" + _fmt_mmss(duration - pos), font=f, fill=(150, 150, 160), anchor="rs")


_STREAM = {"display": None, "key": None}


def is_stream_backend(rt):
    return rt["device"].get("backend", "stock") == "stream" and not widget_only(rt)


def stream_show(rt, img):
    """Stream-Firmware: nur geaenderte Bildbereiche per TCP senden, nichts wird gespeichert."""
    try:
        from stream_client import StreamDisplay
    except Exception as e:
        debug_log(f"stream_client fehlt: {e}")
        return False
    key = (rt["clock_ip"], int(rt["device"].get("stream_port", 7777)))
    if _STREAM["key"] != key:
        if _STREAM["display"]:
            _STREAM["display"].close()
        _STREAM["display"] = StreamDisplay(key[0], key[1], log=debug_log)
        _STREAM["key"] = key
    return _STREAM["display"].show(img)


# ---------------------------------------------------------------- Mikrofon-Overlay
_MIC = {"watcher": None, "key": None, "last": None, "away_shown": False, "err": ""}


def _mic_cfg(rt):
    return {"mic_overlay": rt.get("mic_overlay") or {}}


def mic_overlay_on(rt):
    return IS_WINDOWS and bool((rt.get("mic_overlay") or {}).get("enabled", True))   # Windows-Audio (pycaw)


def mic_state(rt, force=False):
    """Aktueller Mikro-Zustand fuer das Overlay (fragt hoechstens alle poll_seconds ab)."""
    empty = {"active": False, "apps": [], "muted": False, "reason": "", "notice": None}
    if not mic_overlay_on(rt):
        return empty
    try:
        import mic_overlay
        if _MIC["watcher"] is None:
            _MIC["watcher"] = mic_overlay.MicWatcher(muted_func=mic_is_muted)
        st = _MIC["watcher"].poll(_mic_cfg(rt), force=force)
        err = _MIC["watcher"].last_error
        if err and err != _MIC["err"]:
            debug_log(f"mic overlay error: {err}")
        _MIC["err"] = err
        return st
    except Exception as e:
        if str(e) != _MIC["err"]:
            debug_log(f"mic overlay error: {e}")
            _MIC["err"] = str(e)
        return empty


def _mic_key(rt):
    if not mic_overlay_on(rt) or _MIC["watcher"] is None:
        return None
    return _MIC["watcher"].key()


def mic_apply(rt, img, filename=None):
    if not mic_overlay_on(rt):
        return img
    try:
        import mic_overlay
        # Gaming-Seiten: immer kleines Abzeichen statt Banner (23.11.); Platz je Seite so, dass nichts verdeckt wird (24.11.)
        f = filename or ""
        compact = f.startswith("gaming") or f.startswith("now_gaming")
        where = ("right" if f.startswith("now_gaming") else "bottom_right" if f.startswith("gaming_week")
                 else "below_band" if f.startswith("weather_alert") else None)
        return mic_overlay.apply_overlay(img, mic_state(rt), _mic_cfg(rt), compact=compact, where=where or "center")
    except Exception as e:
        debug_log(f"mic overlay draw error: {e}")
        return img


def mic_overlay_visible(rt):
    st = mic_state(rt)
    return bool(st.get("active") or st.get("notice")) or notify_visible(rt)


# ---------------------------------------------------------------- Benachrichtigungen (Instagram, WhatsApp ...)
_NOTIFY = {"err": "", "unread": None}


def notify_on(rt):
    return IS_WINDOWS and bool((rt.get("notify") or {}).get("enabled", True))   # liest die Windows-Benachrichtigungen


def notify_visible(rt):
    if not notify_on(rt):
        return False
    try:
        import notify_overlay
        return notify_overlay.notice_active() or bool(notify_overlay.unread_counts())
    except Exception:
        return False


def notify_apply(rt, img):
    if not notify_on(rt):
        return img
    try:
        import notify_overlay
        return notify_overlay.draw_overlay(img, rt.get("notify") or {})
    except Exception as e:
        debug_log(f"notify draw error: {e}")
        return img


def notify_key(rt):
    if not notify_on(rt):
        return None
    try:
        import notify_overlay
        return notify_overlay.signature()
    except Exception:
        return None


def build_messages_image(rt):
    """Nur Kopfzeile - die farbigen Karten zeichnet upload_image NACH apply_theme."""
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    _header(draw, "Nachrichten")
    return img


def show_messages(rt):
    """Seite 'Nachrichten' - nur wenn Meldungen offen sind."""
    cfg = rt.get("notify") or {}
    if not notify_on(rt) or not cfg.get("page", True):
        return False
    try:
        import notify_overlay
        notify_overlay.tick(cfg)
        if not notify_overlay.unread_counts():
            return False
        img = build_messages_image(rt)
    except Exception as e:
        debug_log(f"messages page error: {e}")
        return False
    if upload_image(rt, img, "messages.jpg"):
        return sleep_interruptible(int(cfg.get("page_seconds", 10)))
    return False


def notify_tick(rt):
    """Neue/gelesene Meldungen? Dann aktuelle Seite mit Hinweis/Banner neu senden."""
    if not IS_WINDOWS:
        return                                  # Windows-Benachrichtigungen (Widget liest sie mit, daher nur am OS fest)
    try:
        import notify_overlay
        changed = notify_overlay.tick(rt.get("notify") or {})
        st = notify_overlay.status()
        if st.get("error") and st["error"] != _NOTIFY["err"]:
            debug_log(f"notify error: {st['error']}")
        _NOTIFY["err"] = st.get("error", "")
        if st.get("unread") != _NOTIFY["unread"]:
            debug_log(f"Meldungen: {st.get('unread')} (Quelle {st.get('backend')})")
            _NOTIFY["unread"] = st.get("unread")
    except Exception as e:
        if str(e) != _NOTIFY["err"]:
            debug_log(f"notify error: {e}")
            _NOTIFY["err"] = str(e)
        return
    if not changed:
        return
    if _AWAY.get("active") and _AWAY.get("mode") == "clock":
        return  # eingebaute Uhr aktiv, kein eigenes Bild
    _resend_last(rt)


def mic_tick(rt):
    """Mikro-Zustand geaendert (eingesteckt, stumm, Hinweis abgelaufen)? Dann aktuelle Seite neu senden."""
    notify_tick(rt)
    if not mic_overlay_on(rt):
        if _MIC["key"] is not None:
            _MIC["key"] = None
            _resend_last(rt)
        return
    st = mic_state(rt)
    key = _mic_key(rt)
    if key == _MIC["key"]:
        return
    old, _MIC["key"] = _MIC["key"], key
    n = st.get("notice")
    debug_log(f"Mikro: {'an' if st.get('active') and not st.get('muted') else 'aus'} {st.get('apps')}"
              + (f" | eingesteckt: {n['device']} ({'an' if n['open'] else 'aus'})" if n else ""))
    if old is None and not st.get("active") and not n:
        return  # erster Lauf ohne Mikro: nichts neu senden
    if _AWAY.get("active") and _AWAY.get("mode") == "clock":
        return  # wird in handle_away behandelt
    _resend_last(rt)


def _resend_last(rt):
    last = _MIC.get("last")
    if not last:
        return
    try:
        kind, payload, name = last
        img = payload() if kind == "builder" else payload.copy()
        upload_image_if_changed(rt, img, name)
    except Exception as e:
        debug_log(f"mic resend error: {e}")


WIDGET_FRAME_FILE = os.path.join(SCRIPT_DIR, "cache", "widget_frame.png")
WIDGET_STATE_FILE = os.path.join(SCRIPT_DIR, "cache", "widget_state.json")
_WIDGET = {"track": None, "track_at": 0.0, "game": None}


def _widget_state(rt):
    """Rohdaten fuer die Querformat-Ansicht des Desktop-Widgets."""
    st = {"ts": time.time()}
    weather = (_WEATHER_CACHE.get("data") or None)
    if weather:
        try:
            w = rt["weather"]
            itype = icon_type_for_code(weather["code"], weather.get("is_day", True))
            hint, wet = rain_hint(rt, weather)
            now = datetime.now().replace(minute=0, second=0, microsecond=0)
            thr = float(w.get("rain_threshold_mm", 0.1))
            hours = []
            for h in [h for h in weather.get("hours", []) if h["time"] > now][:6]:
                hours.append({"h": h["time"].strftime("%H"), "itype": icon_type_for_code(h["code"], h["is_day"]),
                              "temp": h["temp"], "wet": bool(h["mm"] >= thr or (h["prob"] or 0) >= 50)})
            def day(d):
                return {"label": d["label"], "itype": icon_type_for_code(d["code"], True), "tmin": d["tmin"],
                        "tmax": d["tmax"], "rain_prob": d.get("rain_prob"), "sunrise": d.get("sunrise"), "sunset": d.get("sunset")}
            nowx = datetime.now().replace(second=0, microsecond=0)
            rain15 = [round(float(m["mm"] or 0), 2) for m in weather.get("minutely", []) if m["time"] > nowx][:8]
            rain24 = [{"h": h["time"].strftime("%H"), "p": int(h["prob"] or 0), "mm": round(float(h["mm"] or 0), 1)}
                      for h in weather.get("hours", []) if h["time"] >= now][:24]
            st["weather"] = {
                "rain15": rain15, "rain_thr": thr, "rain24": rain24,
                "frost": frost_info(rt, weather), "storm": storm_info(weather),
                "temp": weather["temp"], "tmin": weather["tmin"], "tmax": weather["tmax"], "feels": weather.get("feels"),
                "desc": WEATHER_CODES.get(weather["code"], ""), "itype": itype, "accent": list(accent_for(rt, itype)),
                "rain_color": list(accent_for(rt, "rain")), "hint": hint, "wet": bool(wet), "hours": hours,
                "today": day(weather["today"]), "tomorrow": day(weather["tomorrow"]),
                "location": rt.get("location_label", ""), "fetched_at": _WEATHER_CACHE.get("fetched_at", 0),
            }
        except Exception as e:
            st["weather_error"] = str(e)
    try:
        st["night"] = round(float(night_factor(rt)), 3)      # Widget dunkelt nachts mit ab
    except Exception:
        pass
    try:
        mw = _MIC.get("watcher")
        if mw is not None and mic_overlay_on(rt):
            ms = mw.state
            st["mic"] = {"active": bool(ms.get("active")), "muted": bool(ms.get("muted")),
                         "apps": list(ms.get("apps") or [])}
    except Exception:
        pass
    try:
        st["claude_usage"] = claude_usage.read_usage() if claude_usage else None
    except Exception:
        pass
    g = _WIDGET.get("game")
    if g and time.time() - g.get("at", 0) < 20:
        st["game"] = g
    tr = _WIDGET.get("track")
    if tr and time.time() - _WIDGET.get("track_at", 0) < 30:
        st["track"] = {k: tr.get(k) for k in ("title", "artist", "album", "status", "source", "position", "duration", "pos_at")}
        try:
            with open(TRACK_CACHE_FILE, "r", encoding="utf-8") as f:
                info = json.load(f)
            if info.get("title") == tr.get("title") and os.path.exists(COVER_CACHE_FILE):
                st["cover"] = COVER_CACHE_FILE
        except Exception:
            pass
    try:
        import notify_overlay
        cfg = notify_overlay.merged_config(rt.get("notify") or {})
        counts = notify_overlay.unread_counts()
        st["notify"] = [{"name": a["name"], "short": a.get("short", a["name"][:2]), "color": a.get("color"),
                         "count": counts[a["name"]]} for a in cfg.get("apps", []) if a["name"] in counts]
    except Exception:
        st["notify"] = []
    return st


def widget_frame(img, rt=None):
    """Fertiges Bild + Rohdaten fuer das Desktop-Widget (SmartClock_Widget.pyw) ablegen - auch wenn die Uhr offline ist."""
    try:
        os.makedirs(os.path.dirname(WIDGET_FRAME_FILE), exist_ok=True)
        tmp = WIDGET_FRAME_FILE + ".tmp"
        img.convert("RGB").save(tmp, format="PNG")
        os.replace(tmp, WIDGET_FRAME_FILE)
    except Exception:
        pass  # Widget liest gerade - beim naechsten Bild klappt es
    if rt is not None:
        try:
            tmp = WIDGET_STATE_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(_widget_state(rt), f, ensure_ascii=False, default=str)
            os.replace(tmp, WIDGET_STATE_FILE)
        except Exception:
            pass


_WIDGET_TICK = {"at": 0.0}


def widget_state_tick(rt, every=2.0):
    """Nur die Rohdaten fuers Desktop-Widget schreiben (z. B. Spielwerte), auch wenn sich das Uhr-Bild nicht aendert."""
    now = time.time()
    if now - _WIDGET_TICK["at"] < every:
        return
    _WIDGET_TICK["at"] = now
    try:
        os.makedirs(os.path.dirname(WIDGET_STATE_FILE), exist_ok=True)
        tmp = WIDGET_STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_widget_state(rt), f, ensure_ascii=False, default=str)
        os.replace(tmp, WIDGET_STATE_FILE)
    except Exception:
        pass


def upload_image(rt, img, filename):
    _CURRENT_DISPLAY["file"] = None  # Nachverfolgung fuer upload_image_if_changed zuruecksetzen
    _CURRENT_DISPLAY["hash"] = None
    try:
        _MIC["last"] = ("img", img.copy(), filename)
    except Exception:
        pass
    img = apply_theme(rt, img)
    img = mic_apply(rt, img, filename)
    if filename == "messages.jpg":
        try:
            import notify_overlay
            img = notify_overlay.draw_page_cards(img.convert("RGB"), rt.get("notify") or {})
        except Exception as e:
            debug_log(f"messages draw error: {e}")
    else:
        img = notify_apply(rt, img)
    widget_frame(img, rt)
    if is_stream_backend(rt):
        return stream_show(rt, img)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=92, subsampling=0)
    return _upload_bytes(rt, buf.getvalue(), filename, "image/jpeg")


def _upload_bytes(rt, data, filename, mime):
    _CURRENT_DISPLAY["file"] = None
    _CURRENT_DISPLAY["hash"] = None
    if widget_only(rt):
        return True                 # Bild ist schon fuers Widget abgelegt (widget_frame), keine Uhr
    if not is_clock_reachable(rt):
        return False
    last_error = None
    for attempt in range(1 + UPLOAD_RETRIES):
        try:
            resp = requests.post(rt["upload_url"], files={"file": (filename, data, mime)}, timeout=UPLOAD_TIMEOUT)
            if resp.status_code >= 400:
                last_error = f"HTTP {resp.status_code}"
            else:
                try:
                    requests.get(f"{rt['base_url']}/set?img=/image/{filename}", timeout=(3, 5))
                except Exception:
                    pass
                return True
        except requests.RequestException as e:
            last_error = type(e).__name__
        if attempt < UPLOAD_RETRIES:
            time.sleep(1.5)
    debug_log(f"upload fehlgeschlagen ({filename}): {last_error}")
    return False


def _sleep_with_mic(rt, seconds):
    """Wie time.sleep, prueft dabei aber das Mikrofon (fuer Musik- und Gaming-Schleife)."""
    end = time.time() + float(seconds)
    while True:
        left = end - time.time()
        if left <= 0:
            return
        time.sleep(min(1.0, left))
        mic_tick(rt)


def sleep_interruptible(seconds):
    end = time.time() + seconds
    while time.time() < end:
        heartbeat("rotation")
        rt = get_runtime(load_config())
        handle_resume(rt)
        apply_brightness(rt)  # Daemmerung: Helligkeit gleitet mit
        mic_tick(rt)
        if away_blocks_rotation(rt):
            return True
        if rt["gaming"].get("enabled", True) and detect_game_active(rt)[0]:
            return True
        if rt["music"].get("priority", True) and get_now_playing(rt):
            return True
        time.sleep(1)
    return False


def show_weather_now(rt):
    weather = fetch_weather(rt)
    refresh_claude_comment(rt, weather)
    if show_page_image(rt, lambda: build_weather_now_image(rt, weather), "weather_now", animate=True):
        if sleep_interruptible(int(rt["pages"].get("weather_now_seconds", 20))):
            return weather, True
    return weather, False


def show_weather_today(rt, weather=None):
    weather = weather or fetch_weather(rt)
    if show_page_image(rt, lambda: build_weather_day_image(rt, weather["today"], weather), "weather_today", animate=True):
        if sleep_interruptible(int(rt["pages"].get("weather_today_seconds", 12))):
            return True
    return False


def show_weather_tomorrow(rt, weather=None):
    weather = weather or fetch_weather(rt)
    if show_page_image(rt, lambda: build_weather_day_image(rt, weather["tomorrow"], weather), "weather_tomorrow", animate=True):
        if sleep_interruptible(int(rt["pages"].get("weather_tomorrow_seconds", 12))):
            return True
    return False


def show_appointment_once(rt):
    if upload_image(rt, build_appointment_image(rt, get_next_appointment()), "appointment.jpg"):
        if sleep_interruptible(int(rt["pages"].get("appointment_seconds", 15))):
            return True
    return False


def maybe_show_now_playing(rt):
    track = get_now_playing(rt)
    if not track:
        return False
    if upload_image(rt, build_now_playing_image(rt, track), "now_playing.jpg"):
        _sleep_with_mic(rt, int(rt["music"].get("show_seconds", 120)))
        return True
    return False


def handle_music_priority(rt):
    if not rt["music"].get("priority", True):
        return False
    track = get_now_playing(rt)
    if not track:
        return False
    last = {"key": None, "at": 0.0}
    mc = {"next": time.time() + 120, "job": None}  # erster Musik-Spruch fruehestens nach 2 Minuten
    mstart = time.time()
    while True:
        heartbeat("musik")
        rt = get_runtime(load_config())
        handle_resume(rt)
        apply_brightness(rt)
        mic_tick(rt)
        if away_blocks_rotation(rt):
            return True
        if not is_clock_reachable(rt):
            time.sleep(5)
            continue
        track = get_now_playing(rt)
        if not track:
            return True
        music = rt["music"]
        key = (track.get("title"), track.get("artist"))
        now = time.time()
        progress = music.get("show_progress", True) and (track.get("duration") or 0) > 0
        refresh = max(2, int(music.get("progress_refresh_seconds", 5)))
        # Neuer Titel sofort; sonst nur so oft wie fuer den Fortschrittsbalken noetig
        cl = rt.get("claude") or {}
        if cl.get("comment_enabled") and cl.get("music_comment", True):
            if mc["job"] is None and now >= mc["next"]:
                facts, info = music_comment_facts(track)
                mc["job"] = context_comment_async(rt, "musik", facts, info)
            elif mc["job"] is not None and mc["job"]["done"]:
                show_context_comment(rt, mc["job"], "Musik", int(cl.get("music_comment_seconds", 8)),
                                     wait_seconds=0, interrupt=False)
                mc["job"] = None
                mc["next"] = time.time() + activity_minutes(rt, "music_comment_active_minutes",
                                                            "music_comment_idle_minutes", 15, 45) * 60
                last = {"key": None, "at": 0.0}  # Musikseite danach sofort wieder senden
                continue
        cu_gap, cu_show = claude_music_slot(rt)
        if cu_gap and now - max(_CU_SHOWN["at"], mstart) >= cu_gap:
            show_claude_usage_brief(rt, cu_show)    # Claude kurz einblenden, Musik bleibt vorne
            last = {"key": None, "at": 0.0}
            continue
        if key != last["key"] or not progress or now - last["at"] >= refresh:
            if upload_image_if_changed(rt, build_now_playing_image(rt, track), "now_playing.jpg"):
                last = {"key": key, "at": now}
        _sleep_with_mic(rt, int(music.get("poll_seconds", 3)))


NVML_READY = False
_NVML_HANDLE = None


def _init_nvml():
    global NVML_READY, _NVML_HANDLE
    if NVML_READY:
        return True
    if pynvml is None:
        return False
    try:
        pynvml.nvmlInit()
        _NVML_HANDLE = pynvml.nvmlDeviceGetHandleByIndex(0)
        NVML_READY = True
    except Exception as e:
        debug_log(f"nvml init error: {e}")
        NVML_READY = False
    return NVML_READY


def _gpu_processes():
    procs = []
    try:
        procs += pynvml.nvmlDeviceGetComputeRunningProcesses(_NVML_HANDLE)
    except Exception:
        pass
    try:
        procs += pynvml.nvmlDeviceGetGraphicsRunningProcesses(_NVML_HANDLE)
    except Exception:
        pass
    return procs


GAME_PATH_HINTS = (
    "\\steamapps\\common\\", "\\epic games\\", "\\gog galaxy\\games\\", "\\gog games\\",
    "\\xboxgames\\", "\\riot games\\", "\\ubisoft game launcher\\games\\",
    "\\ea games\\", "\\battle.net\\games\\", "\\games\\",
)
# Launcher-, Overlay- und Hilfsordner: dort liegt nie ein Spiel, auch wenn der Ordner "Games" heisst
GAME_PATH_EXCLUDES = (
    "\\epic games\\launcher\\", "\\epic online services\\", "\\steamapps\\common\\steamworks shared\\",
    "\\steamapps\\common\\steam controller configs\\", "\\steamapps\\common\\steamvr\\",
    "\\steamapps\\common\\wallpaper_engine\\", "\\ubisoft game launcher\\ubisoftconnect", "\\gog galaxy\\galaxyclient",
    "\\ea desktop\\", "\\riot client\\", "\\battle.net\\battle.net",
)
_GAME_DETECT_LOG = {"key": None}


def _foreground_pid():
    try:
        hwnd = windll.user32.GetForegroundWindow()
        pid = ctypes.c_ulong()
        windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value
    except Exception:
        return None


def _looks_like_game(rt, name, exe_path):
    gaming = rt.get("gaming", {})
    lname = (name or "").lower()
    if lname in {n.lower() for n in gaming.get("game_whitelist", [])}:
        return True
    if lname.endswith("-shipping.exe"):  # Unreal-Engine-Spiele
        return True
    path = (exe_path or "").lower()
    excludes = list(GAME_PATH_EXCLUDES) + [h.lower() for h in gaming.get("game_path_excludes", [])]
    if any(x in path for x in excludes):
        return False
    hints = list(GAME_PATH_HINTS) + [h.lower() for h in gaming.get("game_folders", [])]
    return any(h in path for h in hints)


def detect_game_active(rt):
    """Spielerkennung: NVIDIA-Prozessliste + Vordergrundfenster + Spielordner.
    Unter Windows liefert NVML den Grafikspeicher pro Prozess meist nicht (None),
    deshalb zaehlt zusaetzlich, ob die .exe in einem Spieleordner liegt."""
    if psutil is None:
        return False, None
    gaming = rt.get("gaming", {})
    exclude = {n.strip().lower() for n in gaming.get("exclude_processes", []) if n.strip()}
    min_vram = int(gaming.get("min_vram_mb", 300))
    fg_pid = _foreground_pid()
    candidates = {}

    def consider(pid, mem_mb):
        try:
            proc = psutil.Process(pid)
            name = proc.name()
            if name.lower() in exclude:
                return
            try:
                exe = proc.exe()
            except Exception:
                exe = ""
        except Exception:
            return
        game_like = _looks_like_game(rt, name, exe)
        if mem_mb is not None and mem_mb >= min_vram:
            score = 2 + (1 if game_like else 0)
        elif game_like:
            score = 2
        else:
            return
        if pid == fg_pid:
            score += 2
        old = candidates.get(pid)
        if not old or score > old["score"]:
            candidates[pid] = {"pid": pid, "name": name, "mem_mb": mem_mb or 0, "score": score, "exe": exe}

    if _init_nvml():
        try:
            for p in _gpu_processes():
                mem = (p.usedGpuMemory / (1024 * 1024)) if p.usedGpuMemory else None
                consider(p.pid, mem)
        except Exception as e:
            debug_log(f"gpu process scan error: {e}")
    if fg_pid:
        consider(fg_pid, None)
    if not candidates:
        _GAME_DETECT_LOG["key"] = None
        return False, None
    best = max(candidates.values(), key=lambda c: (c["score"], c["mem_mb"]))
    if _GAME_DETECT_LOG["key"] != best["name"]:
        _GAME_DETECT_LOG["key"] = best["name"]
        debug_log(f"Spielerkennung: {best['name']} (score {best['score']}, VRAM {best['mem_mb']:.0f} MB, {best['exe']})")
    return True, best


def collect_performance_stats(rt, info):
    gaming = rt.get("gaming", {})
    stats = {
        "process": info["name"] if info else "",
        "cpu_percent": 0.0, "cpu_freq": None, "cpu_count": os.cpu_count() or 0,
        "gpu_percent": None, "gpu_mem_used": None, "gpu_mem_total": None,
        "gpu_temp": None, "gpu_power": None,
    }
    if psutil is not None:
        try:
            stats["cpu_percent"] = psutil.cpu_percent(interval=0.2)
            freq = psutil.cpu_freq()
            if freq:
                stats["cpu_freq"] = round(freq.current / 1000, 2)
            stats["ram_percent"] = psutil.virtual_memory().percent
        except Exception as e:
            debug_log(f"cpu stats error: {e}")
    if _init_nvml():
        try:
            util = pynvml.nvmlDeviceGetUtilizationRates(_NVML_HANDLE)
            mem = pynvml.nvmlDeviceGetMemoryInfo(_NVML_HANDLE)
            stats["gpu_percent"] = util.gpu
            stats["gpu_mem_used"] = mem.used / (1024 ** 3)
            stats["gpu_mem_total"] = mem.total / (1024 ** 3)
            if gaming.get("show_gpu_temp", True):
                stats["gpu_temp"] = pynvml.nvmlDeviceGetTemperature(_NVML_HANDLE, pynvml.NVML_TEMPERATURE_GPU)
            if gaming.get("show_gpu_power", False):
                stats["gpu_power"] = round(pynvml.nvmlDeviceGetPowerUsage(_NVML_HANDLE) / 1000, 1)
        except Exception as e:
            debug_log(f"gpu stats error: {e}")
    return stats


def _draw_bar(draw, x, y, width, height, fraction, color):
    fraction = max(0.0, min(1.0, fraction))
    draw.rounded_rectangle((x, y, x + width, y + height), radius=height // 2, outline=(70, 70, 80), width=1)
    fill_w = int(width * fraction)
    if fill_w > 2:
        draw.rounded_rectangle((x, y, x + fill_w, y + height), radius=height // 2, fill=color)


def build_gaming_stats_image(rt, stats):
    gaming = rt.get("gaming", {})
    accent = hex_to_rgb(gaming.get("accent_color", "#ff5a3c"), (255, 90, 60))
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    _header(draw, "Gaming")

    if gaming.get("show_process_name", True) and stats.get("process"):
        draw.text((14, 56), stats["process"][:26], font=_font(14), fill=accent)

    y = 78
    draw.text((14, y), "CPU", font=_font(13), fill=(170, 170, 180))
    draw.text((14, y + 16), f"{stats['cpu_percent']:.0f}%", font=_font(34), fill=(255, 255, 255))
    _draw_bar(draw, 90, y + 30, 132, 14, stats["cpu_percent"] / 100, accent)
    if stats.get("cpu_freq"):
        draw.text((14, y + 52), f"{stats['cpu_freq']} GHz  |  {stats['cpu_count']} Kerne", font=_font(12), fill=(150, 150, 160))

    draw.line((14, 150, 226, 150), fill=(60, 60, 70), width=1)

    y2 = 158
    draw.text((14, y2), "GPU", font=_font(13), fill=(170, 170, 180))
    if stats.get("gpu_percent") is not None:
        draw.text((14, y2 + 16), f"{stats['gpu_percent']:.0f}%", font=_font(34), fill=(255, 255, 255))
        _draw_bar(draw, 90, y2 + 30, 132, 14, stats["gpu_percent"] / 100, accent)
        detail = f"{stats['gpu_mem_used']:.1f} / {stats['gpu_mem_total']:.1f} GB"
        if stats.get("gpu_temp") is not None:
            detail += f"   {stats['gpu_temp']}\u00b0C"
        draw.text((14, y2 + 52), detail, font=_font(12), fill=(150, 150, 160))
        if stats.get("gpu_power") is not None:
            draw.text((14, y2 + 70), f"{stats['gpu_power']} W", font=_font(12), fill=(150, 150, 160))
    else:
        draw.text((14, y2 + 16), "n/a", font=_font(20), fill=(120, 120, 130))

    return img


# ---------------------------------------------------------------- Gaming v2
# Now-Gaming-Seite, Mikro-Hinweis, Warnungen, Pausen-Erinnerung, Session-Bilanz.

GAMING_SESSIONS_FILE = os.path.join(SCRIPT_DIR, "gaming_sessions.json")
GAME_COVER_CACHE_DIR = os.path.join(SCRIPT_DIR, "cache", "game_covers")
CUSTOM_GAME_COVER_DIR = os.path.join(SCRIPT_DIR, "spiele_cover")
_CURRENT_DISPLAY = {"file": None, "hash": None}
_GAME_INFO_CACHE = {}
_COVER_FAIL = {}


def upload_image_if_changed(rt, img, filename):
    """Laedt nur hoch, wenn sich Bild oder Seite gegenueber der aktuellen Anzeige geaendert haben (schont den Flash der Uhr)."""
    digest = hashlib.md5(img.convert("RGB").tobytes() + repr((_mic_key(rt), notify_key(rt))).encode()).hexdigest()
    if _CURRENT_DISPLAY["file"] == filename and _CURRENT_DISPLAY["hash"] == digest:
        return True
    ok = upload_image(rt, img, filename)
    if ok:
        _CURRENT_DISPLAY["file"] = filename
        _CURRENT_DISPLAY["hash"] = digest
    return ok


def _pretty_exe_name(exe):
    stem = os.path.splitext(exe)[0]
    stem = re.sub(r"[-_]+(win64|win32|shipping|x64|dx11|dx12|vulkan)\b", "", stem, flags=re.I)
    stem = re.sub(r"[-_.]+", " ", stem).strip()
    return stem[:1].upper() + stem[1:] if stem else exe


def _steam_lookup(exe_path):
    m = re.search(r"[\\/]steamapps[\\/]common[\\/]([^\\/]+)", exe_path or "", re.I)
    if not m:
        return None
    install_dir = m.group(1)
    steamapps = exe_path[:m.start()] + os.sep + "steamapps"
    try:
        for fn in os.listdir(steamapps):
            if not (fn.startswith("appmanifest_") and fn.endswith(".acf")):
                continue
            try:
                with open(os.path.join(steamapps, fn), "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read()
            except Exception:
                continue
            inst = re.search(r'"installdir"\s+"([^"]+)"', txt)
            if inst and inst.group(1).lower() == install_dir.lower():
                appid = re.search(r'"appid"\s+"(\d+)"', txt)
                name = re.search(r'"name"\s+"([^"]+)"', txt)
                return {"appid": appid.group(1) if appid else None, "name": name.group(1) if name else install_dir}
    except Exception as e:
        debug_log(f"steam lookup error: {e}")
    return {"appid": None, "name": install_dir}


def resolve_game_info(rt, info):
    pid = info.get("pid")
    exe = info.get("name") or "Spiel"
    cache_key = (pid, exe)
    if cache_key in _GAME_INFO_CACHE:
        return _GAME_INFO_CACHE[cache_key]
    exe_path = ""
    if psutil is not None:
        try:
            exe_path = psutil.Process(pid).exe()
        except Exception:
            pass
    steam = _steam_lookup(exe_path) if exe_path else None
    overrides = {k.lower(): v for k, v in (rt["gaming"].get("game_names") or {}).items()}
    name = overrides.get(exe.lower()) or (steam or {}).get("name") or _pretty_exe_name(exe)
    game = {"key": exe.lower(), "exe": exe, "name": name, "appid": (steam or {}).get("appid"), "path": exe_path}
    _GAME_INFO_CACHE[cache_key] = game
    debug_log(f"gaming: Spiel erkannt {name} ({exe}, appid={game['appid']})")
    return game


def _steam_roots(game):
    roots = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            roots.append(winreg.QueryValueEx(key, "SteamPath")[0].replace("/", os.sep))
    except Exception:
        pass
    m = re.search(r"[\\/]steamapps[\\/]", game.get("path") or "", re.I)
    if m:
        roots.append(game["path"][:m.start()])
    return [r for i, r in enumerate(roots) if r and r not in roots[:i]]


def _steam_local_cover(game):
    """Cover aus Steams lokalem Bibliothek-Cache (funktioniert auch fuer Demos und offline)."""
    appid = game.get("appid")
    preferred = ("library_header.jpg", "header.jpg", "library_header_german.jpg", "header_german.jpg", "library_hero.jpg")
    for root in _steam_roots(game):
        base = os.path.join(root, "appcache", "librarycache")
        folder = os.path.join(base, str(appid))
        found = {}
        if os.path.isdir(folder):
            for dirpath, _, files in os.walk(folder):
                for fn in files:
                    if fn.lower() in preferred and fn.lower() not in found:
                        found[fn.lower()] = os.path.join(dirpath, fn)
        flat = os.path.join(base, f"{appid}_header.jpg")
        if os.path.exists(flat):
            found.setdefault("header.jpg", flat)
        for name in preferred:
            if name in found:
                try:
                    return Image.open(found[name]).convert("RGB")
                except Exception as e:
                    debug_log(f"steam cover lokal {found[name]}: {e}")
    return None


def load_game_cover(rt, game):
    if not rt["gaming"].get("show_cover", True):
        return None
    stem = os.path.splitext(game["exe"])[0]
    for base in filter(None, [stem, game.get("appid")]):
        for ext in (".jpg", ".jpeg", ".png", ".webp"):
            p = os.path.join(CUSTOM_GAME_COVER_DIR, base + ext)
            if os.path.exists(p):
                try:
                    return ImageOps.exif_transpose(Image.open(p)).convert("RGB")
                except Exception as e:
                    debug_log(f"cover {p}: {e}")
    appid = game.get("appid")
    if not appid:
        return None
    local = _steam_local_cover(game)
    if local is not None:
        return local
    cached = os.path.join(GAME_COVER_CACHE_DIR, f"{appid}.jpg")
    if os.path.exists(cached):
        try:
            return Image.open(cached).convert("RGB")
        except Exception:
            pass
    if time.time() - _COVER_FAIL.get(appid, 0) < 6 * 3600:
        return None
    urls = [
        f"https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{appid}/header.jpg",
        f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/header.jpg",
        f"https://cdn.akamai.steamstatic.com/steam/apps/{appid}/header.jpg",
    ]
    for url in urls:
        try:
            resp = requests.get(url, timeout=8)
            if resp.status_code == 200 and resp.content:
                img = Image.open(io.BytesIO(resp.content)).convert("RGB")
                os.makedirs(GAME_COVER_CACHE_DIR, exist_ok=True)
                img.save(cached, "JPEG", quality=92)
                return img
        except Exception as e:
            debug_log(f"steam cover {url}: {e}")
    _COVER_FAIL[appid] = time.time()
    return None


def read_rtss_fps(pid, exe_name=None):
    """Liest FPS aus dem Shared Memory von RivaTuner Statistics Server (nur lesen, nichts anlegen)."""
    try:
        k32 = windll.kernel32
        k32.OpenFileMappingW.restype = ctypes.c_void_p
        k32.OpenFileMappingW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
        k32.MapViewOfFile.restype = ctypes.c_void_p
        k32.MapViewOfFile.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_size_t]
        k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
    except Exception:
        return None
    handle = k32.OpenFileMappingW(0x0004, 0, "RTSSSharedMemoryV2")
    if not handle:
        return None
    view = None
    try:
        view = k32.MapViewOfFile(handle, 0x0004, 0, 0, 0)
        if not view:
            return None
        sig, ver, entry_size, arr_off, arr_size = struct.unpack("<5I", ctypes.string_at(view, 20))
        if sig != 0x52545353 or ver < 0x00020000 or entry_size < 284:
            return None
        fallback = None
        target = (exe_name or "").lower()
        for i in range(min(arr_size, 256)):
            raw = ctypes.string_at(view + arr_off + i * entry_size, 284)
            e_pid = struct.unpack_from("<I", raw, 0)[0]
            if not e_pid:
                continue
            t0, t1, frames, frametime = struct.unpack_from("<4I", raw, 268)
            if t1 <= t0 or frames == 0:
                continue
            fps = 1000.0 * frames / (t1 - t0)
            result = {"fps": fps, "frametime_ms": frametime / 1000.0 if frametime else None}
            if e_pid == pid:
                return result
            path = raw[4:264].split(b"\0", 1)[0].decode("mbcs", "ignore").lower()
            if target and path.endswith(target):
                fallback = result
        return fallback
    except Exception as e:
        debug_log(f"rtss read error: {e}")
        return None
    finally:
        if view:
            k32.UnmapViewOfFile(view)
        k32.CloseHandle(handle)


def mic_is_muted():
    """True/False fuer das Windows-Standardmikrofon, None wenn unbekannt (pycaw fehlt o. ae.).
    Laeuft im COM-Thread von mic_overlay: comtypes-Objekte im Hauptthread fuehrten zu
    Heap-Abstuerzen 0xC0000374 (21./22./23.11.)."""
    def job():
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        dev = AudioUtilities.GetMicrophone()
        if dev is None:
            return None
        vol = getattr(dev, "EndpointVolume", None)
        iface = None
        if vol is None:
            iface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            vol = cast(iface, POINTER(IAudioEndpointVolume))
        res = bool(vol.GetMute())
        del vol, iface, dev
        return res
    try:
        import mic_overlay
        return mic_overlay._run_in_com(job, timeout=5.0)
    except ImportError:
        return None
    except Exception as e:
        debug_log(f"mic status error: {e}")
        return None


def _fmt_duration(seconds):
    minutes = int(seconds // 60)
    return f"{minutes // 60}:{minutes % 60:02d} h"


class GamingSession:
    def __init__(self, game):
        self.game = game
        self.start = time.time()
        self.fps = []
        self.gpu_temp_max = None
        self.gpu_load = []
        self.cpu_load = []
        self.vram_max = None
        self.cond_since = {}
        self.last_warned = {}
        self.breaks_shown = 0

    def add(self, stats, fps):
        if fps and fps.get("fps"):
            self.fps.append(fps["fps"])
        t = stats.get("gpu_temp")
        if t is not None:
            self.gpu_temp_max = t if self.gpu_temp_max is None else max(self.gpu_temp_max, t)
        if stats.get("gpu_percent") is not None:
            self.gpu_load.append(stats["gpu_percent"])
        if stats.get("cpu_percent") is not None:
            self.cpu_load.append(stats["cpu_percent"])
        if stats.get("gpu_mem_used") is not None:
            self.vram_max = max(self.vram_max or 0, stats["gpu_mem_used"])

    def check_warnings(self, gaming, stats, fps, now):
        if not gaming.get("warnings_enabled", True):
            return None
        checks = []
        t, lim = stats.get("gpu_temp"), gaming.get("warn_gpu_temp_c", 85)
        if lim and t is not None and t >= lim:
            checks.append(("gpu_temp", f"GPU {t:.0f} °C", f"über {lim} °C"))
        ram, lim = stats.get("ram_percent"), gaming.get("warn_ram_percent", 92)
        if lim and ram is not None and ram >= lim:
            checks.append(("ram", f"RAM {ram:.0f} %", f"über {lim} %"))
        if stats.get("gpu_mem_used") is not None and stats.get("gpu_mem_total"):
            vram = stats["gpu_mem_used"] / stats["gpu_mem_total"] * 100
            lim = gaming.get("warn_vram_percent", 95)
            if lim and vram >= lim:
                checks.append(("vram", f"VRAM {vram:.0f} %", f"über {lim} %"))
        lim = gaming.get("warn_fps_below", 0)
        if lim and fps and fps.get("fps") is not None and fps["fps"] < lim:
            checks.append(("fps", f"{fps['fps']:.0f} FPS", f"unter {lim} FPS"))
        keys = {c[0] for c in checks}
        for k in list(self.cond_since):
            if k not in keys:
                del self.cond_since[k]
        hold = gaming.get("warn_hold_seconds", 10)
        cooldown = gaming.get("warn_cooldown_minutes", 5) * 60
        for key, title, sub in checks:
            since = self.cond_since.setdefault(key, now)
            if now - since >= hold and now - self.last_warned.get(key, 0) >= cooldown:
                self.last_warned[key] = now
                return {"key": key, "title": title, "sub": f"seit {int(now - since)} s {sub}"}
        return None

    def break_due(self, gaming, now):
        if not gaming.get("break_reminder", True):
            return False
        first = gaming.get("break_after_minutes", 120) * 60
        repeat = max(1, gaming.get("break_repeat_minutes", 60)) * 60
        due_at = self.start + first + self.breaks_shown * repeat
        if now >= due_at:
            self.breaks_shown += 1
            return True
        return False

    def summary(self):
        s = {
            "game": self.game["name"], "exe": self.game["exe"],
            "start": datetime.fromtimestamp(self.start).strftime("%Y-%m-%d %H:%M"),
            "duration_s": int(time.time() - self.start),
            "gpu_temp_max": self.gpu_temp_max,
            "gpu_load_avg": round(sum(self.gpu_load) / len(self.gpu_load)) if self.gpu_load else None,
            "cpu_load_avg": round(sum(self.cpu_load) / len(self.cpu_load)) if self.cpu_load else None,
            "vram_max_gb": round(self.vram_max, 1) if self.vram_max else None,
            "fps_avg": None, "fps_low": None,
        }
        if len(self.fps) >= 5:
            ordered = sorted(self.fps)
            s["fps_avg"] = round(sum(ordered) / len(ordered))
            s["fps_low"] = round(ordered[int(len(ordered) * 0.05)])
        return s


def save_gaming_session(summary):
    try:
        data = []
        if os.path.exists(GAMING_SESSIONS_FILE):
            with open(GAMING_SESSIONS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        data.append(summary)
        with open(GAMING_SESSIONS_FILE, "w", encoding="utf-8") as f:
            json.dump(data[-2000:], f, ensure_ascii=False, indent=1)
    except Exception as e:
        debug_log(f"session save error: {e}")


def _fit_font(draw, text, max_width, start, minimum, bold=True):
    size = start
    while size > minimum and draw.textlength(text, font=_font(size, bold)) > max_width:
        size -= 1
    return _font(size, bold)


def draw_mic_banner(img):
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 240, 52), fill=(200, 28, 36))
    # kleines Mikrofon-Symbol, durchgestrichen
    draw.rounded_rectangle((20, 11, 32, 30), radius=6, outline=(255, 255, 255), width=3)
    draw.arc((14, 18, 38, 38), start=0, end=180, fill=(255, 255, 255), width=3)
    draw.line((26, 38, 26, 44), fill=(255, 255, 255), width=3)
    draw.line((14, 44, 40, 8), fill=(255, 255, 255), width=3)
    draw.text((132, 27), "MIC AUS", font=_font(30, bold=True), fill=(255, 255, 255), anchor="mm")
    return _protect(img, (0, 0, 240, 53), "warn")


def build_now_gaming_image(rt, game, session, cover, footer_right):
    gaming = rt["gaming"]
    accent = hex_to_rgb(gaming.get("accent_color", "#ff5a3c"), (255, 90, 60))
    white = _white(rt)
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    banner_h = 112
    if cover is not None:
        banner = ImageOps.fit(cover, (240, banner_h), method=Image.LANCZOS, centering=(0.5, 0.4))
        img.paste(banner, (0, 0))
        shade = Image.new("L", (240, banner_h), 0)
        sd = ImageDraw.Draw(shade)
        for y in range(banner_h - 36, banner_h):
            sd.line((0, y, 240, y), fill=int(255 * (y - (banner_h - 36)) / 36))
        img.paste(Image.new("RGB", (240, banner_h), BG_COLOR), (0, 0), shade)
        _protect(img, (0, 0, 240, banner_h))
    else:
        draw0 = ImageDraw.Draw(img)
        dark = tuple(int(c * 0.28) for c in accent)
        for y in range(banner_h):
            f = 1 - y / banner_h
            draw0.line((0, y, 240, y), fill=tuple(int(c * f) for c in dark))
        draw0.text((120, 50), "NOW GAMING", font=_font(20, bold=True), fill=accent, anchor="mm")
    draw = ImageDraw.Draw(img)
    name_font = _fit_font(draw, game["name"], 212, 22, 13)
    draw.text((120, 128), game["name"], font=name_font, fill=accent, anchor="mm")
    draw.text((120, 170), datetime.now().strftime("%H:%M"), font=_font(56, bold=True), fill=white, anchor="mm")
    draw.line((14, 203, 226, 203), fill=(55, 55, 65), width=1)
    draw.text((14, 218), _fmt_duration(time.time() - session.start), font=_font(16), fill=(170, 170, 180), anchor="lm")
    if footer_right:
        draw.text((226, 218), footer_right, font=_font(16, bold=True), fill=(200, 200, 205), anchor="rm")
    return img


def build_gaming_warning_image(rt, game, warn):
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    color = (230, 60, 40) if warn["key"] in ("gpu_temp", "ram", "vram") else (240, 160, 30)
    draw.rectangle((0, 0, 240, 58), fill=color)
    draw.text((120, 30), "WARNUNG", font=_font(28, bold=True), fill=(255, 255, 255), anchor="mm")
    draw.text((120, 112), warn["title"], font=_fit_font(draw, warn["title"], 220, 40, 20), fill=color, anchor="mm")
    draw.text((120, 158), warn["sub"], font=_font(16), fill=(210, 210, 215), anchor="mm")
    draw.text((120, 212), game["name"], font=_fit_font(draw, game["name"], 212, 14, 10, bold=False), fill=(130, 130, 140), anchor="mm")
    return _skip_theme(img)


def build_break_image(rt, game, session):
    teal = (80, 200, 190)
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    _header(draw, "Gaming")
    draw.text((120, 92), "Pause?", font=_font(46, bold=True), fill=teal, anchor="mm")
    draw.text((120, 138), f"{_fmt_duration(time.time() - session.start)} gespielt", font=_font(20, bold=True), fill=_white(rt), anchor="mm")
    draw.text((120, 176), "Kurz aufstehen, trinken,", font=_font(15), fill=(160, 160, 170), anchor="mm")
    draw.text((120, 196), "Augen entspannen.", font=_font(15), fill=(160, 160, 170), anchor="mm")
    return img


def build_session_summary_image(rt, summary):
    gaming = rt["gaming"]
    accent = hex_to_rgb(gaming.get("accent_color", "#ff5a3c"), (255, 90, 60))
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    _header(draw, "Session")
    draw.text((14, 58), summary["game"], font=_fit_font(draw, summary["game"], 212, 18, 11), fill=accent)
    rows = [("Dauer", _fmt_duration(summary["duration_s"]))]
    if summary.get("fps_avg") is not None:
        rows.append(("Ø FPS", str(summary["fps_avg"])))
        rows.append(("FPS tief (5 %)", str(summary["fps_low"])))
    if summary.get("gpu_temp_max") is not None:
        rows.append(("GPU max", f"{summary['gpu_temp_max']:.0f} °C"))
    if summary.get("gpu_load_avg") is not None:
        rows.append(("Ø GPU-Last", f"{summary['gpu_load_avg']} %"))
    if summary.get("cpu_load_avg") is not None:
        rows.append(("Ø CPU-Last", f"{summary['cpu_load_avg']} %"))
    y = 92
    for label, value in rows[:6]:
        draw.text((14, y), label, font=_font(15), fill=(150, 150, 160), anchor="lm")
        draw.text((226, y), value, font=_font(18, bold=True), fill=_white(rt), anchor="rm")
        y += 24
    return img


def _footer_value(gaming, stats, fps):
    if fps and fps.get("fps"):
        return f"{fps['fps']:.0f} FPS"
    if gaming.get("show_gpu_temp", True) and stats.get("gpu_temp") is not None:
        return f"GPU {stats['gpu_temp']:.0f}°C"
    return ""


GAMING_CHECKPOINT_FILE = os.path.join(SCRIPT_DIR, "gaming_session_laufend.json")


def write_gaming_checkpoint(session):
    """Laufende Session zwischenspeichern, damit sie bei Absturz oder Herunterfahren nicht verloren geht."""
    try:
        data = session.summary()
        data["checkpoint"] = True
        tmp = GAMING_CHECKPOINT_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, GAMING_CHECKPOINT_FILE)
    except Exception as e:
        debug_log(f"checkpoint error: {e}")


def clear_gaming_checkpoint():
    try:
        if os.path.exists(GAMING_CHECKPOINT_FILE):
            os.remove(GAMING_CHECKPOINT_FILE)
    except Exception as e:
        debug_log(f"checkpoint clear error: {e}")


def recover_gaming_checkpoint():
    """Beim Start: eine nicht sauber beendete Session aus dem Zwischenspeicher uebernehmen."""
    try:
        if not os.path.exists(GAMING_CHECKPOINT_FILE):
            return
        with open(GAMING_CHECKPOINT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        data.pop("checkpoint", None)
        data["recovered"] = True
        save_gaming_session(data)
        debug_log(f"gaming: unterbrochene Session wiederhergestellt {data.get('game')} {data.get('duration_s')} s")
    except Exception as e:
        debug_log(f"checkpoint recover error: {e}")
    clear_gaming_checkpoint()


def load_gaming_sessions():
    try:
        with open(GAMING_SESSIONS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def gaming_week_stats(gaming, ref=None, sessions=None):
    """Summen der laufenden Kalenderwoche (Mo-So) plus Vorwoche zum Vergleich."""
    ref = ref or datetime.now()
    monday = (ref - timedelta(days=ref.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    next_monday = monday + timedelta(days=7)
    prev_monday = monday - timedelta(days=7)
    min_s = float(gaming.get("week_min_session_minutes", 3)) * 60
    days = [0] * 7
    games = {}
    total = prev = count = 0
    longest = None
    for s in (sessions if sessions is not None else load_gaming_sessions()):
        try:
            start = datetime.strptime(s["start"], "%Y-%m-%d %H:%M")
            dur = int(s.get("duration_s") or 0)
        except Exception:
            continue
        if dur < min_s:
            continue
        if monday <= start < next_monday:
            days[start.weekday()] += dur
            name = s.get("game") or s.get("exe") or "?"
            games[name] = games.get(name, 0) + dur
            total += dur
            count += 1
            if not longest or dur > longest["duration_s"]:
                longest = s
        elif prev_monday <= start < monday:
            prev += dur
    top = sorted(games.items(), key=lambda kv: kv[1], reverse=True)
    return {
        "week": ref.isocalendar()[1], "monday": monday, "total_s": total, "prev_s": prev,
        "days": days, "top": top, "sessions": count, "longest": longest, "today": ref.weekday(),
    }


def _hm(seconds):
    minutes = int(seconds // 60)
    return f"{minutes // 60}:{minutes % 60:02d}"


def build_gaming_week_image(rt, stats):
    gaming = rt["gaming"]
    accent = hex_to_rgb(gaming.get("accent_color", "#ff5a3c"), (255, 90, 60))
    white = _white(rt)
    grey = (150, 150, 160)
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    sunday = stats["monday"] + timedelta(days=6)
    draw.text((14, 12), f"KW {stats['week']} · GAMING", font=_font(16, bold=True), fill=accent)
    draw.text((226, 14), f"{stats['monday']:%d.%m.}–{sunday:%d.%m.}", font=_font(12), fill=grey, anchor="ra")

    draw.text((14, 40), f"{_hm(stats['total_s'])} h", font=_font(38, bold=True), fill=white)
    diff = stats["total_s"] - stats["prev_s"]
    if stats["prev_s"] > 0 and abs(diff) >= 60:
        up = diff > 0
        tx, ty = 150, 58
        if up:
            draw.polygon([(tx, ty + 9), (tx + 10, ty + 9), (tx + 5, ty)], fill=grey)
        else:
            draw.polygon([(tx, ty), (tx + 10, ty), (tx + 5, ty + 9)], fill=grey)
        draw.text((226, 64), f"{_hm(abs(diff))} h", font=_font(15, bold=True), fill=(190, 190, 198), anchor="rm")
        draw.text((226, 82), "zur Vorwoche", font=_font(11), fill=(110, 110, 120), anchor="rm")
    elif stats["prev_s"] == 0:
        draw.text((226, 64), f"{stats['sessions']} Session" + ("s" if stats["sessions"] != 1 else ""),
                  font=_font(13), fill=grey, anchor="rm")

    # Balken pro Wochentag
    top_y, base_y = 96, 158
    max_day = max(stats["days"]) or 1
    labels = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
    col_w = 212 / 7
    for i, secs in enumerate(stats["days"]):
        cx = int(14 + col_w * i + col_w / 2)
        color = accent if i == stats["today"] else (95, 95, 108)
        if secs > 0:
            h = max(4, int((base_y - top_y) * secs / max_day))
            draw.rounded_rectangle((cx - 9, base_y - h, cx + 9, base_y), radius=3, fill=color)
        else:
            draw.ellipse((cx - 2, base_y - 4, cx + 2, base_y), fill=(60, 60, 70))
        draw.text((cx, base_y + 10), labels[i], font=_font(11, bold=(i == stats["today"])),
                  fill=white if i == stats["today"] else grey, anchor="mm")

    draw.line((14, 178, 226, 178), fill=(55, 55, 65), width=1)
    n = max(1, min(3, int(gaming.get("week_top_games", 3))))
    y = 192
    for rank, (name, secs) in enumerate(stats["top"][:n], start=1):
        value = f"{_hm(secs)} h"
        vw = draw.textlength(value, font=_font(14, bold=True))
        draw.text((14, y), str(rank), font=_font(13, bold=True), fill=accent if rank == 1 else grey, anchor="lm")
        name_font = _fit_font(draw, name, 212 - 16 - vw - 10, 14, 13, bold=False)
        shown, limit = name, 212 - 16 - vw - 10
        if draw.textlength(shown, font=name_font) > limit:
            while len(shown) > 3 and draw.textlength(shown + "…", font=name_font) > limit:
                shown = shown[:-1]
            shown = shown.rstrip() + "…"
        draw.text((30, y), shown, font=name_font, fill=white, anchor="lm")
        draw.text((226, y), value, font=_font(14, bold=True), fill=white, anchor="rm")
        y += 17
    if not stats["top"]:
        draw.text((120, 205), "Noch keine Spielzeit diese Woche", font=_font(13), fill=grey, anchor="mm")
    return img


def handle_gaming_priority(rt):
    gaming = rt.get("gaming", {})
    if not gaming.get("enabled", True):
        return False
    active, info = detect_game_active(rt)
    if not active:
        return False
    if not gaming.get("priority_over_music", True) and rt["music"].get("priority", True) and get_now_playing(rt):
        return False

    game = resolve_game_info(rt, info)
    session = GamingSession(game)
    cover = load_game_cover(rt, game)
    last_active = time.time()
    last_stats = {}
    footer = {"text": "", "at": 0.0}
    overlay_until = 0.0
    alt = {"page": "now", "at": time.time()}
    show_summary = True
    last_checkpoint = time.time()

    while True:
        heartbeat("gaming")
        rt = get_runtime(load_config())
        handle_resume(rt)
        apply_brightness(rt)
        mic_tick(rt)
        gaming = rt.get("gaming", {})
        if not gaming.get("enabled", True):
            show_summary = False
            break
        if not is_clock_reachable(rt):
            time.sleep(5)
            continue
        now = time.time()
        active, new_info = detect_game_active(rt)
        if active:
            last_active = now
            info = new_info
            new_game = resolve_game_info(rt, info)
            if new_game["key"] != session.game["key"]:
                save_gaming_session(session.summary())
                clear_gaming_checkpoint()
                game, session = new_game, GamingSession(new_game)
                cover = load_game_cover(rt, game)
        elif now - last_active > gaming.get("exit_grace_seconds", 20):
            break
        if not gaming.get("priority_over_music", True) and rt["music"].get("priority", True) and get_now_playing(rt):
            show_summary = False
            break

        stats = collect_performance_stats(rt, info) if active else last_stats
        last_stats = stats
        fps = read_rtss_fps(info["pid"], info["name"]) if active and gaming.get("rtss_enabled", True) else None
        if active:
            session.add(stats, fps)
        _WIDGET["game"] = {"name": game.get("name") or game.get("key"), "start": session.start, "at": time.time(),
                           "fps": (fps or {}).get("fps"), "accent": gaming.get("accent_color", "#ff5a3c"),
                           "stats": {k: stats.get(k) for k in ("cpu_percent", "ram_percent", "gpu_percent", "gpu_temp",
                                                               "gpu_mem_used", "gpu_mem_total", "gpu_power")}}
        widget_state_tick(rt)
        if now - last_checkpoint >= float(gaming.get("checkpoint_minutes", 5)) * 60:
            write_gaming_checkpoint(session)
            last_checkpoint = now
        stream = is_stream_backend(rt)
        poll = float(gaming.get("stream_poll_seconds", 1) if stream else gaming.get("poll_seconds", 3))

        if now < overlay_until:
            time.sleep(poll)
            continue

        muted = mic_is_muted() if gaming.get("mic_warning", True) and not mic_overlay_on(rt) else None
        warn = session.check_warnings(gaming, stats, fps, now)
        if warn:
            debug_log(f"gaming warnung: {warn['title']} {warn['sub']}")
            img = build_gaming_warning_image(rt, game, warn)
            if muted:
                draw_mic_banner(img)
            upload_image_if_changed(rt, img, "gaming_alert.jpg")
            overlay_until = now + gaming.get("warn_show_seconds", 8)
            time.sleep(poll)
            continue
        if session.break_due(gaming, now):
            img = build_break_image(rt, game, session)
            upload_image_if_changed(rt, img, "gaming_alert.jpg")
            overlay_until = now + gaming.get("break_show_seconds", 15)
            time.sleep(poll)
            continue

        mode = gaming.get("display_mode", "now_gaming")
        if mode == "alternate" and now - alt["at"] >= gaming.get("alternate_seconds", 15):
            alt = {"page": "stats" if alt["page"] == "now" else "now", "at": now}
        page = "stats" if mode == "stats" or (mode == "alternate" and alt["page"] == "stats") else "now"
        if page == "stats":
            img = build_gaming_stats_image(rt, stats)
            filename = "gaming.jpg"
        else:
            refresh = gaming.get("stream_footer_refresh_seconds", 1) if stream else gaming.get("footer_refresh_seconds", 30)
            if now - footer["at"] >= refresh:
                footer = {"text": _footer_value(gaming, stats, fps), "at": now}
            img = build_now_gaming_image(rt, game, session, cover, footer["text"])
            filename = "now_gaming.jpg"
        if muted:
            draw_mic_banner(img)
        upload_image_if_changed(rt, img, filename)
        _sleep_with_mic(rt, poll)

    summary = session.summary()
    save_gaming_session(summary)
    clear_gaming_checkpoint()
    debug_log(f"gaming: Session beendet {summary}")
    cmt_job = None
    cl = rt.get("claude") or {}
    if (show_summary and cl.get("comment_enabled") and cl.get("gaming_comment", True)
            and summary["duration_s"] >= gaming.get("summary_min_minutes", 5) * 60):
        facts, info = gaming_comment_facts(rt, summary)
        cmt_job = context_comment_async(rt, "gaming", facts, info)
    if (show_summary and gaming.get("session_summary", True)
            and summary["duration_s"] >= gaming.get("summary_min_minutes", 5) * 60):
        if upload_image_if_changed(rt, build_session_summary_image(rt, summary), "gaming_summary.jpg"):
            if sleep_interruptible(int(gaming.get("summary_seconds", 120))):
                return True
    # Wochenbilanz direkt nach dem Spielen
    if (show_summary and gaming.get("week_summary", True)
            and summary["duration_s"] >= float(gaming.get("week_min_session_minutes", 3)) * 60):
        try:
            week = gaming_week_stats(gaming)
            if week["total_s"] > 0 and upload_image_if_changed(rt, build_gaming_week_image(rt, week), "gaming_week.jpg"):
                if sleep_interruptible(int(gaming.get("week_seconds", 60))):
                    return True
        except Exception as e:
            debug_log(f"week summary error: {e}")
    if cmt_job:
        show_context_comment(rt, cmt_job, "Gaming", int(cl.get("comment_seconds", 12)))
    return True


# ---------------------------------------------------------------- Abwesenheit & Uhr-Suche

_AWAY = {"active": False, "reason": "", "lock_checked": 0.0, "locked": False, "mode": None}
_DISCOVER = {"failures": 0, "last_scan": 0.0}


def get_idle_seconds():
    """Sekunden seit der letzten Maus-/Tastatureingabe (Windows)."""
    try:
        info = LASTINPUTINFO()
        info.cbSize = sizeof(LASTINPUTINFO)
        if windll.user32.GetLastInputInfo(byref(info)):
            return max(0.0, (windll.kernel32.GetTickCount() - info.dwTime) / 1000.0)
    except Exception:
        pass
    return 0.0


def is_pc_locked():
    """Gesperrter Bildschirm: dann laeuft LogonUI.exe. Ergebnis 5 s gecacht (Prozessliste ist teuer)."""
    now = time.time()
    if now - _AWAY["lock_checked"] < 5:
        return _AWAY["locked"]
    locked = False
    if psutil is not None:
        try:
            locked = any((p.info.get("name") or "").lower() == "logonui.exe"
                         for p in psutil.process_iter(["name"]))
        except Exception:
            locked = False
    _AWAY.update(lock_checked=now, locked=locked)
    return locked


def away_reason(rt):
    d = rt["device"]
    if not d.get("away_enabled", True):
        return ""
    if d.get("away_on_lock", True) and is_pc_locked():
        return "gesperrt"
    idle_min = float(d.get("away_idle_minutes", 20) or 0)
    if idle_min > 0 and get_idle_seconds() >= idle_min * 60:
        # Wer Musik hoert, ist oft nur nicht am PC - Musik bleibt dann sichtbar
        if rt["music"].get("priority", True) and get_now_playing(rt):
            return ""
        return "inaktiv"
    return ""


def away_wanted(rt):
    return bool(away_reason(rt))


def away_blocks_rotation(rt):
    """Im Modus 'dim' laeuft die Rotation gedimmt weiter, sonst uebernimmt handle_away."""
    return rt["device"].get("away_mode", "clock") != "dim" and away_wanted(rt)


def _clock_get(rt, query, timeout=5):
    if widget_only(rt):
        return True
    try:
        requests.get(f"{rt['base_url']}/set?{query}", timeout=timeout)
        return True
    except Exception:
        return False


def enter_away(rt, reason):
    d = rt["device"]
    mode = d.get("away_mode", "clock")
    _AWAY.update(active=True, reason=reason, mode=mode)
    debug_log(f"Abwesend ({reason}) -> Modus {mode}")
    if is_stream_backend(rt):
        mode = "dark" if mode == "clock" else mode
    if mode == "clock":
        _clock_get(rt, f"theme={int(d.get('away_theme', 1))}")
    elif mode == "dark":
        upload_image(rt, Image.new("RGB", IMG_SIZE, BG_COLOR), "away.jpg")
    apply_brightness(rt, force=True)


def mic_away_tick(rt):
    """Abwesend mit eingebauter Uhr: Beim Einstecken kurz auf Bild umschalten, danach zurueck."""
    d = rt["device"]
    if _AWAY.get("mode") != "clock" or is_stream_backend(rt):
        return
    want = bool((rt.get("mic_overlay") or {}).get("away_notice", True)) and bool(mic_state(rt).get("notice"))
    if want and not _MIC["away_shown"]:
        _clock_get(rt, f"theme={int(d.get('home_theme', 3))}")
        upload_image(rt, Image.new("RGB", IMG_SIZE, BG_COLOR), "away_mic.jpg")
        _MIC["away_shown"] = True
    elif not want and _MIC["away_shown"]:
        _clock_get(rt, f"theme={int(d.get('away_theme', 1))}")
        _MIC["away_shown"] = False


def leave_away(rt):
    d = rt["device"]
    mode = _AWAY.get("mode")
    _AWAY.update(active=False, reason="", mode=None)
    debug_log("Zurueck am PC")
    if mode == "clock" and not is_stream_backend(rt):
        _clock_get(rt, f"theme={int(d.get('home_theme', 3))}")
    _CURRENT_DISPLAY["file"] = None
    _CURRENT_DISPLAY["hash"] = None
    apply_brightness(rt, force=True)


def handle_away(rt):
    """Laeuft, solange der PC gesperrt/inaktiv ist. True = Abwesenheit wurde behandelt."""
    reason = away_reason(rt)
    if not reason:
        if _AWAY["active"]:
            leave_away(rt)
        return False
    if _AWAY["active"] and _AWAY.get("mode") == "dim":
        return False  # gedimmte Rotation laeuft normal weiter
    enter_away(rt, reason)
    if rt["device"].get("away_mode", "clock") == "dim":
        return False
    while True:
        heartbeat("abwesend")
        _sleep_with_mic(rt, 2)
        rt = get_runtime(load_config())
        mic_away_tick(rt)
        if not away_reason(rt):
            _MIC["away_shown"] = False
            leave_away(rt)
            return True
        if rt["gaming"].get("enabled", True) and detect_game_active(rt)[0]:
            leave_away(rt)
            return True


def _local_ipv4():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except Exception:
        return None


def identify_clock(ip, timeout=1.5):
    """Liefert z. B. {'m': 'SmallTV-Ultra', 'v': 'Ultra-V9.0.xx'} wenn unter der IP eine GeekMagic-Uhr antwortet.
    Original-Firmware: /v.json. Firmware „SmartClock Control“ (2.x): /version.json + /app.json (brt, gmtOffset).
    Eigene Stream-Firmware: /status mit "firmware": "smartclock-stream x.y.z". Ergebnis traegt das passende 'backend'."""
    try:
        resp = requests.get(f"http://{ip}/status", timeout=timeout)
        if resp.ok:
            fw = str(resp.json().get("firmware", ""))
            if fw.startswith("smartclock-stream"):
                return {"m": "SmartClock Stream", "v": fw.split(" ")[-1], "backend": "stream"}
    except Exception:
        pass
    try:
        resp = requests.get(f"http://{ip}/v.json", timeout=timeout)
        if resp.ok:
            data = resp.json()
            text = json.dumps(data).lower()
            if "smalltv" in text or "geekmagic" in text or "ultra" in text:
                return dict(data, backend="stock") if isinstance(data, dict) else {"m": "SmallTV", "backend": "stock"}
    except Exception:
        pass
    try:
        ver = requests.get(f"http://{ip}/version.json", timeout=timeout).json()
        app = requests.get(f"http://{ip}/app.json", timeout=timeout).json()
        if isinstance(ver, dict) and "version" in ver and isinstance(app, dict) and "brt" in app and "gmtOffset" in app:
            return {"m": "SmartClock Control", "v": str(ver["version"]), "backend": "stock"}
    except Exception:
        pass
    return None


_FW = {"at": 0.0, "ip": None, "info": None}


def sync_backend(rt, every=600):
    """Firmware unter der bekannten IP erkennen und 'backend' passend setzen (z. B. nach dem Flashen der Stream-Firmware).
    Hoechstens alle 10 min und nach jeder Rueckkehr der Uhr. True = Config geaendert."""
    if widget_only(rt):
        return False
    now = time.time()
    if _FW["ip"] == rt["clock_ip"] and now - _FW["at"] < every:
        return False
    _FW.update(at=now, ip=rt["clock_ip"])
    info = identify_clock(rt["clock_ip"])
    if not info:
        return False
    _FW["info"] = info
    want, have = info.get("backend", "stock"), rt["device"].get("backend", "stock")
    if want == "stream":
        sync_clock_lang(rt["clock_ip"])
    if want != have:
        debug_log(f"Firmware erkannt: {info.get('m')} {info.get('v', '')} -> Betriebsart {have} -> {want}")
        return update_config_file("device", "backend", want)
    return False


def sync_clock_lang(ip):
    """Stream-Firmware: Sprache (ab 1.3) und Ort fuers Wetter ohne PC (ab 1.4, auf ~1 km gerundet) wie im PC-Programm."""
    lang = "en" if i18n and i18n.LANG == "en" else "de"
    try:
        st = requests.get(f"http://{ip}/status", timeout=2).json()
        if st.get("lang") and st["lang"] != lang:          # aeltere Firmware kennt kein "lang" -> nichts tun
            requests.get(f"http://{ip}/config?lang={lang}", timeout=2)
            debug_log(f"Uhr-Sprache -> {lang}")
        if "wx_on" in st:
            w = load_config().get("weather") or {}
            if w.get("latitude") is not None and w.get("longitude") is not None:
                lat, lon = round(float(w["latitude"]), 2), round(float(w["longitude"]), 2)
                if abs(float(st.get("lat") or 0) - lat) > 0.005 or abs(float(st.get("lon") or 0) - lon) > 0.005:
                    requests.get(f"http://{ip}/config?lat={lat:.2f}&lon={lon:.2f}", timeout=2)
                    debug_log("Uhr: Ort fuers Wetter ohne PC gesetzt")
    except Exception:
        pass


def discover_clock(current_ip=None, log=debug_log):
    """Sucht im eigenen /24-Netz nach der Uhr (Port 80 offen + /v.json bzw. /version.json). Gibt die IP oder None zurueck."""
    from concurrent.futures import ThreadPoolExecutor
    own = _local_ipv4()
    if not own:
        return None
    prefix = own.rsplit(".", 1)[0]
    hosts = [f"{prefix}.{i}" for i in range(1, 255) if f"{prefix}.{i}" != own]

    def probe(ip):
        try:
            with socket.create_connection((ip, 80), timeout=0.4):
                pass
        except OSError:
            return None
        return ip if identify_clock(ip) else None

    with ThreadPoolExecutor(max_workers=48) as pool:
        for ip in pool.map(probe, hosts):
            if ip:
                log(f"Uhr gefunden unter {ip}" + (f" (vorher {current_ip})" if current_ip and current_ip != ip else ""))
                return ip
    log(f"Uhr-Suche in {prefix}.0/24 ohne Treffer")
    return None


def maybe_rediscover(rt):
    """Nach mehreren Fehlversuchen die Uhr im Netz suchen und neue IP in die Config schreiben."""
    d = rt["device"]
    if not d.get("auto_discover", True):
        return False
    _DISCOVER["failures"] += 1
    if _DISCOVER["failures"] < int(d.get("discover_after_failures", 4)):
        return False
    if time.time() - _DISCOVER["last_scan"] < int(d.get("discover_interval_minutes", 10)) * 60:
        return False
    _DISCOVER["last_scan"] = time.time()
    ip = discover_clock(rt["clock_ip"])
    if ip and ip != rt["clock_ip"]:
        update_config_file("device", "clock_ip", ip)
        info = identify_clock(ip) or {}
        if info.get("backend") and info["backend"] != d.get("backend", "stock"):
            debug_log(f"Firmware an neuer IP: {info.get('m')} -> Betriebsart {info['backend']}")
            update_config_file("device", "backend", info["backend"])
        _DISCOVER["failures"] = 0
        _FW["at"] = 0.0
        return True
    return False


# ---------------------------------------------------------------- Regenalarm

_RAIN_ALARM = {"last": 0.0}


def rain_alarm_info(rt, weather):
    """Liefert {'start', 'minutes', 'mm_h', 'slots'} wenn es gerade trocken ist, aber innerhalb der
    Vorwarnzeit Regen einsetzt. Open-Meteo-15-min-Werte gelten fuer die vorangehenden 15 Minuten."""
    w = rt["weather"]
    thr = float(w.get("rain_threshold_mm", 0.1))
    lead = max(5, int(w.get("rain_alarm_minutes", 15)))
    now = datetime.now()
    if (weather.get("precip_now") or 0) >= thr:
        return None
    slots = [m for m in weather.get("minutely", []) if m["time"] > now]
    if not slots:
        return None
    if slots[0]["mm"] >= thr and slots[0]["time"] - now <= timedelta(minutes=15):
        return None  # regnet bereits bzw. im laufenden Intervall
    for m in slots:
        start = max(now, m["time"] - timedelta(minutes=15))
        if start > now + timedelta(minutes=lead):
            break
        if m["mm"] >= thr:
            return {"start": start, "minutes": max(1, int((start - now).total_seconds() // 60)),
                    "mm_h": round(m["mm"] * 4, 1), "slots": slots[:12]}
    return None


STATION_FILE = os.path.join(SCRIPT_DIR, "cache", "station_aktuell.json")
_PRESSURE_ALARM = {"last": 0.0}


def station_data(rt, max_age=600):
    """Werte der lokalen Wetterstation, die das Desktop-Widget ablegt - oder None (keine Station, Widget aus, zu alt)."""
    if not rt["weather"].get("station_on_clock", True):
        return None
    d = _read_json_cache(STATION_FILE)
    try:
        if isinstance(d, dict) and time.time() - float(d.get("t") or 0) <= max_age:
            return d
    except (TypeError, ValueError):
        pass
    return None


def pressure_alarm_due(rt):
    w = rt["weather"]
    if not w.get("pressure_alarm_enabled", True):
        return None
    if time.time() - _PRESSURE_ALARM["last"] < int(w.get("pressure_alarm_cooldown_minutes", 180)) * 60:
        return None
    st = station_data(rt)
    if not st or st.get("trend") != "fällt stark" or st.get("trend_d") is None:
        return None
    return st


def build_pressure_alarm_image(rt, st):
    col = (240, 80, 60)
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    _header(draw, "Luftdruck", "Station", (150, 150, 160))
    draw.rectangle((206, 56, 216, 82), fill=col)                      # Pfeil nach unten
    draw.polygon([(195, 82), (227, 82), (211, 100)], fill=col)
    draw.text((14, 56), "LUFTDRUCK", font=_fit_font(draw, "LUFTDRUCK", 174, 28, 18), fill=col)
    draw.text((14, 88), "fällt stark", font=_font(24, bold=True), fill=_white(rt))
    draw.text((14, 122), ("%+.1f hPa in 3 h" % float(st["trend_d"])).replace(".", ","), font=_font(17),
              fill=(170, 170, 180))
    f14 = _font(14)
    y = 156
    for line in _wrap_px(draw, tr("Wetterumschwung möglich – Wind und Regen werden wahrscheinlicher."), f14, 212, 3):
        draw.text((14, y), line, font=f14, fill=(175, 175, 185))
        y += 19
    img.info["weather_page"] = True
    return img


def show_pressure_alarm(rt, st):
    _PRESSURE_ALARM["last"] = time.time()
    debug_log(f"Druckhinweis: {float(st['trend_d']):+.1f} hPa in 3 h")
    if show_page_image(rt, lambda: build_pressure_alarm_image(rt, st), "pressure_alarm"):
        return sleep_interruptible(int(rt["weather"].get("pressure_alarm_seconds", 10)))
    return False


def rain_alarm_due(rt):
    w = rt["weather"]
    if not w.get("rain_alarm_enabled", True):
        return None
    if time.time() - _RAIN_ALARM["last"] < int(w.get("rain_alarm_cooldown_minutes", 60)) * 60:
        return None
    try:
        weather = fetch_weather(rt)
    except Exception:
        return None
    return rain_alarm_info(rt, weather)


def _rain_intensity(mm_h):
    if mm_h < 1:
        return "leichter Regen"
    if mm_h < 4:
        return "mäßiger Regen"
    if mm_h < 10:
        return "starker Regen"
    return "Starkregen"


def build_rain_alarm_image(rt, info):
    rain = accent_for(rt, "rain")
    thr = float(rt["weather"].get("rain_threshold_mm", 0.1))
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    _header(draw, "Regen", "gleich", rain)
    paste_icon(img, "rain", 186, 96, 84)
    draw.text((14, 54), "REGEN", font=_font(34, bold=True), fill=rain)
    draw.text((14, 94), f"ab ca. {info['start'].strftime('%H:%M')}", font=_font(22, bold=True), fill=_white(rt))
    draw.text((14, 122), f"in {info['minutes']} min", font=_font(16), fill=(170, 170, 180))
    draw.text((14, 146), f"{_rain_intensity(info['mm_h'])} · {info['mm_h']:g} mm/h", font=_font(14), fill=(170, 170, 180))
    # Balken: Niederschlag der naechsten Stunden in 15-min-Schritten
    slots = info.get("slots") or []
    base, top = 212, 176
    draw.line((14, base, 226, base), fill=(55, 55, 65), width=1)
    if slots:
        peak = max(max(m["mm"] for m in slots), 0.5)
        bw = 212 / len(slots)
        for i, m in enumerate(slots):
            h = max(1, (base - top) * min(1.0, m["mm"] / peak))
            col = rain if m["mm"] >= thr else tuple(int(c * 0.35) for c in rain)
            draw.rectangle((14 + i * bw + 1, base - h, 14 + (i + 1) * bw - 2, base - 1), fill=col)
        f11 = _font(11)
        for i in sorted({0, len(slots) // 2, len(slots) - 1}):
            t = slots[i]["time"] - timedelta(minutes=15)
            draw.text((14 + i * bw + bw / 2, 216), t.strftime("%H:%M"), font=f11, fill=(120, 120, 130), anchor="ma")
    img.info["weather_page"] = True
    return img


def show_rain_alarm(rt, info):
    _RAIN_ALARM["last"] = time.time()
    debug_log(f"Regenalarm: ab {info['start'].strftime('%H:%M')} ({info['mm_h']} mm/h)")
    if show_page_image(rt, lambda: build_rain_alarm_image(rt, info), "rain_alarm", animate=True):
        return sleep_interruptible(int(rt["weather"].get("rain_alarm_seconds", 10)))
    return False


# ---------------------------------------------------------------- Standby / Herunterfahren

_POWER = {"thread": None, "suspended": False, "resumed": False, "hwnd": None, "proc": None}


def _power_action(going_down):
    """Wird im Fenster-Thread aufgerufen, waehrend Windows auf die Antwort wartet - daher kurze Timeouts."""
    try:
        rt = get_runtime(load_config())
        d = rt["device"]
        mode = d.get("standby_mode", "clock")
        if going_down:
            _POWER["suspended"] = True
            debug_log(f"Standby/Herunterfahren erkannt -> {mode}")
            if mode == "none" or is_stream_backend(rt) or widget_only(rt):
                return
            if mode == "clock":
                requests.get(f"{rt['base_url']}/set?theme={int(d.get('away_theme', 1))}", timeout=1.5)
                requests.get(f"{rt['base_url']}/set?brt={int(d.get('away_brightness', 10))}", timeout=1.5)
            elif mode == "dark":
                requests.get(f"{rt['base_url']}/set?brt=0", timeout=1.5)
        else:
            if _POWER["suspended"]:
                debug_log("Aufgewacht aus Standby")
            _POWER["suspended"] = False
            _POWER["resumed"] = True
    except Exception as e:
        debug_log(f"standby action error: {e}")


def _power_window_thread():
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    WM_POWERBROADCAST, WM_QUERYENDSESSION, WM_ENDSESSION = 0x0218, 0x0011, 0x0016
    PBT_APMSUSPEND, PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC = 0x0004, 0x0007, 0x0012

    def proc(hwnd, msg, wparam, lparam):
        if msg == WM_POWERBROADCAST:
            if wparam == PBT_APMSUSPEND:
                _power_action(True)
            elif wparam in (PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC):
                _power_action(False)
            return 1
        if msg == WM_QUERYENDSESSION:
            _power_action(True)
            return 1
        if msg == WM_ENDSESSION:
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                    ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                    ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

    wndproc = WNDPROC(proc)
    _POWER["proc"] = wndproc  # Referenz halten, sonst raeumt Python den Callback weg
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    hinst = kernel32.GetModuleHandleW(None)
    wc = WNDCLASSW()
    wc.lpfnWndProc = wndproc
    wc.hInstance = hinst
    wc.lpszClassName = "SmartClockPowerWatcher"
    user32.RegisterClassW(ctypes.byref(wc))
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    # unsichtbares Top-Level-Fenster (nur solche bekommen WM_POWERBROADCAST)
    hwnd = user32.CreateWindowExW(0, wc.lpszClassName, "SmartClock", 0, 0, 0, 0, 0, None, None, hinst, None)
    _POWER["hwnd"] = hwnd
    try:
        # Windows 8+: auch Modern Standby (S0ix) meldet sich dann beim Fenster
        user32.RegisterSuspendResumeNotification.restype = wintypes.HANDLE
        user32.RegisterSuspendResumeNotification(hwnd, 0)
    except Exception:
        pass
    debug_log("Standby-Erkennung aktiv")
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


def start_power_watcher():
    if os.name != "nt" or _POWER["thread"]:
        return
    import threading
    t = threading.Thread(target=lambda: _safe(_power_window_thread), name="power", daemon=True)
    _POWER["thread"] = t
    t.start()


def _safe(fn):
    try:
        fn()
    except Exception as e:
        debug_log(f"Standby-Erkennung nicht verfuegbar: {e}")


def handle_resume(rt):
    """Nach dem Aufwachen: eigenes Theme wiederherstellen und alles neu senden."""
    if not _POWER["resumed"]:
        return
    _POWER["resumed"] = False
    if _AWAY["active"] and _AWAY.get("mode") == "clock":
        return  # PC noch gesperrt: eingebaute Uhr bleibt, handle_away uebernimmt spaeter
    if rt["device"].get("standby_mode", "clock") == "clock" and not is_stream_backend(rt):
        _clock_get(rt, f"theme={int(rt['device'].get('home_theme', 3))}")
    _CURRENT_DISPLAY["file"] = None
    _CURRENT_DISPLAY["hash"] = None
    apply_brightness(rt, force=True)


# ---------------------------------------------------------------- Design: Gold-Theme, Animation, Mondphase

GOLD_HUE = 28  # Farbton von #d4a24c auf der PIL-Skala 0-255


def _protect(img, box, kind="photo"):
    """Markiert einen Bildbereich, den das Gold-Theme nicht umfaerbt (kind: photo = Cover, warn = Warnbalken)."""
    try:
        img.info.setdefault("protect", []).append(tuple(int(v) for v in box[:4]) + (kind,))
    except Exception:
        pass
    return img


def _skip_theme(img):
    """Seiten mit Warnfarben (Unwetter, Pollen, Gaming-Warnung) behalten ihre Farben."""
    try:
        img.info["theme_skip"] = True
    except Exception:
        pass
    return img


def apply_theme(rt, img):
    """Gold-Theme: alle Farben werden zu Gold-Toenen gleicher Helligkeit, Grautoene leicht warm.
    Fotos/Cover (protect) und Warnseiten (theme_skip) bleiben auf Wunsch unveraendert."""
    design = rt.get("design", {}) or {}
    if design.get("theme", "classic") not in ("gold", "enigma"):   # "enigma" = alter Name
        return img
    keep_warn = design.get("gold_keep_warnings", True)
    if keep_warn and img.info.get("theme_skip"):
        return img
    if design.get("gold_keep_weather", True) and img.info.get("weather_page"):
        return img
    src = img.convert("RGB")
    h, s, v = src.convert("HSV").split()
    sat = float(design.get("gold_saturation", 0.85))
    h = h.point(lambda _x: GOLD_HUE)
    s = s.point(lambda x: min(255, int(x * sat) + 14))  # Grau wird warmgrau, Farben werden gold
    out = Image.merge("HSV", (h, s, v)).convert("RGB")
    boxes = list(img.info.get("protect", []))
    for box in boxes:
        kind = box[4] if len(box) > 4 else "photo"
        if kind == "photo" and not design.get("gold_keep_photos", True):
            continue
        if kind == "warn" and not keep_warn:
            continue
        x0, y0, x1, y1 = box[:4]
        out.paste(src.crop((x0, y0, x1, y1)), (x0, y0))
    out.info.update({k: v for k, v in img.info.items() if k in ("protect", "theme_skip")})
    return out


# Animation: Wetter-Icons als GIF (Regen faellt, Sonne dreht, Blitz flackert)
_ANIM = {"on": False, "phase": 0.0}


def _anim_on():
    return _ANIM["on"]


def anim_phase():
    return _ANIM["phase"]


def build_animated(rt, builder):
    """Rendert eine Seite mehrfach mit wachsender Animationsphase. Rueckgabe: Liste von Frames."""
    design = rt.get("design", {}) or {}
    n = max(2, min(16, int(design.get("anim_frames", 8))))
    frames = []
    try:
        for i in range(n):
            _ANIM.update(on=True, phase=i / n)
            frames.append(builder())
    finally:
        _ANIM.update(on=False, phase=0.0)
    return frames


def encode_gif(rt, frames):
    design = rt.get("design", {}) or {}
    ms = max(60, int(design.get("anim_frame_ms", 150)))
    themed = [apply_theme(rt, f).convert("RGB") for f in frames]
    # Volle Einzelbilder erzwingen: Pillow speichert sonst nur den geaenderten Ausschnitt je Frame,
    # den der GIF-Decoder der Uhr offenbar nicht abspielt. Zwei Eckpixel wechseln kaum sichtbar.
    for i, f in enumerate(themed):
        tone = (0, 0, 0) if i % 2 == 0 else (6, 6, 6)
        for xy in ((0, 0), (239, 0), (0, 239), (239, 239)):
            f.putpixel(xy, tone)
    base = themed[0].quantize(colors=160, method=Image.MEDIANCUT, dither=Image.Dither.NONE)
    pal = [base] + [f.quantize(palette=base, dither=Image.Dither.NONE) for f in themed[1:]]
    buf = io.BytesIO()
    pal[0].save(buf, format="GIF", save_all=True, append_images=pal[1:], duration=ms, loop=0, disposal=2, optimize=False)
    return buf.getvalue()


def animation_wanted(rt):
    design = rt.get("design", {}) or {}
    return bool(design.get("animate_weather", False)) and not is_stream_backend(rt)


def show_page_image(rt, builder, filename_stem, animate=False):
    """Laedt eine Seite hoch - als GIF, wenn Animation an ist, sonst als JPEG.
    Scheitert das GIF, wird automatisch das JPEG gesendet."""
    if animate and animation_wanted(rt) and not mic_overlay_visible(rt):
        try:
            data = encode_gif(rt, build_animated(rt, builder))
            if _upload_bytes(rt, data, f"{filename_stem}.gif", "image/gif"):
                _MIC["last"] = ("builder", builder, f"{filename_stem}.jpg")
                return True
            debug_log(f"GIF {filename_stem} nicht angenommen - Fallback JPEG")
        except Exception as e:
            debug_log(f"gif error: {e}")
    return upload_image(rt, builder(), f"{filename_stem}.jpg")


# Mondphase
SYNODIC_MONTH = 29.530588853
_NEW_MOON_REF = datetime(2000, 1, 6, 18, 14)  # UTC


def moon_phase(now=None):
    """Rueckgabe (phase 0..1, Beleuchtung 0..1). 0 = Neumond, 0.5 = Vollmond."""
    ts = (now or datetime.now()).timestamp()
    utc = datetime(*time.gmtime(ts)[:6])
    days = (utc - _NEW_MOON_REF).total_seconds() / 86400
    phase = (days % SYNODIC_MONTH) / SYNODIC_MONTH
    return phase, (1 - math.cos(2 * math.pi * phase)) / 2


def moon_phase_name(p):
    for limit, name in ((0.03, "Neumond"), (0.22, "Zunehmende Sichel"), (0.28, "Erstes Viertel"),
                        (0.47, "Zunehmender Mond"), (0.53, "Vollmond"), (0.72, "Abnehmender Mond"),
                        (0.78, "Letztes Viertel"), (0.97, "Abnehmende Sichel")):
        if p < limit:
            return name
    return "Neumond"


def draw_moon_disc(img, cx, cy, r, phase):
    """Mond mit echter Lichtgrenze; Rendering in doppelter Groesse fuer weiche Kanten."""
    s = 2
    R = r * s
    size = 2 * R + 2
    lit = Image.new("L", (size, size), 0)
    px = lit.load()
    k = math.cos(2 * math.pi * phase)
    for yy in range(-R, R + 1):
        w = math.sqrt(max(0, R * R - yy * yy))
        if phase <= 0.5:
            x0, x1 = w * k, w          # zunehmend: rechts beleuchtet
        else:
            x0, x1 = -w, -w * k        # abnehmend: links beleuchtet
        for xx in range(int(math.floor(x0)), int(math.ceil(x1)) + 1):
            if -w <= xx <= w and x0 <= xx <= x1:
                px[xx + R + 1, yy + R + 1] = 255
    disc = Image.new("L", (size, size), 0)
    ImageDraw.Draw(disc).ellipse((1, 1, size - 2, size - 2), fill=255)
    surface = Image.new("RGB", (size, size), (196, 190, 168))
    sd = ImageDraw.Draw(surface)
    for (fx, fy, fr, col) in ((0.30, 0.35, 0.16, (170, 165, 146)), (0.58, 0.28, 0.10, (178, 172, 152)),
                               (0.62, 0.62, 0.20, (166, 160, 142)), (0.35, 0.70, 0.09, (176, 170, 150)),
                               (0.78, 0.48, 0.07, (172, 166, 148))):
        sd.ellipse(((fx - fr) * size, (fy - fr) * size, (fx + fr) * size, (fy + fr) * size), fill=col)
    dark = Image.new("RGB", (size, size), (24, 24, 30))
    moon = Image.composite(surface, dark, lit)
    moon = moon.resize((2 * r + 1, 2 * r + 1), Image.LANCZOS)
    mask = disc.resize((2 * r + 1, 2 * r + 1), Image.LANCZOS)
    img.paste(moon, (cx - r, cy - r), mask)
    ImageDraw.Draw(img).ellipse((cx - r, cy - r, cx + r, cy + r), outline=(48, 48, 56), width=1)


def build_moon_image(rt, now=None):
    now = now or datetime.now()
    phase, illum = moon_phase(now)
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    soft, dim = (165, 162, 150), (105, 105, 112)
    draw.text((14, 8), now.strftime("%H:%M"), font=_font(22, bold=True), fill=soft)
    draw.text((226, 12), "Mond", font=_font(15), fill=dim, anchor="ra")
    # ein paar Sterne
    for (x, y, b) in ((28, 70, 90), (206, 60, 120), (196, 150, 70), (36, 140, 60), (120, 40, 80), (214, 110, 55)):
        draw.point((x, y), fill=(b, b, b))
    draw_moon_disc(img, 120, 100, 52, phase)
    draw.text((120, 168), moon_phase_name(phase), font=_font(18, bold=True), fill=soft, anchor="ma")
    to_full = ((0.5 - phase) % 1) * SYNODIC_MONTH
    to_new = ((1.0 - phase) % 1) * SYNODIC_MONTH
    if to_full <= to_new:
        days, label = to_full, "Vollmond"
    else:
        days, label = to_new, "Neumond"
    when = "heute" if days < 1 else ("morgen" if days < 2 else f"in {int(days)} Tagen")
    draw.text((120, 192), f"{round(illum * 100)} % · {label} {when}", font=_font(13), fill=dim, anchor="ma")
    event = sky_event_line(rt, now)
    if event:
        draw.text((120, 213), event, font=_fit_font(draw, event, 212, 13, 10), fill=(200, 170, 110), anchor="ma")
    return img


def sky_event_line(rt, now=None):
    """Eine Zeile Himmel fuer die Mondseite (Light-Version, Details im Desktop-Widget):
    Polarlicht > Finsternis in 14 Tagen / Meteorstrom in 3 Tagen > ISS in 3 h > sichtbarer Planet > naechstes Ereignis."""
    try:
        import astro
        lat, lon = float(rt["latitude"]), float(rt["longitude"])
        nowl = (now or datetime.now()).astimezone()
        try:
            import envdata
            au = envdata.aurora(nowl, lat)
            if au:
                return f"Polarlicht {au['level']}! Kp {au['kp']:.0f}"
        except Exception:
            pass
        ev = astro.next_event(nowl)
        if ev and (ev["when"] - nowl).total_seconds() < (14 if ev["rare"] else 3) * 86400:
            return astro.event_short(ev, nowl)
        try:
            import envdata
            ps = [p for p in (envdata.iss_cached(lat, lon) or []) if nowl <= p["start"] <= nowl + timedelta(hours=3)]
            if ps:
                return f"ISS {ps[0]['start']:%H:%M} Uhr, {ps[0]['from_dir']} → {ps[0]['to_dir']}"
        except Exception:
            pass
        planets = astro.planets_tonight(lat, lon, nowl)
        if planets:
            soon = nowl + timedelta(minutes=20)
            visible = [q for q in planets if q["from"] <= soon]          # schon sichtbar -> zuerst
            p = visible[0] if visible else min(planets, key=lambda q: q["from"])
            if p["from"] <= soon:
                return f"{p['name']} im {p['dir']} sichtbar"
            return f"{p['name']} ab {p['from'].strftime('%H:%M')} Uhr im {p['dir']}"
        return astro.event_short(ev, nowl) if ev else ""
    except Exception as e:
        debug_log(f"sky event error: {e}")
        return ""


def moon_page_wanted(rt):
    design = rt.get("design", {}) or {}
    if not design.get("moon_page", True):
        return False
    return (not design.get("moon_only_night", True)) or night_factor(rt) >= 0.5


def build_solar_image(rt, now=None):
    """Sonnensystem als Standbild (die Uhr spielt mit Stock-Firmware keine GIFs): echte Planetenstellung,
    schraeg von oben, darunter die heute Abend sichtbaren Planeten."""
    import astro
    from datetime import timezone
    now = now or datetime.now()
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    soft, dim = (165, 162, 150), (105, 105, 112)
    draw.text((14, 8), now.strftime("%H:%M"), font=_font(22, bold=True), fill=soft)
    draw.text((226, 12), "Planeten", font=_font(15), fill=dim, anchor="ra")
    pos = astro.solar_positions(now.astimezone().astimezone(timezone.utc))
    cx, cy, rx, ry = 120, 118, 108, 58
    k = lambda au: (au / 30.07) ** 0.4
    for n in astro.SOLAR_ORDER:
        f = k(pos[n][2])
        draw.ellipse((cx - rx * f, cy - ry * f, cx + rx * f, cy + ry * f), outline=(52, 50, 44))
    draw.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), fill=(255, 205, 110))
    look = {"Merkur": ((175, 165, 155), 2), "Venus": ((235, 205, 145), 3), "Erde": ((95, 155, 255), 3),
            "Mars": ((225, 105, 65), 3), "Jupiter": ((225, 185, 135), 5), "Saturn": ((230, 205, 145), 4),
            "Uranus": ((155, 225, 235), 3), "Neptun": ((95, 125, 245), 3)}
    for n in astro.SOLAR_ORDER:
        x, y, _au = pos[n]
        d = math.hypot(x, y) or 1
        f = k(d)
        px, py = cx + rx * f * x / d, cy - ry * f * y / d
        col, r = look[n]
        if n == "Saturn":
            draw.ellipse((px - r * 2, py - r * 0.7, px + r * 2, py + r * 0.7), outline=(205, 185, 135))
        draw.ellipse((px - r, py - r, px + r, py + r), fill=col)
        if n == "Erde":
            draw.text((px + 5, py), "Erde", font=_font(10), fill=(150, 185, 255), anchor="lm")
    try:
        pl = astro.planets_tonight(float(rt["latitude"]), float(rt["longitude"]), now.astimezone())
    except Exception:
        pl = []
    line = "Heute sichtbar: " + ", ".join(p["name"] for p in pl[:3]) if pl else "Heute keine hellen Planeten"
    draw.text((120, 198), line, font=_fit_font(draw, line, 220, 13, 10), fill=(200, 170, 110), anchor="ma")
    draw.text((120, 218), now.strftime("Stellung am %d.%m."), font=_font(11), fill=dim, anchor="ma")
    return img


_SKY_TOGGLE = {"n": 0}


def show_moon(rt):
    """Nachtseite: abwechselnd Mond und Sonnensystem (design.solar_page)."""
    if not moon_page_wanted(rt):
        return False
    design = rt.get("design") or {}
    _SKY_TOGGLE["n"] += 1
    if design.get("solar_page", True) and _SKY_TOGGLE["n"] % 2 == 0:
        try:
            if upload_image(rt, build_solar_image(rt), "solar.jpg"):
                return sleep_interruptible(int(design.get("moon_seconds", 15)))
        except Exception as e:
            debug_log(f"solar page error: {e}")
    if upload_image(rt, build_moon_image(rt), "moon.jpg"):
        return sleep_interruptible(int(design.get("moon_seconds", 15)))
    return False


# ---------------------------------------------------------------- Gratisspiele & Angebote

DEALS_CACHE_FILE = os.path.join(SCRIPT_DIR, "cache", "deals.json")
DEALS_IMG_DIR = os.path.join(SCRIPT_DIR, "cache", "deals")
EPIC_FREE_URL = ("https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions"
                 "?locale=de&country=DE&allowCountries=DE")
_DEALS = {"data": None, "busy": False, "checked": 0.0}
_DEALS_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SmartClock/1.0",
                  "Accept-Language": "de-DE,de;q=0.9"}


def _deals_load():
    if _DEALS["data"] is None:
        _DEALS["data"] = _read_json_cache(DEALS_CACHE_FILE) or {}
    return _DEALS["data"]


def _deals_save(data):
    _DEALS["data"] = data
    _write_json_cache(DEALS_CACHE_FILE, data)


def _deal_date(value):
    return _parse_iso(value) if value else None


def fetch_epic_free(now=None):
    """Aktuelle und kommende Gratisspiele im Epic Games Store (oeffentlicher Store-Feed, kein Konto noetig)."""
    now = now or datetime.now()
    resp = requests.get(EPIC_FREE_URL, timeout=(5, 15), headers=_DEALS_HEADERS)
    resp.raise_for_status()
    store = (((resp.json() or {}).get("data") or {}).get("Catalog") or {}).get("searchStore") or {}
    out, keys = [], set()
    for e in store.get("elements") or []:
        title = (e.get("title") or "").strip()
        if not title or "mystery" in title.lower():
            continue
        imgs = {k.get("type"): k.get("url") for k in (e.get("keyImages") or []) if k.get("url")}
        image = (imgs.get("OfferImageWide") or imgs.get("DieselStoreFrontWide") or imgs.get("featuredMedia")
                 or imgs.get("Thumbnail") or imgs.get("OfferImageTall"))
        fmt = (((e.get("price") or {}).get("totalPrice") or {}).get("fmtPrice") or {})
        price = fmt.get("originalPrice") if fmt.get("originalPrice") not in (None, "0", "0,00 €") else None
        promos = e.get("promotions") or {}
        for kind, field in (("free", "promotionalOffers"), ("soon", "upcomingPromotionalOffers")):
            for group in promos.get(field) or []:
                for offer in group.get("promotionalOffers") or []:
                    if int((offer.get("discountSetting") or {}).get("discountPercentage", 100)) != 0:
                        continue
                    start, end = _deal_date(offer.get("startDate")), _deal_date(offer.get("endDate"))
                    if kind == "free" and not (start and end and start <= now < end):
                        continue
                    if kind == "soon" and not (start and start > now):
                        continue
                    key = f"epic:{e.get('id') or title}:{kind}:{offer.get('startDate')}"
                    if key in keys:
                        continue
                    keys.add(key)
                    out.append({"key": key, "store": "Epic Games", "kind": kind, "title": title, "image": image,
                                "price": price, "start": start.isoformat() if start else None,
                                "end": end.isoformat() if end else None})
    return out


def fetch_steam_free():
    """Steam-Spiele, die gerade zu 100 % reduziert sind (zum Behalten)."""
    resp = requests.get("https://store.steampowered.com/api/featuredcategories",
                        params={"cc": "de", "l": "german"}, timeout=(5, 15), headers=_DEALS_HEADERS)
    resp.raise_for_status()
    out = []
    for it in ((resp.json() or {}).get("specials") or {}).get("items") or []:
        if int(it.get("discount_percent") or 0) == 100 and int(it.get("final_price") or 0) == 0:
            end = it.get("discount_expiration")
            out.append({"key": f"steamfree:{it.get('id')}", "store": "Steam", "kind": "free",
                        "title": it.get("name") or "", "appid": it.get("id"),
                        "image": it.get("header_image") or it.get("large_capsule_image"),
                        "price": (f"{int(it.get('original_price') or 0) / 100:.2f} €".replace(".", ",")
                                  if it.get("original_price") else None),
                        "end": datetime.fromtimestamp(int(end)).isoformat() if end else None})
    return out


def steam_id64(rt):
    """Steam-ID aus der Einstellung oder automatisch aus Steams loginusers.vdf (zuletzt angemeldetes Konto)."""
    sid = str((rt.get("deals") or {}).get("steam_id") or "").strip()
    if sid.isdigit() and len(sid) == 17:
        return sid
    for root in _steam_roots({}):
        path = os.path.join(root, "config", "loginusers.vdf")
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                text = f.read()
        except OSError:
            continue
        users = re.findall(r'"(\d{17})"\s*\{(.*?)\}', text, re.S)
        for uid, body in users:
            if re.search(r'"MostRecent"\s*"1"', body):
                return uid
        if users:
            return users[0][0]
    return None


def fetch_wishlist_deals(rt, sid, data):
    """Rabatte auf der (oeffentlichen) Steam-Wunschliste. Namen werden dauerhaft zwischengespeichert."""
    cfg = rt.get("deals") or {}
    resp = requests.get("https://api.steampowered.com/IWishlistService/GetWishlist/v1/",
                        params={"steamid": sid}, timeout=(5, 15), headers=_DEALS_HEADERS)
    resp.raise_for_status()
    appids = [str(i.get("appid")) for i in ((resp.json() or {}).get("response") or {}).get("items") or [] if i.get("appid")]
    data["wishlist_count"] = len(appids)
    min_pct = int(cfg.get("min_discount", 30))
    found, prices, fails = [], {}, []

    def _prices(ids):
        r = requests.get("https://store.steampowered.com/api/appdetails",
                         params={"appids": ",".join(ids), "cc": "de", "filters": "price_overview"},
                         timeout=(5, 15), headers=_DEALS_HEADERS)
        if r.status_code != 200:
            fails.append("HTTP %s" % r.status_code)
            return {}
        try:
            js = r.json()
        except ValueError:
            js = None
        return js if isinstance(js, dict) else {}       # Steam liefert bei Problemen im Stapel manchmal 'null'

    for i in range(0, len(appids), 50):
        prices.update(_prices(appids[i:i + 50]))
        time.sleep(1.0)
    missing = [a for a in appids if a not in prices]
    for aid in missing[:40]:                            # Stapel kam leer zurueck -> einzeln nachfragen
        prices.update(_prices([aid]))
        time.sleep(0.6)
    for aid, v in prices.items():
        d = (v or {}).get("data") if isinstance(v, dict) else None
        po = d.get("price_overview") if isinstance(d, dict) else None
        if po and int(po.get("discount_percent") or 0) >= min_pct:
            found.append((aid, po))
    debug_log("Wunschliste: %d Spiele, Preise für %d (einzeln nachgefragt: %d), %d ab %d %% reduziert%s"
              % (len(appids), len(prices), len(missing), len(found), min_pct, (" · Fehler " + ", ".join(fails[:3])) if fails else ""))
    found.sort(key=lambda x: -int(x[1].get("discount_percent") or 0))
    names = data.setdefault("names", {})
    out = []
    for aid, po in found[:max(30, int(cfg.get("max_wishlist", 6)))]:      # Widget zeigt alle (bis 30), Uhr die ersten
        if aid not in names:
            try:
                r = requests.get("https://store.steampowered.com/api/appdetails",
                                 params={"appids": aid, "cc": "de", "l": "german", "filters": "basic"},
                                 timeout=(5, 15), headers=_DEALS_HEADERS)
                names[aid] = (((r.json() or {}).get(aid) or {}).get("data") or {}).get("name") or f"App {aid}"
                time.sleep(0.5)
            except Exception:
                continue
        out.append({"key": f"wish:{aid}:{po.get('discount_percent')}", "store": "Wunschliste", "kind": "sale",
                    "title": names[aid], "appid": int(aid), "pct": int(po.get("discount_percent") or 0),
                    "price": po.get("initial_formatted"), "final": po.get("final_formatted"),
                    "image": f"https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{aid}/header.jpg"})
    data["wishlist_all"] = out                      # vollstaendige Liste fuers Desktop-Widget
    return out[:int(cfg.get("max_wishlist", 6))]


def _deal_image_path(item):
    return os.path.join(DEALS_IMG_DIR, hashlib.md5((item.get("image") or "").encode("utf-8")).hexdigest() + ".jpg")


def _deal_fetch_image(item):
    url = item.get("image")
    if not url:
        return
    path = _deal_image_path(item)
    if os.path.exists(path):
        return
    try:
        r = requests.get(url, timeout=(5, 15), headers=_DEALS_HEADERS)
        if r.status_code == 200 and r.content:
            img = Image.open(io.BytesIO(r.content)).convert("RGB")
            img.thumbnail((480, 480))
            os.makedirs(DEALS_IMG_DIR, exist_ok=True)
            img.save(path, "JPEG", quality=90)
    except Exception as e:
        debug_log(f"Angebote: Bild {url[:60]}: {e}")


def refresh_deals(rt):
    cfg = rt.get("deals") or {}
    data = dict(_deals_load())
    items, errors = [], []
    if cfg.get("epic", True):
        try:
            items += fetch_epic_free()
        except Exception as e:
            errors.append(f"Epic: {type(e).__name__}")
    if cfg.get("steam_free", True):
        try:
            items += fetch_steam_free()
        except Exception as e:
            errors.append(f"Steam: {type(e).__name__}")
    data["steam_id_found"] = False
    if cfg.get("wishlist", True):
        sid = steam_id64(rt)
        data["steam_id_found"] = bool(sid)
        if sid:
            try:
                items += fetch_wishlist_deals(rt, sid, data)
            except Exception as e:
                errors.append(f"Wunschliste: {type(e).__name__}")
    for item in items:
        _deal_fetch_image(item)
    data.update({"fetched": time.time(), "items": items, "errors": errors,
                 "time": datetime.now().strftime("%Y-%m-%d %H:%M")})
    if not errors or items:
        _deals_save(data)
    else:
        data["fetched"] = time.time() - max(0, float(cfg.get("refresh_hours", 3)) * 3600 - 1800)  # in 30 min nochmal
        _deals_save(data)
    kinds = {}
    for it in items:
        kinds[it["kind"]] = kinds.get(it["kind"], 0) + 1
    debug_log(f"Angebote: {kinds.get('free', 0)} gratis, {kinds.get('soon', 0)} bald gratis, "
              f"{kinds.get('sale', 0)} Wunschliste" + (f" | Fehler: {', '.join(errors)}" if errors else ""))


def maybe_refresh_deals(rt):
    cfg = rt.get("deals") or {}
    if _DEALS["busy"] or time.time() - _DEALS["checked"] < 300:
        return
    _DEALS["checked"] = time.time()
    if time.time() - float(_deals_load().get("fetched", 0)) < float(cfg.get("refresh_hours", 3)) * 3600:
        return

    def work():
        _DEALS["busy"] = True
        try:
            refresh_deals(rt)
        except Exception as e:
            debug_log(f"Angebote Fehler: {e}")
        finally:
            _DEALS["busy"] = False

    import threading
    threading.Thread(target=work, name="deals", daemon=True).start()


def deals_items(rt):
    """Gueltige Eintraege: gratis zuerst, dann Wunschliste, dann 'bald gratis'."""
    cfg = rt.get("deals") or {}
    now = datetime.now()
    out = []
    for it in _deals_load().get("items") or []:
        end, start = _deal_date(it.get("end")), _deal_date(it.get("start"))
        if it["kind"] == "free" and end and end <= now:
            continue
        if it["kind"] == "soon" and (not cfg.get("show_upcoming", True) or (start and start <= now)):
            continue
        if it["store"] == "Epic Games" and not cfg.get("epic", True):
            continue
        if it["kind"] == "sale" and (not cfg.get("wishlist", True) or int(it.get("pct", 0)) < int(cfg.get("min_discount", 30))):
            continue
        if it["store"] == "Steam" and not cfg.get("steam_free", True):
            continue
        out.append(it)
    rank = {"free": 0, "sale": 1, "soon": 2}
    out.sort(key=lambda x: (rank.get(x["kind"], 3), -int(x.get("pct", 0))))
    return out


def _deal_when(dt):
    if not dt:
        return ""
    days = (dt.date() - datetime.now().date()).days
    day = "heute" if days == 0 else ("morgen" if days == 1 else f"{WEEKDAYS_DE[dt.weekday()]} {dt:%d.%m.}")
    return f"{day} {dt:%H:%M}" if dt.minute or dt.hour else day


def _wrap_px(draw, text, font, max_w, max_lines):
    words, lines, cur = tr(str(text)).split(), [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        if draw.textlength(test, font=font) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and draw.textlength(last + "…", font=font) > max_w:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"
    return lines


def build_deal_image(rt, item, idx=1, total=1):
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    kind = item.get("kind", "free")
    accent = {"free": (90, 205, 120), "soon": (120, 170, 235), "sale": (240, 175, 60)}.get(kind, (200, 200, 200))
    _header(draw, item.get("store", ""), f"{idx}/{total}" if total > 1 else None)
    box = (8, 54, 232, 159)
    cover = None
    path = _deal_image_path(item) if item.get("image") else None
    if path and os.path.exists(path):
        try:
            cover = ImageOps.fit(Image.open(path).convert("RGB"), (box[2] - box[0], box[3] - box[1]), Image.LANCZOS)
        except Exception:
            cover = None
    if cover is not None:
        mask = Image.new("L", cover.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, cover.size[0] - 1, cover.size[1] - 1), radius=10, fill=255)
        img.paste(cover, box[:2], mask)
        _protect(img, box)
    else:
        draw.rounded_rectangle(box, radius=10, fill=(30, 30, 38))
        draw.text(((box[0] + box[2]) // 2, (box[1] + box[3]) // 2), item.get("store", ""), font=_font(22, bold=True),
                  fill=(90, 90, 100), anchor="mm")
    badge = {"free": "GRATIS", "soon": "BALD GRATIS", "sale": f"-{item.get('pct', 0)} %"}.get(kind, "")
    bf = _font(14, bold=True)
    bw = int(draw.textlength(badge, font=bf)) + 16
    draw.rounded_rectangle((box[0] + 6, box[1] + 6, box[0] + 6 + bw, box[1] + 30), radius=7, fill=accent)
    draw.text((box[0] + 6 + bw // 2, box[1] + 18), badge, font=bf, fill=(15, 15, 18), anchor="mm")
    tf = _font(18, bold=True)
    lines = _wrap_px(draw, item.get("title", ""), tf, 222, 2)
    y = 166
    for line in lines:
        draw.text((10, y), line, font=tf, fill=_white(rt))
        y += 22
    if kind == "free":
        info = f"gratis bis {_deal_when(_deal_date(item.get('end')))}" if item.get("end") else "gerade gratis"
    elif kind == "soon":
        info = f"gratis ab {_deal_when(_deal_date(item.get('start')))}"
    else:
        info = f"{item.get('final', '')}"
    info_y = 226
    draw.text((10, info_y), info, font=_font(14, bold=kind == "sale"), fill=accent, anchor="ls")
    old = item.get("price")
    if old and kind in ("free", "sale"):
        of = _font(12)
        ow = draw.textlength(old, font=of)
        draw.text((230, info_y), old, font=of, fill=(130, 130, 140), anchor="rs")
        draw.line((230 - ow, info_y - 5, 230, info_y - 5), fill=(130, 130, 140), width=1)
    return img


def show_deals(rt):
    """Erscheint nur, wenn es etwas gibt: neue Eintraege sofort, sonst hoechstens alle show_every_minutes."""
    cfg = rt.get("deals") or {}
    if not cfg.get("enabled", True):
        return False
    maybe_refresh_deals(rt)
    items = deals_items(rt)
    if not items:
        return False
    data = _deals_load()
    seen = set(data.get("seen") or [])
    new = [i for i in items if i["key"] not in seen]
    if not new and time.time() - float(data.get("shown_at", 0)) < float(cfg.get("show_every_minutes", 60)) * 60:
        return False
    per_round = max(1, int(cfg.get("per_round", 2)))
    if new:
        batch = new[:per_round]
    else:
        start = int(data.get("cursor", 0)) % len(items)
        batch = (items[start:] + items[:start])[:per_round]
        data["cursor"] = start + len(batch)
    interrupted = False
    for item in batch:
        if not upload_image(rt, build_deal_image(rt, item, items.index(item) + 1, len(items)), "deals.jpg"):
            break
        seen.add(item["key"])
        if sleep_interruptible(int(cfg.get("seconds", 10))):
            interrupted = True
            break
    valid = {i["key"] for i in items}
    data["seen"] = [k for k in seen if k in valid]
    data["shown_at"] = time.time()
    _deals_save(data)
    return interrupted


# ---------------------------------------------------------------- Claude-Kommentar

CLAUDE_CACHE_FILE = os.path.join(SCRIPT_DIR, "cache", "claude_comment.json")
CLAUDE_API_URL = "https://api.anthropic.com/v1/messages"
_CLAUDE = {"data": None, "busy": False, "warned": False}
CLAUDE_TONES = {
    "locker": "locker und freundlich, wie ein guter Kumpel",
    "trocken": "trocken-humorvoll, mit einem Augenzwinkern",
    "frech": "frech und schlagfertig, aber nie gemein",
    "motivierend": "motivierend und positiv",
    "sachlich": "kurz und sachlich",
}


def claude_api_key(rt):
    """API-Schluessel aus der Umgebungsvariable lesen; faellt zurueck auf die Benutzer-Variable in der
    Registry, damit ein frisch gesetzter Schluessel ohne Neuanmeldung wirkt. Wird nie geloggt."""
    name = (rt.get("claude") or {}).get("api_key_env") or "ANTHROPIC_API_KEY"
    key = os.environ.get(name, "").strip()
    if not key and os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                key = str(winreg.QueryValueEx(k, name)[0]).strip()
        except Exception:
            key = ""
    return key


def _claude_load():
    if _CLAUDE["data"] is None:
        _CLAUDE["data"] = _read_json_cache(CLAUDE_CACHE_FILE) or {}
    return _CLAUDE["data"]


def _claude_save(data):
    _CLAUDE["data"] = data
    _write_json_cache(CLAUDE_CACHE_FILE, data)


def claude_weather_facts(rt, weather):
    """Kompakte, nicht-persoenliche Fakten fuer den Prompt."""
    now = datetime.now()
    hint, _wet = rain_hint(rt, weather)
    facts = [
        f"Ort: {rt.get('location_label', 'unbekannt')}",
        f"Zeit: {WEEKDAYS_DE[now.weekday()]} {now:%H:%M}",
        f"Jetzt: {weather['temp']} °C, gefühlt {weather.get('feels', weather['temp'])} °C, {WEATHER_CODES.get(weather['code'], 'unbekannt')}",
        f"Heute: min {weather['tmin']} °C, max {weather['tmax']} °C",
        f"Regen: {hint}",
    ]
    if weather.get("gust", 0) >= int(rt["weather"].get("gust_warn_kmh", 40)):
        facts.append(f"Böen: {weather['gust']} km/h")
    day = weather.get("today") or {}
    if day.get("sunset"):
        facts.append(f"Sonnenuntergang: {day['sunset']}")
    try:
        if night_factor(rt) >= 0.5:
            phase, illum = moon_phase()
            facts.append(f"Nacht, Mond: {moon_phase_name(phase)}, {round(illum * 100)} % beleuchtet")
    except Exception:
        pass
    try:
        pollen = _POLLEN_CACHE.get("data") and fetch_pollen(rt)
        if pollen:
            top = sorted(((v, k) for k, v in pollen["today"].items() if v >= 1.5), reverse=True)[:2]
            if top:
                facts.append("Pollen: " + ", ".join(f"{POLLEN_NAMES.get(k, k)} {POLLEN_TEXT.get(v, '')}" for v, k in top))
    except Exception:
        pass
    return facts


def claude_request_comment(rt, facts, context="wetter", avoid=None, temperature=1.0):
    cl = rt.get("claude") or {}
    key = claude_api_key(rt)
    if not key:
        return None, "kein API-Schluessel"
    max_chars = int(cl.get("comment_max_chars", 70))
    system = _comment_system_prompt(cl, context, avoid)
    body = {
        "model": cl.get("model", "claude-haiku-5-5"),
        "max_tokens": 80,
        "temperature": min(1.0, temperature),
        "system": system,
        "messages": [{"role": "user", "content": "\n".join(facts)}],
    }
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    try:
        resp = requests.post(CLAUDE_API_URL, headers=headers, json=body, timeout=(5, 20))
    except requests.RequestException as e:
        return None, type(e).__name__
    if resp.status_code != 200:
        try:
            err = resp.json().get("error", {}).get("type", "")
        except Exception:
            err = ""
        return None, f"HTTP {resp.status_code} {err}".strip()
    try:
        data = resp.json()
        text = " ".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage", {})
    except Exception:
        return None, "Antwort unlesbar"
    text = re.sub(r"\s+", " ", text).strip().strip('"„“”\'')
    if not text:
        return None, "leere Antwort"
    if len(text) > max_chars + 25:
        text = text[: max_chars + 24].rsplit(" ", 1)[0] + "…"
    return {"text": text, "in": usage.get("input_tokens", 0), "out": usage.get("output_tokens", 0)}, None


def _claude_signature(facts):
    # Aenderungen bei Zustand/Regen loesen frueher einen neuen Kommentar aus (Uhrzeit-Zeile zaehlt nicht)
    lang = i18n.LANG if i18n else "de"          # Sprachwechsel = neuer Kommentar
    return hashlib.md5(("|".join(f for f in facts if not f.startswith("Zeit")) + "|" + lang).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- Kommentar-Quellen: Ollama (lokal) und Spruch-Bibliothek

OLLAMA_DEFAULT_URL = "http://127.0.0.1:11434"


_CONTEXT_PROMPTS = {
    "wetter": (
        "Thema: das Wetter und die Tageszeit. Wenn Regen, Böen oder Pollen relevant sind, gib einen praktischen Tipp. "
        "Nachts darf es auch um Mond, Ruhe oder Schlaf gehen.\n"
        "Beispiele für den Stil:\n"
        "Daten: 9 °C, bewölkt, Regen ab 15 Uhr -> Ab drei wird's nass, also Schirm einpacken.\n"
        "Daten: 24 °C, sonnig, trocken -> Sonne satt bei 24 Grad, heute lohnt sich jede Minute draußen.\n"
        "Daten: -2 °C, klar, abends -> Frostige Nacht, morgen früh Scheiben kratzen nicht vergessen.\n"
        "Daten: 11 °C, Regen, Böen 55 km/h -> Nass und stürmisch, der Schirm hat heute keine Chance."
    ),
    "gaming": (
        "Thema: eine gerade beendete Gaming-Session am PC. Kommentiere frech, aber freundlich die Spieldauer, "
        "die Grafikkarten-Temperatur oder die Wochen-Spielzeit. Erfinde nichts über das Spiel selbst.\n"
        "Beispiele für den Stil:\n"
        "Daten: 3 h 10 min, GPU max 84 °C -> Drei Stunden am Stück, deine Augen hätten jetzt gern Feierabend.\n"
        "Daten: 25 min, GPU max 62 °C -> Kurze Runde, die Grafikkarte hat kaum geschwitzt.\n"
        "Daten: Woche 9 h -> Neun Stunden diese Woche, das zählt schon fast als Nebenjob."
    ),
    "musik": (
        "Thema: Gerade läuft Musik am PC (Titel und Künstler stehen in den Daten). Schreib einen lockeren Satz zur "
        "Stimmung, Tageszeit oder zum Wochentag. Erfinde keine Fakten über Künstler oder Song und zitiere keine Liedzeilen.\n"
        "Beispiele für den Stil:\n"
        "Daten: Freitag 19:40 -> Freitagabend und die Playlist läuft, genau richtig so.\n"
        "Daten: Montag 08:15 -> Montagmorgen mit Musik, so lässt sich die Woche anpacken.\n"
        "Daten: 23:30 -> Spät, aber die Musik hält dich noch wach."
    ),
}


def _english():
    return bool(i18n) and i18n.LANG == "en"


def _comment_system_prompt(cl, context="wetter", avoid=None):
    max_chars = int(cl.get("comment_max_chars", 70))
    tone = CLAUDE_TONES.get(cl.get("comment_tone", "locker"), CLAUDE_TONES["locker"])
    text = (
        f"Du schreibst genau EINE kurze Zeile auf {'Englisch' if _english() else 'Deutsch'} für eine winzige Uhr-Anzeige (240×240 Pixel) "
        f"zu Hause. Höchstens {max_chars} Zeichen. Ton: {tone}. "
        "Beziehe dich nur auf die gelieferten Daten, erfinde nichts dazu. "
        "Keine Emojis, keine Anführungszeichen, keine Hashtags, keine Begrüßung, kein Zeilenumbruch. "
        "Zähle die Daten NICHT auf, sondern schreib einen natürlichen Satz mit Tipp oder Augenzwinkern. "
        "Nenne höchstens eine Zahl und nie den Ortsnamen. Antworte nur mit der Zeile selbst.\n"
        + _CONTEXT_PROMPTS.get(context, _CONTEXT_PROMPTS["wetter"])
    )
    if _english():
        text += "\nWICHTIG: Antworte auf Englisch (natürliches, lockeres Englisch), auch wenn die Beispiele deutsch sind."
    if avoid:
        text += "\nDiese Sätze gab es schon. Schreib etwas deutlich anderes, mit anderem Einstieg und anderen Worten:\n"
        text += "\n".join(f"- {a}" for a in avoid[-8:])
    return text


def _clean_comment(text, max_chars):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)  # manche lokale Modelle denken laut
    text = text.strip().splitlines()[0] if text.strip() else ""
    text = re.sub(r"\s+", " ", text).strip().strip('"„“”\'*')
    if len(text) > max_chars + 25:
        text = text[: max_chars + 24].rsplit(" ", 1)[0] + "…"
    return text


def ollama_request_comment(rt, facts, context="wetter", avoid=None, temperature=0.9):
    """Lokales Sprachmodell ueber Ollama. keep_alive=0 entlaedt das Modell direkt danach wieder."""
    cl = rt.get("claude") or {}
    url = (cl.get("ollama_url") or OLLAMA_DEFAULT_URL).rstrip("/")
    body = {
        "model": cl.get("ollama_model", "qwen2.5:3b"),
        "messages": [{"role": "system", "content": _comment_system_prompt(cl, context, avoid)},
                     {"role": "user", "content": "\n".join(facts)}],
        "stream": False,
        "keep_alive": cl.get("ollama_keep_alive", 0),
        "options": {"temperature": temperature, "num_predict": 80, "repeat_penalty": 1.2},
    }
    try:
        resp = requests.post(f"{url}/api/chat", json=body, timeout=(3, 90))
    except requests.RequestException as e:
        return None, f"Ollama nicht erreichbar ({type(e).__name__})"
    if resp.status_code != 200:
        try:
            msg = resp.json().get("error", "")[:60]
        except Exception:
            msg = ""
        return None, f"Ollama HTTP {resp.status_code} {msg}".strip()
    try:
        text = _clean_comment(resp.json().get("message", {}).get("content", ""), int(cl.get("comment_max_chars", 70)))
    except Exception:
        return None, "Ollama-Antwort unlesbar"
    return ({"text": text, "in": 0, "out": 0} if text else None), (None if text else "leere Antwort")


# Spruch-Bibliothek: (Bedingung, Saetze). {t} = Temperatur, {max} = Hoechstwert, {regen} = Regenhinweis
_LIBRARY = [
    ("regen_bald", ["{regen} – Schirm griffbereit legen.", "{regen}. Wer raus muss: jetzt ist das Fenster.",
                    "{regen} – heute ist Kapuzenwetter.", "Noch trocken, aber nicht mehr lange: {regen}.",
                    "{regen}. Wäsche lieber rein.", "Kurz vor dem Regen: {regen}."]),
    ("regnet", ["Es regnet – perfekter Moment für Tee und eine Skizze.", "Draußen nass, drinnen gemütlich.",
                "Regen bei {t}°. Jacke mit Kapuze ist heute Pflicht.", "{regen} – bis dahin lieber drinnen bleiben.",
                "Grau und nass. Gute Zeit, um Liegengebliebenes abzuarbeiten."]),
    ("schnee", ["Schnee! Vorsichtig fahren und Handschuhe einpacken.", "Es schneit bei {t}° – Winterjacke raus.",
                "Draußen alles weiß. Glätte einplanen."]),
    ("gewitter", ["Gewitter in der Gegend – Geräte lieber vom Netz nehmen.", "Es grummelt. Draußen heute nichts riskieren."]),
    ("nebel", ["Nebelsuppe – mit Licht fahren.", "Alles im Nebel. Sicht schlecht, Laune trotzdem gut."]),
    ("frost", ["{t}° – Scheiben kratzen nicht vergessen.", "Frostig bei {t}°. Mütze lohnt sich heute.",
               "Minusgrade: Glätte auf Gehwegen möglich.", "Knackig kalt, {t}°. Zwiebellook ist angesagt."]),
    ("kalt", ["Nur {t}° – warm anziehen.", "Frisch draußen, {t}°. Schal nicht vergessen.",
              "{t}° und grau: Heißgetränk-Wetter.", "Kühl heute, höchstens {max}°."]),
    ("warm", ["{t}° – T-Shirt-Wetter!", "Schön warm, bis {max}°. Viel trinken.", "Sommer-Feeling bei {t}°.",
              "Bis {max}° heute – Sonnencreme nicht vergessen."]),
    ("boeen", ["Böig heute – lose Sachen auf dem Balkon sichern.", "Windig draußen. Frisur hat heute keine Chance.",
               "Kräftige Böen – Schirm lieber zu Hause lassen."]),
    ("sonnig", ["Sonne satt – raus, solange sie scheint.", "Klarer Himmel bei {t}°. Schöner Tag.",
                "Sonnig und {t}° – gute Laune garantiert.", "Bestes Licht heute für Fotos."]),
    ("wolkig", ["Bewölkt, aber trocken. Kann man nehmen.", "Grauer Himmel, {t}°. Ruhiger Tag.",
                "Wolken, aber kein Regen in Sicht.", "Bedeckt bei {t}°, sonst alles entspannt."]),
    ("abend", ["Der Tag ist fast geschafft. {t}° draußen.", "Feierabend in Sicht – bei {t}° eher drinnen.",
               "Abend, {t}° draußen. Zeit runterzufahren."]),
    ("nacht", ["Spät geworden. {t}° draußen, Bett wartet.", "Nachtruhe? Draußen nur noch {t}°."]),
    ("morgen", ["Guten Start! {t}° und heute bis {max}°.", "Morgens {t}°, später bis {max}°.",
                "Kaffee an, Tag los: bis {max}° heute."]),
    ("wochenende", ["Wochenende! Bis {max}° – genieß es.", "Freier Tag? {t}° draußen und kein Stress."]),
    ("montag", ["Montag. Mit {max}° wird die Woche schon.", "Neue Woche, neues Glück – bis {max}° heute."]),
    ("immer", ["{t}° draußen, alles im grünen Bereich.", "Heute zwischen {min}° und {max}°.",
               "{regen}.", "Draußen {t}°, gefühlt {f}°."]),
]
_LIBRARY_EN = [
    ("regen_bald", ["{regen} – keep the umbrella handy.", "{regen}. If you need to go out, now's the window.",
                    "{regen} – hood weather today.", "Still dry, but not for long: {regen}.",
                    "{regen}. Better bring the washing in.", "Rain is close: {regen}."]),
    ("regnet", ["It's raining – perfect moment for tea and a sketch.", "Wet outside, cosy inside.",
                "Rain at {t}°. A hooded jacket is a must today.", "{regen} – best stay inside until then.",
                "Grey and wet. Good time to clear the to-do pile."]),
    ("schnee", ["Snow! Drive carefully and pack gloves.", "Snowing at {t}° – time for the winter coat.",
                "Everything's white outside. Plan for slippery roads."]),
    ("gewitter", ["Thunderstorms around – better unplug your devices.", "It's rumbling. Don't take risks outside today."]),
    ("nebel", ["Pea-soup fog – drive with lights on.", "All foggy. Poor visibility, good mood anyway."]),
    ("frost", ["{t}° – don't forget to scrape the windscreen.", "Frosty at {t}°. A hat is worth it today.",
               "Below zero: pavements may be icy.", "Crisp and cold, {t}°. Layers are the way to go."]),
    ("kalt", ["Only {t}° – dress warmly.", "Chilly out, {t}°. Don't forget the scarf.",
              "{t}° and grey: hot-drink weather.", "Cool today, {max}° at most."]),
    ("warm", ["{t}° – T-shirt weather!", "Nice and warm, up to {max}°. Drink plenty.", "Summer feeling at {t}°.",
              "Up to {max}° today – don't forget sunscreen."]),
    ("boeen", ["Gusty today – secure loose things on the balcony.", "Windy outside. Your hair stands no chance today.",
               "Strong gusts – better leave the umbrella at home."]),
    ("sonnig", ["Plenty of sun – get out while it shines.", "Clear sky at {t}°. Lovely day.",
                "Sunny and {t}° – good mood guaranteed.", "Best light for photos today."]),
    ("wolkig", ["Cloudy but dry. We'll take it.", "Grey sky, {t}°. A quiet day.",
                "Clouds, but no rain in sight.", "Overcast at {t}°, otherwise all relaxed."]),
    ("abend", ["The day is almost done. {t}° outside.", "Evening in sight – at {t}° rather stay in.",
               "Evening, {t}° outside. Time to wind down."]),
    ("nacht", ["It's late. {t}° outside, bed is waiting.", "Bedtime? Only {t}° outside now."]),
    ("morgen", ["Good start! {t}° now and up to {max}° today.", "{t}° this morning, later up to {max}°.",
                "Coffee on, day on: up to {max}° today."]),
    ("wochenende", ["Weekend! Up to {max}° – enjoy it.", "Day off? {t}° outside and no stress."]),
    ("montag", ["Monday. With {max}° the week will be fine.", "New week, new luck – up to {max}° today."]),
    ("immer", ["{t}° outside, all good.", "Between {min}° and {max}° today.",
               "{regen}.", "{t}° outside, feels like {f}°."]),
]
_LIB_RECENT = []
_LIBRARY_GAMING_EN = [
    "{dauer} of gaming – time to rest your eyes for a bit.", "Round over. The graphics card can catch its breath.",
    "Well played! Now a glass of water, then carry on.", "{dauer} of {spiel}. Respect for the stamina.",
    "GPU at {gpu}°, that was some serious heating.", "Already {woche} of gaming this week – high score.",
    "Session over. Stretch a little, loosen your shoulders.", "Done with {spiel} for today? The couch is waiting.",
    "Game break! Your chair needs some fresh air too.", "Controller clocks off – well done.",
]
_LIBRARY_MUSIC_EN = [
    "Music on, mind off – just right.", "The playlist is running, the day is getting better.",
    "Volume up, mood up.", "{wtag} with a soundtrack – that works.",
    "Good music, good vibes. Keep it going.", "Work is twice as fun with music.",
    "A little desk dance? Nobody's watching.", "One more song, then coffee.",
    "Soundtrack for the {zeit}.", "Headphones on, world off.",
]
# Erweiterung der Spruch-Bibliothek (24.11.): mehr Abwechslung fuer alle ohne lokale KI. (deutsch, englisch)
_LIB_MORE = {
    "regen_bald": (["{regen}. Jetzt noch schnell raus, später lieber nicht.", "Der Himmel macht sich bereit: {regen}.",
                    "{regen} – Fahrrad heute vielleicht stehen lassen.", "Gleich wird's nass: {regen}. Fenster zu?"],
                   ["{regen}. Quick errands now, later rather not.", "The sky is getting ready: {regen}.",
                    "{regen} – maybe leave the bike at home today.", "It'll be wet soon: {regen}. Windows closed?"]),
    "regnet": (["Regenwetter – die beste Ausrede für Sofa und Decke.", "Es plätschert. Gute Zeit für eine Pause mit Tee.",
                "Nass draußen, {t}°. Schuhe mit dicker Sohle lohnen sich.", "Regen ans Fenster, Musik an – passt.",
                "Wer jetzt raus muss: Schirm nicht vergessen."],
               ["Rainy weather – the best excuse for sofa and blanket.", "It's pattering. Good time for a tea break.",
                "Wet outside, {t}°. Thick-soled shoes are worth it.", "Rain on the window, music on – fits.",
                "If you have to go out: don't forget the umbrella."]),
    "schnee": (["Schneeflocken bei {t}° – heute lieber etwas früher losfahren.", "Winter ist da. Handschuhe, Mütze, los.",
                "Schnee macht alles leiser. Genieß den Moment."],
               ["Snowflakes at {t}° – better leave a bit earlier today.", "Winter is here. Gloves, hat, go.",
                "Snow makes everything quieter. Enjoy the moment."]),
    "gewitter": (["Blitz und Donner in Sicht – drinnen ist es heute am schönsten.", "Gewitterlage. Fenster zu, Akkus voll."],
                 ["Thunder and lightning ahead – inside is the best place today.", "Storm situation. Windows shut, batteries charged."]),
    "nebel": (["Nebel wie im Film. Langsam fahren, Abstand halten.", "Grau in grau – der Nebel verzieht sich meist bis Mittag."],
              ["Fog like in a movie. Drive slowly, keep your distance.", "Grey on grey – fog usually lifts by noon."]),
    "frost": (["{t}° – die Heizung hat heute Hochsaison.", "Frost draußen. Wasser fürs Auto lieber mit Frostschutz.",
               "Eisig, {t}°. Handschuhe sind heute kein Luxus."],
              ["{t}° – the heating is in high season today.", "Frost outside. Better use antifreeze in the washer fluid.",
               "Icy, {t}°. Gloves aren't a luxury today."]),
    "kalt": (["{t}° – Jackenwetter, keine Diskussion.", "Kühl draußen, warm drinnen. Gute Kombi.",
              "Nur bis {max}° heute. Ein warmes Getränk hilft.", "Frischluft ja, aber mit Schal."],
             ["{t}° – jacket weather, no discussion.", "Cool outside, warm inside. Good combination.",
              "Only up to {max}° today. A warm drink helps.", "Fresh air yes, but with a scarf."]),
    "warm": (["{t}° – Fenster auf und Sommerluft rein.", "Warm heute, bis {max}°. Schatten suchen lohnt sich.",
              "Eiswetter! Bis {max}° heute.", "Sonnenbrille raus, es wird warm."],
             ["{t}° – open the window and let summer in.", "Warm today, up to {max}°. Worth looking for shade.",
              "Ice-cream weather! Up to {max}° today.", "Sunglasses out, it's getting warm."]),
    "boeen": (["Der Wind hat heute was vor – Mülltonnen festhalten.", "Böig draußen. Mütze sitzt besser als Frisur."],
              ["The wind has plans today – hold on to the bins.", "Gusty outside. A hat holds better than a hairstyle."]),
    "sonnig": (["Sonne pur bei {t}°. Ein kurzer Spaziergang lohnt sich.", "Blauer Himmel – perfekter Tag für Frischluft.",
                "Die Sonne meint es gut heute. Raus mit dir!", "Sonnig, {t}°. Vitamin D tanken."],
               ["Pure sunshine at {t}°. A short walk is worth it.", "Blue sky – perfect day for fresh air.",
                "The sun is generous today. Get outside!", "Sunny, {t}°. Top up on vitamin D."]),
    "wolkig": (["Wolkendecke, aber trocken. Ideal zum Durchziehen.", "Grau, aber friedlich. {t}° und kein Regen.",
                "Heute macht der Himmel Pause. {t}° draußen."],
               ["Cloud cover, but dry. Ideal for getting things done.", "Grey but peaceful. {t}° and no rain.",
                "The sky is taking a break today. {t}° outside."]),
    "abend": (["Abendmodus an. {t}° draußen, drinnen gemütlich.", "Zeit für den ruhigen Teil des Tages.",
               "Der Tag war lang genug. Füße hoch."],
              ["Evening mode on. {t}° outside, cosy inside.", "Time for the quiet part of the day.",
               "The day was long enough. Feet up."]),
    "nacht": (["Nachts {t}° – morgen geht's weiter.", "Bildschirm aus, Augen zu. Morgen ist auch noch ein Tag.",
               "Späte Stunde. Gute Nacht!"],
              ["{t}° at night – more tomorrow.", "Screen off, eyes closed. Tomorrow is another day.",
               "Late hour. Good night!"]),
    "morgen": (["Guten Morgen! Heute zwischen {min}° und {max}°.", "Neuer Tag, {t}° draußen. Los geht's.",
                "Frühstück, Kaffee, Wetter: bis {max}° heute."],
               ["Good morning! Between {min}° and {max}° today.", "New day, {t}° outside. Let's go.",
                "Breakfast, coffee, weather: up to {max}° today."]),
    "wochenende": (["Wochenende – heute zählt nur, was dir guttut.", "Kein Wecker, kein Stress, {t}° draußen.",
                    "Wochenendwetter: bis {max}°. Plan was Schönes."],
                   ["Weekend – today only what's good for you counts.", "No alarm, no stress, {t}° outside.",
                    "Weekend weather: up to {max}°. Plan something nice."]),
    "montag": (["Montag – Schritt für Schritt, {t}° draußen.", "Wochenstart. Kaffee hilft, {max}° auch."],
               ["Monday – step by step, {t}° outside.", "Start of the week. Coffee helps, so does {max}°."]),
    "immer": (["{t}° jetzt, höchstens {max}° heute.", "Wetter-Check: {t}°, gefühlt {f}°.", "Heute {min}° bis {max}° – plan entsprechend.",
               "Draußen {t}°. Alles unter Kontrolle."],
              ["{t}° now, up to {max}° today.", "Weather check: {t}°, feels like {f}°.", "{min}° to {max}° today – plan accordingly.",
               "{t}° outside. Everything under control."]),
}
for _tag, (_de, _en) in _LIB_MORE.items():
    next(lst for k, lst in _LIBRARY if k == _tag).extend(_de)
    next(lst for k, lst in _LIBRARY_EN if k == _tag).extend(_en)
_LIB_GAMING_MORE = (
    ["Pause verdient nach {dauer}. Kurz bewegen tut gut.", "GG! {spiel} darf sich jetzt ausruhen.",
     "Die Lüfter atmen auf – du darfst auch.", "Nach {dauer} {spiel}: Wasser trinken, Augen zur Ferne.",
     "Speicherstand gesichert? Dann ab in die Pause.", "Noch eine Runde? Erst mal strecken.",
     "Diese Woche {woche} gespielt. Ordentlich!", "Spiel aus, Fenster auf – frische Luft für dich."],
    ["Break earned after {dauer}. A little movement helps.", "GG! {spiel} can rest now.",
     "The fans are breathing easier – you may too.", "After {dauer} of {spiel}: drink water, look into the distance.",
     "Progress saved? Then time for a break.", "One more round? Stretch first.",
     "{woche} of gaming this week. Solid!", "Game off, window open – fresh air for you."],
)
_LIB_MUSIC_MORE = (
    ["Mit Musik läuft alles runder.", "{wtag}, gute Songs – mehr braucht's nicht.", "Musik an: Laune steigt, Stress sinkt.",
     "Der richtige Song zur richtigen Zeit.", "Mitsummen erlaubt.", "Playlist läuft, Gedanken auch.",
     "Ein guter Beat macht jede Aufgabe leichter.", "Musik ist die beste Begleitung am {wtag}."],
    ["Everything runs smoother with music.", "{wtag}, good songs – that's all you need.", "Music on: mood up, stress down.",
     "The right song at the right time.", "Humming along is allowed.", "The playlist is flowing, so are the thoughts.",
     "A good beat makes every task easier.", "Music is the best company on a {wtag}."],
)
_LIBRARY_GAMING = [
    "{dauer} gezockt – Zeit, die Augen kurz auszuruhen.", "Runde vorbei. Die Grafikkarte darf jetzt durchatmen.",
    "Gut gespielt! Jetzt ein Glas Wasser, dann geht's weiter.", "{dauer} {spiel}. Respekt für die Ausdauer.",
    "GPU bei {gpu}°, da wurde ordentlich geheizt.", "Diese Woche schon {woche} gespielt – Highscore im Zocken.",
    "Session beendet. Kurz strecken, Schultern lockern.", "{spiel} ist durch für heute? Die Couch wartet.",
    "Spielpause! Dein Stuhl braucht auch mal frische Luft.", "Feierabend für den Controller – gut gemacht.",
]
_LIBRARY_MUSIC = [
    "Musik an, Kopf aus – genau richtig so.", "Die Playlist läuft, der Tag wird gleich besser.",
    "Lautstärke hoch, Laune hoch.", "{wtag} mit Soundtrack – so lässt es sich aushalten.",
    "Gute Musik, gute Stimmung. Weiter so.", "Wer Musik hört, arbeitet doppelt so gern.",
    "Kleiner Tanz am Schreibtisch? Niemand schaut zu.", "Noch ein Song, dann Kaffee.",
    "Soundtrack für den {zeit}.", "Kopfhörer auf, Welt aus.",
]
_LIBRARY_GAMING += _LIB_GAMING_MORE[0]
_LIBRARY_GAMING_EN += _LIB_GAMING_MORE[1]
_LIBRARY_MUSIC += _LIB_MUSIC_MORE[0]
_LIBRARY_MUSIC_EN += _LIB_MUSIC_MORE[1]


def library_comment(rt, weather):
    """Regelbasierter Kommentar ohne KI: passende Kategorien sammeln, zufaellig waehlen, Wiederholungen meiden."""
    import random
    now = datetime.now()
    hint, wet = rain_hint(rt, weather)
    code, t = weather.get("code", 3), weather.get("temp", 10)
    raining = ((weather.get("precip_now") or 0) >= float(rt["weather"].get("rain_threshold_mm", 0.1))
               or code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82))
    tags = []
    if code in (95, 96, 99): tags.append("gewitter")
    if code in (71, 73, 75, 77, 85, 86): tags.append("schnee")
    if raining: tags.append("regnet")
    elif wet and hint.startswith("Regen ab"): tags.append("regen_bald")
    if code in (45, 48): tags.append("nebel")
    if t <= 0: tags.append("frost")
    elif t <= 6: tags.append("kalt")
    if weather.get("tmax", t) >= 24: tags.append("warm")
    if weather.get("gust", 0) >= int(rt["weather"].get("gust_warn_kmh", 40)): tags.append("boeen")
    if code in (0, 1) and weather.get("is_day", True): tags.append("sonnig")
    if code in (2, 3) and not wet: tags.append("wolkig")
    if 5 <= now.hour < 10: tags.append("morgen")
    elif 18 <= now.hour < 22: tags.append("abend")
    elif now.hour >= 22 or now.hour < 5: tags.append("nacht")
    if now.weekday() >= 5: tags.append("wochenende")
    elif now.weekday() == 0 and now.hour < 14: tags.append("montag")
    tags.append("immer")
    # Wetter-Kategorien zuerst (wichtiger als Tageszeit)
    pool = []
    for tag in tags[:3]:
        pool += next(s for k, s in (_LIBRARY_EN if _english() else _LIBRARY) if k == tag)
    recent = set(_LIB_RECENT) | {h for h in comment_history()}
    fresh = [p for p in pool if p not in recent and p.format(t=t, max=weather.get("tmax", t), min=weather.get("tmin", t),
                                                           f=weather.get("feels", t), regen=hint) not in recent] or pool
    pick = random.choice(fresh)
    hint = tr(hint)
    _LIB_RECENT.append(pick)
    del _LIB_RECENT[:-12]
    text = pick.format(t=t, max=weather.get("tmax", t), min=weather.get("tmin", t), f=weather.get("feels", t), regen=hint)
    return text[0].upper() + text[1:]


def _norm_words(text):
    return set(re.sub(r"[^a-zäöüß0-9 ]", " ", (text or "").lower()).split())


def is_repeat(text, history):
    """Gleich oder sehr aehnlich (mehr als 60 % gleiche Woerter) wie ein frueherer Spruch?"""
    words = _norm_words(text)
    if not words:
        return True
    for old in history[-40:]:
        ow = _norm_words(old)
        if ow and len(words & ow) / max(1, len(words | ow)) > 0.6:
            return True
    return False


def comment_history():
    return list((_claude_load() or {}).get("history", []))


def library_context_comment(rt, context, info):
    import random
    en = _english()
    pool = (_LIBRARY_GAMING_EN if en else _LIBRARY_GAMING) if context == "gaming" else (_LIBRARY_MUSIC_EN if en else _LIBRARY_MUSIC)
    hist = comment_history()
    now = datetime.now()
    values = {"dauer": info.get("dauer", "Eine Runde"), "spiel": info.get("spiel", "Das Spiel"), "gpu": info.get("gpu", "?"),
              "woche": info.get("woche", "einiges"), "wtag": ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag",
                                                            "Samstag", "Sonntag"][now.weekday()],
              "zeit": "Morgen" if now.hour < 11 else ("Nachmittag" if now.hour < 18 else "Abend")}
    if en:
        values.update(dauer=info.get("dauer", "A round"), spiel=info.get("spiel", "the game"),
                      wtag=["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][now.weekday()],
                      zeit="morning" if now.hour < 11 else ("afternoon" if now.hour < 18 else "evening"))
    texts = []
    for p in pool:
        try:
            if ("{gpu}" in p and values["gpu"] == "?") or ("{woche}" in p and values["woche"] == "einiges"):
                continue
            texts.append(p.format(**values))
        except Exception:
            pass
    fresh = [t for t in texts if not is_repeat(t, hist)] or texts
    return random.choice(fresh)


_OLLAMA_UP = {"at": 0.0, "up": False}


def ollama_available(rt):
    """Laeuft eine lokale KI (Ollama)? Kurzer Verbindungstest, Ergebnis 5 min gemerkt."""
    if time.time() - _OLLAMA_UP["at"] < 300:
        return _OLLAMA_UP["up"]
    url = ((rt.get("claude") or {}).get("ollama_url") or OLLAMA_DEFAULT_URL).split("//")[-1].split("/")[0]
    host, _, port = url.partition(":")
    try:
        with socket.create_connection((host or "127.0.0.1", int(port or 11434)), timeout=0.5):
            up = True
    except Exception:
        up = False
    _OLLAMA_UP.update(at=time.time(), up=up)
    return up


def comment_source(rt):
    """Gewaehlte Quelle; "auto" = lokale KI, wenn vorhanden, sonst Spruch-Bibliothek (nicht jeder hat Ollama)."""
    source = (rt.get("claude") or {}).get("source", "auto")
    if source == "auto":
        return "ollama" if ollama_available(rt) else "library"
    return source


def generate_comment(rt, facts, weather, context="wetter", info=None):
    """Erzeugt den Kommentar mit der gewaehlten Quelle. Wiederholt er einen frueheren Spruch, wird einmal
    mit hoeherer Temperatur nachgefragt; danach springt die Spruch-Bibliothek ein."""
    cl = rt.get("claude") or {}
    source = comment_source(rt)
    hist = comment_history()
    err = None
    if source in ("claude", "ollama"):
        ask = claude_request_comment if source == "claude" else ollama_request_comment
        label = "Claude" if source == "claude" else "Lokal"
        for temperature in (0.9, 1.15):
            result, err = ask(rt, facts, context=context, avoid=hist[-8:], temperature=temperature)
            if not result:
                break
            if not is_repeat(result["text"], hist):
                return dict(result, source=label), None
            hist = hist + [result["text"]]
            err = "Wiederholung"
    if source == "library" or cl.get("fallback_library", True):
        text = library_comment(rt, weather) if context == "wetter" else library_context_comment(rt, context, info or {})
        return {"text": text, "in": 0, "out": 0, "source": "Spruch"}, err
    return None, err


def _remember(data, text):
    hist = list(data.get("history", []))
    hist.append(text)
    data["history"] = hist[-60:]


def user_active(rt):
    """Aktiv = in den letzten idle_after_minutes Maus oder Tastatur benutzt."""
    cl = rt.get("claude") or {}
    try:
        return get_idle_seconds() < float(cl.get("idle_after_minutes", 5)) * 60
    except Exception:
        return True


def activity_minutes(rt, active_key, idle_key, active_default, idle_default):
    cl = rt.get("claude") or {}
    key, default = (active_key, active_default) if user_active(rt) else (idle_key, idle_default)
    return float(cl.get(key, default))


def claude_comment_due(rt, facts):
    cl = rt.get("claude") or {}
    data = _claude_load()
    today = datetime.now().strftime("%Y-%m-%d")
    count = data.get("count", 0) if data.get("day") == today else 0
    if count >= int(cl.get("daily_request_limit", 60)):
        return False
    age = time.time() - float(data.get("at", 0))
    refresh = max(5, activity_minutes(rt, "refresh_active_minutes", "refresh_idle_minutes", 20, 60)) * 60
    if age >= refresh:
        return True
    return age >= 600 and data.get("sig") != _claude_signature(facts)


def refresh_claude_comment(rt, weather, wait=False):
    """Holt bei Bedarf einen neuen Kommentar im Hintergrund, damit die Rotation nie wartet."""
    cl = rt.get("claude") or {}
    if not cl.get("comment_enabled", False) or _CLAUDE["busy"]:
        return
    try:
        facts = claude_weather_facts(rt, weather)
    except Exception as e:
        debug_log(f"claude facts error: {e}")
        return
    if not wait and not claude_comment_due(rt, facts):
        return
    if comment_source(rt) == "ollama" and not wait:
        try:
            if rt["gaming"].get("enabled", True) and detect_game_active(rt)[0]:
                return  # waehrend eines Spiels die Grafikkarte nicht mit der lokalen KI belasten
        except Exception:
            pass

    def work():
        try:
            result, err = generate_comment(rt, facts, weather)
            data = dict(_claude_load())
            today = datetime.now().strftime("%Y-%m-%d")
            if data.get("day") != today:
                data.update(day=today, count=0, tokens_in=0, tokens_out=0)
            data["count"] = data.get("count", 0) + 1
            data["at"] = time.time()
            if result:
                _remember(data, result["text"])
                data.update(text=result["text"], sig=_claude_signature(facts), lang=i18n.LANG if i18n else "de", made=datetime.now().strftime("%H:%M"),
                            source=result.get("source", "Claude"), error=err,
                            tokens_in=data.get("tokens_in", 0) + result["in"],
                            tokens_out=data.get("tokens_out", 0) + result["out"])
            else:
                data["error"] = err
                if err == "kein API-Schluessel":
                    data["count"] -= 1
                if not _CLAUDE["warned"] or err != "kein API-Schluessel":
                    debug_log(f"Kommentar: {err}")
                    _CLAUDE["warned"] = True
            if result and err and not _CLAUDE.get("fallback_logged"):
                debug_log(f"Kommentar: {err} - Spruch-Bibliothek springt ein")
                _CLAUDE["fallback_logged"] = True
            _claude_save(data)
        finally:
            _CLAUDE["busy"] = False

    _CLAUDE["busy"] = True
    if wait:
        work()
    else:
        import threading
        threading.Thread(target=work, name="claude", daemon=True).start()


def claude_comment_text(rt, max_age_hours=3):
    cl = rt.get("claude") or {}
    if not cl.get("comment_enabled", False):
        return None
    data = _claude_load()
    if not data.get("text") or time.time() - float(data.get("at", 0)) > max_age_hours * 3600:
        return None
    if data.get("lang", "de") != (i18n.LANG if i18n else "de"):
        return None                              # Kommentar in der alten Sprache nicht mehr zeigen
    return data["text"]


def build_claude_image(rt, text, made=None, source=None, title="Kommentar"):
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    accent = hex_to_rgb((rt.get("claude") or {}).get("accent_color", "#d97757"), (217, 119, 87))
    label = source or {"claude": "Claude", "ollama": "Lokal", "library": "Spruch"}.get(comment_source(rt), "")
    _header(draw, title, f"{label} · {made}" if made else label, accent)
    # Text so gross wie moeglich, maximal 5 Zeilen
    for size in (26, 24, 22, 20, 18, 16, 15):
        f = _font(size, bold=True)
        lines = _wrap_px(draw, text, f, 206, 6)
        if len(lines) <= 5 and not lines[-1].endswith("…"):
            break
    lh = int(size * 1.25)
    y = 58 + max(0, (170 - lh * len(lines)) // 2)
    draw.line((14, 56, 14, 226), fill=accent, width=3)
    for line in lines:
        draw.text((24, y), line, font=f, fill=_white(rt))
        y += lh
    return img


_CTX_JOBS = {}


def context_comment_async(rt, context, facts, info):
    """Startet die Erzeugung eines Kommentars fuer einen Bereich (gaming/musik) im Hintergrund."""
    cl = rt.get("claude") or {}
    if not cl.get("comment_enabled", False):
        return None
    job = {"done": False, "text": None, "source": None, "started": time.time()}

    def work():
        try:
            result, err = generate_comment(rt, facts, None, context=context, info=info)
            if result:
                data = dict(_claude_load())
                _remember(data, result["text"])
                ctx = dict(data.get("ctx", {}))
                ctx[context] = {"text": result["text"], "source": result.get("source"), "at": time.time(),
                                "made": datetime.now().strftime("%H:%M")}
                data["ctx"] = ctx
                _claude_save(data)
                job.update(text=result["text"], source=result.get("source"))
            elif err:
                debug_log(f"Kommentar ({context}): {err}")
        except Exception as e:
            debug_log(f"Kommentar ({context}) Fehler: {e}")
        finally:
            job["done"] = True

    import threading
    threading.Thread(target=work, name=f"comment-{context}", daemon=True).start()
    _CTX_JOBS[context] = job
    return job


def gaming_comment_facts(rt, summary):
    now = datetime.now()
    mins = int(summary.get("duration_s", 0)) // 60
    dauer = f"{mins // 60} h {mins % 60} min" if mins >= 60 else f"{mins} min"
    facts = [f"Zeit: {WEEKDAYS_DE[now.weekday()]} {now:%H:%M}", f"Spiel: {summary.get('game', '')}", f"Spieldauer: {dauer}"]
    info = {"dauer": dauer, "spiel": summary.get("game", "Das Spiel")}
    if summary.get("gpu_temp_max") is not None:
        facts.append(f"GPU max: {summary['gpu_temp_max']:.0f} °C")
        info["gpu"] = f"{summary['gpu_temp_max']:.0f}"
    try:
        week = gaming_week_stats(rt["gaming"])
        wm = int(week["total_s"]) // 60
        info["woche"] = f"{wm // 60} h {wm % 60} min" if wm >= 60 else f"{wm} min"
        facts.append(f"Spielzeit diese Woche: {info['woche']}")
    except Exception:
        pass
    return facts, info


def music_comment_facts(track):
    now = datetime.now()
    facts = [f"Zeit: {WEEKDAYS_DE[now.weekday()]} {now:%H:%M}"]
    if track.get("title"):
        facts.append(f"Titel: {track['title']}")
    if track.get("artist"):
        facts.append(f"Künstler: {track['artist']}")
    return facts, {}


def show_context_comment(rt, job, title, seconds, wait_seconds=25, interrupt=True):
    """Wartet kurz auf den Kommentar und zeigt ihn als Seite."""
    if not job:
        return False
    end = time.time() + wait_seconds
    while not job["done"] and time.time() < end:
        heartbeat("kommentar")
        time.sleep(0.5)
    if not job.get("text"):
        return False
    img = build_claude_image(rt, job["text"], datetime.now().strftime("%H:%M"), job.get("source"), title=title)
    if not upload_image(rt, img, "comment_ctx.jpg"):
        return False
    if interrupt:
        return sleep_interruptible(seconds)
    end = time.time() + seconds
    while time.time() < end:
        heartbeat("kommentar")
        time.sleep(0.5)
    return False


def show_claude_page(rt):
    cl = rt.get("claude") or {}
    if not cl.get("comment_enabled", False) or cl.get("placement", "page") != "page":
        return False
    try:
        refresh_claude_comment(rt, fetch_weather(rt))
    except Exception:
        pass
    text = claude_comment_text(rt)
    if not text:
        return False
    every = activity_minutes(rt, "show_every_active_minutes", "show_every_idle_minutes", 10, 45) * 60
    if every and time.time() - _CLAUDE.get("shown_at", 0.0) < every:
        return False  # nicht in jeder Runde - nur alle paar Minuten
    _CLAUDE["shown_at"] = time.time()
    data = _claude_load()
    if upload_image(rt, build_claude_image(rt, text, data.get("made"), data.get("source")), "claude.jpg"):
        return sleep_interruptible(int(cl.get("comment_seconds", 12)))
    return False


# ---------------------------------------------------------------- Claude-Verbrauch (Statuszeile von Claude Code)

_CU_LABELS = {"five_hour": "Session", "seven_day": "Woche"}


def _usage_battery(draw, x0, y0, x1, y1, pct, color, cells=10):
    """Akku-Balken: Rahmen, Pluspol rechts, gefuellte Zellen nach Verbrauch."""
    nub = 6
    draw.rounded_rectangle([x0, y0, x1 - nub, y1], radius=4, outline=(150, 150, 158), width=2)
    draw.rectangle([x1 - nub + 1, y0 + (y1 - y0) // 3, x1, y1 - (y1 - y0) // 3], fill=(150, 150, 158))
    ix0, iy0, ix1, iy1 = x0 + 5, y0 + 5, x1 - nub - 5, y1 - 5
    gap = 3
    cw = (ix1 - ix0 - gap * (cells - 1)) / float(cells)
    full = (pct or 0) / 100.0 * cells
    for i in range(cells):
        cx0 = int(round(ix0 + i * (cw + gap)))
        cx1 = int(round(ix0 + i * (cw + gap) + cw))
        color = claude_usage.cell_color(i, cells)       # Stufen gruen -> rot
        if i + 1 <= full:
            draw.rectangle([cx0, iy0, cx1, iy1], fill=color)
        elif i < full:                                   # angebrochene Zelle anteilig
            draw.rectangle([cx0, iy0, cx0 + max(1, int((cx1 - cx0) * (full - i))), iy1], fill=color)
        else:
            draw.rectangle([cx0, iy0, cx1, iy1], fill=(34, 34, 40))


def _usage_detail(key, usage, tokens, now):
    """Kleine Zeile unter dem Akku: Tokens (geschaetzt) und bei der Woche die Restzeit."""
    parts = []
    tk = (tokens or {}).get(key) or {}
    if tk.get("used"):
        txt = f"{claude_usage.fmt_tokens(tk['used'])} Tokens"
        if tk.get("left"):
            txt += f" · ≈{claude_usage.fmt_tokens(tk['left'])} " + tr("übrig")
        parts.append(txt)
    w = usage.get(key)
    if key == "seven_day" and w and w.get("resets_at"):
        parts.append(tr("Reset in") + " " + claude_usage.fmt_left(w["resets_at"] - now))
    return " · ".join(parts)


def build_claude_usage_image(rt, usage=None, now=None, tokens=None):
    now = now or time.time()
    if usage is None and claude_usage:
        usage = claude_usage.read_usage(now)
    img = Image.new("RGB", IMG_SIZE, color=BG_COLOR)
    draw = ImageDraw.Draw(img)
    soft, dim = (232, 232, 236), (125, 125, 135)
    stale = usage and usage["age"] > 15 * 60
    _header(draw, "Claude", tr(claude_usage.fmt_age(usage["age"])) if stale else None, (200, 150, 70))
    if not usage:
        draw.text((120, 96), tr("Noch keine Daten"), font=_font(18, bold=True), fill=soft, anchor="ma")
        y = 128
        for line in _wrap_px(draw, tr("Claude Code öffnen und eine Nachricht schicken."), _font(13), 200, 3):
            draw.text((120, y), line, font=_font(13), fill=dim, anchor="ma")
            y += 18
        return img
    if tokens is None:
        try:
            tokens = claude_usage.token_summary(usage, now)
        except Exception:
            tokens = {}
    for key, y in (("five_hour", 50), ("seven_day", 108)):
        w = usage.get(key)
        pct = w["pct"] if w else None
        col = claude_usage.level_color(pct)
        draw.text((14, y), tr(_CU_LABELS[key]), font=_font(13), fill=dim)
        draw.text((226, y - 4), f"{pct:.0f}%" if pct is not None else "–", font=_font(22, bold=True), fill=col, anchor="ra")
        _usage_battery(draw, 14, y + 18, 226, y + 40, pct, col)
        detail = _usage_detail(key, usage, tokens, now)
        if detail:
            draw.text((14, y + 43), detail, font=_fit_font(draw, detail, 212, 11, 9, bold=False), fill=dim)
        # Ampelfarben behalten, auch im Gold-Theme (Prozentzahl + Akku)
        img.info.setdefault("protect", []).append((150, y - 6, 228, y + 17, "meter"))
        img.info["protect"].append((14, y + 18, 228, y + 41, "meter"))
    draw.line([(14, 166), (226, 166)], fill=(48, 44, 36), width=1)
    s = usage.get("five_hour")
    if s and s.get("resets_at"):
        main = tr("Reset in") + " " + claude_usage.fmt_left(s["resets_at"] - now)
    else:
        main = tr("Session frei")
    draw.text((120, 170), main, font=_fit_font(draw, main, 212, 18, 12), fill=soft, anchor="ma")
    p = claude_usage.pace(usage, "five_hour", now)
    if p:
        if p[0] == "ok":
            txt, col = tr("Tempo reicht bis zum Reset"), (80, 200, 110)
        else:
            txt, col = tr("Tempo: leer in") + " ~" + claude_usage.fmt_left(p[1]), (235, 70, 60)
        draw.text((120, 194), txt, font=_fit_font(draw, txt, 212, 11, 9, bold=False), fill=col, anchor="ma")
        img.info.setdefault("protect", []).append((14, 192, 226, 207, "meter"))
    st =claude_usage.ping_stats() if (rt.get("claude_usage") or {}).get("ping_minutes") else None
    if st and st.get("count"):           # Verbrauch der Auto-Abfragen selbst
        txt = tr("Abfragen heute") + f": {st['count']}× · {claude_usage.fmt_tokens(st.get('tokens'))} Tokens"
        draw.text((120, 209), txt, font=_fit_font(draw, txt, 212, 10, 8, bold=False), fill=dim, anchor="ma")
    return img


def claude_usage_pinned(rt):
    """Fest auf der Claude-Seite: Modus "fest" oder "nach Verbrauch" ab der Schwelle (Standard 80 %)."""
    return claude_usage is not None and claude_usage.pinned(rt.get("claude_usage") or {})


_CU_SHOWN = {"at": 0.0}


def show_claude_usage(rt):
    """Seite in der Rotation - nur wenn es frische Werte gibt."""
    if not claude_usage:
        return False
    cu = rt.get("claude_usage") or {}
    usage = claude_usage.read_usage()
    if not usage or usage["age"] > float(cu.get("max_age_hours", 24)) * 3600:
        return False
    if upload_image(rt, build_claude_usage_image(rt, usage), "claude_usage.jpg"):
        _CU_SHOWN["at"] = time.time()
        return sleep_interruptible(int(cu.get("seconds", 15)))
    return False


def claude_music_slot(rt):
    """Claude waehrend Musik: (Abstand, Anzeigedauer) in Sekunden oder (None, None).
    Ausser bei "normal": alle 2 Minuten 10 s; ist die Seite gerade fest (Modus fest / ab 80 %), Musik und Claude im Wechsel."""
    if not claude_usage:
        return None, None
    cu = rt.get("claude_usage") or {}
    if claude_usage.mode(cu) == "normal":
        return None, None
    usage = claude_usage.read_usage()
    if not usage or usage["age"] > float(cu.get("max_age_hours", 24)) * 3600:
        return None, None
    if claude_usage.pinned(cu, usage):
        show = int(cu.get("seconds", 15))
        return show + int(cu.get("music_alt_seconds", 20)), show
    return int(cu.get("music_every_seconds", 120)), int(cu.get("music_show_seconds", 10))


def show_claude_usage_brief(rt, seconds):
    if upload_image(rt, build_claude_usage_image(rt), "claude_usage.jpg"):
        _CU_SHOWN["at"] = time.time()
        _sleep_with_mic(rt, seconds)
    else:
        _CU_SHOWN["at"] = time.time()          # Uhr nicht erreichbar: nicht sofort erneut versuchen


def maybe_interleave_claude_usage(rt):
    """Im Wechsel: nach jeder anderen Seite wieder Claude (Modus "im Wechsel" oder "nach Verbrauch" ab 60 %).
    Nicht doppelt hintereinander, wenn die Seite davor nichts gezeigt hat."""
    if not claude_usage or not claude_usage.interleave(rt.get("claude_usage") or {}):
        return False
    if time.time() - _CU_SHOWN["at"] < int((rt.get("claude_usage") or {}).get("seconds", 15)) + 5:
        return False
    return show_claude_usage(rt)


def handle_claude_usage_pin(rt):
    """Dauer-Modus: Uhr bleibt auf der Claude-Seite. Spiel und Abwesenheit gehen weiterhin vor."""
    if not claude_usage_pinned(rt):
        return False
    debug_log("Claude-Verbrauch: Dauer-Modus an")
    try:
        code_mtime = os.path.getmtime(os.path.abspath(__file__))
    except OSError:
        code_mtime = None
    while True:
        heartbeat("claude_usage")
        rt = get_runtime(load_config())
        handle_resume(rt)
        apply_brightness(rt)
        mic_tick(rt)
        if not claude_usage_pinned(rt):
            debug_log("Claude-Verbrauch: Dauer-Modus aus")
            return True
        if away_blocks_rotation(rt):
            return True
        if rt["gaming"].get("enabled", True) and detect_game_active(rt)[0]:
            return True
        if not is_clock_reachable(rt):
            return True                 # Hauptschleife kuemmert sich (Suche, Widget-Daten)
        if rt["music"].get("priority", True) and get_now_playing(rt):
            return True                 # Musik geht vor (Claude wird dort im Wechsel eingeblendet)
        upload_image_if_changed(rt, build_claude_usage_image(rt), "claude_usage.jpg")
        try:
            fetch_weather(rt)               # Widget zeigt links weiter das Wetter (sonst "wartet auf SmartClock")
        except Exception:
            pass
        widget_state_tick(rt)
        try:
            if code_mtime and not getattr(sys, "frozen", False) and os.path.getmtime(os.path.abspath(__file__)) != code_mtime:
                return True                 # Code geaendert -> Hauptschleife startet ueber den Watchdog neu
        except OSError:
            pass
        _sleep_with_mic(rt, 5)


# ---------------------------------------------------------------- Aufraeumen (regelmaessig)

HOUSEKEEPING_STATE = os.path.join(SCRIPT_DIR, "cache", "housekeeping.json")
_BAK_RE = re.compile(r"\.bak_(\d{8})_(\d{6})$")


def _bak_time(name, path):
    m = _BAK_RE.search(name)
    if m:
        try:
            return datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        except ValueError:
            pass
    return datetime.fromtimestamp(os.path.getmtime(path))


def run_housekeeping(rt):
    """1) Neue *.bak_<datum>-Dateien aus dem Projektordner nach backups/code verschieben.
    2) Sicherungen aelter als keep_days in Monats-ZIPs unter backups/archiv packen. Nichts geht verloren:
       Einzeldateien werden erst entfernt, wenn sie im geprueften ZIP stecken."""
    import zipfile
    mt = rt.get("maintenance") or {}
    code_dir = os.path.join(SCRIPT_DIR, "backups", "code")
    arch_dir = os.path.join(SCRIPT_DIR, "backups", "archiv")
    os.makedirs(code_dir, exist_ok=True)
    moved = archived = 0
    for name in os.listdir(SCRIPT_DIR):
        src = os.path.join(SCRIPT_DIR, name)
        if not os.path.isfile(src) or not _BAK_RE.search(name):
            continue
        dst = os.path.join(code_dir, name)
        if not os.path.exists(dst):
            try:
                os.replace(src, dst)
                moved += 1
            except OSError:
                pass
    keep_days = max(7, int(mt.get("keep_days", 30)))
    limit = datetime.now() - timedelta(days=keep_days)
    groups = {}
    for name in os.listdir(code_dir):
        path = os.path.join(code_dir, name)
        if os.path.isfile(path):
            t = _bak_time(name, path)
            if t < limit:
                groups.setdefault(t.strftime("%Y-%m"), []).append((name, path))
    if groups:
        os.makedirs(arch_dir, exist_ok=True)
    for month, files in groups.items():
        zpath = os.path.join(arch_dir, f"backups_{month}.zip")
        try:
            with zipfile.ZipFile(zpath, "a", compression=zipfile.ZIP_DEFLATED) as z:
                have = set(z.namelist())
                for name, path in files:
                    if name not in have:
                        z.write(path, arcname=name)
            with zipfile.ZipFile(zpath) as z:
                ok_names = set(z.namelist()) if z.testzip() is None else set()
            for name, path in files:
                if name in ok_names:
                    os.remove(path)
                    archived += 1
        except Exception as e:
            debug_log(f"Aufraeumen: ZIP {month} fehlgeschlagen: {e}")
    debug_log(f"Aufraeumen: {moved} Sicherungen nach backups/code verschoben, {archived} in Monats-ZIPs archiviert")
    return moved, archived


_HOUSEKEEPING = {"checked": 0.0}


def maybe_housekeeping(rt):
    """Hoechstens alle interval_hours, im Hintergrund, damit die Uhr nicht wartet."""
    mt = rt.get("maintenance") or {}
    if not mt.get("enabled", True) or time.time() - _HOUSEKEEPING["checked"] < 600:
        return
    _HOUSEKEEPING["checked"] = time.time()
    state = _read_json_cache(HOUSEKEEPING_STATE) or {}
    if time.time() - float(state.get("last", 0)) < float(mt.get("interval_hours", 24)) * 3600:
        return

    def work():
        try:
            moved, archived = run_housekeeping(rt)
            _write_json_cache(HOUSEKEEPING_STATE, {"last": time.time(), "moved": moved, "archived": archived,
                                                   "time": datetime.now().strftime("%Y-%m-%d %H:%M")})
        except Exception as e:
            debug_log(f"Aufraeumen Fehler: {e}")

    import threading
    threading.Thread(target=work, name="housekeeping", daemon=True).start()


def weather_day_page_wanted(rt, which):
    w = rt["weather"]
    if not w.get("smart_day_pages", True):
        return True
    evening = datetime.now().hour >= int(w.get("tomorrow_from_hour", 17))
    return evening if which == "tomorrow" else not evening


def start_auto_location():
    """Ort automatisch bestimmen (locate.py, eigener Prozess) - erste Ortung nach 60 s, dann alle 6 h."""
    if not IS_WINDOWS:
        return                                  # Windows-Standortdienst; unter Linux gilt der eingestellte Ort
    try:
        import locate
        locate.start_background(log=debug_log)
    except Exception as e:
        debug_log(f"auto location start error: {e}")


def _check_packages():
    """Windows-Pakete (Musik, Ortung) pruefen und bei Bedarf selbst reparieren - VOR allen winrt-Importen,
    sonst sind die Dateien gesperrt. Heartbeat laeuft weiter, damit der Watchdog nicht eingreift."""
    if not IS_WINDOWS:
        return                                  # WinRT gibt es nur unter Windows
    try:
        import threading
        import deps_doctor
        res = {}
        t = threading.Thread(target=lambda: res.setdefault("r", deps_doctor.run_once(log=debug_log)), daemon=True)
        t.start()
        for _ in range(120):                    # max. 10 min (pip)
            t.join(5)
            if not t.is_alive():
                break
            heartbeat("pakete")
    except Exception as e:
        debug_log(f"Paketpruefung Fehler: {e}")


def main():
    _check_packages()
    start_auto_location()
    debug_log("SmartClock gestartet (Wetter v3 + Gaming v2.1 + Abwesenheit + Musik-Fix COM/MTA + Musikquellen + Sonne/Regenalarm/Standby + Gaming-Wochenbilanz + Mikrofon-Overlay)")
    try:
        import importlib.util as _iu
        mods = {m: bool(_iu.find_spec(m)) for m in ("psutil", "pynvml", "pycaw", "comtypes")}
        debug_log(f"Gaming-Module: {mods}, NVML aktiv={_init_nvml()}, Mikro stumm={mic_is_muted()}")
    except Exception as e:
        debug_log(f"Gaming-Modulcheck Fehler: {e}")
    recover_gaming_checkpoint()
    start_power_watcher()
    if claude_usage and not getattr(sys, "frozen", False):
        claude_usage.start_ping_thread(lambda: (load_config().get("claude_usage") or {}).get("ping_minutes", 0), debug_log)
    try:
        _code_mtime = os.path.getmtime(os.path.abspath(__file__))
    except Exception:
        _code_mtime = None
    while True:
        # Code geaendert (z. B. neues Feature) -> sauber beenden, der Watchdog startet die neue Version
        if _code_mtime and not getattr(sys, "frozen", False):
            try:
                if os.path.getmtime(os.path.abspath(__file__)) != _code_mtime:
                    debug_log("Code geaendert - Neustart ueber Watchdog")
                    sys.exit(0)
            except OSError:
                pass
        heartbeat("start")
        rt = get_runtime(load_config())
        handle_resume(rt)
        maybe_housekeeping(rt)
        if not is_clock_reachable(rt):
            try:
                if maybe_rediscover(rt):
                    continue
            except Exception as e:
                debug_log(f"discover error: {e}")
            # Uhr nicht da (z. B. AP-Modus): Desktop-Widget trotzdem mit Wetter + Lebenszeichen versorgen
            try:
                fetch_weather(rt)
            except Exception:
                pass
            _WIDGET_TICK["at"] = 0.0
            widget_state_tick(rt)
            _FW["at"] = 0.0                 # kommt die Uhr zurueck (evtl. neu geflasht), Firmware neu pruefen
            time.sleep(15)
            continue
        _DISCOVER["failures"] = 0
        try:
            if sync_backend(rt):
                continue                    # Config geaendert -> mit neuer Betriebsart weiter
        except Exception as e:
            debug_log(f"Firmware-Erkennung: {e}")
        apply_brightness(rt)
        try:
            if handle_gaming_priority(rt):
                continue
            if handle_away(rt):
                continue
            if handle_music_priority(rt):       # Musik geht vor, Claude wird dort kurz eingeblendet
                continue
            if handle_claude_usage_pin(rt):
                continue
            order = list(rt["pages"].get("order", DEFAULT_CONFIG["pages"]["order"]))
            weather = None
            for page in order:
                heartbeat("rotation")
                rt = get_runtime(load_config())
                mic_tick(rt)
                if handle_gaming_priority(rt):
                    break
                if away_blocks_rotation(rt):
                    break
                if claude_usage_pinned(rt):
                    break
                if handle_music_priority(rt):
                    break
                alarm = rain_alarm_due(rt)
                if alarm and show_rain_alarm(rt, alarm):
                    break
                palarm = pressure_alarm_due(rt)
                if palarm and show_pressure_alarm(rt, palarm):
                    break
                if page == "weather_alerts":
                    if show_weather_alerts(rt):
                        break
                elif page == "pollen":
                    if show_pollen(rt):
                        break
                elif page == "messages":
                    if show_messages(rt):
                        break
                elif page == "moon":
                    if show_moon(rt):
                        break
                elif page == "deals":
                    if show_deals(rt):
                        break
                elif page == "claude":
                    if show_claude_page(rt):
                        break
                elif page == "claude_usage":
                    if show_claude_usage(rt):
                        break
                elif page == "music":
                    maybe_show_now_playing(rt)
                elif page == "weather_now":
                    weather, music_started = show_weather_now(rt)
                    if music_started:
                        break
                elif page == "next_appointment":
                    if show_appointment_once(rt):
                        break
                elif page == "weather_today":
                    if not weather_day_page_wanted(rt, "today"):
                        continue
                    weather = weather or fetch_weather(rt)
                    if show_weather_today(rt, weather):
                        break
                elif page == "weather_tomorrow":
                    if not weather_day_page_wanted(rt, "tomorrow"):
                        continue
                    weather = weather or fetch_weather(rt)
                    if show_weather_tomorrow(rt, weather):
                        break
                if page != "claude_usage" and maybe_interleave_claude_usage(rt):
                    break
        except Exception as e:
            debug_log(f"main error: {e}")
            time.sleep(10)


if __name__ == "__main__":
    main()
