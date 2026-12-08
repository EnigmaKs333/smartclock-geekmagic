"""SmartClock Studio - Einstellungs-App fuer die GeekMagic SmallTV.

Doppelklick startet die App ohne Konsolenfenster. Voraussetzung einmalig: install_app_deps.bat
Alle Aenderungen landen in geekmagic_app_config.json; das laufende SmartClock-Skript liest die
Config bei jedem Durchlauf neu ein, ein Neustart ist nicht noetig.
"""
import copy
import json
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import colorchooser, messagebox

import customtkinter as ctk

try:                                     # Sprache Deutsch/Englisch (i18n.py) - Texte werden beim Anzeigen uebersetzt
    import i18n
    tr = i18n.tr
    i18n.install_tk(tk)
    i18n.install_ctk(ctk)
except Exception:
    i18n = None

    def tr(t):
        return t
from PIL import Image

try:  # EXE: Daten unter %LOCALAPPDATA%\\SmartClock, als Skript: dieser Ordner
    from sc_paths import DATA_DIR as APP_DIR, FROZEN as _FROZEN
except ImportError:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    _FROZEN = False
sys.path.insert(0, APP_DIR)
CONFIG_FILE = os.path.join(APP_DIR, "geekmagic_app_config.json")
BACKUP_DIR = os.path.join(APP_DIR, "backups", "config")
LOG_FILE = os.path.join(APP_DIR, "smartclock_debug.log")
HEARTBEAT_FILE = os.path.join(APP_DIR, "smartclock_heartbeat.json")
SESSIONS_FILE = os.path.join(APP_DIR, "gaming_sessions.json")
ICON_FILE = os.path.join(APP_DIR, "assets", "smartclock.ico")
STARTUP_DIR = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs", "Startup")
STARTUP_FILE = os.path.join(STARTUP_DIR, "SmartClock.vbs")


def pythonw_path():
    exe = sys.executable
    cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
    return cand if os.path.exists(cand) else exe


def ensure_icon():
    """Erzeugt einmalig ein App-Icon (goldener Ring mit Zeigern auf Schwarz)."""
    if os.path.exists(ICON_FILE):
        return ICON_FILE
    try:
        from PIL import ImageDraw
        os.makedirs(os.path.dirname(ICON_FILE), exist_ok=True)
        img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((8, 8, 248, 248), radius=52, fill=(13, 13, 16, 255))
        d.ellipse((40, 40, 216, 216), outline=(212, 162, 76, 255), width=16)
        d.line((128, 128, 128, 72), fill=(236, 236, 240, 255), width=14)
        d.line((128, 128, 168, 150), fill=(212, 162, 76, 255), width=12)
        d.ellipse((116, 116, 140, 140), fill=(236, 236, 240, 255))
        img.save(ICON_FILE, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        return ICON_FILE
    except Exception:
        return None


def autostart_enabled():
    try:
        import smartclock_autostart
        return smartclock_autostart.status()["enabled"]
    except Exception:
        return os.path.exists(STARTUP_FILE)


def set_autostart(enabled, delay_seconds=30):
    try:
        import smartclock_autostart
    except ImportError:
        smartclock_autostart = None
    if smartclock_autostart is not None:
        if os.path.exists(STARTUP_FILE):  # alten VBS-Weg entfernen, sonst Doppelstart
            os.remove(STARTUP_FILE)
        if enabled:
            smartclock_autostart.enable(delay_seconds)
        else:
            smartclock_autostart.disable()
        return
    """Legt im Windows-Autostart-Ordner ein kleines VBS an, das SmartClock unsichtbar startet."""
    if not enabled:
        if os.path.exists(STARTUP_FILE):
            os.remove(STARTUP_FILE)
        return
    os.makedirs(STARTUP_DIR, exist_ok=True)
    q = lambda x: x.replace('"', '""')
    target = os.path.join(APP_DIR, "start_hidden_singleton.py")
    lines = [
        "' SmartClock Autostart - angelegt von SmartClock Studio",
        f"WScript.Sleep {int(delay_seconds) * 1000}",
        'Set sh = CreateObject("WScript.Shell")',
        f'sh.CurrentDirectory = "{q(APP_DIR)}"',
        f'sh.Run """{q(pythonw_path())}"" ""{q(target)}""", 0, False',
    ]
    with open(STARTUP_FILE, "w", encoding="utf-8") as f:
        f.write("\r\n".join(lines) + "\r\n")


def create_shortcuts():
    """Verknuepfung fuer SmartClock Studio auf dem Desktop und im Startmenue (per PowerShell)."""
    icon = ensure_icon() or ""
    target, args = (sys.executable, "") if _FROZEN else (pythonw_path(), f'"{os.path.abspath(__file__)}"')
    env = dict(os.environ, SC_TARGET=target, SC_ARGS=args,
               SC_DIR=APP_DIR, SC_ICON=icon)
    ps = (
        "$ws = New-Object -ComObject WScript.Shell;"
        "$dirs = @([Environment]::GetFolderPath('Desktop'), (Join-Path $env:APPDATA 'Microsoft\\Windows\\Start Menu\\Programs'));"
        "foreach ($d in $dirs) { $s = $ws.CreateShortcut((Join-Path $d 'SmartClock Studio.lnk'));"
        "$s.TargetPath = $env:SC_TARGET; $s.Arguments = $env:SC_ARGS; $s.WorkingDirectory = $env:SC_DIR;"
        "if ($env:SC_ICON) { $s.IconLocation = $env:SC_ICON }; $s.Description = 'SmartClock Studio'; $s.Save() }"
    )
    flags = 0x08000000 if os.name == "nt" else 0
    res = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], env=env,
                         capture_output=True, text=True, creationflags=flags, timeout=30)
    if res.returncode != 0:
        raise RuntimeError((res.stderr or res.stdout or "PowerShell-Fehler").strip()[:200])

try:
    import smartclock_start as sc
    SC_ERROR = None
except Exception as e:  # App bleibt nutzbar, nur ohne Vorschau
    sc = None
    SC_ERROR = str(e)

# ---------------------------------------------------------------- Design
BG = "#0d0d10"
SIDEBAR = "#121216"
CARD = "#18181d"
CARD_BORDER = "#26262e"
FIELD = "#202027"
GOLD = "#d4a24c"
GOLD_HOVER = "#b8893a"
TEXT = "#ececf0"
MUTED = "#8a8a96"
GREEN = "#4cc27a"
RED = "#e0544a"
ORANGE = "#f0a040"
FONT = "Segoe UI"


def font(size=13, bold=False):
    return ctk.CTkFont(family=FONT, size=size, weight="bold" if bold else "normal")


# ---------------------------------------------------------------- Felder
class Field:
    """Beschreibt eine Einstellung: wo sie in der Config liegt und wie sie bedient wird."""

    def __init__(self, section, key, label, hint="", kind="bool", **opts):
        self.section, self.key, self.label, self.hint, self.kind, self.opts = section, key, label, hint, kind, opts
        self.var = None
        self.widget = None


def B(section, key, label, hint=""):
    return Field(section, key, label, hint, "bool")


def I(section, key, label, lo, hi, step=1, unit="", hint=""):
    return Field(section, key, label, hint, "int", lo=lo, hi=hi, step=step, unit=unit)


def F(section, key, label, hint="", width=110):
    return Field(section, key, label, hint, "float", width=width)


def T(section, key, label, hint="", width=220):
    return Field(section, key, label, hint, "text", width=width)


def C(section, key, label, choices, hint=""):
    return Field(section, key, label, hint, "choice", choices=[(v, tr(l)) for v, l in choices])


def COL(section, key, label, hint=""):
    return Field(section, key, label, hint, "color")


def L(section, key, label, hint="", height=110):
    return Field(section, key, label, hint, "lines", height=height)


def M(section, key, label, hint="", height=90):
    return Field(section, key, label, hint, "map", height=height)


POLLEN_TYPES = [("Hasel", "Hasel"), ("Erle", "Erle"), ("Esche", "Esche"), ("Birke", "Birke"),
                ("Graeser", "Gräser"), ("Roggen", "Roggen"), ("Beifuss", "Beifuß"), ("Ambrosia", "Ambrosia")]

PAGE_NAMES = {
    "weather_alerts": ("Unwetterwarnungen", "nur bei aktiver DWD-Warnung"),
    "music": ("Musik", "nur wenn gerade etwas läuft"),
    "weather_now": ("Wetter – Jetzt", "Temperatur, Regenhinweis, Stundenleiste"),
    "weather_today": ("Wetter – Heute", "bis zur eingestellten Uhrzeit"),
    "weather_tomorrow": ("Wetter – Morgen", "ab der eingestellten Uhrzeit"),
    "pollen": ("Pollenflug", "nur ab der eingestellten Belastung"),
    "next_appointment": ("Nächster Termin", "derzeit ohne Kalenderanbindung"),
    "moon": ("Mondphase", "nur nachts (einstellbar unter Design)"),
    "messages": ("Nachrichten", "Instagram/WhatsApp vom iPhone – nur wenn Meldungen offen sind"),
    "deals": ("Gratisspiele & Angebote", "Epic/Steam gratis, Wunschliste – nur wenn es etwas gibt"),
    "claude": ("Kommentar", "kurze Zeile zum Wetter (lokale KI, Spruch oder Claude)"),
    "claude_usage": ("Claude-Verbrauch", "Session und Woche aus Claude Code – nur wenn Werte da sind"),
}

PREVIEWS = [
    ("weather_now", "Wetter – Jetzt"),
    ("weather_today", "Wetter – Heute"),
    ("weather_tomorrow", "Wetter – Morgen"),
    ("alert", "Unwetterwarnung"),
    ("pollen", "Pollenflug"),
    ("rain_alarm", "Regenalarm"),
    ("pressure_alarm", "Luftdruck fällt stark"),
    ("music", "Musik"),
    ("gaming", "Gaming"),
    ("gaming_mic", "Gaming + Mikro aus"),
    ("gaming_stats", "Gaming – Statistik"),
    ("gaming_warn", "Gaming – Warnung"),
    ("gaming_break", "Gaming – Pause"),
    ("gaming_summary", "Gaming – Bilanz"),
    ("gaming_week", "Gaming – Wochenbilanz"),
    ("deals", "Gratisspiele & Angebote"),
    ("moon", "Mondphase"),
    ("claude", "Kommentar"),
    ("claude_usage", "Claude-Verbrauch"),
    ("mic_on", "Mikrofon – an (Banner)"),
    ("mic_off", "Mikrofon – aus (Banner)"),
    ("mic_notice_on", "Mikrofon – eingesteckt, an"),
    ("mic_notice_off", "Mikrofon – eingesteckt, aus"),
]
PREVIEWS = [(k, tr(l)) for k, l in PREVIEWS]
SECTION_PREVIEW = {"Wetter": "weather_now", "Gaming": "gaming", "Musik": "music", "Design": "weather_now", "Kommentar": "claude",
                   "Mikrofon": "mic_on"}
ANIMATED_PREVIEWS = ("weather_now", "weather_today", "weather_tomorrow", "rain_alarm")


def load_config_raw():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return sc.migrate_config(raw) if sc is not None and hasattr(sc, "migrate_config") else raw
    except Exception:
        return {}


def merged_config():
    raw = load_config_raw()
    if sc is not None:
        return sc.deep_merge(copy.deepcopy(sc.DEFAULT_CONFIG), raw)
    return raw


def backup_config():
    if not os.path.exists(CONFIG_FILE):
        return
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    with open(CONFIG_FILE, "r", encoding="utf-8") as src, \
            open(os.path.join(BACKUP_DIR, f"config_{stamp}.json"), "w", encoding="utf-8") as dst:
        dst.write(src.read())
    backups = sorted(f for f in os.listdir(BACKUP_DIR) if f.startswith("config_"))
    for old in backups[:-15]:  # die letzten 15 Staende behalten
        try:
            os.remove(os.path.join(BACKUP_DIR, old))
        except Exception:
            pass


# ---------------------------------------------------------------- Beispieldaten fuer die Vorschau
def sample_weather():
    now = datetime.now()
    base = now.replace(minute=0, second=0, microsecond=0)
    hours = []
    for i in range(-2, 40):
        t = base + timedelta(hours=i)
        hours.append({"time": t, "temp": 14 + (i % 6), "code": [1, 2, 3, 61, 80, 2][i % 6],
                      "prob": [5, 10, 30, 70, 60, 20][i % 6], "mm": [0, 0, 0, 0.6, 0.3, 0][i % 6],
                      "is_day": 7 <= t.hour < 19})
    day = lambda label, d, code, tmax, tmin: {"label": label, "date": d.strftime("%Y-%m-%d"), "code": code,
                                              "tmax": tmax, "tmin": tmin, "rain_prob": 60, "rain_sum": 2.4,
                                              "uv": 3, "gust": 48, "sunrise": "07:14", "sunset": "19:18"}
    return {"temp": 16, "feels": 13, "code": 2, "is_day": 7 <= now.hour < 19, "humidity": 71, "wind": 14,
            "gust": 44, "precip_now": 0.0, "tmax": 18, "tmin": 9, "rain_prob_now": 20, "hours": hours,
            "minutely": [], "today": day("Heute", now, 61, 18, 9),
            "tomorrow": day("Morgen", now + timedelta(days=1), 3, 15, 8), "fetched_at": time.time()}


def sample_alert():
    now = datetime.now()
    return {"rank": 3, "event": "Orkanartige Böen", "headline": "Beispiel-Warnung",
            "description": "Beispiel: Es treten orkanartige Böen um 110 km/h aus westlicher Richtung auf. "
                           "Umstürzende Bäume und herabfallende Äste möglich.",
            "onset": now - timedelta(hours=1), "expires": now + timedelta(hours=5)}


def sample_pollen():
    return {"region": "Beispieldaten", "today": {"Birke": 3.0, "Esche": 2.0, "Graeser": 1.5, "Erle": 0.5},
            "tomorrow": {"Birke": 2.5, "Graeser": 1.0}}


def sample_game():
    return {"name": "Cyberpunk 2077", "exe": "Cyberpunk2077.exe", "key": "preview", "appid": None}


def sample_stats():
    return {"process": "Cyberpunk2077.exe", "cpu_percent": 34, "cpu_freq": 4.6, "cpu_count": 16,
            "gpu_percent": 91, "gpu_mem_used": 7.4, "gpu_mem_total": 12.0, "gpu_temp": 71, "gpu_power": 212,
            "ram_percent": 58}


def last_session():
    try:
        with open(SESSIONS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data[-1] if data else None
    except Exception:
        return None


# ---------------------------------------------------------------- App
class SmartClockStudio(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        self.title("SmartClock Studio")
        self.geometry("1320x860")
        self.minsize(1120, 720)
        self.configure(fg_color=BG)
        try:
            icon = ensure_icon()
            if icon and os.name == "nt":
                self.iconbitmap(icon)
        except Exception:
            pass

        self.cfg = merged_config()
        self.fields = []
        self.dirty = False
        self._preview_job = None
        self._preview_token = 0
        self._loading = True
        self.pages = {}
        self.nav_buttons = {}
        self.page_order_rows = []

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self._build_content()
        self._build_preview()
        self._build_statusbar()
        self.show_page("Übersicht")
        # Textfelder melden ihr erstes Befuellen verzoegert als Aenderung - erst danach scharf schalten
        self.after(600, self._finish_loading)
        self.after(300, self.refresh_dashboard)
        self.schedule_preview()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # ------------------------------------------------ Grundgeruest
    def _build_sidebar(self):
        bar = ctk.CTkFrame(self, fg_color=SIDEBAR, corner_radius=0, width=210)
        bar.grid(row=0, column=0, rowspan=2, sticky="nsw")
        bar.grid_propagate(False)
        ctk.CTkLabel(bar, text="SmartClock", font=font(22, True), text_color=GOLD).pack(anchor="w", padx=22, pady=(24, 0))
        ctk.CTkLabel(bar, text="Studio · SmallTV Ultra", font=font(12), text_color=MUTED).pack(anchor="w", padx=22, pady=(0, 22))
        for name, icon in (("Übersicht", "◉"), ("Wetter", "☁"), ("Gaming", "◆"), ("Musik", "♪"),
                           ("Mikrofon", "●"), ("Design", "✦"), ("Kommentar", "✎"), ("Desktop-Widget", "▭"), ("Gerät & Energie", "⚙"), ("Seiten", "☰")):
            btn = ctk.CTkButton(bar, text=f"  {icon}   {name}", anchor="w", height=40, corner_radius=10,
                                font=font(14), fg_color="transparent", hover_color="#1f1f26", text_color=TEXT,
                                command=lambda n=name: self.show_page(n))
            btn.pack(fill="x", padx=12, pady=3)
            self.nav_buttons[name] = btn
        ctk.CTkLabel(bar, text="Änderungen werden live\nvom Skript übernommen.", font=font(11),
                     text_color=MUTED, justify="left").pack(side="bottom", anchor="w", padx=22, pady=20)

    def _build_content(self):
        self.content = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)
        builders = {
            "Übersicht": self.build_dashboard,
            "Wetter": self.build_weather,
            "Gaming": self.build_gaming,
            "Musik": self.build_music,
            "Mikrofon": self.build_mic,
            "Design": self.build_design,
            "Kommentar": self.build_claude,
            "Desktop-Widget": self.build_widget,
            "Gerät & Energie": self.build_device,
            "Seiten": self.build_pages,
        }
        for name, builder in builders.items():
            page = ctk.CTkScrollableFrame(self.content, fg_color=BG, corner_radius=0)
            page.grid_columnconfigure(0, weight=1)
            builder(page)
            self.pages[name] = page

    def _build_preview(self):
        panel = ctk.CTkFrame(self, fg_color=SIDEBAR, corner_radius=0, width=380)
        panel.grid(row=0, column=2, sticky="nse")
        panel.grid_propagate(False)
        ctk.CTkLabel(panel, text="Live-Vorschau", font=font(16, True), text_color=TEXT).pack(anchor="w", padx=24, pady=(24, 2))
        ctk.CTkLabel(panel, text="So sieht die Seite auf der Uhr aus (240 × 240)", font=font(11),
                     text_color=MUTED).pack(anchor="w", padx=24)
        self.preview_var = ctk.StringVar(value=PREVIEWS[0][1])
        ctk.CTkOptionMenu(panel, values=[p[1] for p in PREVIEWS], variable=self.preview_var, width=330,
                          fg_color=FIELD, button_color=FIELD, button_hover_color="#2a2a33", dropdown_fg_color=CARD,
                          font=font(13), command=lambda _v: self.schedule_preview(0)).pack(padx=24, pady=(16, 12))
        frame = ctk.CTkFrame(panel, fg_color="#000000", corner_radius=18, border_width=8, border_color="#2b2b31",
                             width=348, height=348)
        frame.pack(padx=16)
        frame.pack_propagate(False)
        self.preview_label = ctk.CTkLabel(frame, text="", fg_color="#000000")
        self.preview_label.pack(expand=True)
        self.preview_note = ctk.CTkLabel(panel, text="", font=font(11), text_color=MUTED, wraplength=330, justify="left")
        self.preview_note.pack(anchor="w", padx=24, pady=(10, 8))
        row = ctk.CTkFrame(panel, fg_color="transparent")
        row.pack(fill="x", padx=24)
        self._button(row, "Aktualisieren", lambda: self.schedule_preview(0, force=True), secondary=True).pack(side="left")
        self._button(row, "An Uhr senden", self.send_preview).pack(side="right")
        if SC_ERROR:
            self.preview_note.configure(text=f"Vorschau nicht verfügbar: {SC_ERROR}", text_color=RED)

    def _build_statusbar(self):
        bar = ctk.CTkFrame(self, fg_color=SIDEBAR, corner_radius=0, height=58)
        bar.grid(row=1, column=1, columnspan=2, sticky="ew")
        self.status = ctk.CTkLabel(bar, text="Bereit", font=font(12), text_color=MUTED)
        self.status.pack(side="left", padx=20, pady=14)
        self.save_btn = self._button(bar, "Speichern", self.save, width=140)
        self.save_btn.pack(side="right", padx=(8, 20), pady=10)
        self._button(bar, "Verwerfen", self.revert, secondary=True, width=120).pack(side="right", pady=10)

    def show_page(self, name):
        for n, page in self.pages.items():
            page.grid_forget()
        self.pages[name].grid(row=0, column=0, sticky="nsew")
        for n, btn in self.nav_buttons.items():
            active = n == name
            btn.configure(fg_color="#23232b" if active else "transparent", text_color=GOLD if active else TEXT)
        self.current_page = name
        if name in SECTION_PREVIEW:
            groups = {"Wetter": ("weather", "alert", "pollen", "rain"), "Gaming": ("gaming", "deals"), "Musik": ("music",),
                      "Design": ("weather", "alert", "pollen", "rain", "music", "gaming", "moon", "claude"),
                      "Kommentar": ("claude",), "Mikrofon": ("mic",)}
            if not self._preview_key().startswith(groups[name]):
                self.preview_var.set(dict(PREVIEWS)[SECTION_PREVIEW[name]])
                self.schedule_preview(0)

    def _finish_loading(self):
        self._loading = False
        self.dirty = False
        self.status.configure(text="Bereit", text_color=MUTED)

    # ------------------------------------------------ Bausteine
    def _button(self, master, text, command, secondary=False, width=130, danger=False):
        if secondary:
            return ctk.CTkButton(master, text=text, command=command, width=width, height=34, corner_radius=9,
                                 fg_color=FIELD, hover_color="#2b2b34", text_color=TEXT, font=font(13))
        return ctk.CTkButton(master, text=text, command=command, width=width, height=34, corner_radius=9,
                             fg_color=RED if danger else GOLD, hover_color="#b8433a" if danger else GOLD_HOVER,
                             text_color="#111111" if not danger else "#ffffff", font=font(13, True))

    def page_header(self, page, title, subtitle):
        ctk.CTkLabel(page, text=title, font=font(26, True), text_color=TEXT).grid(sticky="w", padx=28, pady=(26, 0))
        ctk.CTkLabel(page, text=subtitle, font=font(13), text_color=MUTED).grid(sticky="w", padx=28, pady=(0, 14))

    def card(self, page, title, subtitle=""):
        outer = ctk.CTkFrame(page, fg_color=CARD, corner_radius=14, border_width=1, border_color=CARD_BORDER)
        outer.grid(sticky="ew", padx=24, pady=8)
        outer.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(outer, text=title, font=font(15, True), text_color=GOLD).grid(row=0, column=0, sticky="w", padx=20, pady=(16, 0))
        if subtitle:
            ctk.CTkLabel(outer, text=subtitle, font=font(12), text_color=MUTED, wraplength=640,
                         justify="left").grid(row=1, column=0, sticky="w", padx=20, pady=(0, 4))
        body = ctk.CTkFrame(outer, fg_color="transparent")
        body.grid(row=2, column=0, sticky="ew", padx=20, pady=(6, 14))
        body.grid_columnconfigure(0, weight=1)
        return body

    def _value(self, section, key):
        return self.cfg.get(section, {}).get(key)

    def add_fields(self, body, fields):
        for f in fields:
            self._add_field(body, f)

    def _add_field(self, body, f):
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.grid(sticky="ew", pady=5)
        row.grid_columnconfigure(0, weight=1)
        left = ctk.CTkFrame(row, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(left, text=f.label, font=font(13), text_color=TEXT).pack(anchor="w")
        if f.hint:
            ctk.CTkLabel(left, text=f.hint, font=font(11), text_color=MUTED, wraplength=400, justify="left").pack(anchor="w")
        value = self._value(f.section, f.key)
        k = f.kind
        if k == "bool":
            f.var = ctk.BooleanVar(value=bool(value))
            f.widget = ctk.CTkSwitch(row, text="", variable=f.var, onvalue=True, offvalue=False,
                                     progress_color=GOLD, button_color=TEXT, fg_color="#34343d", width=46)
            f.widget.grid(row=0, column=1, sticky="e")
        elif k == "int":
            lo, hi, step = f.opts["lo"], f.opts["hi"], f.opts["step"]
            v = int(value if value is not None else lo)
            f.var = ctk.IntVar(value=v)
            box = ctk.CTkFrame(row, fg_color="transparent")
            box.grid(row=0, column=1, sticky="e")
            lab = ctk.CTkLabel(box, text="", font=font(13, True), text_color=GOLD, width=78, anchor="e")
            unit = f.opts.get("unit", "")

            def upd(val=None, f=f, lab=lab, unit=unit, step=step):
                snapped = int(round(float(f.var.get()) / step) * step)
                if snapped != f.var.get():
                    f.var.set(snapped)
                lab.configure(text=f"{snapped} {unit}".strip())

            slider = ctk.CTkSlider(box, from_=lo, to=hi, number_of_steps=max(1, int((hi - lo) / step)),
                                   variable=f.var, width=220, progress_color=GOLD, button_color=GOLD,
                                   button_hover_color=GOLD_HOVER, fg_color="#34343d", command=upd)
            slider.pack(side="left", padx=(0, 8))
            lab.pack(side="left")
            upd()
            f.widget = slider
        elif k in ("float", "text"):
            f.var = ctk.StringVar(value="" if value is None else str(value))
            f.widget = ctk.CTkEntry(row, textvariable=f.var, width=f.opts.get("width", 150), height=32,
                                    fg_color=FIELD, border_color="#30303a", font=font(13))
            f.widget.grid(row=0, column=1, sticky="e")
        elif k == "choice":
            choices = f.opts["choices"]
            labels = [c[1] for c in choices]
            def same(a, b):
                try:
                    return float(a) == float(b)
                except (TypeError, ValueError):
                    return str(a) == str(b)
            current = next((c[1] for c in choices if same(c[0], value)), labels[0])
            f.var = ctk.StringVar(value=current)
            f.widget = ctk.CTkOptionMenu(row, values=labels, variable=f.var, width=230, height=32, fg_color=FIELD,
                                         button_color=FIELD, button_hover_color="#2a2a33", dropdown_fg_color=CARD,
                                         font=font(13))
            f.widget.grid(row=0, column=1, sticky="e")
        elif k == "color":
            f.var = ctk.StringVar(value=value or "#ffffff")
            btn = ctk.CTkButton(row, text=f.var.get(), width=120, height=32, corner_radius=8, font=font(12, True))

            def paint(*_a, f=f, btn=btn):
                c = f.var.get()
                try:
                    r, g, b = (int(c.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
                    txt = "#111111" if (r * 299 + g * 587 + b * 114) / 1000 > 140 else "#ffffff"
                    btn.configure(fg_color=c, hover_color=c, text=c, text_color=txt)
                except Exception:
                    pass

            def pick(f=f):
                res = colorchooser.askcolor(color=f.var.get(), title=f.label)
                if res and res[1]:
                    f.var.set(res[1])

            btn.configure(command=pick)
            f.var.trace_add("write", paint)
            paint()
            btn.grid(row=0, column=1, sticky="e")
            f.widget = btn
        elif k in ("lines", "map"):
            f.var = None
            box = ctk.CTkTextbox(body, height=f.opts.get("height", 100), fg_color=FIELD, border_width=1,
                                 border_color="#30303a", font=ctk.CTkFont(family="Consolas", size=12))
            box.grid(sticky="ew", pady=(0, 6))
            if k == "lines":
                box.insert("1.0", "\n".join(value or []))
            else:
                box.insert("1.0", "\n".join(f"{a} = {b}" for a, b in (value or {}).items()))
            box.bind("<<Modified>>", lambda e, b=box: (b.edit_modified(False), self.mark_dirty()))
            f.widget = box
        if f.var is not None:
            f.var.trace_add("write", lambda *_a: self.mark_dirty())
        self.fields.append(f)

    def _collect_field(self, f, cfg):
        sec = cfg.setdefault(f.section, {})
        k = f.kind
        if k == "bool":
            sec[f.key] = bool(f.var.get())
        elif k == "int":
            sec[f.key] = int(f.var.get())
        elif k == "float":
            txt = f.var.get().strip().replace(",", ".")
            sec[f.key] = float(txt) if txt else 0.0
        elif k == "text":
            sec[f.key] = f.var.get().strip()
        elif k == "choice":
            label = f.var.get()
            val = next((c[0] for c in f.opts["choices"] if c[1] == label), None)
            sec[f.key] = val
        elif k == "color":
            sec[f.key] = f.var.get()
        elif k == "lines":
            sec[f.key] = [ln.strip() for ln in f.widget.get("1.0", "end").splitlines() if ln.strip()]
        elif k == "map":
            out = {}
            for ln in f.widget.get("1.0", "end").splitlines():
                if "=" in ln:
                    a, b = ln.split("=", 1)
                    if a.strip() and b.strip():
                        out[a.strip()] = b.strip()
            sec[f.key] = out

    def collect(self, strict=False):
        cfg = copy.deepcopy(self.cfg)
        errors = []
        for f in self.fields:
            try:
                self._collect_field(f, cfg)
            except Exception:
                errors.append(f.label)
        # Pollenarten (Checkboxen)
        if hasattr(self, "pollen_checks"):
            cfg["weather"]["pollen_types"] = [k for k, v in self.pollen_checks.items() if v.get()]
        # Seitenreihenfolge
        if self.page_order_rows:
            cfg.setdefault("pages", {})["order"] = [r["key"] for r in self.page_order_rows if r["var"].get()]
        if strict and errors:
            raise ValueError("Ungültige Werte: " + ", ".join(errors))
        return cfg

    def mark_dirty(self):
        if self._loading:
            return
        if not self.dirty:
            self.dirty = True
            self.status.configure(text="● Ungespeicherte Änderungen", text_color=ORANGE)
        self.schedule_preview()

    # ------------------------------------------------ Seiten
    def build_dashboard(self, page):
        self.page_header(page, "Übersicht", "Status von Uhr und SmartClock-Skript")
        grid = ctk.CTkFrame(page, fg_color="transparent")
        grid.grid(sticky="ew", padx=16)
        for i in range(3):
            grid.grid_columnconfigure(i, weight=1, uniform="tiles")
        self.tiles = {}
        for i, (key, title) in enumerate((("clock", "Uhr"), ("script", "SmartClock-Skript"), ("session", "Letzte Gaming-Session"))):
            tile = ctk.CTkFrame(grid, fg_color=CARD, corner_radius=14, border_width=1, border_color=CARD_BORDER, height=130)
            tile.grid(row=0, column=i, sticky="nsew", padx=8, pady=8)
            ctk.CTkLabel(tile, text=title, font=font(12), text_color=MUTED).pack(anchor="w", padx=18, pady=(14, 0))
            big = ctk.CTkLabel(tile, text="…", font=font(16, True), text_color=TEXT, anchor="w", justify="left", wraplength=190)
            big.pack(anchor="w", fill="x", padx=18)
            small = ctk.CTkLabel(tile, text="", font=font(12), text_color=MUTED, justify="left", anchor="w", wraplength=190)
            small.pack(anchor="w", padx=18, pady=(0, 14))
            self.tiles[key] = (big, small)

        body = self.card(page, "Steuerung", "Neustart beendet das laufende Skript und startet es über den Watchdog neu.")
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.grid(sticky="w")
        self._button(row, "Neu starten", self.restart_script).pack(side="left", padx=(0, 8))
        self._button(row, "Stoppen", self.stop_script, secondary=True).pack(side="left", padx=(0, 8))
        self._button(row, "Log öffnen", lambda: self.open_path(LOG_FILE), secondary=True).pack(side="left", padx=(0, 8))
        self._button(row, "Ordner öffnen", lambda: self.open_path(APP_DIR), secondary=True).pack(side="left")
        self._button(row, "Einrichtung …", self.setup_launch, secondary=True).pack(side="left", padx=(8, 0))

        body = self.card(page, "Selbsttest", "Prüft Uhr, Skript, Widget, Internet, Musik, Mikrofon, Ortung, Pakete und Abstürze.")
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.grid(sticky="w")
        self._button(row, "Selbsttest starten", self.run_selftest).pack(side="left", padx=(0, 8))
        self.test_box = ctk.CTkTextbox(body, height=210, fg_color="#101014", font=ctk.CTkFont(family="Consolas", size=12),
                                       text_color="#d6d6de")
        self.test_box.grid(sticky="ew", pady=(10, 0))
        self.test_box.insert("end", "Noch nicht gestartet.")

        body = self.card(page, "Letzte Log-Einträge")
        self.log_box = ctk.CTkTextbox(body, height=260, fg_color="#101014", font=ctk.CTkFont(family="Consolas", size=11),
                                      text_color="#b9b9c4")
        self.log_box.grid(sticky="ew")

    def build_weather(self, page):
        self.page_header(page, "Wetter", "Ort, Seiten, Unwetter, Sonne und Pollen")
        body = self.card(page, "Ort & Datenquelle")
        self.add_fields(body, [
            B("weather", "auto_location", "Ort automatisch bestimmen",
              "Windows-Standortdienst, alle 6 h; setzt Ortsname + Koordinaten bei Ortswechsel (ab 1 km)"),
            T("weather", "location_auto_info", "Zuletzt geortet", "wird automatisch gefüllt"),
            T("weather", "location_label", "Ortsname", "erscheint nirgends auf der Uhr, nur zur Orientierung"),
            F("weather", "latitude", "Breitengrad"),
            F("weather", "longitude", "Längengrad"),
            C("weather", "model", "Wettermodell", [("icon_seamless", "DWD ICON (empfohlen)"), ("best_match", "Open-Meteo Best Match"),
                                                  ("icon_d2", "DWD ICON-D2 (2 Tage, fein)"), ("ecmwf_ifs025", "ECMWF")],
              "fehlende Werte werden automatisch aus Best Match ergänzt"),
            I("weather", "refresh_minutes", "Abruf alle", 5, 60, 5, "min"),
            I("weather", "stale_minutes", "„Stand“ orange ab", 15, 120, 5, "min", "wenn die Daten älter sind"),
        ])
        body = self.card(page, "Anzeige")
        self.add_fields(body, [
            B("weather", "smart_day_pages", "Heute/Morgen automatisch", "vor der Uhrzeit unten „Heute“, danach „Morgen“"),
            I("weather", "tomorrow_from_hour", "„Morgen“ ab", 12, 22, 1, "Uhr"),
            B("weather", "show_min_max", "Min/Max anzeigen"),
            B("weather", "show_rain", "Regenhinweis", "z. B. „Regen ab 14:30“"),
            B("weather", "show_wind", "Böen anzeigen", "nur ab der Böen-Schwelle"),
            B("weather", "show_humidity", "Luftfeuchte anzeigen"),
            B("weather", "sun_times", "Sonnenauf- und -untergang", "auf den Seiten Heute/Morgen"),
            B("weather", "night_dim_text", "Nachts gedimmte Schrift", "kein reines Weiß in der Nacht"),
            I("weather", "hourly_strip_hours", "Stundenleiste", 3, 6, 1, "Std."),
        ])
        body = self.card(page, "Schwellen", "Zusatzinfos erscheinen nur, wenn sie wirklich etwas bedeuten.")
        self.add_fields(body, [
            I("weather", "feels_like_min_diff", "„gefühlt“ ab Abweichung", 1, 8, 1, "°C"),
            I("weather", "gust_warn_kmh", "Böen ab", 20, 90, 5, "km/h"),
            I("weather", "uv_warn_index", "UV-Index ab", 1, 10, 1),
            F("weather", "rain_threshold_mm", "Regen zählt ab (mm/h)", "Standard 0.1"),
        ])
        body = self.card(page, "Regenalarm",
                         "Ist es gerade trocken und setzt innerhalb der Vorwarnzeit Regen ein, schiebt sich eine kurze "
                         "Hinweisseite vor – Grundlage sind die 15-Minuten-Werte von Open-Meteo.")
        self.add_fields(body, [
            B("weather", "rain_alarm_enabled", "Regenalarm aktiv"),
            I("weather", "rain_alarm_minutes", "Vorwarnzeit", 15, 60, 15, "min"),
            I("weather", "rain_alarm_seconds", "Anzeigedauer", 5, 30, 1, "s"),
            I("weather", "rain_alarm_cooldown_minutes", "Höchstens alle", 15, 180, 15, "min", "damit der Alarm nicht jede Runde kommt"),
        ])
        body = self.card(page, "Lokale Wetterstation",
                         "Nur wenn eine Wetterstation per USB am PC hängt und im Desktop-Widget eingeschaltet ist "
                         "(Reiter Wetter → „Station“). Ohne Station ändert sich nichts.")
        self.add_fields(body, [
            B("weather", "station_on_clock", "Stationswerte auf der Uhr", "Innentemperatur auf „Wetter – Jetzt“"),
            B("weather", "pressure_alarm_enabled", "Hinweis bei stark fallendem Luftdruck", "ab 3 hPa in 3 Stunden"),
            I("weather", "pressure_alarm_seconds", "Anzeigedauer", 5, 30, 1, "s"),
            I("weather", "pressure_alarm_cooldown_minutes", "Höchstens alle", 60, 360, 30, "min"),
        ])
        body = self.card(page, "Unwetterwarnungen (DWD)",
                         "Amtliche Warnungen des Deutschen Wetterdienstes für deine Koordinaten. Die Seite drängelt "
                         "sich bei jeder Runde nach vorn und erscheint nur, wenn eine Warnung aktiv ist.")
        self.add_fields(body, [
            B("weather", "alerts_enabled", "Warnungen anzeigen"),
            C("weather", "alerts_min_severity", "Ab Warnstufe", [("minor", "Gelb – Wetterwarnung"), ("moderate", "Orange – markant"),
                                                                ("severe", "Rot – Unwetter"), ("extreme", "Violett – extrem")]),
            I("weather", "alert_seconds", "Anzeigedauer je Warnung", 5, 60, 5, "s"),
            I("weather", "alerts_max_pages", "Höchstens", 1, 5, 1, "Warnungen"),
            I("weather", "alerts_refresh_minutes", "Abruf alle", 5, 30, 5, "min"),
        ])
        body = self.card(page, "Pollenflug (DWD)",
                         "Pollenflug-Gefahrenindex des DWD, wird täglich gegen 11 Uhr aktualisiert. Die Seite erscheint "
                         "nur, wenn eine ausgewählte Pollenart die Mindeststufe erreicht.")
        self.add_fields(body, [
            B("weather", "pollen_enabled", "Pollenseite aktiv"),
            C("weather", "pollen_partregion_id", "Region", [(0, 'Automatisch (nach Ort)'), (11, 'Inseln und Marschen'), (12, 'Geest, Schleswig-Holstein und Hamburg'), (20, 'Mecklenburg-Vorpommern'), (31, 'Westl. Niedersachsen/Bremen'), (32, 'Östl. Niedersachsen'), (41, 'Rhein.-Westfäl. Tiefland'), (42, 'Ostwestfalen'), (43, 'Mittelgebirge NRW'), (50, 'Brandenburg und Berlin'), (61, 'Tiefland Sachsen-Anhalt'), (62, 'Harz'), (71, 'Tiefland Thüringen'), (72, 'Mittelgebirge Thüringen'), (81, 'Tiefland Sachsen'), (82, 'Mittelgebirge Sachsen'), (91, 'Nordhessen und hess. Mittelgebirge'), (92, 'Rhein-Main'), (101, 'Rhein, Pfalz, Nahe und Mosel'), (102, 'Mittelgebirgsbereich Rheinland-Pfalz'), (103, 'Saarland'), (111, 'Oberrhein und unteres Neckartal'), (112, 'Hohenlohe/mittlerer Neckar/Oberschwaben'), (113, 'Mittelgebirge Baden-Württemberg'), (121, 'Allgäu/Oberbayern/Bay. Wald'), (122, 'Donauniederungen'), (123, 'Bayern nördl. der Donau, o. Bayr. Wald, o. Mainfranken'), (124, 'Mainfranken')]),
            C("weather", "pollen_min_level", "Anzeigen ab", [(0.5, "keine–gering"), (1.0, "gering"), (1.5, "gering–mittel"),
                                                              (2.0, "mittel"), (2.5, "mittel–hoch"), (3.0, "hoch")]),
            I("weather", "pollen_seconds", "Anzeigedauer", 5, 60, 1, "s"),
            I("weather", "pollen_refresh_minutes", "Abruf alle", 30, 240, 30, "min",
              "der DWD aktualisiert nur einmal täglich – 60 min reichen"),
        ])
        ctk.CTkLabel(body, text="Pollenarten", font=font(13), text_color=TEXT).grid(sticky="w", pady=(8, 2))
        checks = ctk.CTkFrame(body, fg_color="transparent")
        checks.grid(sticky="w")
        chosen = set(self._value("weather", "pollen_types") or [k for k, _ in POLLEN_TYPES])
        self.pollen_checks = {}
        for i, (key, label) in enumerate(POLLEN_TYPES):
            var = ctk.BooleanVar(value=key in chosen)
            ctk.CTkCheckBox(checks, text=label, variable=var, font=font(13), fg_color=GOLD, hover_color=GOLD_HOVER,
                            checkmark_color="#111111", command=self.mark_dirty).grid(row=i // 4, column=i % 4, sticky="w", padx=(0, 22), pady=4)
            self.pollen_checks[key] = var
        body = self.card(page, "Farben", "Akzentfarbe je Wetterlage")
        self.add_fields(body, [
            COL("weather", "accent_sunny", "Sonnig"), COL("weather", "accent_cloudy", "Bewölkt"),
            COL("weather", "accent_rain", "Regen"), COL("weather", "accent_snow", "Schnee"),
            COL("weather", "accent_fog", "Nebel"), COL("weather", "accent_thunder", "Gewitter"),
        ])

    def build_gaming(self, page):
        self.page_header(page, "Gaming", "Erkennung, Anzeige, Warnungen, Pausen und Bilanz")
        body = self.card(page, "Allgemein")
        self.add_fields(body, [
            B("gaming", "enabled", "Gaming-Seiten aktiv"),
            B("gaming", "priority_over_music", "Vorrang vor Musik", "läuft ein Spiel, wird die Musikseite ausgeblendet"),
            C("gaming", "display_mode", "Anzeige", [("now_gaming", "Now Gaming (Cover + Uhrzeit)"), ("stats", "Statistik (CPU/GPU)"),
                                                    ("alternate", "Abwechselnd")]),
            I("gaming", "alternate_seconds", "Wechsel alle", 5, 60, 5, "s", "nur im Modus „Abwechselnd“"),
            COL("gaming", "accent_color", "Akzentfarbe"),
            B("gaming", "show_cover", "Spielcover anzeigen", "eigene Bilder in spiele_cover\\<exe-name>.jpg haben Vorrang"),
            B("gaming", "show_gpu_temp", "GPU-Temperatur unten rechts"),
            B("gaming", "show_process_name", "Prozessname auf Statistikseite"),
            B("gaming", "rtss_enabled", "FPS über RivaTuner lesen", "nur wenn RivaTuner Statistics Server läuft"),
            I("gaming", "footer_refresh_seconds", "Fußzeile aktualisieren alle", 5, 120, 5, "s", "weniger Uploads = weniger Last für die Uhr"),
        ])
        body = self.card(page, "Mikrofon")
        self.add_fields(body, [B("gaming", "mic_warning", "Roter Balken „MIC AUS“", "wenn das Standard-Mikrofon stumm ist – entfällt, solange das Mikrofon-Overlay an ist")])
        body = self.card(page, "Warnungen", "Erscheinen kurz als Vollbild, wenn ein Wert länger als die Haltezeit überschritten ist.")
        self.add_fields(body, [
            B("gaming", "warnings_enabled", "Warnungen aktiv"),
            I("gaming", "warn_gpu_temp_c", "GPU-Temperatur ab", 70, 100, 1, "°C"),
            I("gaming", "warn_ram_percent", "RAM ab", 70, 99, 1, "%"),
            I("gaming", "warn_vram_percent", "VRAM ab", 70, 100, 1, "%"),
            I("gaming", "warn_fps_below", "FPS unter", 0, 120, 5, "", "0 = aus, braucht RivaTuner"),
            I("gaming", "warn_hold_seconds", "Haltezeit", 3, 60, 1, "s"),
            I("gaming", "warn_show_seconds", "Anzeigedauer", 3, 30, 1, "s"),
            I("gaming", "warn_cooldown_minutes", "Gleiche Warnung erst wieder nach", 1, 30, 1, "min"),
        ])
        body = self.card(page, "Pausen-Erinnerung")
        self.add_fields(body, [
            B("gaming", "break_reminder", "Erinnerung aktiv"),
            I("gaming", "break_after_minutes", "Erste Erinnerung nach", 30, 240, 10, "min"),
            I("gaming", "break_repeat_minutes", "Danach alle", 15, 120, 5, "min"),
            I("gaming", "break_show_seconds", "Anzeigedauer", 5, 60, 5, "s"),
        ])
        body = self.card(page, "Session-Bilanz")
        self.add_fields(body, [
            B("gaming", "session_summary", "Bilanz nach dem Spielen zeigen"),
            I("gaming", "summary_min_minutes", "Nur ab Spieldauer", 1, 60, 1, "min"),
            I("gaming", "summary_seconds", "Anzeigedauer", 10, 600, 10, "s"),
        ])
        wk = self.card(page, "Wochenbilanz", "Erscheint direkt nach der Session-Bilanz: Spielzeit der laufenden Woche (Mo–So), "
                                             "Vergleich zur Vorwoche, Balken pro Tag und die meistgespielten Spiele.")
        self.add_fields(wk, [
            B("gaming", "week_summary", "Wochenbilanz nach dem Spielen zeigen"),
            I("gaming", "week_seconds", "Anzeigedauer", 10, 600, 10, "s"),
            I("gaming", "week_min_session_minutes", "Sessions zählen ab", 1, 30, 1, "min", "kürzere Sessions (z. B. Fehlerkennungen) werden ignoriert"),
            I("gaming", "week_top_games", "Top-Spiele anzeigen", 1, 3, 1, ""),
            I("gaming", "checkpoint_minutes", "Laufende Session sichern alle", 1, 30, 1, "min", "schützt vor Verlust bei Absturz oder Herunterfahren"),
        ])
        self.sessions_box = ctk.CTkTextbox(body, height=150, fg_color="#101014", font=ctk.CTkFont(family="Consolas", size=11))
        ctk.CTkLabel(body, text="Letzte Sessions", font=font(13), text_color=TEXT).grid(sticky="w", pady=(10, 2))
        self.sessions_box.grid(sticky="ew")
        self.fill_sessions()
        body = self.card(page, "Spielerkennung", "Ein Eintrag pro Zeile. Spieleordner ergänzen die eingebauten "
                                                 "(steamapps\\common, Epic, GOG, XboxGames).")
        self.add_fields(body, [
            I("gaming", "poll_seconds", "Prüfen alle", 1, 10, 1, "s"),
            I("gaming", "exit_grace_seconds", "Spielende nach", 5, 120, 5, "s", "kurz Alt+Tab beendet die Session nicht"),
            L("gaming", "game_whitelist", "Immer als Spiel erkennen (exe-Namen)", height=70),
            L("gaming", "game_folders", "Zusätzliche Spieleordner (Pfadteile)", height=70),
            M("gaming", "game_names", "Eigene Spielnamen (exe = Name)", "z. B. proj_DOWNSTREAM-Win64-Shipping.exe = Oar'some Adventures"),
            L("gaming", "exclude_processes", "Nie als Spiel erkennen", height=140),
        ])
        self.build_deals_card(page)

    def build_deals_card(self, page):
        body = self.card(page, "Gratisspiele & Angebote",
                         "Zeigt Gratisspiele bei Epic und Steam sowie Rabatte auf deiner Steam-Wunschliste. Neue Angebote "
                         "kommen sofort, bekannte nur gelegentlich. Die Wunschliste muss in Steam öffentlich sein "
                         "(Profil → Privatsphäre → Spieldetails: Öffentlich).")
        self.add_fields(body, [
            B("deals", "enabled", "Seite aktiv", "zusätzlich unter Seiten in der Rotation"),
            B("deals", "epic", "Epic-Gratisspiele"),
            B("deals", "show_upcoming", "Auch „bald gratis“ zeigen", "die Spiele der nächsten Epic-Woche"),
            B("deals", "steam_free", "Steam-Gratisaktionen", "Spiele zu 100 % reduziert"),
            B("deals", "wishlist", "Rabatte auf meiner Steam-Wunschliste"),
            I("deals", "min_discount", "Ab Rabatt", 10, 90, 5, "%"),
            T("deals", "steam_id", "Steam-ID (17 Ziffern)", "leer lassen = automatisch vom angemeldeten Steam-Konto"),
            I("deals", "show_every_minutes", "Bekannte Angebote höchstens alle", 15, 360, 15, "min"),
            I("deals", "seconds", "Anzeigedauer je Spiel", 5, 30, 1, "s"),
        ])
        info = ctk.CTkLabel(body, text="", font=font(12), text_color=MUTED, justify="left")
        info.grid(sticky="w", pady=(6, 0))
        try:
            data = sc._read_json_cache(sc.DEALS_CACHE_FILE) or {} if sc else {}
            if data.get("time"):
                kinds = [i.get("kind") for i in data.get("items") or []]
                txt = (f"Letzter Abruf {data['time']}: {kinds.count('free')} gratis, {kinds.count('soon')} bald gratis, "
                       f"{kinds.count('sale')} Wunschliste")
                if data.get("wishlist_count") is not None:
                    txt += f" (Wunschliste: {data['wishlist_count']} Spiele)"
                elif not data.get("steam_id_found"):
                    txt += " – kein Steam-Konto gefunden"
                if data.get("errors"):
                    txt += "\nFehler: " + ", ".join(data["errors"])
                info.configure(text=txt)
            else:
                info.configure(text="Noch kein Abruf – startet automatisch, sobald die Seite an der Reihe ist.")
        except Exception:
            pass

    def build_music(self, page):
        self.page_header(page, "Musik", "Now-Playing-Seite aus Windows (Spotify & Co.)")
        body = self.card(page, "Verhalten")
        self.add_fields(body, [
            B("music", "priority", "Musik hat Vorrang vor Wetter", "Seite erscheint nur, solange wirklich etwas läuft"),
            I("music", "poll_seconds", "Prüfen alle", 1, 10, 1, "s"),
        ])
        body = self.card(page, "Quellen", "Welche Apps auf der Uhr erscheinen. Laufen mehrere, gewinnt die obere.")
        self.add_fields(body, [
            B("music", "source_spotify", "Spotify"),
            B("music", "source_youtube_music", "YouTube Music (Desktop-App)"),
            B("music", "source_apple_music", "Apple Music / iTunes"),
            B("music", "source_vlc", "VLC", "ab VLC 4 zuverlässig, VLC 3 meldet sich oft nicht bei Windows"),
            B("music", "source_browser", "Browser", "Chrome, Edge, Firefox, Opera, Brave – z. B. YouTube Music im Browser"),
            B("music", "browser_music_only", "Im Browser nur Musik", "YouTube Music und Videos im Muster „Künstler - Titel“ ja, sonstige Videos nein"),
            B("music", "source_other", "Sonstige Apps", "Media Player, Deezer, Tidal, Podcasts …"),
        ])
        body = self.card(page, "Layout")
        self.add_fields(body, [
            C("music", "layout_mode", "Layout", [("balanced", "Ausgewogen"), ("title_focus", "Titel im Fokus"), ("minimal", "Minimal")]),
            B("music", "show_cover", "Cover anzeigen"),
            I("music", "cover_size", "Covergröße", 60, 130, 2, "px"),
            I("music", "title_font_size", "Schrift Titel", 16, 32, 1, "px"),
            I("music", "artist_font_size", "Schrift Interpret", 12, 26, 1, "px"),
            B("music", "show_source_label", "Quelle anzeigen", "z. B. „Spotify“, „Chrome“ oben rechts"),
        ])
        body = self.card(page, "Fortschrittsbalken", "Position und Restzeit des Titels am unteren Rand.")
        self.add_fields(body, [
            B("music", "show_progress", "Fortschrittsbalken"),
            I("music", "progress_refresh_seconds", "Aktualisieren alle", 2, 30, 1, "s", "jede Aktualisierung ist ein Bild-Upload"),
        ])

    def build_mic(self, page):
        self.page_header(page, "Mikrofon", "Overlay auf der Uhr: liegt über jeder Seite, sobald ein Mikrofon steckt")
        body = self.card(page, "Allgemein", "Beim Einstecken prüft das Skript, ob das Mikro stumm ist, und zeigt kurz eine ganze Seite. "
                                            "Danach bleibt ein Banner stehen, solange das Mikro angeschlossen ist.")
        self.add_fields(body, [
            B("mic_overlay", "enabled", "Mikrofon-Overlay aktiv"),
            C("mic_overlay", "trigger", "Auslöser", [("device", "Beim Einstecken (an oder stumm)"),
                                                     ("usage", "Wenn eine App das Mikro benutzt"),
                                                     ("both", "Beides")]),
            C("mic_overlay", "style", "Stil", [("badge", "Abzeichen (klein)"), ("banner", "Banner"), ("frame", "Rahmen"), ("full", "Vollbild")]),
            C("mic_overlay", "position", "Banner-Position", [("top", "Oben"), ("bottom", "Unten")]),
            B("mic_overlay", "banner_when_muted", "Banner auch bei stumm", "aus = nur wenn das Mikro an ist"),
            B("mic_overlay", "show_app_name", "Gerätenamen anzeigen", "z. B. „RODE NT-USB“ unter dem Text"),
        ])
        body = self.card(page, "Farben & Texte")
        self.add_fields(body, [
            COL("mic_overlay", "on_color", "Farbe „an“", "Standard grün"),
            T("mic_overlay", "on_text", "Text „an“", width=160),
            COL("mic_overlay", "off_color", "Farbe „aus“", "Standard rot"),
            T("mic_overlay", "off_text", "Text „aus“", width=160),
        ])
        body = self.card(page, "Beim Einstecken")
        self.add_fields(body, [
            I("mic_overlay", "notice_seconds", "Vollbild-Hinweis", 0, 20, 1, "s", "0 = kein Hinweis, nur Banner"),
            B("mic_overlay", "notice_on_start", "Beim Start prüfen", "auch Mikros, die beim Start schon stecken"),
            B("mic_overlay", "away_notice", "Auch im Abwesenheitsmodus", "schaltet kurz von der eingebauten Uhr auf den Hinweis"),
            F("mic_overlay", "poll_seconds", "Prüfen alle (s)", "kleiner = schneller, 1–2 s ist gut"),
        ])
        body = self.card(page, "Geräte", "Webcam- und Mainboard-Mikros gelten als immer angeschlossen. "
                                         "Mit „Ignorieren“ verschwinden sie von der Uhr, mit „Nur dieses“ wird ausschließlich dieses Mikro überwacht.")
        bar = ctk.CTkFrame(body, fg_color="transparent")
        bar.grid(sticky="ew", pady=(0, 6))
        self._button(bar, "Mikros suchen", self.scan_mics, secondary=True).pack(side="left")
        self.mic_list = ctk.CTkFrame(body, fg_color="transparent")
        self.mic_list.grid(sticky="ew")
        self.mic_list.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(self.mic_list, text="Noch nicht gesucht.", font=font(12), text_color=MUTED).grid(sticky="w")
        self.add_fields(body, [
            B("mic_overlay", "ignore_virtual", "Virtuelle Mikros ignorieren",
              "Steam Streaming Microphone, Voicemeeter, NVIDIA Broadcast, Stereomix, OBS …"),
            L("mic_overlay", "devices", "Nur diese Mikros (Namensteile, eins pro Zeile)", "leer = alle", height=70),
            L("mic_overlay", "ignore_devices", "Ignorieren (Namensteile, eins pro Zeile)", height=70),
        ])
        body = self.card(page, "Auslöser „App benutzt Mikro“", "Nur relevant, wenn der Auslöser „App“ oder „Beides“ ist.")
        self.add_fields(body, [
            L("mic_overlay", "ignore_apps", "Apps ignorieren (eins pro Zeile)", "z. B. NVIDIA Broadcast, Voicemeeter", height=70),
        ])

    def _mic_field(self, key):
        return next((f for f in self.fields if f.section == "mic_overlay" and f.key == key), None)

    def _mic_add_line(self, key, text):
        f = self._mic_field(key)
        if f is None:
            return
        lines = [ln.strip() for ln in f.widget.get("1.0", "end").splitlines() if ln.strip()]
        if text not in lines:
            lines.append(text)
            f.widget.delete("1.0", "end")
            f.widget.insert("1.0", "\n".join(lines))
            self.mark_dirty()

    def scan_mics(self):
        for w in self.mic_list.winfo_children():
            w.destroy()
        ctk.CTkLabel(self.mic_list, text="Suche …", font=font(12), text_color=MUTED).grid(sticky="w")

        def work():
            import mic_overlay
            return mic_overlay.list_capture_devices()

        def done(res):
            for w in self.mic_list.winfo_children():
                w.destroy()
            if isinstance(res, Exception):
                ctk.CTkLabel(self.mic_list, text=f"Fehler: {res}", font=font(12), text_color=RED,
                             wraplength=560, justify="left").grid(sticky="w")
                return
            if not res:
                ctk.CTkLabel(self.mic_list, text="Kein Mikrofon angeschlossen.", font=font(12), text_color=MUTED).grid(sticky="w")
                return
            import mic_overlay
            for d in res:
                short = mic_overlay._short_dev(d["name"])
                row = ctk.CTkFrame(self.mic_list, fg_color=FIELD, corner_radius=8)
                row.grid(sticky="ew", pady=3)
                row.grid_columnconfigure(1, weight=1)
                on = not d["muted"]
                ctk.CTkLabel(row, text="AN" if on else "AUS", width=44, font=font(12, True),
                             text_color=GREEN if on else RED).grid(row=0, column=0, padx=(10, 4), pady=6)
                virt = "  ·  virtuell" if mic_overlay.is_virtual_device(d["name"]) else ""
                ctk.CTkLabel(row, text=f"{d['name']}  ·  Pegel {d['level']:.0%}{virt}", font=font(12), text_color=TEXT,
                             anchor="w").grid(row=0, column=1, sticky="w")
                self._button(row, "Nur dieses", lambda s=short: self._mic_add_line("devices", s), secondary=True,
                             width=90).grid(row=0, column=2, padx=4, pady=4)
                self._button(row, "Ignorieren", lambda s=short: self._mic_add_line("ignore_devices", s), secondary=True,
                             width=90).grid(row=0, column=3, padx=(0, 8), pady=4)
        self._bg(work, done)

    def build_device(self, page):
        self.page_header(page, "Gerät & Energie", "Verbindung, Helligkeit und Verhalten bei Abwesenheit")
        body = self.card(page, "Verbindung")
        self.add_fields(body, [
            T("device", "clock_ip", "IP-Adresse der Uhr", width=180),
            B("device", "auto_discover", "Uhr automatisch suchen", "wenn sie nicht mehr antwortet (z. B. neue IP vom Router)"),
            I("device", "discover_after_failures", "Suchen nach", 2, 20, 1, "Fehlversuchen", "ein Versuch ≈ 15 s"),
        ])
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.grid(sticky="w", pady=(6, 0))
        self._button(row, "Verbindung testen", self.test_clock, secondary=True, width=160).pack(side="left", padx=(0, 8))
        self._button(row, "Im Netz suchen", self.search_clock, secondary=True, width=150).pack(side="left")
        self.conn_label = ctk.CTkLabel(body, text="", font=font(12), text_color=MUTED)
        self.conn_label.grid(sticky="w", pady=(6, 0))
        self.build_firmware_card(page)

        body = self.card(page, "Helligkeit",
                         "Nach Sonne: Die Nacht beginnt nach dem echten Sonnenuntergang an deinem Ort und endet mit dem "
                         "Sonnenaufgang – mit weichem Übergang, statt hart umzuschalten.")
        self.add_fields(body, [
            C("device", "brightness_mode", "Tag/Nacht nach", [("sun", "Sonnenauf- und -untergang"), ("hours", "Festen Uhrzeiten")]),
            I("device", "day_brightness", "Tag", 0, 100, 5, "%"),
            I("device", "night_brightness", "Nacht", 0, 100, 5, "%"),
            I("device", "sun_evening_offset_minutes", "Nacht ab Sonnenuntergang +", -60, 120, 5, "min"),
            I("device", "sun_morning_offset_minutes", "Tag ab Sonnenaufgang +", -60, 120, 5, "min"),
            I("device", "twilight_minutes", "Übergang", 0, 90, 5, "min", "0 = hart umschalten"),
            I("device", "night_start_hour", "Nacht beginnt (feste Zeit)", 18, 23, 1, "Uhr", "nur im Modus „Festen Uhrzeiten“"),
            I("device", "night_end_hour", "Nacht endet (feste Zeit)", 4, 10, 1, "Uhr"),
        ])
        self.sun_label = ctk.CTkLabel(body, text="", font=font(12), text_color=GOLD, justify="left")
        self.sun_label.grid(sticky="w", pady=(6, 0))
        self.update_sun_label()

        body = self.card(page, "Standby & Herunterfahren",
                         "Windows meldet dem Skript, bevor der PC schläft oder herunterfährt. Dann bekommt die Uhr "
                         "noch schnell Bescheid, statt ein veraltetes Bild stehen zu lassen.")
        self.add_fields(body, [
            C("device", "standby_mode", "Dann", [("clock", "Eingebaute Uhr der SmallTV zeigen"), ("dark", "Anzeige dunkel"),
                                                 ("none", "Nichts tun")]),
        ])

        body = self.card(page, "Aufräumen",
                         "Sicherungen (*.bak_…) wandern automatisch nach backups\\code. Was älter ist als die eingestellten "
                         "Tage, packt das Skript einmal täglich in Monats-ZIPs unter backups\\archiv. Gelöscht wird nichts.")
        self.add_fields(body, [
            B("maintenance", "enabled", "Automatisch aufräumen"),
            I("maintenance", "keep_days", "Einzeln behalten", 7, 120, 1, "Tage"),
        ])

        body = self.card(page, "Autostart",
                         "Startet SmartClock unsichtbar mit Windows (20 s nach der Anmeldung, damit das WLAN steht). "
                         "Wirkt sofort, ohne Speichern.")
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.grid(sticky="ew")
        row.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(row, text="SmartClock mit Windows starten", font=font(13), text_color=TEXT).grid(row=0, column=0, sticky="w")
        self.autostart_var = ctk.BooleanVar(value=autostart_enabled())
        ctk.CTkSwitch(row, text="", variable=self.autostart_var, onvalue=True, offvalue=False, progress_color=GOLD,
                      button_color=TEXT, fg_color="#34343d", width=46, command=self.toggle_autostart).grid(row=0, column=1, sticky="e")
        row2 = ctk.CTkFrame(body, fg_color="transparent")
        row2.grid(sticky="w", pady=(10, 0))
        self._button(row2, "Verknüpfung für Studio anlegen", self.make_shortcuts, secondary=True, width=240).pack(side="left")
        self.autostart_label = ctk.CTkLabel(body, text="", font=font(12), text_color=MUTED, justify="left")
        self.autostart_label.grid(sticky="w", pady=(6, 0))
        self.update_autostart_label()
        body = self.card(page, "Abwesenheit",
                         "Wenn der PC gesperrt ist (Win + L) oder länger keine Eingabe kam. Läuft Musik, zählt nur das Sperren.")
        self.add_fields(body, [
            B("device", "away_enabled", "Abwesenheitsmodus aktiv"),
            B("device", "away_on_lock", "Beim Sperren des PCs"),
            I("device", "away_idle_minutes", "Nach Inaktivität", 0, 120, 5, "min", "0 = nur beim Sperren"),
            C("device", "away_mode", "Dann", [("clock", "Eingebaute Uhr der SmallTV zeigen"), ("dim", "Rotation gedimmt weiter"),
                                              ("dark", "Anzeige schwarz")]),
            I("device", "away_brightness", "Helligkeit bei Abwesenheit", 0, 100, 5, "%"),
            I("device", "away_theme", "Theme der eingebauten Uhr", 1, 7, 1, "", "1 = Wetteruhr; mit „Testen“ ausprobieren"),
            I("device", "home_theme", "Theme für eigene Bilder", 1, 7, 1, "", "3 = Fotoalbum (Standard)"),
        ])
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.grid(sticky="w", pady=(6, 0))
        self._button(row, "Uhr-Theme testen", lambda: self.clock_cmd(f"theme={self._field_value('device', 'away_theme')}"),
                     secondary=True, width=160).pack(side="left", padx=(0, 8))
        self._button(row, "Zurück zu eigenen Bildern", lambda: self.clock_cmd(f"theme={self._field_value('device', 'home_theme')}"),
                     secondary=True, width=200).pack(side="left")

    # ------------------------------------------------ Uhr-Firmware (Stream-Firmware: Status + Fernbedienung)
    def build_firmware_card(self, page):
        body = self.card(page, "Uhr-Firmware",
                         "Welche Firmware auf der Uhr läuft, erkennt das Programm selbst und stellt die Betriebsart passend ein. "
                         "Mit der Stream-Firmware siehst du hier WLAN-Zustand und Protokoll der Uhr und kannst sie fernbedienen.")
        self.fw_label = ctk.CTkLabel(body, text="Noch nicht abgefragt.", font=font(12), text_color=MUTED, justify="left",
                                     wraplength=640)
        self.fw_label.grid(sticky="w")
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.grid(sticky="w", pady=(8, 0))
        self._button(row, "Status abrufen", self.fw_refresh, secondary=True, width=140).pack(side="left", padx=(0, 8))
        self.fw_buttons = [
            self._button(row, "Bild drehen ↻", self.fw_rotate, secondary=True, width=130),
            self._button(row, "Protokoll", self.fw_log, secondary=True, width=110),
            self._button(row, "Neu starten", self.fw_reboot, secondary=True, width=120),
        ]
        row2 = ctk.CTkFrame(body, fg_color="transparent")
        row2.grid(sticky="w", pady=(8, 0))
        self.fw_buttons.append(self._button(row2, "Einstellungsseite", lambda: self.fw_open("/"), secondary=True, width=150))
        for b in self.fw_buttons:
            b.pack(side="left", padx=(0, 8))
            b.configure(state="disabled")
        self._button(row2, "Anleitung Stream-Firmware", self.fw_guide, secondary=True, width=220).pack(side="left")
        self.fw_box = ctk.CTkTextbox(body, height=0, fg_color="#101014", font=ctk.CTkFont(family="Consolas", size=11))
        self._fw_state = {}
        self.after(1500, self.fw_refresh)

    def _fw_ip(self):
        return self._field_value("device", "clock_ip")

    def fw_refresh(self):
        ip = self._fw_ip()
        self.fw_label.configure(text=f"Frage {ip} …", text_color=MUTED)

        def work():
            import requests
            info = sc.identify_clock(ip, timeout=3) if sc else None
            st = requests.get(f"http://{ip}/status", timeout=3).json() if info and info.get("backend") == "stream" else None
            if st and sc:
                sc.sync_clock_lang(ip)                    # Uhr spricht dieselbe Sprache wie das Studio
            return info, st

        def done(res):
            info, st = res if isinstance(res, tuple) else (None, None)
            self._fw_state = st or {}
            for b in self.fw_buttons:
                b.configure(state="normal" if st else "disabled")
            if not info:
                self.fw_label.configure(text=f"✗ Keine Uhr unter {ip} – eingeschaltet und im WLAN?", text_color=RED)
                return
            if not st:
                self.fw_label.configure(text=f"✓ {info.get('m', 'Uhr')} {info.get('v', '')} – klassische Betriebsart (Bilder werden "
                                             "auf die Uhr geladen).\nTipp: Die Stream-Firmware verbindet sich nach WLAN-Ausfällen "
                                             "selbst wieder und zeigt Live-Werte – siehe „Anleitung Stream-Firmware“.",
                                        text_color=TEXT)
                return
            r, up = int(st.get("rssi", 0)), int(st.get("uptime_s", 0))
            q = "gut" if r > -60 else "mittel" if r > -72 else "schwach"
            self.fw_label.configure(text="\n".join([
                f"✓ Stream-Firmware {st.get('version') or info.get('v', '')} · PC-Programm "
                f"{'verbunden' if st.get('stream_client') else 'nicht verbunden'}",
                f"WLAN {st.get('ssid', '–')} · Kanal {st.get('channel', '–')} · Signal {q} ({r} dBm)",
                f"Abbrüche seit Start: {st.get('disconnects', 0)} · letzter Grund: {st.get('last_reason', '–')} · "
                f"läuft seit {up // 3600} h {up % 3600 // 60} min"]), text_color=GREEN)
        self._bg(work, done)

    def fw_get(self, path, then=None, wait_ms=1200):
        ip = self._fw_ip()

        def work():
            import requests
            return requests.get(f"http://{ip}{path}", timeout=5).text

        def done(res):
            if isinstance(res, Exception):
                self.status.configure(text=f"✗ Uhr antwortet nicht ({path})", text_color=RED)
                return
            if then:
                then(res)
            self.after(wait_ms, self.fw_refresh)
        self._bg(work, done)

    def fw_rotate(self):
        self.fw_get("/config?rotation=%d" % ((int(self._fw_state.get("rotation", 0)) + 1) % 4))

    def fw_reboot(self):
        if messagebox.askyesno("SmartClock Studio", "Uhr jetzt neu starten? Sie ist danach ca. 10 s nicht erreichbar."):
            self.fw_get("/reboot", wait_ms=15000)

    def fw_log(self):
        def show(text):
            self.fw_box.configure(height=200, state="normal")
            self.fw_box.grid(sticky="ew", pady=(8, 0))
            self.fw_box.delete("1.0", "end")
            self.fw_box.insert("1.0", text.strip() or "(Protokoll leer)")
            self.fw_box.see("end")
            self.fw_box.configure(state="disabled")
        self.fw_get("/log", show, wait_ms=500)

    def fw_open(self, path):
        import webbrowser
        webbrowser.open(f"http://{self._fw_ip()}{path}")

    def fw_guide(self):
        bases = [APP_DIR, getattr(sys, "_MEIPASS", ""), os.path.dirname(os.path.abspath(__file__))]
        for p in [os.path.join(b, *parts) for b in bases if b for parts in
                  (("Firmware", "smartclock_stream", "ANLEITUNG.md"), ("firmware", "smartclock-stream", "README.md"))]:
            if os.path.exists(p):
                os.startfile(p)  # type: ignore[attr-defined]
                return
        messagebox.showinfo("SmartClock Studio", "Die Anleitung liegt im Projekt unter firmware/smartclock-stream/README.md.")

    def build_design(self, page):
        self.page_header(page, "Design", "Farbschema, bewegte Wetter-Icons und die Mondphase in der Nacht")
        body = self.card(page, "Sprache / Language",
                         "Gilt für Uhr, Widget, Assistent und Studio. Das Studio übernimmt die Sprache nach einem Neustart.")
        self.cfg.setdefault("ui", {}).setdefault("language", getattr(i18n, "LANG", "de") if i18n else "de")
        self.add_fields(body, [C("ui", "language", "Sprache der Oberfläche", [("de", "Deutsch"), ("en", "English")])])
        body = self.card(page, "Farbschema",
                         "„Gold auf Schwarz“ färbt alle Akzente in Gold-Töne gleicher Helligkeit um, Grau wird warmgrau. "
                         "Wirkt auf alle Seiten.")
        self.add_fields(body, [
            C("design", "theme", "Schema", [("classic", "Klassisch (bunte Akzente)"), ("gold", "Gold auf Schwarz")]),
            B("design", "gold_keep_photos", "Cover in Originalfarben", "Album- und Spielcover nicht umfärben"),
            B("design", "gold_keep_warnings", "Warnfarben behalten", "Unwetter, Pollen, Gaming-Warnung und „MIC AUS“ bleiben farbig"),
            B("design", "gold_keep_weather", "Wetterfarben behalten", "Wetterseiten und Regenalarm bleiben wetterabhängig farbig (Sonne gelb, Regen blau …)"),
        ])
        body = self.card(page, "Bewegte Wetter-Icons",
                         "Mit der Original-Firmware nicht möglich: Die Uhr nimmt GIFs zwar an, zeigt im Album aber nur das "
                         "erste Bild (zweimal getestet am 19.11.). Der Code dafür bleibt erhalten und lässt sich mit der "
                         "Stream-Firmware wieder nutzen.")
        body = self.card(page, "Mondphase",
                         "Ruhige, dunkle Seite mit der aktuellen Mondphase, Beleuchtung und dem nächsten Voll- oder Neumond. "
                         "Wird ohne Internet berechnet.")
        self.add_fields(body, [
            B("design", "moon_page", "Mondseite zeigen"),
            B("design", "moon_only_night", "Nur nachts", "nach Sonnenuntergang bzw. in der eingestellten Nachtzeit"),
            I("design", "moon_seconds", "Anzeigedauer", 5, 60, 5, "s"),
        ])

    def send_gif_test(self):
        if sc is None:
            return
        cfg = self.collect()
        cfg.setdefault("design", {})["animate_weather"] = True
        rt = sc.get_runtime(cfg)
        self.gif_label.configure(text="Sende GIF …", text_color=MUTED)

        def work():
            try:
                weather = sc.fetch_weather(rt)
            except Exception:
                weather = sample_weather()
            data = sc.encode_gif(rt, sc.build_animated(rt, lambda: sc.build_weather_now_image(rt, weather)))
            return sc._upload_bytes(rt, data, "gif_test.gif", "image/gif"), len(data)

        def done(res):
            if isinstance(res, Exception) or not res[0]:
                self.gif_label.configure(text=f"✗ Uhr hat das GIF nicht angenommen {'' if not isinstance(res, Exception) else res}",
                                         text_color=RED)
            else:
                self.gif_label.configure(text=f"✓ Gesendet ({res[1] // 1024} KB). Bewegt sich der Regen auf der Uhr? "
                                              "Wenn ja: Animation einschalten und speichern.", text_color=GREEN)
        self._bg(work, done)

    def build_claude(self, page):
        self.page_header(page, "Kommentar", "Eine kurze, lockere Zeile zum Wetter – von der lokalen KI, aus der Spruch-Bibliothek oder von Claude")
        body = self.card(page, "Quelle",
                         "Lokale KI (Ollama): kostenlos, ohne Konto, Daten bleiben auf dem PC; das Modell wird nur für ein paar "
                         "Sekunden geladen und während Spielen nicht gefragt. Spruch-Bibliothek: ganz ohne KI. "
                         "Claude: beste Texte, braucht einen API-Schlüssel mit Guthaben. Automatisch: nimmt die lokale KI, "
                         "wenn sie installiert ist und läuft, sonst die Sprüche – passt für jeden PC.")
        self.add_fields(body, [
            B("claude", "comment_enabled", "Kommentar aktiv"),
            C("claude", "source", "Quelle", [("auto", "Automatisch (lokale KI, sonst Sprüche)"), ("ollama", "Lokale KI (Ollama)"), ("library", "Spruch-Bibliothek (ohne KI)"),
                                             ("claude", "Claude (API-Schlüssel)")]),
            B("claude", "fallback_library", "Spruch als Ersatz", "wenn die KI gerade nicht erreichbar ist"),
        ])
        body = self.card(page, "Lokale KI (Ollama)",
                         "„Einrichten“ installiert Ollama bei Bedarf (winget), startet es und lädt das Modell herunter "
                         "(einmalig, ca. 2 GB). Danach startet Ollama mit Windows und braucht ohne Anfrage kaum Speicher.")
        self.add_fields(body, [
            T("claude", "ollama_model", "Modell", "empfohlen: gemma3:4b", width=200),
            T("claude", "ollama_url", "Adresse", width=220),
        ])
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.grid(sticky="w", pady=(8, 0))
        self._button(row, "Ollama einrichten", self.setup_ollama, width=170).pack(side="left", padx=(0, 8))
        self._button(row, "Test-Kommentar holen", self.test_claude, secondary=True, width=190).pack(side="left")
        self.ollama_label = ctk.CTkLabel(body, text="", font=font(12), text_color=MUTED, justify="left", wraplength=620)
        self.ollama_label.grid(sticky="w", pady=(8, 0))
        body = self.card(page, "Kommentar-Einstellungen")
        self.add_fields(body, [
            C("claude", "comment_tone", "Ton", [("locker", "Locker"), ("trocken", "Trocken-humorvoll"), ("frech", "Frech"),
                                                ("motivierend", "Motivierend"), ("sachlich", "Sachlich")]),
            C("claude", "placement", "Wo anzeigen", [("page", "Eigene Seite nach „Wetter – Jetzt“"),
                                                     ("weather_now", "Auf „Wetter – Jetzt“ statt Stundenleiste")]),
            I("claude", "comment_max_chars", "Länge höchstens", 40, 120, 5, "Zeichen"),
            I("claude", "comment_seconds", "Anzeigedauer (eigene Seite)", 5, 30, 1, "s"),
            I("claude", "daily_request_limit", "Höchstens Anfragen pro Tag", 10, 200, 10, "", "Sicherheitsgrenze (wichtig bei Claude)"),
        ])
        body = self.card(page, "Häufigkeit nach Aktivität",
                         "Sitzt du am PC, kommen Sprüche öfter. Bist du weg (keine Maus/Tastatur), seltener. "
                         "Wiederholungen werden erkannt und durch einen neuen Spruch ersetzt.")
        self.add_fields(body, [
            I("claude", "idle_after_minutes", "Als „nicht aktiv“ gilt nach", 1, 30, 1, "min ohne Eingabe"),
            I("claude", "show_every_active_minutes", "Wetter-Spruch zeigen – aktiv alle", 0, 60, 5, "min", "0 = jede Runde"),
            I("claude", "show_every_idle_minutes", "Wetter-Spruch zeigen – inaktiv alle", 5, 180, 5, "min"),
            I("claude", "refresh_active_minutes", "Neuer Text – aktiv alle", 5, 120, 5, "min"),
            I("claude", "refresh_idle_minutes", "Neuer Text – inaktiv alle", 15, 240, 15, "min"),
        ])
        body = self.card(page, "Sprüche in anderen Bereichen")
        self.add_fields(body, [
            B("claude", "gaming_comment", "Nach jeder Gaming-Session", "kommt nach Bilanz und Wochenbilanz"),
            B("claude", "music_comment", "Während Musik läuft", "kurze Seite zwischendurch, danach wieder die Musik"),
            I("claude", "music_comment_active_minutes", "Musik-Spruch – aktiv alle", 5, 60, 5, "min"),
            I("claude", "music_comment_idle_minutes", "Musik-Spruch – inaktiv alle", 10, 180, 5, "min"),
            I("claude", "music_comment_seconds", "Musik-Spruch Anzeigedauer", 4, 20, 1, "s"),
        ])
        body = self.card(page, "Claude (nur bei Quelle „Claude“)",
                         "Der Schlüssel kommt von platform.claude.com (eigenes Guthaben, nicht dein Claude-Abo). Er wird als "
                         "Windows-Umgebungsvariable gespeichert – nicht in der Config, nicht im Log.")
        self.add_fields(body, [T("claude", "api_key_env", "Name der Umgebungsvariable", width=220),
                               T("claude", "model", "Claude-Modell", "günstigstes: claude-haiku-5-5", width=200)])
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.grid(sticky="ew", pady=(8, 0))
        row.grid_columnconfigure(0, weight=1)
        self.key_entry = ctk.CTkEntry(row, show="•", placeholder_text="Schlüssel hier einfügen (sk-ant-…)", height=32,
                                      fg_color=FIELD, border_color="#30303a", font=font(13))
        self.key_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self._button(row, "Schlüssel speichern", self.save_api_key, width=170).grid(row=0, column=1)
        self.claude_label = ctk.CTkLabel(body, text="", font=font(12), text_color=MUTED, justify="left", wraplength=620)
        self.claude_label.grid(sticky="w", pady=(8, 0))
        self.update_claude_label()

    def update_claude_label(self, extra=""):
        if sc is None or not hasattr(self, "claude_label"):
            return
        try:
            rt = sc.get_runtime(self.collect())
            has_key = bool(sc.claude_api_key(rt))
            data = sc._claude_load()
            today = datetime.now().strftime("%Y-%m-%d")
            parts = ["✓ Schlüssel gefunden" if has_key else "✗ Kein Schlüssel hinterlegt"]
            if data.get("day") == today:
                cost = data.get("tokens_in", 0) * 0.10 / 1e6 + data.get("tokens_out", 0) * 0.50 / 1e6
                parts.append(f"heute {data.get('count', 0)} Anfragen, ca. {cost * 100:.2f} US-Cent (Haiku-5.5-Preis)")
            if data.get("error"):
                parts.append(f"letzter Fehler: {data['error']}")
            text = " · ".join(parts) + (f"\n{extra}" if extra else "")
            self.claude_label.configure(text=text, text_color=GREEN if has_key and not data.get("error") else MUTED)
        except Exception as e:
            self.claude_label.configure(text=f"Status nicht lesbar: {e}")

    def setup_ollama(self):
        """Ollama pruefen, bei Bedarf installieren/starten und das Modell laden - Fortschritt im Label."""
        import requests
        url = (self._field_value("claude", "ollama_url") or "http://127.0.0.1:11434").rstrip("/")
        model = (self._field_value("claude", "ollama_model") or "qwen2.5:3b").strip()
        say = lambda text, color=MUTED: self.after(0, lambda: self.ollama_label.configure(text=text, text_color=color))
        flags = 0x08000000 if os.name == "nt" else 0

        def running():
            try:
                return requests.get(f"{url}/api/version", timeout=2).ok
            except Exception:
                return False

        def find_exe():
            base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama")
            for name in ("ollama app.exe", "ollama.exe"):
                p = os.path.join(base, name)
                if os.path.exists(p):
                    return p
            return None

        def start_ollama():
            exe = find_exe()
            if not exe:
                return False
            if exe.endswith("ollama app.exe"):
                subprocess.Popen([exe], cwd=os.path.dirname(exe), creationflags=flags)
            else:
                subprocess.Popen([exe, "serve"], cwd=os.path.dirname(exe), creationflags=flags,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(40):
                if running():
                    return True
                time.sleep(0.5)
            return running()

        def user_env(name):
            val = os.environ.get(name, "")
            if os.name == "nt":
                try:
                    import winreg
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                        val = str(winreg.QueryValueEx(k, name)[0])
                except Exception:
                    pass
            return val.strip()

        def fix_models_dir():
            """OLLAMA_MODELS zeigt auf einen nicht erreichbaren Ort (z. B. Netzlaufwerk) -> lokalen Ordner setzen."""
            current = user_env("OLLAMA_MODELS")
            if not current or os.path.isdir(current):
                return False
            target = os.path.join(os.path.splitdrive(APP_DIR)[0] + os.sep, "Ollama-Modelle")
            os.makedirs(target, exist_ok=True)
            subprocess.run(["setx", "OLLAMA_MODELS", target], capture_output=True, creationflags=flags, timeout=20)
            os.environ["OLLAMA_MODELS"] = target
            for exe in ("ollama app.exe", "ollama.exe"):
                subprocess.run(["taskkill", "/IM", exe, "/F"], capture_output=True, creationflags=flags, timeout=20)
            time.sleep(2)
            say(f"Modellordner war nicht erreichbar ({current[:50]}) – jetzt {target}. Starte Ollama neu …")
            return True

        def work():
            try:
                say("Prüfe Ollama …")
                fix_models_dir()
                if not running():
                    if not find_exe():
                        say("Ollama ist nicht installiert – installiere über winget (kann einige Minuten dauern) …")
                        res = subprocess.run(["winget", "install", "--id", "Ollama.Ollama", "-e", "--silent",
                                              "--accept-source-agreements", "--accept-package-agreements"],
                                             capture_output=True, text=True, creationflags=flags, timeout=1200)
                        if not find_exe():
                            tail = (res.stdout or res.stderr or "").strip().splitlines()[-1:] or [""]
                            say(f"✗ Installation nicht geklappt: {tail[0][:120]}", RED)
                            return
                    say("Starte Ollama …")
                    if not start_ollama():
                        say("✗ Ollama startet nicht. Bitte einmal über das Startmenü öffnen.", RED)
                        return
                tags = requests.get(f"{url}/api/tags", timeout=5).json().get("models", [])
                names = {m.get("name") for m in tags} | {m.get("model") for m in tags}
                if model not in names and f"{model}:latest" not in names:
                    say(f"Lade Modell {model} herunter …")
                    with requests.post(f"{url}/api/pull", json={"model": model, "stream": True}, stream=True,
                                       timeout=(5, 600)) as r:
                        last = 0
                        for line in r.iter_lines():
                            if not line:
                                continue
                            ev = json.loads(line)
                            if ev.get("error"):
                                say(f"✗ Download-Fehler: {ev['error'][:120]}", RED)
                                return
                            total, done_ = ev.get("total"), ev.get("completed")
                            if total and done_ and time.time() - last > 0.5:
                                last = time.time()
                                say(f"Lade Modell {model}: {done_ * 100 // total} % "
                                    f"({done_ / 1e9:.2f} von {total / 1e9:.2f} GB)")
                            elif ev.get("status") and time.time() - last > 0.5:
                                say(f"Modell {model}: {ev['status']}")
                say("Teste das Modell …")
                cfg = self.collect()
                cfg.setdefault("claude", {})["source"] = "ollama"
                rt = sc.get_runtime(cfg)
                try:
                    weather = sc.fetch_weather(rt)
                except Exception:
                    weather = sample_weather()
                result, err = sc.ollama_request_comment(rt, sc.claude_weather_facts(rt, weather))
                if result:
                    say(f"✓ Ollama läuft mit {model}. Probe: „{result['text']}“", GREEN)
                else:
                    say(f"✗ Ollama läuft, aber der Test schlug fehl: {err}", RED)
            except Exception as e:
                say(f"✗ Fehler: {e}", RED)

        threading.Thread(target=work, daemon=True).start()

    def save_api_key(self):
        key = self.key_entry.get().strip()
        name = (self._field_value("claude", "api_key_env") or "ANTHROPIC_API_KEY").strip()
        if not key:
            self.status.configure(text="Bitte zuerst den Schlüssel einfügen", text_color=ORANGE)
            return
        try:
            flags = 0x08000000 if os.name == "nt" else 0
            res = subprocess.run(["setx", name, key], capture_output=True, text=True, creationflags=flags, timeout=20)
            if res.returncode != 0:
                raise RuntimeError("setx fehlgeschlagen")
            os.environ[name] = key  # gilt sofort fuer die App und fuer von ihr gestartete Prozesse
            self.key_entry.delete(0, "end")
            self.status.configure(text=f"✓ Schlüssel als {name} gespeichert", text_color=GREEN)
        except Exception as e:
            self.status.configure(text=f"Speichern fehlgeschlagen: {e}", text_color=RED)
        self.update_claude_label()

    def test_claude(self):
        if sc is None:
            return
        cfg = self.collect()
        rt = sc.get_runtime(cfg)
        self.ollama_label.configure(text="Frage die gewählte Quelle …", text_color=MUTED)

        def work():
            try:
                weather = sc.fetch_weather(rt)
            except Exception:
                weather = sample_weather()
            facts = sc.claude_weather_facts(rt, weather)
            return sc.generate_comment(rt, facts, weather)

        def done(res):
            if isinstance(res, Exception):
                self.ollama_label.configure(text=f"Fehler: {res}", text_color=RED)
                return
            result, err = res
            if not result:
                self.ollama_label.configure(text=f"✗ {err}", text_color=RED)
            else:
                note = f"   (Quelle: {result['source']}" + (f", Hinweis: {err})" if err else ")")
                self.ollama_label.configure(text=f"„{result['text']}“{note}", text_color=ORANGE if err else GREEN)
                self._test_comment = result["text"]
        self._bg(work, done)

    def build_pages(self, page):
        self.page_header(page, "Seiten", "Reihenfolge und Dauer der Rotation. Gaming und Musik haben Vorrang, wenn aktiv.")
        body = self.card(page, "Reihenfolge", "Häkchen = Seite ist in der Rotation. Pfeile verschieben.")
        self.order_frame = ctk.CTkFrame(body, fg_color="transparent")
        self.order_frame.grid(sticky="ew")
        self.order_frame.grid_columnconfigure(1, weight=1)
        order = list(self._value("pages", "order") or [])
        keys = order + [k for k in PAGE_NAMES if k not in order]
        for key in keys:
            self.page_order_rows.append({"key": key, "var": ctk.BooleanVar(value=key in order)})
        self.render_order()
        body = self.card(page, "Anzeigedauer")
        self.add_fields(body, [
            I("pages", "weather_now_seconds", "Wetter – Jetzt", 5, 90, 1, "s"),
            I("pages", "weather_today_seconds", "Wetter – Heute", 5, 90, 1, "s"),
            I("pages", "weather_tomorrow_seconds", "Wetter – Morgen", 5, 90, 1, "s"),
        ])
        self.build_claude_usage_card(page)

    def build_claude_usage_card(self, page):
        body = self.card(page, "Claude-Verbrauch",
                         "Zeigt, wie viel von deinem Claude-Abo verbraucht ist: Session (5 Stunden) und Woche, dazu die Zeit "
                         "bis zum Reset. Die Werte kommen offiziell aus der Statuszeile von Claude Code – ohne Login-Daten. "
                         "Sie werden nach jeder Antwort in Claude Code frisch, dazwischen bleibt der letzte Stand stehen."
                         " Tokens zählt SmartClock aus den lokalen Claude-Code-Logs dieses PCs (ohne Cache-Lesezugriffe). „Übrig“ ist nur eine grobe Schätzung: Chat auf claude.ai und andere Geräte zählen beim Limit mit, aber nicht bei den Tokens. Das Tempo kommt aus dem Verlauf der Prozentwerte.")
        self.add_fields(body, [
            C("claude_usage", "mode", "Claude-Seite auf der Uhr",
              [("normal", "Normal in der Rotation"), ("alternate", "Im Wechsel (nach jeder Seite)"),
               ("auto", "Nach Verbrauch"), ("pin", "Fest (Uhr bleibt auf dieser Seite)")],
              "Nach Verbrauch: normal, ab der ersten Schwelle im Wechsel, ab der zweiten fest. Außer bei „Normal“ steht "
              "der Verbrauch auch dauerhaft rechts im Desktop-Widget. Musik, Spiel und Abwesenheit gehen vor – während Musik "
              "blendet die Uhr Claude alle 2 Minuten kurz ein, ist die Seite gerade fest, im Wechsel mit der Musik"),
            I("claude_usage", "auto_alt_pct", "Nach Verbrauch: im Wechsel ab", 10, 100, 5, "%"),
            I("claude_usage", "auto_pin_pct", "Nach Verbrauch: fest ab", 10, 100, 5, "%"),
            I("claude_usage", "seconds", "Anzeigedauer in der Rotation", 5, 60, 1, "s"),
            I("claude_usage", "max_age_hours", "In der Rotation nur Werte jünger als", 1, 168, 1, "h"),
            I("claude_usage", "ping_minutes", "Auto-Abfrage alle", 0, 120, 5, "min",
              "0 = aus. Hält die Werte frisch, auch wenn du Claude nur am Handy oder im Browser nutzt: "
              "eine Mini-Anfrage an Claude Code (kleinstes Modell, ohne Projektdateien), ca. 1.000 Tokens je Abfrage. "
              "Fällt aus, wenn Claude Code gerade ohnehin frische Werte geliefert hat. Einmalig nötig: claude_anmelden.bat"),
        ])
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.grid(sticky="w", pady=(8, 0))
        info = ctk.CTkLabel(body, text="", font=font(12), text_color=MUTED, justify="left")
        info.grid(sticky="w", pady=(6, 0))

        def show(msg=""):
            try:
                import claude_usage
                info.configure(text=((msg + "\n") if msg else "") + claude_usage.status_text())
            except Exception as e:
                info.configure(text=f"Fehler: {e}")

        def run(fn_name):
            try:
                import claude_usage
                show(getattr(claude_usage, fn_name)())
            except Exception as e:
                info.configure(text=f"Fehler: {e}")
        self._button(row, "Mit Claude Code verbinden", lambda: run("install"), width=210).pack(side="left", padx=(0, 8))
        self._button(row, "Trennen", lambda: run("uninstall"), secondary=True).pack(side="left", padx=(0, 8))
        self._button(row, "Aktualisieren", show, secondary=True).pack(side="left", padx=(0, 8))

        def ping_now():
            import threading
            info.configure(text="Frage Claude Code ab …")

            def work():
                try:
                    import claude_usage
                    msg = claude_usage.ping()[1]
                except Exception as e:
                    msg = f"Fehler: {e}"
                self.after(0, lambda: show(msg))
            threading.Thread(target=work, daemon=True).start()
        self._button(row, "Jetzt abfragen", ping_now, secondary=True).pack(side="left")
        show()

    def render_order(self):
        for w in self.order_frame.winfo_children():
            w.destroy()
        for i, row in enumerate(self.page_order_rows):
            name, hint = PAGE_NAMES.get(row["key"], (row["key"], ""))
            line = ctk.CTkFrame(self.order_frame, fg_color=FIELD, corner_radius=10)
            line.grid(row=i, column=0, columnspan=4, sticky="ew", pady=3)
            line.grid_columnconfigure(1, weight=1)
            ctk.CTkCheckBox(line, text="", variable=row["var"], width=24, fg_color=GOLD, hover_color=GOLD_HOVER,
                            checkmark_color="#111111", command=self.mark_dirty).grid(row=0, column=0, padx=(12, 4), pady=8)
            txt = ctk.CTkFrame(line, fg_color="transparent")
            txt.grid(row=0, column=1, sticky="w")
            ctk.CTkLabel(txt, text=f"{i + 1}.  {name}", font=font(13, True), text_color=TEXT).pack(anchor="w")
            ctk.CTkLabel(txt, text=hint, font=font(11), text_color=MUTED).pack(anchor="w")
            ctk.CTkButton(line, text="▲", width=34, height=28, fg_color="#2a2a33", hover_color="#34343e",
                          command=lambda i=i: self.move_page(i, -1)).grid(row=0, column=2, padx=2)
            ctk.CTkButton(line, text="▼", width=34, height=28, fg_color="#2a2a33", hover_color="#34343e",
                          command=lambda i=i: self.move_page(i, 1)).grid(row=0, column=3, padx=(2, 10))

    def move_page(self, i, delta):
        j = i + delta
        if 0 <= j < len(self.page_order_rows):
            rows = self.page_order_rows
            rows[i], rows[j] = rows[j], rows[i]
            self.render_order()
            self.mark_dirty()

    # ------------------------------------------------ Aktionen
    def _field_value(self, section, key):
        for f in self.fields:
            if f.section == section and f.key == key and f.var is not None:
                return f.var.get()
        return self._value(section, key)

    def save(self):
        try:
            cfg = self.collect(strict=True)
        except ValueError as e:
            self.status.configure(text=str(e), text_color=RED)
            return
        try:
            backup_config()
            raw = load_config_raw()
            # nur Bereiche schreiben, die die App kennt - fremde Schluessel bleiben erhalten
            for section, values in cfg.items():
                if isinstance(values, dict):
                    raw.setdefault(section, {}).update(values)
                else:
                    raw[section] = values
            tmp = CONFIG_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(raw, f, ensure_ascii=False, indent=2)
            os.replace(tmp, CONFIG_FILE)
            self.cfg = cfg
            self.dirty = False
            self.status.configure(text=f"✓ Gespeichert um {datetime.now().strftime('%H:%M:%S')} – das Skript übernimmt es automatisch",
                                  text_color=GREEN)
        except Exception as e:
            self.status.configure(text=f"Speichern fehlgeschlagen: {e}", text_color=RED)

    def revert(self):
        """Verwirft alle ungespeicherten Aenderungen und laedt die Config neu."""
        self._loading = True
        current = getattr(self, "current_page", "Übersicht")
        self.cfg = merged_config()
        self.fields = []
        self.page_order_rows = []
        for page in self.pages.values():
            page.destroy()
        self.pages = {}
        self.content.destroy()
        self._build_content()
        self.show_page(current)
        self.after(600, self._finish_loading)
        self.after(650, lambda: self.status.configure(text="Änderungen verworfen – gespeicherter Stand geladen"))
        self.refresh_dashboard(loop=False)
        self.schedule_preview(0)

    def on_close(self):
        if self.dirty:
            if not messagebox.askyesno("SmartClock Studio", "Es gibt ungespeicherte Änderungen. Trotzdem schließen?"):
                return
        self.destroy()

    def update_sun_label(self):
        if sc is None or not hasattr(self, "sun_label"):
            return
        try:
            cfg = self.collect()
            rt = sc.get_runtime(cfg)
            d = cfg["device"]
            if d.get("brightness_mode") == "sun":
                rise, sset = sc.sun_times_for(rt["latitude"], rt["longitude"])
                start = sset + timedelta(minutes=int(d.get("sun_evening_offset_minutes", 30)))
                end = rise + timedelta(minutes=int(d.get("sun_morning_offset_minutes", 0)))
                text = (f"Heute: Sonnenaufgang {rise:%H:%M}, Sonnenuntergang {sset:%H:%M}\n"
                        f"Nacht-Helligkeit von {start:%H:%M} bis {end:%H:%M} · jetzt {sc.current_brightness(rt)} %")
            else:
                text = f"Nacht von {d['night_start_hour']}:00 bis {d['night_end_hour']}:00 · jetzt {sc.current_brightness(rt)} %"
            self.sun_label.configure(text=text)
        except Exception as e:
            self.sun_label.configure(text=f"Sonnenzeiten nicht berechenbar: {e}")

    def update_autostart_label(self):
        on = autostart_enabled()
        self.autostart_label.configure(
            text="✓ Aktiv – startet mit Windows (Task-Manager › Autostart-Apps)" if on else "Aus – SmartClock startet nur per Hand",
            text_color=GREEN if on else MUTED)

    def toggle_autostart(self):
        try:
            set_autostart(bool(self.autostart_var.get()))
            self.status.configure(text="Autostart " + ("eingeschaltet" if self.autostart_var.get() else "ausgeschaltet"),
                                  text_color=GREEN)
        except Exception as e:
            self.status.configure(text=f"Autostart fehlgeschlagen: {e}", text_color=RED)
            self.autostart_var.set(autostart_enabled())
        self.update_autostart_label()

    def make_shortcuts(self):
        self.status.configure(text="Lege Verknüpfungen an …", text_color=MUTED)

        def done(res):
            if isinstance(res, Exception):
                self.status.configure(text=f"Verknüpfung fehlgeschlagen: {res}", text_color=RED)
            else:
                self.status.configure(text="✓ „SmartClock Studio“ liegt auf dem Desktop und im Startmenü", text_color=GREEN)
        self._bg(create_shortcuts, done)

    def open_path(self, path):
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except Exception as e:
            self.status.configure(text=f"Öffnen fehlgeschlagen: {e}", text_color=RED)

    def _run_script(self, name):
        exe = sys.executable
        if exe.lower().endswith("pythonw.exe"):
            cand = os.path.join(os.path.dirname(exe), "python.exe")
            exe = cand if os.path.exists(cand) else exe
        flags = 0x08000000 if os.name == "nt" else 0
        role = {"start_hidden_singleton.py": "--launch", "stop_smartclock.py": "--stop"}.get(name)
        cmd = [sys.executable, role] if (_FROZEN and role) else [exe, os.path.join(APP_DIR, name)]
        subprocess.Popen(cmd, cwd=APP_DIR, creationflags=flags,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def setup_launch(self):
        """Einrichtungs-Assistent (Ort, Uhr, Spiele) erneut starten; danach die Einstellungen neu laden."""
        if self.dirty:
            self.save()
        cmd = [sys.executable, "--setup"] if _FROZEN else [pythonw_path(), os.path.join(APP_DIR, "setup_wizard.py")]
        try:
            proc = subprocess.Popen(cmd, cwd=APP_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            self.status.configure(text=f"Einrichtung: {e}", text_color=RED)
            return
        self.status.configure(text="Einrichtung läuft …", text_color=GOLD)

        def wait():
            if proc.poll() is None:
                self.after(1000, wait)
                return
            self.revert()                      # sonst wuerde ein spaeteres Speichern den neuen Ort ueberschreiben
            self.after(800, lambda: self.status.configure(text="Einrichtung übernommen", text_color=GREEN))
        self.after(1000, wait)

    def restart_script(self):
        if self.dirty:
            self.save()
        self._run_script("start_hidden_singleton.py")
        self.status.configure(text="SmartClock wird neu gestartet …", text_color=GOLD)
        self.after(6000, lambda: self.refresh_dashboard(loop=False))

    def stop_script(self):
        self._run_script("stop_smartclock.py")
        self.status.configure(text="SmartClock wird gestoppt …", text_color=ORANGE)
        self.after(4000, lambda: self.refresh_dashboard(loop=False))

    # ------------------------------------------------ Desktop-Widget
    W_PAGES = [("hours", "Nächste Stunden"), ("hints", "Hinweise (Frost, Gewitter, UV, Luft, ISS, Polarlicht)"),
               ("sky", "Himmel heute (nur abends)"), ("event", "Himmelsereignis mit Countdown"),
               ("solar", "Sonnensystem (Animation)"), ("tomorrow", "Morgen"), ("alerts", "Unwetter"),
               ("pollen", "Pollenflug"), ("deals", "Spiele-Angebote (Gratis + Steam-Wunschliste)"), ("comment", "Kommentar"),
               ("claude_usage", "Claude-Verbrauch")]

    def _widget_cfg_path(self):
        return os.path.join(APP_DIR, "widget_config.json")

    def _widget_cfg(self):
        try:
            with open(self._widget_cfg_path(), "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def build_widget(self, page):
        self.page_header(page, "Desktop-Widget", "Die Leiste auf dem PC-Monitor – läuft unabhängig von der Uhr")
        wc = self._widget_cfg()
        body = self.card(page, "Widget", "„Starten“ startet neu, falls es schon läuft. Strg+Alt+W blendet es ein und aus.")
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.grid(sticky="w")
        self._button(row, "Starten / neu starten", self.widget_launch, width=190).pack(side="left", padx=(0, 8))
        self._button(row, "Beenden", lambda: self.widget_cmd("quit"), secondary=True).pack(side="left", padx=(0, 8))
        self._button(row, "Übersicht öffnen", lambda: self.widget_cmd("overview"), secondary=True).pack(side="left", padx=(0, 8))
        self.widget_state_label = ctk.CTkLabel(body, text="", font=font(12), text_color=MUTED)
        self.widget_state_label.grid(sticky="w", pady=(8, 0))
        self.w_only = ctk.BooleanVar(value=bool((load_config_raw().get("device") or {}).get("widget_only", False)))
        ctk.CTkSwitch(body, text="Nur Desktop-Widget – keine SmartClock-Uhr ansteuern (für einen zweiten PC)",
                      variable=self.w_only, command=self.widget_only_set, font=font(13),
                      progress_color=GOLD).grid(sticky="w", pady=(10, 0))
        self.w_vars = {}
        body = self.card(page, "Anzeige")
        grid = ctk.CTkFrame(body, fg_color="transparent")
        grid.grid(sticky="w")
        opts = [("rotate_seconds", "Seitenwechsel (Wetter links, Mitte)",
                 [("aus", 0), ("8 s", 8), ("12 s", 12), ("15 s", 15), ("20 s", 20), ("30 s", 30)], 15),
                ("other_every_minutes", "Angebote, Himmel, Kommentar … in der Mitte",
                 [("nie", 0), ("alle 10 min", 10), ("alle 15 min", 15), ("alle 30 min", 30), ("alle 60 min", 60)], 30),
                ("strong_every_minutes", "Starke Ereignisse (Polarlicht, Gewitter, Meteore)",
                 [("alle 2 min", 2), ("alle 5 min", 5), ("alle 10 min", 10), ("alle 15 min", 15)], 5),
                ("solar_days_per_second", "Sonnensystem-Tempo",
                 [("ganz langsam (1 Jahr ≈ 12 min)", 0.5), ("langsam (1 Jahr ≈ 6 min)", 1.0),
                  ("mittel (1 Jahr ≈ 2 min)", 3.0), ("schnell (1 Jahr ≈ 1 min)", 6.0)], 1.0),
                ("panel_close_seconds", "Aufgeklappte Ansicht schließt nach",
                 [("3 s", 3), ("5 s", 5), ("8 s", 8), ("15 s", 15), ("30 s", 30)], 8),
                ("bg_opacity", "Hintergrund", [("deckend", 1.0), ("85 %", 0.85), ("70 %", 0.7), ("55 %", 0.55),
                                                ("40 %", 0.4), ("25 %", 0.25)], 0.7)]
        skins = [("Gold (Standard)", "gold"), ("Silber", "silber"), ("Eisblau", "eisblau"), ("Smaragd", "smaragd"),
                 ("Rubin", "rubin"), ("Violett", "violett"), ("Kupfer", "kupfer"), ("Neon-Cyan", "neon"),
                 ("Sakura", "sakura"), ("Limette", "limette")]
        cur_skin = wc.get("skin") or "gold"
        if cur_skin not in [v for _n, v in skins]:
            skins.append(("Eigene Farbe (%s)" % cur_skin, cur_skin))   # im Widget per Farbrad gewaehlt
        opts.append(("skin", "Farbe / Skin (eigene Farbe: Rechtsklick aufs Widget)", skins, "gold"))
        for i, (key, label, choices, dflt) in enumerate(opts):
            choices = [(tr(n), v) for n, v in choices]
            ctk.CTkLabel(grid, text=label, font=font(13), text_color=TEXT).grid(row=i, column=0, sticky="w", padx=(0, 16), pady=4)
            cur = wc.get(key, dflt)
            names = [c[0] for c in choices]
            sel = next((c[0] for c in choices if c[1] == cur), names[0])
            var = ctk.StringVar(value=sel)
            ctk.CTkOptionMenu(grid, values=names, variable=var, width=230, fg_color=FIELD, button_color=FIELD,
                              font=font(13)).grid(row=i, column=1, sticky="w", pady=4)
            self.w_vars[key] = ("choice", var, dict(choices))
        sw = [("animations", "Animationen (Überblenden, Sonnensystem, Puls)", True), ("autostart", "Mit Windows starten", True),
              ("hotkey", "Tastenkürzel Strg+Alt+W", True), ("volume_wheel", "Lautstärke per Mausrad über „Now Playing“", True),
              ("start_centered", "Beim Start groß und mittig auf dem Monitor", True)]
        for key, label, dflt in sw:
            var = ctk.BooleanVar(value=bool(wc.get(key, dflt)))
            ctk.CTkSwitch(body, text=label, variable=var, font=font(13), progress_color=GOLD).grid(sticky="w", pady=3)
            self.w_vars[key] = ("bool", var, None)
        body = self.card(page, "Seiten", "Wetterseiten wechseln links. Angebote, Himmel, Hinweise und Kommentar kommen in der Mitte "
                                         "gemeinsam im eingestellten Abstand. Klick auf die Leiste öffnet die Übersicht.")
        pages = wc.get("rotate_pages") or [k for k, _ in self.W_PAGES]
        self.w_pages = {}
        for key, label in self.W_PAGES:
            var = ctk.BooleanVar(value=key in pages)
            ctk.CTkCheckBox(body, text=label, variable=var, font=font(13), fg_color=GOLD, hover_color=GOLD).grid(sticky="w", pady=2)
            self.w_pages[key] = var
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.grid(sticky="w", pady=(10, 0))
        self._button(row, "Übernehmen", self.widget_apply).pack(side="left")
        self.after(1500, self.widget_refresh_state)

    def widget_apply(self):
        wc = self._widget_cfg()
        for key, (kind, var, mapping) in self.w_vars.items():
            wc[key] = mapping.get(var.get()) if kind == "choice" else bool(var.get())
        wc["rotate_pages"] = [k for k, _ in self.W_PAGES if self.w_pages[k].get()]
        try:
            tmp = self._widget_cfg_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(wc, f, indent=2, ensure_ascii=False)
            os.replace(tmp, self._widget_cfg_path())
            self.widget_cmd("reload")
            self.status.configure(text="Widget-Einstellungen übernommen", text_color=GREEN)
        except Exception as e:
            self.status.configure(text=f"Widget-Einstellungen: {e}", text_color=RED)

    def widget_only_set(self):
        """Modus 'nur Widget' direkt in die Config schreiben; das Hauptskript uebernimmt ihn beim naechsten Durchlauf."""
        on = bool(self.w_only.get())
        try:
            backup_config()
            raw = load_config_raw()
            raw.setdefault("device", {})["widget_only"] = on
            tmp = CONFIG_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(raw, f, ensure_ascii=False, indent=2)
            os.replace(tmp, CONFIG_FILE)
            if isinstance(self.cfg, dict):
                self.cfg.setdefault("device", {})["widget_only"] = on     # spaeteres "Speichern" ueberschreibt es nicht
            self.status.configure(text="Nur Desktop-Widget: " + ("an – die Uhr wird nicht mehr angesteuert" if on
                                                                  else "aus – die Uhr wird wieder angesteuert"),
                                  text_color=GREEN)
        except Exception as e:
            self.status.configure(text=f"Speichern fehlgeschlagen: {e}", text_color=RED)

    def widget_cmd(self, cmd):
        try:
            os.makedirs(os.path.join(APP_DIR, "cache"), exist_ok=True)
            with open(os.path.join(APP_DIR, "cache", "widget_cmd.json"), "w", encoding="utf-8") as f:
                json.dump({"cmd": cmd, "pid": 0, "ts": time.time()}, f)
            if cmd == "quit":
                self.status.configure(text="Widget wird beendet …", text_color=ORANGE)
        except Exception as e:
            self.status.configure(text=f"Widget: {e}", text_color=RED)

    def widget_launch(self):
        flags = 0x08000000 if os.name == "nt" else 0
        cmd = [sys.executable, "--widget"] if _FROZEN else [pythonw_path(), os.path.join(APP_DIR, "SmartClock_Widget.pyw")]
        try:
            subprocess.Popen(cmd, cwd=APP_DIR, creationflags=flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.status.configure(text="Widget wird gestartet …", text_color=GOLD)
        except Exception as e:
            self.status.configure(text=f"Widget-Start fehlgeschlagen: {e}", text_color=RED)

    def widget_refresh_state(self):
        try:
            with open(os.path.join(APP_DIR, "cache", "widget_alive.json"), "r", encoding="utf-8") as f:
                age = time.time() - json.load(f).get("ts", 0)
            txt, col = ("● läuft", GREEN) if age < 120 else ("○ läuft nicht (seit %d min kein Lebenszeichen)" % (age // 60), MUTED)
        except Exception:
            txt, col = "○ läuft nicht", MUTED
        try:
            self.widget_state_label.configure(text=txt, text_color=col)
            self.after(5000, self.widget_refresh_state)
        except Exception:
            pass

    # ------------------------------------------------ Selbsttest
    def run_selftest(self):
        self.test_box.delete("1.0", "end")
        self.test_box.insert("end", "Prüfe … (dauert bis zu 15 Sekunden)\n")
        self._bg(self._selftest_work, self._selftest_done)

    def _selftest_work(self):
        import importlib.util
        import socket
        res = []

        def spec(m):
            try:
                return importlib.util.find_spec(m) is not None
            except Exception:
                return False

        def age_of(path):
            with open(path, "r", encoding="utf-8") as f:
                return time.time() - float(json.load(f).get("ts", 0))
        try:
            cfg = load_config_raw()
        except Exception:
            cfg = {}
        ip = (cfg.get("device") or {}).get("clock_ip") or "?"
        if (cfg.get("device") or {}).get("widget_only"):
            res.append((True, "Uhr", "nicht benutzt – Modus „Nur Desktop-Widget“"))
        else:
            try:
                with socket.create_connection((ip, 80), timeout=2):
                    res.append((True, "Uhr", f"erreichbar unter {ip}"))
            except Exception:
                res.append((False, "Uhr", f"keine Antwort unter {ip} – WLAN/Strom prüfen, sonst Uhr-Suche in „Gerät & Energie“"))
        try:
            a = age_of(HEARTBEAT_FILE)
            res.append((a < 120, "Hauptskript", "läuft" if a < 120 else f"kein Lebenszeichen seit {int(a // 60)} min – „Neu starten“"))
        except Exception:
            res.append((False, "Hauptskript", "kein Lebenszeichen – „Neu starten“"))
        try:
            a = age_of(os.path.join(APP_DIR, "cache", "widget_alive.json"))
            res.append((a < 120, "Desktop-Widget", "läuft" if a < 120 else "läuft nicht – Seite „Desktop-Widget“ → Starten"))
        except Exception:
            res.append((None, "Desktop-Widget", "läuft nicht (oder alte Fassung) – Seite „Desktop-Widget“ → Starten"))
        try:
            import requests
            requests.get("https://api.open-meteo.com/v1/forecast", params={"latitude": 51.3, "longitude": 9.4,
                         "current": "temperature_2m"}, timeout=6).raise_for_status()
            res.append((True, "Internet / Wetterdienst", "erreichbar"))
        except Exception as e:
            res.append((False, "Internet / Wetterdienst", f"nicht erreichbar ({e.__class__.__name__})"))
        res.append((spec("winrt.windows.media.control"), "Musik-Erkennung", "Paket da" if spec("winrt.windows.media.control")
                    else "Paket fehlt – install_winrt_media_deps.bat ausführen"))
        try:
            import mic_overlay
            devs = mic_overlay.list_capture_devices()
            names = ", ".join(mic_overlay._short_dev(d["name"]) + (" (stumm)" if d["muted"] else "") for d in devs) or "keins eingesteckt"
            res.append((True, "Mikrofon", names))
        except Exception as e:
            res.append((False, "Mikrofon", f"Abfrage fehlgeschlagen ({e})"))
        geo = spec("winrt.windows.devices.geolocation")
        loc = ""
        try:
            with open(os.path.join(APP_DIR, "cache", "location.json"), "r", encoding="utf-8") as f:
                j = json.load(f)
            loc = f", zuletzt ±{int(j.get('accuracy') or 0)} m"
        except Exception:
            pass
        res.append((geo or None, "Ortung", ("Paket da" + loc) if geo else
                    "Paket fehlt – install_winrt_media_deps.bat ausführen, Windows-Standort für Desktop-Apps erlauben"))
        res.append((spec("sgp4") or None, "ISS-Überflüge", "Paket da" if spec("sgp4") else "Paket sgp4 fehlt – install_winrt_media_deps.bat"))
        today = datetime.now().strftime("%Y-%m-%d")
        crashes = errors = 0
        try:
            cur = ""
            with open(os.path.join(APP_DIR, "smartclock_crash.log"), "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if line.startswith("=== Start "):
                        cur = line[10:20]
                    elif "fatal exception" in line and cur == today:
                        crashes += 1
        except Exception:
            pass
        try:
            with open(LOG_FILE, "r", encoding="utf-8", errors="ignore") as f:
                errors = sum(1 for line in f if line.startswith("[" + today) and "main error" in line)
        except Exception:
            pass
        res.append((crashes == 0 and errors < 5, "Abstürze heute", f"{crashes} Absturz/Abstürze, {errors} Fehler in der Hauptschleife"))
        return res

    def _selftest_done(self, res):
        self.test_box.delete("1.0", "end")
        if isinstance(res, Exception):
            self.test_box.insert("end", f"Selbsttest abgebrochen: {res}")
            return
        for ok, title, detail in res:
            mark = "✓" if ok else ("✗" if ok is False else "•")
            self.test_box.insert("end", f"{mark}  {title:<24} {detail}\n")
        bad = sum(1 for r in res if r[0] is False)
        self.test_box.insert("end", "\nAlles in Ordnung." if not bad else f"\n{bad} Punkt(e) brauchen Aufmerksamkeit.")

    def _bg(self, work, done):
        def run():
            try:
                res = work()
            except Exception as e:
                res = e
            self.after(0, lambda: done(res))
        threading.Thread(target=run, daemon=True).start()

    def test_clock(self):
        ip = self._field_value("device", "clock_ip")
        self.conn_label.configure(text=f"Prüfe {ip} …", text_color=MUTED)

        def done(res):
            if isinstance(res, dict):
                self.conn_label.configure(text=f"✓ {res.get('m', 'Uhr')} · Firmware {res.get('v', '?')} unter {ip}", text_color=GREEN)
            else:
                self.conn_label.configure(text=f"✗ Keine Uhr unter {ip} erreichbar", text_color=RED)
        self._bg(lambda: sc.identify_clock(ip, timeout=3) if sc else None, done)

    def search_clock(self):
        self.conn_label.configure(text="Suche im Netzwerk … (bis ca. 20 s)", text_color=MUTED)

        def done(ip):
            if isinstance(ip, str):
                for f in self.fields:
                    if f.section == "device" and f.key == "clock_ip":
                        f.var.set(ip)
                self.conn_label.configure(text=f"✓ Uhr gefunden: {ip} – bitte speichern", text_color=GREEN)
            else:
                self.conn_label.configure(text="✗ Keine Uhr im Netz gefunden", text_color=RED)
        self._bg(lambda: sc.discover_clock(self._field_value("device", "clock_ip"), log=lambda m: None) if sc else None, done)

    def clock_cmd(self, query):
        ip = self._field_value("device", "clock_ip")

        def work():
            import requests
            requests.get(f"http://{ip}/set?{query}", timeout=5)
            return True

        def done(res):
            ok = res is True
            self.status.configure(text=f"{'✓' if ok else '✗'} Uhr: set?{query}", text_color=GREEN if ok else RED)
        self._bg(work, done)

    def fill_sessions(self):
        try:
            with open(SESSIONS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)[-10:]
        except Exception:
            data = []
        self.sessions_box.configure(state="normal")
        self.sessions_box.delete("1.0", "end")
        if not data:
            self.sessions_box.insert("1.0", "Noch keine Sessions gespeichert.")
        for s in reversed(data):
            mins = int(s.get("duration_s", 0)) // 60
            temp = f"{s['gpu_temp_max']:.0f}°C" if s.get("gpu_temp_max") is not None else "–"
            self.sessions_box.insert("end", f"{s.get('start', ''):16}  {mins // 60}:{mins % 60:02d} h  GPU max {temp:>6}  {s.get('game', '')}\n")
        self.sessions_box.configure(state="disabled")

    # ------------------------------------------------ Dashboard
    def refresh_dashboard(self, loop=True):
        def work():
            info = {}
            ip = self._value("device", "clock_ip")
            info["ip"] = ip
            info["clock"] = sc.identify_clock(ip, timeout=2) if sc else None
            try:
                with open(HEARTBEAT_FILE, "r", encoding="utf-8") as f:
                    hb = json.load(f)
                info["hb_age"] = time.time() - float(hb.get("ts", 0))
                info["hb_state"] = hb.get("state", "")
            except Exception:
                info["hb_age"] = None
            try:
                with open(LOG_FILE, "r", encoding="utf-8", errors="ignore") as f:
                    f.seek(max(0, os.path.getsize(LOG_FILE) - 6000))
                    info["log"] = "".join(f.readlines()[-22:])
            except Exception:
                info["log"] = "(kein Log)"
            info["session"] = last_session()
            return info

        def done(info):
            try:
                show(info)
            except Exception:
                pass  # Fenster wurde inzwischen neu aufgebaut

        def show(info):
            if isinstance(info, Exception):
                return
            big, small = self.tiles["clock"]
            if info["clock"]:
                big.configure(text="● Online", text_color=GREEN)
                small.configure(text=f"{info['ip']}\n{info['clock'].get('v', '')}")
            else:
                big.configure(text="● Nicht erreichbar", text_color=RED)
                small.configure(text=f"{info['ip']}\nIP prüfen unter „Gerät“")
            big, small = self.tiles["script"]
            age = info["hb_age"]
            state_names = {"rotation": "Rotation", "musik": "Musik", "gaming": "Gaming", "abwesend": "Abwesend", "start": "Start"}
            if age is None:
                big.configure(text="● Unbekannt", text_color=MUTED)
                small.configure(text="noch kein Lebenszeichen\n(ab dieser Version vorhanden)")
            elif age < 90:
                big.configure(text="● Läuft", text_color=GREEN)
                small.configure(text=f"Gerade: {state_names.get(info['hb_state'], info['hb_state'])}\nletztes Signal vor {int(age)} s")
            elif age < 600:
                big.configure(text="● Reagiert langsam", text_color=ORANGE)
                small.configure(text=f"letztes Signal vor {int(age // 60)} min")
            else:
                big.configure(text="● Gestoppt", text_color=RED)
                small.configure(text=f"letztes Signal vor {int(age // 60)} min")
            big, small = self.tiles["session"]
            s = info["session"]
            if s:
                mins = int(s.get("duration_s", 0)) // 60
                name = s.get("game", "")
                big.configure(text=name if len(name) <= 24 else name[:23] + "…", text_color=TEXT)
                temp = f" · GPU max {s['gpu_temp_max']:.0f} °C" if s.get("gpu_temp_max") is not None else ""
                small.configure(text=f"{s.get('start', '')}\n{mins // 60}:{mins % 60:02d} h{temp}")
            else:
                big.configure(text="–", text_color=MUTED)
                small.configure(text="noch keine Session")
            self.log_box.configure(state="normal")
            self.log_box.delete("1.0", "end")
            self.log_box.insert("1.0", info["log"])
            self.log_box.see("end")
            self.log_box.configure(state="disabled")

        self._bg(work, done)
        if loop:
            self.after(8000, self.refresh_dashboard)

    # ------------------------------------------------ Vorschau
    def schedule_preview(self, delay=350, force=False):
        if self._preview_job:
            self.after_cancel(self._preview_job)
        self._preview_job = self.after(delay, lambda: self.render_preview(force))

    def _preview_key(self):
        label = self.preview_var.get()
        return next((k for k, lab in PREVIEWS if lab == label), "weather_now")

    def build_preview_image(self, key, cfg, force=False):
        rt = sc.get_runtime(cfg)
        note = ""
        if key.startswith("mic"):
            try:
                weather = sc.fetch_weather(rt, force=force)
            except Exception:
                weather = sample_weather()
            return sc.build_weather_now_image(rt, weather), "Beispiel über „Wetter – Jetzt“ (Gerätename als Beispiel)"
        if key.startswith("weather"):
            try:
                weather = sc.fetch_weather(rt, force=force)
                note = "Echte Wetterdaten"
            except Exception:
                weather = sample_weather()
                note = "Beispieldaten (Wetter gerade nicht abrufbar)"
            if key == "weather_now":
                return sc.build_weather_now_image(rt, weather), note
            day = weather["today"] if key == "weather_today" else weather["tomorrow"]
            return sc.build_weather_day_image(rt, day, weather), note
        if key == "claude":
            text = sc.claude_comment_text(rt) if cfg.get("claude", {}).get("comment_enabled") else None
            data = sc._claude_load()
            if text:
                return sc.build_claude_image(rt, text, data.get("made"), data.get("source")), "Letzter echter Kommentar"
            return (sc.build_claude_image(rt, "Ab 14 Uhr wird's nass – Schirm einpacken und die Kapuze gleich mit.", "12:00"),
                    "Beispieltext – echte Kommentare erscheinen, sobald der Kommentar läuft")
        if key == "claude_usage":
            usage = sc.claude_usage.read_usage() if sc.claude_usage else None
            if usage:
                return sc.build_claude_usage_image(rt, usage), "Echte Werte aus Claude Code"
            now = time.time()
            sample = {"updated": now, "age": 0, "five_hour": {"pct": 42.0, "resets_at": now + 8040, "expired": False},
                      "seven_day": {"pct": 18.0, "resets_at": now + 3 * 86400, "expired": False}}
            return sc.build_claude_usage_image(rt, sample), "Beispielwerte – echte kommen nach der ersten Antwort in Claude Code"
        if key == "moon":
            return sc.build_moon_image(rt), "Mondphase heute (nur nachts in der Rotation)"
        if key == "pressure_alarm":
            st = sc.station_data(rt)
            if st and st.get("trend") == "fällt stark" and st.get("trend_d") is not None:
                return sc.build_pressure_alarm_image(rt, st), "Echte Stationswerte"
            return (sc.build_pressure_alarm_image(rt, {"trend_d": -3.4}),
                    "Beispiel – nur mit Wetterstation und stark fallendem Druck")
        if key == "rain_alarm":
            info = None
            try:
                info = sc.rain_alarm_info(rt, sc.fetch_weather(rt))
            except Exception:
                pass
            if info:
                return sc.build_rain_alarm_image(rt, info), "Echte Vorhersage – Regen kommt gleich"
            now = datetime.now().replace(second=0, microsecond=0)
            base = now.replace(minute=(now.minute // 15) * 15)
            slots = [{"time": base + timedelta(minutes=15 * (i + 1)), "mm": v}
                     for i, v in enumerate([0, 0.2, 0.6, 1.1, 0.5, 0.1, 0, 0, 0, 0.3, 0, 0])]
            sample = {"start": base + timedelta(minutes=15), "minutes": max(1, int((base + timedelta(minutes=15) - now).total_seconds() // 60)),
                      "mm_h": 0.8, "slots": slots}
            return sc.build_rain_alarm_image(rt, sample), "Beispiel – gerade kein Regen in Sicht"
        if key == "alert":
            try:
                alerts = sc.fetch_weather_alerts(rt, force=force)
            except Exception:
                alerts = []
            if alerts:
                return sc.build_alert_image(rt, alerts[0], 1, len(alerts)), f"Echte Warnung ({len(alerts)} aktiv)"
            return sc.build_alert_image(rt, sample_alert(), 1, 2), "Beispiel – aktuell keine Warnung ab der gewählten Stufe"
        if key == "pollen":
            try:
                pollen = sc.fetch_pollen(rt, force=force)
            except Exception:
                pollen = None
            which = "tomorrow" if datetime.now().hour >= int(cfg["weather"].get("tomorrow_from_hour", 17)) else "today"
            if pollen and any(v > 0 for v in pollen[which].values()):
                return sc.build_pollen_image(rt, pollen, which), "Echte DWD-Daten"
            return sc.build_pollen_image(rt, sample_pollen(), "today"), "Beispiel – aktuell keine Pollenbelastung"
        if key == "music":
            track = {"title": "Sun Is Shining (Radio Edit)", "artist": "Axwell Λ Ingrosso", "album": "More Than You Know",
                     "source": "Spotify.exe", "thumb_bytes": None, "position": 83, "duration": 214, "pos_at": time.time()}
            cover = None
            if cfg["music"].get("show_cover", True):
                cover = Image.new("RGB", (300, 300), (38, 38, 46))
                from PIL import ImageDraw
                d = ImageDraw.Draw(cover)
                d.ellipse((60, 60, 240, 240), outline=(212, 162, 76), width=10)
                d.ellipse((135, 135, 165, 165), fill=(212, 162, 76))
            original = sc._cover_from_track
            sc._cover_from_track = lambda _rt, _t: cover
            try:
                return sc.build_now_playing_image(rt, track), "Beispieltitel mit Platzhalter-Cover"
            finally:
                sc._cover_from_track = original
        game = sample_game()
        session = sc.GamingSession(game)
        session.start = time.time() - 5400
        gaming = cfg["gaming"]
        if key in ("gaming", "gaming_mic"):
            footer = "GPU 71°C" if gaming.get("show_gpu_temp", True) else ""
            img = sc.build_now_gaming_image(rt, game, session, None, footer)
            if key == "gaming_mic":
                sc.draw_mic_banner(img)
            return img, "Beispielspiel ohne Cover"
        if key == "gaming_stats":
            return sc.build_gaming_stats_image(rt, sample_stats()), "Beispielwerte"
        if key == "gaming_warn":
            lim = int(gaming.get("warn_gpu_temp_c", 85))
            warn = {"key": "gpu_temp", "title": f"GPU {lim + 2} °C", "sub": f"seit {gaming.get('warn_hold_seconds', 10)} s über {lim} °C"}
            return sc.build_gaming_warning_image(rt, game, warn), "Beispielwarnung mit deiner Schwelle"
        if key == "gaming_break":
            return sc.build_break_image(rt, game, session), ""
        if key == "deals":
            items = sc.deals_items(rt)
            if items:
                return sc.build_deal_image(rt, items[0], 1, len(items)), f"Echte Angebote ({len(items)} aktuell)"
            end = (datetime.now() + timedelta(days=5)).replace(hour=17, minute=0).isoformat()
            sample = {"key": "x", "store": "Epic Games", "kind": "free", "title": "Beispielspiel – Die Rückkehr",
                      "price": "24,99 €", "end": end}
            return sc.build_deal_image(rt, sample, 1, 3), "Beispiel – noch keine Angebote abgerufen"
        if key == "gaming_week":
            week = sc.gaming_week_stats(gaming)
            if week["total_s"] > 0:
                return sc.build_gaming_week_image(rt, week), "Deine aktuelle Woche"
            now_dt = datetime.now()
            monday = (now_dt - timedelta(days=now_dt.weekday())).replace(hour=20, minute=0, second=0, microsecond=0)
            sample = [{"game": n, "start": (monday + timedelta(days=d)).strftime("%Y-%m-%d %H:%M"), "duration_s": sec}
                      for n, d, sec in [(game["name"], 0, 7200), ("Counter-Strike 2", 1, 5400), (game["name"], 2, 9000)]]
            return sc.build_gaming_week_image(rt, sc.gaming_week_stats(gaming, sessions=sample)), "Beispiel – diese Woche noch keine Spielzeit"
        summary = last_session() or {"game": game["name"], "duration_s": 5400, "gpu_temp_max": 78,
                                     "gpu_load_avg": 88, "cpu_load_avg": 31, "fps_avg": None, "fps_low": None}
        return sc.build_session_summary_image(rt, summary), "Deine letzte Session" if last_session() else "Beispiel"

    def render_preview(self, force=False):
        self._preview_job = None
        if sc is None:
            return
        self.update_sun_label()
        try:
            cfg = self.collect()
        except Exception:
            return
        self._preview_token += 1
        token = self._preview_token
        key = self._preview_key()

        def work():
            img, note = self.build_preview_image(key, cfg, force)
            rt = sc.get_runtime(cfg)
            frames = None
            if key in ANIMATED_PREVIEWS and cfg.get("design", {}).get("animate_weather"):
                # gleiche Daten noch einmal mit Animationsphase rendern (Wetter kommt aus dem Cache)
                frames = sc.build_animated(rt, lambda: self.build_preview_image(key, cfg, False)[0])
                frames = [sc.apply_theme(rt, f) for f in frames]
            shown = sc.apply_theme(rt, img)
            if key.startswith("mic"):
                import mic_overlay
                st = {"active": key in ("mic_on", "mic_off"), "muted": key == "mic_off", "reason": "device",
                      "apps": ["RODE NT-USB"], "notice": None}
                if key.startswith("mic_notice"):
                    st["notice"] = {"open": key == "mic_notice_on", "device": "RODE NT-USB"}
                shown = mic_overlay.apply_overlay(shown, st, {"mic_overlay": cfg.get("mic_overlay", {})})
                if not cfg.get("mic_overlay", {}).get("enabled", True):
                    note = "Overlay ist ausgeschaltet"
            return img, shown, frames, note, int(cfg.get("design", {}).get("anim_frame_ms", 150))

        def done(res):
            if token != self._preview_token:
                return
            if isinstance(res, Exception):
                self.preview_note.configure(text=f"Vorschau-Fehler: {res}", text_color=RED)
                return
            raw, shown, frames, note, ms = res
            self._last_preview = raw
            self._last_shown = shown
            self._anim_token = token
            if frames:
                self._play_frames(token, [ctk.CTkImage(light_image=f, dark_image=f, size=(330, 330)) for f in frames], 0, ms)
                note += " · animiert"
            else:
                self._preview_ctk = ctk.CTkImage(light_image=shown, dark_image=shown, size=(330, 330))
                self.preview_label.configure(image=self._preview_ctk)
            self.preview_note.configure(text=note, text_color=MUTED)
        self._bg(work, done)

    def _play_frames(self, token, images, i, ms):
        if getattr(self, "_anim_token", None) != token or not self.winfo_exists():
            return
        self._preview_frames = images  # Referenzen halten
        self.preview_label.configure(image=images[i % len(images)])
        self.after(max(60, ms), lambda: self._play_frames(token, images, i + 1, ms))

    def send_preview(self):
        img = getattr(self, "_last_preview", None)
        if img is None or sc is None:
            return
        rt = sc.get_runtime(self.collect())
        self.status.configure(text="Sende an Uhr …", text_color=MUTED)

        def done(res):
            ok = res is True
            self.status.configure(text="✓ An Uhr gesendet (das Skript übernimmt beim nächsten Wechsel wieder)" if ok
                                  else f"✗ Senden fehlgeschlagen {'' if res is False else res}", text_color=GREEN if ok else RED)
        if self._preview_key().startswith("mic") and getattr(self, "_last_shown", None) is not None:
            import io
            buf = io.BytesIO()
            self._last_shown.convert("RGB").save(buf, format="JPEG", quality=92, subsampling=0)
            self._bg(lambda: bool(sc._upload_bytes(rt, buf.getvalue(), "preview.jpg", "image/jpeg")), done)
            return
        self._bg(lambda: bool(sc.upload_image(rt, img, "preview.jpg")), done)


if __name__ == "__main__":
    SmartClockStudio().mainloop()
