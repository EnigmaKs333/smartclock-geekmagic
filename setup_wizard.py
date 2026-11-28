"""setup_wizard.py - Einrichtungs-Assistent fuer neue Nutzer (erster Start der installierten SmartClock).

Fuenf kurze Schritte: Willkommen -> Ort -> Uhr oder nur Widget -> Spiele (optional) -> Fertig.
Schreibt nur die betroffenen Werte in geekmagic_app_config.json (vorher Sicherung), alles andere bleibt.
Aufruf:  SmartClock.exe --setup   bzw.   python setup_wizard.py
Erneut starten jederzeit moeglich (Studio-App oder obiger Aufruf).
"""
import json
import os
import re
import shutil
import socket
import threading
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor

try:                                     # Sprache Deutsch/Englisch (Texte werden beim Anzeigen uebersetzt)
    import i18n
    i18n.install_tk(tk)
except Exception:
    i18n = None

try:
    from sc_paths import DATA_DIR
except Exception:
    DATA_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(DATA_DIR, "geekmagic_app_config.json")
BACKUP_DIR = os.path.join(DATA_DIR, "backups", "config")
UA = {"User-Agent": "SmartClock-Desktop/1.0 (Einrichtung)"}
VERSION = 1

BG, FIELD, FG, DIM, GOLD, GREEN, RED = "#0c0f16", "#151b27", "#e8e8ee", "#8a90a0", "#c9a45c", "#6cc07a", "#e07060"


# ------------------------------------------------------------------ Config
def load_raw():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_settings(values):
    """values: {'weather': {...}, 'device': {...}, 'deals': {...}} -> nur diese Schluessel setzen."""
    raw = load_raw()
    if os.path.exists(CONFIG_FILE):
        try:
            os.makedirs(BACKUP_DIR, exist_ok=True)
            shutil.copy2(CONFIG_FILE, os.path.join(BACKUP_DIR, "geekmagic_app_config.json.bak_%s_einrichtung"
                                                   % time.strftime("%Y%m%d_%H%M%S")))
        except Exception:
            pass
    for sec, vals in values.items():
        raw.setdefault(sec, {}).update(vals)
    raw.setdefault("setup", {}).update({"assistent": VERSION, "done_at": time.strftime("%Y-%m-%d %H:%M")})
    os.makedirs(os.path.dirname(CONFIG_FILE) or ".", exist_ok=True)
    tmp = CONFIG_FILE + ".tmp_einrichtung"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_FILE)


def needs_setup():
    """True, wenn der Assistent noch nie gelaufen ist UND keine fertige Config da ist (z. B. aus einem alten Skript-Ordner importiert)."""
    raw = load_raw()
    if (raw.get("setup") or {}).get("assistent"):
        return False
    w = raw.get("weather") or {}
    return not (w.get("latitude") and w.get("location_label") and "ermittelt" not in str(w.get("location_label")))


# ------------------------------------------------------------------ Dienste (laufen im Hintergrund-Thread)
def geocode(name):
    import requests
    r = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                     params={"name": name, "count": 8, "language": "de", "format": "json"}, headers=UA, timeout=10)
    out = []
    for x in (r.json() or {}).get("results") or []:
        label = ", ".join(p for p in (x.get("name"), x.get("admin1"), x.get("country")) if p)
        out.append({"label": label, "name": x.get("name"), "lat": x.get("latitude"), "lon": x.get("longitude")})
    return out


def auto_location():
    import locate
    loc = locate.query_isolated()
    name = locate.place_name(loc["lat"], loc["lon"]) or "Mein Ort"
    return {"label": name, "name": name, "lat": loc["lat"], "lon": loc["lon"], "acc": loc.get("accuracy")}


def _own_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except Exception:
        return None


def identify_clock(ip, timeout=1.5):
    import requests
    try:  # eigene Stream-Firmware
        r = requests.get("http://%s/status" % ip, timeout=timeout)
        fw = str(r.json().get("firmware", "")) if r.ok else ""
        if fw.startswith("smartclock-stream"):
            return True, fw
    except Exception:
        pass
    try:
        r = requests.get("http://%s/v.json" % ip, timeout=timeout)
        txt = json.dumps(r.json()).lower() if r.ok else ""
        if "smalltv" in txt or "geekmagic" in txt or "ultra" in txt:
            return True, txt
    except Exception:
        pass
    try:  # Firmware "SmartClock Control" 2.x: kein /v.json
        ver = requests.get("http://%s/version.json" % ip, timeout=timeout).json()
        app = requests.get("http://%s/app.json" % ip, timeout=timeout).json()
        if isinstance(ver, dict) and "version" in ver and isinstance(app, dict) and "brt" in app and "gmtOffset" in app:
            return True, "smartclock control %s" % ver["version"]
    except Exception:
        pass
    return False, ""


def find_clock():
    own = _own_ip()
    if not own:
        return None
    prefix = own.rsplit(".", 1)[0]

    def probe(ip):
        try:
            with socket.create_connection((ip, 80), timeout=0.4):
                pass
        except OSError:
            return None
        return ip if identify_clock(ip)[0] else None
    with ThreadPoolExecutor(max_workers=48) as pool:
        for ip in pool.map(probe, ["%s.%d" % (prefix, i) for i in range(1, 255) if "%s.%d" % (prefix, i) != own]):
            if ip:
                return ip
    return None


def resolve_steam(text):
    """Steam-Profil-Link oder ID -> 64-Bit-ID ('' = automatisch). Fehler -> ValueError."""
    t = (text or "").strip()
    if not t:
        return ""
    m = re.search(r"(7656\d{13})", t)
    if m:
        return m.group(1)
    m = re.search(r"steamcommunity\.com/id/([^/?#]+)", t)
    name = m.group(1) if m else (t if re.fullmatch(r"[A-Za-z0-9_-]{2,32}", t) else None)
    if not name:
        raise ValueError("Das sieht nicht nach einem Steam-Profil aus.")
    import requests
    r = requests.get("https://steamcommunity.com/id/%s/?xml=1" % name, headers=UA, timeout=10)
    m = re.search(r"<steamID64>(\d{17})</steamID64>", r.text or "")
    if not m:
        raise ValueError("Profil „%s“ nicht gefunden." % name)
    return m.group(1)


# ------------------------------------------------------------------ Oberflaeche
class Assistent:
    STEPS = ["Willkommen", "Ort", "Uhr", "Firmware", "Spiele", "Fertig"]

    def __init__(self, root=None):
        self.root = root or tk.Tk()
        self.win = self.root if root is None else tk.Toplevel(root)
        self.win.title("SmartClock einrichten")
        self.win.configure(bg=BG)
        self.win.geometry("640x520")
        self.win.minsize(560, 480)
        raw = load_raw()
        w, dv, de = raw.get("weather") or {}, raw.get("device") or {}, raw.get("deals") or {}
        has_place = w.get("latitude") and "ermittelt" not in str(w.get("location_label", "ermittelt"))
        self.place = {"label": w.get("location_label"), "lat": w.get("latitude"), "lon": w.get("longitude")} if has_place else None
        self.auto_loc = tk.BooleanVar(value=bool(w.get("auto_location", True)))
        self.has_clock = tk.StringVar(value="nein" if dv.get("widget_only") else "ja")
        self.clock_ip = tk.StringVar(value=dv.get("clock_ip", ""))
        self.deals_on = tk.BooleanVar(value=bool(de.get("enabled", True)))
        self.steam = tk.StringVar(value=de.get("steam_id", ""))
        self.step = 0
        self.done = False
        self.head = tk.Frame(self.win, bg=BG)
        self.head.pack(fill="x", padx=20, pady=(16, 4))
        self.body = tk.Frame(self.win, bg=BG)
        self.body.pack(fill="both", expand=True, padx=20, pady=6)
        bar = tk.Frame(self.win, bg=BG)
        bar.pack(fill="x", padx=20, pady=(4, 16))
        self.msg = tk.Label(bar, text="", bg=BG, fg=DIM, font=("Segoe UI", 10))
        self.msg.pack(side="left")
        self.next_b = self._btn(bar, "Weiter ›", self.next, primary=True)
        self.next_b.pack(side="right")
        self.back_b = self._btn(bar, "‹ Zurück", self.back)
        self.back_b.pack(side="right", padx=8)
        self.win.protocol("WM_DELETE_WINDOW", self.cancel)
        self.show()

    # --- Bausteine
    def _btn(self, parent, text, cmd, primary=False):
        return tk.Button(parent, text=text, command=cmd, relief="flat", font=("Segoe UI", 11, "bold" if primary else "normal"),
                         bg=GOLD if primary else FIELD, fg="#1a1408" if primary else FG, activebackground="#b8924a",
                         padx=14, pady=6, cursor="hand2")

    def _title(self, text, sub):
        tk.Label(self.body, text=text, bg=BG, fg=GOLD, font=("Segoe UI", 17, "bold")).pack(anchor="w")
        tk.Label(self.body, text=sub, bg=BG, fg=DIM, font=("Segoe UI", 10), justify="left", wraplength=580).pack(anchor="w", pady=(2, 12))

    def _bg(self, fn, done):
        """fn im Hintergrund, done(ergebnis, fehler) danach im Tk-Thread."""
        box = {}

        def run():
            try:
                box["r"] = fn()
            except Exception as e:
                box["e"] = e
        th = threading.Thread(target=run, daemon=True)
        th.start()

        def poll():
            if th.is_alive():
                self.win.after(150, poll)
            else:
                done(box.get("r"), box.get("e"))
        poll()

    def say(self, text, col=DIM):
        self.msg.configure(text=text, fg=col)

    # --- Navigation
    def show(self):
        for w in list(self.head.winfo_children()) + list(self.body.winfo_children()):
            w.destroy()
        for i, n in enumerate(self.STEPS):
            tk.Label(self.head, text=("●" if i == self.step else "○") + " " + n, bg=BG,
                     fg=GOLD if i == self.step else (FG if i < self.step else DIM),
                     font=("Segoe UI", 10, "bold" if i == self.step else "normal")).pack(side="left", padx=(0, 14))
        self.say("")
        getattr(self, "page_" + self.STEPS[self.step].lower())()
        self.back_b.configure(state="normal" if self.step > 0 else "disabled")
        self.next_b.configure(text="Fertig ✓" if self.step == len(self.STEPS) - 1 else ("Los geht's ›" if self.step == 0 else "Weiter ›"))

    def next(self):
        check = getattr(self, "leave_" + self.STEPS[self.step].lower(), None)
        if check and not check():
            return
        if self.step == len(self.STEPS) - 1:
            self.finish()
            return
        self.step += 1
        self._skip(+1)
        self.show()

    def back(self):
        self.step = max(0, self.step - 1)
        self._skip(-1)
        self.show()

    def _skip(self, direction):
        """Schritt „Firmware“ nur mit Uhr."""
        if self.STEPS[self.step] == "Firmware" and self.has_clock.get() != "ja":
            self.step += direction

    def cancel(self):
        if not self.done:
            self.say("Abgebrochen – du kannst die Einrichtung jederzeit neu starten.")
        self.win.after(10, self.win.destroy)

    # --- Seiten
    def page_willkommen(self):
        self._title("Willkommen bei SmartClock", "In wenigen kurzen Schritten ist alles eingerichtet. Jede Angabe kannst "
                    "du später in der Studio-App ändern. Nichts davon verlässt deinen PC – außer den Abfragen an "
                    "Wetter- und Spiele-Dienste.")
        for line in ("☀  Wetter, Niederschlagsradar und Himmel für deinen Ort",
                     "🖥  Desktop-Widget mit Übersicht – mit oder ohne GeekMagic-Uhr",
                     "🎮  Gratisspiele und Angebote deiner Steam-Wunschliste",
                     "✦  Eigene Claude-Projekte und Aufgaben im Reiter „Claude“"):
            tk.Label(self.body, text=line, bg=BG, fg=FG, font=("Segoe UI", 11)).pack(anchor="w", pady=3)
        if i18n:
            row = tk.Frame(self.body, bg=BG)
            row.pack(anchor="w", pady=(18, 0))
            tk.Label(row, text="Sprache", bg=BG, fg=DIM, font=("Segoe UI", 10)).pack(side="left", padx=(0, 10))
            for code, label in i18n.LANGUAGES:
                tk.Button(row, text=label, relief="flat", cursor="hand2", font=("Segoe UI", 10, "bold" if i18n.LANG == code else "normal"),
                          bg=GOLD if i18n.LANG == code else FIELD, fg="#1a1408" if i18n.LANG == code else FG, padx=10, pady=3,
                          command=lambda c=code: self.set_lang(c)).pack(side="left", padx=(0, 6))

    def set_lang(self, code):
        try:
            i18n.set_lang(code)
        except Exception:
            i18n.LANG = code
        self.win.title("SmartClock einrichten")
        self.back_b.configure(text="‹ Zurück")
        self.show()

    def page_ort(self):
        self._title("Wo bist du?", "Für Wetter, Sonnenzeiten, Radar und Himmel. Am genauesten ist die automatische "
                    "Ortung (Windows-Standortdienst muss erlaubt sein).")
        self.place_l = tk.Label(self.body, text="", bg=BG, fg=FG, font=("Segoe UI", 12, "bold"))
        self.place_l.pack(anchor="w", pady=(0, 8))
        self._show_place()
        row = tk.Frame(self.body, bg=BG)
        row.pack(fill="x", pady=4)
        self._btn(row, "📍 Automatisch ermitteln", self.do_auto).pack(side="left")
        row2 = tk.Frame(self.body, bg=BG)
        row2.pack(fill="x", pady=(12, 4))
        self.q = tk.StringVar()
        e = tk.Entry(row2, textvariable=self.q, bg=FIELD, fg=FG, insertbackground=FG, relief="flat", font=("Segoe UI", 11), width=30)
        e.pack(side="left", ipady=4)
        e.bind("<Return>", lambda ev: self.do_search())
        self._btn(row2, "Ort suchen", self.do_search).pack(side="left", padx=8)
        self.res = tk.Listbox(self.body, bg=FIELD, fg=FG, selectbackground="#3a3020", selectforeground=GOLD, relief="flat", height=5,
                              font=("Segoe UI", 10), activestyle="none")
        self.res.pack(fill="x", pady=6)
        self.res.bind("<<ListboxSelect>>", self.pick)
        self.results = []
        tk.Checkbutton(self.body, text="Ort später automatisch aktualisieren (z. B. bei Umzug oder Laptop)",
                       variable=self.auto_loc, bg=BG, fg=FG, selectcolor=FIELD, activebackground=BG,
                       activeforeground=FG, font=("Segoe UI", 10)).pack(anchor="w", pady=(6, 0))

    def _show_place(self):
        p = self.place
        self.place_l.configure(text=("✓ %s  (%.3f, %.3f)" % (p["label"], float(p["lat"]), float(p["lon"]))) if p
                               else "Noch kein Ort gewählt", fg=GREEN if p else DIM)

    def do_auto(self):
        self.say("Ortung läuft … (bis zu 40 s)")

        def done(r, e):
            if e or not r:
                self.say("Automatische Ortung ging nicht (%s) – bitte Ort suchen." % (e or "kein Ergebnis"), RED)
                return
            self.place = r
            self._show_place()
            self.say("Gefunden.", GREEN)
        self._bg(auto_location, done)

    def do_search(self):
        q = self.q.get().strip()
        if len(q) < 2:
            return
        self.say("Suche …")

        def done(r, e):
            self.results = r or []
            self.res.delete(0, "end")
            for x in self.results:
                self.res.insert("end", x["label"])
            self.say(("Fehler: %s" % e) if e else ("%d Treffer – bitte anklicken" % len(self.results) if self.results
                                                  else "Nichts gefunden"), RED if e else DIM)
        self._bg(lambda: geocode(q), done)

    def pick(self, _e=None):
        sel = self.res.curselection()
        if sel:
            self.place = dict(self.results[sel[0]], label=self.results[sel[0]]["name"])
            self._show_place()

    def leave_ort(self):
        if not self.place:
            self.say("Bitte einen Ort wählen oder automatisch ermitteln.", RED)
            return False
        return True

    def page_uhr(self):
        self._title("Hast du eine GeekMagic-Uhr?", "SmartClock kann eine kleine SmallTV-Uhr im WLAN ansteuern. Ohne Uhr "
                    "läuft nur das Desktop-Widget – das ist völlig in Ordnung.")
        for val, text in (("ja", "Ja, ich habe eine SmallTV-Uhr"), ("nein", "Nein – nur das Desktop-Widget")):
            tk.Radiobutton(self.body, text=text, value=val, variable=self.has_clock, command=self.show, bg=BG, fg=FG,
                           selectcolor=FIELD, activebackground=BG, activeforeground=FG,
                           font=("Segoe UI", 11)).pack(anchor="w", pady=2)
        if self.has_clock.get() != "ja":
            return
        row = tk.Frame(self.body, bg=BG)
        row.pack(fill="x", pady=(14, 4))
        tk.Label(row, text="IP-Adresse:", bg=BG, fg=DIM, font=("Segoe UI", 10)).pack(side="left")
        tk.Entry(row, textvariable=self.clock_ip, bg=FIELD, fg=FG, insertbackground=FG, relief="flat",
                 font=("Segoe UI", 11), width=18).pack(side="left", padx=8, ipady=4)
        self._btn(row, "🔎 Im Netz suchen", self.do_find).pack(side="left")
        self._btn(row, "Testen", self.do_test).pack(side="left", padx=8)
        tk.Label(self.body, text="Tipp: Die Uhr muss eingeschaltet und im selben WLAN sein. Die Suche dauert ca. 10 s.",
                 bg=BG, fg=DIM, font=("Segoe UI", 9)).pack(anchor="w", pady=6)

    def do_find(self):
        self.say("Suche im Netz …")

        def done(r, e):
            if r:
                self.clock_ip.set(r)
                self.say("Uhr gefunden: %s" % r, GREEN)
            else:
                self.say("Keine Uhr gefunden – eingeschaltet und im selben WLAN?", RED)
        self._bg(find_clock, done)

    def do_test(self):
        ip = self.clock_ip.get().strip()
        self.say("Teste %s …" % ip)
        self._bg(lambda: identify_clock(ip),
                 lambda r, e: self.say(("✓ Uhr antwortet" + (" (Stream-Firmware)" if r and "stream" in r[1] else ""))
                                       if r and r[0] else "Unter %s antwortet keine Uhr" % ip, GREEN if r and r[0] else RED))

    def leave_uhr(self):
        if self.has_clock.get() == "ja" and not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", self.clock_ip.get().strip()):
            self.say("Bitte IP-Adresse eintragen oder suchen lassen (oder „nur Widget“ wählen).", RED)
            return False
        return True

    # --- Firmware (optional): erkennen, Unterschied erklaeren, Anleitung zeigen - flashen macht der Nutzer selbst
    FW_GUIDES = (("Firmware", "smartclock_stream", "ANLEITUNG.md"), ("firmware", "smartclock-stream", "README.md"))

    def page_firmware(self):
        self._title("Firmware der Uhr (optional)", "SmartClock läuft mit der Firmware, die schon auf deiner Uhr ist. "
                    "Wer mag, kann später auf die SmartClock-Stream-Firmware umsteigen – nötig ist das nicht.")
        self.fw_l = tk.Label(self.body, text="Erkenne Firmware …", bg=BG, fg=DIM, font=("Segoe UI", 11, "bold"),
                             justify="left", wraplength=580)
        self.fw_l.pack(anchor="w", pady=(0, 10))
        for head, lines in (("Bisherige Firmware", ("Bleibt, wie sie ist – Bilder werden auf die Uhr geladen.",
                                                    "Eigene Uhr-Ansichten der Uhr auch ohne PC.")),
                            ("Stream-Firmware", ("Verbindet sich nach WLAN-Ausfällen von selbst wieder.",
                                                 "Live-Werte im Sekundentakt (z. B. FPS), Wetter auch ohne PC.",
                                                 "Einrichtung per QR-Code, Einstellungsseite auf Deutsch oder Englisch."))):
            tk.Label(self.body, text=head, bg=BG, fg=GOLD, font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(6, 0))
            for ln in lines:
                tk.Label(self.body, text="•  " + ln, bg=BG, fg=FG, font=("Segoe UI", 10)).pack(anchor="w")
        tk.Label(self.body, text="Flashen auf eigene Verantwortung: Startet die Uhr danach nicht mehr, hilft nur ein "
                 "USB-Seriell-Adapter. Nach dem Umstieg erkennt SmartClock die neue Firmware von selbst – hier musst du "
                 "nichts umstellen.", bg=BG, fg=DIM, font=("Segoe UI", 9), justify="left", wraplength=580).pack(anchor="w", pady=(10, 6))
        row = tk.Frame(self.body, bg=BG)
        row.pack(anchor="w")
        self._btn(row, "Anleitung öffnen", self.fw_guide).pack(side="left")
        self._btn(row, "Weboberfläche der Uhr", self.fw_web).pack(side="left", padx=8)
        ip = self.clock_ip.get().strip()

        def done(r, e):
            if not getattr(self, "fw_l", None) or not self.fw_l.winfo_exists():
                return
            ok, txt = r if r else (False, "")
            if not ok:
                self.fw_l.configure(text="Die Uhr antwortet gerade nicht – den Schritt kannst du einfach überspringen.", fg=DIM)
            elif "stream" in txt:
                self.fw_l.configure(text="✓ Auf deiner Uhr läuft schon die Stream-Firmware – nichts zu tun.", fg=GREEN)
            else:
                self.fw_l.configure(text="Erkannt: bisherige Firmware. Alles funktioniert so – der Umstieg ist freiwillig.", fg=FG)
        self._bg(lambda: identify_clock(ip), done)

    def fw_guide(self):
        base = os.path.dirname(os.path.abspath(__file__))
        for root in (DATA_DIR, base):
            for parts in self.FW_GUIDES:
                p = os.path.join(root, *parts)
                if os.path.exists(p):
                    os.startfile(p)  # type: ignore[attr-defined]
                    return
        self.say("Die Anleitung liegt im Projekt unter firmware/smartclock-stream/README.md.", DIM)

    def fw_web(self):
        import webbrowser
        webbrowser.open("http://%s/" % self.clock_ip.get().strip())

    def page_spiele(self):
        self._title("Spiele-Angebote (optional)", "Zeigt Gratisspiele (Epic, Steam) und Rabatte deiner Steam-Wunschliste. "
                    "Die Wunschliste muss in Steam auf „öffentlich“ stehen.")
        tk.Checkbutton(self.body, text="Spiele-Angebote anzeigen", variable=self.deals_on, bg=BG, fg=FG, selectcolor=FIELD,
                       activebackground=BG, activeforeground=FG, font=("Segoe UI", 11)).pack(anchor="w")
        tk.Label(self.body, text="Steam-Profil (Link oder ID) – leer lassen = automatisch aus dem installierten Steam:",
                 bg=BG, fg=DIM, font=("Segoe UI", 10)).pack(anchor="w", pady=(14, 4))
        tk.Entry(self.body, textvariable=self.steam, bg=FIELD, fg=FG, insertbackground=FG, relief="flat",
                 font=("Segoe UI", 11), width=52).pack(anchor="w", ipady=4)
        tk.Label(self.body, text="z. B. https://steamcommunity.com/id/deinname/", bg=BG, fg=DIM,
                 font=("Segoe UI", 9)).pack(anchor="w", pady=4)

    def leave_spiele(self):
        txt = self.steam.get().strip()
        if not txt or re.fullmatch(r"7656\d{13}", txt):
            return True
        self.say("Prüfe Steam-Profil …")

        def done(r, e):
            if e:
                self.say(str(e), RED)
                return
            self.steam.set(r)
            self.step += 1
            self.show()
        self._bg(lambda: resolve_steam(txt), done)
        return False

    def page_fertig(self):
        self._title("Alles bereit", "Das wird gespeichert – mit „Fertig“ geht's los:")
        p = self.place or {}
        rows = [("Ort", "%s%s" % (p.get("label", "–"), " (aktualisiert sich automatisch)" if self.auto_loc.get() else "")),
                ("Uhr", ("SmallTV unter " + self.clock_ip.get().strip()) if self.has_clock.get() == "ja" else "keine – nur Desktop-Widget"),
                ("Spiele", ("an" + (" · Steam " + self.steam.get() if self.steam.get() else " · Steam automatisch"))
                 if self.deals_on.get() else "aus")]
        for k, v in rows:
            fr = tk.Frame(self.body, bg=BG)
            fr.pack(fill="x", pady=3)
            tk.Label(fr, text=k, bg=BG, fg=DIM, font=("Segoe UI", 11), width=8, anchor="w").pack(side="left")
            tk.Label(fr, text=v, bg=BG, fg=FG, font=("Segoe UI", 11, "bold"), anchor="w").pack(side="left")
        tk.Label(self.body, text="Claude-Projekte richtest du später im Widget im Reiter „Claude“ ein.",
                 bg=BG, fg=DIM, font=("Segoe UI", 10)).pack(anchor="w", pady=(16, 0))

    def finish(self):
        p = self.place
        clock = self.has_clock.get() == "ja"
        vals = {"weather": {"location_label": p["label"], "latitude": round(float(p["lat"]), 4),
                            "longitude": round(float(p["lon"]), 4), "auto_location": bool(self.auto_loc.get())},
                "device": {"widget_only": not clock},
                "deals": {"enabled": bool(self.deals_on.get()), "steam_id": self.steam.get().strip()}}
        if clock:
            vals["device"]["clock_ip"] = self.clock_ip.get().strip()
        try:
            save_settings(vals)
        except Exception as e:
            self.say("Speichern fehlgeschlagen: %s" % e, RED)
            return
        self.done = True
        self.win.after(10, self.win.destroy)


def run():
    a = Assistent()
    a.root.mainloop()
    return a.done


if __name__ == "__main__":
    run()
