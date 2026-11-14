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


def crear_tarea(peticion: str, repo: str = "delta") -> str:
    if repo not in REPOS:
        raise ValueError(f"repo desconocido: {repo}")
    peticion = " ".join(peticion.split())[:MAX_LINEA]
    tid = time.strftime("%Y%m%d-%H%M%S")
    while _dir(tid).exists():
        tid += "b"
    d = _dir(tid)
    d.mkdir(parents=True)
    (d / "pizarra.md").write_text(CABECERA.format(id=tid, repo=repo, peticion=peticion, rel=MAX_RELEVO,
                                                  rondas=LIMITES["rondas"]) + "\n")
    _escribir(d / "estado.json", {"id": tid, "peticion": peticion, "repo": repo, "estado": "nueva",
                                  "turnos": 0, "tokens": 0, "rondas": 0, "agentes": {}, "creada": time.time()})
    return tid


def estado(tid: str) -> dict:
    return _leer(_dir(tid) / "estado.json", {})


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
    e["agentes"][agente] = {"rama": rama, "worktree": str(destino)}
    _escribir(_dir(tid) / "estado.json", e)
    return destino


def cerrar_tarea(tid: str, borrar_ramas: bool = False):
    """Quita los worktrees (la pizarra y el estado se quedan como registro)."""
    e = estado(tid)
    repo = REPOS[e["repo"]]
    for ag, info in e.get("agentes", {}).items():
        if Path(info["worktree"]).exists():
            _git(repo, "worktree", "remove", "--force", info["worktree"])
        if borrar_ramas:
            _git(repo, "branch", "-D", info["rama"])
    e["estado"] = "cerrada"
    _escribir(_dir(tid) / "estado.json", e)
