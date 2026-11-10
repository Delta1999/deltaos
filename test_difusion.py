"""El panel manda el estado completo al conectar y luego solo lo que cambia (.venv/bin/python test_difusion.py)"""
import asyncio
import json

import panel


class Cliente(dict):
    def __init__(self):
        self.recibido = []

    __hash__ = object.__hash__  # como el WebSocket de aiohttp: guarda cosas como un dict y cabe en un set

    async def send_str(self, m):
        self.recibido.append(json.loads(m))


a, b = Cliente(), Cliente()
a["visto"] = panel._por_clave({"hora": "10:00", "plan": [1, 2, 3], "viejo": 1})  # como al conectar
panel._clientes.clear()
panel._clientes.add(a)
plan = [1, 2, 3]
asyncio.run(panel._difundir({"hora": "10:01", "plan": plan}))
assert a.recibido == [{"dif": {"hora": "10:01"}, "quita": ["viejo"]}], a.recibido  # el plan, que no cambia, no viaja
asyncio.run(panel._difundir({"hora": "10:01", "plan": plan}))
assert len(a.recibido) == 1  # nada cambia: nada se envía
plan.append(4)  # cambia POR DENTRO el mismo objeto (como ST["trabajos"]): también se nota
panel._clientes.add(b)  # uno que llega tarde sin estado: recibe todo
asyncio.run(panel._difundir({"hora": "10:01", "plan": plan}))
assert a.recibido[-1] == {"dif": {"plan": [1, 2, 3, 4]}} and b.recibido == [{"dif": {"hora": "10:01", "plan": [1, 2, 3, 4]}}]
panel._clientes.clear()
print("OK: el panel solo difunde las claves que cambian, a cada cliente desde lo último que recibió")
