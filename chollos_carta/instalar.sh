#!/usr/bin/env bash
# Despliega las búsquedas «a la carta» en la caja de la impresora (root@192.168.0.102).
# Instala el script y un timer ligero (cada 5 min mira qué búsquedas han vencido). No toca deal_hunter ni watches.json.
set -euo pipefail
CAJA="${CAJA:-root@192.168.0.102}"
D="/home/Jose/wallapop-scraper"
AQUI="$(cd "$(dirname "$0")" && pwd)"
ssh -o BatchMode=yes "$CAJA" "cat > $D/a_la_carta.py && chown Jose:Jose $D/a_la_carta.py && chmod 755 $D/a_la_carta.py" < "$AQUI/a_la_carta.py"
ssh -o BatchMode=yes "$CAJA" 'bash -s' <<'REMOTO'
cat > /etc/systemd/system/a-la-carta.service <<'U'
[Unit]
Description=Chollos a la carta (las que se piden desde el deck)
[Service]
Type=oneshot
User=Jose
WorkingDirectory=/home/Jose/wallapop-scraper
ExecStart=/home/Jose/wallapop-scraper/venv/bin/python /home/Jose/wallapop-scraper/a_la_carta.py debidas
Nice=10
CPUWeight=20
MemoryMax=300M
NoNewPrivileges=true
PrivateTmp=true
TimeoutStartSec=600
U
cat > /etc/systemd/system/a-la-carta.timer <<'U'
[Unit]
Description=Mira cada 5 min qué búsquedas a la carta han vencido
[Timer]
OnBootSec=3min
OnUnitInactiveSec=5min
AccuracySec=30s
[Install]
WantedBy=timers.target
U
systemctl daemon-reload
systemctl enable --now a-la-carta.timer
systemctl list-timers a-la-carta.timer --no-pager
REMOTO
