#!/usr/bin/env bash
# Descarga los modelos que no van en git. Sin argumentos: la palabra de activación (Vosk en español, ~38 MB).
# Con --vision: además los de la función de visión (MediaPipe, ~18 MB). Lo ya descargado no se repite.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
mkdir -p modelos
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

VOSK=vosk-model-small-es-0.42
if [ ! -f "modelos/$VOSK/am/final.mdl" ]; then
  echo "Descargando $VOSK…"
  curl -fL --retry 3 -o "$tmp/vosk.zip" "https://alphacephei.com/vosk/models/$VOSK.zip"
  python3 -I -m zipfile -e "$tmp/vosk.zip" "$tmp/x"
  rm -rf "modelos/$VOSK"
  mv "$tmp/x/$VOSK" modelos/
fi
echo "OK: modelos/$VOSK"

if [ "${1:-}" = "--vision" ]; then
  mkdir -p modelos/vision
  B=https://storage.googleapis.com/mediapipe-models
  for ruta in face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite \
              face_landmarker/face_landmarker/float16/1/face_landmarker.task \
              gesture_recognizer/gesture_recognizer/float16/1/gesture_recognizer.task \
              pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task; do
    f="modelos/vision/${ruta##*/}"
    [ -s "$f" ] || { curl -fL --retry 3 -o "$tmp/m" "$B/$ruta" && mv "$tmp/m" "$f"; }
    echo "OK: $f"
  done
fi
