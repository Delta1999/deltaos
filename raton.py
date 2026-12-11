"""Botones de un ratón (o teclado) para Delta: cada uno hace algo con la pulsación corta y con la larga (2 s).

Qué dispositivo y qué botones se eligen en Config (config.json → raton). Si el dispositivo es un nodo de teclado
(«…-event-kbd», como el del receptor MOSART 2.4G, que manda sus botones como Meta y Ctrl), Delta se lo queda en
exclusiva (EVIOCGRAB) para que KDE no haga además lo suyo; si Delta no está en marcha, los botones vuelven a hacer
lo de siempre. Acciones: escuchar (como oír el nombre; si ya escucha, a dormir), privacidad, silencio (mudo, sordo
y sin avisos; un click al activarlo y dos al quitarlo).
Solo stdlib: se lee struct input_event a pelo."""
import asyncio
import array
import fcntl
import glob
import math
import os
import random
import struct
import subprocess

import acciones
import config
import firetv

EVENTO = struct.Struct("llHHi")  # struct input_event de 64 bits: timeval, type, code, value
EVIOCGRAB = 0x40044590
EV_KEY = 1
ESPERA_LARGA = 2.0  # segundos mantenido para la acción larga
RATE_CLICK = 24000


def pulsaciones_de(datos: bytes) -> list:
    """[(código, abajo)] de un trozo leído del dispositivo; el repetir (value 2) no cuenta."""
    n = len(datos) // EVENTO.size * EVENTO.size
    return [(code, value == 1) for _, _, tipo, code, value in EVENTO.iter_unpack(datos[:n])
            if tipo == EV_KEY and value in (0, 1)]


def _click(veces):
    """Un click seco (ráfaga corta que decae); `veces` clicks seguidos. PCM s16le mono."""
    un = array.array("h", (int(14000 * math.exp(-i / 90) * (math.sin(i * 0.5) + random.uniform(-.5, .5)) / 1.5)
                           for i in range(RATE_CLICK // 30)))
    hueco = array.array("h", [0] * (RATE_CLICK // 12))
    pcm = array.array("h")
    for k in range(veces):
        pcm += un
        if k < veces - 1:
            pcm += hueco
    return pcm.tobytes()


def clic(activado):
    """Un click al activar el silencio, dos al quitarlo. Va directo a paplay: el silencio total no lo tapa."""
    try:
        p = subprocess.Popen(["paplay", "--raw", "--format=s16le", f"--rate={RATE_CLICK}", "--channels=1"],
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        p.stdin.write(_click(1 if activado else 2))
        p.stdin.close()
    except Exception:
        pass


async def _alternar_silencio(ST):
    import panel
    import proactivo
    if acciones.silencio_total():
        callados = list(ST.get("silenciados", []))
        await proactivo.silencio_total("0")
        clic(False)
        panel.notificar("info", "Silencio total DESACTIVADO: vuelvo a hablar y a avisar"
                        + (f" · se callaron {len(callados)}: " + "; ".join(callados[-3:]) if callados else ""))
    else:
        await proactivo.silencio_total("")
        acciones.dormir_ahora()  # corta lo que esté diciendo; el audio nuevo lo descarta assistant.py
        clic(True)
        panel.notificar("info", "Silencio total ACTIVADO: mudo, micro apagado y sin avisos hasta que repitas el botón"
                        " o lo quites en la chuleta")


def _hacer(ST, orden):
    import panel  # aquí y no arriba: panel arranca este módulo
    if orden == "nada":
        return
    if orden == "silencio":
        acciones.tarea(_alternar_silencio(ST))
    elif orden == "privacidad":
        panel._cmd(ST, "privacidad")
    elif ST.get("privacidad"):
        panel.notificar("info", "Privacidad activada: quítala (botón del ratón o panel) para que vuelva a escucharte")
    elif firetv.DONDE["aqui"] == "salon":  # estás en la habitación: la interfaz y el micro vuelven al portátil
        acciones.tarea(firetv.interfaz_portatil())
        if not ST["activo"]:
            acciones.activar()
    else:
        acciones.dormir_ahora() if ST["activo"] else acciones.activar()


def pulsar(ST, boton, abajo, esperas):
    """Un botón configurado se pulsa o se suelta. Sin acción larga actúa al pulsar; con ella, la corta va al soltar."""
    codigo = boton["codigo"]
    if abajo:
        if boton["larga"] == "nada":
            _hacer(ST, boton["corta"])
        elif codigo not in esperas:
            def larga():
                esperas[codigo] = None  # ya hecho: al soltar no va la corta
                _hacer(ST, boton["larga"])
            esperas[codigo] = asyncio.get_running_loop().call_later(ESPERA_LARGA, larga)
    elif codigo in esperas:
        if t := esperas.pop(codigo):
            t.cancel()
            _hacer(ST, boton["corta"])


_espera = None  # Future de detectar(): la próxima pulsación es para la pantalla de Config, no hace nada más


def _para_detectar(dispositivo, codigo):
    if _espera is None or _espera.done():
        return False
    _espera.set_result({"dispositivo": dispositivo, "codigo": codigo})
    return True


async def detectar(segundos=10.0):
    """La primera tecla o botón que se pulse en cualquier dispositivo: {dispositivo, codigo}, o None."""
    global _espera
    loop = asyncio.get_running_loop()
    _espera = loop.create_future()
    abiertos = []

    def leer(fd, ruta):
        try:
            datos = os.read(fd, EVENTO.size * 64)
        except OSError:
            loop.remove_reader(fd)
            return
        for codigo, abajo in pulsaciones_de(datos):
            if abajo:
                _para_detectar(ruta, codigo)

    try:
        propio = config.ACTUAL["raton"]["dispositivo"]  # ese ya lo lee vigilar()
        for ruta in glob.glob("/dev/input/by-id/*-event-*"):
            if ruta == propio:
                continue
            try:
                fd = os.open(ruta, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                continue
            abiertos.append(fd)
            loop.add_reader(fd, leer, fd, ruta)
        return await asyncio.wait_for(asyncio.shield(_espera), segundos)
    except asyncio.TimeoutError:
        return None
    finally:
        _espera = None
        for fd in abiertos:
            loop.remove_reader(fd)
            os.close(fd)


async def vigilar(ST):
    dispositivo = config.ACTUAL["raton"]["dispositivo"]
    botones = {b["codigo"]: b for b in config.ACTUAL["raton"]["botones"]}
    if not dispositivo or not botones:
        return
    avisado = False
    esperas = {}
    while True:
        try:
            fd = os.open(dispositivo, os.O_RDONLY)
        except OSError:  # receptor quitado o aún sin enumerar: se reintenta sin ruido
            await asyncio.sleep(5)
            continue
        try:
            if dispositivo.endswith("-event-kbd"):  # un ratón normal no se secuestra: dejaría de moverse
                try:
                    fcntl.ioctl(fd, EVIOCGRAB, 1)
                except OSError as e:
                    print(f"🖱️ ratón: no me lo puedo quedar en exclusiva ({e}); los botones harán también lo suyo")
            if not avisado:
                print(f"🖱️ ratón: {len(botones)} botones configurados")
                avisado = True
            while datos := await asyncio.to_thread(os.read, fd, EVENTO.size * 64):
                for codigo, abajo in pulsaciones_de(datos):
                    if abajo and _para_detectar(dispositivo, codigo):
                        continue
                    if codigo in botones:
                        pulsar(ST, botones[codigo], abajo, esperas)
        except OSError:  # desenchufado o suspensión: se vuelve a abrir
            pass
        finally:
            os.close(fd)
            for t in esperas.values():  # soltado a la fuerza: no deja un temporizador vivo
                t and t.cancel()
            esperas.clear()
        await asyncio.sleep(2)
