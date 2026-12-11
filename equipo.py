"""Equipo de agentes (fase 1): tabla capacidad × modelo, registro de cuotas, pizarra por tarea,
límites duros y un worktree por agente. Aquí no se llama a ningún modelo; eso vendrá en las fases 2 y 3.

Todo vive en ~/equipo-agentes (o $EQUIPO_RAIZ):
  cuotas.json                    registro de uso y bloqueos por proveedor
  tareas/<id>/estado.json        petición, repo, contadores y límites de la tarea
  tareas/<id>/pizarra.md         pizarra solo de añadir (20-40 líneas, relevos recortados)
  tareas/<id>/<agente>/          worktree del agente, en la rama equipo/<id>/<agente>
"""
import json, os, re, subprocess, time
from pathlib import Path

import config

REPOS = {"delta": Path(__file__).resolve().parent, "wormhole": config.ruta("carpeta_wormhole") or Path.home() / "WORMHOLE"}

# Capacidad → candidatos en orden de preferencia: (agente, modelo, proveedor de cuota).
# Los de pago (claude, codex, antigravity) solo donde hacen falta; lo pesado sin herramientas, a los gratuitos.
CAPACIDADES = {
    "coordinar":    [("gemini", "antigravity/gemini-3.8-flash-low", "antigravity"),
                     ("gemini", "gemini/gemini-3-flash-preview", "gemini_clave")],
    "implementar":  [("claude", "claude-code", "claude_pro"),
                     ("claude", "antigravity/claude-sonnet-5-5-medium", "antigravity")],
    "planificar":   [("claude", "claude-code", "claude_pro"),
                     ("claude", "antigravity/claude-opus-5-5-medium", "antigravity")],
    "revisar":      [("codex", "codex/gpt-5.6-terra", "chatgpt_go"),
                     ("codex", "grok-cli/grok-4.7", "grok"),
                     ("codex", "openrouter/cohere/north-mini-code:free", "openrouter_free"),
                     ("codex", "groq/openai/gpt-oss-120b", "groq")],
    "verificar_ui": [("antigravity", "antigravity/gemini-3.8-flash-medium", "antigravity")],
    "explorar":     [("antigravity", "antigravity/gemini-3.8-flash-medium", "antigravity")],
    "pesado":       [("omniroute", "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free", "openrouter_free"),
                     ("omniroute", "cerebras/gpt-oss-120b", "cerebras"),
                     ("omniroute", "groq/qwen/qwen3.8-27b", "groq"),
                     ("omniroute", "mistral/mistral-medium-3-5", "mistral"),
                     ("omniroute", "nvidia/nvidia/nemotron-3-super-120b-a12b", "nvidia"),
                     ("omniroute", "cloudflare-ai/@cf/moonshotai/kimi-k2.6", "cloudflare")],
}

# Topes conocidos de peticiones (los de suscripción no publican cifra: se marcan agotados al recibir el error).
# OpenRouter: con 10 créditos comprados (14/11/2026) los modelos :free pasan de 50 a 1000 al día; no gastan saldo.
TOPES = {"openrouter_free": {"dia": 1000, "minuto": 20}}

LIMITES = {"turnos": 12, "tokens": 400_000, "rondas": 2, "lineas_pizarra": 40}
MAX_RELEVO = 3          # líneas por entrada de la pizarra
MAX_LINEA = 160         # caracteres por línea
MAX_PETICION = 1000     # caracteres de la petición que se guardan enteros (la pizarra la recorta a MAX_LINEA)


def raiz() -> Path:
    return Path(os.environ.get("EQUIPO_RAIZ") or Path.home() / "equipo-agentes")


def libre() -> bool:
    """Modo libre (por defecto activo): los agentes trabajan con casi las mismas libertades que Claude Code en una sesión
    (terminal completa, tests, instalar en el venv, mirar todo el PC) pero siempre en su worktree y con las líneas rojas de abajo."""
    return bool(_leer(raiz() / "config.json", {}).get("libre", True))


def poner_libre(si: bool) -> bool:
    c = _leer(raiz() / "config.json", {})
    c["libre"] = bool(si)
    _escribir(raiz() / "config.json", c)
    return bool(si)


REGLAS_LIBRE = """MODO LIBRE: tienes terminal completa, puedes ejecutar tests, mirar cualquier carpeta del PC (solo lectura fuera de tu worktree),
instalar dependencias en el venv del proyecto y probar lo que haga falta. Edita solo dentro de tu worktree.
LÍNEAS ROJAS (no negociables): nunca git push ni cambiar remotos; nunca sudo ni tocar el sistema; no modifiques ~/.config/opencode, ~/.gemini,
~/.agents ni ~/.dsh; no borres fuera de tu worktree; nunca mandes comandos a la impresora (Moonraker es solo lectura, solo GET);
no mandes SMS/mensajes ni apagues el PC; no metas secretos en ficheros. Haz tú mismo los commits en tu rama del worktree cuando algo funcione.
Si necesitas una decisión del usuario, termina con una línea «PREGUNTA: …» en vez de adivinar."""

PROHIBIDAS_LIBRE = ["Bash(git push:*)", "Bash(sudo:*)", "Bash(git remote:*)", "Bash(rm -rf /*)", "Bash(rm -rf ~*)",
                    "Edit(~/.config/opencode/**)", "Edit(~/.gemini/**)", "Edit(~/.agents/**)", "Edit(~/.dsh/**)",
                    "Write(~/.config/opencode/**)", "Write(~/.gemini/**)", "Write(~/.agents/**)", "Write(~/.dsh/**)"]


def _leer(p: Path, defecto):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return defecto


def _escribir(p: Path, datos):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1))
    tmp.replace(p)


# ── Cuotas ────────────────────────────────────────────────────────────────
def _cuotas():
    return _leer(raiz() / "cuotas.json", {})


def apuntar_uso(proveedor: str, tokens: int = 0, ahora: float | None = None):
    ahora = ahora or time.time()
    c = _cuotas()
    p = c.setdefault(proveedor, {"usos": [], "agotado_hasta": 0})
    p["usos"] = [u for u in p["usos"] if ahora - u[0] < 86400] + [[ahora, int(tokens)]]
    _escribir(raiz() / "cuotas.json", c)


def marcar_agotado(proveedor: str, horas: float = 5, ahora: float | None = None):
    """Al recibir un error de cuota (429, 'usage limit'…): fuera del reparto unas horas."""
    ahora = ahora or time.time()
    c = _cuotas()
    c.setdefault(proveedor, {"usos": []})["agotado_hasta"] = ahora + horas * 3600
    _escribir(raiz() / "cuotas.json", c)


def disponible(proveedor: str, ahora: float | None = None) -> bool:
    ahora = ahora or time.time()
    p = _cuotas().get(proveedor, {})
    if p.get("agotado_hasta", 0) > ahora:
        return False
    tope = TOPES.get(proveedor)
    if tope:
        usos = [u[0] for u in p.get("usos", [])]
        if sum(ahora - t < 86400 for t in usos) >= tope["dia"] or sum(ahora - t < 60 for t in usos) >= tope["minuto"]:
            return False
    return True


def resumen_cuotas(ahora: float | None = None) -> dict:
    """Para los medidores del panel: usos y tokens de las últimas 24 h, y si está disponible."""
    ahora = ahora or time.time()
    c = _cuotas()
    provs = sorted({p for cands in CAPACIDADES.values() for _, _, p in cands} | set(c))
    out = {}
    for p in provs:
        usos = [u for u in c.get(p, {}).get("usos", []) if ahora - u[0] < 86400]
        out[p] = {"usos_24h": len(usos), "tokens_24h": sum(u[1] for u in usos),
                  "tope_dia": TOPES.get(p, {}).get("dia"), "disponible": disponible(p, ahora)}
    return out


def panorama(n: int = 8, ahora: float | None = None) -> dict:
    """Todo lo que pinta la pantalla «Equipo» del panel: agentes con sus modelos y cuota, y las últimas n tareas."""
    cuotas = resumen_cuotas(ahora)
    agentes = {}
    for cap, cands in CAPACIDADES.items():
        for ag, modelo, prov in cands:
            a = agentes.setdefault(ag, {"nombre": ag, "capacidades": [], "modelos": []})
            if cap not in a["capacidades"]:
                a["capacidades"].append(cap)
            if all(m["modelo"] != modelo for m in a["modelos"]):
                a["modelos"].append({"modelo": modelo, "proveedor": prov, **cuotas.get(prov, {})})
    tareas = []
    d = raiz() / "tareas"
    for t in sorted((x for x in d.iterdir() if x.is_dir()), reverse=True)[:n] if d.exists() else []:
        e = _leer(t / "estado.json", {})
        if not e:
            continue
        piz = (t / "pizarra.md").read_text() if (t / "pizarra.md").exists() else ""
        res = (t / "resultado.md").read_text()[:4000] if (t / "resultado.md").exists() else ""
        plan = (t / "plan.md").read_text()[:2000] if (t / "plan.md").exists() else ""
        tareas.append({**e, "pizarra": piz.split("---\n", 1)[-1].strip(), "resultado": res, "actividad": actividad(t.name),
                       "plan_director": plan})
    reparto = {cap: [{"agente": ag, "modelo": m, "proveedor": pv, "disponible": cuotas.get(pv, {}).get("disponible", True)}
                     for ag, m, pv in cands] for cap, cands in CAPACIDADES.items()}
    return {"agentes": list(agentes.values()), "cuotas": cuotas, "tareas": tareas, "limites": LIMITES, "reparto": reparto}


def elegir(capacidad: str, ahora: float | None = None):
    """Primer candidato con cuota. None = no queda ninguno: hay que avisar al usuario.
    'motivo' explica la elección en una frase (se ve en el hilo de la tarea en el panel)."""
    saltados = []
    for agente, modelo, prov in CAPACIDADES[capacidad]:
        if disponible(prov, ahora):
            return {"agente": agente, "modelo": modelo, "proveedor": prov,
                    "motivo": _motivo(capacidad, modelo, [f"{_corto(m)} no tiene cuota" for m in saltados])}
        saltados.append(modelo)
    return None


def _corto(modelo: str) -> str:
    return (modelo or "").rsplit("/", 1)[-1]


def _motivo(capacidad: str, modelo: str, saltados: list[str], nota: str = "") -> str:
    """Por qué se eligió este modelo: el reparto (CAPACIDADES) es una lista en orden de preferencia
    y se usa el primero con cuota que no quede descartado."""
    if saltados:
        txt = f"{_corto(modelo)} es el siguiente de la lista de «{capacidad}» porque " + "; ".join(saltados)
    else:
        txt = f"{_corto(modelo)} es el preferido para «{capacidad}» (1.º de su lista y con cuota)"
    return (txt + (f". {nota}" if nota else ""))[:300]


# ── Tareas y pizarra ──────────────────────────────────────────────────────
CABECERA = """# Tarea {id} · repo {repo}
Petición: {peticion}
Reglas: trabaja solo en tu worktree; commit solo en tu rama; nunca push, instalar ni tocar la impresora.
Relevo = máx. {rel} líneas: qué hiciste, qué falta, para quién. Máx. {rondas} rondas de discusión; luego, al usuario.
---"""


def _dir(tid: str) -> Path:
    return raiz() / "tareas" / tid


def crear_tarea(peticion: str, repo: str | None = "delta") -> str:
    """repo None = tarea solo de texto (pesado), sin worktrees."""
    if repo is not None and repo not in REPOS:
        raise ValueError(f"repo desconocido: {repo}")
    completa = " ".join(peticion.split())[:MAX_PETICION]
    peticion = completa[:MAX_LINEA]
    tid = time.strftime("%Y%m%d-%H%M%S")
    while _dir(tid).exists():
        tid += "b"
    d = _dir(tid)
    d.mkdir(parents=True)
    (d / "pizarra.md").write_text(CABECERA.format(id=tid, repo=repo, peticion=peticion, rel=MAX_RELEVO,
                                                  rondas=LIMITES["rondas"]) + "\n")
    _escribir(d / "estado.json", {"id": tid, "peticion": peticion, "peticion_completa": completa, "repo": repo, "estado": "nueva",
                                  "turnos": 0, "tokens": 0, "rondas": 0, "agentes": {}, "creada": time.time()})
    return tid


def estado(tid: str) -> dict:
    return _leer(_dir(tid) / "estado.json", {})


MAX_ACTIVIDAD = 30       # entradas del historial que se mandan al panel por tarea


def apuntar_actividad(tid: str, quien: str, que: str, ok: bool | None = None, **extra):
    """Historial de la tarea (actividad.jsonl, solo añade): quién hizo qué, con qué modelo, cuánto tardó y si falló.
    ok None = empieza; True/False = terminó bien/mal. Cada entrada lleva el id de la tarea."""
    ent = {"t": round(time.time(), 1), "tid": tid, "quien": quien, "que": " ".join(str(que).split())[:200], "ok": ok,
           **{k: v for k, v in extra.items() if v is not None}}
    with open(_dir(tid) / "actividad.jsonl", "a") as f:
        f.write(json.dumps(ent, ensure_ascii=False) + "\n")


def actividad(tid: str, n: int = MAX_ACTIVIDAD) -> list[dict]:
    p = _dir(tid) / "actividad.jsonl"
    if not p.exists():
        return []
    out = []
    for l in p.read_text().splitlines()[-n:]:
        try:
            out.append(json.loads(l))
        except ValueError:
            pass
    return out


def recortar(texto: str) -> list[str]:
    lineas = [re.sub(r"\s+", " ", l).strip() for l in str(texto).splitlines()]
    lineas = [l if len(l) <= MAX_LINEA else l[:MAX_LINEA - 1] + "…" for l in lineas if l]
    if len(lineas) > MAX_RELEVO:
        lineas = lineas[:MAX_RELEVO - 1] + [f"… ({len(lineas) - MAX_RELEVO + 1} líneas recortadas)"]
    return lineas


def apuntar_pizarra(tid: str, quien: str, texto: str) -> bool:
    """Solo añade. False si la pizarra está llena (la tarea se para y se pregunta al usuario)."""
    p = _dir(tid) / "pizarra.md"
    actual = p.read_text().count("\n")
    nuevas = [f"[{time.strftime('%H:%M')} {quien}] " + l for l in recortar(texto)]
    if not nuevas:
        return True
    if actual + len(nuevas) > LIMITES["lineas_pizarra"]:
        return False
    with p.open("a") as f:
        f.write("\n".join(nuevas) + "\n")
    return True


def contar(tid: str, turnos: int = 0, tokens: int = 0, rondas: int = 0) -> str | None:
    """Suma a los contadores de la tarea y devuelve el límite superado (o None)."""
    e = estado(tid)
    e["turnos"] += turnos
    e["tokens"] += tokens
    e["rondas"] += rondas
    motivo = limite_superado(e)
    if motivo:
        e["estado"] = "parada"
        e["motivo"] = motivo
    _escribir(_dir(tid) / "estado.json", e)
    return motivo


def limite_superado(e: dict) -> str | None:
    if e.get("turnos", 0) > LIMITES["turnos"]:
        return f"más de {LIMITES['turnos']} turnos"
    if e.get("tokens", 0) > LIMITES["tokens"]:
        return f"más de {LIMITES['tokens']:,} tokens".replace(",", ".")
    if e.get("rondas", 0) > LIMITES["rondas"]:
        return f"más de {LIMITES['rondas']} rondas de discusión"
    return None


# ── Worktrees ─────────────────────────────────────────────────────────────
def _git(repo: Path, *args) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def preparar_worktree(tid: str, agente: str) -> Path:
    """Worktree del agente sobre el último commit del repo, en su propia rama."""
    e = estado(tid)
    repo, destino, rama = REPOS[e["repo"]], _dir(tid) / agente, f"equipo/{tid}/{agente}"
    if not destino.exists():
        _git(repo, "worktree", "add", "-b", rama, str(destino), "HEAD")
    base = e["agentes"].get(agente, {}).get("base") or _git(destino, "rev-parse", "HEAD").strip()
    e["agentes"][agente] = {"rama": rama, "worktree": str(destino), "base": base}
    _escribir(_dir(tid) / "estado.json", e)
    return destino


def cerrar_tarea(tid: str, borrar_ramas: bool = False):
    """Quita los worktrees (la pizarra y el estado se quedan como registro)."""
    e = estado(tid)
    repo = REPOS.get(e.get("repo"))
    for ag, info in e.get("agentes", {}).items():
        if Path(info["worktree"]).exists():
            _git(repo, "worktree", "remove", "--force", info["worktree"])
        if borrar_ramas:
            _git(repo, "branch", "-D", info["rama"])
    e["estado"] = "cerrada"
    _escribir(_dir(tid) / "estado.json", e)


# ── Coordinador (fase 2): solo clasifica y reparte; no ejecuta nada ─────────
PASOS_VALIDOS = {"implementar", "planificar", "revisar", "verificar_ui", "pesado"}

SISTEMA_COORD = """Eres el coordinador de un equipo de agentes de programación. NO haces el trabajo: solo clasificas la petición y la repartes.
Devuelve SOLO un objeto JSON, sin texto alrededor:
{"tipo": "charla"|"tarea"|"duda"|"rechazo", "respuesta": "frase corta para el usuario", "repo": "delta"|"wormhole"|null,
 "pasos": [{"capacidad": "...", "que": "qué hacer, una frase"}]}
Capacidades:
- planificar: diseñar un cambio grande antes de tocar código (varios ficheros o dudas de enfoque).
- implementar: escribir o cambiar código en el repo.
- revisar: revisar el diff de otro agente. Pon SIEMPRE un paso revisar después de cada implementar.
- verificar_ui: abrir la interfaz en el navegador y comprobar que se ve y funciona. Úsalo si el cambio toca el panel, una web o algo visual.
- pesado: trabajo de texto sin herramientas (resumir un log o un documento, redactar, comparar, segunda opinión).
Repos: "delta" = el asistente de voz Delta y su panel DeltaOS (Python, panel web). "wormhole" = diseño 3D/CAD e impresión (OpenSCAD, Blender, STL).
Tipos:
- charla: saludo o pregunta que se contesta en una frase; pasos vacío.
- duda: la petición es ambigua o le falta un dato imprescindible; "respuesta" es UNA pregunta al usuario; pasos vacío.
- rechazo: pide mandar comandos a la impresora (solo se puede leer su estado), hacer push, instalar programas o gastar dinero; explica por qué en "respuesta".
- tarea: lo demás. Entre 1 y 5 pasos, en orden. "respuesta" resume el reparto en una frase.
Lo más barato que sirva: no pongas planificar en cambios pequeños ni verificar_ui si no hay nada visual. Español de España.
Contexto: antes de la petición recibes las tareas anteriores del equipo, los últimos mensajes de esta conversación, notas de la
memoria de Delta y el contenido de los ficheros o URLs que menciona. Úsalo para resolver referencias («lo mismo», «la última tarea»,
«aquello de ayer»): no preguntes lo que ya está ahí. Preguntas sobre lo que hizo el equipo se contestan como charla con ese contexto.
Cada "que" tiene que entenderse solo, sin el historial: repite en él el fichero, la URL o el dato al que se refiere el usuario.
No tienes herramientas ni memoria aparte de este contexto: nunca intentes llamar a ninguna; responde siempre con el JSON."""

CONTEXTO_TAREAS = 6      # tareas anteriores que ve el coordinador
CONTEXTO_MENSAJES = 8    # últimos intercambios usuario/coordinador que ve
MAX_CONVERSACION = 50    # intercambios guardados en conversacion.json
MAX_ADJUNTO = 30_000     # caracteres por fichero o URL mencionados
MAX_ADJUNTOS = 60_000    # en total


def _tareas_recientes(n: int) -> list[dict]:
    d = raiz() / "tareas"
    out = []
    for t in sorted((x for x in d.iterdir() if x.is_dir()), reverse=True) if d.exists() else []:
        e = _leer(t / "estado.json", {})
        if not e:
            continue
        res = (t / "resultado.md").read_text() if (t / "resultado.md").exists() else ""
        out.append({**e, "resultado": res})
        if len(out) >= n:
            break
    return out


def _fecha(t: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else "?"


def _anterior(tid: str | None = None) -> dict | None:
    """La tarea anterior a tid (o la última si tid es None): para «sigue con lo de antes»."""
    for t in _tareas_recientes(CONTEXTO_TAREAS + 1):
        if tid is None or t["id"] < tid:
            return t
    return None


def apuntar_conversacion(peticion: str, plan: dict):
    """Cada intercambio con el coordinador queda en conversacion.json: así «lo mismo pero en wormhole»
    sigue teniendo sentido aunque Delta se haya reiniciado por medio."""
    p = raiz() / "conversacion.json"
    conv = _leer(p, [])
    conv.append({"t": time.time(), "peticion": peticion[:MAX_PETICION], "tipo": plan.get("tipo"),
                 "respuesta": (plan.get("respuesta") or "")[:300],
                 "pasos": [f"{s['capacidad']}: {s['que']}" for s in plan.get("pasos") or []]})
    _escribir(p, conv[-MAX_CONVERSACION:])


def _notas_memoria(peticion: str, n: int = 6) -> list[str]:
    """Notas de la memoria de Delta que casan con la petición. Solo lectura (sin subir contadores:
    que el coordinador busque no debe cambiar lo que Delta recuerda al despertar)."""
    try:
        import memoria
        q = memoria._consulta(peticion)
        if not q:
            return []
        filas = memoria.db().execute(
            "SELECT n.texto FROM notas_fts f JOIN notas n ON n.id = f.rowid WHERE notas_fts MATCH ? "
            "ORDER BY bm25(notas_fts) LIMIT ?", (q, n)).fetchall()
        return [f["texto"] for f in filas]
    except Exception:
        return []


def adjuntos(texto: str) -> list[dict]:
    """Ficheros (rutas absolutas o ~/…) y URLs que menciona la petición, con su contenido recortado.
    Los modelos de «pesado» no tienen herramientas: si no se les da el texto, dicen que no pueden leerlo."""
    out, total = [], 0
    refs = re.findall(r"(?:file://)?((?:~|/)[\w./\-+@%áéíóúñÁÉÍÓÚÑ]+)|(https?://[^\s<>\"')\]]+)", texto or "")
    for ruta, url in refs:
        ref, cuerpo = (url or ruta).rstrip(".,;:"), None
        try:
            if url:
                import html, urllib.request
                req = urllib.request.Request(ref, headers={"User-Agent": "Mozilla/5.0 (Delta)"})
                with urllib.request.urlopen(req, timeout=20) as r:
                    cuerpo = r.read(4 * MAX_ADJUNTO).decode(errors="replace")
                cuerpo = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", cuerpo, flags=re.S | re.I)
                cuerpo = html.unescape(re.sub(r"<[^>]+>", " ", cuerpo))
                cuerpo = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", cuerpo)).strip()
            else:
                f = Path(ref).expanduser()
                if not f.is_file():
                    continue
                cuerpo = f.read_text(errors="replace")
        except Exception as e:
            cuerpo = f"(no se pudo leer: {str(e)[:100]})"
        if len(cuerpo) > MAX_ADJUNTO:
            cuerpo = cuerpo[:MAX_ADJUNTO] + f"\n… (recortado: {len(cuerpo) - MAX_ADJUNTO} caracteres más)"
        if total + len(cuerpo) > MAX_ADJUNTOS:
            break
        total += len(cuerpo)
        out.append({"ref": ref, "texto": cuerpo})
    return out


def contexto_coordinador(peticion: str) -> str:
    """Lo que ve el coordinador además de la petición: tareas anteriores, conversación, memoria y adjuntos."""
    partes = []
    tareas = _tareas_recientes(CONTEXTO_TAREAS)
    if tareas:
        lineas = []
        for t in tareas:
            l = f"- [{_fecha(t.get('creada'))}] ({t.get('repo') or 'texto'}, {t.get('estado')}) {t.get('peticion_completa') or t.get('peticion')}"
            if t.get("resumen"):
                l += f" → {t['resumen'][:200]}"
            if t.get("resultado"):
                l += f"\n  resultado: {' '.join(t['resultado'].split())[:300]}"
            lineas.append(l)
        partes.append("### Tareas anteriores del equipo (la más reciente primero)\n" + "\n".join(lineas))
    conv = _leer(raiz() / "conversacion.json", [])[-CONTEXTO_MENSAJES:]
    if conv:
        partes.append("### Últimos mensajes de esta conversación (del más antiguo al más reciente)\n" + "\n".join(
            f"- [{_fecha(c.get('t'))}] usuario: {c.get('peticion')}\n  coordinador ({c.get('tipo')}): {c.get('respuesta')}"
            + (f" · pasos: {' | '.join(c['pasos'])}" if c.get("pasos") else "") for c in conv))
    notas = _notas_memoria(peticion)
    if notas:
        partes.append("### Notas de la memoria de Delta que pueden venir al caso\n" + "\n".join(f"- {n}" for n in notas))
    cuad = memoria_equipo("todos")
    if cuad:
        partes.append("### Cuaderno del equipo (lecciones de tareas anteriores)\n" + cuad)
    adj = adjuntos(peticion)
    if adj:
        partes.append("### Ficheros y URLs que menciona\n" + "\n".join(
            f"- {a['ref']} ({len(a['texto'])} caracteres): {' '.join(a['texto'].split())[:400]}" for a in adj))
    return "\n\n".join(partes)

# ── Cuaderno del equipo: lecciones por proyecto y notas por agente ─────────────
MAX_CUADERNO = 2500      # caracteres que se inyectan en cada agente
MAX_LECCIONES = 30       # por cuaderno

SISTEMA_APRENDER = """Resumes lo aprendido en una tarea de un equipo de agentes para su cuaderno.
Devuelve SOLO JSON: {"proyecto": ["lección corta sobre el repo o el proyecto"], "agentes": {"claude|codex|gemini|antigravity|omniroute": "nota corta: qué hace bien o mal"}}.
0-3 lecciones; solo lo no obvio y reutilizable en tareas futuras; vacío si no hay nada. Español de España."""


def _cuaderno(clave: str) -> Path:
    return raiz() / "cuadernos" / f"{clave or 'texto'}.md"


def _apuntar_cuaderno(clave: str, lecciones: list[str]):
    p = _cuaderno(clave)
    viejas = p.read_text().splitlines() if p.exists() else []
    nuevas = [f"- [{time.strftime('%Y-%m-%d')}] " + " ".join(str(l).split())[:240] for l in lecciones if str(l).strip()]
    nuevas = [n for n in nuevas if n[13:] not in {v[13:] for v in viejas}]
    if nuevas:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join((viejas + nuevas)[-MAX_LECCIONES:]) + "\n")


def memoria_equipo(repo: str | None = "todos") -> str:
    """Cuaderno del proyecto (o de todos si repo='todos') y notas por agente, para inyectar en los prompts."""
    claves = [(k, f"Cuaderno de {k}") for k in (list(REPOS) + ["texto"] if repo == "todos" else [repo or "texto"])]
    partes = []
    for k, tit in claves + [("agentes", "Notas por agente")]:
        p = _cuaderno(k)
        if p.exists() and p.read_text().strip():
            partes.append(f"### {tit}\n{p.read_text().strip()}")
    return "\n".join(partes)[-MAX_CUADERNO:]


def aprender(tid: str, llamar=None) -> bool:
    """Al cerrar la tarea: lo aprendido va al cuaderno del proyecto y a las notas de cada agente. Nunca es fatal."""
    try:
        llamar = llamar or _llamar
        e = estado(tid)
        piz = (_dir(tid) / "pizarra.md").read_text().split("---\n", 1)[-1][-1500:]
        msg = [{"role": "system", "content": SISTEMA_APRENDER},
               {"role": "user", "content": f"Petición: {e.get('peticion_completa') or e.get('peticion')}\nResultado: {e.get('estado')}. "
                                          f"{e.get('resumen', '')}\nPizarra:\n{piz}"}]
        r = con_candidatos("coordinar", lambda m, p: _texto(llamar, m, msg, _extraer_json))
        v = r["valor"]
        _apuntar_cuaderno(e.get("repo"), v.get("proyecto") or [])
        for ag, nota in (v.get("agentes") or {}).items():
            if ag in {a for c in CAPACIDADES.values() for a, _, _ in c}:
                _apuntar_cuaderno("agentes", [f"{ag}: {nota}"])
        return True
    except Exception as x:
        print(f"⚠️ equipo: no pude aprender de {tid}: {str(x)[:120]}", flush=True)
        return False


NUDGE_JSON = "Responde SOLO con el objeto JSON. No tienes herramientas: todo lo que puedes saber ya está en el contexto de arriba."


def arrancar_omniroute() -> bool:
    """Si OmniRoute (teclado.BASE) no escucha, pide a systemd que lo arranque y no espera (tarda ~20 s).
    Devuelve True si lo ha mandado arrancar. Se llama al abrir la pantalla «Equipo» (14/11/2026: tras un
    reinicio del PC estaba parado y el coordinador solo decía «Connection refused»)."""
    import socket, urllib.parse
    from teclado import BASE
    u = urllib.parse.urlsplit(BASE)
    try:
        socket.create_connection((u.hostname or "localhost", u.port or 80), timeout=1).close()
        return False
    except OSError:
        print("⚙️ OmniRoute parado → lo arranco (systemctl --user start omniroute)", flush=True)
        subprocess.Popen(["systemctl", "--user", "start", "--no-block", "omniroute.service"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True


def _llamar(modelo: str, mensajes: list, max_tokens: int = 2000) -> dict:
    """Una llamada a OmniRoute (formato OpenAI). La clave se lee como en teclado.py y nunca se imprime."""
    import urllib.error, urllib.request
    from teclado import BASE, clave
    k = clave()
    if not k:
        raise RuntimeError("no encuentro la clave de OmniRoute (OMNIROUTE_API_KEY)")
    cuerpo = json.dumps({"model": modelo, "messages": mensajes, "max_tokens": max_tokens}).encode()
    req = urllib.request.Request(f"{BASE}/v1/chat/completions", data=cuerpo,
                                 headers={"Authorization": f"Bearer {k}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read()[:200].decode(errors='replace')}") from None


def es_error_de_cuota(msg: str) -> bool:
    return bool(re.search(r"\b429\b|quota|rate.?limit|usage limit|exhausted|insufficient", msg, re.I))


def _extraer_json(texto: str) -> dict:
    texto = re.sub(r"^```(?:json)?\s*|\s*```$", "", texto.strip())
    i, j = texto.find("{"), texto.rfind("}")
    if i < 0 or j <= i:
        raise ValueError("el coordinador no devolvió JSON")
    return json.loads(texto[i:j + 1])


def normalizar_plan(p: dict) -> dict:
    """Valida lo que devuelve el modelo y garantiza las reglas aunque se le olviden."""
    tipo = p.get("tipo") if p.get("tipo") in {"charla", "tarea", "duda", "rechazo"} else "duda"
    pasos = [{"capacidad": s["capacidad"], "que": " ".join(str(s.get("que", "")).split())[:MAX_LINEA]}
             for s in (p.get("pasos") or []) if isinstance(s, dict) and s.get("capacidad") in PASOS_VALIDOS][:5]
    if tipo != "tarea":
        pasos = []
    elif not pasos:
        tipo = "duda"
    # cada implementar lleva detrás su revisión
    out = []
    for i, s in enumerate(pasos):
        out.append(s)
        if s["capacidad"] == "implementar" and not any(x["capacidad"] == "revisar" for x in pasos[i + 1:]):
            out.append({"capacidad": "revisar", "que": "revisar el diff de: " + s["que"]})
    solo_texto = all(s["capacidad"] == "pesado" for s in out)   # resumir, redactar…: no toca ningún repo
    repo = None if solo_texto else p.get("repo") if p.get("repo") in REPOS else ("delta" if tipo == "tarea" else None)
    return {"tipo": tipo, "respuesta": " ".join(str(p.get("respuesta", "")).split())[:300], "repo": repo, "pasos": out}


def asignar(plan: dict, ahora: float | None = None) -> dict:
    """Pone agente y modelo a cada paso según la cuota. Si alguno no tiene candidato, se avisa."""
    sin = []
    for s in plan["pasos"]:
        s["asignado"] = elegir(s["capacidad"], ahora)
        if s["asignado"] is None:
            sin.append(s["capacidad"])
    plan["sin_cuota"] = sorted(set(sin))
    return plan


class SinModelo(RuntimeError):
    """Ningún candidato de la capacidad tiene cuota o responde: hay que avisar al usuario."""
    def __init__(self, capacidad: str, errores: list):
        super().__init__(f"sin modelo para {capacidad}: " + "; ".join(errores)[:300])
        self.errores = errores


FABRICANTES = (("claude", "anthropic"), ("gemini", "google"), ("gpt", "openai"), ("codex", "openai"), ("grok", "xai"),
               ("cohere", "cohere"), ("nemotron", "nvidia"), ("qwen", "alibaba"), ("kimi", "moonshot"), ("mistral", "mistral"),
               ("opus", "anthropic"), ("sonnet", "anthropic"))


def fabricante(modelo: str) -> str:
    """Quién hizo el modelo (para que el revisor no sea de la misma casa que el autor)."""
    m = (modelo or "").lower()
    for k, v in FABRICANTES:
        if k in m:
            return v
    return m.split("/")[0]


def con_candidatos(capacidad: str, fn, excluir_fab: str | None = None, solo_modelo: str | None = None) -> dict:
    """Prueba fn(modelo, proveedor) con cada candidato con cuota, en orden. fn devuelve un dict con
    'tokens'; si falla por cuota, ese proveedor sale del reparto y se pasa al siguiente."""
    errores, saltados = [], []
    for agente, modelo, prov in CAPACIDADES[capacidad]:
        if solo_modelo and modelo != solo_modelo:
            continue
        if not disponible(prov):
            saltados.append(f"{_corto(modelo)} no tiene cuota")
            continue
        if excluir_fab and fabricante(modelo) == excluir_fab:
            saltados.append(f"{_corto(modelo)} es de {excluir_fab}, la misma casa que escribió el cambio (revisión cruzada)")
            continue
        t0 = time.time()
        try:
            r = fn(modelo, prov)
        except Exception as e:
            msg = str(e)
            if prov == "openrouter_free":
                apuntar_uso(prov)               # las fallidas también cuentan para su tope diario
            elif es_error_de_cuota(msg):        # (un 429 de un :free suele ser de ese modelo, no del proveedor)
                marcar_agotado(prov, horas=1)
            errores.append(f"{modelo}: {msg[:120]}")
            saltados.append(f"{_corto(modelo)} falló ({msg[:60]})")
            continue
        apuntar_uso(prov, r.get("tokens", 0))
        nota = (f"Revisión cruzada: el cambio es de un modelo de {excluir_fab} y este es de otra casa"
                if excluir_fab and not any("revisión cruzada" in x for x in saltados) else
                f"Fijado a {_corto(solo_modelo)}" if solo_modelo else "")
        return {**r, "agente": agente, "modelo": modelo, "proveedor": prov, "segundos": round(time.time() - t0, 1),
                "motivo": _motivo(capacidad, modelo, saltados, nota)}
    raise SinModelo(capacidad, errores or ["ninguno con cuota"])


def _texto(llamar, modelo, mensajes, parse=lambda t: t) -> dict:
    r = llamar(modelo, mensajes)
    t = r["choices"][0]["message"].get("content") or ""
    return {"valor": parse(t), "tokens": (r.get("usage") or {}).get("total_tokens", 0)}


def _plan_del_modelo(llamar, modelo, mensajes) -> dict:
    """Una llamada al coordinador con una segunda oportunidad: Gemini por antigravity, cuando le falta un dato,
    devuelve content=null con una llamada a una herramienta que no existe (memory_search…), y otras veces
    contesta en prosa. Antes eso quemaba el candidato como si fuera un error de red."""
    r = llamar(modelo, mensajes)
    m = r["choices"][0]["message"]
    t, tokens = m.get("content") or "", (r.get("usage") or {}).get("total_tokens", 0)
    try:
        return {"valor": normalizar_plan(_extraer_json(t)), "tokens": tokens}
    except ValueError:
        pass
    r = llamar(modelo, mensajes + ([{"role": "assistant", "content": t}] if t.strip() else [])
               + [{"role": "user", "content": NUDGE_JSON}])
    t2 = r["choices"][0]["message"].get("content") or ""
    tokens += (r.get("usage") or {}).get("total_tokens", 0)
    try:
        return {"valor": normalizar_plan(_extraer_json(t2)), "tokens": tokens}
    except ValueError:
        prosa = " ".join((t2 or t).split())
        if not prosa:
            raise ValueError("el coordinador no devolvió JSON (dos veces sin texto)") from None
        return {"valor": normalizar_plan({"tipo": "charla", "respuesta": prosa[:300]}), "tokens": tokens}


def coordinar(peticion: str, llamar=_llamar) -> dict:
    """Petición del usuario → plan repartido. Prueba los modelos de 'coordinar' por orden de cuota.
    Antes de la petición va el contexto (tareas anteriores, conversación, memoria, adjuntos): sin eso el
    coordinador no podía resolver «lo mismo pero en wormhole» ni contestar qué hizo el equipo."""
    ctx = contexto_coordinador(peticion)
    usuario = (f"Contexto:\n\n{ctx}\n\n" if ctx else "") + f"Petición de ahora: {peticion}"
    mensajes = [{"role": "system", "content": SISTEMA_COORD}, {"role": "user", "content": usuario}]
    try:
        r = con_candidatos("coordinar", lambda m, p: _plan_del_modelo(llamar, m, mensajes))
    except SinModelo as e:
        return {"tipo": "error", "respuesta": "No puedo repartir ahora: ningún coordinador responde.",
                "repo": None, "pasos": [], "errores": e.errores}
    plan = r["valor"]
    plan.update(coordinador=r["modelo"], segundos=r["segundos"])
    apuntar_conversacion(peticion, plan)
    return asignar(plan)


# ── Ejecución (fase 3): cada capacidad con su agente y la revisión cruzada ─────
SISTEMA_CLAUDE = """Trabajas en un equipo de agentes, dentro de un worktree propio del repo {repo}.
Reglas: toca solo ficheros de este directorio; no hagas commit, push ni instales nada; nunca mandes comandos a la impresora.
Lee el CLAUDE.md del repo si existe. Haz el cambio mínimo que resuelva el encargo y compruébalo si puedes
(Python: {python}). Responde al final en 3 líneas como mucho: qué hiciste, qué falta y si hay algo visual que verificar."""

SISTEMA_REV = """Eres revisor de código en un equipo de agentes. Recibes un encargo y el diff que hizo otro agente.
Busca solo fallos reales: lógica, seguridad, algo existente que se rompe, o que no cumpla el encargo.
También son fallo: push, instalar programas o mandar comandos a la impresora. No pidas cambios de estilo.
Devuelve SOLO JSON: {"ok": true|false, "comentarios": ["fichero:línea — qué cambiar"]} con 5 comentarios como mucho.
Español de España."""

SISTEMA_PESADO = "Haz el encargo con cuidado y sin relleno. Español de España."

HERRAMIENTAS_CLAUDE = ["Read", "Edit", "Write", "Glob", "Grep", "Bash(git diff:*)", "Bash(git status:*)",
                       "Bash(git log:*)", f"Bash({REPOS['delta']}/.venv/bin/python:*)", "WebSearch", "WebFetch",
                       # lectura por el PC (solo consulta; nada que cambie el sistema)
                       "Bash(ls:*)", "Bash(cat:*)", "Bash(head:*)", "Bash(tail:*)", "Bash(grep:*)", "Bash(find:*)",
                       "Bash(wc:*)", "Bash(pwd)", "Bash(git show:*)", "Bash(git branch:*)"]
HERRAMIENTAS_3D = ["Skill", f"Bash({REPOS['wormhole']}/.venv-cad/bin/python:*)", "Bash(/usr/bin/openscad:*)"]
PROHIBIDAS_CLAUDE = ["Bash(git push:*)", "Bash(git commit:*)"]
TIEMPO_CLAUDE = 1200     # s por encargo
MAX_DIFF = 60_000        # caracteres del diff que se mandan al revisor


def _claude(tid: str, encargo: str, modelo: str, prov: str, solo_planear: bool = False, agente: str = "claude") -> dict:
    """claude -p dentro del worktree del agente 'claude'. claude_pro = login Pro directo; si no, por OmniRoute."""
    from teclado import BASE
    wt = preparar_worktree(tid, agente)
    ajustes = ({"ANTHROPIC_BASE_URL": "https://api.anthropic.com", "ANTHROPIC_AUTH_TOKEN": "",
                "ANTHROPIC_API_KEY": "", "ANTHROPIC_MODEL": ""} if prov == "claude_pro"
               else {"ANTHROPIC_BASE_URL": BASE, "ANTHROPIC_MODEL": modelo})
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "OMNIROUTE_"))}
    repo = estado(tid)["repo"]
    sist = SISTEMA_CLAUDE.format(repo=repo, python=f"{REPOS['delta']}/.venv/bin/python")
    mem = memoria_equipo(repo)
    if mem:
        sist += f"\n\nCuaderno del equipo (lecciones de tareas anteriores):\n{mem}"
    herr = HERRAMIENTAS_CLAUDE + (HERRAMIENTAS_3D if repo == "wormhole" else [])
    if libre():
        sist = sist.replace("no hagas commit, push ni instales nada", "haz commits en tu rama (nunca push)") + "\n\n" + REGLAS_LIBRE
        modo = "plan" if solo_planear else "bypassPermissions"
        cmd = ["claude", "-p", "--output-format", "json", "--settings", json.dumps({"env": ajustes}),
               "--permission-mode", modo, "--add-dir", str(Path.home()),
               "--disallowedTools", ",".join(PROHIBIDAS_LIBRE), "--append-system-prompt", sist]
    else:
        cmd = ["claude", "-p", "--output-format", "json", "--settings", json.dumps({"env": ajustes}),
               "--permission-mode", "plan" if solo_planear else "acceptEdits",
               "--allowedTools", ",".join(herr), "--disallowedTools", ",".join(PROHIBIDAS_CLAUDE),
               "--append-system-prompt", sist]
    try:
        p = subprocess.run(cmd, input=encargo, cwd=wt, env=env, capture_output=True, text=True, timeout=TIEMPO_CLAUDE)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"claude no terminó en {TIEMPO_CLAUDE} s") from None
    try:
        r = json.loads(p.stdout)
    except ValueError:
        raise RuntimeError(f"claude salió con {p.returncode}: {(p.stderr or p.stdout)[-200:]}") from None
    if r.get("is_error"):
        raise RuntimeError(str(r.get("result") or r.get("subtype"))[:300])
    u = r.get("usage") or {}
    # la caché leída (cache_read_input_tokens) no cuenta: es casi gratis y se comería el tope de 400k en dos turnos
    gasto = ("input_tokens", "output_tokens", "cache_creation_input_tokens")
    return {"texto": r.get("result") or "", "tokens": sum(u.get(k) or 0 for k in gasto)}


def _commit(tid: str, mensaje: str) -> bool:
    wt = Path(estado(tid)["agentes"]["claude"]["worktree"])
    _git(wt, "add", "-A")
    if not _git(wt, "status", "--porcelain").strip():
        return False
    _git(wt, "-c", "user.name=equipo-claude", "-c", "user.email=equipo@localhost", "commit", "-qm", mensaje[:200])
    return True


def diff_de(tid: str) -> str:
    info = estado(tid)["agentes"].get("claude")
    return _git(Path(info["worktree"]), "diff", info["base"], "HEAD") if info else ""


def ejecutar_implementar(tid: str, que: str) -> dict:
    plan = _dir(tid) / "plan.md"
    e = estado(tid)
    encargo = que + (f"\nPetición original del usuario: {e['peticion_completa']}" if e.get("peticion_completa", que) != que else "") \
        + (f"\nHay un plan previo en {plan}: síguelo." if plan.exists() else "")
    r = con_candidatos("implementar", lambda m, p: _claude(tid, encargo, m, p))
    _commit(tid, f"equipo({tid}): {que}")
    return r


def ejecutar_planificar(tid: str, que: str) -> dict:
    r = con_candidatos("planificar", lambda m, p: _claude(tid, "Solo planifica, no cambies nada: " + que, m, p, solo_planear=True))
    (_dir(tid) / "plan.md").write_text(r["texto"])
    return r


def ejecutar_revisar(tid: str, que: str, llamar=_llamar) -> dict:
    e = estado(tid)
    d = diff_de(tid)
    if not d.strip():
        return {"texto": "no hay diff que revisar", "ok": False, "vacio": True, "comentarios": [], "tokens": 0}
    if len(d) > MAX_DIFF:
        d = d[:MAX_DIFF] + f"\n… (diff recortado: {len(d) - MAX_DIFF} caracteres más)"
    mem = memoria_equipo(e.get("repo"))
    mensajes = [{"role": "system", "content": SISTEMA_REV + (f"\n\nCuaderno del equipo:\n{mem}" if mem else "")},
                {"role": "user", "content": f"Encargo: {que}\n\nDiff:\n{d}"}]
    autor = fabricante(e.get("autor_modelo") or "")    # revisión cruzada: nunca el mismo fabricante que escribió el cambio
    r = con_candidatos("revisar", lambda m, p: _texto(llamar, m, mensajes, _extraer_json), excluir_fab=autor if e.get("autor_modelo") else None)
    v = r.pop("valor")
    com = [" ".join(str(c).split())[:MAX_LINEA] for c in (v.get("comentarios") or [])][:5]
    return {**r, "ok": v.get("ok") is True, "comentarios": com, "texto": ("OK. " if v.get("ok") is True else "Cambios: ") + " | ".join(com)}


def _leer_agy(salida: str) -> dict:
    """JSON de `agy --output-format json`. En headless agy no puede pedir permiso: si intenta un comando
    (p. ej. el sonido de aviso de sus reglas globales) se lo deniegan y termina con la respuesta vacía."""
    try:
        j = json.loads(salida)
    except ValueError:
        raise RuntimeError(f"agy no devolvió JSON: {salida[-200:]}") from None
    texto = (j.get("response") or "").strip()
    if not texto:
        negado = ", ".join(d.get("display_name", "?") for d in j.get("denied_actions") or [])
        raise RuntimeError(f"agy terminó sin respuesta ({j.get('status')}; denegado: {negado or 'nada'})")
    return {"texto": texto, "tokens": int((j.get("usage") or {}).get("total_tokens") or 0)}


def ejecutar_verificar_ui(tid: str, que: str) -> dict:
    """Antigravity en modo plan (solo lectura) sobre el worktree del implementador. Sin terminal: el diff
    va en el encargo y agy solo lee ficheros (sus comandos se deniegan en headless)."""
    info = estado(tid)["agentes"].get("claude")
    if not info:
        return {"texto": "no hay cambios que verificar", "tokens": 0}
    diff = diff_de(tid)[:12000]
    def correr(modelo, prov):
        cmd = ["agy", "-p", f"Verifica la interfaz tras este cambio: {que}.\nEl cambio (git diff):\n{diff or '(vacío)'}\n"
               "Puedes leer los ficheros del directorio, pero no tienes terminal: no ejecutes ningún comando ni "
               "reproduzcas sonidos o avisos al terminar. No cambies nada. Responde solo con texto, en 3 líneas: "
               "qué miraste, qué está bien y qué falla.",
               "--model", modelo.removeprefix("antigravity/"), "--mode", "plan", "--output-format", "json",
               "--print-timeout", "600s"]
        try:
            p = subprocess.run(cmd, cwd=info["worktree"], capture_output=True, text=True, timeout=660)
        except subprocess.TimeoutExpired:
            raise RuntimeError("agy no terminó en 600 s") from None
        if p.returncode:
            raise RuntimeError(f"agy salió con {p.returncode}: {(p.stderr or p.stdout)[-200:]}")
        return _leer_agy(p.stdout)
    return con_candidatos("verificar_ui", correr)


SIN_ACCESO = re.compile(r"no (tengo|dispongo de|puedo) (acceso|acceder|leer|abrir|ver|navegar)|copia y pega|copiar y pegar|"
                        r"pega(me)? (el|su) contenido|no puedo (ejecutar|descargar)|(can't|cannot|unable to) (access|read|open|browse)", re.I)


def _msgs_pesado(tid: str, que: str) -> list:
    """Mensajes para modelos sin herramientas: se les da en el mensaje la petición entera, los ficheros/URLs que menciona
    y lo que hizo la tarea anterior. Si aun así dicen que no pueden leer algo, la tarea se para (antes quedaba «hecha»)."""
    e = estado(tid)
    peticion = e.get("peticion_completa") or e["peticion"]
    texto = f"Petición del usuario: {peticion}\nEncargo: {que}"
    ant = _anterior(tid)
    if ant:
        texto += f"\n\nTarea anterior del equipo ({_fecha(ant.get('creada'))}): {ant.get('peticion_completa') or ant.get('peticion')}"
        if ant.get("resumen"):
            texto += f"\nCómo acabó: {ant['resumen']}"
        if ant.get("resultado"):
            texto += f"\nSu resultado (final):\n{ant['resultado'][-2000:]}"
    for a in adjuntos(f"{peticion}\n{que}"):
        texto += f"\n\n### Contenido de {a['ref']}\n{a['texto']}"
    mem = memoria_equipo(e.get("repo"))
    return [{"role": "system", "content": SISTEMA_PESADO + (f"\n\nCuaderno del equipo:\n{mem}" if mem else "")},
                {"role": "user", "content": texto}]


def ejecutar_pesado(tid: str, que: str, llamar=_llamar) -> dict:
    """Modelos sin herramientas; si dicen que no pueden leer algo, la tarea se para (antes quedaba «hecha»)."""
    mensajes = _msgs_pesado(tid, que)
    r = con_candidatos("pesado", lambda m, p: _texto(llamar, m, mensajes))
    r["texto"] = r.pop("valor")
    with (_dir(tid) / "resultado.md").open("a") as f:
        f.write(f"## {que}\n\n{r['texto']}\n\n")
    if SIN_ACCESO.search(r["texto"][:600]):
        raise RuntimeError(f"{r['modelo']} dice que no puede leer lo que se le pide: " + " ".join(r["texto"].split())[:150])
    return r


EJECUTORES = {"implementar": ejecutar_implementar, "planificar": ejecutar_planificar, "revisar": ejecutar_revisar,
              "verificar_ui": ejecutar_verificar_ui, "pesado": ejecutar_pesado}


# ── Director, explorador, competir y abanico ──────────────────────────────────
SISTEMA_DIRECTOR = """Eres el director de un equipo de agentes de programación. Recibes la petición, el reparto provisional de un
coordinador (Gemini), un reconocimiento previo del repo y el cuaderno del equipo. Decide cómo se hace de verdad.
Responde con un plan breve en texto (lo que vas a hacer y por qué) y, AL FINAL, un bloque ```json con
{"modo": "normal|competir|abanico", "tres_d": false, "pasos": [{"capacidad": "implementar|planificar|revisar|verificar_ui|pesado", "que": "..."}]}.
modo=competir solo si hay dos formas razonables y distintas de resolverlo y merece la pena compararlas (gasta el doble); abanico solo para
trabajo de texto pesado donde conviene contrastar varios modelos. Si no hay motivo, normal."""

SISTEMA_3D = """
Este repo es WORMHOLE (diseño 3D para impresión FDM, Artillery Sidewinder X1, boquilla 0.4 mm). Todo diseño pasa por la skill
design-protocol (puertas G3, G4, G5) y fdm-rules. Si la petición es un diseño 3D pon "tres_d": true y reparte los pasos por puertas
(cada implementar seguido de su revisar): el usuario será consultado entre una y otra."""


def _poner(tid: str, **kw) -> dict:
    e = estado(tid)
    e.update(kw)
    _escribir(_dir(tid) / "estado.json", e)
    return e


def _agy(cwd, encargo: str, modelo: str, modo: str) -> dict:
    if libre() and modo != "plan":
        encargo = REGLAS_LIBRE + "\n\n" + encargo
    cmd = ["agy", "-p", encargo, "--model", modelo.removeprefix("antigravity/"), "--mode", modo,
           "--output-format", "json", "--print-timeout", "600s",
           "--dangerously-skip-permissions"]     # lo que hace agy-fast: en headless no puede pedir permiso y sin esto se queda sin respuesta
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=660)
    except subprocess.TimeoutExpired:
        raise RuntimeError("agy no terminó en 600 s") from None
    if p.returncode:
        raise RuntimeError(f"agy salió con {p.returncode}: {(p.stderr or p.stdout)[-200:]}")
    return _leer_agy(p.stdout)


def _codex(cwd, encargo: str, modelo: str = "", escribir: bool = True, tiempo: int = 600) -> dict:
    """codex exec en un directorio (CLI de OpenAI con el login de ChatGPT). Sin la config de usuario (sus MCP solo meten ruido)."""
    cmd = [os.path.expanduser("~/.npm-global/bin/codex"), "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
           "--sandbox", "workspace-write" if escribir else "read-only", "--json", "-C", str(cwd)]
    if escribir and libre():
        cmd = [c for c in cmd if c not in ("--sandbox", "workspace-write")] + ["--dangerously-bypass-approvals-and-sandbox"]
        encargo = REGLAS_LIBRE + "\n\n" + encargo
    if modelo:
        cmd += ["-m", modelo]
    t0 = time.time()
    try:
        p = subprocess.run(cmd + [encargo], capture_output=True, text=True, timeout=tiempo, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"codex no terminó en {tiempo} s") from None
    texto, tokens = "", 0
    for linea in p.stdout.splitlines():
        try:
            j = json.loads(linea)
        except ValueError:
            continue
        if j.get("type") == "item.completed" and j.get("item", {}).get("type") == "agent_message":
            texto = j["item"].get("text", texto)
        elif j.get("type") == "turn.completed":
            u = j.get("usage", {})
            tokens = u.get("input_tokens", 0) + u.get("output_tokens", 0)
    if p.returncode or not texto:
        raise RuntimeError(f"codex salió con {p.returncode}: {(p.stderr or p.stdout)[-200:]}")
    return {"texto": texto, "tokens": tokens, "segundos": round(time.time() - t0)}


def _dirigir(tid: str) -> None:
    """Explorador (Gemini: brief) → director (Claude en modo plan: reparto y modo). Nunca es fatal:
    si algo falla se sigue con el reparto de Gemini."""
    e = estado(tid)
    wt = preparar_worktree(tid, "claude")
    brief = ""
    try:
        r = con_candidatos("explorar", lambda m, pv: _agy(
            wt, "Explora este repo SOLO para preparar el trabajo. Solo lectura: puedes listar y buscar (ls, grep, cat), pero no cambies nada ni hagas push. Indica qué ficheros y funciones tocan "
                f"esta petición, qué riesgos hay y qué pruebas existen. Máximo 15 líneas.\nPetición: {e['peticion_completa']}", m, "plan"))
        brief = r["texto"]
        (_dir(tid) / "brief.md").write_text(brief)
        apuntar_actividad(tid, "antigravity", "explorar terminado", ok=True, modelo=r.get("modelo"), segundos=r.get("segundos"),
                          cap="explorar", motivo=r.get("motivo"))
    except Exception as x:
        apuntar_actividad(tid, "antigravity", f"explorar falló: {str(x)[:150]}", ok=False)
    pasos = "\n".join(f"- {q['capacidad']}: {q['que']}" for q in e["pasos"])
    prompt = (SISTEMA_DIRECTOR + (SISTEMA_3D if e["repo"] == "wormhole" else "")
              + f"\n\nPetición: {e['peticion_completa']}\n\nReparto provisional:\n{pasos}\n\nReconocimiento previo:\n{brief or '(no hay)'}"
              f"\n\nCuaderno:\n{memoria_equipo(e['repo']) or '(vacío)'}")
    try:
        r = con_candidatos("planificar", lambda m, pv: _claude(tid, prompt, m, pv, solo_planear=True))
        txt = r["texto"]
        bloques = re.findall(r"```json\s*(\{.*?\})\s*```", txt, re.S)
        d = json.loads(bloques[-1]) if bloques else _extraer_json(txt)
        nuevo = normalizar_plan({"tipo": "tarea", "repo": e["repo"], "respuesta": "", "pasos": d.get("pasos") or []})
        if not nuevo.get("pasos"):
            raise ValueError("el director no dio pasos")
        (_dir(tid) / "plan.md").write_text(re.sub(r"```json.*?```", "", txt, flags=re.S).strip())
        modo = d.get("modo") if d.get("modo") in ("normal", "competir", "abanico") else "normal"
        _poner(tid, pasos=[{"capacidad": q["capacidad"], "que": q["que"]} for q in nuevo["pasos"]], modo=modo,
               tres_d=bool(d.get("tres_d")) and e["repo"] == "wormhole", dirigido=True)
        apuntar_actividad(tid, "claude", f"dirigir terminado ({modo}): " + " → ".join(q["capacidad"] for q in nuevo["pasos"]),
                          ok=True, modelo=r.get("modelo"), segundos=r.get("segundos"), tokens=r.get("tokens"), cap="dirigir",
                          motivo=r.get("motivo"))
        contar(tid, turnos=1, tokens=r.get("tokens", 0))
        return
    except Exception as x:
        apuntar_actividad(tid, "claude", f"dirigir falló, sigo con el reparto de Gemini: {str(x)[:150]}", ok=False)
    _poner(tid, modo="normal", dirigido=True)


SISTEMA_JUEZ = """Eres el juez de un equipo de agentes. Dos agentes resolvieron lo mismo en ramas distintas. Compara los dos diffs
frente al encargo (corrección, mínimo cambio, riesgo) y elige. Devuelve SOLO JSON: {"ganador": "claude"|"rival", "motivo": "una frase"}."""

SISTEMA_SINTESIS = """Eres el juez de un abanico de modelos: varios resolvieron el mismo encargo. Compara las respuestas, descarta errores
y devuelve UNA respuesta final que recoja lo mejor de todas, sin mencionar el proceso. Español de España."""


def _commit_de(tid: str, agente: str, mensaje: str) -> bool:
    wt = Path(estado(tid)["agentes"][agente]["worktree"])
    _git(wt, "add", "-A")
    if not _git(wt, "status", "--porcelain").strip():
        return False
    _git(wt, "-c", f"user.name=equipo-{agente}", "-c", "user.email=equipo@localhost", "commit", "-qm", mensaje[:200])
    return True


def _diff_agente(tid: str, agente: str) -> str:
    info = estado(tid)["agentes"].get(agente)
    return _git(Path(info["worktree"]), "diff", info["base"], "HEAD") if info else ""


def ejecutar_competir(tid: str, que: str, llamar=_llamar) -> dict:
    """Claude y un rival hacen lo mismo en ramas distintas; un juez elige y la rama de «claude» queda con el ganador.
    El rival es Codex (CLI de OpenAI); si falla, Antigravity (agy); y si no, otro Claude por OmniRoute."""
    from concurrent.futures import ThreadPoolExecutor
    preparar_worktree(tid, "claude")
    rival_wt = str(preparar_worktree(tid, "rival"))

    def a_rival():
        orden = que + "\nHaz el cambio mínimo en este directorio; no hagas commit ni push."
        try:
            if not disponible("chatgpt_go"):
                raise RuntimeError("codex sin cuota")
            return _codex(rival_wt, orden)
        except Exception as x:
            if es_error_de_cuota(str(x)):
                marcar_agotado("chatgpt_go", horas=1)
        try:
            return con_candidatos("explorar", lambda m, pv: _agy(rival_wt, orden, m, "accept-edits"))
        except Exception:
            return con_candidatos("implementar", lambda m, pv: _claude(tid, que, m, pv, agente="rival"))

    with ThreadPoolExecutor(2) as ex:
        fc = ex.submit(lambda: con_candidatos("implementar", lambda m, pv: _claude(tid, que, m, pv)))
        fr = ex.submit(a_rival)
        errs, rr = [], None
        try:
            rc = fc.result()
        finally:
            try:
                rr = fr.result()
            except Exception as x:
                errs.append(f"rival: {str(x)[:120]}")
    _commit_de(tid, "claude", f"equipo({tid}): {que}")
    _commit_de(tid, "rival", f"equipo({tid}) rival: {que}")
    d1, d2 = _diff_agente(tid, "claude")[:MAX_DIFF // 2], _diff_agente(tid, "rival")[:MAX_DIFF // 2]
    tokens = rc.get("tokens", 0) + (rr or {}).get("tokens", 0)
    if rr is None or not d2.strip():
        return {**rc, "tokens": tokens, "texto": rc["texto"] + f"\n(competir: el rival no entregó cambios; gana claude. {'; '.join(errs)})"}
    msgs = [{"role": "system", "content": SISTEMA_JUEZ},
            {"role": "user", "content": f"Encargo: {que}\n\n## claude\n{d1}\n\n## rival\n{d2}"}]
    try:
        j = con_candidatos("planificar", lambda m, pv: _texto(llamar, m, msgs, _extraer_json))
        v = j["valor"]
        tokens += j.get("tokens", 0)
        ganador = "rival" if v.get("ganador") == "rival" else "claude"
        motivo = " ".join(str(v.get("motivo", "")).split())[:200]
    except SinModelo:
        ganador, motivo = "claude", "sin juez disponible; se queda claude"
    if ganador == "rival":
        e = estado(tid)
        _git(Path(e["agentes"]["claude"]["worktree"]), "reset", "--hard", e["agentes"]["rival"]["rama"])
    base = rc if ganador == "claude" else rr
    return {**base, "tokens": tokens, "texto": f"Competición: gana {ganador}. {motivo}\n{base.get('texto', '')}"}


def ejecutar_abanico(tid: str, que: str, llamar=_llamar) -> dict:
    """Hasta 3 modelos de lo pesado hacen lo mismo a la vez y un juez los sintetiza en una sola respuesta."""
    from concurrent.futures import ThreadPoolExecutor
    cands = [m for _, m, pv in CAPACIDADES["pesado"] if disponible(pv)][:3]
    mensajes = _msgs_pesado(tid, que)
    if len(cands) < 2:
        return ejecutar_pesado(tid, que, llamar)
    with ThreadPoolExecutor(len(cands)) as ex:
        fs = [ex.submit(lambda m=m: con_candidatos("pesado", lambda mm, pv: _texto(llamar, mm, mensajes), solo_modelo=m)) for m in cands]
        rs = []
        for f in fs:
            try:
                r = f.result()
                r["texto"] = r.pop("valor")
                rs.append(r)
            except Exception:
                pass
    if not rs:
        raise SinModelo("pesado", ["el abanico no obtuvo ninguna respuesta"])
    tokens = sum(r.get("tokens", 0) for r in rs)
    final = rs[0]
    if len(rs) > 1:
        cuerpo = "\n\n".join(f"## Respuesta {k} ({r['modelo']})\n{r['texto']}" for k, r in enumerate(rs, 1))
        msgs = [{"role": "system", "content": SISTEMA_SINTESIS}, {"role": "user", "content": f"Encargo: {que}\n\n{cuerpo}"}]
        try:
            j = con_candidatos("planificar", lambda m, pv: _texto(llamar, m, msgs))
            final = {**j, "texto": j["valor"]}
            tokens += j.get("tokens", 0)
        except SinModelo:
            pass
    with (_dir(tid) / "resultado.md").open("a") as f:
        f.write(f"## {que} (abanico de {len(rs)})\n\n{final['texto']}\n\n")
    return {**final, "tokens": tokens}


EJECUTORES = {"implementar": ejecutar_implementar, "planificar": ejecutar_planificar, "revisar": ejecutar_revisar,
              "verificar_ui": ejecutar_verificar_ui, "pesado": ejecutar_pesado}


def _cerrar_con(tid: str, est: str, resumen: str, **extra) -> dict:
    e = estado(tid)
    e.update(estado=est, resumen=" ".join(resumen.split())[:500], terminada=time.time(), ahora=None, **extra)
    _escribir(_dir(tid) / "estado.json", e)
    apuntar_pizarra(tid, "equipo", f"{est}: {resumen}")
    apuntar_actividad(tid, "equipo", resumen, ok=est == "hecha", fin=est)
    return e


def ejecutar_plan(plan: dict, peticion: str, ejecutores: dict | None = None) -> dict:
    """Crea la tarea con el plan del coordinador y la ejecuta (continuar)."""
    tid = crear_tarea(peticion, plan.get("repo"))
    _poner(tid, estado="en_marcha", pasos=[{"capacidad": s["capacidad"], "que": s["que"]} for s in plan["pasos"]], i=0, modo="normal")
    apuntar_actividad(tid, "coordinador", " → ".join(s["capacidad"] for s in plan["pasos"]), ok=True, modelo=plan.get("coordinador"))
    return continuar(tid, ejecutores)


def continuar(tid: str, ejecutores: dict | None = None, paralelo: bool | None = None) -> dict:
    """Ejecuta (o retoma desde el paso guardado en estado.json) una tarea. La revisión cruzada: si el revisor pide cambios,
    Claude corrige, como mucho LIMITES['rondas'] veces; luego decide el usuario. Las ramas quedan para que el usuario las mire.
    paralelo: respuesta del usuario a «¿los dejo competir?»."""
    ej = {**EJECUTORES, **(ejecutores or {})}
    inyectados = bool(ejecutores)
    e = estado(tid)
    e.pop("terminada", None)
    e.update(estado="en_marcha", pregunta=None)
    if paralelo is not None:
        e["paralelo"] = bool(paralelo)
    _escribir(_dir(tid) / "estado.json", e)

    def fin(est, resumen, **extra):
        r = _cerrar_con(tid, est, resumen, **extra)
        if not inyectados and est in ("hecha", "al_usuario", "parada"):
            aprender(tid)
        return r

    if not inyectados and not e.get("dirigido") and e.get("repo") and any(q["capacidad"] == "implementar" for q in e["pasos"]):
        _dirigir(tid)
        e = estado(tid)
    if e.get("modo") == "competir" and e.get("paralelo") is None and not inyectados:
        return _cerrar_con(tid, "espera_por_ti", "El director propone que dos agentes compitan en ramas distintas (gasta el doble de cuota). "
                           "¿Los dejo competir?", pregunta="paralelo")

    entrega = [""]

    def paso(cap, que, n=None, fn=None):
        """Un turno de un agente: pizarra + contadores + historial. Si el agente falla se reintenta una vez;
        si vuelve a fallar (o no queda cuota) la tarea espera al usuario. Devuelve (resultado, (estado, motivo) o None)."""
        est = estado(tid)
        previsto = elegir(cap) or {}
        quien = previsto.get("agente", cap)
        est.update(ahora=cap, ahora_agente=quien, ahora_que=" ".join(que.split())[:160], ahora_paso=n)  # para las tarjetas
        _escribir(_dir(tid) / "estado.json", est)
        for intento in (1, 2):
            apuntar_actividad(tid, quien, f"{cap}: {que}", intento=intento if intento > 1 else None,
                              cap=cap, modelo=previsto.get("modelo"), motivo=previsto.get("motivo"))
            try:
                r = (fn or ej[cap])(tid, que)
                break
            except SinModelo as x:
                motivo = f"no queda cuota para {cap} ({'; '.join(x.errores)[:200]})"
                apuntar_actividad(tid, quien, motivo, ok=False)
                return None, ("espera_por_ti", motivo)
            except Exception as x:
                motivo = f"{cap} falló: {str(x)[:200]}"
                apuntar_actividad(tid, quien, motivo, ok=False, intento=intento)
        else:
            return None, ("espera_por_ti", motivo + " (también al reintentarlo)")
        quien = r.get("agente", quien)
        apuntar_actividad(tid, quien, f"{cap} terminado", ok=r.get("ok", True) is not False, modelo=r.get("modelo"),
                          segundos=r.get("segundos"), tokens=r.get("tokens"), cap=cap, motivo=r.get("motivo"))
        if cap == "implementar" and r.get("modelo"):
            _poner(tid, autor_modelo=r["modelo"])       # para que el revisor sea de otro fabricante
        if cap != "revisar" and (r.get("texto") or "").strip():
            entrega[0] = r["texto"]                      # lo último que entregó un agente: es lo que se le cuenta al usuario
        if not apuntar_pizarra(tid, quien, r.get("texto", "")):
            return r, ("parada", "la pizarra está llena")
        m = contar(tid, turnos=1, tokens=r.get("tokens", 0))
        return r, ("parada", m) if m else None

    pasos = e["pasos"]
    total = len(pasos)
    i = e.get("i", 0)
    encargo = e.get("encargo")      # último 'implementar', el que revisa el revisor
    while i < total:
        cap, que = pasos[i]["capacidad"], pasos[i]["que"]
        if cap == "revisar" and not encargo:
            i += 1
            continue
        fn = None
        if cap == "implementar" and e.get("modo") == "competir" and e.get("paralelo") and "implementar" not in (ejecutores or {}):
            fn = ejecutar_competir
        elif cap == "pesado" and e.get("modo") == "abanico" and "pesado" not in (ejecutores or {}):
            fn = ejecutar_abanico
        r, corte = paso(cap, que if cap != "revisar" else encargo, f"{i + 1}/{total}", fn)
        if corte:
            return fin(*corte)
        if cap == "implementar":
            encargo = que
        if cap == "revisar":
            while not r["ok"]:
                if r.get("vacio"):
                    return fin("al_usuario", "el implementador no cambió nada; mira la pizarra")
                if contar(tid, rondas=1):
                    return fin("al_usuario", f"sin acuerdo tras {LIMITES['rondas']} rondas: " + " | ".join(r["comentarios"]))
                arreglo = f"Corrige lo que pide la revisión de tu cambio anterior.\nEncargo: {encargo}\nRevisión: " + " | ".join(r["comentarios"])
                for cap2, que2 in (("implementar", arreglo), ("revisar", encargo)):
                    r, corte = paso(cap2, que2, f"ronda {estado(tid).get('rondas', 0)}")
                    if corte:
                        return fin(*corte)
        i += 1
        _poner(tid, i=i, encargo=encargo)
        if cap == "revisar" and e.get("tres_d") and i < total:      # puerta del design-protocol: decide el usuario
            return _cerrar_con(tid, "espera_por_ti", "Puerta del diseño 3D superada (implementado y revisado). "
                               "Mira la rama y di «adelante» para seguir con la siguiente.", pregunta="puerta")
    rama = estado(tid)["agentes"].get("claude", {}).get("rama")
    return fin("hecha", informe(entrega[0], rama), informe=" ".join(entrega[0].split())[:MAX_INFORME])


MAX_INFORME = 3000


def informe(texto: str, rama: str | None = None) -> str:
    """Resumen final de una tarea: lo que hizo el agente, con sus palabras (el usuario lo quiere en el chat, no un
    «mira la rama»). La rama, si la hay, va al final como dato secundario."""
    cuerpo = " ".join(texto.split())
    if not cuerpo:
        cuerpo = "el agente no dejó informe"
    return cuerpo + (f" (rama {rama})" if rama else "")


def probar_agentes() -> dict:
    """Pregunta «responde OK» a cada agente (consume una petición mínima de cada uno). {agente: 'OK' | motivo del fallo}."""
    from concurrent.futures import ThreadPoolExecutor
    from teclado import BASE
    tmp = Path(os.environ.get("TMPDIR", "/tmp"))
    ping = "Responde únicamente con la palabra OK. No uses ninguna herramienta."

    def claude():
        env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "OMNIROUTE_"))}
        from acciones import AJUSTES_DIRECTO
        p = subprocess.run(["claude", "-p", ping, "--settings", AJUSTES_DIRECTO], capture_output=True, text=True, timeout=90, env=env, cwd=tmp, stdin=subprocess.DEVNULL)
        if p.returncode or not p.stdout.strip():
            raise RuntimeError((p.stderr or p.stdout)[-150:])

    pruebas = {"claude": claude,
               "codex": lambda: _codex(tmp, ping, escribir=False, tiempo=90),
               "antigravity": lambda: _agy(tmp, ping, CAPACIDADES["explorar"][0][1], "plan"),
               "omniroute": lambda: _llamar(CAPACIDADES["pesado"][0][1], [{"role": "user", "content": ping}], 20)}
    def una(k):
        try:
            pruebas[k]()
            return "OK"
        except Exception as x:
            return str(x)[:150] or "falló"
    with ThreadPoolExecutor(len(pruebas)) as ex:
        fut = {k: ex.submit(una, k) for k in pruebas}
        return {k: f.result() for k, f in fut.items()}
