# SmartClock unter Linux / Raspberry Pi – experimentell, Tester gesucht

> ⚠️ **Experimentell.** Getestet in einer Linux-Umgebung (Ubuntu, Python 3.12) gegen eine nachgebaute Uhr – noch **nicht auf einem echten Raspberry Pi**. Rückmeldungen (Modell, System, was klappt, was nicht) bitte als Issue.

Damit läuft SmartClock ohne Windows-PC, z. B. auf einem Raspberry Pi rund um die Uhr. Empfohlen: **Raspberry Pi 3, 4 oder 5** mit Raspberry Pi OS (ein Pi Zero ist zu langsam).

## Was geht – was nicht
| Funktion | Linux / Pi |
|---|---|
| Uhr-Seiten: Wetter, Unwetter, Pollen, Regenalarm, Mond, Himmel, Sonnensystem, Spiele-Angebote, Kommentar | ✓ |
| Stream-Firmware und klassische Firmware, Uhr-Suche, Firmware-Erkennung | ✓ |
| Musik „Now Playing“ (über `playerctl`, z. B. Spotify, VLC, Browser auf demselben Gerät) | ✓ |
| Autostart beim Hochfahren | ✓ (systemd) |
| Desktop-Widget, Studio-App | ✗ (Einstellungen per Terminal-Einrichtung bzw. in `geekmagic_app_config.json`) |
| Gaming (FPS, Grafikkarte), Mikrofon-Anzeige, WhatsApp/Instagram-Meldungen, Ortung | ✗ (Windows-Funktionen) |

## Installation
```bash
git clone https://github.com/EnigmaKs333/smartclock-geekmagic.git
cd smartclock-geekmagic
bash install_linux.sh
```
Das Skript installiert Python-Pakete in `.venv`, fragt im Terminal Sprache, Ort und Uhr ab und richtet den Autostart ein.

## Bedienung
- Status: `systemctl --user status smartclock`
- Protokoll: `tail -f smartclock_debug.log`
- Neu einrichten: `.venv/bin/python setup_console.py`, danach `systemctl --user restart smartclock`
- Stoppen / Autostart aus: `systemctl --user stop smartclock` / `systemctl --user disable smartclock`
- Ohne systemd: `.venv/bin/python smartclock_start.py`

## Tipp
Mit der **Stream-Firmware** (`firmware/smartclock-stream`) zeigt die Uhr Uhrzeit und Wetter auch, wenn der Pi aus ist.

---

**English:** Experimental Linux / Raspberry Pi version (tested on Ubuntu against a simulated clock, not yet on real Pi hardware – testers welcome). Clock pages, weather, deals, stream firmware and music via `playerctl` work; the desktop widget, Studio app and Windows-only features (gaming, microphone, notifications) don't. Install with `bash install_linux.sh` (Python venv, terminal setup, systemd user service).
