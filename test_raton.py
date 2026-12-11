"""Botones configurables: corta al pulsar o al soltar, larga a los 2 s (.venv/bin/python test_raton.py)"""
import asyncio

import raton

E = raton.EVENTO.pack
datos = (E(0, 0, 4, 4, 0x700e3) + E(0, 0, 1, 125, 1) + E(0, 0, 0, 0, 0)  # MSC_SCAN + pulsado + SYN
         + E(0, 0, 1, 125, 2) + E(0, 0, 1, 125, 0)                        # la repetición no cuenta
         + E(0, 0, 1, 30, 1))
assert raton.pulsaciones_de(datos) == [(125, True), (125, False), (30, True)], raton.pulsaciones_de(datos)
assert raton.pulsaciones_de(datos[:-5]) == [(125, True), (125, False)]  # trozo cortado: se ignora el resto

# click: 1 audible, 2 más largo; PCM s16le válido
a, b = raton._click(1), raton._click(2)
assert len(a) % 2 == 0 and max(a) > 0 and len(b) > 2 * len(a) - 1, (len(a), len(b))


async def pulsaciones():
    raton.ESPERA_LARGA = 0.05
    hecho, esperas = [], {}
    raton._hacer = lambda ST, orden: hecho.append(orden)
    solo = {"codigo": 125, "corta": "escuchar", "larga": "nada"}
    raton.pulsar({}, solo, True, esperas)  # sin acción larga: actúa al pulsar
    raton.pulsar({}, solo, False, esperas)
    assert hecho == ["escuchar"], hecho
    doble = {"codigo": 29, "corta": "privacidad", "larga": "silencio"}
    hecho.clear()
    raton.pulsar({}, doble, True, esperas)
    raton.pulsar({}, doble, False, esperas)
    assert hecho == ["privacidad"], hecho
    hecho.clear()
    raton.pulsar({}, doble, True, esperas)
    await asyncio.sleep(0.15)
    raton.pulsar({}, doble, False, esperas)
    assert hecho == ["silencio"], hecho
    raton.pulsar({}, doble, False, esperas)  # soltar sin haber pulsado: nada
    assert hecho == ["silencio"] and not esperas


async def deteccion():
    t = asyncio.ensure_future(raton.detectar(1))
    await asyncio.sleep(0)
    assert raton._para_detectar("/dev/input/x", 272)
    assert await t == {"dispositivo": "/dev/input/x", "codigo": 272}
    assert not raton._para_detectar("/dev/input/x", 272)


asyncio.run(pulsaciones())
asyncio.run(deteccion())
print("OK: botones configurables")
