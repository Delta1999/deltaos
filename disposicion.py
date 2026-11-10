"""Panel personalizable: qué tarjetas se ven y en qué orden, con perfiles y horario.

Se guarda en disposicion.json (datos del usuario, fuera de git). El panel recibe en cada estado
S["disposicion"] = {ocultas, orden, perfil} ya resuelto para la hora de ahora, y solo lo pinta
(panel/disposicion.js). Las órdenes llegan por voz (herramienta personalizar_panel) o por el
WebSocket del propio PC (la tele no manda órdenes).
"""
import json
import re
from pathlib import Path

ARCHIVO = Path(__file__).with_name("disposicion.json")
TARJETAS = ("hero", "frases", "imp", "agenda", "sis", "clima")
NOMBRES = {"hero": "el orbe y el estado", "frases": "la conversación", "imp": "la impresora",
           "agenda": "la agenda", "sis": "el sistema", "clima": "el tiempo"}
ALIAS = {"orbe": "hero", "estado": "hero", "conversacion": "frases", "conversación": "frases", "chat": "frases",
         "impresora": "imp", "calendario": "agenda", "sistema": "sis", "tiempo": "clima", "clima": "clima", "meteo": "clima"}
LIMPIO = {"ocultas": [], "orden": list(TARJETAS)}


_cache = [None, {}]  # [mtime_ns, contenido]: el panel pregunta cada 0,4 s y el disco casi nunca cambia


def _leer():
    try:
        m = ARCHIVO.stat().st_mtime_ns
        if _cache[0] != m:
            d = json.loads(ARCHIVO.read_text())
            _cache[:] = [m, d if isinstance(d, dict) else {}]
        return json.loads(json.dumps(_cache[1]))  # copia: quien edita no ensucia la caché
    except (OSError, ValueError):
        _cache[:] = [None, {}]
        return {}


def _escribir(d):
    ARCHIVO.write_text(json.dumps(d, ensure_ascii=False, indent=1))


def _limpia(c):
    """Una disposición válida: solo tarjetas que existen, sin repetir, con todas en el orden."""
    c = c if isinstance(c, dict) else {}
    orden = [t for t in dict.fromkeys(c.get("orden") or []) if t in TARJETAS]
    orden += [t for t in TARJETAS if t not in orden]
    return {"ocultas": [t for t in dict.fromkeys(c.get("ocultas") or []) if t in TARJETAS], "orden": orden}


def _min(hhmm):
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(hhmm).strip())
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        return None
    return int(m[1]) * 60 + int(m[2])


def efectiva(hhmm, d=None):
    """Lo que ve el panel a esa hora: el perfil elegido a mano, si no el del horario, si no la disposición suelta."""
    d = _leer() if d is None else d
    perfiles = d.get("perfiles") or {}
    nombre = d.get("activo") if d.get("activo") in perfiles else ""
    if not nombre:
        ahora = _min(hhmm)
        for h in d.get("horario") or []:
            a, b = _min(h.get("desde")), _min(h.get("hasta"))
            if None in (ahora, a, b) or h.get("perfil") not in perfiles:
                continue
            if (a <= ahora < b) if a <= b else (ahora >= a or ahora < b):  # «22:00-07:00» cruza la medianoche
                nombre = h["perfil"]
                break
    base = perfiles[nombre] if nombre else d.get("base")
    return {**_limpia(base), "perfil": nombre}


def _tarjeta(que):
    q = str(que or "").strip().lower()
    q = ALIAS.get(q, q)
    return q if q in TARJETAS else None


def orden(texto, d=None, guardar=True):
    """Ejecuta una orden de texto («ocultar clima», «mover agenda 1», «guardar_perfil noche»…) y dice qué ha hecho."""
    d = _leer() if d is None else d
    d.setdefault("perfiles", {})
    d["base"] = _limpia(efectiva("", d) if d.get("activo") in d["perfiles"] else d.get("base"))
    base = d["base"]
    p = str(texto or "").strip().split()
    if not p:
        return "Error: dime qué hacer: ocultar, mostrar, mover, restablecer, guardar_perfil, usar_perfil, borrar_perfil, horario."
    acc, args = p[0].lower(), p[1:]
    if acc in ("ocultar", "mostrar", "mover"):
        t = _tarjeta(args[0] if args else "")
        if not t:
            return "Error: tarjeta es " + " | ".join(TARJETAS) + "."
        if acc == "ocultar":
            if t not in base["ocultas"]:
                base["ocultas"].append(t)
        elif acc == "mostrar":
            base["ocultas"] = [x for x in base["ocultas"] if x != t]
        else:
            if len(args) < 2 or not args[1].isdigit() or not 1 <= int(args[1]) <= len(TARJETAS):
                return f"Error: mover necesita la posición, de 1 a {len(TARJETAS)}."
            base["orden"].remove(t)
            base["orden"].insert(int(args[1]) - 1, t)
        d["activo"] = ""  # editar a mano: se ve lo editado, no un perfil
        res = f"Hecho: {acc} {NOMBRES[t]}."
    elif acc == "restablecer":
        d["base"], d["activo"] = _limpia(LIMPIO), ""
        res = "Hecho: el panel vuelve a como venía."
    elif acc in ("guardar_perfil", "usar_perfil", "borrar_perfil", "horario", "quitar_horario"):
        nombre = args[0].lower() if args else ""
        if acc == "usar_perfil" and not nombre:
            d["activo"] = ""
            res = "Hecho: sin perfil fijo; manda el horario, o tu disposición suelta."
        elif not re.fullmatch(r"[\wáéíóúñ-]{1,20}", nombre):
            return "Error: dime el nombre del perfil (una palabra)."
        elif acc == "guardar_perfil":
            d["perfiles"][nombre] = _limpia(base)
            res = f"Hecho: guardada la disposición de ahora como perfil «{nombre}»."
        elif acc == "usar_perfil":
            if nombre not in d["perfiles"]:
                return f"Error: no hay perfil «{nombre}». Hay: {', '.join(d['perfiles']) or 'ninguno'}."
            d["activo"] = nombre
            res = f"Hecho: perfil «{nombre}» puesto, y se queda hasta que digas otro o «sin perfil»."
        elif acc == "borrar_perfil":
            if d["perfiles"].pop(nombre, None) is None:
                return f"Error: no hay perfil «{nombre}»."
            d["horario"] = [h for h in d.get("horario") or [] if h.get("perfil") != nombre]
            d["activo"] = "" if d.get("activo") == nombre else d.get("activo", "")
            res = f"Hecho: perfil «{nombre}» borrado."
        elif acc == "quitar_horario":
            d["horario"] = [h for h in d.get("horario") or [] if h.get("perfil") != nombre]
            res = f"Hecho: «{nombre}» ya no se pone solo por horas."
        else:  # horario noche 22:00-07:00
            m = re.fullmatch(r"(\d{1,2}:\d{2})\s*[-–a]\s*(\d{1,2}:\d{2})", " ".join(args[1:]).strip())
            if nombre not in d["perfiles"]:
                return f"Error: no hay perfil «{nombre}»; guárdalo antes."
            if not m or None in (_min(m[1]), _min(m[2])):
                return "Error: el horario va como 22:00-07:00."
            d["horario"] = [h for h in d.get("horario") or [] if h.get("perfil") != nombre]
            d["horario"].append({"desde": m[1], "hasta": m[2], "perfil": nombre})
            res = f"Hecho: el perfil «{nombre}» se pone solo de {m[1]} a {m[2]} (si no has fijado otro a mano)."
    else:
        return "Error: acciones: ocultar, mostrar, mover, restablecer, guardar_perfil, usar_perfil, borrar_perfil, horario, quitar_horario."
    if guardar:
        _escribir(d)
    return res
