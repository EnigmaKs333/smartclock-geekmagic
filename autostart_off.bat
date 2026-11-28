@echo off
rem Autostart von SmartClock entfernen (laufendes Skript bleibt an)
cd /d "%~dp0"
py smartclock_autostart.py off
pause
