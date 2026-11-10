"""DeltaOS: permisos de energía, webs que no se dejan incrustar y cambios de las skills (.venv/bin/python test_deltaos.py)"""
import asyncio

import acciones
import deltaos

# --- webs que prohíben el marco ---
assert deltaos._prohibe_marco({"x-frame-options": "SAMEORIGIN"})
assert deltaos._prohibe_marco({"x-frame-options": "deny"})
assert deltaos._prohibe_marco({"content-security-policy": "default-src 'self'; frame-ancestors 'none'"})
assert deltaos._prohibe_marco({"content-security-policy": "frame-ancestors https://otra.example"})
assert not deltaos._prohibe_marco({"content-security-policy": "frame-ancestors *; default-src 'self'"})
assert not deltaos._prohibe_marco({"content-security-policy": "default-src 'self'"})
assert not deltaos._prohibe_marco({})

# --- apagar y reiniciar: de viva voz sin ventana; si la orden no viene de su voz, se pregunta ---
preguntas, tareas, contesta = [], [], [False]
async def _confirmar(texto, voz=False):
    preguntas.append((texto, voz))
    return contesta[0]
def _tarea(coro):
    coro.close()
    tareas.append(1)
    return None
acciones._confirmar, acciones.tarea = _confirmar, _tarea
acciones.ST.setdefault("trabajos", {})

assert "no quiso" in asyncio.run(deltaos.energia("apagar")) and not tareas
assert "no quiso" in asyncio.run(deltaos.reiniciar_delta()) and not tareas
assert preguntas == [("apagar el ordenador", True), ("reiniciar Delta", True)], preguntas
assert asyncio.run(deltaos.energia("cancelar")) == "No había nada programado." and len(preguntas) == 2  # cancelar no pregunta
assert asyncio.run(deltaos.energia("apagar", sin_preguntar=True)).startswith("Hecho") and len(preguntas) == 2 and len(tareas) == 1
contesta[0] = True
assert asyncio.run(deltaos.energia("suspender", "5")).startswith("Hecho: suspender dentro de 5") and len(tareas) == 2
assert asyncio.run(deltaos.reiniciar_delta()).startswith("Hecho") and len(tareas) == 3
deltaos._PROGRAMADO.clear()
print("OK: energía y reinicio con permiso, y detección de webs que no se incrustan")
