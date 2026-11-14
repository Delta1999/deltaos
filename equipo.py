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

REPOS = {"delta": Path.home() / "gemini-live-assistant", "wormhole": Path.home() / "Escritorio/WORMHOLE"}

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
        tareas.append({**e, "pizarra": piz.split("---\n", 1)[-1].strip(), "resultado": res, "actividad": actividad(t.name)})
    return {"agentes": list(agentes.values()), "cuotas": cuotas, "tareas": tareas, "limites": LIMITES}


def elegir(capacidad: str, ahora: float | None = None):
    """Primer candidato con cuota. None = no queda ninguno: hay que avisar al usuario."""
    for agente, modelo, prov in CAPACIDADES[capacidad]:
        if disponible(prov, ahora):
            return {"agente": agente, "modelo": modelo, "proveedor": prov}
    return None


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
    adj = adjuntos(peticion)
    if adj:
        partes.append("### Ficheros y URLs que menciona\n" + "\n".join(
            f"- {a['ref']} ({len(a['texto'])} caracteres): {' '.join(a['texto'].split())[:400]}" for a in adj))
    return "\n\n".join(partes)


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


def con_candidatos(capacidad: str, fn) -> dict:
    """Prueba fn(modelo, proveedor) con cada candidato con cuota, en orden. fn devuelve un dict con
    'tokens'; si falla por cuota, ese proveedor sale del reparto y se pasa al siguiente."""
    errores = []
    for agente, modelo, prov in CAPACIDADES[capacidad]:
        if not disponible(prov):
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
            continue
        apuntar_uso(prov, r.get("tokens", 0))
        return {**r, "agente": agente, "modelo": modelo, "proveedor": prov, "segundos": round(time.time() - t0, 1)}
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
                       "Bash(git log:*)", f"Bash({REPOS['delta']}/.venv/bin/python:*)", "WebSearch", "WebFetch"]
PROHIBIDAS_CLAUDE = ["Bash(git push:*)", "Bash(git commit:*)"]
TIEMPO_CLAUDE = 1200     # s por encargo
MAX_DIFF = 60_000        # caracteres del diff que se mandan al revisor


def _claude(tid: str, encargo: str, modelo: str, prov: str, solo_planear: bool = False) -> dict:
    """claude -p dentro del worktree del agente 'claude'. claude_pro = login Pro directo; si no, por OmniRoute."""
    from teclado import BASE
    wt = preparar_worktree(tid, "claude")
    ajustes = ({"ANTHROPIC_BASE_URL": "https://api.anthropic.com", "ANTHROPIC_AUTH_TOKEN": "",
                "ANTHROPIC_API_KEY": "", "ANTHROPIC_MODEL": ""} if prov == "claude_pro"
               else {"ANTHROPIC_BASE_URL": BASE, "ANTHROPIC_MODEL": modelo})
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "OMNIROUTE_"))}
    sist = SISTEMA_CLAUDE.format(repo=estado(tid)["repo"], python=f"{REPOS['delta']}/.venv/bin/python")
    cmd = ["claude", "-p", "--output-format", "json", "--settings", json.dumps({"env": ajustes}),
           "--permission-mode", "plan" if solo_planear else "acceptEdits",
           "--allowedTools", ",".join(HERRAMIENTAS_CLAUDE), "--disallowedTools", ",".join(PROHIBIDAS_CLAUDE),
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
    d = diff_de(tid)
    if not d.strip():
        return {"texto": "no hay diff que revisar", "ok": False, "vacio": True, "comentarios": [], "tokens": 0}
    if len(d) > MAX_DIFF:
        d = d[:MAX_DIFF] + f"\n… (diff recortado: {len(d) - MAX_DIFF} caracteres más)"
    mensajes = [{"role": "system", "content": SISTEMA_REV}, {"role": "user", "content": f"Encargo: {que}\n\nDiff:\n{d}"}]
    r = con_candidatos("revisar", lambda m, p: _texto(llamar, m, mensajes, _extraer_json))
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


def ejecutar_pesado(tid: str, que: str, llamar=_llamar) -> dict:
    """Modelos sin herramientas: se les da en el mensaje la petición entera, los ficheros/URLs que menciona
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
    mensajes = [{"role": "system", "content": SISTEMA_PESADO}, {"role": "user", "content": texto}]
    r = con_candidatos("pesado", lambda m, p: _texto(llamar, m, mensajes))
    r["texto"] = r.pop("valor")
    with (_dir(tid) / "resultado.md").open("a") as f:
        f.write(f"## {que}\n\n{r['texto']}\n\n")
    if SIN_ACCESO.search(r["texto"][:600]):
        raise RuntimeError(f"{r['modelo']} dice que no puede leer lo que se le pide: " + " ".join(r["texto"].split())[:150])
    return r


EJECUTORES = {"implementar": ejecutar_implementar, "planificar": ejecutar_planificar, "revisar": ejecutar_revisar,
              "verificar_ui": ejecutar_verificar_ui, "pesado": ejecutar_pesado}


def _cerrar_con(tid: str, est: str, resumen: str) -> dict:
    e = estado(tid)
    e.update(estado=est, resumen=" ".join(resumen.split())[:500], terminada=time.time(), ahora=None)
    _escribir(_dir(tid) / "estado.json", e)
    apuntar_pizarra(tid, "equipo", f"{est}: {resumen}")
    apuntar_actividad(tid, "equipo", resumen, ok=est == "hecha", fin=est)
    return e


def ejecutar_plan(plan: dict, peticion: str, ejecutores: dict | None = None) -> dict:
    """Ejecuta el plan del coordinador. La revisión cruzada: si el revisor pide cambios, Claude corrige,
    como mucho LIMITES['rondas'] veces; luego decide el usuario. Las ramas quedan para que el usuario las mire."""
    ej = {**EJECUTORES, **(ejecutores or {})}
    tid = crear_tarea(peticion, plan.get("repo"))
    e = estado(tid)
    e.update(estado="en_marcha", pasos=[{"capacidad": s["capacidad"], "que": s["que"]} for s in plan["pasos"]])
    _escribir(_dir(tid) / "estado.json", e)

    def paso(cap, que, n=None):
        """Un turno de un agente: pizarra + contadores + historial. Si el agente falla se reintenta una vez;
        si vuelve a fallar (o no queda cuota) la tarea espera al usuario. Devuelve (resultado, (estado, motivo) o None)."""
        e = estado(tid)
        quien = (elegir(cap) or {}).get("agente", cap)
        e.update(ahora=cap, ahora_agente=quien, ahora_que=" ".join(que.split())[:160], ahora_paso=n)  # para las tarjetas
        _escribir(_dir(tid) / "estado.json", e)
        for intento in (1, 2):
            apuntar_actividad(tid, quien, f"{cap}: {que}", intento=intento if intento > 1 else None)
            try:
                r = ej[cap](tid, que)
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
                          segundos=r.get("segundos"), tokens=r.get("tokens"))
        if not apuntar_pizarra(tid, quien, r.get("texto", "")):
            return r, ("parada", "la pizarra está llena")
        m = contar(tid, turnos=1, tokens=r.get("tokens", 0))
        return r, ("parada", m) if m else None

    apuntar_actividad(tid, "coordinador", " → ".join(s["capacidad"] for s in plan["pasos"]), ok=True,
                      modelo=plan.get("coordinador"))
    encargo = None   # último 'implementar', el que revisa el revisor
    total = len(plan["pasos"])
    for i, s in enumerate(plan["pasos"], 1):
        cap, que = s["capacidad"], s["que"]
        if cap == "revisar" and not encargo:
            continue
        r, corte = paso(cap, que if cap != "revisar" else encargo, f"{i}/{total}")
        if corte:
            return _cerrar_con(tid, *corte)
        if cap == "implementar":
            encargo = que
        if cap != "revisar":
            continue
        while not r["ok"]:
            if r.get("vacio"):
                return _cerrar_con(tid, "al_usuario", "el implementador no cambió nada; mira la pizarra")
            if contar(tid, rondas=1):
                return _cerrar_con(tid, "al_usuario", f"sin acuerdo tras {LIMITES['rondas']} rondas: " + " | ".join(r["comentarios"]))
            arreglo = f"Corrige lo que pide la revisión de tu cambio anterior.\nEncargo: {encargo}\nRevisión: " + " | ".join(r["comentarios"])
            for cap2, que2 in (("implementar", arreglo), ("revisar", encargo)):
                r, corte = paso(cap2, que2, f"ronda {estado(tid).get('rondas', 0)}")
                if corte:
                    return _cerrar_con(tid, *corte)
    rama = estado(tid)["agentes"].get("claude", {}).get("rama")
    return _cerrar_con(tid, "hecha", f"rama {rama} lista para revisar" if rama else "resultado en resultado.md")
