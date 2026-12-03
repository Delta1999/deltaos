"""El HTML que se imprime a PDF tiene que quedar bajo el home: el Chromium de Flatpak tiene un /tmp propio."""
import asyncio
from pathlib import Path

import acciones  # noqa: F401  (registra las herramientas antes que el secretario)
import secretario

vistos = []


async def falso(origen, destino):
    vistos.append(Path(origen.removeprefix("file://")))


secretario._pdf = falso
asyncio.run(secretario._exportar("<p>x</p>", "Prueba", "", secretario.DOCS / "zz-prueba.pdf"))
assert vistos and vistos[0].is_relative_to(secretario.DOCS), vistos
assert not vistos[0].parent.exists(), "la carpeta temporal se borra"
print("OK: el HTML del PDF se deja donde Chromium puede leerlo")
