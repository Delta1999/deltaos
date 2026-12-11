"""Panel web de estado (estilo Nothing, matriz de puntos) para un monitor secundario.

assistant.py llama a start(ST, voz) y a habla()/texto()/fin_turno(); el resto se deriva de ST.
Todo va protegido: si el panel falla, el asistente sigue.
"""
import asyncio
import glob
import json
import math
import os
import re
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import urllib.parse
import time
from pathlib import Path

import httpx
from aiohttp import web

import acciones
import config
import disposicion
import notas
import raton
import rendimiento
import umbrales
from google.genai import types

PORT = 7876
AQUI = Path(__file__).parent
TEMA_ARCHIVO = AQUI / "tema_elegido.txt"


def leer_tema():
    if TEMA_ARCHIVO.exists():
        try:
            t = TEMA_ARCHIVO.read_text().strip().lower()
            if t in ("ios", "apple"):
                return "ios"
        except Exception:
            pass
    return "nothing"


def fijar_tema(t):
    t = "ios" if str(t).strip().lower() in ("ios", "apple") else "nothing"
    S["tema"] = t
    try:
        TEMA_ARCHIVO.write_text(t)
    except Exception:
        pass
    return t


S = {"frases": [], "voz": "", "dispos": [], "impresora": None, "clima": None, "sistema": {}, "evento": None,
     "modo": "chat", "notifs": [], "nuevas": 0, "aec": True, "tema": leer_tema()}
_hablando_hasta = 0.0
GEO = AQUI / "panel" / "geo.json"  # última posición dada por el navegador (Chromium sin clave de Google: poco fiable)
FIJA = AQUI / "ubicacion_fija.json"  # la que dice el usuario («estoy en …»): manda sobre todo
_geo_nuevo = asyncio.Event()
_clientes: set = set()
RUTAS = []  # (ruta, handler) GET que añaden otros módulos (deltaos, habitos)
RUTAS_POST = []  # (ruta, handler) POST que añaden otros módulos: solo tocan sus datos, nunca hacen hablar a Delta
_cpu_prev = None


# ---- llamados desde assistant.py (baratos y sin excepciones) ----
def habla(nivel=0.0):
    """nivel: amplitud 0..1 del fragmento de audio que se está reproduciendo."""
    global _hablando_hasta
    _hablando_hasta = time.monotonic() + 0.8
    S["nivel"] = round(nivel, 2)


def texto(rol: str, t: str):
    """Acumula fragmentos de transcripción; un cambio de rol abre frase nueva."""
    f = S["frases"]
    if f and f[-1]["rol"] == rol and not f[-1].get("fin"):
        f[-1]["t"] += t
    else:
        f.append({"rol": rol, "t": t, "h": time.strftime("%H:%M")})
        del f[:-FRASES]  # el panel las muestra con scroll: guardamos la conversación, no solo lo último


def notificar(tipo: str, txt: str):
    """Aviso importante para el modo ALERTAS del panel. tipo: 'alerta' (rojo) o 'info'."""
    S["notifs"].append({"t": time.strftime("%H:%M"), "tipo": tipo, "txt": txt[:140], "id": time.time(),
                        "fix": tipo == "alerta" and not any(x in txt.lower() for x in NO_ARREGLABLE)})
    del S["notifs"][:-50]
    S["nuevas"] += 1


NO_ARREGLABLE = ("impresora", "pide permiso")  # cosas de fuera de Delta: sin llave inglesa


# $ por 1M tokens del nivel de pago de gemini-3.8-live (ai.google.dev/gemini-api/docs/pricing, 2026-10):
# el nivel gratis no cobra; se enseña para saber cuánto costaría.
PRECIO_IN = {"TEXT": 0.75, "AUDIO": 3.00, "IMAGE": 1.00, "VIDEO": 1.00}
PRECIO_OUT = {"TEXT": 4.50, "AUDIO": 12.00}
CONTEXTO_MAX = 128_000


def uso(um):
    """usage_metadata llega una vez por turno: prompt_token_count es el contexto entero de ese turno."""
    u = S.setdefault("uso", {"ctx": 0, "tok": 0, "usd": 0.0, "turnos": 0})
    coste = lambda det, pr, dflt: sum(d.token_count * pr.get(getattr(d.modality, "value", str(d.modality)), dflt) for d in det or [])
    u["ctx"] = round(100 * (um.prompt_token_count or 0) / CONTEXTO_MAX, 1)
    u["tok"] += um.total_token_count or 0
    u["usd"] += (coste(um.prompt_tokens_details, PRECIO_IN, 3.0) + coste(um.response_tokens_details, PRECIO_OUT, 12.0)) / 1e6
    u["turnos"] += 1


def fin_turno():
    if S["frases"]:
        S["frases"][-1]["fin"] = True


# ---- derivación de estado ----
def _estado(ST):
    if not ST["activo"]:
        return "dormido"
    if time.monotonic() < _hablando_hasta:
        return "hablando"
    if ST.get("herramienta") or any(v == "en curso" for v in ST["trabajos"].values()) or ST.get("claude", {}).get("estado") in ("trabajando", "esperando permiso"):
        return "trabajando"
    return "escuchando"


def _memoria():
    notas = [l for l in acciones.leer_memoria().splitlines() if l.strip()]
    return {"n": len(notas), "ultima": notas[-1].lstrip("-• ")[:90] if notas else ""}


def _sistema():
    global _cpu_prev
    m = {k: int(v.split()[0]) for k, v in (l.split(":", 1) for l in Path("/proc/meminfo").read_text().splitlines())}
    cpu = [int(x) for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:]]
    uso = 0
    if _cpu_prev:
        dt = sum(cpu) - sum(_cpu_prev)
        di = (cpu[3] + cpu[4]) - (_cpu_prev[3] + _cpu_prev[4])
        uso = round(100 * (1 - di / dt)) if dt else 0
    _cpu_prev = cpu
    temp = None
    for z in glob.glob("/sys/class/thermal/thermal_zone*"):
        if Path(z, "type").read_text().strip() == "x86_pkg_temp":
            temp = round(int(Path(z, "temp").read_text()) / 1000)
    return {"ram": round(100 * (1 - m["MemAvailable"] / m["MemTotal"])),
            "swap": round(100 * (1 - m["SwapFree"] / m["SwapTotal"])) if m["SwapTotal"] else 0,
            "cpu": uso, "temp": temp, **_radios()}


def _radios():
    """Solo lectura de /sys: RPM del ventilador, wifi conectado y bluetooth encendido (widget «Equipo» del deck)."""
    def _n(p):
        try:
            return int(Path(p).read_text())
        except (OSError, ValueError):
            return None
    rpm = next((v for f in glob.glob("/sys/class/hwmon/hwmon*/fan1_input") if (v := _n(f)) is not None), None)
    bt = [_n(f"{r}/soft") == 0 and _n(f"{r}/hard") == 0 for r in glob.glob("/sys/class/rfkill/rfkill*") if Path(r, "type").read_text().strip() == "bluetooth"]
    wl = [Path(i, "operstate").read_text().strip() == "up" for i in glob.glob("/sys/class/net/*") if Path(i, "wireless").exists()]
    return {"rpm": rpm, "bt": any(bt), "wifi": any(wl)}


def _db01(x):
    """Amplitud int16 -> 0..1 en escala log (-60..0 dBFS), como un VU."""
    return max(0.0, min(1.0, (20 * math.log10(max(x, 1) / 32768) + 60) / 60))


FRASES = 40  # frases de transcripción que conserva el panel (antes 2: no había dónde leer el resto)
RUIDO_VALE = 60  # s que vale una racha de <noise>; mic_clip decae solo, «ruido» no, y dejaba el micro en «mal» para siempre


def _mic(ST):
    if ST.get("privacidad") or acciones.silencio_total():
        return {"nivel": 0, "db": None, "estado": "off"}
    viva = time.monotonic() - ST.get("mic_t", 0) < 2
    rms = ST.get("mic_rms", 0)
    if not viva:
        est = "mal"
    elif ST.get("mic_clip", 0) > 0.15 or (ST.get("ruido", 0) >= 3 and time.monotonic() - ST.get("ruido_t", 0) < RUIDO_VALE):
        est = "mal"
    else:
        est = "ok"
    return {"nivel": round(_db01(rms), 2) if viva else 0, "db": round(20 * math.log10(max(rms, 1) / 32768)) if viva else None,
            "estado": est, "sat": ST.get("mic_clip", 0) > 0.15, "ruido": ST.get("ruido", 0) >= 3, "viva": viva}


def _salud(ST, mic):
    cl = ST.get("claude", {}).get("estado", "libre")
    imp = S["impresora"]
    return {"enlace": "ok" if ST["session"] else "off" if ST.get("reposo") else "mal", "mic": mic["estado"],
            "aec": "ok" if S["aec"] else "mal",
            "claude": {"libre": "ok", "trabajando": "act"}.get(cl, "mal"),
            "impresora": "off" if not imp or not imp.get("online") else "act" if imp.get("estado") == "printing" else "ok"}


def _panel_version():
    try:
        return max((AQUI / "panel" / f).stat().st_mtime_ns for f in ("index.html", "fondo.js", "orbe.js", "blob.js", "tiempo.js", "visor.js", "tarjeta.js", "notifs.js", "disposicion.js", "config.js")) // 1_000_000
    except Exception:
        return 0


def _disposicion():
    """La disposición de ahora, sin las tarjetas de funciones apagadas en Config."""
    d = disposicion.efectiva(time.strftime("%H:%M"))
    d["ocultas"] = list(dict.fromkeys([*d["ocultas"], *config.tarjetas_apagadas()]))
    return d


def snapshot(ST):
    ahora = time.monotonic()
    mic = _mic(ST)
    return {
        **S,
        "v": _panel_version(),
        "mic": mic, "salud": _salud(ST, mic), "lat": ST.get("lat"), "priv": bool(ST.get("privacidad")), "umbrales": umbrales.para_panel(),
        "vista": _vista_actual(), "nomol": ST.get("no_molestar", 0) > ahora,
        "silencio": ST.get("silencio", 0) > ahora,
        "vivo": ST.get("vivo", 0) > ahora,  # directo de pantalla: el panel enciende el REC
        "tarjeta": _tarjeta_viva(ahora),
        "estado": _estado(ST),
        "conexion": "conectado" if ST["session"] else "en reposo" if ST.get("reposo") else "reconectando",
        "herramienta": ST.get("herramienta"),
        "pasos": ST.get("pasos", []),
        "confirma": getattr(ST["pending"], "texto", None) if ST["pending"] and not ST["pending"].done() else None,
        "trabajos": ST["trabajos"],
        "progreso": ST.get("progreso", {}),
        "claude": ST.get("claude"),
        "memoria": _memoria(),
        "notas": None if ST.get("privacidad") else notas.resumen(),   # SOLO {n, ultima}: nunca el texto (el panel sale en la tele)
        "sueno": max(0, round(acciones.INACTIVIDAD - (ahora - ST["ultima"]))) if ST["activo"] else None,
        "ultima": round(ahora - ST["ultima"]),
        "nivel": S.get("nivel", 0) if time.monotonic() < _hablando_hasta else 0,
        "hora": time.strftime("%H:%M"),
        "fecha": _fecha(),
        "disposicion": _disposicion(),
    }


# ---- pollers ----
async def _poll_sistema():
    while True:
        try:
            S["sistema"] = await asyncio.to_thread(_sistema)
            S["rend"] = await asyncio.to_thread(rendimiento.estado)
        except Exception:
            pass
        await asyncio.sleep(3)


async def _poll_impresora():
    previo, trabajo = None, 0
    while True:
        try:
            st = await acciones._impresora()
            ps = st["print_stats"]
            imp = {
                "online": True, "estado": ps["state"], "archivo": ps.get("filename", ""),
                "prog": round(st["virtual_sdcard"]["progress"] * 100),
                "boquilla": [round(st["extruder"]["temperature"]), round(st["extruder"]["target"])],
                "cama": [round(st["heater_bed"]["temperature"]), round(st["heater_bed"]["target"])],
            }
            if ps["state"] in ("printing", "paused") and previo not in ("printing", "paused"):
                trabajo += 1  # trabajo nuevo aunque se llame igual que el anterior (mismo nombre, otro G-code)
                _meta.clear()
            imp["trabajo"] = trabajo
            if ps["state"] in ("printing", "paused"):
                imp["quedan"] = (await acciones._tiempo_restante_impresora())[0]
            S["impresora"] = imp  # se asigna entero: nadie lee una ficha a medias
            if ps["state"] == "error" and previo != "error":
                notificar("alerta", "La impresora está en error")
            if previo == "printing" and ps["state"] == "complete":
                notificar("info", f"Impresión terminada: {ps.get('filename', '')}")
                S["evento"] = {"tipo": "print_ok", "archivo": ps.get("filename", ""),
                               "total": acciones._hhmm(ps.get("total_duration") or ps.get("print_duration", 0)),
                               "id": time.time()}
            previo = ps["state"]
        except Exception:
            if previo is not None:
                notificar("alerta", "Impresora sin conexión")
            S["impresora"] = {"online": False}  # sin datos viejos: se muestra "sin conexión"
            previo = None
        await asyncio.sleep(5)


def _bus(ruta, iface, *props):
    """Propiedades D-Bus de KDE Connect; None si el objeto no existe (p.ej. batería de un móvil sin vincular)."""
    r = subprocess.run(["busctl", "--user", "--json=short", "get-property", "org.kde.kdeconnect", ruta, iface, *props],
                       capture_output=True, text=True, timeout=4)
    return [json.loads(l)["data"] for l in r.stdout.splitlines()] if r.returncode == 0 else None


def _dispositivos():
    ids = subprocess.run(["kdeconnect-cli", "-l", "--id-only"], capture_output=True, text=True, timeout=6).stdout.split()
    out = []
    for i in ids:
        ruta = f"/modules/kdeconnect/devices/{i}"
        nombre, vinculado, alcance, tipo = _bus(ruta, "org.kde.kdeconnect.device", "name", "isPaired", "isReachable", "type")
        bat = _bus(ruta + "/battery", "org.kde.kdeconnect.device.battery", "charge", "isCharging") if vinculado and alcance else None
        out.append({"nombre": nombre, "tipo": tipo, "vinculado": vinculado, "alcance": alcance,
                    "carga": bat[0] if bat and bat[0] >= 0 else None, "cargando": bool(bat and bat[1])})
    return out


async def _poll_dispositivos():
    """KDE Connect: qué dispositivos hay, si están al alcance y su batería."""
    while True:
        try:
            S["dispos"] = await asyncio.to_thread(_dispositivos)
        except Exception:
            pass
        await asyncio.sleep(30)


def _semana(lista, ahora=None):
    """Los avisos de los próximos 7 días (hoy incluido) para la línea de la semana: los «diarios» salen cada día.
    La tarjeta Agenda sigue con S["avisos"] (los 4 más próximos); esto es aparte para no recortar la semana."""
    from datetime import datetime, timedelta
    hoy = (ahora or datetime.now()).replace(hour=0, minute=0, second=0, microsecond=0)
    fin = hoy + timedelta(days=7)
    out = []
    for a in lista:
        try:
            t = datetime.fromisoformat(a["t"])
        except (KeyError, ValueError, TypeError):
            continue
        for k in range(8 if a.get("diario") else 1):
            u = t + timedelta(days=k)
            if hoy <= u < fin:
                out.append({"t": u.isoformat(sep=" ", timespec="minutes"), "texto": a.get("texto", ""), "tipo": a.get("tipo", "aviso")})
    return sorted(out, key=lambda a: a["t"])[:60]


async def _poll_agenda():
    """Próximos avisos (avisos.json, cada 5 s) y notificaciones del móvil (cada minuto) para la tarjeta Agenda."""
    import movil
    n = 0
    while True:
        try:
            lista = json.loads((AQUI / "avisos.json").read_text())
            S["avisos"] = sorted(({"t": a["t"], "texto": a["texto"], "tipo": a["tipo"]} for a in lista), key=lambda a: a["t"])[:4]
            S["semana"] = _semana(lista)
        except Exception:
            S["avisos"] = []
            S["semana"] = []
        if n % 12 == 0 and config.activa("movil"):
            try:
                d = await movil._movil()
                # solo app y remitente: el panel puede estar en la tele
                S["movil"] = [{"id": x["id"], "app": x.get("appName", ""), "quien": x.get("title", ""), "resp": bool(x.get("replyId"))} for x in await movil._notificaciones(d)] if d else None
            except Exception:
                pass
        n += 1
        await asyncio.sleep(5)


async def _poll_audio():
    """El AEC (echo-cancel-source) tiene que seguir existiendo: si PipeWire lo pierde, el eco rompe la conversación."""
    while True:
        try:
            out = await asyncio.to_thread(lambda: subprocess.run(["pactl", "list", "short", "sources"], capture_output=True, text=True, timeout=4).stdout)
            S["aec"] = "echo-cancel-source" in out
        except Exception:
            pass
        await asyncio.sleep(5)


_AVISOS = {"enlace": "Sesión con Gemini perdida", "mic": "Problema con el micrófono (saturado, sin señal o solo ruido)",
           "aec": "Cancelación de eco perdida"}
_salud_previa: dict = {}


def _vigila(sn):
    """Una transición ok -> mal en la salud se convierte en alerta (una vez, no en cada ciclo)."""
    for k, txt in _AVISOS.items():
        if sn["salud"][k] == "mal" and _salud_previa.get(k) not in (None, "mal"):
            notificar("alerta", txt)
    _salud_previa.update(sn["salud"])


VISTA = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "delta-vista"  # ventana.sh la lee y coloca el panel
# en qué pantalla va (nombre de salida, p.ej. HDMI-A-1): lo escribe deltaos.mover_a_pantalla y lo lee
# ventana.sh (panel y barra); si falta o esa pantalla no está, va a la de siempre
PANTALLA = {k: VISTA.with_name(f"delta-pantalla-{k}") for k in ("panel",)}


def vista(modo):
    VISTA.write_text(modo)


TARJETA_MAX = 180      # s como mucho con la tarjeta puesta; se quita sola
_TARJETA = None        # estado del panel, no de la sesión: ST es de acciones y aquí no pinta nada


def tarjeta(titulo, texto, segundos=40, imagen=""):
    """Fase 8: Delta enseña algo concreto escrito, en vez de abrir otra ventana.

    En el panel completo flota sobre él; en modo invisible la enseña el orbe flotante, que abre la
    barra de estado y la deja abierta mientras dure la tarjeta (el orbe mira `tarjeta` y `visor` en
    cada snapshot). Quien la quita es la propia caducidad, no una orden: si Delta se cae con la
    tarjeta puesta, el siguiente snapshot la quita igual.

    `imagen` es una URL ya servible (`/archivo?...` o https://): quien la convierte desde una
    ruta del disco es deltaos, que es quien sabe qué carpetas se dejan mirar."""
    global _TARJETA
    seg = max(5, min(TARJETA_MAX, float(segundos or 40)))
    _TARJETA = {"titulo": str(titulo or "").strip()[:60],
                "lineas": [l.strip() for l in str(texto or "").splitlines() if l.strip()][:14],
                "img": str(imagen or "").strip(),
                "hasta": time.monotonic() + seg}
    return seg


def quitar_tarjeta():
    global _TARJETA
    _TARJETA = None


def _tarjeta_viva(ahora):
    """Caduca aquí, que es por donde pasa todo: si Delta se cayó con la tarjeta puesta, el
    primer snapshot tras volver la quita y encoge la tira."""
    tj = _TARJETA
    if not tj:
        return None
    if tj["hasta"] <= ahora:
        quitar_tarjeta()
        return None
    return {"titulo": tj["titulo"], "lineas": tj["lineas"], "img": tj.get("img", ""),
            "quedan": round(tj["hasta"] - ahora)}  # la barrita que se vacía en la del panel


def _vista_actual():
    """La escriben Delta y ventana.sh (al cambiar las pantallas), así que la fuente es
    el fichero y no una variable nuestra. Está en tmpfs: leerla en cada snapshot no cuesta nada."""
    try:
        return VISTA.read_text().strip() or "panel"
    except OSError:
        return "panel"


def _cmd(ST, cmd):
    if cmd == "privacidad":
        ST["privacidad"] = not ST.get("privacidad")
        if ST["privacidad"]:
            acciones.dormir_ahora()
        notificar("info", "Privacidad ACTIVADA: el micrófono se ignora, ni la palabra «Delta»" if ST["privacidad"] else "Privacidad desactivada")
    elif cmd in ("silencio_on", "silencio_off"):  # interruptor de la chuleta: lo mismo que mantener ZOOM 2 s
        if (cmd == "silencio_on") != acciones.silencio_total():
            import raton
            acciones.tarea(raton._alternar_silencio(ST))
    elif cmd in ("invisible_on", "invisible_off"):  # interruptor de la chuleta: como «modo invisible» (nada en pantalla) / «panel completo»
        vista("oculto" if cmd == "invisible_on" else "panel")
    elif cmd == "boton":  # botón Armoury de la Ally (boton.py): muda, sorda y sin nada en pantalla ↔ de vuelta
        if ST.get("privacidad") and acciones.silencio_total():
            ST["privacidad"], ST["silencio"] = False, 0
            callados = ST.pop("silenciados", [])
            vista("panel")
            acciones.activar()
            if callados:
                notificar("info", f"Se callaron {len(callados)}: " + "; ".join(callados[-3:]))
        else:
            ST["privacidad"], ST["silencio"], ST["confirma"] = True, float("inf"), 0
            ST.pop("silenciados", None)
            acciones.dormir_ahora()
            vista("oculto")
    elif cmd == "modo":
        S["modo"] = "alertas" if S["modo"] == "chat" else "chat"
        S["nuevas"] = 0
    elif cmd == "vista_panel":
        vista("panel")
    elif cmd == "tiempo":
        acciones.tarea(_abrir_tiempo())
    elif cmd == "estudio":  # clic en el calendario de la tarjeta de la impresora o en su salvapantallas
        import estudio_plan
        acciones.tarea(estudio_plan.estudio_ver("calendario"))
    elif cmd == "cerrar_visor":
        S["visor"] = None
    elif cmd == "quitar_tarjeta":  # la × de la tarjeta del panel completo
        quitar_tarjeta()
    elif cmd == "reset_estable":  # botón del menú de la hora; sesión aparte para sobrevivir al reinicio de Delta
        subprocess.Popen([str(Path(__file__).with_name("reset_estable.sh"))], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif cmd == "cerrar_delta":  # botón «Apagar» del panel: como reiniciar.sh; run.sh cierra la ventana y el orbe
        print("⏻ apagado: pedido desde el panel", flush=True)
        os.kill(os.getpid(), signal.SIGTERM)
    elif cmd == "dormir":
        acciones.dormir_ahora() if ST["activo"] else acciones.activar()
    elif cmd in ("permitir", "denegar") and ST["pending"] and not ST["pending"].done():
        ST["pending"].set_result("s" if cmd == "permitir" else "n")
    elif cmd in ("tema_nothing", "tema_ios", "cambiar_tema"):
        if cmd == "tema_nothing":
            fijar_tema("nothing")
        elif cmd == "tema_ios":
            fijar_tema("ios")
        else:
            fijar_tema("ios" if S.get("tema") == "nothing" else "nothing")


# ---- texto pegado desde el panel: contexto para Delta ----
PEGADO = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "delta-pegado.txt"  # se borra al reiniciar el PC
MAX_PEGADO = 200_000  # caracteres que se guardan
EN_LINEA = 30_000     # los que entran en la conversación; el resto, con leer_pegado


def pegado():
    try:
        return PEGADO.read_text()
    except OSError:
        return ""


def _pegar(ST, txt):
    txt = txt.strip()[:MAX_PEGADO]
    if not txt:
        PEGADO.unlink(missing_ok=True)
        S["pegado"] = None
        return
    PEGADO.write_text(txt)
    S["pegado"] = {"id": time.time(), "n": len(txt), "ini": txt[:90]}
    acciones.tarea(_dar_y_preguntar(ST, txt))


async def _dar_y_preguntar(ST, txt):
    """Al cerrar la ventana del lápiz con texto: Delta lo recibe y pregunta qué hacer con él."""
    await entregar_pegado(ST)
    ini = " ".join(txt[:60].split())
    await acciones.avisar(f"Ya tengo el texto que me ha pasado por el panel («{ini}…»). ¿Qué hacemos con él? "
                          "(propón en pocas palabras una o dos opciones según lo que sea)", notificar=False)


if _t := pegado():  # tras reiniciar Delta sigue ahí: que se le vuelva a dar
    S["pegado"] = {"id": PEGADO.stat().st_mtime, "n": len(_t), "ini": _t[:90]}


async def entregar_pegado(ST):
    """Mete el texto en la conversación como contexto, sin que responda (turn_complete=False). Una vez por texto y sesión."""
    txt, s, info = pegado(), ST["session"], S.get("pegado")
    if not txt or s is None or not info or ST.get("pegado_dado") == info["id"]:
        return
    resto = f" (son {len(txt)} caracteres; aquí van los {EN_LINEA} primeros, el resto con leer_pegado)" if len(txt) > EN_LINEA else ""
    try:
        await s.send_client_content(turns=types.Content(role="user", parts=[types.Part(text=(
            f"[CONTEXTO PEGADO POR EL USUARIO desde el panel{resto}. Úsalo para lo que estemos haciendo. "
            f"No lo leas en voz alta ni digas nada ahora; no menciones esta etiqueta.]\n{txt[:EN_LINEA]}"))]),
            turn_complete=False)
        ST["pegado_dado"] = info["id"]
    except Exception as e:
        print(f"No pude pasar el texto pegado: {e}")


PRECISA = 5000  # m; GeoClue por IP da ~25 km, por wifi conocida < 1 km


async def posicion():
    """«lat,lon» para wttr.in: fijada por el usuario > GeoClue preciso (wifi) > navegador > "" (wttr usa la IP)."""
    try:
        f = json.loads(FIJA.read_text())
        return f"{f['lat']},{f['lon']}"
    except Exception:
        pass
    try:
        p = await asyncio.create_subprocess_exec(str(AQUI / "ubicacion.py"), stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.DEVNULL)
        lat, lon, prec = map(float, (await asyncio.wait_for(p.communicate(), 25))[0].split())
        if prec <= PRECISA:
            return f"{lat:.2f},{lon:.2f}"
    except Exception:
        pass
    try:
        return "{},{}".format(*json.loads(GEO.read_text()))
    except Exception:
        return ""


NOTHING_WEATHER = acciones.WORMHOLE / "nothing-weather"   # el otro proyecto del usuario (vite preview, 7875)


async def _abrir_tiempo():
    """Clic en el tiempo: Nothing Weather en el visor, en la posición del usuario. Arranca su servidor si hace falta."""
    def abierto():
        try:
            socket.create_connection(("127.0.0.1", 7875), 0.3).close()
            return True
        except OSError:
            return False
    if not abierto() and not (NOTHING_WEATHER / "run.sh").exists():
        return   # sin ese proyecto no hay visor del tiempo
    if not abierto():
        subprocess.Popen([str(NOTHING_WEATHER / "run.sh")], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(40):
            await asyncio.sleep(0.25)
            if abierto():
                break
    q = ""
    if (lugar := await posicion()):
        lat, lon = lugar.split(",")
        ciudad = (S["clima"] or {}).get("ciudad", "")
        q = "?" + urllib.parse.urlencode({"lat": lat, "lon": lon, "city": ciudad, "tema": S.get("tema", "nothing"), "night": "1" if S.get("tema", "nothing") == "nothing" else "0"})
    else:
        q = "?" + urllib.parse.urlencode({"tema": S.get("tema", "nothing"), "night": "1" if S.get("tema", "nothing") == "nothing" else "0"})
    S["visor"] = {"url": f"http://127.0.0.1:7875/{q}", "titulo": "Nothing Weather", "id": time.time()}


def _fecha(t=None):  # strftime va con el locale C y salía «MON 19 OCT»
    t = time.localtime(t)
    return f"{'LUN MAR MIÉ JUE VIE SÁB DOM'.split()[t.tm_wday]} {t.tm_mday:02d} {'ENE FEB MAR ABR MAY JUN JUL AGO SEP OCT NOV DIC'.split()[t.tm_mon - 1]}"


_LUNA = {"New Moon": "luna nueva", "Waxing Crescent": "luna creciente", "First Quarter": "cuarto creciente",
         "Waxing Gibbous": "creciente gibosa", "Full Moon": "luna llena", "Waning Gibbous": "menguante gibosa",
         "Last Quarter": "cuarto menguante", "Waning Crescent": "luna menguante"}


async def _poll_clima():
    while True:
        try:
            lugar = await posicion()
            async with httpx.AsyncClient(timeout=10) as c:
                j = (await c.get(f"https://wttr.in/{lugar}", params={"format": "j1", "lang": "es"})).json()
            cur, hoy = j["current_condition"][0], j["weather"][0]
            def min24(s):  # "06:30 AM" -> minutos desde medianoche
                h, m = time.strptime(s, "%I:%M %p")[3:5]
                return h * 60 + m
            ast = hoy["astronomy"][0]
            S["clima"] = {"temp": int(cur["temp_C"]), "sens": int(cur["FeelsLikeC"]), "hum": int(cur["humidity"]),
                          "desc": _es(cur), "ciudad": j["nearest_area"][0]["areaName"][0]["value"],
                          "max": int(hoy["maxtempC"]), "min": int(hoy["mintempC"]), "code": int(cur["weatherCode"]),
                          "viento": int(cur["windspeedKmph"]), "dir": cur["winddir16Point"].replace("W", "O"), "uv": int(cur["uvIndex"]),
                          "lluvia": max(int(h["chanceofrain"]) for h in hoy["hourly"]),
                          "sale": min24(hoy["astronomy"][0]["sunrise"]), "pone": min24(hoy["astronomy"][0]["sunset"]),
                          # los que solo usa la estación del salvapantallas (escena «tiempo»)
                          "presion": int(cur["pressure"]), "nubes": int(cur["cloudcover"]), "vis": int(cur["visibility"]),
                          "precip": float(cur["precipMM"]), "rocio": int(hoy["hourly"][0].get("DewPointC", 0)),
                          "obs": cur.get("observation_time", ""), "luna": _LUNA.get(ast["moon_phase"], ast["moon_phase"].lower()),
                          "ilum": int(ast["moon_illumination"]), "sol_h": float(hoy.get("sunHour", 0) or 0),
                          # horas de hoy y mañana: k = horas desde las 00:00 de hoy
                          "horas": [{"k": d * 24 + int(h["time"]) // 100, "t": int(h["tempC"]), "c": int(h["weatherCode"]),
                                     "ll": int(h["chanceofrain"]), "v": int(h["windspeedKmph"]), "s": int(h["FeelsLikeC"]),
                                     "hu": int(h["humidity"])}
                                    for d, w in enumerate(j["weather"][:2]) for h in w["hourly"]],
                          # tres días para la fila de abajo: el icono es el del mediodía
                          "dias": [{"f": w["date"], "min": int(w["mintempC"]), "max": int(w["maxtempC"]),
                                    "c": int(w["hourly"][4]["weatherCode"]), "ll": max(int(h["chanceofrain"]) for h in w["hourly"]),
                                    "uv": int(w.get("uvIndex", 0) or 0), "sale": min24(w["astronomy"][0]["sunrise"]),
                                    "pone": min24(w["astronomy"][0]["sunset"])} for w in j["weather"][:3]]}
        except Exception:
            pass  # conserva el último clima; 15 min es poco para que caduque
        try:
            await asyncio.wait_for(_geo_nuevo.wait(), 900)
            _geo_nuevo.clear()
        except asyncio.TimeoutError:
            pass


# ---- servidor ----
ORIGENES = {None, f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}
# La tele del salón (Fire TV) ve el panel por la red de casa: solo desde su IP y con esta clave, que cambia en cada
# arranque y le llega por ADB (firetv.py). En el stick hay apps de terceros: sin clave no ven nada, y con ella solo
# miran (el WebSocket de la tele no atiende órdenes; la voz va por el micro).
TELE_IP = config.dato("firetv_ip") if config.activa("firetv") else ""  # vacía: no hay tele
TELE_CLAVE = secrets.token_urlsafe(24)


POR_TAILSCALE = None  # voz_movil lo pone: f(request) -> bool, qué se deja ver por tailscale serve (el móvil)


def _de_la_tele(request):
    return request.remote not in ("127.0.0.1", "::1")


@web.middleware
async def _guardia(request, handler):
    if not _de_la_tele(request) and request.host.split(":")[0].endswith(".ts.net"):
        # tailscale serve entra por 127.0.0.1: sin esto, desde la tailnet se vería todo el panel
        if POR_TAILSCALE is None or not POR_TAILSCALE(request):
            raise web.HTTPForbidden()
        return await handler(request)
    if not _de_la_tele(request):
        return await handler(request)
    if request.remote != TELE_IP:
        raise web.HTTPForbidden()
    if request.query.get("t") == TELE_CLAVE:  # la primera carga; el resto (scripts, fuentes, ws) va con la cookie
        r = await handler(request)
        r.set_cookie("delta_tele", TELE_CLAVE, httponly=True, samesite="Strict")
        return r
    if not secrets.compare_digest(request.cookies.get("delta_tele", ""), TELE_CLAVE):
        raise web.HTTPForbidden()
    return await handler(request)


def ip_para_la_tele():
    """IP de este portátil vista desde el stick, o None si no hay tele o no hay red hacia él."""
    if not TELE_IP:
        return None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
            u.connect((TELE_IP, 9))  # UDP: no manda nada, solo elige la ruta
            return u.getsockname()[0]
    except OSError:
        return None


_VERSIONADOS = ("config.js", "fondo.js", "orbe.js", "blob.js", "tiempo.js", "teclado.js", "visor.js", "tarjeta.js", "notifs.js", "disposicion.js",
                "equipo.js", "three.module.js")


def _con_version(nombre, tipo):
    """El fichero con «?v=<fecha>» en las URLs de los scripts del panel.

    Ni con no-cache bastaba: el Chromium del panel guardaba un fondo.js del día anterior que aún daba
    por fresco, y el fondo nuevo no salía en la pantalla de verdad aunque en otro navegador sí (2026-10-21).
    Con la fecha en la URL, un fichero cambiado es otra URL y no hay caché vieja que valga."""
    txt = (AQUI / "panel" / nombre).read_text()
    for n in _VERSIONADOS:
        v = (AQUI / "panel" / n).stat().st_mtime_ns
        txt = txt.replace(f"'/{n}'", f"'/{n}?v={v}'").replace(f'"/{n}"', f'"/{n}?v={v}"')
    return web.Response(text=txt, content_type=tipo, headers={"Cache-Control": "no-cache"})


async def _teclado(ws, texto, modelo):
    """Aparte del bucle del WebSocket: una orden con herramientas tarda y el panel debe seguir recibiendo estado."""
    import teclado
    try:
        r = await teclado.enviar(texto[:4000], modelo)
    except Exception as e:
        r = {"ok": False, "msg": f"Error: {e}"}
    if not ws.closed:
        await ws.send_str(json.dumps({"teclado_res": r}))


async def _equipo_pedir(ws, texto):
    """Pregunta al coordinador del equipo aparte del bucle del WebSocket: tarda unos segundos."""
    import equipo_delta
    try:
        r = await equipo_delta.pedir(texto)
    except Exception as e:
        r = {"error": str(e)[:300]}
    if not ws.closed:
        await ws.send_str(json.dumps({"equipo_plan": r}))


# ---- el deck táctil (/deck): acciones de sus teclas; solo desde el PC y solo ids de esta lista ----
# En Bazzite no hay «google-chrome» en el PATH: es el flatpak.
NAVEGADOR = ["google-chrome"] if shutil.which("google-chrome") else ["flatpak", "run", "com.google.Chrome"]
DECK_URLS = {"procivil": "https://app.procivil.es/", "wallapop": "https://es.wallapop.com", "claude": "https://claude.ai/new",
             "gemini": "https://gemini.google.com/app", "chatgpt": "https://chatgpt.com/", "deepseek": "https://chat.deepseek.com/"}
# Terminales del deck: id -> (título, comando). Se abren en Konsole con el PATH del usuario y se quedan abiertas al salir.
DECK_TERMS = {"claude_code": ("Claude Code", "claude"), "agy_fast": ("Agy-Fast", "agy-fast"), "codex": ("Codex", "codex")}
DECK_NOTAS = (config.ruta("carpeta_temario") or Path.home() / "Documentos" / "Delta") / "DeltaOs"


async def _ventanas():
    try:
        r = await asyncio.create_subprocess_exec("kdotool", "search", "--class", ".", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        return set((await r.communicate())[0].decode().split())
    except Exception:
        return set()


async def _a_principal(antes, espera=20, geom=None):
    """El deck vive en la pantalla del portátil (secundaria): lo que abre debe salir en la principal (la ultrawide, en 0,0).
    KWin abre las ventanas donde está el foco, así que las nuevas se mueven a mano con kdotool."""
    if not shutil.which("kdotool"):
        return
    movidas, ultima = set(), 0
    for i in range(int(espera / 0.5)):
        await asyncio.sleep(0.5)
        for w in (await _ventanas()) - antes - movidas:
            movidas.add(w); ultima = i
            if geom:   # (x, y, ancho, alto) en la ultrawide: para los espacios de trabajo
                await (await asyncio.create_subprocess_exec("kdotool", "windowsize", w, str(geom[2]), str(geom[3]), stderr=asyncio.subprocess.DEVNULL)).wait()
                await (await asyncio.create_subprocess_exec("kdotool", "windowmove", w, str(geom[0]), str(geom[1]), stderr=asyncio.subprocess.DEVNULL)).wait()
            else:
                await (await asyncio.create_subprocess_exec("kdotool", "windowmove", w, "80", "60", stderr=asyncio.subprocess.DEVNULL)).wait()
            await (await asyncio.create_subprocess_exec("kdotool", "windowactivate", w, stderr=asyncio.subprocess.DEVNULL)).wait()
        if movidas and i - ultima > 8:   # 4 s sin ventanas nuevas: ya está (Orca saca primero un splash)
            break


_PRINCIPAL_OFF = False

# ---- módulo Feed del deck: titulares de Google News (RSS) por temas de tus gustos ----
FEED_TEMAS = [t.strip() for t in config.dato("noticias_temas").split(",") if t.strip()][:8] or ["tecnología", "ciencia", "videojuegos"]


def _feed_sync():
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime
    listas = []
    for tema in FEED_TEMAS:
        try:
            r = httpx.get("https://news.google.com/rss/search", timeout=10, follow_redirects=True,
                          params={"q": tema + " when:3d", "hl": "es", "gl": "ES", "ceid": "ES:es"})
            items = []
            for it in ET.fromstring(r.content).iter("item"):
                t, u = (it.findtext("title") or "").strip(), (it.findtext("link") or "").strip()
                fuente = (it.findtext("source") or "").strip()
                if fuente and t.endswith(" - " + fuente):
                    t = t[:-len(fuente) - 3]
                if t and u.startswith("https://"):
                    try:
                        h = int(parsedate_to_datetime(it.findtext("pubDate")).timestamp())
                    except Exception:
                        h = 0
                    items.append({"t": t, "s": fuente, "u": u, "h": h, "tema": tema})
            listas.append(sorted(items, key=lambda x: -x["h"])[:6])
        except Exception:
            listas.append([])
    vistos, out = set(), []
    for i in range(6):   # una de cada tema por turno: variedad en vez de cinco noticias de lo mismo
        for l in listas:
            if i < len(l) and l[i]["t"] not in vistos:
                vistos.add(l[i]["t"]); out.append(l[i])
    return out[:16]


async def _poll_feed():
    while True:
        try:
            f = await asyncio.to_thread(_feed_sync)
            if f:
                S["feed"] = f
        except Exception:
            pass
        await asyncio.sleep(1200)


# ---- espacios de trabajo del deck: abren varias cosas a la vez en la ultrawide ----
UW_W, UW_H = 2560, 1080


async def _abrir_en_uw(argv, geom=None, espera=20, env=None):
    antes = await _ventanas()
    subprocess.Popen(argv, start_new_session=True, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    await _a_principal(antes, espera, geom)


async def _espacio(id_):
    if id_ == "3d":
        async def _3d():
            await _abrir_en_uw([*NAVEGADOR, "--new-window", "https://makerworld.com/es"], (0, 0, UW_W // 2, UW_H), 12)
            await _abrir_en_uw(["flatpak", "run", "com.orcaslicer.OrcaSlicer"], (UW_W // 2, 0, UW_W // 2, UW_H), 60)
        asyncio.create_task(_3d())
        return "Espacio 3D: Makerworld y OrcaSlicer"
    if id_ == "procivil":
        asyncio.create_task(_abrir_en_uw([*NAVEGADOR, "--new-window", DECK_URLS["procivil"]], None, 12))
        try:
            d = await asyncio.to_thread(_dispositivos)
        except Exception:
            d = []
        if not d:
            chk = "KDE Connect: sin dispositivos"
        else:
            chk = " · ".join(f"{x['nombre']} " + (f"{x['carga']}%" if x["carga"] is not None else "al alcance") if x["alcance"]
                             else f"{x['nombre']} sin conexión" for x in d)
        return "Procivil abierto · " + chk
    if id_ == "dev":
        pth = f"{Path.home()}/.local/bin:{Path.home()}/.npm-global/bin:" + os.environ.get("PATH", "")
        async def _dev():   # de atrás hacia delante: Gemini, Agy-Fast (1/4 de abajo) y GitHub (3/4 de arriba) encima
            tres = UW_H * 3 // 4
            await _abrir_en_uw([*NAVEGADOR, "--new-window", DECK_URLS["gemini"]], (0, 0, UW_W, UW_H), 12)
            if shutil.which("konsole") and shutil.which("agy-fast", path=pth):
                await _abrir_en_uw(["konsole", "--workdir", str(Path.home()), "-e", "bash", "-c", "agy-fast; exec bash"],
                                   (0, tres, UW_W, UW_H - tres), 12, {**os.environ, "PATH": pth})
            await _abrir_en_uw([*NAVEGADOR, "--new-window", "https://github.com"], (0, 0, UW_W, tres), 12)
        asyncio.create_task(_dev())
        return "Espacio Dev: GitHub, Agy-Fast y Gemini"
    return ""


def _texto_volumen(r):
    """«Volume: 0.45 [MUTED]» (wpctl get-volume) → «Volumen al 45 %» (el deck pinta la barra con el número)."""
    m = re.search(r"Volume:\s*([\d.]+)", r or "")
    if not m:
        return r or "Hecho."
    return f"Volumen al {round(float(m.group(1)) * 100)} %" + (" (silenciado)" if "MUTED" in r else "")


assert _texto_volumen("Volume: 0.45 [MUTED]") == "Volumen al 45 % (silenciado)" and _texto_volumen("") == "Hecho."


async def _deck_brillo(delta):
    mx = int((await acciones._run([*acciones.BRILLO, "brightnessMax"]))[1].split()[-1])
    act = int((await acciones._run([*acciones.BRILLO, "brightness"]))[1].split()[-1])
    nuevo = max(1, min(mx, act + round(mx * delta / 100)))
    await acciones._run([*acciones.BRILLO, "setBrightness", "i", str(nuevo)])
    return f"Brillo al {round(100 * nuevo / mx)} %"


def _deck_matar(pid):
    """Solo grupos que _procesos_sync marca como «si» o «mira» (nunca Delta, Claude ni el sistema); se vuelve a comprobar aquí."""
    g = next((g for g in _procesos_sync()["grupos"] if g["pid"] == pid), None)
    if not g or g["tipo"] not in ("si", "mira"):
        return {"ok": False, "msg": "Ese proceso no se puede cerrar desde aquí"}
    try:
        os.kill(pid, 15)
    except OSError as e:
        return {"ok": False, "msg": f"No se pudo cerrar {g['nombre']}: {e.strerror}"}
    return {"ok": True, "msg": f"Cerrando {g['nombre']}"}


CAJA_SSH = config.dato("caja_ssh") if config.activa("caja") else ""   # la caja auxiliar: ahí viven los bots de chollos
_ID_CHOLLO = __import__("re").compile(r"[a-z0-9_]{1,40}")


async def _chollos(op, arg=None, datos=None, espera=25):
    """Chollos «a la carta»: ordena por SSH a chollos_carta/a_la_carta.py de la caja.
    Sin shell del usuario: el id va validado y los datos de la búsqueda por stdin como JSON."""
    if arg is not None and not _ID_CHOLLO.fullmatch(str(arg)):
        return {"ok": False, "error": "id no válido"}
    carpeta = config.dato("caja_chollos")
    if not (carpeta and re.fullmatch(r"\w[\w.-]*@\w[\w.-]*", CAJA_SSH)):
        return {"ok": False, "error": "los chollos no están configurados (Configuración → Caja auxiliar)"}
    # se ejecuta como el dueño de la carpeta, no como root
    remoto = (f'cd {shlex.quote(carpeta)} && runuser -u "$(stat -c %U .)" -- venv/bin/python a_la_carta.py '
              + op + (f" {arg}" if arg else ""))
    try:
        p = await asyncio.create_subprocess_exec(
            "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", CAJA_SSH, remoto,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, _ = await asyncio.wait_for(p.communicate(json.dumps(datos).encode() if datos is not None else b""), espera)
    except asyncio.TimeoutError:
        p.kill()
        return {"ok": False, "error": "la caja tarda demasiado"}
    except OSError as e:
        return {"ok": False, "error": f"no puedo lanzar ssh: {e.strerror}"}
    ult = (out.decode(errors="replace").strip().splitlines() or [""])[-1]
    try:
        r = json.loads(ult)
    except ValueError:
        return {"ok": False, "error": "la caja no contesta (¿apagada o sin red?)"}
    return r


async def _deck_chollos(a, r):
    if a == "chollos_resultados":   # carpeta: resumen por búsqueda, o los anuncios de una (para verlos y descargarlos)
        res = await _chollos("resultados", arg=r.get("id") or None)
        if res.get("ok") is False:
            return {"ok": False, "msg": res.get("error") or "Fallo en la caja"}
        return {"ok": True, "msg": "", "resumen": res.get("resumen"), "id": res.get("id"), "items": res.get("items")}
    if a == "chollos_guardar":
        res = await _chollos("guardar", datos=r.get("b") or {})
        txt = "Búsqueda guardada"
    elif a == "chollos_borrar":
        res = await _chollos("borrar", arg=r.get("id"))
        txt = "Búsqueda quitada"
    elif a == "chollos_ahora":
        ident = r.get("id")
        if not ident and r.get("b"):   # «Buscar ya» desde el formulario: se guarda y se lanza
            g = await _chollos("guardar", datos=r["b"])
            if g.get("ok") is False:
                return {"ok": False, "msg": g.get("error") or "Fallo en la caja"}
            ident = g.get("id")
        res = await _chollos("ahora", arg=ident, espera=150)
        txt = f"{res.get('chollos', 0)} chollos · lo que sea nuevo ya va a tu Telegram" if res.get("chollos") else "Sin chollos por ahora"
    else:
        res, txt = {"ok": True}, ""
    if res.get("ok") is False:
        return {"ok": False, "msg": res.get("error") or "Fallo en la caja"}
    lista = await _chollos("lista")
    if lista.get("ok") is False:
        return {"ok": False, "msg": lista.get("error") or "Fallo en la caja"}
    return {"ok": True, "msg": txt, "chollos": lista.get("busquedas", []), "imprimiendo": bool(lista.get("imprimiendo"))}


async def _deck(ST, r):
    a = str(r.get("a", ""))
    try:
        if a in DECK_URLS:
            antes = await _ventanas()
            subprocess.Popen([*NAVEGADOR, "--new-window", DECK_URLS[a]], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            asyncio.create_task(_a_principal(antes))
            return {"ok": True, "msg": "Abriendo " + a}
        if a in DECK_TERMS:
            tit, cmd = DECK_TERMS[a]
            pth = f"{Path.home()}/.local/bin:{Path.home()}/.npm-global/bin:" + os.environ.get("PATH", "")
            if not shutil.which(cmd, path=pth) or not shutil.which("konsole"):
                return {"ok": False, "msg": f"No encuentro {cmd} o Konsole en este PC"}
            antes = await _ventanas()
            asyncio.create_task(_a_principal(antes))
            if cmd == "claude":  # directo a Claude, no al OmniRoute de settings.json
                cmd = shlex.join(a for a in acciones.CLAUDE_CLI if a != "DELTA_ORIGEN=1")  # es tu terminal, no un encargo de Delta
            subprocess.Popen(["konsole", "--workdir", str(Path.home()), "-e", "bash", "-c", f'{cmd}; exec bash'],
                             start_new_session=True, env={**os.environ, "PATH": pth},
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"ok": True, "msg": "Abriendo " + tit}
        if a == "feed_abrir":   # solo titulares del feed que el servidor ya tiene: nunca una URL que mande el cliente
            f = S.get("feed") or []
            n = int(r.get("n", -1))
            if not 0 <= n < len(f):
                return {"ok": False, "msg": "Ese titular ya no está"}
            asyncio.create_task(_abrir_en_uw([*NAVEGADOR, "--new-window", f[n]["u"]], None, 12))
            return {"ok": True, "msg": "Abriendo la noticia"}
        if a in ("chollos_lista", "chollos_guardar", "chollos_borrar", "chollos_ahora", "chollos_resultados"):
            return await _deck_chollos(a, r)
        if a.startswith("espacio_"):
            m = await _espacio(a[8:])
            return {"ok": bool(m), "msg": m or "Espacio desconocido"}
        if a == "orca":
            antes = await _ventanas()
            asyncio.create_task(_a_principal(antes, 60))
            subprocess.Popen(["flatpak", "run", "com.orcaslicer.OrcaSlicer"], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"ok": True, "msg": "Abriendo OrcaSlicer"}
        if a == "notas":
            DECK_NOTAS.mkdir(parents=True, exist_ok=True)
            antes = await _ventanas()
            asyncio.create_task(_a_principal(antes))
            subprocess.Popen(["xdg-open", str(DECK_NOTAS)], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"ok": True, "msg": "Abriendo los apuntes"}
        if a in ("vol_mas", "vol_menos"):
            await acciones.volumen("subir" if a == "vol_mas" else "bajar", 5)
            return {"ok": True, "msg": _texto_volumen(await acciones.volumen("consultar"))}
        if a == "pantalla_principal":
            # apaga todo menos eDP-1 (la ultrawide); la pantalla de la Ally con el deck sigue encendida.
            # Segunda pulsación = encender (el estado de kscreen no es fiable, lo guardo yo)
            global _PRINCIPAL_OFF
            _PRINCIPAL_OFF = not _PRINCIPAL_OFF
            args = ["--dpms", "off", "--dpms-excluded", "eDP-1"] if _PRINCIPAL_OFF else ["--dpms", "on"]
            p = await asyncio.create_subprocess_exec("kscreen-doctor", *args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            await p.wait()
            return {"ok": True, "msg": "Pantalla principal apagada" if _PRINCIPAL_OFF else "Pantalla principal encendida"}
        if a in ("brillo_mas", "brillo_menos"):
            return {"ok": True, "msg": await _deck_brillo(10 if a == "brillo_mas" else -10)}
        if a in ("brillo_fijar", "vol_fijar"):   # deslizador del deck: valor absoluto 0-100; sin «v» solo dice el nivel
            if "v" not in r:
                return {"ok": True, "msg": await _deck_brillo(0) if a == "brillo_fijar"
                        else _texto_volumen(await acciones.volumen("consultar"))}
            v = max(0, min(100, int(r["v"])))
            if a == "vol_fijar":
                await acciones.volumen("fijar", v)
                return {"ok": True, "msg": _texto_volumen(await acciones.volumen("consultar"))}
            await acciones.brillo(max(1, v))
            return {"ok": True, "msg": f"Brillo al {max(1, v)} %"}
        if a == "hablar":  # vale con Delta en silencio, en privacidad o dormido: es un toque tuyo
            if acciones.silencio_total():
                import proactivo
                await proactivo.silencio_total("0")
            ST["privacidad"] = False
            acciones.activar()
            return {"ok": True, "msg": "Te escucho"}
        if a == "reiniciar":
            subprocess.Popen([str(Path(__file__).with_name("reiniciar.sh"))], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"ok": True, "msg": "Reiniciando Delta…"}
        if a == "apagar":
            subprocess.Popen(["systemctl", "poweroff"], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"ok": True, "msg": "Apagando el PC…"}
        if a == "matar":
            return await asyncio.to_thread(_deck_matar, int(r.get("pid")))
        if a == "log":  # por qué falló un trabajo: el final de su log
            n = str(r.get("n", ""))
            if n not in ST["trabajos"]:
                return {"ok": False, "msg": "Ese trabajo ya no está"}
            f = acciones.TRABAJOS / f"{n}.log"
            return {"ok": True, "msg": f.read_text(errors="replace")[-900:].strip() if f.exists() else "Sin log"}
    except Exception as e:
        return {"ok": False, "msg": f"Falló: {str(e)[:120]}"}
    return {"ok": False, "msg": "Acción desconocida"}


def _config_para_panel():
    return {**config.para_panel(), "tarjetas": disposicion.NOMBRES,
            "ocultas": disposicion.efectiva(time.strftime("%H:%M"))["ocultas"]}


def _config_guardar(m):
    """Lo que manda la pantalla de configuración: config.json, .env y qué tarjetas se ven."""
    try:
        pedido, secretos = m.get("config") or {}, m.get("secretos") or {}
        guardado = config.guardar(pedido, secretos)
        for t, oculta in (m.get("ocultas") or {}).items():
            if t in disposicion.NOMBRES:
                disposicion.orden(f"{'ocultar' if oculta else 'mostrar'} {t}")
        r = {"ok": True, **_config_para_panel()}
        r["pendiente"] = r["pendiente"] or bool(secretos)
        escrito = " ".join(str(pedido.get("nombre") or "").split())
        if escrito != guardado["nombre"]:
            r["aviso"] = f"El nombre solo admite de 2 a 24 letras: se ha quedado en «{guardado['nombre']}»."
        return r
    except Exception as e:
        return {"ok": False, "error": f"No se ha podido guardar: {e}"}


async def _config_detectar(ws):
    try:
        r = await raton.detectar()
    except Exception:
        r = None
    await ws.send_str(json.dumps({"config_detectado": r}))


async def _ws(request):
    # Los WebSocket no tienen CORS: sin esto cualquier web abierta leería la conversación y pulsaría botones.
    if request.headers.get("Origin") not in ORIGENES:
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse()
    await ws.prepare(request)
    ws["visto"] = _por_clave(snapshot(request.app["ST"]))
    _clientes.add(ws)
    try:
        await ws.send_str("{" + ",".join(f"{json.dumps(k)}:{v}" for k, v in ws["visto"].items()) + "}")  # completo al conectar; luego, solo diferencias
        async for m in ws:
            if _de_la_tele(request):
                continue  # la tele solo mira
            try:  # el navegador manda su posición {"geo":[lat,lon]} o un botón {"cmd":"privacidad"}
                msg = json.loads(m.data)
                if isinstance(msg.get("llave"), (int, float)):
                    _llave(msg["llave"])
                if msg.get("config"):
                    await ws.send_str(json.dumps({"config_res": _config_para_panel()}))
                if isinstance(msg.get("config_guardar"), dict):
                    await ws.send_str(json.dumps({"config_guardada": _config_guardar(msg["config_guardar"])}))
                if msg.get("config_detectar"):
                    acciones.tarea(_config_detectar(ws))
                if isinstance(msg.get("disposicion"), str):  # «Personalizar» del panel: la misma orden de texto que la voz; solo desde el PC
                    await ws.send_str(json.dumps({"disposicion_res": disposicion.orden(msg["disposicion"][:80])}))
                if isinstance(msg.get("deck"), dict):  # teclas del deck táctil
                    res = await _deck(request.app["ST"], msg["deck"])
                    await ws.send_str(json.dumps({"deck_res": {**res, "a": msg["deck"].get("a")}}))
                if isinstance(msg.get("pegar"), str):
                    _pegar(request.app["ST"], msg["pegar"])
                if isinstance(msg.get("encargo"), str) and msg["encargo"].strip():  # delta_pide.py (Claude Code)
                    await acciones.encargo_claude(msg["encargo"].strip()[:2000])
                if isinstance(msg.get("teclado"), dict):  # el bocadillo del modo teclado: solo el texto y el id del modelo
                    import teclado
                    r = msg["teclado"]
                    acciones.tarea(_teclado(ws, str(r.get("texto", "")), str(r.get("modelo", ""))))
                if msg.get("omni"):  # el panel «OmniRoute»: modelos, cuotas y gasto (solo lectura)
                    import teclado
                    await ws.send_str(json.dumps({"omni_res": await asyncio.to_thread(teclado.info)}))
                if msg.get("equipo"):  # la pantalla «Equipo»: agentes, cuotas y tareas (solo lectura)
                    import equipo, equipo_delta
                    await asyncio.to_thread(equipo.arrancar_omniroute)  # el coordinador y lo pesado pasan por él
                    await ws.send_str(json.dumps({"equipo_res": await asyncio.to_thread(equipo_delta.panorama)}))
                if isinstance(msg.get("equipo_pedir"), str):  # su chat: el coordinador propone un plan, no ejecuta nada
                    acciones.tarea(_equipo_pedir(ws, msg["equipo_pedir"][:1000]))
                if isinstance(msg.get("equipo_lanzar"), str):  # el «Adelante» de ese plan: solo su id
                    import equipo_delta
                    await ws.send_str(json.dumps({"equipo_lanzado": equipo_delta.lanzar(msg["equipo_lanzar"][:20])}))
                if isinstance(msg.get("equipo_reanudar"), dict):  # «Adelante»/«Que compitan»/«Sin competir» de una tarea que espera
                    import equipo_delta
                    r = msg["equipo_reanudar"]
                    par = r.get("paralelo") if isinstance(r.get("paralelo"), bool) else None
                    await ws.send_str(json.dumps({"equipo_lanzado": equipo_delta.reanudar(str(r.get("id"))[:40], par)}))
                if isinstance(msg.get("notif_abrir"), str):  # clic en una notificación del móvil: su texto, solo a quien pregunta
                    import movil
                    await ws.send_str(json.dumps({"notif": await movil.notificacion(msg["notif_abrir"])}))
                if msg.get("rend") in rendimiento.MODOS or isinstance(msg.get("fan"), bool):  # tarjeta Sistema: modo de rendimiento / ventiladores
                    try:
                        if msg.get("rend"):
                            await asyncio.to_thread(rendimiento.aplicar_modo, msg["rend"])
                        else:
                            await asyncio.to_thread(rendimiento.fijar_ventiladores, msg["fan"])
                    except Exception as e:
                        print(f"⚠️ rendimiento: {e}", flush=True)
                    S["rend"] = await asyncio.to_thread(rendimiento.estado)
                if isinstance(msg.get("notif_responder"), dict):  # el «Enviar» de la ventana: lo escribe y lo pulsa el usuario
                    import movil
                    r = msg["notif_responder"]
                    await ws.send_str(json.dumps({"notif_res": await movil.responder_id(str(r.get("id")), str(r.get("texto", ""))[:1000])}))
                if msg.get("cmd") in ("privacidad", "modo", "dormir", "permitir", "denegar", "cerrar_visor", "quitar_tarjeta", "vista_panel", "tiempo", "estudio", "reset_estable", "tema_nothing", "tema_ios", "cambiar_tema",
                                      "silencio_on", "silencio_off", "invisible_on", "invisible_off", "cerrar_delta", "boton"):
                    _cmd(request.app["ST"], msg["cmd"])
                g = msg.get("geo")
                if g and len(g) == 3 and all(isinstance(x, (int, float)) for x in g) and g[2] <= PRECISA:
                    g = [round(g[0], 2), round(g[1], 2)]  # ~1 km: sobra para el tiempo
                    if not GEO.exists() or json.loads(GEO.read_text()) != g:
                        GEO.write_text(json.dumps(g))
                        _geo_nuevo.set()
            except Exception:
                pass
    finally:
        _clientes.discard(ws)
    return ws


def _por_clave(sn):
    """El estado con cada clave ya en JSON: se compara y se envía por claves, y no depende de que ST cambie por dentro."""
    return {k: json.dumps(v) for k, v in sn.items()}


def _dif(antes, ahora):
    """Mensaje con solo lo que cambia entre dos estados de _por_clave ({"dif": {...}, "quita": [...]}); None si son iguales.
    La hora, el nivel del micro o un paso nuevo ya no arrastran el plan de estudio, los agentes y las notificaciones."""
    cambia = [k for k in ahora if antes.get(k) != ahora[k]]
    quita = [k for k in antes if k not in ahora]
    if not (cambia or quita):
        return None
    return ('{"dif":{' + ",".join(f"{json.dumps(k)}:{ahora[k]}" for k in cambia) + "}"
            + (',"quita":' + json.dumps(quita) if quita else "") + "}")


async def _difundir(sn):
    """A cada cliente, lo que ha cambiado desde lo último que ÉL recibió (el estado completo se le dio al conectar)."""
    ahora, envios = _por_clave(sn), []
    for c in list(_clientes):
        m = _dif(c.get("visto", {}), ahora)
        if m:
            c["visto"] = ahora
            envios.append(c.send_str(m))
    await asyncio.gather(*envios, return_exceptions=True)


async def _difusor(ST):
    volver = None
    while True:
        await asyncio.sleep(0.4)
        try:
            sn = snapshot(ST)
            _vigila(sn)
            # pide permiso: al panel, que saca el bocadillo Sí/No; contestado, vuelve a la vista que había
            ahora = VISTA.read_text().strip() if VISTA.exists() else "panel"
            if sn["confirma"] and volver is None:
                volver = ahora
                if ahora != "panel":
                    vista("panel")
            elif not sn["confirma"] and volver is not None:
                if volver != "panel" and ahora == "panel":  # si el usuario cambió de vista entretanto, se respeta
                    vista(volver)
                volver = None
            if S["modo"] == "alertas":
                sn["nuevas"] = S["nuevas"] = 0
            await _difundir(sn)
        except Exception as e:
            print(f"panel: {e}")


# ---- modo espera: recorrido de la impresión en vivo (solo GET a Moonraker) ----
async def _vivo(request):
    try:
        async with httpx.AsyncClient(timeout=4) as c:
            r = await c.get(f"{acciones.MOONRAKER}/printer/objects/query?print_stats&virtual_sdcard&motion_report=live_position")
        st = r.json()["result"]["status"]
        return web.json_response({"archivo": st["print_stats"]["filename"], "estado": st["print_stats"]["state"],
                                  "pos": st["virtual_sdcard"]["file_position"], "tam": st["virtual_sdcard"]["file_size"],
                                  "boquilla": st["motion_report"]["live_position"][:3]})
    except Exception:
        return web.json_response({"estado": "offline"})


async def _gcode(request):
    """Solo el archivo que se está imprimiendo: el panel no puede pedir rutas arbitrarias."""
    archivo = (S.get("impresora") or {}).get("archivo")
    if not archivo or request.match_info["n"] != archivo:
        raise web.HTTPNotFound()
    resp = web.StreamResponse(headers={"Content-Type": "text/plain; charset=latin-1"})
    await resp.prepare(request)
    async with httpx.AsyncClient(timeout=60) as c:
        async with c.stream("GET", f"{acciones.MOONRAKER}/server/files/gcodes/{urllib.parse.quote(archivo)}") as r:
            async for trozo in r.aiter_bytes(1 << 16):
                await resp.write(trozo)
    return resp


_meta: dict = {}  # metadatos del G-code por archivo: no cambian mientras se imprime


async def _meta_de(c, archivo):
    if archivo and archivo not in _meta:
        _meta[archivo] = (await c.get("/server/files/metadata", params={"filename": archivo})).json()["result"]
    return _meta.get(archivo)


async def _todo(request):
    """Pantalla completa de la impresora: todo lo que Moonraker sabe (solo GET)."""
    q = "&".join(urllib.parse.quote(o) for o in ("print_stats", "virtual_sdcard", "extruder", "heater_bed", "fan",
         "heater_fan ventilador_hotend", "gcode_move", "toolhead", "motion_report", "display_status", "idle_timeout",
         "system_stats", "webhooks", "mcu"))
    try:
        async with httpx.AsyncClient(timeout=5, base_url=acciones.MOONRAKER) as c:
            st, tot, temps, info = await asyncio.gather(c.get("/printer/objects/query?" + q), c.get("/server/history/totals"),
                                                        c.get("/server/temperature_store"), c.get("/printer/info"))
            st = st.json()["result"]["status"]
            meta = await _meta_de(c, st["print_stats"]["filename"])
        temps = {k: {n: v[n][-600::5] for n in ("temperatures", "targets", "powers") if n in v}  # 10 min, 1 de cada 5 s
                 for k, v in temps.json()["result"].items() if k in ("extruder", "heater_bed")}
        return web.json_response({"st": st, "meta": meta, "tot": tot.json()["result"]["job_totals"], "temps": temps,
                                  "info": info.json()["result"], "quedan": (S.get("impresora") or {}).get("quedan")})
    except Exception as e:
        return web.json_response({"error": str(e)})


async def _miniatura(request):
    """La miniatura grande que guarda OrcaSlicer en el G-code en curso (nada de rutas arbitrarias)."""
    archivo = (S.get("impresora") or {}).get("archivo")
    m = _meta.get(archivo) or {}
    if not m.get("thumbnails"):
        raise web.HTTPNotFound()
    rel = str(Path(archivo).parent / max(m["thumbnails"], key=lambda t: t["width"])["relative_path"])  # Path quita el «./»
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.get(f"{acciones.MOONRAKER}/server/files/gcodes/{urllib.parse.quote(rel)}")
    if r.status_code != 200:
        raise web.HTTPNotFound()
    return web.Response(body=r.content, content_type="image/png", headers={"Cache-Control": "max-age=3600"})


# ---- pantalla completa del sistema: procesos por RAM y cuáles se pueden cerrar ----
NO_TOCAR = {"kwin_wayland", "plasmashell", "Xwayland", "ksmserver", "kded6", "pipewire", "pipewire-pulse", "wireplumber",
            "dbus-broker", "dbus-daemon", "systemd", "xdg-desktop-portal", "xdg-desktop-portal-kde", "xdg-desktop-portal-gtk",
            "xdg-document-portal", "xdg-permission-store", "kactivitymanagerd", "kglobalacceld", "kwalletd6", "ksecretd",
            "polkit-kde-authentication-agent-1", "at-spi-bus-launcher", "at-spi2-registryd", "gvfsd", "kdeconnectd",
            "org_kde_powerdevil", "plasma-keyboard", "xembedsniproxy", "gmenudbusmenuproxy", "ibus-daemon"}
POR_QUE = {"kdeconnectd": "Delta lo usa para el móvil", "plasma-keyboard": "entrada de texto de Plasma"}
CERRABLES = {"chrome": "navegador: cierra las pestañas que no uses", "firefox": "navegador: cierra pestañas",
             "Telegram": "se cierra y se abre cuando haga falta", "orca-slicer": "OrcaSlicer: ciérralo si no estás laminando",
             "blender": "ciérralo si no lo usas", "baloo_file": "indexador de archivos de KDE: se puede parar",
             "baloo_file_extractor": "indexador de archivos de KDE: se puede parar",
             "akonadi_control": "correo y agenda de KDE: si no usas KMail sobra", "ollama": "modelo local: libera mucha RAM si no lo usas",
             "acestreamengine": "AceStream: ciérralo si no estás viendo nada", "node": "servidor de desarrollo (p. ej. Nothing Weather)",
             "krema": "dock: prescindible", "plasma-discover": "tienda de apps: sobra abierta", "packagekitd": "actualizaciones en segundo plano",
             "spotify": "ciérralo si no suena", "vlc": "ciérralo si no reproduce", "code": "editor: ciérralo si no lo usas"}
_ticks_prev: dict = {}
_t_prev = 0.0


def _procesos_sync():
    global _ticks_prev, _t_prev
    yo, hz, ahora = os.getuid(), os.sysconf("SC_CLK_TCK"), time.monotonic()
    P = {}
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            st = (d / "stat").read_text()
            comm, resto = st[st.index("(") + 1:st.rindex(")")], st[st.rindex(")") + 2:].split()
            cmd = (d / "cmdline").read_bytes().split(b"\0")
            if not cmd[0]:
                continue  # hilos del kernel
            uid = d.stat().st_uid
            try:  # PSS: lo que de verdad se liberaría (reparte la memoria compartida); solo legible en procesos propios
                mem = int(next(l for l in (d / "smaps_rollup").read_text().splitlines() if l.startswith("Pss:")).split()[1])
            except (OSError, StopIteration):
                mem = int(next(l for l in (d / "status").read_text().splitlines() if l.startswith("VmRSS:")).split()[1])
            arg = [a.decode(errors="replace") for a in cmd if a]
            exe = Path(arg[0].split()[0]).name
            if exe.startswith("python") and len(arg) > 1 and not arg[1].startswith("-"):
                exe = Path(arg[1]).name
            P[int(d.name)] = {"ppid": int(resto[1]), "exe": exe, "ticks": int(resto[11]) + int(resto[12]), "mem": mem,
                              "uid": uid, "cmd": " ".join(arg)[:2000]}
        except (OSError, ValueError, StopIteration):
            continue
    dt = (ahora - _t_prev) or 1
    G = {}
    for pid, p in P.items():
        raiz = pid  # un programa = su proceso raíz con el mismo ejecutable (chrome y sus 30 hijos cuentan como uno)
        while P.get(P[raiz]["ppid"], {}).get("exe") == p["exe"]:
            raiz = P[raiz]["ppid"]
        g = G.setdefault(raiz, {"exe": p["exe"], "n": 0, "kb": 0, "cpu": 0.0, "uid": P[raiz]["uid"], "cmd": P[raiz]["cmd"]})
        g["n"] += 1
        g["kb"] += p["mem"]
        if pid in _ticks_prev:
            g["cpu"] += 100 * (p["ticks"] - _ticks_prev[pid]) / hz / dt
    _ticks_prev, _t_prev = {pid: p["ticks"] for pid, p in P.items()}, ahora
    out = []
    for raiz, g in sorted(G.items(), key=lambda x: -x[1]["kb"])[:30]:
        e, cmd = g["exe"], g["cmd"]
        if "gemini-live-assistant" in cmd or e == "assistant.py":
            nombre, tipo, por = ("Delta" if e == "assistant.py" else "Delta · panel"), "no", "es Delta"
        elif e in ("claude", "claude-desktop"):
            nombre, tipo, por = "Claude Code" if e == "claude" else "Claude (app)", "no", "con él trabajamos"
        elif e in CERRABLES or "acestream" in cmd.lower():
            nombre, tipo, por = e, "si", CERRABLES.get(e, "AceStream: ciérralo si no estás viendo nada")
        elif g["uid"] != yo:
            nombre, tipo, por = e, "no", "servicio del sistema"
        elif e in NO_TOCAR:
            nombre, tipo, por = e, "no", POR_QUE.get(e, "parte del escritorio")
        else:
            nombre, tipo, por = e, "mira", ""
        out.append({"nombre": nombre, "pid": raiz, "n": g["n"], "mb": round(g["kb"] / 1024), "cpu": round(g["cpu"]), "tipo": tipo, "por": por})
    m = {k: int(v.split()[0]) for k, v in (l.split(":", 1) for l in Path("/proc/meminfo").read_text().splitlines())}
    zram = [l.split() for l in Path("/proc/swaps").read_text().splitlines()[1:]]
    du = __import__("shutil").disk_usage(Path.home())  # en Bazzite «/» es composefs: siempre al 100 %
    # S["sistema"] va primero: sus ram/swap en % no deben pisar el detalle
    return {**(S.get("sistema") or {}), "grupos": out, "nproc": len(P), "nucleos": os.cpu_count(), "carga": os.getloadavg(),
            "arranque": float(Path("/proc/uptime").read_text().split()[0]),
            "ram": {"total": m["MemTotal"] // 1024, "disp": m["MemAvailable"] // 1024, "cache": (m["Cached"] + m["Buffers"]) // 1024},
            "swap": [{"dev": z[0], "mb": int(z[2]) // 1024, "usado": int(z[3]) // 1024} for z in zram],
            "disco": {"total": du.total >> 30, "libre": du.free >> 30}}


async def _procesos(request):
    return web.json_response(await asyncio.to_thread(_procesos_sync))


async def _error_panel(request):
    try:
        data = await request.json()
        msg = data.get("msg", "")
        url = data.get("url", "")
        line = data.get("line", "")
        col = data.get("col", "")
        stack = data.get("stack", "")
        linea_log = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] ERROR JS PANEL: {msg} en {url}:{line}:{col}\n"
        if stack:
            linea_log += f"Stack:\n{stack}\n"
        print(f"❌ [JS PANEL ERROR] {msg} ({url}:{line}:{col})")
        with open(AQUI / "panel_error.log", "a", encoding="utf-8") as f:
            f.write(linea_log)
    except Exception as e:
        print(f"Error procesando error de panel: {e}")
    return web.json_response({"ok": True})


# ---- llave inglesa: alertas que el usuario marca para que Claude las arregle cuando el PC esté desahogado ----
ARREGLOS = AQUI / "arreglos.json"  # sobrevive a los reinicios
CALMA = {"cpu": 45, "ram": 80}     # por debajo en dos lecturas seguidas (1 min) y sin que Delta ni Claude estén liados
ARREGLA = ("Arregla esta alerta que salió en el panel de Delta y que el usuario marcó con la llave inglesa para que se "
           "arreglara cuando el PC estuviera libre: «{txt}» (a las {t}). Busca la causa (código, salida de Delta, "
           "journalctl --user) y arréglala si es un fallo de Delta. Si es algo externo que no se arregla con código "
           "(red, hardware, otro servicio), no cambies nada y explica por qué.")
S["arreglos"] = [dict(a, estado="pendiente") if a["estado"] == "en curso" else a  # se cortó con un reinicio: otra vez
                 for a in (json.loads(ARREGLOS.read_text()) if ARREGLOS.exists() else [])]


def _guardar_arreglos():
    S["arreglos"] = [a for a in S["arreglos"] if a["estado"] in ("pendiente", "en curso")] + \
                    [a for a in S["arreglos"] if a["estado"] not in ("pendiente", "en curso")][-10:]
    ARREGLOS.write_text(json.dumps(S["arreglos"], ensure_ascii=False, indent=1))


def _llave(nid):
    """Clic en la llave: encola la alerta; otro clic la quita si aún no ha empezado."""
    a = next((a for a in S["arreglos"] if a["id"] == nid), None)
    if a:
        if a["estado"] != "en curso":
            S["arreglos"].remove(a)
    elif (n := next((n for n in S["notifs"] if n["id"] == nid and n.get("fix")), None)):
        S["arreglos"].append({"id": nid, "t": n["t"], "txt": n["txt"], "estado": "pendiente"})
    _guardar_arreglos()


async def _poll_arreglos(ST):
    import claude_acp  # aquí y no arriba: claude_acp importa panel
    calma = 0
    while True:
        await asyncio.sleep(30)
        try:
            for a in S["arreglos"]:
                if a["estado"] == "en curso" and not claude_acp.ocupado():
                    a["estado"] = claude_acp._estado.get("ultimo", "hecho")
                    a["res"] = claude_acp._estado["texto"].strip()[-400:]
                    _guardar_arreglos()
            s = S["sistema"] or {}
            libre = (s.get("cpu", 100) < CALMA["cpu"] and s.get("ram", 100) < CALMA["ram"]
                     and _estado(ST) in ("dormido", "escuchando") and not claude_acp.ocupado())
            calma = calma + 1 if libre else 0
            pend = next((a for a in S["arreglos"] if a["estado"] == "pendiente"), None)
            if pend and calma >= 2:
                pend["estado"], pend["inicio"] = "en curso", time.strftime("%H:%M")
                _guardar_arreglos()
                await claude_acp.mejorar_delta(ARREGLA.format(**pend), voz=False)
                calma = 0
        except Exception as e:
            print(f"arreglos: {e}")


async def start(ST, voz):
    """Arranca el servidor en 127.0.0.1; devuelve True si quedó escuchando."""
    S["voz"] = voz
    try:
        app = web.Application(middlewares=[_guardia])
        app["ST"] = ST
        # no-cache: sin él Chromium daba por bueno el fondo.js viejo un buen rato (caché heurística por Last-Modified)
        # y un cambio del panel no se veía ni recargando (2026-10-21). Con no-cache revalida por ETag.
        nc = {"Cache-Control": "no-cache"}
        app.router.add_get("/", lambda r: _con_version("index.html", "text/html"))
        app.router.add_get("/ws", _ws)
        app.router.add_get("/deck", lambda r: _con_version("deck.html", "text/html"))
        app.router.add_static("/fonts", AQUI / "panel" / "fonts")
        app.router.add_static("/deck_ico", AQUI / "panel" / "deck_ico")
        for js in ("config.js", "fondo.js", "orbe.js", "blob.js", "tiempo.js", "teclado.js", "visor.js", "tarjeta.js", "notifs.js", "disposicion.js", "equipo.js"):
            app.router.add_get("/" + js, lambda r, js=js: _con_version(js, "application/javascript"))
        for js in ("three.module.js", "novedades.json"):
            app.router.add_get("/" + js, lambda r, js=js: web.FileResponse(AQUI / "panel" / js, headers=nc))
        app.router.add_get("/impresora/vivo", _vivo)
        app.router.add_get("/impresora/gcode/{n}", _gcode)
        app.router.add_get("/impresora/todo", _todo)
        app.router.add_get("/impresora/miniatura", _miniatura)
        app.router.add_get("/sistema/procesos", _procesos)
        app.router.add_post("/api/error_panel", _error_panel)
        for ruta, h in RUTAS:
            app.router.add_get(ruta, h)
        for ruta, h in RUTAS_POST:
            app.router.add_post(ruta, h)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", PORT).start()
        if ip := ip_para_la_tele():  # para la tele del salón (ver _guardia)
            ORIGENES.add(f"http://{ip}:{PORT}")
            try:
                await web.TCPSite(runner, ip, PORT).start()
            except OSError as e:
                print(f"Panel no disponible para la tele: {e}")
    except Exception as e:
        print(f"Panel no disponible: {e}")
        return False
    pollers = [_poll_sistema, _poll_audio, _poll_agenda, _poll_feed]
    if config.activa("impresora") and config.dato("moonraker_url"):
        pollers.append(_poll_impresora)
    if config.activa("clima"):
        pollers.append(_poll_clima)
    if config.activa("movil"):
        pollers.append(_poll_dispositivos)
    for f in pollers:
        acciones.tarea(f())
    acciones.tarea(_poll_arreglos(ST))
    acciones.tarea(_difusor(ST))
    import raton  # botones del ratón elegidos en Config
    acciones.tarea(raton.vigilar(ST))
    print(f"Panel en http://127.0.0.1:{PORT}")
    return True


# ---- herramienta para Gemini ----
def _es(x):  # descripción en español si wttr la da
    return (x.get("lang_es") or x["weatherDesc"])[0]["value"]


async def consultar_clima(lugar="", dias=1):
    """Tiempo actual y previsión (hasta 3 días) de un sitio; sin sitio, el del usuario (GPS del panel)."""
    try:
        dias = max(1, min(3, int(dias or 1)))
        lugar = lugar or await posicion()
        async with httpx.AsyncClient(timeout=10) as c:
            j = (await c.get(f"https://wttr.in/{lugar}", params={"format": "j1", "lang": "es"})).json()
        cur = j["current_condition"][0]
        zona = j["nearest_area"][0]["areaName"][0]["value"]
        out = [f"{zona}: ahora {cur['temp_C']}°C (sensación {cur['FeelsLikeC']}°), {_es(cur)}, viento {cur['windspeedKmph']} km/h {cur['winddir16Point']}, humedad {cur['humidity']}%."]
        for d, w in enumerate(j["weather"][:dias]):
            h = w["hourly"]
            out.append(f"{['Hoy', 'Mañana', 'Pasado mañana'][d]} ({w['date']}): {w['mintempC']}° a {w['maxtempC']}°, {_es(h[4])}, "
                       f"lluvia hasta {max(int(x['chanceofrain']) for x in h)}%, viento hasta {max(int(x['windspeedKmph']) for x in h)} km/h, UV {w['uvIndex']}.")
        return " ".join(out)
    except Exception as e:
        return f"No pude consultar el tiempo: {e}"


async def fijar_ubicacion(lugar):
    if lugar.strip().lower() in ("", "auto", "automática", "automatica", "borrar"):
        FIJA.unlink(missing_ok=True)
        _geo_nuevo.set()
        return "Ubicación fija borrada: vuelvo a situarme por la red."
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = (await c.get("https://geocoding-api.open-meteo.com/v1/search",
                             params={"name": lugar, "count": 1, "language": "es"})).json()["results"][0]
    except Exception:
        return f"No encuentro «{lugar}». Prueba con el nombre del pueblo o ciudad."
    nombre = ", ".join(x for x in (r["name"], r.get("admin2") or r.get("admin1"), r.get("country")) if x)
    FIJA.write_text(json.dumps({"lat": round(r["latitude"], 3), "lon": round(r["longitude"], 3), "nombre": nombre},
                               ensure_ascii=False))
    _geo_nuevo.set()  # el panel refresca el tiempo ya
    return f"Ubicación fijada en {nombre}."


acciones.registrar([
    acciones._fn("fijar_ubicacion",
                 "Fija dónde está el usuario («estoy en Chiclana», «vivo en …») para el tiempo y lo demás. "
                 "Ni el portátil tiene GPS ni la red da una posición fiable, así que es lo que manda. «auto» la borra.",
                 {"lugar": acciones._s("pueblo o ciudad, o «auto»")}),
    acciones._fn("consultar_clima",
                 "Consulta el tiempo en este momento: temperatura, viento, lluvia y previsión de hoy y los próximos días (hasta 3). "
                 "Sin lugar usa la ubicación del usuario. Úsala siempre que pregunte por el tiempo, la temperatura, el viento o la lluvia.",
                 {"lugar": acciones._s("ciudad o sitio; vacío = donde está el usuario"),
                  "dias": acciones._s("cuántos días de previsión, 1 a 3 (por defecto 1)")}),
], (fijar_ubicacion, consultar_clima))


_visto = 0.0  # id de la última notificación ya contada en un saludo


def contexto(ST):
    """Resumen corto de lo que importa ahora; el saludo proactivo se lo da a Gemini."""
    global _visto
    c = []
    imp = S["impresora"]
    if imp and imp.get("online"):
        if imp["estado"] in ("printing", "paused"):
            c.append(f"impresora {imp['estado']} al {imp['prog']}% ({imp['archivo']})")
        elif imp["estado"] == "error":
            c.append("impresora EN ERROR")
    elif imp is not None:
        c.append("impresora sin conexión")
    nuevas = [n for n in S["notifs"] if n["id"] > _visto]
    _visto = max([_visto] + [n["id"] for n in nuevas])
    if acciones.silencio_total():  # silencio total: ni el saludo cuenta avisos ni alertas
        c = [x for x in c if not x.startswith("impresora")]
        nuevas = []
    c += [f"aviso {n['tipo']}: {n['txt']}" for n in nuevas[-3:]]
    cl = ST.get("claude", {})
    if cl.get("estado") in ("trabajando", "esperando permiso"):
        c.append(f"Claude Code {cl['estado']}: {cl.get('tarea', '')[:60]}")
    w = S["clima"]
    if w:
        c.append(f"tiempo en {w['ciudad']}: {w['temp']}°C, {w['desc']}, viento {w['viento']} km/h, lluvia {w['lluvia']}%")
    c.append(f"son las {time.strftime('%H:%M')}")
    return "; ".join(c)
