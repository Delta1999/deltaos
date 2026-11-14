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


def test_coordinador_tolera_tool_calls_y_lee_adjuntos():
    # Gemini por Antigravity a veces devuelve tool_calls con content=null: segunda llamada con el aviso, no se quema el candidato
    bueno = '{"tipo":"charla","respuesta":"hola","pasos":[]}'
    llamadas = []
    def falso(modelo, mensajes):
        llamadas.append(mensajes)
        if len(llamadas) == 1:
            return {"choices": [{"message": {"content": None, "tool_calls": [{"function": {"name": "memory_search"}}]}}], "usage": {"total_tokens": 10}}
        return {"choices": [{"message": {"content": bueno}}], "usage": {"total_tokens": 20}}
    q.marcar_agotado("antigravity", horas=0)
    plan = q.coordinar("hola", llamar=falso)
    assert plan["tipo"] == "charla" and len(llamadas) == 2 and llamadas[1][-1]["content"] == q.NUDGE_JSON
    assert plan["coordinador"] == q.CAPACIDADES["coordinar"][0][1]
    # prosa sin JSON dos veces → charla con esa prosa, en vez de error
    prosa = lambda m, s: {"choices": [{"message": {"content": "Pues no sé qué decirte"}}], "usage": {}}
    assert q.coordinar("x", llamar=prosa)["respuesta"].startswith("Pues no sé")
    # la conversación queda apuntada y el contexto la trae; el fichero mencionado se lee entero
    f = Path(tempfile.mkdtemp()) / "nota.txt"; f.write_text("Pepe usa PETG.")
    assert "hola" in q.contexto_coordinador("otra") and q.adjuntos(f"resume {f}") == [{"ref": str(f), "texto": "Pepe usa PETG."}]
    assert q.adjuntos("nada") == []
    print("✓ coordinador: tool_calls/null → reintento con aviso; prosa → charla; conversación y adjuntos en el contexto")


def test_revision_cruzada_y_tope_de_rondas():
    plan = {"repo": None, "pasos": [{"capacidad": "implementar", "que": "botón"}, {"capacidad": "revisar", "que": "botón"}]}
    llam = []
    def impl(tid, que):
        llam.append(("impl", que[:9]))
        return {"agente": "claude", "texto": "hecho", "tokens": 100}
    def rev_que_cede(tid, que, n=[0]):
        n[0] += 1
        llam.append(("rev", n[0]))
        return {"agente": "codex", "ok": n[0] > 1, "comentarios": ["a.py:3 — falta el caso vacío"], "texto": "x", "tokens": 10}
    e = q.ejecutar_plan(plan, "pon un botón", {"implementar": impl, "revisar": rev_que_cede})
    assert e["estado"] == "hecha" and e["rondas"] == 1 and e["turnos"] == 4
    assert llam == [("impl", "botón"), ("rev", 1), ("impl", "Corrige l"), ("rev", 2)]
    nunca = lambda tid, que: {"agente": "codex", "ok": False, "comentarios": ["no"], "texto": "no", "tokens": 1}
    e = q.ejecutar_plan(plan, "otro", {"implementar": impl, "revisar": nunca})
    assert e["estado"] == "al_usuario" and "sin acuerdo tras 2 rondas" in e["resumen"]
    print("✓ revisión cruzada: corrige con los comentarios y a las 2 rondas decide el usuario")


def test_sin_cuota_para_y_solo_texto():
    def sin(tid, que):
        raise q.SinModelo("pesado", ["x: 429"])
    e = q.ejecutar_plan({"repo": None, "pasos": [{"capacidad": "pesado", "que": "resume"}]}, "resume el log", {"pesado": sin})
    assert e["estado"] == "espera_por_ti" and "no queda cuota para pesado" in e["resumen"] and e["repo"] is None
    def falso(modelo, mensajes):
        if "llama" in modelo or modelo.endswith(":free"):
            raise RuntimeError("HTTP 429: rate limit")
        return {"choices": [{"message": {"content": "resumen corto"}}], "usage": {"total_tokens": 7}}
    e = q.ejecutar_plan({"repo": None, "pasos": [{"capacidad": "pesado", "que": "resume"}]}, "resume",
                        {"pesado": lambda tid, que: q.ejecutar_pesado(tid, que, llamar=falso)})
    assert e["estado"] == "hecha", e
    assert "resumen corto" in (q.raiz() / "tareas" / e["id"] / "resultado.md").read_text()
    assert e["resumen"] == "resumen corto" == e["informe"] and "resultado.md" not in e["resumen"], e   # el contenido, no un puntero
    print("✓ ejecución: sin cuota espera por ti con motivo; lo solo de texto va a resultado.md sin repo")


def test_reintento_y_espera_por_ti_con_historial():
    plan = {"repo": None, "pasos": [{"capacidad": "implementar", "que": "x"}]}
    def falla_una(tid, que, n=[0]):
        n[0] += 1
        if n[0] == 1:
            raise RuntimeError("se cayó la red")
        return {"agente": "claude", "texto": "hecho", "tokens": 5, "modelo": "opus"}
    e = q.ejecutar_plan(plan, "reintenta", {"implementar": falla_una})
    assert e["estado"] == "hecha", e
    act = q.actividad(e["id"])
    assert all(a["tid"] == e["id"] for a in act)
    assert [(a["quien"], a["ok"]) for a in act] == [("coordinador", True), ("claude", None), ("claude", False),
                                                     ("claude", None), ("claude", True), ("equipo", True)], act
    assert act[3]["intento"] == 2 and act[4]["modelo"] == "opus" and act[-1]["fin"] == "hecha"

    def siempre(tid, que):
        raise RuntimeError("roto")
    e = q.ejecutar_plan(plan, "no sale", {"implementar": siempre})
    assert e["estado"] == "espera_por_ti" and "también al reintentarlo" in e["resumen"], e
    act = q.actividad(e["id"])
    assert sum(a["ok"] is False and a["quien"] == "claude" for a in act) == 2 and act[-1]["fin"] == "espera_por_ti"
    t = next(t for t in q.panorama(n=50)["tareas"] if t["id"] == e["id"])
    assert t["actividad"] == act
    print("✓ reintento: un fallo se reintenta; dos fallos → espera por ti; historial con el id de la tarea en cada entrada")


def test_leer_agy_respuesta_vacia_es_error():
    ok = '{"status":"SUCCESS","response":"todo bien\\n","usage":{"total_tokens":23542}}'
    assert q._leer_agy(ok) == {"texto": "todo bien", "tokens": 23542}
    vacio = '{"status":"SUCCESS","response":"","denied_actions":[{"action":"command","display_name":"Bash"}]}'
    try:
        q._leer_agy(vacio)
        assert False, "una respuesta vacía no puede contar como verificación"
    except RuntimeError as e:
        assert "denegado: Bash" in str(e)
    print("✓ agy: lee respuesta y tokens; vacía con acciones denegadas → error")


def test_panorama_para_el_panel():
    impl = lambda tid, que: (q.estado(tid)["ahora"] == "implementar" or 1 / 0) and {"agente": "claude", "texto": "hecho", "tokens": 3}
    e = q.ejecutar_plan({"repo": None, "pasos": [{"capacidad": "implementar", "que": "x"}]}, "panorama", {"implementar": impl})
    assert e["estado"] == "hecha" and e["ahora"] is None
    p = q.panorama(n=50)
    nombres = {a["nombre"] for a in p["agentes"]}
    assert nombres == {"gemini", "claude", "codex", "antigravity", "omniroute"}
    t = next(t for t in p["tareas"] if t["id"] == e["id"])
    assert "claude] hecho" in t["pizarra"] and "Reglas:" not in t["pizarra"]
    assert p["tareas"] == sorted(p["tareas"], key=lambda t: t["id"], reverse=True)
    assert all("disponible" in m for a in p["agentes"] for m in a["modelos"])
    assert [c["modelo"] for c in p["reparto"]["revisar"]] == [m for _, m, _ in q.CAPACIDADES["revisar"]]
    ini = next(x for x in t["actividad"] if x.get("cap") == "implementar" and x["ok"] is None)
    assert ini["motivo"] and ini["modelo"]                                       # el paso nace con su modelo previsto y su porqué
    print("✓ panorama: 5 agentes con cuota, tareas recientes primero y pizarra sin cabecera")


def test_cuaderno_y_fabricante():
    q._apuntar_cuaderno("delta", ["usa .venv/bin/python"])
    q._apuntar_cuaderno("delta", ["usa .venv/bin/python", "no reinicies Delta desde un hijo"])
    m = q.memoria_equipo("delta")
    assert m.count("usa .venv/bin/python") == 1 and "no reinicies Delta" in m      # sin duplicados
    assert q.fabricante("claude-sonnet-5-5") == q.fabricante("opus") == "anthropic"
    assert q.fabricante("openai/gpt-5") == "openai" != q.fabricante("gemini-3-pro")
    r = q.con_candidatos("revisar", lambda m, pv: {"texto": m}, excluir_fab="openai")
    assert q.fabricante(r["modelo"]) != "openai"                                  # el revisor no es de la casa del autor
    assert "revisión cruzada" in r["motivo"].lower() and "openai" in r["motivo"], r["motivo"]   # el panel enseña el porqué
    assert "preferido" in q.con_candidatos("planificar", lambda m, pv: {"texto": m})["motivo"]
    print("✓ cuaderno sin duplicados; fabricante; con_candidatos excluye al fabricante del autor")


def test_continuar_puerta_3d_y_reanudar():
    tid = q.crear_tarea("diseña una caja", None)
    q._poner(tid, estado="en_marcha", i=0, modo="normal", tres_d=True,
             pasos=[{"capacidad": c, "que": n} for c, n in (("implementar", "G3"), ("revisar", "G3"), ("implementar", "G4"), ("revisar", "G4"))])
    llam = []
    ej = {"implementar": lambda t, que: llam.append(("impl", que)) or {"agente": "claude", "texto": "ok", "tokens": 1, "modelo": "claude-x"},
          "revisar": lambda t, que: llam.append(("rev", que)) or {"agente": "codex", "texto": "bien", "ok": True, "comentarios": []}}
    e = q.continuar(tid, ej)
    assert e["estado"] == "espera_por_ti" and e["pregunta"] == "puerta" and e["i"] == 2 and e["autor_modelo"] == "claude-x"
    assert llam == [("impl", "G3"), ("rev", "G3")]
    e = q.continuar(tid, ej)                                  # «adelante»: sigue desde el paso guardado
    assert e["estado"] == "hecha" and llam[2:] == [("impl", "G4"), ("rev", "G4")]
    print("✓ continuar: la puerta del diseño 3D espera al usuario y reanuda desde el paso guardado")


def test_planes_persisten_en_disco():
    import equipo_delta as d
    d._guardar_planes({"1": {"texto": "x", "plan": {"tipo": "tarea", "pasos": [{"capacidad": "pesado", "que": "x"}]}, "t": 1.0}})
    assert d._planes()["1"]["texto"] == "x"                   # sobrevive a un reinicio (otra lectura desde disco)
    d._OCUPADO["peticion"] = "otra cosa"
    try:
        assert "ya está con" in d.lanzar("1")["error"]
        d._OCUPADO["peticion"] = None
        assert "ya no existe" in d.lanzar("99")["error"]
    finally:
        d._OCUPADO["peticion"] = None
    print("✓ planes: persisten en disco; ocupado y plan inexistente dan error claro")


def test_codex_lee_respuesta_y_tokens():
    import types
    salida = ('{"type":"item.completed","item":{"type":"agent_message","text":"hecho"}}\nruido\n'
              '{"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":5}}\n')
    orig = q.subprocess.run
    try:
        q.subprocess.run = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout=salida, stderr="")
        assert q._codex("/tmp", "x") == {"texto": "hecho", "tokens": 15, "segundos": 0}
        q.subprocess.run = lambda *a, **k: types.SimpleNamespace(returncode=1, stdout="", stderr="boom")
        try:
            q._codex("/tmp", "x"); assert False
        except RuntimeError as x:
            assert "boom" in str(x)
    finally:
        q.subprocess.run = orig
    print("✓ codex: lee respuesta y tokens del JSON; fallo → error")


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
