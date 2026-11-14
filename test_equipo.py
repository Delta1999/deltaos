"""Equipo de agentes, fase 1 (.venv/bin/python test_equipo.py)"""
import os, subprocess, tempfile
from pathlib import Path

os.environ["EQUIPO_RAIZ"] = tempfile.mkdtemp(prefix="equipo-test-")
import equipo as q


def test_elegir_salta_al_siguiente_con_cuota():
    assert q.elegir("revisar")["proveedor"] == "chatgpt_go"
    q.marcar_agotado("chatgpt_go", horas=1)
    assert q.elegir("revisar")["proveedor"] == "grok"
    q.marcar_agotado("antigravity", horas=1)
    assert q.elegir("verificar_ui") is None          # sin candidato: se avisa al usuario
    assert q.disponible("chatgpt_go", ahora=q.time.time() + 7200)
    print("✓ elegir: proveedor agotado → siguiente; ninguno → None")


def test_tope_openrouter_gratis():
    t = 1_000_000.0
    for i in range(20):
        q.apuntar_uso("openrouter_free", ahora=t + i)
    assert not q.disponible("openrouter_free", ahora=t + 21)      # 20 por minuto
    assert q.disponible("openrouter_free", ahora=t + 90)
    for i in range(980):
        q.apuntar_uso("openrouter_free", ahora=t + 100 + i * 61)
    fin = t + 100 + 980 * 61
    assert not q.disponible("openrouter_free", ahora=fin)          # 1000 al día
    r = q.resumen_cuotas(ahora=fin)["openrouter_free"]
    assert r["usos_24h"] == 1000 and r["tope_dia"] == 1000 and not r["disponible"]
    assert q.elegir("pesado", ahora=fin)["proveedor"] == "cerebras"   # agotado → siguiente
    print("✓ cuotas: OpenRouter gratis respeta 20/min y 1000/día")


def test_pizarra_solo_añade_recorta_y_se_llena():
    tid = q.crear_tarea("arregla   el\nbotón", "delta")
    assert "Petición: arregla el botón" in (q.raiz() / "tareas" / tid / "pizarra.md").read_text()
    assert q.apuntar_pizarra(tid, "claude", "\n".join(f"línea {i}" for i in range(10)) + "x" * 500)
    txt = (q.raiz() / "tareas" / tid / "pizarra.md").read_text()
    assert txt.count("[") == q.MAX_RELEVO and "líneas recortadas" in txt
    while q.apuntar_pizarra(tid, "codex", "a\nb\nc"):
        pass
    assert (q.raiz() / "tareas" / tid / "pizarra.md").read_text().count("\n") <= q.LIMITES["lineas_pizarra"]
    print("✓ pizarra: relevos de 3 líneas y nunca pasa de 40")


def test_limites_duros_paran_la_tarea():
    tid = q.crear_tarea("x")
    assert q.contar(tid, turnos=5, tokens=1000) is None
    assert q.contar(tid, rondas=3) == "más de 2 rondas de discusión"
    assert q.estado(tid)["estado"] == "parada"
    print("✓ límites: superar uno para la tarea con su motivo")


def test_worktree_por_agente():
    repo = Path(tempfile.mkdtemp(prefix="repo-test-"))
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)
    g("init", "-q"); (repo / "a.txt").write_text("1")
    g("add", "."); g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i")
    q.REPOS["prueba"] = repo
    tid = q.crear_tarea("y", "prueba")
    w = q.preparar_worktree(tid, "claude")
    assert (w / "a.txt").exists() and q.estado(tid)["agentes"]["claude"]["rama"] == f"equipo/{tid}/claude"
    q.cerrar_tarea(tid, borrar_ramas=True)
    assert not w.exists() and q.estado(tid)["estado"] == "cerrada"
    print("✓ worktrees: uno por agente en su rama, y se quitan al cerrar")


def test_coordinador_valida_y_salta_si_no_hay_cuota():
    # respuesta simulada: capacidad inventada, implementar sin revisar y JSON envuelto en ```
    bueno = '```json\n{"tipo":"tarea","repo":"delta","respuesta":"ok","pasos":[{"capacidad":"volar","que":"x"},{"capacidad":"implementar","que":"botón"}]}\n```'
    llamadas = []
    def falso(modelo, mensajes):
        llamadas.append(modelo)
        if len(llamadas) == 1:
            raise RuntimeError("HTTP 429: quota exceeded")
        return {"choices": [{"message": {"content": bueno}}], "usage": {"total_tokens": 50}}
    q.marcar_agotado("antigravity", horas=0)   # deja antigravity libre por si otro test lo agotó
    plan = q.coordinar("pon un botón", llamar=falso)
    assert [s["capacidad"] for s in plan["pasos"]] == ["implementar", "revisar"]
    assert plan["coordinador"] == q.CAPACIDADES["coordinar"][1][1] and not q.disponible("antigravity")
    assert q.normalizar_plan({"tipo": "tarea", "pasos": []})["tipo"] == "duda"
    assert q.coordinar("x", llamar=lambda m, s: 1 / 0)["tipo"] == "error"
    print("✓ coordinador: valida el plan, añade la revisión y salta al siguiente si hay 429")


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
