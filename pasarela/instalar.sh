#!/bin/bash
# Despliega la pasarela en la caja de la impresora (un Linux con systemd). Se ejecuta desde el PC.
# Requisito previo, una sola vez en la caja: tailscale instalado y `tailscale up --hostname=delta --accept-dns=false`
# Para /camara: /etc/delta-pasarela.env (chmod 600) con DUENO=<login de Tailscale del dueño> (sin él, /camara da 403).
# (--accept-dns=false: la caja es el DNS de la casa con Pi-hole y Tailscale no debe tocarle el resolv.conf).
set -e
cd "$(dirname "$0")"
CAJA="${CAJA:-$(cd .. && python3 -c 'import config; print(config.dato("caja_ssh"))')}"
[ -n "$CAJA" ] || { echo "Falta la caja: ponla en Configuración → Caja auxiliar, o CAJA=usuario@ip $0"; exit 1; }
PC_IP="$(tailscale ip -4 | head -1)"
PC_HOST="$(cd .. && python3 -c 'import config; print(config.dato("dominio_tailscale"))')"
[[ "$PC_IP" =~ ^[0-9.]+$ && "$PC_HOST" =~ ^[A-Za-z0-9.-]+$ ]] || { echo "Falta Tailscale en este PC o el dominio en Configuración → Delta en el móvil"; exit 1; }
ssh "$CAJA" 'mkdir -p /opt/delta-pasarela/iconos'
scp -q pasarela.py index.html camara.html hls.light.min.js hls.LICENSE manifest.webmanifest "$CAJA:/opt/delta-pasarela/"
scp -q iconos/*.png "$CAJA:/opt/delta-pasarela/iconos/"
scp -q delta-pasarela.service "$CAJA:/etc/systemd/system/"
ssh "$CAJA" "mkdir -p /etc/systemd/system/delta-pasarela.service.d && printf '[Service]\\nEnvironment=PC_IP=%s\\nEnvironment=PC_HOST=%s\\n' $PC_IP $PC_HOST > /etc/systemd/system/delta-pasarela.service.d/pc.conf"
ssh "$CAJA" 'systemctl daemon-reload && systemctl enable delta-pasarela && systemctl restart delta-pasarela && tailscale serve --bg 7890'
