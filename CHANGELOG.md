# SmartClock – Versionen

Neben dem Setup gibt es weiterhin die Skript-Fassung (Python-Dateien direkt starten).
Die Setup-Fassung (`build_setup.bat` → `dist_setup\SmartClock_Setup_<Version>.exe`) ist für andere PCs.
Vor jedem neuen Setup: Nummer in `packaging\version.txt` erhöhen und hier einen Eintrag ergänzen.

Entstehung: SmartClock ist „vibe-coded“ – der Code wurde im Gespräch mit einer KI (Claude von Anthropic) geschrieben.
Idee, Initiative, Funktionswünsche und Entscheidungen stammen vom Projektautor (GitHub: EnigmaKs333).

## Unveröffentlicht – Aufräumen
- Ungenutzten Code entfernt (rund 220 Zeilen): altes Übersichtsfenster im Widget, `draw_game`, `_starfield`, `toggle_border`,
  GIF-Test im Studio, `exe_cmd` in `sc_paths.py` und einige ungenutzte Konstanten. Keine sichtbare Änderung.
- Mondphasen-Name kommt nur noch aus `astro.py` (war doppelt). Doppelte Einträge in den Übersetzungen entfernt.

## Unveröffentlicht – Claude-Verbrauch
- **Neue Seite „Claude-Verbrauch“** für Uhr und Desktop-Widget: Session (5 Stunden) und Woche in Prozent, dazu die Zeit bis zum Reset.
  Quelle ist die offizielle Statuszeile von Claude Code (`rate_limits`) – kein Login-Token, keine inoffizielle Schnittstelle.
  Werte frischen nach jeder Antwort in Claude Code auf; dazwischen bleibt der letzte Stand mit „Stand vor …“ stehen.
- **Dauer-Modus:** Studio → Seiten → Claude-Verbrauch → „Uhr bleibt auf dieser Seite“. Die Uhr bleibt dann auf der Seite,
  im Widget steht der Verbrauch dauerhaft rechts. Spiel und Abwesenheit gehen weiterhin vor.
- Einrichten per Doppelklick: `claude_usage_on.bat` (trägt `claude_usage.py` in `~/.claude/settings.json` ein, Sicherung wird angelegt,
  eine vorhandene Statuszeile wird weitergereicht). Austragen: `claude_usage_off.bat` oder der Knopf im Studio.
- Darstellung als Akku-Balken mit Ampelfarben (grün unter 50 %, gelb bis 80 %, dann rot).
- Tokens im laufenden Fenster aus den lokalen Claude-Code-Logs, dazu eine grobe Schätzung „≈ … übrig“ (Tokens pro Prozent).
- Tempo aus dem Verlauf: „reicht bis zum Reset“ oder „leer in ~…“.
- Nur Skript-Fassung; die Setup-Fassung folgt später.

## 1.1.1 – 28.11.2026
Datenschutz-Ausgabe vor der Veröffentlichung – keine neuen Funktionen.

- Keine persönlichen Vorgaben mehr im Code: Standard-Adresse der Uhr ist ein neutrales Beispiel (die Uhr-Suche findet die echte),
  kein fester Import-Ordner mehr (alter Skript-Ordner optional über die Umgebungsvariable `SMARTCLOCK_IMPORT_DIR`).
- Farbschema heißt jetzt „Gold auf Schwarz“; alte Einstellungen werden beim Start automatisch übernommen.
- Desktop-Widget: Kürzungen für Claude-Projektnamen sind jetzt frei einstellbar (`widget_config.json` → `"project_prefixes"`), ohne Vorgaben.
- Herausgeber im Setup: EnigmaKs333.
- **Englische Dateinamen:** `SmartClock_Settings.pyw` (vorher SmartClock_Einstellungen), `setup_wizard.py` (einrichtung),
  `setup_console.py` (einrichtung_konsole), `weather_station.py` (wetterstation_lokal), `autostart_on.bat` / `autostart_off.bat`.
  Der Assistent startet jetzt mit `SmartClock.exe --setup` (`--einrichtung` geht weiterhin).
- GitHub: README auf Englisch (deutsche Fassung README.de.md), Download-Kasten ganz oben, Setup mit festem Namen
  `SmartClock_Setup_Windows.exe` als Direktlink.

## 1.1.0 – 28.11.2026
Stand des Codes: 28.11.2026, ca. 19:45 Uhr.

- **Eigene Stream-Firmware 1.4.0** für die Uhr (optional, Quelltext unter `firmware/smartclock-stream`, Datei liegt dem Setup bei):
  WLAN verbindet sich nach Ausfällen von selbst wieder (Kanäle 1–13, Hotspot plus Hintergrundversuche), Einrichtung per QR-Code,
  Einstellungsseite mit Status, Protokoll, „WLAN neu einrichten“ und „WLAN vergessen“, Deutsch/Englisch, Wetter auch ohne PC.
- SmartClock **erkennt die Firmware der Uhr selbst** (Original, „SmartClock Control“, Stream) und stellt die Betriebsart passend ein;
  die automatische Uhr-Suche funktioniert jetzt auch im Stream-Betrieb. Sprache und Ort fürs Wetter gehen automatisch an die Uhr.
- Einrichtungs-Assistent: neuer, optionaler Schritt „Firmware“ (erkennt die Firmware, erklärt den Umstieg, öffnet die Anleitung).
- Studio → Gerät & Energie: Karte „Uhr-Firmware“ mit WLAN-Zustand, Kanal, Signal, Abbrüchen, Protokoll, Drehen und Neustart.
- Desktop-Widget: CPU- und Grafikkarten-Temperatur in der Kopfzeile (im Spiel FPS), Knöpfe zum Ein-/Ausblenden der Reiter und
  zum Minimieren auf die Kopfzeile. CPU-Temperatur braucht LibreHardwareMonitor, sonst wird die CPU-Last gezeigt.
- Ist die Uhr nicht erreichbar, bekommt das Widget trotzdem Wetter und Lebenszeichen (vorher blieb es leer).

## 1.0.1 – 27.11.2026
Stand des Codes: 27.11.2026, ca. 21 Uhr.

- Uhr-Suche erkennt jetzt auch Uhren mit der Firmware „SmartClock Control“ 2.x (kein `/v.json`, Erkennung über `/version.json` und `/app.json`); gilt auch für den Einrichtungs-Assistenten.
- Optional: lokale Wetterstation per USB (getestet mit einer Station mit USB-Kennung 1130:0829). Ohne Station ändert sich nichts, der Schalter im Widget erscheint nur, wenn eine solche Station angesteckt ist.
  - Widget, Reiter Wetter: Kachel „Wetterstation“ mit Innen- und Außenwerten, Luftdruck (auf Meereshöhe umgerechnet) mit 3-Stunden-Trend und 24-Stunden-Kurve, Regen der Woche. Der Verlauf kommt direkt aus dem Speicher der Station.
  - Außensensor-Prüfung: Weicht der Außenwert um mehr als 8 °C vom Wettermodell ab, bleibt die Modelltemperatur stehen und der Stationswert wird mit „prüfen“ markiert.
  - Uhr: Innentemperatur auf „Wetter – Jetzt“ und ein Hinweis, wenn der Luftdruck in 3 Stunden um 3 hPa oder mehr fällt (Studio → Wetter → Lokale Wetterstation).
- Pollenflug: Region ab Werk „Automatisch (nach Ort)“ statt fest Nordhessen; im Studio sind alle 27 DWD-Regionen wählbar.
- Englische Texte für alle neuen Anzeigen.

## 1.0.0 – 24.11.2026 (erste offizielle Version)
Stand des Codes: 24.11.2026, 14:29 Uhr (12:43 + Sprachen + Kommentar automatisch + Mikro-Abzeichen + mehr Sprüche). Quellcode-Abbild und Prüfsummen: `releases\1.0.0\`.

- Uhr (GeekMagic SmallTV Ultra): Wetter Jetzt/Heute/Morgen, Unwetter, Pollen, Regenalarm, Sonnenzeiten, Mond und Sonnensystem,
  Musik „Now Playing“ mit Cover, Gaming-Seiten mit Wochenbilanz, Mikrofon-Anzeige, Benachrichtigungen (WhatsApp/Instagram),
  Spiele-Angebote (Epic, Steam, Wunschliste), Kommentar des Tages, Abwesenheit/Standby, automatische Uhr-Suche.
- Desktop-Widget: Leiste mit Reitern Übersicht, Wetter, Niederschlag (DWD-Radar), Himmel („vor dir“), Spiele, Infos, Cams
  (Sonne, Polarlicht, Webcams), Claude (Projekte in Gruppen, Aufgaben, Verwalten); 10 Skins + eigene Farbe.
- Studio-App (Einstellungen) mit Selbsttest, „Einrichtung …“ und Skin-Auswahl.
- Einrichtungs-Assistent beim ersten Start (Ort, Uhr oder nur Widget, Spiele).
- Automatische Reparatur der Windows-Pakete (Skript-Fassung).
- Setup ohne persönliche Daten: kein Ort, keine Projekte, keine eigenen Cams im Programm.
- Sprachen Deutsch und Englisch: Uhrseiten, Kommentar des Tages (KI und Spruch-Bibliothek), Unwetterwarnungen (englischer DWD-Text),
  Widget, Studio-App und Einrichtungs-Assistent. Umschalten im Assistenten, im Studio (Design → Sprache) oder per Rechtsklick aufs Widget.
- Kommentar des Tages ab Werk an, Quelle „Automatisch“: lokale KI (Ollama), wenn installiert, sonst Spruch-Bibliothek ohne KI und ohne Internet.
- Spruch-Bibliothek fast verdoppelt: 111 Wetter-, 18 Gaming- und 18 Musik-Sprüche, jeweils deutsch und englisch.
- Mikrofon auf der Uhr: kleines Abzeichen (grüner Kreis = an, roter Kreis = stumm) statt breitem Balken; Platz je Seite so gewählt, dass nichts verdeckt wird.
- Widget: linke Spalte breiter, Temperatur und Niederschlag laufen nicht mehr über die Spaltentrenner.
- Anleitung: https://claude.ai/artifact/K8CKkv2CHyZtU5Joiym2cJ

Frühere Test-Setups (24.09.: 1.0.0, 23.11.: 1.1.0) liegen in `dist_setup\Vorabversionen\` und gelten als Vorabversionen.
