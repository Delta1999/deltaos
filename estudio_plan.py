"""Plan de estudio de la oposición a Guardia Civil: hoy, calendario, temario y preguntas, en el visor del panel.

Pedido el 06/11/2026. Junta en una página (`/estudio`) lo que el usuario llevaba en un Excel y en la cabeza:

  - Temario: los temas de la carpeta del temario (Configuración) con su seguimiento (estado, repasos, próxima fecha
    de repaso, P.D.A. = cuánto cree el usuario que domina el tema, píldoras y notas), sus PDF y si ya pasaron por
    clase_a_apuntes (estudio_clase.py deja «Tema NN - … (Delta).pdf» en DeltaOs/).
  - Agenda: cosas que el usuario apunta para un día («el viernes repasar el tema 4»).
  - Clases: el horario de la academia sale de su Google Calendar por la dirección secreta iCal, que el usuario
    pega en .env como ESTUDIO_ICAL_SECRET_URL. Solo se lee (GET): Delta nunca escribe en su calendario.
  - Preguntas: «tengo esto y esto, ¿cómo lo organizo?», contestadas por Gemini con el estado de arriba.

Mismas reglas que habitos.py: SQLite propio (`estudio_plan.db`, gitignored), los POST de `/estudio/api/*` solo
tocan esta base (y la de preguntas llama a Gemini) y nunca hacen hablar a Delta. Los PDF se sirven solo de la
carpeta del temario.
"""
import asyncio
import fcntl
import json
import os
import re
import sqlite3
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from aiohttp import web

import config

AQUI = Path(__file__).parent
BD = AQUI / "estudio_plan.db"
PAGINA = AQUI / "panel" / "estudio.html"
TEMARIO = config.ruta("carpeta_temario") or Path.home() / "Documentos/Temario"   # las mismas rutas que estudio_clase.py
SALIDA = TEMARIO / "DeltaOs"
MIOS = TEMARIO / "Editados por mi"
TRABAJO = Path.home() / "Documentos/Delta/estudio"

ICAL_VAR = "ESTUDIO_ICAL_SECRET_URL"   # lleva SECRET en el nombre: acciones lo tacha si saliera en una salida
ICAL_CADA = 30 * 60                    # s entre lecturas del calendario
ICAL_ATRAS, ICAL_DELANTE = 60, 240     # días de clases que se guardan alrededor de hoy
# clases de la academia que no se apuntan (lo pidió el usuario el 06/11/2026): inglés, ortografía y psicotécnicos;
# y, ese mismo día, las del grupo de mañana, las «CLASE TUTOR» y los seminarios; después, las presentaciones del
# planning, el entrenamiento y plan nutricional y las sesiones informativas
NO_APUNTAR = re.compile(r"\b(ingl|orto|psico|manana|tutor|seminario|presentacion planning|entrenamiento|nutricional|"
                        r"sesion informativa)")
REPASO_DIAS = [1, 3, 7, 15, 30, 60]    # repaso espaciado: tras estudiar, a 1 día; tras el repaso N, a REPASO_DIAS[N]
ESTADOS = ("pendiente", "estudiando", "estudiado")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS temas(
  n INTEGER PRIMARY KEY,
  titulo TEXT NOT NULL,
  estado TEXT NOT NULL DEFAULT 'pendiente',   -- pendiente (de estudio) | estudiando | estudiado
  repasos INTEGER NOT NULL DEFAULT 0,
  ultimo_repaso TEXT,                          -- AAAA-MM-DD
  fecha_repaso TEXT,                           -- próximo repaso previsto, AAAA-MM-DD
  pda INTEGER,                                 -- 0-100: cuánto cree el usuario que domina el tema
  pildoras TEXT NOT NULL DEFAULT '',
  notas TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS tareas(
  id INTEGER PRIMARY KEY,
  dia TEXT NOT NULL,
  hora TEXT NOT NULL DEFAULT '',
  texto TEXT NOT NULL,
  tema INTEGER,
  hecha INTEGER NOT NULL DEFAULT 0,
  creada REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS tareas_dia ON tareas(dia);
CREATE TABLE IF NOT EXISTS clases(            -- copia de lo leído del calendario: se reemplaza entera
  inicio TEXT NOT NULL,                        -- AAAA-MM-DDTHH:MM (hora local) o AAAA-MM-DD si es de día entero
  fin TEXT NOT NULL,
  titulo TEXT NOT NULL,
  lugar TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS clases_inicio ON clases(inicio);
CREATE TABLE IF NOT EXISTS preguntas(
  id INTEGER PRIMARY KEY,
  texto TEXT NOT NULL,
  respuesta TEXT NOT NULL DEFAULT '',
  bloques TEXT NOT NULL DEFAULT '[]',          -- JSON: [{dia, hora, texto, tema}] que la respuesta propone
  hecha REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ajustes(clave TEXT PRIMARY KEY, valor TEXT NOT NULL);
"""

_con = None


def _bd():
    global _con
    if _con is None:
        _con = sqlite3.connect(BD)
        _con.row_factory = sqlite3.Row
        _con.executescript(ESQUEMA)
        _con.commit()
    return _con


def ajuste(clave, por_defecto=""):
    f = _bd().execute("SELECT valor FROM ajustes WHERE clave=?", (clave,)).fetchone()
    return f["valor"] if f else por_defecto


def fijar_ajuste(clave, valor):
    _bd().execute("INSERT INTO ajustes VALUES(?,?) ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor",
                  (clave, str(valor)))
    _bd().commit()


# ---------- utilidades ----------
def _sin_tildes(s):
    return "".join(c for c in unicodedata.normalize("NFD", (s or "").lower()) if unicodedata.category(c) != "Mn")


def no_apuntar(titulo):
    """True si la clase no va al plan: inglés, ortografía, psicotécnicos, grupo de mañana, clases tutor, seminarios, presentaciones del planning, entrenamiento y sesiones informativas."""
    return bool(NO_APUNTAR.search(_sin_tildes(titulo)))


SEMANA = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
NUMEROS = {w: i for i, w in enumerate(
    "cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciseis diecisiete "
    "dieciocho diecinueve veinte veintiuno veintidos veintitres".split())}


def _dia(d="", hoy=None):
    """AAAA-MM-DD. Acepta vacío/hoy, ayer, mañana, pasado mañana, un día de la semana (el próximo, hoy incluido)
    y DD/MM. None si no lo entiende."""
    hoy = hoy or date.today()
    d = _sin_tildes(d).strip().removeprefix("el ").removeprefix("este ").removeprefix("para el ").strip()
    if d in ("", "hoy"):
        return hoy.isoformat()
    if d == "ayer":
        return (hoy - timedelta(days=1)).isoformat()
    if d == "manana":
        return (hoy + timedelta(days=1)).isoformat()
    if d in ("pasado manana", "pasado"):
        return (hoy + timedelta(days=2)).isoformat()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
        try:
            return date.fromisoformat(d).isoformat()
        except ValueError:
            return None
    for i, s in enumerate(SEMANA):
        if d.startswith(s) or d.endswith(s):
            return (hoy + timedelta(days=(i - hoy.weekday()) % 7)).isoformat()
    if m := re.fullmatch(r"(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?", d):
        a = int(m.group(3)) if m.group(3) else hoy.year
        a = a + 2000 if a < 100 else a
        try:
            f = date(a, int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
        if not m.group(3) and f < hoy - timedelta(days=60):  # «el 3/1» dicho en noviembre es el de enero que viene
            f = f.replace(year=a + 1)
        return f.isoformat()
    return None


def _hora(h):
    h = (h or "").strip().replace(".", ":").replace("h", ":")
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?:?", h)
    if not m or int(m.group(1)) > 23 or int(m.group(2) or 0) > 59:
        return ""
    return f"{int(m.group(1)):02d}:{int(m.group(2) or 0):02d}"


# ---------- temario ----------
def _pdfs_temario():
    """{n: Path} de los «Tema NN - Título.pdf» de la carpeta del temario («Tema 00» es la portada, no un tema)."""
    out = {}
    for f in sorted(TEMARIO.glob("Tema [0-9][0-9] - *.pdf")):
        if int(f.name[5:7]):
            out.setdefault(int(f.name[5:7]), f)
    return out


def _sembrar():
    """Da de alta los temas de la carpeta que aún no estén en la base (el seguimiento de los que hay no se toca)."""
    con = _bd()
    for n, f in _pdfs_temario().items():
        con.execute("INSERT OR IGNORE INTO temas(n, titulo) VALUES(?,?)", (n, f.stem.split(" - ", 1)[1]))
    con.commit()


def _en_curso(carpeta):
    """¿Está estudio_clase.py procesando este tema ahora? Él tiene cogido .cerrojo con flock mientras trabaja."""
    c = carpeta / ".cerrojo"
    if not c.exists():
        return False
    fd = os.open(c, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def procesado(n):
    """Lo que clase_a_apuntes ha hecho con el tema n: {pdf, fecha, clases, en_curso}."""
    carpeta = TRABAJO / f"tema{n:02d}"
    try:
        clases = len(json.loads((carpeta / "clases.json").read_text()))
    except (OSError, ValueError, TypeError):
        clases = 0
    pdf = next(iter(sorted(SALIDA.glob(f"Tema {n:02d} - * (Delta).pdf"))), None)
    return {"pdf": pdf, "fecha": date.fromtimestamp(pdf.stat().st_mtime).isoformat() if pdf else None,
            "clases": clases, "en_curso": _en_curso(carpeta)}


def _rel(p):
    return str(p.relative_to(TEMARIO))


def _url_pdf(p):
    from urllib.parse import quote
    return "/estudio/pdf?f=" + quote(_rel(p))


def temario(hoy=None):
    hoy = (hoy or date.today()).isoformat()
    _sembrar()
    pdfs = _pdfs_temario()
    out = []
    for t in _bd().execute("SELECT * FROM temas ORDER BY n"):
        n = t["n"]
        pr = procesado(n)
        versiones = []
        if n in pdfs:
            versiones.append({"etq": "Temario", "url": _url_pdf(pdfs[n])})
        if pr["pdf"]:
            versiones.append({"etq": "Delta", "url": _url_pdf(pr["pdf"])})
        for f in sorted(MIOS.glob(f"Tema {n:02d} - *.pdf")):
            m = re.search(r"\(([^)]*)\)\s*$", f.stem)
            versiones.append({"etq": m.group(1) if m else "Mío", "url": _url_pdf(f)})
        out.append(dict(t) | {
            "toca": bool(t["fecha_repaso"] and t["fecha_repaso"] <= hoy),
            "versiones": versiones,
            "procesado": {"fecha": pr["fecha"], "clases": pr["clases"], "en_curso": pr["en_curso"], "hecho": bool(pr["pdf"])},
        })
    return out


def buscar_tema(q):
    """Número de tema a partir de lo dicho: «4», «tema 4», «el cuatro», «constitucional». None si no o si hay duda."""
    s = _sin_tildes(str(q)).strip()
    if m := re.search(r"\d{1,2}", s):
        n = int(m.group())
    else:
        palabras = re.findall(r"[a-z]+", s)
        n = next((NUMEROS[w] for w in palabras if w in NUMEROS and w != "uno" or (w == "uno" and len(palabras) <= 2)), None)
    _sembrar()
    if n is not None:
        return n if _bd().execute("SELECT 1 FROM temas WHERE n=?", (n,)).fetchone() else None
    claves = [w[:7] for w in re.findall(r"[a-z]{4,}", s) if w not in ("tema", "temas")]
    if not claves:
        return None
    nota = []
    for t in _bd().execute("SELECT n, titulo FROM temas"):
        tit = _sin_tildes(t["titulo"])
        k = sum(w in tit for w in claves)
        if k:
            nota.append((k, t["n"]))
    nota.sort(reverse=True)
    if not nota or (len(nota) > 1 and nota[0][0] == nota[1][0]):
        return None
    return nota[0][1]


def actualizar_tema(n, accion="", pda=None, notas=None, pildoras=None, fecha_repaso=None, hoy=None):
    """accion: estudiado (lo acaba de estudiar) | repasado (un repaso más) | pendiente | estudiando | '' (solo campos)."""
    hoy = hoy or date.today()
    con = _bd()
    t = con.execute("SELECT * FROM temas WHERE n=?", (n,)).fetchone()
    if not t:
        raise ValueError(f"no hay tema {n}")
    cambios = {}
    if accion == "estudiado":
        cambios |= {"estado": "estudiado", "fecha_repaso": (hoy + timedelta(days=REPASO_DIAS[0])).isoformat()}
    elif accion == "repasado":
        r = t["repasos"] + 1
        cambios |= {"estado": "estudiado", "repasos": r, "ultimo_repaso": hoy.isoformat(),
                    "fecha_repaso": (hoy + timedelta(days=REPASO_DIAS[min(r, len(REPASO_DIAS) - 1)])).isoformat()}
    elif accion in ESTADOS:
        cambios["estado"] = accion
    elif accion:
        raise ValueError(f"acción desconocida «{accion}»")
    if pda is not None and pda != "":
        p = float(str(pda).replace("%", "").replace(",", "."))
        p = p * 100 if 0 < p <= 1 and "." in str(pda).replace(",", ".") else p   # 0,8 como en el Excel = 80 %
        if not 0 <= p <= 100:
            raise ValueError("el P.D.A. va de 0 a 100")
        cambios["pda"] = round(p)
    if notas is not None:
        cambios["notas"] = str(notas).strip()
    if pildoras is not None:
        cambios["pildoras"] = str(pildoras).strip()
    if fecha_repaso is not None:
        cambios["fecha_repaso"] = (_dia(fecha_repaso, hoy) if str(fecha_repaso).strip() else None)
        if str(fecha_repaso).strip() and not cambios["fecha_repaso"]:
            raise ValueError(f"no entiendo la fecha «{fecha_repaso}»")
    if cambios:
        con.execute(f"UPDATE temas SET {', '.join(k + '=?' for k in cambios)} WHERE n=?", (*cambios.values(), n))
        con.commit()
    return dict(con.execute("SELECT * FROM temas WHERE n=?", (n,)).fetchone())


# ---------- agenda ----------
def anadir_tarea(dia, texto, hora="", tema=None):
    texto = (texto or "").strip()
    if not texto:
        raise ValueError("falta el texto")
    c = _bd().execute("INSERT INTO tareas(dia, hora, texto, tema, creada) VALUES(?,?,?,?,?)",
                      (dia, _hora(hora), texto[:300], tema, time.time()))
    _bd().commit()
    return c.lastrowid


def tarea_hecha(i, hecha=True):
    _bd().execute("UPDATE tareas SET hecha=? WHERE id=?", (1 if hecha else 0, i))
    _bd().commit()


def borrar_tarea(i):
    _bd().execute("DELETE FROM tareas WHERE id=?", (i,))
    _bd().commit()


# ---------- clases (Google Calendar por iCal) ----------
def _url_ical():
    u = os.environ.get(ICAL_VAR, "").strip()
    if not u:
        try:
            for linea in (AQUI / ".env").read_text().splitlines():
                k, _, v = linea.removeprefix("export ").partition("=")
                if k.strip() == ICAL_VAR:
                    u = v.strip().strip("'\"")
        except OSError:
            pass
    return u if u.startswith("https://") else ""


def _desplegar_lineas(texto):
    lineas = []
    for l in texto.replace("\r\n", "\n").split("\n"):
        if l[:1] in (" ", "\t") and lineas:
            lineas[-1] += l[1:]
        elif l:
            lineas.append(l)
    return lineas


def _valor_ical(v):
    return v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _fecha_ical(params, v, local):
    """datetime consciente de zona, o date si es de día entero."""
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", v):
        return datetime.strptime(v[:8], "%Y%m%d").date()
    d = datetime.strptime(v[:15], "%Y%m%dT%H%M%S")
    if v.endswith("Z"):
        return d.replace(tzinfo=timezone.utc)
    try:
        return d.replace(tzinfo=ZoneInfo(params["TZID"])) if "TZID" in params else d.replace(tzinfo=local)
    except Exception:
        return d.replace(tzinfo=local)


def parsear_ical(texto, desde, hasta, local=None):
    """Las apariciones entre desde y hasta (date) de los eventos del .ics: [(inicio, fin, titulo, lugar)] con
    inicio/fin en hora local «AAAA-MM-DDTHH:MM», o «AAAA-MM-DD» si son de día entero. Despliega RRULE, quita EXDATE
    y aplica las excepciones (RECURRENCE-ID), que es como Google exporta una clase movida o cancelada."""
    from dateutil.rrule import rrulestr
    local = local or datetime.now().astimezone().tzinfo
    eventos, ev = [], None
    for l in _desplegar_lineas(texto):
        if l == "BEGIN:VEVENT":
            ev = {"EXDATE": []}
        elif l == "END:VEVENT" and ev is not None:
            eventos.append(ev)
            ev = None
        elif ev is not None and ":" in l:
            cab, v = l.split(":", 1)
            nombre, *ps = cab.split(";")
            params = dict(p.split("=", 1) for p in ps if "=" in p)
            if nombre == "EXDATE":
                ev["EXDATE"] += [_fecha_ical(params, x, local) for x in v.split(",")]
            elif nombre in ("DTSTART", "DTEND", "RECURRENCE-ID"):
                ev[nombre] = _fecha_ical(params, v, local)
            else:
                ev[nombre] = v

    def clave(x):
        return x.isoformat() if isinstance(x, datetime) and not x.tzinfo else (
            x.astimezone(timezone.utc).isoformat() if isinstance(x, datetime) else x.isoformat())

    movidas = {(e.get("UID"), clave(e["RECURRENCE-ID"])) for e in eventos if "RECURRENCE-ID" in e}
    a = datetime.combine(desde, datetime.min.time(), local)
    b = datetime.combine(hasta, datetime.max.time(), local)

    def texto_de(x):
        if isinstance(x, datetime):
            return x.astimezone(local).strftime("%Y-%m-%dT%H:%M")
        return x.isoformat()

    out = []
    for e in eventos:
        if "DTSTART" not in e or e.get("STATUS") == "CANCELLED":
            continue
        ini = e["DTSTART"]
        fin = e.get("DTEND") or (ini + timedelta(days=1) if not isinstance(ini, datetime) else ini + timedelta(hours=1))
        dur = fin - ini
        dia_entero = not isinstance(ini, datetime)
        if "RRULE" in e and "RECURRENCE-ID" not in e:
            regla = e["RRULE"]
            if dia_entero:   # dateutil quiere UNTIL sin zona si DTSTART no la tiene
                regla = re.sub(r"UNTIL=(\d{8})T?\d{0,6}Z?", r"UNTIL=\1", regla)
                base = datetime.combine(ini, datetime.min.time())
                apar = rrulestr(regla, dtstart=base).between(a.replace(tzinfo=None), b.replace(tzinfo=None), inc=True)
                apar = [x.date() for x in apar]
            else:
                regla = re.sub(r"UNTIL=(\d{8})(?!T)", r"UNTIL=\1T235959Z", regla)
                apar = rrulestr(regla, dtstart=ini).between(a, b, inc=True)
            fuera = {clave(x) for x in e["EXDATE"]}
            apar = [x for x in apar if clave(x) not in fuera and (e.get("UID"), clave(x)) not in movidas]
        else:
            apar = [ini]
        for x in apar:
            xa = datetime.combine(x, datetime.min.time(), local) if dia_entero else x
            if xa > b or xa + (dur if not dia_entero else timedelta(0)) < a:
                continue
            fin_x = x + dur
            if dia_entero:
                fin_x = fin_x - timedelta(days=1)   # DTEND de día entero es exclusivo
            out.append((texto_de(x), texto_de(fin_x), _valor_ical(e.get("SUMMARY", "(sin título)")).strip(),
                        _valor_ical(e.get("LOCATION", "")).strip()))
    out.sort()
    return out


async def sincronizar():
    """Lee el calendario y reemplaza la copia local. Devuelve un texto para decir (sin la URL, que es secreta)."""
    import aiohttp
    url = _url_ical()
    if not url:
        return (f"No tengo conectado el calendario de la academia: falta {ICAL_VAR} en el .env "
                "(la «Dirección secreta en formato iCal» de Google Calendar).")
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as s:
            async with s.get(url) as r:
                if r.status != 200:
                    raise ValueError(f"Google respondió {r.status}")
                texto = await r.text()
        if "BEGIN:VCALENDAR" not in texto:
            raise ValueError("lo descargado no es un calendario iCal")
        hoy = date.today()
        filas = [f for f in parsear_ical(texto, hoy - timedelta(days=ICAL_ATRAS), hoy + timedelta(days=ICAL_DELANTE))
                 if not no_apuntar(f[2])]
    except Exception as e:
        fijar_ajuste("cal_error", f"{time.strftime('%d/%m %H:%M')}: {e}")
        return f"No he podido leer el calendario de la academia: {e}."
    con = _bd()
    with con:
        con.execute("DELETE FROM clases")
        con.executemany("INSERT INTO clases VALUES(?,?,?,?)", filas)
    fijar_ajuste("cal_sync", str(time.time()))
    fijar_ajuste("cal_error", "")
    _refrescar()
    return f"Calendario de la academia leído: {len(filas)} clases o eventos guardados."


async def vigilar():
    """Relee el calendario cada media hora, solo si el usuario ha puesto la URL."""
    while True:
        try:
            if _url_ical() and time.time() - float(ajuste("cal_sync", "0") or 0) > ICAL_CADA:
                await sincronizar()
        except Exception as e:
            print(f"estudio_plan: {e}")
        await asyncio.sleep(120)


# ---------- vistas ----------
def datos_dia(d, hoy=None):
    hoy = (hoy or date.today()).isoformat()
    con = _bd()
    clases = [dict(c) for c in con.execute(
        "SELECT * FROM clases WHERE substr(inicio,1,10) <= ? AND substr(fin,1,10) >= ? ORDER BY inicio", (d, d))]
    tareas = [dict(t) for t in con.execute("SELECT * FROM tareas WHERE dia=? ORDER BY hora='' , hora, id", (d,))]
    # el día de hoy arrastra los repasos atrasados; otro día, solo los que caen ese día
    cmp = "<=" if d == hoy else "="
    repasos = [dict(t) for t in con.execute(
        f"SELECT n, titulo, repasos, fecha_repaso, pda FROM temas WHERE fecha_repaso {cmp} ? ORDER BY fecha_repaso, n",
        (d,))]
    atrasadas = []
    if d == hoy:
        atrasadas = [dict(t) for t in con.execute(
            "SELECT * FROM tareas WHERE dia < ? AND hecha=0 AND dia >= ? ORDER BY dia, hora",
            (d, (date.fromisoformat(d) - timedelta(days=14)).isoformat()))]
    return {"dia": d, "clases": clases, "tareas": tareas, "repasos": repasos, "atrasadas": atrasadas}


def datos_mes(a, m):
    ini = date(a, m, 1)
    fin = (ini + timedelta(days=32)).replace(day=1)
    dias = {}

    def de(d):
        return dias.setdefault(d, {"clases": [], "tareas": 0, "hechas": 0, "repasos": []})
    con = _bd()
    for c in con.execute("SELECT inicio, titulo FROM clases WHERE inicio >= ? AND inicio < ? ORDER BY inicio",
                         (ini.isoformat(), fin.isoformat())):
        de(c["inicio"][:10])["clases"].append({"h": c["inicio"][11:16], "t": c["titulo"]})
    for t in con.execute("SELECT dia, hecha FROM tareas WHERE dia >= ? AND dia < ?", (ini.isoformat(), fin.isoformat())):
        x = de(t["dia"])
        x["tareas"] += 1
        x["hechas"] += t["hecha"]
    for t in con.execute("SELECT n, fecha_repaso FROM temas WHERE fecha_repaso >= ? AND fecha_repaso < ?",
                         (ini.isoformat(), fin.isoformat())):
        de(t["fecha_repaso"])["repasos"].append(t["n"])
    return {"mes": f"{a:04d}-{m:02d}", "dias": dias}


def datos(d=None, mes=None):
    hoy = date.today()
    d = d or hoy.isoformat()
    a, m = (int(mes[:4]), int(mes[5:7])) if mes and re.fullmatch(r"\d{4}-\d{2}", mes) else (int(d[:4]), int(d[5:7]))
    sync = float(ajuste("cal_sync", "0") or 0)
    return {"hoy": hoy.isoformat(), "dia": datos_dia(d), "mes": datos_mes(a, m), "temario": temario(),
            "preguntas": [dict(p) | {"bloques": json.loads(p["bloques"])} for p in _bd().execute(
                "SELECT * FROM preguntas ORDER BY id DESC LIMIT 20")],
            "calendario": {"conectado": bool(_url_ical()), "leido": time.strftime("%d/%m %H:%M", time.localtime(sync)) if sync else "",
                           "error": ajuste("cal_error")}}


def resumen_dia(d):
    x = datos_dia(d)
    partes = []
    if x["clases"]:
        partes.append("Clases: " + "; ".join(
            (c["inicio"][11:16] + " " if len(c["inicio"]) > 10 else "") + c["titulo"] for c in x["clases"]))
    if x["repasos"]:
        partes.append("Repasos que tocan: " + "; ".join(
            f"tema {t['n']} ({t['titulo']}, repaso {t['repasos'] + 1}"
            + (f", atrasado desde el {t['fecha_repaso']}" if t["fecha_repaso"] < d else "") + ")" for t in x["repasos"]))
    pend = [t for t in x["tareas"] if not t["hecha"]]
    if pend:
        partes.append("Apuntado: " + "; ".join((t["hora"] + " " if t["hora"] else "") + t["texto"] for t in pend))
    hechas = len(x["tareas"]) - len(pend)
    if hechas:
        partes.append(f"{hechas} cosa(s) ya hecha(s)")
    if x["atrasadas"]:
        partes.append("Sin hacer de días anteriores: " + "; ".join(f"{t['dia']}: {t['texto']}" for t in x["atrasadas"]))
    if not _url_ical():
        partes.append(f"(el calendario de la academia aún no está conectado: falta {ICAL_VAR} en el .env)")
    return f"Estudio del {d}: " + (". ".join(partes) if partes else "nada apuntado ni clases ni repasos") + "."


# ---------- preguntas (Gemini) ----------
def _contexto(hoy):
    lineas = [f"Hoy es {SEMANA[hoy.weekday()]} {hoy.isoformat()}.", "TEMARIO (n · título · estado · repasos · "
              "próximo repaso · P.D.A. dominio autoevaluado · procesado por clase_a_apuntes):"]
    for t in temario(hoy):
        p = t["procesado"]
        lineas.append(f"  {t['n']} · {t['titulo']} · {t['estado']} · {t['repasos']} · {t['fecha_repaso'] or '-'} · "
                      f"{str(t['pda']) + ' %' if t['pda'] is not None else '-'} · "
                      f"{'sí (' + str(p['clases']) + ' clases)' if p['hecho'] else 'no'}"
                      + (f" · notas: {t['notas']}" if t["notas"] else ""))
    lineas.append("PRÓXIMOS 14 DÍAS (clases de la academia, cosas apuntadas):")
    for i in range(14):
        d = (hoy + timedelta(days=i)).isoformat()
        x = datos_dia(d, hoy)
        cosas = [f"clase {c['inicio'][11:16]} {c['titulo']}" for c in x["clases"]]
        cosas += [f"{'[hecho] ' if t['hecha'] else ''}{t['hora']} {t['texto']}".strip() for t in x["tareas"]]
        cosas += [f"toca repasar tema {t['n']}" for t in x["repasos"]]
        if cosas:
            lineas.append(f"  {SEMANA[date.fromisoformat(d).weekday()]} {d}: " + "; ".join(cosas))
    return "\n".join(lineas)


async def preguntar(texto, hoy=None):
    texto = (texto or "").strip()[:2000]
    if not texto:
        raise ValueError("falta la pregunta")
    hoy = hoy or date.today()
    import deltaos
    from google.genai import types
    prompt = (
        "Eres el organizador de estudio de un opositor a Guardia Civil (academia ProCivil). Contesta en español de "
        "España, breve y práctico, con un plan concreto si lo pide. Usa su estado real:\n\n" + _contexto(hoy) +
        "\n\nPREGUNTA: " + texto + "\n\nDevuelve JSON {\"respuesta\": texto (puedes usar saltos de línea y guiones), "
        "\"bloques\": [{\"dia\": \"AAAA-MM-DD\", \"hora\": \"HH:MM o vacío\", \"texto\": \"qué hacer\", \"tema\": número o "
        "null}]}. En bloques pon solo lo que propones meter en su agenda (máximo 14, desde hoy); si no aplica, [].")
    r = await asyncio.wait_for(deltaos._gem().generate_content(
        model=deltaos.MODELO, contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json")), deltaos.LLAMADA_MAX)
    j = json.loads(r.text)
    bloques = []
    for b in j.get("bloques") or []:
        d = _dia(str(b.get("dia", "")), hoy) if b.get("dia") else None
        if d and str(b.get("texto", "")).strip():
            t = b.get("tema")
            bloques.append({"dia": d, "hora": _hora(str(b.get("hora") or "")), "texto": str(b["texto"]).strip()[:300],
                            "tema": int(t) if isinstance(t, (int, float)) or str(t).isdigit() else None})
    c = _bd().execute("INSERT INTO preguntas(texto, respuesta, bloques, hecha) VALUES(?,?,?,?)",
                      (texto, str(j.get("respuesta", "")).strip(), json.dumps(bloques[:14], ensure_ascii=False), time.time()))
    _bd().commit()
    return c.lastrowid


# ---------- página y API del panel ----------
def _origen_ok(request):
    import panel
    return request.headers.get("Origin") in panel.ORIGENES


async def _pagina(request):
    return web.FileResponse(PAGINA, headers={"Cache-Control": "no-cache"})


async def _api_datos(request):
    d = _dia(request.query.get("d", "")) or date.today().isoformat()
    return web.json_response(datos(d, request.query.get("m")))


async def _pdf(request):
    """Solo PDF de dentro de la carpeta del temario (resuelto, para que ni «..» ni un enlace saquen de ahí)."""
    try:
        p = (TEMARIO / request.query.get("f", "")).resolve(strict=True)
        p.relative_to(TEMARIO.resolve())
    except (OSError, ValueError):
        raise web.HTTPNotFound()
    if p.suffix.lower() != ".pdf" or not p.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(p, headers={"Content-Type": "application/pdf", "Cache-Control": "no-cache",
                                        "Content-Disposition": "inline"})


async def _api_cambiar(request):
    """Todo lo que la página cambia: tareas, temas, sincronizar y preguntas. Devuelve los datos ya cambiados."""
    if not _origen_ok(request):
        raise web.HTTPForbidden()
    try:
        d = await request.json()
        q = d.get("que")
        if q == "tarea_nueva":
            dia = _dia(str(d.get("dia", ""))) or date.today().isoformat()
            anadir_tarea(dia, d.get("texto"), d.get("hora", ""), d.get("tema"))
        elif q == "tarea_hecha":
            tarea_hecha(int(d["id"]), bool(d.get("hecha", True)))
        elif q == "tarea_borrar":
            borrar_tarea(int(d["id"]))
        elif q == "tema":
            actualizar_tema(int(d["n"]), d.get("accion", ""), d.get("pda"), d.get("notas"), d.get("pildoras"),
                            d.get("fecha_repaso"))
        elif q == "sincronizar":
            await sincronizar()
        elif q == "preguntar":
            await preguntar(d.get("texto"))
        elif q == "pregunta_borrar":
            _bd().execute("DELETE FROM preguntas WHERE id=?", (int(d["id"]),))
            _bd().commit()
        elif q == "bloques":   # meter en la agenda lo que propuso una respuesta
            p = _bd().execute("SELECT bloques FROM preguntas WHERE id=?", (int(d["id"]),)).fetchone()
            for b in json.loads(p["bloques"]) if p else []:
                anadir_tarea(b["dia"], b["texto"], b.get("hora", ""), b.get("tema"))
        else:
            raise ValueError(f"no sé qué es «{q}»")
    except (KeyError, TypeError, ValueError) as e:
        raise web.HTTPBadRequest(text=str(e))
    except Exception as e:   # Gemini sin cuota, red caída…: que la página lo diga
        return web.json_response({"error": f"{type(e).__name__}: {e}"}, status=502)
    dia = _dia(str(d.get("ver", ""))) or date.today().isoformat()
    return web.json_response(datos(dia, d.get("mes")))


def _refrescar():
    try:
        import panel
        v = panel.S.get("visor") or {}
        if str(v.get("url", "")).startswith("/estudio"):
            panel.S["visor"] = dict(v, id=time.time())
    except Exception:
        pass


# ---------- herramientas de voz ----------
async def estudio_ver(vista="hoy", dia=""):
    import panel
    vista = _sin_tildes(vista).strip() or "hoy"
    vista = next((v for v in ("hoy", "calendario", "temario", "preguntas") if v in vista), "hoy")
    d = _dia(dia) or date.today().isoformat()
    panel.S["visor"] = {"url": f"/estudio?v={vista}&d={d}", "titulo": "ESTUDIO · GUARDIA CIVIL", "id": time.time()}
    return f"Plan de estudio en el panel ({vista}). " + resumen_dia(d)


async def estudio_resumen(dia=""):
    d = _dia(dia)
    if not d:
        return f"No entiendo el día «{dia}»: dímelo como hoy, mañana, el viernes o DD/MM."
    return resumen_dia(d)


async def estudio_apuntar(texto="", dia="", hora="", tema="", accion="anadir"):
    a = _sin_tildes(accion).strip() or "anadir"
    d = _dia(dia)
    if not d:
        return f"No entiendo el día «{dia}»: dímelo como hoy, mañana, el viernes o DD/MM."
    if a in ("hecha", "hecho", "borrar", "quitar"):
        q = _sin_tildes(texto)
        filas = [t for t in _bd().execute("SELECT * FROM tareas WHERE dia=?", (d,)) if q and q in _sin_tildes(t["texto"])]
        if len(filas) != 1:
            hay = "; ".join(t["texto"] for t in _bd().execute("SELECT texto FROM tareas WHERE dia=?", (d,)))
            return f"No sé cuál es «{texto}» del {d}. Lo apuntado ese día: {hay or 'nada'}."
        (borrar_tarea if a in ("borrar", "quitar") else tarea_hecha)(filas[0]["id"])
        _refrescar()
        return f"Hecho: «{filas[0]['texto']}» del {d} {'borrado' if a in ('borrar', 'quitar') else 'marcado como hecho'}."
    n = buscar_tema(tema) if tema else None
    try:
        anadir_tarea(d, texto, hora, n)
    except ValueError as e:
        return f"No he podido: {e}."
    _refrescar()
    return f"Apuntado para el {d}{' a las ' + _hora(hora) if _hora(hora) else ''}: {texto}."


async def estudio_tema(tema="", accion="", pda="", notas="", pildoras="", fecha_repaso=""):
    n = buscar_tema(tema)
    if n is None:
        return f"No sé qué tema es «{tema}»: dime su número (1 a 23) o una palabra de su título."
    a = _sin_tildes(accion).strip()
    a = {"repaso": "repasado", "repasar": "repasado", "estudiar": "estudiado", "acabado": "estudiado",
         "empezado": "estudiando", "ninguna": ""}.get(a, a)
    try:
        t = actualizar_tema(n, a, pda or None, notas or None, pildoras or None, fecha_repaso or None)
    except ValueError as e:
        return f"No he podido: {e}."
    _refrescar()
    return (f"Tema {n} ({t['titulo']}): {t['estado']}, {t['repasos']} repasos"
            + (f", próximo repaso el {t['fecha_repaso']}" if t["fecha_repaso"] else "")
            + (f", P.D.A. {t['pda']} %" if t["pda"] is not None else "") + ".")


async def estudio_calendario():
    return await sincronizar()


def registrar():
    import acciones
    import panel
    panel.RUTAS.append(("/estudio", _pagina))
    panel.RUTAS.append(("/estudio/api/datos", _api_datos))
    panel.RUTAS.append(("/estudio/pdf", _pdf))
    panel.RUTAS_POST.append(("/estudio/api/cambiar", _api_cambiar))
    dia = acciones._s("hoy | mañana | el viernes | DD/MM | AAAA-MM-DD; vacío = hoy")
    acciones.registrar([
        acciones._fn("estudio_ver",
                     "Enseña en el panel el plan de estudio de la oposición a Guardia Civil: lo que toca hoy (clases de "
                     "la academia, repasos y lo apuntado), el calendario del mes, el temario con su seguimiento y sus PDF "
                     "(y cuáles están pasados a apuntes con clase_a_apuntes), o las preguntas de organización. Úsalo con "
                     "«enséñame el plan de estudio», «abre el temario», «ponme el calendario de estudio».",
                     {"vista": acciones._s("hoy | calendario | temario | preguntas"), "dia": dia}, req=[]),
        acciones._fn("estudio_resumen",
                     "Dice de palabra qué toca estudiar un día: clases de la academia, temas que toca repasar y lo que el "
                     "usuario se apuntó. Úsalo con «¿qué me toca hoy?», «¿qué tengo mañana de estudio?». Para preguntas "
                     "de cómo organizarse, llama a esto y razona con lo que devuelve.",
                     {"dia": dia}, req=[]),
        acciones._fn("estudio_apuntar",
                     "Apunta en la agenda de estudio una cosa para un día, o la marca como hecha o la borra. Úsalo con "
                     "«apunta para el viernes repasar el tema 4», «mañana a las 10 test de penal», «ya he hecho lo del "
                     "test de hoy», «borra lo del jueves».",
                     {"texto": acciones._s("qué hacer (o, para hecha/borrar, unas palabras de lo apuntado)"), "dia": dia,
                      "hora": acciones._s("HH:MM, opcional"), "tema": acciones._s("número de tema si va de uno, opcional"),
                      "accion": acciones._s("anadir | hecha | borrar; vacío = anadir")}, req=["texto"]),
        acciones._fn("estudio_tema",
                     "Actualiza el seguimiento de un tema del temario: que lo ha estudiado o repasado (programa el "
                     "siguiente repaso solo), su P.D.A. (cuánto cree que lo domina, en %), píldoras/test, notas o la "
                     "fecha del próximo repaso. Úsalo con «he repasado el tema 4, lo domino un 80 %», «he terminado de "
                     "estudiar el 7», «apunta en el tema 2 que me lío con los plazos».",
                     {"tema": acciones._s("número (1-23) o palabra del título"),
                      "accion": acciones._s("estudiado | repasado | estudiando | pendiente; vacío = solo cambiar campos"),
                      "pda": acciones._s("dominio autoevaluado, 0-100"), "notas": acciones._s("notas del tema (sustituye)"),
                      "pildoras": acciones._s("píldoras / test (sustituye)"),
                      "fecha_repaso": acciones._s("fecha del próximo repaso, si la quiere fijar a mano")}, req=["tema"]),
        acciones._fn("estudio_calendario",
                     "Vuelve a leer ahora el horario de la academia de su Google Calendar (se lee solo cada media hora). "
                     "Úsalo con «actualiza el horario de la academia», «¿está conectado el calendario?».", {}, req=[]),
    ], (estudio_ver, estudio_resumen, estudio_apuntar, estudio_tema, estudio_calendario))


registrar()
