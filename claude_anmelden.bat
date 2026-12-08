@echo off
chcp 65001 >nul
rem Einmalig: Claude Code anmelden (nutzt das Claude Code aus der Desktop-App, neueste Version)
set "CC="
for /f "delims=" %%F in ('dir /b /s /o:d "%APPDATA%\Claude\claude-code\claude.exe" 2^>nul') do set "CC=%%F"
if not defined CC (
  echo Claude Code nicht gefunden. Ist die Claude-Desktop-App installiert?
  pause
  exit /b 1
)
cd /d "%~dp0cache"
echo Gleich oeffnet sich Claude Code. Dort /login eingeben, im Browser bestaetigen,
echo dann "hallo" schicken und mit /exit beenden. Das ist nur einmal noetig.
echo.
"%CC%"
