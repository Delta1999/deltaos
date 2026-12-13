# Instalar DeltaOS (guía para Claude Code)

> Este documento lo sigue un asistente de programación (Claude Code) que instala DeltaOS en el ordenador de otra
> persona. La persona solo tiene que decir: «Lee INSTALAR.md e instálame DeltaOS paso a paso, comprobando cada paso
> antes de seguir.»

## Reglas para quien instala

- Un paso cada vez. No pases al siguiente hasta que la comprobación del actual salga bien; si falla, enséñale a la
  persona la salida, arregla la causa y repite la comprobación.
- Pide permiso antes de usar `sudo`, instalar paquetes del sistema, escribir en `/etc` o activar el arranque automático.
- Las claves las pega la persona en el fichero o en el panel. No las muestres, no las pongas en el chat ni en comandos.
- No hagas `git commit` ni `git push` en este repositorio: es la instalación de la persona.
- `CLAUDE.md` describe la máquina del autor (caja de la impresora, analista, pasarela…). Para instalar manda este documento.
- Habla en el idioma de la persona y explica en una línea qué hace cada paso.

## 0. Qué preguntar al empezar

1. ¿Qué nombre quiere para activarlo? (por defecto «Delta»; solo letras, mejor dos sílabas o más; una palabra en español).
2. ¿Tiene clave de la API de Gemini? Si no, la crea en <https://aistudio.google.com/apikey>. La voz en vivo tiene
   cuota y puede tener coste según su cuenta.
3. ¿Qué funciones quiere además del núcleo (voz y panel)? Léele la lista del paso 6.
4. ¿Micrófono y altavoces, o cascos?

## 1. Comprobar el sistema

```bash
cat /etc/os-release; echo "$XDG_SESSION_TYPE / $XDG_CURRENT_DESKTOP"; uname -m
pactl info | grep -i 'server name'
command -v rpm-ostree
```

Probado en: Bazzite (Fedora Kinoite, inmutable), KDE Plasma 6 en Wayland, PipeWire, x86_64.

| Resultado | Qué hacer |
|---|---|
| Fedora o derivada con KDE Plasma 6, Wayland y PipeWire | Seguir. |
| Otra distro Linux con KDE Plasma 6, Wayland y PipeWire | Seguir, avisando de que no está probado; adapta los nombres de paquetes. |
| GNOME, X11 u otro escritorio | Parar y explicarlo: ventanas, pantallas y ventana del panel dependen de KWin. Solo funcionarían la voz y el panel en un navegador (`./run.sh --sin-panel`). |
| Windows o macOS | No está soportado. No intentes portarlo sin que la persona lo pida sabiendo que es un desarrollo aparte. |

Si `rpm-ostree` existe, el sistema es inmutable: los paquetes van con `rpm-ostree install` y **piden reiniciar**
(o con Homebrew, sin reiniciar). Si no, `sudo dnf install`.

## 2. Programas del sistema

```bash
for c in parec paplay pactl wpctl pw-link amixer kscreen-doctor qdbus-qt6 kwriteconfig6 kreadconfig6 dbus-send \
         spectacle notify-send wl-copy wl-paste ffmpeg curl git kdotool chromium-browser mpv yt-dlp pgrep; do
  command -v "$c" >/dev/null || echo "FALTA $c"
done
/usr/bin/python3 -c 'import gi,cairo; gi.require_version("Gtk","4.0"); gi.require_version("WebKit","6.0")' && echo "gi OK"
```

| Programa | Paquete (Fedora) |
|---|---|
| `parec`, `paplay`, `pactl` | `pulseaudio-utils` |
| `wpctl` / `pw-link` / `amixer` | `wireplumber` / `pipewire-utils` / `alsa-utils` |
| `kscreen-doctor` / `qdbus-qt6` | `libkscreen` / `qt6-qttools` |
| `kwriteconfig6`, `kreadconfig6` / `dbus-send` | `kf6-kconfig` / `dbus-tools` |
| `spectacle`, `notify-send`, `wl-copy` | `spectacle`, `libnotify`, `wl-clipboard` |
| `pgrep` | `procps-ng` (no viene en instalaciones mínimas; sin él fallan las comprobaciones de arranque) |
| `ffmpeg`, `curl`, `git` | del mismo nombre (`ffmpeg-free` en Fedora sin RPM Fusion) |
| `mpv`, `yt-dlp` (función «Música») | del mismo nombre, o `brew install mpv yt-dlp` |
| `gi` en el Python del sistema | `python3-gobject python3-cairo gtk4 webkitgtk6.0` |
| `adb` (solo «Fire TV») / `kdeconnect-cli` (solo «Móvil») | `android-tools` / `kde-connect` |

- **`kdotool`**: prueba `dnf info kdotool`. Si no está en los repositorios, se instala en `~/.local/bin` desde
  <https://github.com/jinliu/kdotool> (versión publicada o `cargo install kdotool`).
- **`chromium-browser`**: `sudo dnf install chromium` lo trae. En un sistema inmutable se puede usar el flatpak
  `org.chromium.Chromium` (`flatpak install --user flathub org.chromium.Chromium`) con este envoltorio en
  `~/.local/bin/chromium-browser` (ejecutable):

  ```bash
  #!/bin/bash
  exec flatpak run --user --filesystem="$HOME/gemini-live-assistant" org.chromium.Chromium "$@"
  ```

**Comprobación:** repetir el bucle de arriba; no debe salir ningún `FALTA` de lo que vaya a usar y debe salir `gi OK`.

## 3. Código y dependencias de Python

El repositorio tiene que estar en `~/gemini-live-assistant` (hay partes que lo buscan ahí).

```bash
git clone https://github.com/Delta1999/deltaos ~/gemini-live-assistant   # si no está ya
cd ~/gemini-live-assistant
command -v uv || curl -LsSf https://astral.sh/uv/install.sh | sh          # o: brew install uv
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

Nunca `pip install` en el Python del sistema. Ocupa alrededor de 1,2 GB.

**Comprobación:**

```bash
.venv/bin/python -c "import vosk, aiohttp, google.genai, numpy, cv2, mediapipe; print('OK')"
.venv/bin/python test_config.py
```

## 4. Modelo de la palabra de activación

```bash
./bajar_modelos.sh            # añade --vision si va a usar la función de visión
```

**Comprobación** (cambia `delta` por el nombre elegido, en minúsculas; debe imprimir un número distinto de -1):

```bash
.venv/bin/python -c "import vosk; vosk.SetLogLevel(-1); print(vosk.Model('modelos/vosk-model-small-es-0.42').vosk_model_find_word('delta'))"
```

Si imprime -1, esa palabra no está en el vocabulario: elegid otro nombre.

## 5. Clave de Gemini

```bash
cp -n .env.example .env && chmod 600 .env
```

La persona abre `.env` y pega su clave detrás de `GEMINI_API_KEY=` (sin comillas ni espacios).

**Comprobación** (no enseña la clave):

```bash
grep -qE '^export GEMINI_API_KEY=.{20,}' .env && echo "clave puesta" || echo "falta la clave"
.venv/bin/python -c "
import re; from google import genai
k = re.search(r'GEMINI_API_KEY=(\S+)', open('.env').read()).group(1)
next(iter(genai.Client(api_key=k).models.list())); print('clave válida')"
```

## 6. Configuración

Todo vive en `config.json` (se crea al guardar; no se sube a git) y se edita en el panel con el botón **Config**.
Arranca solo el núcleo; lo demás está apagado hasta que se configure.

| Función (id) | Activa de serie | Necesita |
|---|---|---|
| `pc`, `pantalla`, `memoria`, `avisos`, `musica`, `clima`, `documentos`, `habitos`, `skills` | sí | `musica`: mpv y yt-dlp |
| `conectores` | no | conectores MCP propios |
| `claude` | no | Claude Code instalado y con sesión; `carpeta_proyectos` |
| `agentes` | no | otros agentes de IA instalados |
| `impresora` | no | `moonraker_url` (solo lectura) |
| `caja` | no | un segundo Linux por SSH: `caja_ssh`, `caja_tailscale` (ver `pasarela/`) |
| `firetv` | no | `firetv_ip`, depuración ADB activada en la tele |
| `movil` | no | KDE Connect emparejado |
| `movil_web` | no | Tailscale con `tailscale serve`: `dominio_tailscale` |
| `vision` | no | cámara y `./bajar_modelos.sh --vision` |
| `estudio` | no | `carpeta_temario`, `archivo_resumen`, iCal en `.env` |
| `diseno3d` | no | `carpeta_wormhole` (proyecto CAD del autor; normalmente no) |

Para dejar puesto el nombre y las funciones antes del primer arranque (ejemplo; ajústalo):

```bash
.venv/bin/python -c "
import config
config.guardar({'nombre': 'Delta', 'funciones': {'impresora': True},
                'datos': {'moonraker_url': 'http://IP-DE-LA-IMPRESORA:7125'}})"
```

**Comprobación:** `.venv/bin/python -c "import config; c=config.leer(); print(c['nombre'], [k for k,v in c['funciones'].items() if v])"`

## 7. Audio y cancelación de eco

Sin cancelación de eco, Delta se oye a sí misma por los altavoces.

```bash
install -Dm644 pipewire/50-delta-echo-cancel.conf ~/.config/pipewire/pipewire.conf.d/50-delta-echo-cancel.conf
systemctl --user restart pipewire wireplumber pipewire-pulse
```

**Comprobación:**

```bash
pactl list short sources | grep echo-cancel-source
parecord -d echo-cancel-source /tmp/prueba.wav & P=$!; sleep 4; kill $P; paplay /tmp/prueba.wav; rm /tmp/prueba.wav
```

La persona habla durante los 4 segundos y confirma que se oye con claridad. `comprobar_audio.sh` ajusta además
ganancias pensadas para el portátil del autor (solo si encuentra una tarjeta PCI con ese perfil); si en este equipo el
micro satura o suena muy bajo, revisa sus valores `BOOST` y `CAPTURA` con la persona.

## 8. Primer arranque

```bash
./run.sh                      # deja esta terminal abierta, o lánzalo en segundo plano
```

**Comprobaciones**, en este orden:

1. `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:7876` → `200`.
2. En la salida (o en `assistant.log`): `🩺 servicios:` y `🔊 audio:` sin ⚠️. Si hay ⚠️ de algo que no va a usar, explícalo.
3. No aparece «Palabra clave no disponible».
4. La ventana del panel se abre (si no, entra en <http://127.0.0.1:7876> y revisa el paso 2).
5. La persona dice el nombre → `🟢 Activo, te escucho...`; pregunta la hora y Delta contesta de voz.

Para parar: `Ctrl+C`, o el botón de apagado del panel.

## 9. Opcional: botones del ratón o de un mando

En Config → «Añadir botón», pulsar el botón físico y elegir qué hace (escuchar, privacidad, silencio) con pulsación
corta y larga. Si no detecta nada, el usuario no puede leer el dispositivo. Da acceso **solo a ese aparato** (no metas
al usuario en el grupo `input`: podría leer todo lo que se teclea):

```bash
lsusb        # anota idVendor:idProduct del ratón o mando
echo 'SUBSYSTEM=="input", ATTRS{idVendor}=="XXXX", ATTRS{idProduct}=="YYYY", TAG+="uaccess"' | sudo tee /etc/udev/rules.d/70-delta-botones.rules
sudo udevadm control --reload && sudo udevadm trigger
```

## 10. Opcional: arrancar al iniciar sesión

Pregunta primero: con esto el micrófono escucha el nombre desde que se enciende el equipo.

```bash
mkdir -p ~/.config/autostart
cat > ~/.config/autostart/delta.desktop <<FIN
[Desktop Entry]
Type=Application
Name=DeltaOS
Exec=$HOME/gemini-live-assistant/run.sh
FIN
```

## Al terminar

Resume qué ha quedado instalado y activado, qué se ha saltado y por qué, cómo arrancarlo (`./run.sh`) y que desde el
panel puede cambiar todo en **Config**. La palabra de activación se reconoce en el propio equipo; el audio solo sale
hacia Gemini mientras Delta está activa.
