#!/bin/bash
# Despliega el puente de la GoPro en la caja de la impresora (un Linux con systemd). Se ejecuta desde el PC.
# Requisitos previos, una sola vez en la caja: adaptador WiFi USB (RTL8188EU) y /etc/netplan/40-gopro.yaml con la
# red GOPRO-BP-… (IP fija 10.5.5.100/24, sin rutas ni DNS) y /etc/delta-gopro.env (chmod 600) con GOPRO_PW=<clave WiFi>.
set -e
cd "$(dirname "$0")"
CAJA="${CAJA:-$(cd .. && python3 -c 'import config; print(config.dato("caja_ssh"))')}"
[ -n "$CAJA" ] || { echo "Falta la caja: ponla en Configuración → Caja auxiliar, o CAJA=usuario@ip $0"; exit 1; }
ssh "$CAJA" 'mkdir -p /opt/delta-pasarela'
scp -q gopro_puente.py "$CAJA:/opt/delta-pasarela/"
scp -q delta-gopro.service "$CAJA:/etc/systemd/system/"
ssh "$CAJA" 'systemctl daemon-reload && systemctl enable delta-gopro && systemctl restart delta-gopro'
