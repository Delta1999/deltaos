"""DeltaOS: permisos de energía, webs que no se dejan incrustar y cambios de las skills (.venv/bin/python test_deltaos.py)"""
import asyncio

import acciones
import deltaos

# --- webs que prohíben el marco ---
assert deltaos._prohibe_marco({"x-frame-options": "SAMEORIGIN"})
assert deltaos._prohibe_marco({"x-frame-options": "deny"})
assert deltaos._prohibe_marco({"content-security-policy": "default-src 'self'; frame-ancestors 'none'"})
assert deltaos._prohibe_marco({"content-security-policy": "frame-ancestors https://otra.example"})
assert not deltaos._prohibe_marco({"content-security-policy": "frame-ancestors *; default-src 'self'"})
assert not deltaos._prohibe_marco({"content-security-policy": "default-src 'self'"})
assert not deltaos._prohibe_marco({})

# --- apagar y reiniciar: de viva voz sin ventana; si la orden no viene de su voz, se pregunta ---
preguntas, tareas, contesta = [], [], [False]
async def _confirmar(texto, voz=False):
    preguntas.append((texto, voz))
    return contesta[0]
def _tarea(coro):
    coro.close()
    tareas.append(1)
    return None
acciones._confirmar, acciones.tarea = _confirmar, _tarea
acciones.ST.setdefault("trabajos", {})

assert "no quiso" in asyncio.run(deltaos.energia("apagar")) and not tareas
assert "no quiso" in asyncio.run(deltaos.reiniciar_delta()) and not tareas
assert preguntas == [("apagar el ordenador", True), ("reiniciar Delta", True)], preguntas
assert asyncio.run(deltaos.energia("cancelar")) == "No había nada programado." and len(preguntas) == 2  # cancelar no pregunta
assert asyncio.run(deltaos.energia("apagar", sin_preguntar=True)).startswith("Hecho") and len(preguntas) == 2 and len(tareas) == 1
contesta[0] = True
assert asyncio.run(deltaos.energia("suspender", "5")).startswith("Hecho: suspender dentro de 5") and len(tareas) == 2
assert asyncio.run(deltaos.reiniciar_delta()).startswith("Hecho") and len(tareas) == 3
deltaos._PROGRAMADO.clear()

# --- skills: commit fijado en .fuente, cambios enseñados antes de aplicar y borrado de lo que desaparece en origen ---
import tempfile
from pathlib import Path

REPO = {"sha": "a" * 40, "ficheros": {"skills/demo/SKILL.md": b"---\nname: demo\n---\nuno\n", "skills/demo/ref/a.md": b"a\n"}}

class _R:
    def __init__(self, code=200, datos=None, crudo=b""):
        self.status_code, self._d, self.content, self.text = code, datos, crudo, crudo.decode()
    def json(self):
        return self._d

class _Cliente:
    def __init__(self, **k): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def get(self, url):
        if url.endswith("/commits/HEAD"):
            return _R(datos={"sha": REPO["sha"]})
        if "/git/trees/" in url:
            assert REPO["sha"] in url, url  # el árbol se pide por commit, no por HEAD
            return _R(datos={"tree": [{"path": k, "type": "blob", "size": len(v), "sha": deltaos._sha_git(v)}
                                      for k, v in REPO["ficheros"].items()]})
        assert f"/{REPO['sha']}/" in url, url  # y los ficheros también
        ruta = url.split(f"/{REPO['sha']}/", 1)[1]
        return _R(crudo=REPO["ficheros"][ruta]) if ruta in REPO["ficheros"] else _R(404)

async def _nada(*a, **k): return None
tarjetas = []
deltaos.httpx.AsyncClient = _Cliente
deltaos.panel.notificar = lambda *a, **k: None
deltaos.panel.tarjeta = lambda *a, **k: tarjetas.append(a)
acciones.notificar = _nada
deltaos.SKILLS = Path(tempfile.mkdtemp())
d = deltaos.SKILLS / "demo"

assert deltaos._sha_git(b"hola\n") == "5c1b14949828006ed75a3e8858957f86a2f7e2eb"  # = git hash-object
assert asyncio.run(deltaos._descargar_skill("o/r/demo")).startswith("Instalada «demo» (2 archivos, commit aaaaaaa)")
assert (d / ".fuente").read_text().split() == ["o/r/demo", "a" * 40] and (d / "ref/a.md").read_bytes() == b"a\n"
assert "al día" in asyncio.run(deltaos.sincronizar_skills()) and not tarjetas

REPO.update(sha="b" * 40, ficheros={"skills/demo/SKILL.md": b"---\nname: demo\n---\ndos\n", "skills/demo/ref/b.md": b"b\n"})
preguntas.clear()
r = asyncio.run(deltaos.sincronizar_skills("si"))  # sin haberlo enseñado antes, «si» no aplica nada
assert "no he tocado nada" in r and "+dos" in r and "nuevo ref/b.md" in r and "desaparece ref/a.md" in r, r
assert len(tarjetas) == 1 and not preguntas and (d / "ref/a.md").exists() and "uno" in (d / "SKILL.md").read_text()
r = asyncio.run(deltaos.sincronizar_skills("si"))
assert r.startswith("Actualizadas: demo") and len(preguntas) == 1, r
assert "dos" in (d / "SKILL.md").read_text() and (d / "ref/b.md").exists() and not (d / "ref/a.md").exists()
assert (d / ".fuente").read_text().split()[1] == "b" * 40

REPO.update(sha="c" * 40)  # el origen cambia entre enseñarlo y aceptarlo: se vuelve a enseñar, no se aplica lo no visto
REPO["ficheros"]["skills/demo/SKILL.md"] = b"tres\n"
assert "no he tocado nada" in asyncio.run(deltaos.sincronizar_skills())
REPO.update(sha="d" * 40)
REPO["ficheros"]["skills/demo/SKILL.md"] = b"cuatro\n"
assert "no he tocado nada" in asyncio.run(deltaos.sincronizar_skills("si")) and "dos" in (d / "SKILL.md").read_text()
contesta[0] = False
assert "no quiso" in asyncio.run(deltaos.sincronizar_skills("si")) and "dos" in (d / "SKILL.md").read_text()
print("OK: energía y reinicio con permiso, webs que no se incrustan y skills con commit fijado")
