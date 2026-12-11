#!/bin/sh
# Graba la pantalla con la voz de Delta y la tuya. Ctrl+C para parar.
# Uso: video/grabar.sh           graba la última pantalla elegida
#      video/grabar.sh elegir    KDE vuelve a preguntar qué pantalla
# Pistas de audio: 1 mezcla, 2 solo micro (sin eco), 3 solo sonido del PC.
SALIDA="$(xdg-user-dir VIDEOS)/deltaos-$(date +%Y%m%d-%H%M%S).mp4"
RECORDAR=yes; [ "$1" = elegir ] && RECORDAR=no
# Flatpak no pasa el Ctrl+C al grabador: hay que mandárselo para que cierre bien el MP4.
parar() { pkill -INT -f "^gpu-screen-recorder .*$SALIDA"; }
trap parar INT TERM HUP
echo "Grabando en $SALIDA — Ctrl+C para parar"
flatpak run --command=gpu-screen-recorder com.dec05eba.gpu_screen_recorder \
  -w portal -restore-portal-session $RECORDAR -f 60 -q very_high -ac aac \
  -a "default_output|echo-cancel-source" -a echo-cancel-source -a default_output \
  -o "$SALIDA" &
while kill -0 $! 2>/dev/null; do wait $!; done
echo "Guardado: $SALIDA"
