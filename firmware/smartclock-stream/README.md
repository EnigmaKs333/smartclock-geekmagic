# SmartClock Stream-Firmware 1.4.0

Eigene, offene Firmware für die **GeekMagic SmallTV Ultra** (ESP8266 / ESP-12F, 4 MB Flash, ST7789 240 × 240). Der PC zeichnet alle Seiten und schickt sie live zur Uhr. SmartClock erkennt die Firmware von selbst und stellt die Betriebsart passend ein.

> **Getestet** auf einer SmallTV Ultra (vorher Firmware „SmartClock Control“ 2.2.4, Update per WLAN). Flashen trotzdem auf eigene Verantwortung: Startet eine Uhr nicht mehr, hilft nur ein USB-Seriell-Adapter.

## Was sie kann
- **WLAN, das von selbst wiederkommt:** Kanäle 1–13, beim Start 60 s Geduld, danach Einrichtungs-Hotspot *und* alle 30 s weitere Versuche mit dem gespeicherten WLAN; im Betrieb automatische Wiederverbindung, nach 5 min ohne WLAN Neustart.
- **Einrichtung per QR-Code** auf dem Display, aufgeräumtes Portal, danach „Verbunden!“ mit IP und QR-Code zur Einstellungsseite.
- **Einstellungsseite** `http://<IP>/`: Status (PC verbunden, WLAN, Signal, Kanal, Abbrüche mit Grund), Helligkeit zum Testen, Bild drehen, Ersatzuhr-Zeit, Protokoll, Neustart, *WLAN neu einrichten* (altes WLAN bleibt), *WLAN vergessen* (zum Weitergeben), Firmware-Update.
- **Deutsch / Englisch** (Display, Seiten, Protokoll); SmartClock übernimmt die Sprache automatisch.
- **Ohne PC:** eigene Uhr mit Datum und **Wetter** (Open-Meteo, alle 15 min; den Ort – auf ca. 1 km gerundet – gibt SmartClock weiter).
- Live-Bild: nur geänderte Bereiche per TCP-Port 7777, Fotos als JPEG; nichts wird in den Flash geschrieben.
- Die Firmware-Datei enthält **keine WLAN-Daten** – die liegen nur im Speicher der jeweiligen Uhr.

## Einrichtung in 3 Schritten
1. **Flashen:** Auf der Weboberfläche der Uhr den Punkt *Firmware-Update / OTA / Update* öffnen und `smartclock-stream-v1.4.0.bin` hochladen (Strom nicht trennen, Neustart nach ca. 30 s).
2. **WLAN:** QR-Code auf dem Display mit der Handykamera scannen (oder mit `SmartClock-Setup` verbinden), die Seite öffnet sich (sonst `192.168.4.1`): *Configure WiFi* → WLAN → Passwort → *Save*.
3. **PC:** In SmartClock (Einrichtungs-Assistent oder Studio → Gerät & Energie) **„Im Netz suchen“**. Fertig – die Betriebsart stellt sich selbst ein.

Tipp: Der Uhr im Router eine feste IP geben.

## Zurück zur vorherigen Firmware
Über `http://<IP>/update` die gewünschte `.bin` hochladen, z. B. die Original-Firmware von [GeekMagicClock/smalltv-ultra](https://github.com/GeekMagicClock/smalltv-ultra). SmartClock erkennt den Wechsel wieder selbst.

## Selbst bauen
[PlatformIO](https://platformio.org): im Ordner `pio run` (unter Windows auch `build_firmware.bat`). Ergebnis: `.pio/build/smalltv_ultra/firmware.bin`. Einstellungen in `platformio.ini`.

Pin-Belegung: MOSI 13, SCLK 14, DC 0, RST 2, Hintergrundlicht 5 (LOW-aktiv), SPI-Modus 3.

## Schnittstellen
`/status` (JSON), `/log`, `/set?brt=0..100`, `/config?rotation=0..3&invert=0|1&bl_low=0|1&fallback=s&lang=de|en&lat=..&lon=..` (`lat=0&lon=0` = Wetter aus), `/wifisetup`, `/wififorget`, `/reboot`, `/update`.

**Sicherheit:** Einstellungsseite und Update haben kein Passwort – jeder im selben WLAN kann sie aufrufen. Der Einrichtungs-Hotspot ist offen.

---

## English
Open firmware for the GeekMagic SmallTV Ultra. The PC renders all pages and streams them to the clock; SmartClock detects the firmware automatically. Features: self-healing Wi-Fi (channels 1–13, hotspot plus background retries), QR-code setup, a settings page (status, rotation, log, re-setup, forget Wi-Fi, update), German/English, and a stand-alone clock with **weather** (Open-Meteo) when the PC is off. Flash `smartclock-stream-v1.4.0.bin` via the clock's update page, scan the QR code to join Wi-Fi, then click “Search network” in SmartClock. Tested on one SmallTV Ultra; flash at your own risk (a USB serial adapter is the fallback). Build with PlatformIO (`pio run`).

Lizenz / License: MIT (siehe `LICENSE` im Hauptordner). Bibliotheken: TFT_eSPI (Bodmer), TJpg_Decoder (Bodmer), WiFiManager (tzapu), QRCode (Richard Moore), ESP8266 Arduino Core.
