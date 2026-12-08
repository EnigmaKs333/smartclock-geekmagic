"""i18n.py - Sprachen fuer SmartClock (Deutsch = Original, Englisch = Uebersetzung).

Die Programme bleiben auf Deutsch geschrieben. tr(text) uebersetzt einen fertigen Anzeigetext ins Englische, wenn
"ui.language" in geekmagic_app_config.json auf "en" steht. Genutzt von Widget und Einrichtungs-Assistent.
Neue Texte: unten in EN eintragen (exakter Text) oder als Muster in PATTERNS (mit Zahlen).
"""
import json
import os
import re

try:
    from sc_paths import DATA_DIR
except Exception:
    DATA_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(DATA_DIR, "geekmagic_app_config.json")
LANGUAGES = [("de", "Deutsch"), ("en", "English")]
LANG = "de"


def load_lang():
    global LANG
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            LANG = ((json.load(f).get("ui") or {}).get("language") or "de").lower()
    except Exception:
        LANG = "de"
    return LANG


def set_lang(code):
    """Sprache merken (ui.language) - andere Einstellungen bleiben unangetastet."""
    global LANG
    LANG = code if code in dict(LANGUAGES) else "de"
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        raw = {}
    raw.setdefault("ui", {})["language"] = LANG
    tmp = CONFIG_FILE + ".tmp_lang"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_FILE)
    return LANG


EN = {
    # Kopfzeile / Reiter
    "Übersicht": "Overview", "Wetter": "Weather", "Niederschlag": "Precipitation", "Regen": "Rain", "Schnee": "Snow",
    "Hagel": "Hail", "Glatteis": "Black ice", "Schneeregen": "Sleet", "Glatteisregen": "Freezing rain", "Radar": "Radar",
    "Himmel": "Sky", "Spiele": "Games", "Infos": "Info", "Cams": "Cams", "Claude": "Claude", "Start": "Start",
    "Übersicht …": "Overview …", "SmartClock – Übersicht": "SmartClock – Overview",
    "Mo": "Mon", "Di": "Tue", "Mi": "Wed", "Do": "Thu", "Fr": "Fri", "Sa": "Sat", "So": "Sun",
    "Montag": "Monday", "Dienstag": "Tuesday", "Mittwoch": "Wednesday", "Donnerstag": "Thursday", "Freitag": "Friday",
    "Samstag": "Saturday", "Sonntag": "Sunday",
    "Jan": "Jan", "Feb": "Feb", "Mär": "Mar", "Apr": "Apr", "Mai": "May", "Jun": "Jun", "Jul": "Jul", "Aug": "Aug",
    "Sep": "Sep", "Okt": "Oct", "Nov": "Nov", "Dez": "Dec",
    "Januar": "January", "Februar": "February", "März": "March", "April": "April", "Juni": "June", "Juli": "July",
    "August": "August", "September": "September", "Oktober": "October", "November": "November", "Dezember": "December",
    "steht": "stopped", "langsam": "slow", "jetzt": "now", "Heute": "Today", "Morgen": "Tomorrow", "heute": "today",
    "morgen": "tomorrow", "unbekannt": "unknown", "lädt …": "loading …", "Bild lädt …": "Image loading …",
    "wird gelesen …": "reading …", "SmartClock läuft nicht": "SmartClock is not running",
    # Wetter
    "Klar": "Clear", "Meist klar": "Mostly clear", "Teils bewölkt": "Partly cloudy", "Bewölkt": "Cloudy",
    "Bedeckt": "Overcast", "Nebel": "Fog", "Reifnebel": "Rime fog", "Nieselregen": "Drizzle", "Leichter Nieselregen": "Light drizzle",
    "Starker Nieselregen": "Heavy drizzle", "Leichter Regen": "Light rain", "Starker Regen": "Heavy rain",
    "Leichter Schneefall": "Light snow", "Schneefall": "Snowfall", "Starker Schneefall": "Heavy snow",
    "Schneegriesel": "Snow grains", "Regenschauer": "Rain showers", "Leichte Regenschauer": "Light showers",
    "Starke Regenschauer": "Heavy showers", "Schneeschauer": "Snow showers", "Gewitter": "Thunderstorm",
    "Gewitter mit Hagel": "Thunderstorm with hail", "Wetter": "Weather",
    "Wetter jetzt": "Weather now", "wartet auf SmartClock …": "waiting for SmartClock …",
    "MORGEN": "TOMORROW", "NÄCHSTE STUNDEN": "NEXT HOURS", "7 TAGE": "7 DAYS", "WIND": "WIND", "LUFT & UV": "AIR & UV",
    "SCHNEE": "SNOW", "GLÄTTE": "ICE", "WARNUNGEN & POLLEN": "WARNINGS & POLLEN", "WETTERSTATION": "WEATHER STATION", "Innen": "Indoor",
    "Außen": "Outdoor", "Außen · prüfen": "Outdoor · check", "Luftdruck": "Pressure", "Regen Woche": "Rain this week",
    "Wetterumschwung möglich – Wind und Regen werden wahrscheinlicher.":
        "Weather change likely – wind and rain becoming more likely.", "steigt": "rising", "fällt": "falling", "fällt stark": "falling fast", "stabil": "steady", "Station: an": "Station: on", "Station: aus": "Station: off", "keine Daten": "no data", "Max/Min löschen": "Clear max/min", "POLLENFLUG HEUTE": "POLLEN TODAY",
    "UNWETTER": "SEVERE WEATHER", "keine Warnungen": "no warnings", "Pollen: keine Belastung": "Pollen: none",
    "Luft": "Air", "Wolken": "Clouds", "Taupunkt": "Dew point", "Boden": "Ground", "Ozon": "Ozone",
    "Feinstaub PM10": "Particulates PM10", "Feinstaub PM2,5": "Particulates PM2.5", "Stickstoffdioxid": "Nitrogen dioxide",
    "Saharastaub": "Saharan dust", "Neuschnee 24 h": "New snow 24 h", "Schneehöhe": "Snow depth",
    "Schneefallgrenze": "Snow line", "kein Schnee in Sicht": "no snow in sight", "Internet": "Internet", "PC": "PC",
    "Radar: Deutscher Wetterdienst": "Radar: German Weather Service (DWD)", "Wahrscheinlichkeit, Linie = 40 %": "Probability, line = 40 %",
    "Trocken": "Dry", "Mitte = vor dir": "Centre = in front", "Ränder = hinter dir": "Edges = behind",
    "dunkler Himmel nötig": "dark sky needed", "dunkler Himmel": "dark sky", "Mondlicht stört": "moonlight interferes", "bleibt trocken": "stays dry", "Mitte = vor dir · Ränder = hinter dir": "Centre = in front · edges = behind",
    # Himmel
    "HEUTE NACHT": "TONIGHT", "FOTO-ZEITEN": "PHOTO TIMES", "HIMMEL VOR DIR": "SKY IN FRONT OF YOU",
    "HIMMEL HEUTE": "SKY TODAY", "HIMMELSEREIGNIS": "SKY EVENT", "NÄCHSTES EREIGNIS": "NEXT EVENT",
    "BESONDERES · 12 MONATE": "HIGHLIGHTS · 12 MONTHS", "ISS – NÄCHSTE ÜBERFLÜGE": "ISS – NEXT PASSES",
    "POLARLICHT · Kp nächste Tage": "AURORA · Kp next days", "SONNENSYSTEM": "SOLAR SYSTEM", "VOR DIR": "IN FRONT",
    "Vollmond": "Full moon", "Neumond": "New moon", "Zunehmender Mond": "Waxing moon", "Abnehmender Mond": "Waning moon",
    "Zunehmende Sichel": "Waxing crescent", "Abnehmende Sichel": "Waning crescent", "Erstes Viertel": "First quarter",
    "Letztes Viertel": "Last quarter", "Zunehmender Dreiviertelmond": "Waxing gibbous", "Abnehmender Dreiviertelmond": "Waning gibbous",
    "Goldene Stunde": "Golden hour", "Blaue Stunde": "Blue hour", "Sternsicht: gut": "Stargazing: good",
    "Sternsicht: mittel": "Stargazing: fair", "Sternsicht: schlecht": "Stargazing: poor",
    "Planeten nur nachts": "planets only at night", "Sonne": "Sun", "Mond": "Moon", "Merkur": "Mercury",
    "Venus": "Venus", "Mars": "Mars", "Jupiter": "Jupiter", "Saturn": "Saturn", "Uranus": "Uranus", "Neptun": "Neptune",
    "Geminiden": "Geminids", "Perseiden": "Perseids", "Quadrantiden": "Quadrantids", "Lyriden": "Lyrids",
    "Leoniden": "Leonids", "Draconiden": "Draconids", "Orioniden": "Orionids", "Eta-Aquariiden": "Eta Aquariids",
    "Delta-Aquariiden": "Delta Aquariids", "Ursiden": "Ursids", "Tauriden": "Taurids",
    "Geminiden-Maximum": "Geminids peak", "Perseiden-Maximum": "Perseids peak",
    "Frühlingsanfang": "Spring equinox", "Sommeranfang": "Summer solstice", "Herbstanfang": "Autumn equinox",
    "Winteranfang": "Winter solstice", "Sonnenfinsternis": "Solar eclipse", "Mondfinsternis": "Lunar eclipse",
    "Venus Morgenstern": "Venus morning star", "Venus Abendstern": "Venus evening star",
    "Staub des Asteroiden Phaethon": "Dust of asteroid Phaethon", "Strom des Jahres, oft helle, langsame…": "Shower of the year, often bright, slow…",
    "verglüht in der Luft - der stärkste": "burns up in the air - the strongest",
    "Blick: Norden ↻": "Facing: north ↻", "Blick: Osten ↻": "Facing: east ↻", "Blick: Süden ↻": "Facing: south ↻",
    "Blick: Westen ↻": "Facing: west ↻",
    # Spiele
    "SPIELE-ANGEBOTE": "GAME DEALS", "GRATIS & BALD GRATIS": "FREE & FREE SOON", "Gerade nichts gratis": "Nothing free right now",
    "gerade nichts gratis": "nothing free right now", "MEISTGESPIELT": "MOST PLAYED", "GAMING DIESE WOCHE": "GAMING THIS WEEK",
    "diese Woche noch nichts": "nothing this week yet", "Gesamt": "Total", "Spieltage": "Play days",
    "Längste Runde": "Longest session", "Verschiedene Spiele": "Different games", "gratis": "free", "bald gratis": "free soon",
    "Steam-Wunschliste öffnen ↗": "Open Steam wishlist ↗", "und keine Wunschliste im Angebot.": "and no wishlist deals.",
    "nichts mit genug Rabatt (Wunschliste muss öffentlich sein)": "nothing discounted enough (wishlist must be public)",
    # Infos
    "HEUTE": "TODAY", "HINWEISE": "NOTES", "KOMMENTAR": "COMMENT", "KOMMENTAR DES TAGES": "COMMENT OF THE DAY",
    "WUSSTEST DU?": "DID YOU KNOW?", "DIENSTE": "SERVICES", "LETZTE MELDUNGEN": "RECENT NOTIFICATIONS",
    "Gerade nichts Besonderes.": "Nothing special right now.", "noch keiner heute": "none yet today",
    "seit dem Start keine neuen": "none new since start", "vorhin": "earlier", "Musik": "Music", "Gaming": "Gaming",
    "Wochenende": "Weekend", "Wochenende!": "Weekend!", "Wochenende morgen": "Weekend tomorrow", "wie gestern": "same as yesterday",
    "Neujahr": "New Year's Day", "Karfreitag": "Good Friday", "Ostermontag": "Easter Monday", "Tag der Arbeit": "Labour Day",
    "Christi Himmelfahrt": "Ascension Day", "Pfingstmontag": "Whit Monday", "Tag der Deutschen Einheit": "German Unity Day",
    "1. Weihnachtstag": "Christmas Day", "2. Weihnachtstag": "Boxing Day",
    # Cams
    "LIVE-CAMS · HIMMEL & WELTRAUM · Klick öffnet die Quelle": "LIVE CAMS · SKY & SPACE · click opens the source",
    "▶ im Browser öffnen": "▶ open in browser", "▶ öffnen": "▶ open",
    "Sonne live · Sonnenflecken (SDO)": "Sun live · sunspots (SDO)", "Sonne im UV-Licht (SDO 193)": "Sun in UV light (SDO 193)",
    "Sonnenwind & Korona (SOHO C3)": "Solar wind & corona (SOHO C3)", "Polarlicht-Vorhersage (NOAA)": "Aurora forecast (NOAA)",
    "Zugspitze · Gipfel-Cam": "Zugspitze · summit cam", "Webcams in deiner Nähe (Karte)": "Webcams near you (map)",
    'Eigene Cams: widget_config.json → "webcams" (name, url, image)': 'Own cams: widget_config.json → "webcams" (name, url, image)',
    # Claude-Reiter
    "CLAUDE · PROJEKTE & AUFGABEN": "CLAUDE · PROJECTS & TASKS", "AUFGABEN": "TASKS", "⚙ Verwalten": "⚙ Manage",
    "+ Projekte / Gruppen": "+ Projects / groups", "Claude-Nutzung ansehen ↗": "View Claude usage ↗",
    "Gruppenname anklicken = ein-/ausklappen": "Click a group name = expand/collapse",
    "Noch keine Claude-Projekte eingerichtet": "No Claude projects set up yet",
    "Hier klicken → Projektadressen aus claude.ai einfügen und in Gruppen ordnen": "Click here → paste project addresses from claude.ai and sort them into groups",
    "Alles bleibt nur auf diesem PC (studio_links.json).": "Everything stays on this PC only (studio_links.json).",
    "Liste": "List", "Eigene": "Own", "Arbeit": "Work", "Medien": "Media", "Organisation": "Organisation", "Technik": "Tech",
    "Finanzen": "Finance", "Lifestyle": "Lifestyle", "Lernen": "Learning", "Kreativ": "Creative", "Haushalt": "Household",
    "Freizeit": "Leisure",
    "Claude-Projekte hinzufügen": "Add Claude projects", "Projekte hinzufügen / Gruppen": "Add projects / groups",
    "Claude-Projekte verwalten": "Manage Claude projects", "Gruppe für alle:": "Group for all:", "Übernehmen": "Apply",
    "Abbrechen": "Cancel", "Speichern": "Save", "Nichts ausgewählt.": "Nothing selected.", "+ Aufgabe": "+ Task",
    "Name": "Name", "Projekt": "Project", "löschen": "delete", "✓ Adresse": "✓ address", "ohne Adresse": "no address",
    "Gruppen": "Groups", "Projekte": "Projects", "Aufgaben": "Tasks",
    "Name ändern, Farbe anklicken, mit ▲▼ sortieren. Leere Gruppen verschwinden beim Speichern.":
        "Rename, click the colour, sort with ▲▼. Empty groups disappear when saving.",
    "Umbenennen, Gruppe wechseln oder löschen (Haken). Adressen bleiben beim Umbenennen erhalten.":
        "Rename, change group or delete (tick). Addresses are kept when renaming.",
    "Noch keine Projekte – über „+ Projekte / Gruppen“ hinzufügen.": "No projects yet – add them via “+ Projects / groups”.",
    "Noch keine Projektadresse erkannt (Form: https://claude.ai/project/…)": "No project address found yet (format: https://claude.ai/project/…)",
    # Menue
    "Ansicht": "View", "Leiste (PC, scharf)": "Bar (PC, sharp)", "Uhr (wie Small TV)": "Clock (like Small TV)",
    "Reiter anzeigen": "Show tabs", "Minimiert (nur Kopfzeile)": "Minimised (header only)",
    "Andocken": "Dock", "Oben links": "Top left", "Oben mittig": "Top centre", "Oben rechts": "Top right",
    "Links mittig": "Left centre", "Rechts mittig": "Right centre", "Unten links": "Bottom left",
    "Unten mittig": "Bottom centre", "Unten rechts": "Bottom right", "Größe": "Size", "Klein": "Small", "Normal": "Normal",
    "Groß": "Large", "Sehr groß": "Very large", "Hintergrund": "Background", "Deckend (100 %)": "Opaque (100 %)",
    "Fast durchsichtig (10 %)": "Almost transparent (10 %)", "Farbe / Skin": "Colour / skin", "Eigene Farbe …": "Custom colour …",
    "Eigene Akzentfarbe": "Custom accent colour", "Gold (Standard)": "Gold (default)", "Silber": "Silver",
    "Eisblau": "Ice blue", "Smaragd": "Emerald", "Rubin": "Ruby", "Violett": "Violet", "Kupfer": "Copper",
    "Neon-Cyan": "Neon cyan", "Sakura": "Sakura", "Limette": "Lime", "Rotation rechts": "Rotation (right)",
    "Aus (nur Stunden)": "Off (hours only)", "Seite zeigen": "Show page", "Sonnensystem": "Solar system",
    "Himmel heute": "Sky today", "Himmelsereignis": "Sky event", "Nächste Stunden": "Next hours", "Ruhemodus": "Quiet mode",
    "Aus": "Off", "1 Stunde": "1 hour", "2 Stunden": "2 hours", "4 Stunden": "4 hours", "bis morgen 7 Uhr": "until 7 am tomorrow",
    "Ausblenden (Strg+Alt+W)": "Hide (Ctrl+Alt+W)", "Am Rand einrasten": "Snap to edges", "Immer im Vordergrund": "Always on top",
    "Rahmenlos": "Borderless", "Runde Ecken": "Rounded corners", "Weich skalieren (Uhr-Ansicht)": "Smooth scaling (clock view)",
    "Animationen": "Animations", "Beim Start groß und mittig": "Start large and centred", "Mit Windows starten": "Start with Windows",
    "Beenden": "Quit", "Sprache / Language": "Language / Sprache",
    # Einrichtungs-Assistent
    "SmartClock einrichten": "Set up SmartClock", "Willkommen": "Welcome", "Ort": "Location", "Uhr": "Clock",
    "Fertig": "Done", "Weiter ›": "Next ›", "‹ Zurück": "‹ Back", "Los geht's ›": "Let's go ›", "Fertig ✓": "Finish ✓",
    "Willkommen bei SmartClock": "Welcome to SmartClock",
    "In wenigen kurzen Schritten ist alles eingerichtet. Jede Angabe kannst du später in der Studio-App ändern. Nichts davon verlässt deinen PC – außer den Abfragen an Wetter- und Spiele-Dienste.":
        "A few short steps and you're set up. You can change everything later in the Studio app. Nothing leaves your PC – except the requests to weather and game services.",
    "☀  Wetter, Niederschlagsradar und Himmel für deinen Ort": "☀  Weather, precipitation radar and sky for your location",
    "🖥  Desktop-Widget mit Übersicht – mit oder ohne GeekMagic-Uhr": "🖥  Desktop widget with overview – with or without a GeekMagic clock",
    "🎮  Gratisspiele und Angebote deiner Steam-Wunschliste": "🎮  Free games and deals from your Steam wishlist",
    "✦  Eigene Claude-Projekte und Aufgaben im Reiter „Claude“": "✦  Your own Claude projects and tasks in the “Claude” tab",
    "Wo bist du?": "Where are you?",
    "Für Wetter, Sonnenzeiten, Radar und Himmel. Am genauesten ist die automatische Ortung (Windows-Standortdienst muss erlaubt sein).":
        "For weather, sun times, radar and sky. Automatic location is the most accurate (Windows location service must be allowed).",
    "📍 Automatisch ermitteln": "📍 Detect automatically", "Ort suchen": "Search location", "Noch kein Ort gewählt": "No location chosen yet",
    "Ort später automatisch aktualisieren (z. B. bei Umzug oder Laptop)": "Update location automatically later (e.g. when moving or on a laptop)",
    "Ortung läuft … (bis zu 40 s)": "Locating … (up to 40 s)", "Gefunden.": "Found.", "Suche …": "Searching …",
    "Nichts gefunden": "Nothing found", "Bitte einen Ort wählen oder automatisch ermitteln.": "Please choose a location or detect it automatically.",
    "Hast du eine GeekMagic-Uhr?": "Do you have a GeekMagic clock?",
    "Firmware": "Firmware", "Firmware der Uhr (optional)": "Clock firmware (optional)",
    "SmartClock läuft mit der Firmware, die schon auf deiner Uhr ist. Wer mag, kann später auf die SmartClock-Stream-Firmware umsteigen – nötig ist das nicht.":
        "SmartClock works with the firmware already on your clock. If you like, you can switch to the SmartClock stream firmware later – it isn't required.",
    "Erkenne Firmware …": "Detecting firmware …", "Bisherige Firmware": "Current firmware", "Stream-Firmware": "Stream firmware",
    "•  Bleibt, wie sie ist – Bilder werden auf die Uhr geladen.": "•  Stays as it is – images are uploaded to the clock.",
    "•  Eigene Uhr-Ansichten der Uhr auch ohne PC.": "•  The clock's own views also work without the PC.",
    "•  Verbindet sich nach WLAN-Ausfällen von selbst wieder.": "•  Reconnects by itself after Wi-Fi drop-outs.",
    "•  Live-Werte im Sekundentakt (z. B. FPS), Wetter auch ohne PC.": "•  Live values every second (e.g. FPS), weather even without the PC.",
    "•  Einrichtung per QR-Code, Einstellungsseite auf Deutsch oder Englisch.": "•  Setup via QR code, settings page in German or English.",
    "Flashen auf eigene Verantwortung: Startet die Uhr danach nicht mehr, hilft nur ein USB-Seriell-Adapter. Nach dem Umstieg erkennt SmartClock die neue Firmware von selbst – hier musst du nichts umstellen.":
        "Flash at your own risk: if the clock no longer starts afterwards, only a USB serial adapter helps. After switching, SmartClock detects the new firmware by itself – you don't need to change anything here.",
    "Anleitung öffnen": "Open guide", "Weboberfläche der Uhr": "Clock web page",
    "Die Uhr antwortet gerade nicht – den Schritt kannst du einfach überspringen.": "The clock isn't responding right now – you can simply skip this step.",
    "✓ Auf deiner Uhr läuft schon die Stream-Firmware – nichts zu tun.": "✓ Your clock already runs the stream firmware – nothing to do.",
    "Erkannt: bisherige Firmware. Alles funktioniert so – der Umstieg ist freiwillig.": "Detected: current firmware. Everything works as it is – switching is optional.",
    "Die Anleitung liegt im Projekt unter firmware/smartclock-stream/README.md.": "The guide is in the project under firmware/smartclock-stream/README.md.",
    "✓ Uhr antwortet (Stream-Firmware)": "✓ Clock responds (stream firmware)",
    "SmartClock kann eine kleine SmallTV-Uhr im WLAN ansteuern. Ohne Uhr läuft nur das Desktop-Widget – das ist völlig in Ordnung.":
        "SmartClock can drive a small SmallTV clock over Wi-Fi. Without a clock only the desktop widget runs – that's perfectly fine.",
    "Ja, ich habe eine SmallTV-Uhr": "Yes, I have a SmallTV clock", "Nein – nur das Desktop-Widget": "No – desktop widget only",
    "IP-Adresse:": "IP address:", "🔎 Im Netz suchen": "🔎 Search network", "Testen": "Test",
    "Tipp: Die Uhr muss eingeschaltet und im selben WLAN sein. Die Suche dauert ca. 10 s.":
        "Tip: the clock must be switched on and on the same Wi-Fi. The search takes about 10 s.",
    "Suche im Netz …": "Searching network …", "Keine Uhr gefunden – eingeschaltet und im selben WLAN?": "No clock found – switched on and on the same Wi-Fi?",
    "✓ Uhr antwortet": "✓ Clock responds",
    "Bitte IP-Adresse eintragen oder suchen lassen (oder „nur Widget“ wählen).": "Please enter an IP address or search (or choose “widget only”).",
    "Spiele-Angebote (optional)": "Game deals (optional)",
    "Zeigt Gratisspiele (Epic, Steam) und Rabatte deiner Steam-Wunschliste. Die Wunschliste muss in Steam auf „öffentlich“ stehen.":
        "Shows free games (Epic, Steam) and discounts on your Steam wishlist. The wishlist must be set to “public” in Steam.",
    "Spiele-Angebote anzeigen": "Show game deals",
    "Steam-Profil (Link oder ID) – leer lassen = automatisch aus dem installierten Steam:":
        "Steam profile (link or ID) – leave empty = detected from installed Steam:",
    "z. B. https://steamcommunity.com/id/deinname/": "e.g. https://steamcommunity.com/id/yourname/",
    "Prüfe Steam-Profil …": "Checking Steam profile …", "Das sieht nicht nach einem Steam-Profil aus.": "That doesn't look like a Steam profile.",
    "Alles bereit": "All set", "Das wird gespeichert – mit „Fertig“ geht's los:": "This will be saved – “Finish” starts it:",
    "Spiele": "Games", "an": "on", "aus": "off", "keine – nur Desktop-Widget": "none – desktop widget only",
    "Claude-Projekte richtest du später im Widget im Reiter „Claude“ ein.": "You set up Claude projects later in the widget's “Claude” tab.",
    "Abgebrochen – du kannst die Einrichtung jederzeit neu starten.": "Cancelled – you can restart the setup at any time.",
    "Sprache": "Language", "automatisch": "automatic", "Tag": "Day",
}

FACTS_EN = {
    "Das Licht der Sonne braucht gut 8 Minuten bis zur Erde – du siehst sie immer ein bisschen „von gestern“.":
        "Sunlight takes about 8 minutes to reach Earth – you always see the Sun slightly “in the past”.",
    "Die ISS umrundet die Erde etwa alle 90 Minuten – rund 16 Sonnenaufgänge am Tag.":
        "The ISS orbits Earth about every 90 minutes – around 16 sunrises a day.",
    "Venus dreht sich rückwärts: Dort geht die Sonne im Westen auf.": "Venus spins backwards: there the Sun rises in the west.",
    "Ein Tag auf der Venus dauert länger als ihr Jahr.": "A day on Venus lasts longer than its year.",
    "Jupiter ist so groß, dass alle anderen Planeten zusammen in ihn hineinpassen würden.":
        "Jupiter is so big that all the other planets together would fit inside it.",
    "Der Mond entfernt sich jedes Jahr etwa 3,8 cm von der Erde.": "The Moon drifts about 3.8 cm further from Earth every year.",
    "Wir sehen vom Mond immer dieselbe Seite – er dreht sich genau einmal pro Umlauf.":
        "We always see the same side of the Moon – it rotates exactly once per orbit.",
    "Schneeflocken sind fast immer sechseckig, weil Wassermoleküle so ins Eisgitter passen.":
        "Snowflakes are almost always six-sided because that is how water molecules fit into the ice lattice.",
    "Ein Gewitter ist so viele Kilometer entfernt, wie Sekunden zwischen Blitz und Donner vergehen, geteilt durch 3.":
        "A thunderstorm is as many kilometres away as the seconds between lightning and thunder, divided by 3.",
    "Polarlichter entstehen, wenn Teilchen der Sonne in 100–300 km Höhe auf die Lufthülle treffen.":
        "Auroras form when particles from the Sun hit the atmosphere 100–300 km up.",
    "Der Kp-Index reicht von 0 bis 9 – in Mitteleuropa werden Polarlichter meist erst ab etwa 6–7 sichtbar.":
        "The Kp index runs from 0 to 9 – in central Europe auroras usually only become visible from about 6–7.",
    "Sternschnuppen sind meist nur sandkorngroße Staubteilchen, die in der Atmosphäre verglühen.":
        "Shooting stars are mostly just sand-grain-sized dust particles burning up in the atmosphere.",
    "Die Perseiden im August stammen vom Kometen Swift-Tuttle.": "The Perseids in August come from comet Swift-Tuttle.",
    "Bei klarem, dunklem Himmel sieht man mit bloßem Auge etwa 2000–3000 Sterne gleichzeitig.":
        "Under a clear, dark sky you can see about 2,000–3,000 stars at once with the naked eye.",
    "Die Milchstraße hat schätzungsweise 100 bis 400 Milliarden Sterne.": "The Milky Way has an estimated 100 to 400 billion stars.",
    "Der Polarstern steht fast genau über dem Nordpol – deshalb scheint er sich nicht zu bewegen.":
        "Polaris sits almost exactly above the North Pole – that's why it seems not to move.",
    "Saturn hätte eine geringere Dichte als Wasser.": "Saturn would be less dense than water.",
    "Auf dem Mars ist der Sonnenuntergang bläulich, tagsüber ist der Himmel eher rötlich.":
        "On Mars sunsets are bluish, while the daytime sky is reddish.",
    "Die „blaue Stunde“ entsteht, weil nach Sonnenuntergang vor allem kurzwelliges blaues Licht gestreut wird.":
        "The “blue hour” happens because after sunset mostly short-wave blue light is scattered.",
    "Ein Regentropfen fällt mit etwa 20–30 km/h – Hagelkörner können über 100 km/h schnell werden.":
        "A raindrop falls at about 20–30 km/h – hailstones can exceed 100 km/h.",
    "Nebel ist nichts anderes als eine Wolke, die den Boden berührt.": "Fog is nothing but a cloud touching the ground.",
    "Gefühlte Temperatur: Wind kühlt, weil er die warme Luftschicht direkt an der Haut wegträgt.":
        "Feels-like temperature: wind cools because it carries away the warm layer of air next to the skin.",
    "Der kürzeste Tag des Jahres ist um den 21. Dezember – danach werden die Tage wieder länger.":
        "The shortest day of the year is around 21 December – after that the days get longer again.",
    "Die Erde ist Anfang Januar der Sonne am nächsten – Winter ist es trotzdem, wegen der Neigung der Erdachse.":
        "Earth is closest to the Sun in early January – it's still winter because of the tilt of Earth's axis.",
    "Ein Komet besteht vor allem aus Eis und Staub – sein Schweif zeigt immer von der Sonne weg.":
        "A comet is mostly ice and dust – its tail always points away from the Sun.",
    "Licht vom nächsten Stern nach der Sonne, Proxima Centauri, ist gut 4 Jahre unterwegs.":
        "Light from the nearest star after the Sun, Proxima Centauri, travels for over 4 years.",
    "Ein Vollmond ist rund 400 000-mal schwächer als die Sonne.": "A full moon is about 400,000 times fainter than the Sun.",
    "Die Mondfinsternis färbt den Mond rötlich – das Licht aller Sonnenauf- und -untergänge der Erde fällt auf ihn.":
        "A lunar eclipse turns the Moon reddish – the light of all Earth's sunrises and sunsets falls on it.",
    "Planeten funkeln kaum, Sterne schon – Sterne sind punktförmig, Planeten kleine Scheibchen.":
        "Planets hardly twinkle, stars do – stars are points, planets are tiny discs.",
    "Die ISS ist das hellste Objekt am Nachthimmel nach Mond und Venus.": "The ISS is the brightest object in the night sky after the Moon and Venus.",
}
EN.update(FACTS_EN)

_W = r"[A-Za-zÄÖÜäöüß\-]+"
PATTERNS = [
    (r"^(\d+\.\s+)(.+)$", lambda m: m.group(1) + tr(m.group(2))), (r"^([A-Z]{2,5}) ab$", r"\1 from"),
    (r"^(keine|gering|mittel|hoch)–(gering|mittel|hoch)$", lambda m: tr(m.group(1)) + "–" + tr(m.group(2))),
    (r"^○ läuft nicht \(seit (\d+) min kein Lebenszeichen\)$", r"○ not running (no sign of life for \1 min)"),
    (r"^Heute: Sonnenaufgang (\S+), Sonnenuntergang (\S+)\nNacht-Helligkeit von (\S+) bis (\S+) · jetzt (.+)$",
     r"Today: sunrise \1, sunset \2\nNight brightness from \3 to \4 · now \5"),
    (r"^Stand (\d+:\d+)$", r"Updated \1"), (r"^Stand vor (\d+) (min|h)$", r"Updated \1 \2 ago"),
    (r"^Stand vor (\d+) Tagen$", r"Updated \1 days ago"), (r"^leer in ~(.+)$", r"empty in ~\1"),
    (r"^(\S+) Tokens · ≈(\S+) übrig$", r"\1 tokens · ≈\2 left"), (r"^Reset in (.+)$", r"Reset in \1"), (r"^vor (\d+) (min|h)$", r"\1 \2 ago"), (r"^vor (\d+) Tagen$", r"\1 days ago"), (r"^(\d+) Uhr$", r"\1:00"), (r"^(\d+) Fehlversuchen$", r"\1 failed attempts"),
    (r"^(\d+) Tage$", r"\1 days"), (r"^(\d+) Zeichen$", r"\1 characters"), (r"^(\d+:\d+) Uhr$", r"\1"), (r"^bis (\d+:\d+)$", r"until \1"),
    (r"^ab ca\. (\d+:\d+)$", r"from ~\1"), (r"^ab (\d+:\d+)$", r"from \1"), (r"^in (\d+) min$", r"in \1 min"),
    (r"^(.+) ab ca\. (\d+) Uhr$", lambda m: "%s from ~%s:00" % (tr(m.group(1)), m.group(2))),
    (r"^(.+) bis ca\. (\d+:\d+)$", lambda m: "%s until ~%s" % (tr(m.group(1)), m.group(2))),
    (r"^(.+) bis ca\. (\d+) Uhr$", lambda m: "%s until ~%s:00" % (tr(m.group(1)), m.group(2))),
    (r"^(.+) ab (\d+:\d+)$", lambda m: "%s from %s" % (tr(m.group(1)), m.group(2))),
    (r"^(" + _W + r") ab (\d+:\d+) Uhr im (\S+)$", lambda m: "%s from %s in the %s" % (tr(m.group(1)), m.group(2), _dirs(m.group(3)))),
    (r"^Gewitterrisiko ab (\d+) Uhr$", r"Thunderstorm risk from \1:00"), (r"^Frost (.+) – Scheiben kratzen$", r"Frost \1 – scrape the windscreen"),
    (r"^Böen (\d+)( km/h)?$", r"Gusts \1\2"), (r"^Regen (\d+) ?%$", r"Rain \1 %"), (r"^(.+) Kerne$", r"\1 cores"),
    (r"^innen (.+)$", r"indoor \1"),
    (r"^Pollen: (.+)$", lambda m: "Pollen: " + ", ".join(tr(x.strip()) for x in m.group(1).split(","))),
    (r"^Heute sichtbar: (.+)$", lambda m: "Visible today: " + ", ".join(tr(x.strip()) for x in m.group(1).split(","))),
    (r"^Stellung am (.+)$", r"Positions on \1"), (r"^KW (\d+) · GAMING$", r"WK \1 · GAMING"),
    (r"^(\d+) Session$", r"\1 sessions"), (r"^(.+) gespielt$", r"\1 played"), (r"^seit (\d+) s über (.+)$", r"for \1 s above \2"),
    (r"^seit (\d+) s unter (.+)$", r"for \1 s below \2"), (r"^gratis ab (.+)$", lambda m: "free from " + tr(m.group(1))),
    (r"^gratis bis (.+)$", lambda m: "free until " + tr(m.group(1))), (r"^(heute|morgen) (\d+:\d+)$", lambda m: "%s %s" % (tr(m.group(1)), m.group(2))),
    (r"^Spruch · (.+)$", r"Saying · \1"), (r"^Lokal · (.+)$", r"Local · \1"), (r"^Claude · (.+)$", r"Claude · \1"),
    (r"^gefühlt (.+)$", r"feels \1"),
    (r"^(\d+) Projekt(e)?$", lambda m: "%s project%s" % (m.group(1), "" if m.group(1) == "1" else "s")),
    (r"^(\d+) Projekt\(e\) erkannt$", r"\1 project(s) found"),
    (r"^([^·]+) in (\d+) Tagen$", lambda m: "%s in %s days" % (tr(m.group(1)), m.group(2))),
    (r"^([^·]+) in (\d+) Tag…$", lambda m: "%s in %s d…" % (tr(m.group(1)), m.group(2))),
    (r"^([^·]+) heute$", lambda m: "%s today" % tr(m.group(1))),
    (r"^([^·]+) morgen$", lambda m: "%s tomorrow" % tr(m.group(1))),
    (r"^(" + _W + r") (morgens|abends) ([\d.]+\.)$", lambda m: "%s %s %s" % (tr(m.group(1)), "morning" if m.group(2) == "morgens" else "evening", m.group(3))),
    (r"^(" + _W + r")-Opposition( [\d.]+\.)?$", lambda m: "%s opposition%s" % (tr(m.group(1)), m.group(2) or "")),
    (r"^(" + _W + r") (\d+) %$", lambda m: "%s %s %%" % (tr(m.group(1)), m.group(2))),
    (r"^Wochenende in (\d+) Tagen$", r"Weekend in \1 days"),
    (r"^([+-−]?\d+) min zu gestern$", r"\1 min vs. yesterday"),
    (r"^KW (\d+) · Tag (\d+)/(\d+)$", r"Week \1 · day \2/\3"),
    (r"^(" + _W + r"), (\d+)\. (" + _W + r")$", lambda m: "%s, %s %s" % (tr(m.group(1)), m.group(2), tr(m.group(3)))),
    (r"^(Mo|Di|Mi|Do|Fr|Sa|So) (\d\d\.\d\d\.)(.*)$", lambda m: "%s %s%s" % (tr(m.group(1)), m.group(2), m.group(3))),
    (r"^(.+) · 12 STUNDEN$", lambda m: "%s · 12 HOURS" % tr(m.group(1).title()).upper()),
    (r"^(.+) · 2 STUNDEN$", lambda m: "%s · 2 HOURS" % tr(m.group(1).title()).upper()),
    (r"^(.+) · 12 H$", lambda m: "%s · 12 H" % tr(m.group(1).title()).upper()),
    (r"^NIEDERSCHLAGSRADAR · LETZTE (\d+) MIN$", r"PRECIPITATION RADAR · LAST \1 MIN"),
    (r"^NÄCHSTE 2 STUNDEN · mm/15 min$", r"NEXT 2 HOURS · mm/15 min"),
    (r"^NÄCHSTE 24 STUNDEN · Wahrscheinlichkeit$", r"NEXT 24 HOURS · probability"),
    (r"^Trocken bis (\d+) Uhr$", r"Dry until \1:00"),
    (r"^(" + _W + r") ab (\d+) Uhr$", lambda m: "%s from %s:00" % (tr(m.group(1)), m.group(2))),
    (r"^(.+) möglich \((\d+) Uhr\)$", lambda m: "%s possible (%s:00)" % (tr(m.group(1)), m.group(2))),
    (r"^Reifglätte$", "Frost ice"), (r"^Glätte$", "Ice"), (r"^Nachtfrost bis ([^·]+)$", r"Night frost down to \1"),
    (r"^gefühlt (.+)$", r"feels \1"),
    (r"^Böen (\d+) · aus (.+)$", lambda m: "Gusts %s · from %s" % (m.group(1), _dirs(m.group(2)))),
    (r"^Taupunkt (.+) · Feuchte (.+)$", r"Dew point \1 · humidity \2"),
    (r"^Luftqualität gut \((\d+)\)$", r"Air quality good (\1)"),
    (r"^Luftqualität mäßig \((\d+)\)$", r"Air quality moderate (\1)"),
    (r"^Luftqualität schlecht \((\d+)\)$", r"Air quality poor (\1)"),
    (r"^UV heute · jetzt (.+)$", r"UV today · now \1"),
    (r"^(\d+) % · Vollmond heute(.*)$", r"\1 % · full moon today\2"),
    (r"^(\d+) % · (.+)$", lambda m: "%s %% · %s" % (m.group(1), tr(m.group(2)))),
    (r"^Mond auf (.+) · unter (.+)$", r"Moon rises \1 · sets \2"),
    (r"^heute · (.+)$", lambda m: "today · %s" % tr(m.group(1))),
    (r"^(Mo|Di|Mi|Do|Fr|Sa|So) · (.+)$", lambda m: "%s · %s" % (tr(m.group(1)), tr(m.group(2)))),
    (r"^noch (\d+) T (\d+) h(.*)$", lambda m: "%s d %s h left%s" % (m.group(1), m.group(2), tr(m.group(3)) if m.group(3) else "")),
    (r"^Nacht (\S+)$", r"Night \1"), (r"^bis (\d+)/h$", r"up to \1/h"), (r"^Mond stört \((\d+) %\)$", r"moonlight (\1 %)"),
    (r"^Mond (\d+) %$", r"Moon \1 %"),
    (r"^unter dem Horizont: (.+)$", lambda m: "below the horizon: " + ", ".join(tr(x.strip()) for x in m.group(1).split(","))),
    (r"^(" + _W + r") (-?\d+)°$", lambda m: "%s %s°" % (tr(m.group(1)), m.group(2))),
    (r"^(" + _W + r") ab (\d+:\d+)(.*)$", lambda m: "%s from %s%s" % (tr(m.group(1)), m.group(2), tr(m.group(3)) if m.group(3) else "")),
    (r"^Sonne (\d+:\d+) – (\d+:\d+)$", r"Sun \1 – \2"),
    (r"^☀ (.+) · (\d+) h (\d+) min$", r"☀ \1 · \2 h \3 min"),
    (r"^(" + _W + r")(-Maximum)?( [\d.]+\.)$", lambda m: tr(m.group(1) + (m.group(2) or "")) + m.group(3)),
    (r"^(" + _W + r" " + _W + r")( [\d.]+\.)$", lambda m: tr(m.group(1)) + m.group(2)),
    (r"^(.+) IM ÜBERBLICK$", lambda m: "%s AT A GLANCE" % tr(m.group(1).title()).upper()),
    (r"^STEAM-WUNSCHLISTE IM ANGEBOT \((\d+)\)$", r"STEAM WISHLIST ON SALE (\1)"),
    (r"^(\d+) Spiele beobachtet – gerade keins stark genug reduziert$", r"\1 games watched – none discounted enough right now"),
    (r"^(.+) · (\d+) Sitzungen$", r"\1 · \2 sessions"),
    (r"^(\d+) · Serie (\d+) Tag(e)?$", lambda m: "%s · streak %s day%s" % (m.group(1), m.group(2), "" if m.group(2) == "1" else "s")),
    (r"^(.+) als letzte Woche$", r"\1 vs. last week"),
    (r"^Wetter (.+)$", lambda m: "Weather " + m.group(1)),
    (r"^Blick: (\d+)° ↻$", r"Facing: \1° ↻"),
    (r"^(\d+) weitere nicht sichtbar – Gruppe anklicken zum Einklappen$", r"\1 more not visible – click a group to collapse"),
    (r"^schon vorhanden: (.+)$", r"already added: \1"),
    (r"^Speichern fehlgeschlagen: (.+)$", r"Saving failed: \1"),
    (r"^Farbe für (.+)$", r"Colour for \1"),
    (r"^„(.+)“ ist in der Zwischenablage – in Claude mit Strg\+V einfügen und abschicken\.$",
     r"“\1” is on the clipboard – paste it in Claude with Ctrl+V and send."),
    (r"^(\d+) Treffer – bitte anklicken$", r"\1 results – please click one"),
    (r"^Automatische Ortung ging nicht \((.+)\) – bitte Ort suchen\.$", r"Automatic location failed (\1) – please search for a place."),
    (r"^Fehler: (.+)$", r"Error: \1"), (r"^kein Ergebnis$", "no result"),
    (r"^Uhr gefunden: (.+)$", r"Clock found: \1"), (r"^Teste (.+) …$", r"Testing \1 …"),
    (r"^Unter (.+) antwortet keine Uhr$", r"No clock responds at \1"),
    (r"^Profil „(.+)“ nicht gefunden\.$", r"Profile “\1” not found."),
    (r"^SmallTV unter (.+)$", r"SmallTV at \1"), (r"^an · Steam (.+)$", lambda m: "on · Steam " + tr(m.group(1))),
    (r"^([●○]) (.+)$", lambda m: m.group(1) + " " + tr(m.group(2))),
    (r"^(.+) \(aktualisiert sich automatisch\)$", r"\1 (updates automatically)"),
    (r"^alle (\d+) s$", r"every \1 s"),
    (r"^(\d+) % · (\d+) mm$", r"\1 % · \2 mm"),
]

# Uhr-Seiten (Hauptskript)
EN.update({
    "Jetzt": "Now", "Termin": "Appointment", "Nachrichten": "Messages", "Kommentar": "Comment", "Planeten": "Planets",
    "Erde": "Earth", "Pollen": "Pollen", "Musik": "Music", "Kein": "No", "naechster Termin": "upcoming appointment",
    "Teilw. bewölkt": "Partly cloudy", "Starker Niesel": "Heavy drizzle", "Gefr. Niesel": "Freezing drizzle",
    "Gefr. Regen": "Freezing rain", "Leichter Schnee": "Light snow", "Starker Schnee": "Heavy snow", "Starke Schauer": "Heavy showers",
    "Gewitter + Hagel": "Thunderstorm + hail",
    "WETTERWARNUNG": "WEATHER WARNING", "MARKANTES WETTER": "SIGNIFICANT WEATHER", "EXTREMES UNWETTER": "EXTREME WEATHER",
    "Warnung": "Warning", "WARNUNG": "WARNING",
    "Hasel": "Hazel", "Erle": "Alder", "Esche": "Ash", "Birke": "Birch", "Gräser": "Grasses", "Roggen": "Rye", "Beifuß": "Mugwort",
    "Ambrosia": "Ragweed", "keine": "none", "gering": "low", "mittel": "medium", "hoch": "high", "Keine Belastung": "No pollen",
    "gleich": "soon", "Kein Regen in Sicht": "No rain in sight", "Regen haelt an": "Rain continues",
    "Glättegefahr": "Risk of ice", "Glättegefahr – vorsichtig fahren": "Risk of ice – drive carefully",
    "Gewitter in der Nähe": "Thunderstorm nearby", "Heute keine hellen Planeten": "No bright planets tonight",
    "Unbekannt": "Unknown", "Unbekannter Interpret": "Unknown artist", "Spruch": "Saying", "Lokal": "Local",
    "MIC AUS": "MIC OFF", "Pause?": "Break?", "Kurz aufstehen, trinken,": "Stand up, have a drink,",
    "Augen entspannen.": "rest your eyes.", "Dauer": "Duration", "FPS tief (5 %)": "FPS low (5 %)", "Ø CPU-Last": "Ø CPU load",
    "Ø GPU-Last": "Ø GPU load", "Noch keine Spielzeit diese Woche": "No playtime this week yet", "zur Vorwoche": "vs. last week",
    "GRATIS": "FREE", "BALD GRATIS": "FREE SOON", "gerade gratis": "free right now",
    "Neumond": "New moon", "Mond": "Moon", "Regen": "Rain", "REGEN": "RAIN",
    "leichter Regen": "light rain", "mäßiger Regen": "moderate rain", "starker Regen": "heavy rain",
    "Gratisspiele": "Free games", "Angebote": "Deals", "Wunschliste": "Wishlist",
    # Claude-Verbrauch (Uhr + Widget)
    "Noch keine Daten": "No data yet", "Claude Code öffnen und eine Nachricht schicken.": "Open Claude Code and send a message.",
    "Woche": "Week", "Session frei": "Session free", "Reset in": "Reset in", "gerade eben": "just now",
    "Stand gerade eben": "Updated just now", "Claude-Verbrauch": "Claude usage",
    "übrig": "left", "übrig (geschätzt)": "left (estimate)", "Tempo reicht": "Pace OK", "Tempo reicht bis zum Reset": "Pace lasts until reset",
    "Tempo: leer in": "Pace: empty in",
    "Abfragen heute": "Queries today", "Auto-Abfrage:": "Auto query:", "je Abfrage": "per query", "heute": "today",
    "Abfrage ok:": "Query OK:", "Claude Code nicht gefunden.": "Claude Code not found.", "Keine Werte erhalten.": "No values received.",
})

try:
    from i18n_studio import STUDIO_EN, PREFIX_EN
    EN.update(STUDIO_EN)
except Exception:
    PREFIX_EN = []
PREFIX_EN = sorted(PREFIX_EN, key=lambda x: -len(x[0]))
_SYM = re.compile(r"^(\s*[^\w\s„“\"'(+\-−]{1,3}\s+|\s+)(\S.*?)(\s*)$", re.S)

_PATTERNS = [(re.compile(p), r) for p, r in PATTERNS]
_DIRS = {"N": "N", "NO": "NE", "O": "E", "SO": "SE", "S": "S", "SW": "SW", "W": "W", "NW": "NW"}


def _dirs(t):
    return " ".join(_DIRS.get(x, x) for x in t.split())


_UP = {k.upper(): v.upper() for k, v in EN.items() if k.isupper() is False and len(k) > 2}


def tr(text):
    """Anzeigetext uebersetzen (nur wenn Englisch eingestellt). Unbekanntes bleibt wie es ist."""
    if LANG != "en" or not isinstance(text, str) or not text.strip():
        return text
    if text in EN:
        return EN[text]
    if text in _UP:
        return _UP[text]
    for rx, rep in _PATTERNS:
        m = rx.match(text)
        if m:
            try:
                return rep(m) if callable(rep) else m.expand(rep)
            except Exception:
                break
    for sep in (" · ", " – ", "  ·  "):
        if sep in text:
            parts = text.split(sep)
            out = [tr(p) for p in parts]
            if out != parts:
                return sep.join(out)
    m = _SYM.match(text)                 # "  ☀   Wetter", "● Läuft" - Symbol/Leerraum vorne behalten
    if m:
        core = tr(m.group(2))
        if core != m.group(2):
            return m.group(1) + core + m.group(3)
    for de, en in PREFIX_EN:             # "Speichern fehlgeschlagen: <Fehler>"
        if text.startswith(de):
            return en + text[len(de):]
    return text


load_lang()


def install_tk(tk):
    """Tk-Texte (Label/Button/Haken, configure(text=), Menues, Fenstertitel) automatisch durch tr() schicken."""
    if getattr(tk, "_sc_tr", False):
        return
    tk._sc_tr = True

    def fix(k):
        if isinstance(k.get("text"), str):
            k["text"] = tr(k["text"])
        if isinstance(k.get("label"), str):
            k["label"] = tr(k["label"])
        return k
    for c in (tk.Label, tk.Button, tk.Checkbutton, tk.Radiobutton):
        def init(self, *a, _o=c.__init__, **k):
            _o(self, *a, **fix(k))

        def conf(self, cnf=None, _o=c.configure, **k):
            return _o(self, cnf, **fix(k))
        c.__init__, c.configure, c.config = init, conf, conf
    for name in ("add_command", "add_cascade", "add_radiobutton", "add_checkbutton"):
        def m(self, cnf=None, _o=getattr(tk.Menu, name), **k):
            return _o(self, cnf or {}, **fix(k))
        setattr(tk.Menu, name, m)
    _title = tk.Wm.wm_title
    tk.Wm.wm_title = tk.Wm.title = lambda self, string=None: _title(self, tr(string) if string else string)
    try:
        from tkinter import messagebox as mb
        for name in ("showinfo", "showwarning", "showerror", "askyesno", "askokcancel", "askyesnocancel", "askquestion"):
            def box(title=None, message=None, _o=getattr(mb, name), **k):
                return _o(tr(title) if title else title, tr(message) if message else message, **k)
            setattr(mb, name, box)
    except Exception:
        pass


def install_ctk(ctk):
    """Wie install_tk, fuer CustomTkinter (Studio-App)."""
    if getattr(ctk, "_sc_tr", False):
        return
    ctk._sc_tr = True

    def fix(k):
        for key in ("text", "placeholder_text"):
            if isinstance(k.get(key), str):
                k[key] = tr(k[key])
        return k
    for name in ("CTkLabel", "CTkButton", "CTkSwitch", "CTkCheckBox", "CTkRadioButton", "CTkEntry"):
        c = getattr(ctk, name, None)
        if c is None:
            continue

        def init(self, *a, _o=c.__init__, **k):
            _o(self, *a, **fix(k))

        def conf(self, *a, _o=c.configure, **k):
            return _o(self, *a, **fix(k))
        c.__init__, c.configure = init, conf
    tb = getattr(ctk, "CTkTextbox", None)
    if tb is not None:
        def ins(self, index, text, *a, _o=tb.insert, **k):
            return _o(self, index, tr(text) if isinstance(text, str) else text, *a, **k)
        tb.insert = ins
