#!/usr/bin/env bash
# Despliega las búsquedas «a la carta» en la caja auxiliar.
# Instala el script y un timer ligero (cada 5 min mira qué búsquedas han vencido). No toca deal_hunter ni watches.json.
set -euo pipefail
AQUI="$(cd "$(dirname "$0")" && pwd)"
dato() { (cd "$AQUI/.." && python3 -c 'import config, sys; print(config.dato(sys.argv[1]))' "$1"); }
CAJA="${CAJA:-$(dato caja_ssh)}"
D="${D:-$(dato caja_chollos)}"
[[ -n "$CAJA" && "$D" =~ ^/[A-Za-z0-9_./-]+$ ]] || { echo "Falta la caja o la carpeta de chollos en Configuración → Caja auxiliar"; exit 1; }
ssh -o BatchMode=yes "$CAJA" "cat > $D/a_la_carta.py && chown --reference=$D $D/a_la_carta.py && chmod 755 $D/a_la_carta.py" < "$AQUI/a_la_carta.py"
ssh -o BatchMode=yes "$CAJA" "D=$D bash -s" <<'REMOTO'
DUENO=$(stat -c %U "$D")
cat > /etc/systemd/system/a-la-carta.service <<U
[Unit]
Description=Chollos a la carta (las que se piden desde el deck)
[Service]
Type=oneshot
User=$DUENO
WorkingDirectory=$D
ExecStart=$D/venv/bin/python $D/a_la_carta.py debidas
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
