"""Equipo de agentes desde Delta (fase 4): el puente entre equipo.py y el panel/la voz.

El usuario pide algo → el coordinador (Gemini) propone un plan → «Adelante» lo ejecuta en un hilo
(equipo.ejecutar_plan es síncrono y tarda minutos) → al terminar, Delta lo dice en voz alta.
Una sola ejecución a la vez. La pantalla «Equipo» del panel (panel/equipo.js) lo pide todo por el WebSocket.
"""
import asyncio
import itertools
import time

import acciones
import equipo

_PLANES = {}              # id → {"texto", "plan", "t"}: planes propuestos esperando «Adelante»
_ids = itertools.count(1)
_OCUPADO = {"peticion": None, "desde": 0}
MAX_PLANES = 20


async def pedir(texto: str) -> dict:
    """Pregunta al coordinador (en un hilo: es una llamada HTTP bloqueante). No ejecuta nada."""
    texto = " ".join(str(texto or "").split())[:1000]
    if not texto:
        return {"error": "Petición vacía."}
    plan = await asyncio.to_thread(equipo.coordinar, texto)
    pid = str(next(_ids))
    _PLANES[pid] = {"texto": texto, "plan": plan, "t": time.time()}
    for viejo in sorted(_PLANES, key=lambda k: _PLANES[k]["t"])[:-MAX_PLANES]:
        _PLANES.pop(viejo, None)
    return {"id": pid, "texto": texto, "plan": plan}


def lanzar(pid: str) -> dict:
    """Ejecuta un plan propuesto. Devuelve enseguida; el aviso llega por voz al terminar."""
    p = _PLANES.get(str(pid))
    if not p:
        return {"error": "Ese plan ya no existe; pídelo otra vez."}
    if p["plan"].get("tipo") != "tarea" or not p["plan"].get("pasos"):
        return {"error": "Eso no es una tarea que el equipo pueda hacer."}
    if _OCUPADO["peticion"]:
        return {"error": f"El equipo ya está con «{_OCUPADO['peticion'][:60]}». Espera a que termine."}
    _PLANES.pop(str(pid))
    _OCUPADO.update(peticion=p["texto"], desde=time.time())
    acciones.tarea(_ejecutar(p["plan"], p["texto"]))
    return {"ok": True, "peticion": p["texto"]}


async def _ejecutar(plan: dict, texto: str):
    try:
        e = await asyncio.to_thread(equipo.ejecutar_plan, plan, texto)
        frase = {"hecha": "ha terminado", "parada": "se ha parado", "al_usuario": "necesita que decidas",
                 "espera_por_ti": "te está esperando"}.get(e["estado"], e["estado"])
        aviso = f"El equipo {frase} con «{texto[:80]}»: {e.get('resumen', '')[:200]}"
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
    p["planes"] = sum(1 for v in _PLANES.values() if v["plan"].get("tipo") == "tarea")
    p["pendientes"] = (p["planes"]
                       + sum(1 for t in p["tareas"] if t.get("estado") in ("espera_por_ti", "al_usuario")))
    return p


def _abrir_pantalla():
    import panel
    panel.vista("panel")       # en barra u oculto no se vería
    panel.S["equipo_abrir"] = {"id": time.time()}


async def equipo_agentes(accion: str = "estado", peticion: str = ""):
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
                + (f" Última tarea: «{ult['peticion']}», {ult['estado']}. {ult.get('resumen', '')}" if ult else "")
                + f" Con cuota: {', '.join(libres) or 'ninguno'}." + (f" Agotados: {', '.join(agot)}." if agot else ""))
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
    return "Error: accion es pedir | estado | abrir."


acciones.registrar([
    acciones._fn("equipo_agentes",
                 "Equipo de agentes de programación (coordinador Gemini, Claude implementa, Codex revisa, Antigravity verifica la "
                 "interfaz, OmniRoute lo pesado) sobre los repos de Delta y WORMHOLE. accion=pedir: le encarga la petición y la pone "
                 "en marcha (trabaja en ramas propias, nunca hace push); avisa al terminar. accion=estado: qué hace y cuánta cuota "
                 "queda. accion=abrir: enseña su pantalla en el panel («enséñame el equipo»).",
                 {"accion": acciones._s("pedir | estado | abrir"), "peticion": acciones._s("lo que tiene que hacer el equipo (para pedir)")},
                 req=["accion"]),
], [equipo_agentes])
