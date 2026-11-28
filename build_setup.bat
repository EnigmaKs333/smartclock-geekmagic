@echo off
rem ============================================================
rem  SmartClock: EXE + Setup bauen (Doppelklick genuegt)
rem  Ergebnis: dist_setup\SmartClock_Setup_<version>.exe
rem  Protokoll: build_log.txt
rem ============================================================
setlocal
cd /d "%~dp0"
set LOG=%~dp0build_log.txt
set /p VERSION=<packaging\version.txt
echo SmartClock Build %VERSION% - %date% %time% > "%LOG%"

echo [1/5] Python-Pakete installieren ... (kann 1-3 Minuten dauern)
py -m pip install --upgrade pip >> "%LOG%" 2>&1
py -m pip install --upgrade pyinstaller "customtkinter==5.2.2" pillow requests psutil nvidia-ml-py pycaw comtypes winrt-runtime winrt-Windows.Foundation winrt-Windows.Foundation.Collections winrt-Windows.Media.Control winrt-Windows.Storage.Streams winrt-Windows.Devices.Geolocation sgp4 hidapi >> "%LOG%" 2>&1
if errorlevel 1 goto fehler

echo [2/5] Icon und Studio-Modul vorbereiten ...
py packaging\make_icon.py >> "%LOG%" 2>&1
if errorlevel 1 goto fehler
if not exist packaging\_tmp mkdir packaging\_tmp
copy /y SmartClock_Settings.pyw packaging\_tmp\smartclock_studio.py >> "%LOG%" 2>&1
copy /y SmartClock_Widget.pyw packaging\_tmp\smartclock_widget.py >> "%LOG%" 2>&1

echo [3/5] EXE bauen (PyInstaller) ...
py -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\SmartClock.spec >> "%LOG%" 2>&1
if errorlevel 1 goto fehler
if not exist dist\SmartClock\SmartClock.exe goto fehler

echo [4/5] Inno Setup suchen ...
set ISCC=
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC (
  echo     Inno Setup fehlt - wird per winget installiert ...
  winget install --id JRSoftware.InnoSetup -e --silent --accept-package-agreements --accept-source-agreements >> "%LOG%" 2>&1
  if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
  if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
)
if not defined ISCC (
  echo.
  echo  Inno Setup nicht gefunden. Bitte von https://jrsoftware.org/isdl.php installieren
  echo  und build_setup.bat erneut starten. Die EXE liegt schon unter dist\SmartClock\.
  goto ende
)

echo [5/5] Setup-Datei erstellen ...
"%ISCC%" /DAppVersion=%VERSION% packaging\SmartClock.iss >> "%LOG%" 2>&1
if errorlevel 1 goto fehler

echo.
echo  FERTIG:  dist_setup\SmartClock_Setup_%VERSION%.exe
echo.
explorer dist_setup
goto ende

:fehler
echo.
echo  FEHLER - Details stehen in build_log.txt (letzte Zeilen):
powershell -NoProfile -Command "Get-Content -Tail 25 '%LOG%'"
:ende
pause
