#!/usr/bin/env bash
# Despliega el analista en la caja de la impresora (root@100.114.68.63 por Tailscale).
# Uso: ./instalar.sh            -> copia el código y las unidades (el timer NO se activa)
#      ./instalar.sh --timer    -> además activa el timer (cada ~12 min, tras cada barrido)
# La clave de Gemini se copia del .env de Delta una sola vez, sin imprimirla.
set -euo pipefail
cd "$(dirname "$0")"
CAJA="${CAJA:-root@100.114.68.63}"
DEST=/home/Jose/analista

ssh "$CAJA" "install -d -o Jose -g Jose $DEST $DEST/informes"
scp -q analista.py test_analista.py "$CAJA:$DEST/"
scp -q analista.service analista.timer "$CAJA:/etc/systemd/system/"
ssh "$CAJA" "chown Jose:Jose $DEST/*.py && systemctl daemon-reload"

if ! ssh "$CAJA" "test -s $DEST/.env"; then
  CLAVE=$(grep -m1 -E '^(export )?GEMINI_API_KEY=' ../.env | cut -d= -f2- | tr -d "'\"" || true)
  [ -n "$CLAVE" ] || { echo "No hay GEMINI_API_KEY en ../.env" >&2; exit 1; }
  printf 'GEMINI_API_KEY=%s\n' "$CLAVE" | ssh "$CAJA" "umask 077; cat > $DEST/.env; chown Jose:Jose $DEST/.env; chmod 600 $DEST/.env"
  echo ".env creado en la caja (chmod 600)"
fi

if [ "${1:-}" = "--timer" ]; then
  ssh "$CAJA" "systemctl enable --now analista.timer && systemctl list-timers analista.timer --no-pager"
fi
echo "Instalado en $DEST"
