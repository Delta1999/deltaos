# DeltaOS

[English](README.md) · **Español**

![Panel DeltaOS](docs/panel.png)
_Panel DeltaOS (captura con datos de ejemplo)._

Asistente de voz personal para el escritorio, con un panel web propio. Se llama **Delta**, se activa con la palabra «Delta» (o la que elijas) y habla con la sesión en tiempo real de **Gemini Live** (`gemini-3.8-live`). Delegar es su fuerte: cuando la tarea es de código, de búsqueda o de documentos, la pasa al agente adecuado y cuenta el resultado.

> Proyecto personal en uso diario sobre Fedora (KDE/Wayland). Para instalarlo en otro equipo, clónalo y dile a Claude Code: «Lee INSTALAR.md e instálame DeltaOS paso a paso, comprobando cada paso antes de seguir.»

## Qué hace

- **Voz de baja latencia:** micrófono, palabra de activación configurable, reconocida en local (Vosk), conversación bidireccional con Gemini Live y herramientas que el modelo invoca por función.
- **Panel DeltaOS** (`panel/`, aiohttp + WebSocket en `127.0.0.1:7876`): estado en vivo, mascota 3D, fondos con shaders, notas, avisos y un modo teclado.
- **Multi-agente:** delega en Claude Code (por ACP), en servidores MCP y en un puente con Antigravity; hay un catálogo de agentes (`agentes_catalogo.py`).
- **Memoria** en SQLite con FTS5 (`memoria.py`), hábitos, avisos proactivos y notificaciones push web al móvil (`pywebpush`).
- **Visión** (`vision.py`, mediapipe + OpenCV): saber si el usuario está delante, gestos y pantallas.
- **Entorno de casa:** Telegram, control de una Fire TV por ADB (`firetv.py`) y una pasarela ligera (`pasarela/`) que corre en una placa Armbian y se alcanza por Tailscale.
- **Documentos:** crear, convertir y estudiar PDF (`secretario.py`, `estudio*.py`).

## Seguridad por diseño

- Las órdenes del panel entran solo por WebSocket, que comprueba `Origin`; no hay endpoints HTTP que hagan hablar a Delta.
- Enviar mensajes, apagar el equipo, instalar skills o lanzar comandos que cambian algo exige confirmación del usuario, de viva voz.
- La impresora 3D que monitoriza es de **solo lectura** (únicamente GET).
- Secretos en `.env`, claves y bases de datos fuera del control de versiones (`.gitignore`).

## Estructura

| Ruta | Para qué sirve |
|---|---|
| `assistant.py` | Bucle principal: micro, palabra de activación, sesión Gemini Live |
| `acciones.py` | Herramientas que Gemini puede llamar y estado compartido |
| `deltaos.py` | Visor del panel, búsqueda, informes y skills |
| `claude_acp.py` | Claude Code por ACP (`hablar_con_claude`, `mejorar_delta`) |
| `panel.py`, `panel/` | Servidor y frontend del panel |
| `memoria.py` | Memoria persistente SQLite + FTS5 |
| `vision*.py` | Visión por cámara |
| `firetv.py`, `firetv/` | Fire TV por ADB y app Android del micro del mando |
| `pasarela/` | Página «PC apagado» y acceso móvil, en la placa Armbian |
| `skills/` | Skills de agente que usa el desarrollo del proyecto |
| `PLAN_V3.md`, `CAMBIOS_DELTA.md` | Plan de diseño y registro de cambios |
| `test_*.py` | Pruebas, un fichero por módulo |

## Instalar

La instalación la hace [Claude Code](https://claude.com/claude-code). Clona el repositorio, abre Claude Code dentro y dile:

```bash
git clone https://github.com/Delta1999/deltaos ~/gemini-live-assistant && cd ~/gemini-live-assistant && claude
```

> Lee INSTALAR.md e instálame DeltaOS paso a paso, comprobando cada paso antes de seguir.

La guía que sigue es [INSTALAR.md](INSTALAR.md). Hace falta:

- Linux con KDE Plasma 6 en Wayland y PipeWire (probado en Fedora/Bazzite). Windows y macOS no están soportados.
- Una clave de la API de Gemini.
- Opcional: impresora con Moonraker, Fire TV, un segundo Linux, KDE Connect, cámara…

De serie arranca solo el núcleo (voz y panel con las funciones del propio PC). En el panel, el botón **Config** permite
cambiar el nombre de activación, elegir ventanas y funciones, rellenar sus datos y configurar botones del ratón.

## Pruebas

Cada módulo trae su prueba, que se ejecuta suelta:

```bash
.venv/bin/python test_memoria.py
```

## Licencia

[MIT](LICENSE).
