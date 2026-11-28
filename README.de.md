# SmartClock für GeekMagic SmallTV

[English](README.md) · **Deutsch** · [Projektseite](https://enigmaks333.github.io/smartclock-geekmagic/)

SmartClock macht aus der kleinen WLAN-Uhr **GeekMagic SmallTV Ultra** (240 × 240 Pixel) ein Infodisplay, das komplett von einem Windows-PC gesteuert wird – ohne Home Assistant und ohne Cloud-Konto. Ein Python-Programm zeichnet die Seiten auf dem PC und schickt sie per WLAN an die Uhr. Dazu gibt es ein Desktop-Widget und eine Einstellungs-App.

<table><tr><td>

### ⬇ Download

**[SmartClock_Setup_Windows.exe](../../releases/latest/download/SmartClock_Setup_Windows.exe)** – Windows 10/11, kostenlos und Open Source

1. Setup herunterladen und starten.
2. Zeigt Windows *„Der Computer wurde durch Windows geschützt“*: **Weitere Informationen → Trotzdem ausführen** (das Setup ist nicht signiert).
3. Ein Assistent fragt Sprache, Ort und deine Uhr ab – ohne Uhr einfach **„nur das Desktop-Widget“** wählen.

Alle Dateien, die Uhr-Firmware und ältere Versionen: **[Releases](../../releases/latest)**

</td></tr></table>

## So sieht's aus

![Seiten auf der Uhr: Wetter jetzt und heute, Regenalarm, Pollen, Musik, Gaming, Gratisspiele, Mond](docs/screenshots/clock_pages.png)

*Einige Seiten der Uhr (240 × 240 Pixel), hier mit Beispieldaten.*

<table><tr>
<td width="68%"><img src="docs/screenshots/studio.png" alt="SmartClock Studio – Einstellungen mit Live-Vorschau"><br><sub>SmartClock Studio: Einstellungen mit Live-Vorschau der Uhr</sub></td>
<td width="32%"><img src="docs/screenshots/clock_settings_page.png" alt="Einstellungsseite der Stream-Firmware am Handy"><br><sub>Einstellungsseite der Stream-Firmware (am Handy)</sub></td>
</tr></table>

## Nur das Desktop-Widget

Auch ohne GeekMagic-Uhr nützlich: eine schlanke Leiste für den Windows-Desktop mit Wetter, Niederschlagsradar, Himmel, Spiele-Angeboten, Webcams und CPU-/GPU-Temperatur (beim Spielen FPS). Mit Reitern aufklappbar, auf eine Zeile minimierbar, zehn Farbschemata. Im Setup einfach **„Nein – nur das Desktop-Widget“** wählen.

![Desktop-Widget: Wetter, Vorhersage, Sonnensystem](docs/screenshots/widget.png)

<table><tr>
<td width="62%"><img src="docs/screenshots/widget_sky.png" alt="Aufgeklappter Reiter Himmel"><br><sub>Aufgeklappt: Reiter „Himmel“</sub></td>
<td width="38%"><img src="docs/screenshots/widget_mini.png" alt="Minimiertes Widget"><br><sub>Minimiert auf eine Zeile</sub></td>
</tr></table>

## Was es kann

**Auf der Uhr**
- Wetter Jetzt / Heute / Morgen mit eigenen Wetter-Icons, Regenalarm, Frost- und Glättehinweis, Sonnenzeiten
- Amtliche Unwetterwarnungen und Pollenflug des Deutschen Wetterdienstes (Region automatisch nach Ort)
- Musik „Now Playing“ mit Cover und Fortschritt (Spotify, Apple Music, Browser … über Windows)
- Gaming-Seiten mit Spielcover, Statistik, Pausen-Erinnerung und Wochenbilanz
- Mikrofon-Anzeige, Benachrichtigungen, Gratisspiele und Steam-Wunschliste
- Mondphase, Sonnensystem, Kommentar des Tages (lokale KI, Spruch-Bibliothek oder Claude)
- Abwesenheits- und Standby-Erkennung, automatische Suche der Uhr im Netz, Firmware wird selbst erkannt

**Desktop-Widget** mit Reitern für Wetter, Niederschlagsradar, Himmel, Spiele, Hinweise, Webcams und mehr; CPU-/GPU-Temperatur bzw. FPS in der Kopfzeile, Reiter ausblendbar, auf die Kopfzeile minimierbar; zehn Farbschemata.

**SmartClock Studio** – Einstellungs-App mit Vorschau aller Uhrseiten und Einrichtungs-Assistent.

**Optional: lokale Wetterstation per USB.** Wer eine passende Station am PC hat (getestet: USB-Kennung 1130:0829), sieht Innen-/Außenwerte, Luftdruck mit Trend und 24-Stunden-Kurve. Ohne Station ändert sich nichts.

Alles auf Deutsch und Englisch.

## Voraussetzungen

- Windows 10 oder 11
- GeekMagic SmallTV Ultra im selben WLAN
  - läuft mit der Original-Firmware von GeekMagic, mit „SmartClock Control“ 2.2.4 und mit der eigenen Stream-Firmware (siehe unten)
- Für die Skript-Fassung: Python 3.11 oder neuer
- **Linux / Raspberry Pi (experimentell, Tester gesucht):** siehe [LINUX.md](LINUX.md) – Uhr-Seiten, Wetter und Musik laufen, Widget und Windows-Funktionen nicht. macOS: noch nicht unterstützt.

## Installation

**Mit Setup:** siehe [Download](#-download) oben.

**Als Skript:**
```
py -m pip install "customtkinter==5.2.2" pillow requests psutil nvidia-ml-py pycaw comtypes sgp4 hidapi
install_winrt_media_deps.bat
py smartclock_start.py
```
Die Einstellungen öffnest du mit `SmartClock_Settings.pyw`, das Widget mit `SmartClock_Widget.pyw`, den Einrichtungs-Assistenten mit `setup_wizard.py`. Ein eigenes Setup baust du mit `build_setup.bat` (braucht PyInstaller und Inno Setup). Autostart ein/aus: `autostart_on.bat` / `autostart_off.bat`.

## Firmware der Uhr

SmartClock spricht die Uhr über ihre normale Weboberfläche an (Bild hochladen, Bild anzeigen, Helligkeit). Das funktioniert mit der Original-Firmware von GeekMagic, erhältlich unter [GeekMagicClock/smalltv-ultra](https://github.com/GeekMagicClock/smalltv-ultra).

Entwickelt wurde das Projekt mit der Firmware „SmartClock Control“ 2.2.4. Sie stammt nicht von mir, ihr Urheber ist derzeit nicht bekannt. Deshalb liegt sie hier nicht bei. Sobald der Urheber feststeht, wird er hier genannt.

**Eigene Stream-Firmware (optional):** Unter [`firmware/smartclock-stream`](firmware/smartclock-stream) liegt eine eigene, offene Firmware (Quelltext; die fertige `.bin` hängt am Release und liegt dem Setup bei). Mit ihr streamt der PC das Bild live zur Uhr. Dazu kommen: WLAN, das sich nach Ausfällen selbst wieder verbindet, Einrichtung per QR-Code, eine Einstellungsseite auf der Uhr, Deutsch/Englisch und Wetter auch bei ausgeschaltetem PC. Getestet auf einer SmallTV Ultra; Flashen auf eigene Verantwortung (Rettung notfalls per USB-Seriell-Adapter). SmartClock erkennt die Firmware selbst – der Einrichtungs-Assistent erklärt den optionalen Umstieg.

## Datenschutz

Im Code stehen keine persönlichen Daten. Ort, Uhr-IP, Konten und Projekte liegen nur in den lokalen Dateien `geekmagic_app_config.json`, `widget_config.json` und `studio_links.json`. Diese sind per `.gitignore` vom Repository ausgeschlossen.

## Datenquellen und Dank

- Wetter, Luftqualität und Ortssuche: [Open-Meteo](https://open-meteo.com) (CC BY 4.0)
- Pollenflug und Niederschlagsradar: Deutscher Wetterdienst ([opendata.dwd.de](https://opendata.dwd.de)), Quelle: DWD
- Unwetterwarnungen: [Bright Sky](https://brightsky.dev), Daten des Deutschen Wetterdienstes
- Ortsnamen: [Nominatim](https://nominatim.openstreetmap.org), © OpenStreetMap-Mitwirkende (ODbL)
- ISS-Bahndaten: [CelesTrak](https://celestrak.org); Weltraumwetter: NOAA SWPC; Sonnenbilder: NASA SDO und SOHO
- Webcams: [foto-webcam.eu](https://www.foto-webcam.eu), Bilder der jeweiligen Betreiber
- Spiele-Angebote: Steam, Epic Games Store, GOG, CheapShark, Prime Gaming
- Optional: Spotify Web API (Cover), Anthropic Claude API oder Ollama (Kommentar)
- Bibliotheken: Pillow, requests, CustomTkinter, psutil, pycaw, comtypes, nvidia-ml-py, sgp4, hidapi, Python/WinRT

GeekMagic, SmallTV, Steam, Epic Games, Spotify, Claude und alle anderen genannten Namen sind Marken ihrer jeweiligen Inhaber. Dieses Projekt ist mit keinem dieser Unternehmen verbunden. Die Uhr selbst stammt von **GeekMagic**.

## Entstehung

SmartClock ist „vibe-coded“: Der Code entstand im Gespräch mit einer KI (Claude von Anthropic). Idee, Funktionswünsche, Tests und Entscheidungen stammen von EnigmaKs333.

## Lizenz

MIT – siehe [LICENSE](LICENSE).
