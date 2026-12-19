@echo off
chcp 65001 >nul
rem Claude-Verbrauch: SmartClock als Statuszeile in Claude Code eintragen (eigene Statuszeile bleibt sichtbar)
cd /d "%~dp0"
echo Trage SmartClock als Statuszeile in Claude Code ein ...
py claude_usage.py --install
echo.
py claude_usage.py --status
echo.
echo Jetzt Claude Code oeffnen (oder neu starten) und eine Nachricht schicken.
echo Dann diese Datei noch einmal starten: unten muessen Session und Woche stehen.
echo Dauer-Modus: Studio - Seiten - Claude-Verbrauch - "Uhr bleibt auf dieser Seite".
pause
