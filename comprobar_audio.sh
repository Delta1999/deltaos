#!/bin/bash
# Rutina de audio al arrancar Delta: deja la tarjeta como funcionaba el 2026-10-14 y avisa de lo que corrige.
# Se puede lanzar a mano: ./comprobar_audio.sh
# Por qué: el 2026-10-15 arrancó con perfil solo-HDMI (sin micro), Master apagado y ganancia del micro
# al máximo (+40 dB): no oía, luego oía ruido como voz y, por HDMI, se oía a sí mismo.

PERFIL=output:analog-stereo+input:analog-stereo   # altavoces + micro integrados: mismo reloj
# Ganancia analógica fija, la misma que ~/.local/bin/ally-mic-gain.sh (ROG Ally).
# Calibrable: subir BOOST si no te oye de lejos, bajar si oye la tele/ruido como voz.
BOOST=1
CAPTURA=44

log() { echo "🔊 audio: $*"; }
RECARGAR=0

# La tarjeta analógica se detecta (cambia con cada equipo): la primera PCI que ofrezca ese perfil.
read -r CARD N activo < <(LC_ALL=C pactl -f json list cards 2>/dev/null | python3 -c "
import json, sys
for c in json.load(sys.stdin):
    if c['name'].startswith('alsa_card.pci') and '$PERFIL' in c['profiles']:
        print(c['name'], c['properties']['alsa.card'], c['active_profile'])
        break")
if [ -z "$CARD" ]; then
  log "⚠️ SIN TARJETA analógica con micro: revisar a mano"
  exit 0
fi
MIC=alsa_input.${CARD#alsa_card.}.analog-stereo
if [ "$activo" != "$PERFIL" ]; then
  log "perfil «$activo» → $PERFIL"
  pactl set-card-profile "$CARD" "$PERFIL" && RECARGAR=1
  sleep 1
fi

# Va antes de tocar el mezclador: al reiniciar PipeWire, WirePlumber repone sus propias ganancias.
# La configuración del cancelador vive fuera del repo: al cambiar de equipo (2026-12-01) se perdió.
CONF="$HOME/.config/pipewire/pipewire.conf.d/50-delta-echo-cancel.conf"
if [ ! -e "$CONF" ]; then
  install -Dm644 "$(dirname "$(readlink -f "$0")")/pipewire/50-delta-echo-cancel.conf" "$CONF" \
    && log "faltaba la configuración del cancelador de eco → instalada" && RECARGAR=1
fi

# El cancelador cargado antes de que existiera el micro queda sordo: recargarlo.
# Ya no vale `pactl unload-module`: el cancelador no se carga a mano, lo trae PipeWire desde
# $CONF. Reiniciar PipeWire lo recarga desde ahí, enganchado al micro que ahora sí existe.
# Esto corre antes de arrancar Delta, así que no hay captura en curso que cortar.
if [ "$RECARGAR" = 1 ] || { pactl list short sources | grep -q echo-cancel-source && ! pw-link -l 2>/dev/null | grep -A1 "^$MIC:capture_FL" | grep -q echo-cancel-capture; }; then
  systemctl --user restart pipewire wireplumber pipewire-pulse 2>/dev/null
  sleep 3
  pw-link -l 2>/dev/null | grep -A1 "^$MIC:capture_FL" | grep -q echo-cancel-capture \
    && log "cancelador de eco recargado" \
    || log "⚠️ el cancelador NO se engancha al micro tras recargar: revisar a mano"
fi

# control ALSA, valor esperado, y cómo ponerlo
fijar() {
  local actual
  actual=$(amixer -c"$N" cget name="$1" 2>/dev/null | grep -oP ': values=\K.*')
  [ -n "$actual" ] || return 0   # este códec no tiene ese control
  if [ "$actual" != "$2" ]; then
    log "«$1» estaba en $actual → $2"
    amixer -c"$N" -q cset name="$1" "$2"
    CAMBIO=1
  fi
}
CAMBIO=0
fijar 'Internal Mic Boost Volume' "$BOOST,$BOOST"
fijar 'Capture Volume' "$CAPTURA,$CAPTURA"
fijar 'Capture Switch' 'on,on'
fijar 'Master Playback Switch' 'on'
fijar 'Speaker Playback Switch' 'on,on'
fijar 'PCM Playback Volume' '255,255'   # 0 dB; el 2026-10-15 arrancó a −51 dB y Delta casi no sonaba
fijar 'Digital Capture Volume' '60,60'  # 0 dB
[ "$(amixer -c"$N" cget name='Master Playback Volume' | grep -oP ': values=\K.*')" = 0 ] && { log "Master a 0 → 100%"; amixer -c"$N" -q sset Master 100%; CAMBIO=1; }
[ "$CAMBIO" = 1 ] && sudo -n alsactl store "$N" 2>/dev/null && log "estado del mezclador guardado"

pactl list short sources | grep -q "$MIC" || log "⚠️ SIN MICRO tras corregir el perfil: revisar a mano"

# El mute del sink es otra capa, por encima de ALSA: el 2026-10-27 el PC arrancó con el mezclador
# guardado en silencio, el script dejó los controles de ALSA bien y dijo «audio: OK», pero la salida
# seguía muda. Delta oía y contestaba, y el usuario no la oía.
if [ "$(pactl get-sink-mute @DEFAULT_SINK@ 2>/dev/null)" != "Mute: no" ]; then
  pactl set-sink-mute @DEFAULT_SINK@ 0 2>/dev/null \
    && log "la salida estaba silenciada → sonido restablecido" \
    || log "⚠️ la salida está silenciada y no he podido quitarlo: revisar a mano"
fi
VOL=$(pactl get-sink-volume @DEFAULT_SINK@ 2>/dev/null | grep -oP '^Volume:.*?\K[0-9]+(?=%)' | head -1)
if [ -n "$VOL" ] && [ "$VOL" -lt 20 ]; then
  pactl set-sink-volume @DEFAULT_SINK@ 70% 2>/dev/null && log "volumen de salida al $VOL% → 70%"
fi

exit 0
