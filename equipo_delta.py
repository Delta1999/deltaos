"""Equipo de agentes desde Delta (fase 4): el puente entre equipo.py y el panel/la voz.

El usuario pide algo → el coordinador (Gemini) propone un plan → «Adelante» lo ejecuta en un hilo
(equipo.ejecutar_plan es síncrono y tarda minutos) → al terminar, Delta lo dice en voz alta.
Una sola ejecución a la vez. La pantalla «Equipo» del panel (panel/equipo.js) lo pide todo por el WebSocket.
"""
import asyncio
import json
import time

import acciones
import equipo

_OCUPADO = {"peticion": None, "desde": 0}
MAX_PLANES = 20
ESPERA_ARRANQUE = 30      # s: OmniRoute tarda ~20 s en arrancar antes de retomar tareas cortadas


def _fich():
    return equipo.raiz() / "planes.json"


def _planes() -> dict:
    """Planes propuestos (persisten en disco: antes vivían en memoria y un reinicio dejaba «ese plan ya no existe»)."""
    return equipo._leer(_fich(), {})


def _guardar_planes(d: dict):
    for viejo in sorted(d, key=lambda k: d[k]["t"])[:-MAX_PLANES]:
        d.pop(viejo, None)
    equipo._escribir(_fich(), d)


async def pedir(texto: str) -> dict:
    """Pregunta al coordinador (en un hilo: es una llamada HTTP bloqueante). No ejecuta nada."""
    texto = " ".join(str(texto or "").split())[:1000]
    if not texto:
        return {"error": "Petición vacía."}
    plan = await asyncio.to_thread(equipo.coordinar, texto)
    pid = str(int(time.time() * 1000))
    d = _planes()
    d[pid] = {"texto": texto, "plan": plan, "t": time.time()}
    _guardar_planes(d)
    return {"id": pid, "texto": texto, "plan": plan}


def lanzar(pid: str) -> dict:
    """Ejecuta un plan propuesto. Devuelve enseguida; el aviso llega por voz al terminar."""
    d = _planes()
    p = d.get(str(pid))
    if not p:
        return {"error": "Ese plan ya no existe; pídelo otra vez."}
    if p.get("lanzado"):
        return {"error": "Ese plan ya está lanzado."}
    if p["plan"].get("tipo") != "tarea" or not p["plan"].get("pasos"):
        return {"error": "Eso no es una tarea que el equipo pueda hacer."}
    if _OCUPADO["peticion"]:
        return {"error": f"El equipo ya está con «{_OCUPADO['peticion'][:60]}». Espera a que termine."}
    p["lanzado"] = True
    d[str(pid)] = p
    _guardar_planes(d)
    _OCUPADO.update(peticion=p["texto"], desde=time.time())
    acciones.tarea(_ejecutar(equipo.ejecutar_plan, p["texto"], p["plan"], p["texto"]))
    return {"ok": True, "peticion": p["texto"]}


def reanudar(tid: str, paralelo: bool | None = None) -> dict:
    """Retoma una tarea que espera al usuario (paralelo/puerta) o quedó cortada. paralelo=True/False responde a «¿competir?»."""
    e = equipo.estado(tid)
    if not e or e.get("estado") not in ("espera_por_ti", "en_marcha", "interrumpida"):
        return {"error": "Esa tarea no está esperando nada."}
    if _OCUPADO["peticion"]:
        return {"error": f"El equipo ya está con «{_OCUPADO['peticion'][:60]}». Espera a que termine."}
    _OCUPADO.update(peticion=e.get("peticion", tid), desde=time.time())
    acciones.tarea(_ejecutar(equipo.continuar, e.get("peticion", tid), tid, None, paralelo))
    return {"ok": True, "peticion": e.get("peticion")}


def _esperando(pregunta: str | None = None):
    """Tarea más reciente que espera al usuario (con esa pregunta, si se da)."""
    for t in equipo.panorama()["tareas"]:
        if t.get("estado") == "espera_por_ti" and (pregunta is None or equipo.estado(t["id"]).get("pregunta") == pregunta):
            return t
    return None


def adelante(paralelo: bool | None = None) -> dict:
    """«Adelante» por voz: reanuda la tarea que espera tu visto bueno; si no hay, lanza el último plan sin lanzar."""
    t = _esperando("paralelo") or _esperando("puerta")
    if t:
        pr = equipo.estado(t["id"]).get("pregunta")
        return reanudar(t["id"], (paralelo if paralelo is not None else True) if pr == "paralelo" else None)
    d = _planes()
    pend = [k for k, v in d.items() if not v.get("lanzado") and v["plan"].get("tipo") == "tarea"]
    if not pend:
        return {"error": "No hay nada esperando tu «adelante»."}
    return lanzar(max(pend, key=lambda k: d[k]["t"]))


async def retomar_al_arrancar():
    """Tras un reinicio: arranca OmniRoute y reanuda solas las tareas que quedaron «en_marcha» (cortadas)."""
    await asyncio.to_thread(equipo.arrancar_omniroute)
    await asyncio.sleep(ESPERA_ARRANQUE)
    for t in equipo.panorama(n=20)["tareas"]:
        e = equipo.estado(t["id"])
        if e.get("estado") == "en_marcha" and e.get("pasos") and not _OCUPADO["peticion"]:
            await acciones.avisar(f"Retomo la tarea cortada por el reinicio: «{e.get('peticion', '')[:80]}».")
            r = reanudar(t["id"])
            if r.get("ok"):
                return          # una sola a la vez; las demás esperan a la siguiente vez


async def _ejecutar(fn, texto: str, *args):
    try:
        e = await asyncio.to_thread(fn, *args)
        frase = {"hecha": "ha terminado", "parada": "se ha parado", "al_usuario": "necesita que decidas",
                 "espera_por_ti": "te está esperando"}.get(e["estado"], e["estado"])
        aviso = f"El equipo {frase} con «{texto[:80]}»: {(e.get('informe') or e.get('resumen', ''))[:1500]}"
    except Exception as x:
        aviso = f"El equipo falló con «{texto[:80]}»: {str(x)[:200]}"
    finally:
        _OCUPADO.update(peticion=None, desde=0)
    await acciones.avisar(aviso)


def panorama() -> dict:
    """equipo.panorama + si hay algo en marcha. Una tarea «en_marcha» sin ejecución viva quedó cortada (reinicio)."""
    p = equipo.panorama()
    for t in p["tareas"]:
        if t.get("estado") == "en_marcha" and not _OCUPADO["peticion"]:
            t["estado"], t["ahora"] = "interrumpida", None
    p["ocupado"] = dict(_OCUPADO) if _OCUPADO["peticion"] else None
    # lo que espera tu «Adelante» o tu decisión: planes propuestos sin lanzar + tareas que esperan al usuario
    p["planes"] = sum(1 for v in _planes().values() if v["plan"].get("tipo") == "tarea" and not v.get("lanzado"))
    p["pendientes"] = (p["planes"]
                       + sum(1 for t in p["tareas"] if t.get("estado") in ("espera_por_ti", "al_usuario")))
    return p


def _abrir_pantalla():
    import panel
    panel.vista("panel")       # en barra u oculto no se vería
    panel.S["equipo_abrir"] = {"id": time.time()}


async def equipo_agentes(accion: str = "estado", peticion: str = ""):
    if accion == "probar":
        r = await asyncio.to_thread(equipo.probar_agentes)
        return "Prueba de cada agente: " + "; ".join(f"{k}: {v}" for k, v in r.items())
    if accion in ("libre", "restringido"):
        equipo.poner_libre(accion == "libre")
        return ("Modo libre activado: los agentes tienen terminal completa y ven todo el PC, siempre en su rama y sin push."
                if accion == "libre" else "Modo restringido: los agentes vuelven a la lista cerrada de herramientas.")
    if accion == "abrir":
        _abrir_pantalla()
        return "Hecho: pantalla del equipo abierta."
    if accion == "estado":
        p = panorama()
        oc = p["ocupado"]
        ult = p["tareas"][0] if p["tareas"] else None
        libres = [k for k, v in p["cuotas"].items() if v["disponible"]]
        agot = [k for k, v in p["cuotas"].items() if not v["disponible"]]
        return (("Trabajando en: " + oc["peticion"] if oc else "El equipo está libre.")
                + (f" Última tarea: «{ult['peticion']}», {ult['estado']}. {ult.get('informe') or ult.get('resumen', '')}" if ult else "")
                + f" Con cuota: {', '.join(libres) or 'ninguno'}." + (f" Agotados: {', '.join(agot)}." if agot else ""))
    if accion in ("adelante", "sin_paralelo"):
        r = adelante(False if accion == "sin_paralelo" else None)
        if r.get("error"):
            return "Error: " + r["error"]
        _abrir_pantalla()
        return f"En marcha otra vez con «{r.get('peticion', '')[:80]}». Te aviso al terminar."
    if accion == "pedir":
        r = await pedir(peticion)
        if r.get("error"):
            return "Error: " + r["error"]
        plan = r["plan"]
        if plan["tipo"] != "tarea":
            return f"El coordinador responde ({plan['tipo']}): {plan.get('respuesta', '')}"
        l = lanzar(r["id"])
        _abrir_pantalla()
        if l.get("error"):
            return "Error: " + l["error"]
        pasos = " → ".join(s["capacidad"] for s in plan["pasos"])
        return f"En marcha ({pasos}). {plan.get('respuesta', '')} Te aviso al terminar."
    return "Error: accion es pedir | estado | probar | libre | restringido | abrir | adelante | sin_paralelo."


acciones.registrar([
    acciones._fn("equipo_agentes",
                 "Equipo de agentes de programación (coordinador Gemini, Claude implementa, Codex revisa, Antigravity verifica la "
                 "interfaz, OmniRoute lo pesado) sobre los repos de Delta y WORMHOLE. accion=pedir: le encarga la petición y la pone "
                 "en marcha (trabaja en ramas propias, nunca hace push); avisa al terminar. accion=estado: qué hace y cuánta cuota "
                 "queda. accion=probar: comprueba de verdad que Claude, Codex, Antigravity y OmniRoute responden («¿están operativos?»). accion=libre / restringido: da a los agentes las mismas libertades que Claude Code (terminal completa, todo el PC, commits en su rama, sin push) o las quita. accion=abrir: enseña su pantalla en el panel («enséñame el equipo»). Si una tarea te pregunta algo (¿los dejo competir?, "
                 "puerta del diseño 3D) o hay un plan sin lanzar: accion=adelante (sí, sigue) o accion=sin_paralelo (no compitan).",
                 {"accion": acciones._s("pedir | estado | probar | libre | restringido | abrir | adelante | sin_paralelo"), "peticion": acciones._s("lo que tiene que hacer el equipo (para pedir)")},
                 req=["accion"]),
], [equipo_agentes])
