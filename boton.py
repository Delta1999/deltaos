#!/usr/bin/env python3
"""Botón Armoury de la ROG Ally: si Delta está apagada la arranca; si corre, alterna dormida del todo ↔ despierta."""
import asyncio
import os
import subprocess
from pathlib import Path

import aiohttp

DIR = Path(__file__).resolve().parent
VISTA = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "delta-vista"


async def main(url="http://127.0.0.1:7876/ws"):
    try:
        async with aiohttp.ClientSession() as s, s.ws_connect(url, max_msg_size=0) as ws:
            await ws.send_json({"cmd": "boton"})
    except aiohttp.ClientConnectionError:
        VISTA.write_text("panel")  # si la última vez quedó escondida, que no nazca invisible
        # si aún está arrancando, el cerrojo de run.sh descarta esta segunda copia
        subprocess.Popen([str(DIR / "run.sh")], cwd=DIR, start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    asyncio.run(main())
