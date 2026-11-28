@echo off
rem SmartClock bei jeder Windows-Anmeldung automatisch starten (30 s verzoegert)
cd /d "%~dp0"
py smartclock_autostart.py on 30
pause
