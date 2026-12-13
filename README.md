# DeltaOS

**English** · [Español](README.es.md)

![DeltaOS panel](docs/panel.png)
_DeltaOS panel (screenshot with sample data)._

**A voice assistant that delegates.** DeltaOS is a personal desktop assistant you talk to by voice; when a task is about code, search or documents, it hands it to the right AI agent — Claude Code over ACP, MCP servers, an Antigravity bridge — and reports back by voice. It runs daily on its author's machine (Fedora, KDE/Wayland) and is built to be safe to live with: anything that changes state needs your spoken confirmation first.

> **Status:** personal project in daily use, not a shrink-wrapped product. To run it on your own machine, see [Install](#install).

## Why it exists

Most voice assistants answer questions. DeltaOS is built around a different loop: **speak → delegate → verify → report**. The voice layer stays fast and conversational (Gemini Live), while real work goes to specialised agents with tools, and the results come back spoken, on the dashboard, or pushed to the phone.

## Highlights

- **Multi-agent delegation** — routes tasks to Claude Code (ACP), MCP servers and an Antigravity bridge, with an agent team (`equipo.py`) that maps each capability to the best available model, so new agents plug in without touching the voice loop.
- **Low-latency voice** — local wake word (Vosk, configurable name), bidirectional Gemini Live session, and tools the model calls as functions.
- **Web dashboard** (`panel/`, aiohttp + WebSocket on `127.0.0.1:7876`) — live status, 3D mascot, shader backgrounds, notes, alerts and a keyboard mode.
- **Persistent memory** — SQLite with FTS5 full-text search (`memoria.py`), habits, proactive alerts and web push notifications to the phone (`pywebpush`).
- **Vision** (`vision.py`, mediapipe + OpenCV) — presence, gestures and screen awareness.
- **Home integration** — Telegram, Fire TV control over ADB (`firetv.py`), and a light gateway (`pasarela/`) on an Armbian board, reachable over Tailscale.
- **Documents** — create, convert and study PDFs (`secretario.py`, `estudio*.py`).

## Architecture at a glance

```
        voice (wake word + Gemini Live)
                    │
              assistant.py ──── acciones.py (tools)
                    │
        ┌───────────┼────────────┐
   Claude Code    MCP servers   Antigravity
      (ACP)                         bridge
                    │
   panel/ (aiohttp + WebSocket) · memoria.py (SQLite + FTS5)
   vision.py · firetv.py · pasarela/ (Tailscale gateway)
```

## Safety by design

- Dashboard commands only come in through a WebSocket that checks `Origin`; there are no HTTP endpoints that make Delta speak.
- Sending messages, powering off the machine, installing skills or running state-changing commands requires the user's spoken confirmation.
- The 3D printer it monitors is **read-only** (GET requests only).
- Secrets live in `.env`; keys and databases are kept out of version control (`.gitignore`).

## Layout

| Path | Purpose |
|---|---|
| `assistant.py` | Main loop: mic, wake word, Gemini Live session |
| `acciones.py` | Tools Gemini can call, and shared state |
| `deltaos.py` | Dashboard viewer, search, reports and skills |
| `claude_acp.py` | Claude Code over ACP (`hablar_con_claude`, `mejorar_delta`) |
| `equipo.py`, `mcp_puente.py`, `antigravity_puente.py` | Agent team, MCP bridge and Antigravity bridge |
| `panel.py`, `panel/` | Dashboard server and frontend |
| `memoria.py` | Persistent memory, SQLite + FTS5 |
| `vision*.py` | Camera vision |
| `firetv.py`, `firetv/` | Fire TV over ADB and the Android remote-mic app |
| `pasarela/` | "PC is off" page and mobile access, on the Armbian board |
| `skills/` | Agent skills used while developing the project |
| `PLAN_V3.md`, `CAMBIOS_DELTA.md` | Design plan and change log (in Spanish) |
| `test_*.py` | Tests, one file per module |

## Install

[Claude Code](https://claude.com/claude-code) does the installation. Clone the repo and open Claude Code inside it:

```bash
git clone https://github.com/Delta1999/deltaos ~/gemini-live-assistant && cd ~/gemini-live-assistant && claude
```

Then say:

> Lee INSTALAR.md e instálame DeltaOS paso a paso, comprobando cada paso antes de seguir.

(*"Read INSTALAR.md and install DeltaOS step by step, checking each step before moving on."* The guide is in Spanish; Claude will talk to you in your language.) It follows [INSTALAR.md](INSTALAR.md). You need:

- Linux with KDE Plasma 6 on Wayland and PipeWire (tested on Fedora/Bazzite). Windows and macOS are not supported.
- A Gemini API key.
- Optional: a Moonraker printer, a Fire TV, a second Linux box, KDE Connect, a camera…

By default only the core runs (voice and panel with the local PC features). The **Config** button in the panel changes the wake name, picks cards and features, fills in their settings and maps mouse buttons.

## Tests

Each module ships its own test, run standalone:

```bash
.venv/bin/python test_memoria.py
```

## License

[MIT](LICENSE).
