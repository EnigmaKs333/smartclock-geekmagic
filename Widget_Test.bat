@echo off
cd /d "%~dp0"
echo Starte das Desktop-Widget mit Konsole - Fehler erscheinen hier.
python SmartClock_Widget.pyw
echo.
echo Widget beendet (Code %errorlevel%). Bitte dieses Fenster abfotografieren oder Text kopieren.
pause
