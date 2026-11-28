#!/usr/bin/env bash
# SmartClock – Installation fuer Linux / Raspberry Pi (EXPERIMENTELL – Tester gesucht)
# Aufruf im SmartClock-Ordner:  bash install_linux.sh
# Richtet ein: Python-Umgebung (.venv), Pakete, Einrichtung im Terminal, Autostart als systemd-Benutzerdienst.
set -euo pipefail
cd "$(dirname "$0")"
DIR="$(pwd)"
echo "== SmartClock fuer Linux / Raspberry Pi (experimentell) =="

if ! command -v python3 >/dev/null; then echo "python3 fehlt (sudo apt install python3)"; exit 1; fi
python3 - <<'PY' || { echo "Python 3.9 oder neuer noetig."; exit 1; }
import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)
PY

if command -v apt-get >/dev/null; then
  echo "-> Systempakete (python3-venv, Schriften, playerctl fuer Musik) ..."
  sudo apt-get install -y python3-venv python3-pip fonts-dejavu-core playerctl || echo "   (Systempakete teilweise nicht installiert – weiter)"
fi

echo "-> Python-Umgebung .venv ..."
python3 -m venv .venv
.venv/bin/pip install --upgrade pip >/dev/null
.venv/bin/pip install pillow requests psutil sgp4

if [ ! -f geekmagic_app_config.json ]; then
  .venv/bin/python setup_console.py
else
  echo "-> Einstellungen vorhanden (geekmagic_app_config.json) – Einrichtung erneut: .venv/bin/python setup_console.py"
fi

if command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1; then
  echo "-> Autostart (systemd-Benutzerdienst smartclock) ..."
  mkdir -p "$HOME/.config/systemd/user"
  cat > "$HOME/.config/systemd/user/smartclock.service" <<UNIT
[Unit]
Description=SmartClock fuer GeekMagic SmallTV
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=$DIR
ExecStart=$DIR/.venv/bin/python $DIR/smartclock_start.py
Restart=always
RestartSec=10
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
UNIT
  systemctl --user daemon-reload
  systemctl --user enable --now smartclock.service
  # ohne Anmeldung starten (z. B. Pi ohne Bildschirm)
  sudo loginctl enable-linger "$USER" 2>/dev/null || echo "   Hinweis: 'sudo loginctl enable-linger $USER' fuer Start ohne Anmeldung"
  echo
  echo "Fertig. Status:   systemctl --user status smartclock"
  echo "        Protokoll: tail -f $DIR/smartclock_debug.log"
  echo "        Stoppen:   systemctl --user stop smartclock   |  Autostart aus: systemctl --user disable smartclock"
else
  echo
  echo "Kein systemd gefunden – von Hand starten:  $DIR/.venv/bin/python $DIR/smartclock_start.py"
fi
