@echo off
rem Alle WinRT-Pakete gemeinsam auf denselben Stand bringen (gemischte Versionen -> "_C_API"-Fehler, Musik geht nicht)
py -m pip uninstall -y winsdk
py -m pip install --upgrade pip
py -m pip install --upgrade winrt-runtime winrt-Windows.Foundation winrt-Windows.Foundation.Collections winrt-Windows.Media.Control winrt-Windows.Storage.Streams winrt-Windows.Devices.Geolocation sgp4
echo.
echo Fertig. Jetzt im SmartClock Studio auf "Neu starten" klicken.
pause
