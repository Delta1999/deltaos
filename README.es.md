# DeltaOS

[English](README.md) · **Español**

![Panel DeltaOS](docs/panel.png)
_Panel DeltaOS (captura con datos de ejemplo)._

**Un asistente de voz que delega.** DeltaOS es un asistente personal de escritorio al que hablas; cuando la tarea es de código, de búsqueda o de documentos, se la pasa al agente de IA adecuado —Claude Code por ACP, servidores MCP, un puente con Antigravity— y te cuenta el resultado de viva voz. Funciona a diario en el equipo de su autor (Fedora, KDE/Wayland) y está pensado para convivir con él sin sustos: todo lo que cambia algo necesita antes tu confirmación hablada.

> **Estado:** proyecto personal en uso diario, no un producto empaquetado. Para usarlo en tu equipo, mira [Instalar](#instalar).

## Por qué existe

La mayoría de asistentes de voz responden preguntas. DeltaOS gira en torno a otro ciclo: **hablar → delegar → verificar → informar**. La capa de voz sigue siendo rápida y conversacional (Gemini Live), mientras el trabajo de verdad va a agentes especializados con herramientas, y el resultado vuelve hablado, en el panel o como notificación al móvil.

## Qué hace

- **Delegación multi-agente:** pasa tareas a Claude Code (ACP), a servidores MCP y a un puente con Antigravity, con un equipo de agentes (`equipo.py`) que asigna a cada capacidad el mejor modelo disponible, así que se añaden agentes sin tocar el bucle de voz.
- **Voz de baja latencia:** palabra de activación local (Vosk, nombre configurable), sesión bidireccional con Gemini Live y herramientas que el modelo invoca por función.
- **Panel DeltaOS** (`panel/`, aiohttp + WebSocket en `127.0.0.1:7876`): estado en vivo, mascota 3D, fondos con shaders, notas, avisos y un modo teclado.
- **Memoria** en SQLite con FTS5 (`memoria.py`), hábitos, avisos proactivos y notificaciones push web al móvil (`pywebpush`).
- **Visión** (`vision.py`, mediapipe + OpenCV): saber si el usuario está delante, gestos y pantallas.
- **Entorno de casa:** Telegram, control de una Fire TV por ADB (`firetv.py`) y una pasarela ligera (`pasarela/`) que corre en una placa Armbian y se alcanza por Tailscale.
- **Documentos:** crear, convertir y estudiar PDF (`secretario.py`, `estudio*.py`).

## Arquitectura de un vistazo

```
        voz (palabra de activación + Gemini Live)
                    │
              assistant.py ──── acciones.py (herramientas)
                    │
        ┌───────────┼────────────┐
   Claude Code   servidores MCP  puente
      (ACP)                      Antigravity
                    │
   panel/ (aiohttp + WebSocket) · memoria.py (SQLite + FTS5)
   vision.py · firetv.py · pasarela/ (pasarela por Tailscale)
```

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
| `equipo.py`, `mcp_puente.py`, `antigravity_puente.py` | Equipo de agentes, puente MCP y puente con Antigravity |
| `panel.py`, `panel/` | Servidor y frontend del panel |
| `memoria.py` | Memoria persistente SQLite + FTS5 |
| `vision*.py` | Visión por cámara |
| `firetv.py`, `firetv/` | Fire TV por ADB y app Android del micro del mando |
| `pasarela/` | Página «PC apagado» y acceso móvil, en la placa Armbian |
| `skills/` | Skills de agente que usa el desarrollo del proyecto |
| `PLAN_V3.md`, `CAMBIOS_DELTA.md` | Plan de diseño y registro de cambios |
| `test_*.py` | Pruebas, un fichero por módulo |

## Instalar

La instalación la hace [Claude Code](https://claude.com/claude-code). Clona el repositorio y abre Claude Code dentro:

```bash
git clone https://github.com/Delta1999/deltaos ~/gemini-live-assistant && cd ~/gemini-live-assistant && claude
```

Y dile:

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
