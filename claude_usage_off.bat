@echo off
chcp 65001 >nul
rem Claude-Verbrauch: Statuszeile wieder austragen (vorherige Statuszeile kommt zurueck)
cd /d "%~dp0"
py claude_usage.py --uninstall
pause
