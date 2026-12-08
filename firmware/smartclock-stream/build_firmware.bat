@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PIO=%USERPROFILE%\.platformio\penv\Scripts\platformio.exe"
if not exist "%PIO%" set "PIO=pio"
echo SmartClock Stream-Firmware 1.5.0 wird gebaut ...
echo (Beim ersten Mal laedt PlatformIO die ESP8266-Werkzeuge, das dauert ein paar Minuten.)
"%PIO%" run > build_log.txt 2>&1
if errorlevel 1 (
  echo.
  echo FEHLER beim Bauen - Details stehen in build_log.txt
  echo Sag Claude einfach Bescheid, es liest die Datei selbst.
  pause
  exit /b 1
)
copy /y ".pio\build\smalltv_ultra\firmware.bin" "smartclock-stream-v1.5.0.bin" >nul
echo.
echo Fertig: smartclock-stream-v1.5.0.bin
certutil -hashfile "smartclock-stream-v1.5.0.bin" MD5
pause
