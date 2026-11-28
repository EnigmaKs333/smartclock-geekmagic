# SmartClock for GeekMagic SmallTV

**English** · [Deutsch](README.de.md) · [Project page](https://enigmaks333.github.io/smartclock-geekmagic/)

SmartClock turns the small Wi-Fi clock **GeekMagic SmallTV Ultra** (240 × 240 px) into an info display that is driven entirely from a Windows PC – no Home Assistant, no cloud account. A Python program draws the pages on the PC and sends them to the clock over Wi-Fi. It also comes with a desktop widget and a settings app.

<table><tr><td>

### ⬇ Download

**[SmartClock_Setup_Windows.exe](../../releases/latest/download/SmartClock_Setup_Windows.exe)** – Windows 10/11, free and open source

1. Download and start the setup.
2. If Windows shows *“Windows protected your PC”*: click **More info → Run anyway** (the setup is not code-signed).
3. An assistant asks for language, location and your clock – or choose **“desktop widget only”** if you have no clock.

All files, the clock firmware and older versions: **[Releases](../../releases/latest)**

</td></tr></table>

## Screenshots

![Pages on the clock: weather now and today, rain alarm, pollen, music, gaming, free games, moon](docs/screenshots/clock_pages.png)

*Some of the clock's pages (240 × 240 px), shown with sample data.*

<table><tr>
<td width="68%"><img src="docs/screenshots/studio.png" alt="SmartClock Studio – settings with live preview"><br><sub>SmartClock Studio: settings with a live preview of the clock</sub></td>
<td width="32%"><img src="docs/screenshots/clock_settings_page.png" alt="Settings page of the stream firmware on a phone"><br><sub>Settings page of the stream firmware (on a phone)</sub></td>
</tr></table>

## Desktop widget only

Useful even without a GeekMagic clock: a slim bar for the Windows desktop with weather, rain radar, sky, game deals, webcams and CPU/GPU temperature (FPS while gaming). Tabs fold out, it can be minimised to a single line, ten colour schemes. In the setup, simply choose **“No – desktop widget only”**.

![Desktop widget: weather, forecast, solar system](docs/screenshots/widget.png)

<table><tr>
<td width="62%"><img src="docs/screenshots/widget_sky.png" alt="Expanded “Sky” tab"><br><sub>Expanded: the “Sky” tab</sub></td>
<td width="38%"><img src="docs/screenshots/widget_mini.png" alt="Minimised widget"><br><sub>Minimised to one line</sub></td>
</tr></table>

## Features

**On the clock**
- Weather now / today / tomorrow with custom weather icons, rain alarm, frost and black-ice hints, sunrise and sunset
- Official severe-weather warnings and pollen forecast from the German Weather Service (region picked from your location)
- “Now Playing” with cover art and progress (Spotify, Apple Music, browser … via Windows)
- Gaming pages with game cover, statistics, break reminder and weekly summary
- Microphone indicator, notifications, free games and Steam wishlist
- Moon phase, solar system, quote of the day (local AI, built-in library or Claude)
- Away and standby detection, automatic search for the clock on the network, the clock's firmware is detected automatically

**Desktop widget** with tabs for weather, rain radar, sky, games, notes, webcams and more; CPU/GPU temperature or FPS in the header, tabs can be hidden, minimisable to the header; ten colour schemes.

**SmartClock Studio** – settings app with a preview of every clock page and a setup assistant.

**Optional: local USB weather station.** With a compatible station on the PC (tested: USB ID 1130:0829) you get indoor/outdoor values, air pressure with trend and a 24-hour chart. Without one, nothing changes.

Everything in English and German.

## Requirements

- Windows 10 or 11
- GeekMagic SmallTV Ultra on the same Wi-Fi
  - works with the original GeekMagic firmware, with “SmartClock Control” 2.2.4 and with the project's own stream firmware (see below)
- For the script version: Python 3.11 or newer
- **Linux / Raspberry Pi (experimental, testers welcome):** see [LINUX.md](LINUX.md) – clock pages, weather and music work; the widget and Windows-only features do not. macOS: not supported yet.

## Installation

**With the setup:** see [Download](#-download) above.

**As a script:**
```
py -m pip install "customtkinter==5.2.2" pillow requests psutil nvidia-ml-py pycaw comtypes sgp4 hidapi
install_winrt_media_deps.bat
py smartclock_start.py
```
Open the settings with `SmartClock_Settings.pyw`, the widget with `SmartClock_Widget.pyw`, the setup assistant with `setup_wizard.py`. Build your own setup with `build_setup.bat` (needs PyInstaller and Inno Setup). Autostart on/off: `autostart_on.bat` / `autostart_off.bat`.

## Clock firmware

SmartClock talks to the clock through its normal web interface (upload image, show image, brightness). This works with the original GeekMagic firmware, available at [GeekMagicClock/smalltv-ultra](https://github.com/GeekMagicClock/smalltv-ultra).

The project was developed with the firmware “SmartClock Control” 2.2.4. It is not mine and its author is currently unknown, so it is not included here. Once the author is known, they will be credited here.

**Own stream firmware (optional):** [`firmware/smartclock-stream`](firmware/smartclock-stream) contains an open firmware of this project (source code; the ready `.bin` is attached to the release and included in the setup). With it, the PC streams the picture live to the clock. It adds: Wi-Fi that reconnects by itself after outages, setup via QR code, a settings page on the clock, English/German and weather even while the PC is off. Tested on one SmallTV Ultra; flashing is at your own risk (recovery via USB-serial adapter if needed). SmartClock detects the firmware by itself – the setup assistant explains the optional switch.

## Privacy

The code contains no personal data. Location, clock IP, accounts and projects are stored only in the local files `geekmagic_app_config.json`, `widget_config.json` and `studio_links.json`, which are excluded from the repository via `.gitignore`.

## Data sources and credits

- Weather, air quality and place search: [Open-Meteo](https://open-meteo.com) (CC BY 4.0)
- Pollen and rain radar: German Weather Service ([opendata.dwd.de](https://opendata.dwd.de)), source: DWD
- Severe-weather warnings: [Bright Sky](https://brightsky.dev), data of the German Weather Service
- Place names: [Nominatim](https://nominatim.openstreetmap.org), © OpenStreetMap contributors (ODbL)
- ISS orbit data: [CelesTrak](https://celestrak.org); space weather: NOAA SWPC; sun images: NASA SDO and SOHO
- Webcams: [foto-webcam.eu](https://www.foto-webcam.eu), images by their respective operators
- Game deals: Steam, Epic Games Store, GOG, CheapShark, Prime Gaming
- Optional: Spotify Web API (covers), Anthropic Claude API or Ollama (quote of the day)
- Libraries: Pillow, requests, CustomTkinter, psutil, pycaw, comtypes, nvidia-ml-py, sgp4, hidapi, Python/WinRT

GeekMagic, SmallTV, Steam, Epic Games, Spotify, Claude and all other names mentioned are trademarks of their respective owners. This project is not affiliated with any of these companies. The clock itself is made by **GeekMagic**.

## How it was made

SmartClock is “vibe-coded”: the code was written in conversation with an AI (Claude by Anthropic). Idea, feature requests, testing and decisions by EnigmaKs333.

## License

MIT – see [LICENSE](LICENSE).
