#!/usr/bin/env python3
"""Analista diario de anuncios (caja de la impresora).

Lee los anuncios que ya reúne el bot de Wallapop (chollos_detectados.json + deals.db),
los pasa por Gemini en dos pasadas (texto y luego fotos) y manda a Telegram los que
merecen la pena. Los veredictos los calcula el código, no el modelo.

Solo usa la biblioteca estándar y, para buscar comparables, el WallapopScraper del bot
(se importa, no se modifica). Se ejecuta con el python del venv del scraper.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import html
import json
import os
import re
import sqlite3
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

AQUI = Path(__file__).resolve().parent
BOT = Path(os.environ.get("ANALISTA_BOT_DIR", "/home/Jose/wallapop-scraper"))
MOONRAKER = "http://127.0.0.1:7125/printer/objects/query?print_stats"
CASA = (36.4189, -6.1494)  # Chiclana

# --- Qué analizar ---------------------------------------------------------------------
REPARACION = {
    "rep_portatiles", "rep_arranque", "rep_torres", "rep_monitores",
    "rep_moviles_carga", "rep_impresoras3d", "rep_jbl", "rep_auriculares", "rep_objetivos",
}
INFRAVALORADO = {
    "flip_relojes", "flip_drones", "flip_electro", "flip_herramienta", "flip_audio",
    "antiguedades_vintage", "vintage_joyas", "lotes_antiguedades_vaciado", "informatica_retro",
    "impresora_3d", "core_xy", "impresoras_multicolor", "tablets_ipad_galaxy",
    "foco_bambu_a1", "foco_ad5x", "foco_kobra_x", "foco_kobra_3", "foco_macbook", "foco_imac", "foco_ultrawide",
}
FILTROS_TEXTO: dict[str, str] = {}  # categoría -> regex que debe aparecer en título+descripción

# Bot enfocado: Macs que el dueño usaría aunque la pantalla esté rota (trabaja sin pantalla); ultrawide solo si funciona.
NOTA_FOCO = """
Caso especial: los MacBook e iMac de esta lista se compran para trabajar con monitor externo, así que una pantalla
rota o con líneas NO es motivo para descartar (sí lo son iCloud/bloqueo, placa base muerta o líquido). Lee el anuncio
entero y anota en «fallo» cualquier avería o rotura; en coste_reparacion pon la reparación habitual y en
precio_reventa el valor realista TAL CUAL se vende (con su avería si no se arregla). Los monitores ultrawide
solo valen si funcionan: con avería, pasa=false / merece_la_pena=false."""


# --- Umbrales del veredicto (se calculan en código) -----------------------------------
DIGNO_NETO, DIGNO_PCT, MIRAR_NETO, TOPE_INVERSION = 25.0, 0.30, 15.0, 300.0

MAX_FASE1_POR_LLAMADA = 20
MAX_FOTOS = 4
RE_AVERIA = re.compile(r"aver|rot[oa]\b|no (funciona|enciende|arranca)|despiece|piezas|repara", re.I)


def veredicto(precio: float, reventa: float, coste_rep: float, confianza: str) -> tuple[str, float]:
    """Devuelve (digno|mirar|descartar, beneficio neto estimado)."""
    inversion = precio + coste_rep
    neto = reventa - inversion
    if reventa <= 0 or precio <= 0:
        return "descartar", neto
    pct = neto / precio
    if neto >= DIGNO_NETO and pct >= DIGNO_PCT and inversion <= TOPE_INVERSION:
        return ("digno" if confianza != "baja" else "mirar"), neto
    if neto >= MIRAR_NETO and inversion <= TOPE_INVERSION:
        return "mirar", neto
    return "descartar", neto


def leer_env(ruta: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for linea in ruta.read_text().splitlines():
            linea = linea.strip().removeprefix("export ").strip()
            if "=" in linea and not linea.startswith("#"):
                k, v = linea.split("=", 1)
                out[k.strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    return out


ENV = {**leer_env(BOT / ".env"), **leer_env(AQUI / ".env"), **os.environ}
MODELO = ENV.get("ANALISTA_MODEL", "gemini-3.7-flash")
USO = {"in": 0, "out": 0, "llamadas": 0}


# --- Gemini por REST ------------------------------------------------------------------
def gemini(partes: list[dict], sistema: str, esquema: dict) -> dict | list:
    clave = ENV.get("GEMINI_API_KEY")
    if not clave:
        sys.exit("Falta GEMINI_API_KEY en el .env del analista")
    cuerpo = {
        "systemInstruction": {"parts": [{"text": sistema}]},
        "contents": [{"role": "user", "parts": partes}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": esquema,
            "temperature": 0.3,
        },
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODELO}:generateContent"
    datos = json.dumps(cuerpo).encode()
    for intento in range(5):
        req = urllib.request.Request(
            url, datos, {"Content-Type": "application/json", "x-goog-api-key": clave}
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                resp = json.load(r)
            uso = resp.get("usageMetadata", {})
            USO["in"] += uso.get("promptTokenCount", 0)
            USO["out"] += uso.get("candidatesTokenCount", 0) + uso.get("thoughtsTokenCount", 0)
            USO["llamadas"] += 1
            return json.loads(resp["candidates"][0]["content"]["parts"][0]["text"])
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 503) and intento < 4:
                time.sleep(5 * 2 ** intento)
                continue
            raise RuntimeError(f"Gemini HTTP {e.code}: {e.read()[:300]!r}") from None
        except (OSError, KeyError, IndexError, json.JSONDecodeError) as e:  # incluye timeouts de red
            if intento < 4:
                time.sleep(3)
                continue
            raise RuntimeError(f"Respuesta de Gemini ilegible: {e}") from None
    raise RuntimeError("Gemini no respondió")


# --- Candidatos -----------------------------------------------------------------------
def candidatos(horas: int, cats: set[str] | None) -> list[dict]:
    items = json.loads((BOT / "chollos_detectados.json").read_text())
    desde = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=horas)).isoformat()
    con = sqlite3.connect(BOT / "deals.db")
    vistos = dict(con.execute("SELECT item_id, first_seen_at FROM seen_deals WHERE first_seen_at >= ?", (desde,)))
    con.close()
    out = []
    for it in items:
        cid = it.get("category_id")
        if (cats and cid not in cats) or it["id"] not in vistos or it.get("reserved"):
            continue
        filtro = FILTROS_TEXTO.get(cid)
        if filtro and not re.search(filtro, f"{it.get('title','')} {it.get('description','')}", re.I):
            continue
        it["tipo"] = "reparar" if cid in REPARACION else "infravalorado"
        out.append(it)
    return out


def bot_de(cid: str) -> str:
    """'' = bot principal, 'WILLY' = bot de Willy (según el campo telegram de watches.json)."""
    global _BOTS
    if _BOTS is None:
        try:
            w = json.loads((BOT / "watches.json").read_text())["categories"]
            _BOTS = {c["id"]: (c.get("telegram") or "").upper() for c in w}
        except Exception:
            _BOTS = {}
    return _BOTS.get(cid, "")


_BOTS: dict[str, str] | None = None


def ultimos(n: int) -> list[dict]:
    """Los n últimos anuncios vistos de cada bot (seen_deals); con descripción/fotos si siguen en el json."""
    actuales = {i["id"]: i for i in json.loads((BOT / "chollos_detectados.json").read_text())}
    con = sqlite3.connect(BOT / "deals.db")
    filas = con.execute("SELECT item_id, category_id, title, price, url FROM seen_deals "
                        "ORDER BY first_seen_at DESC").fetchall()
    con.close()
    cuenta: dict[str, int] = {}
    out = []
    for iid, cid, titulo, precio, url in filas:
        b = bot_de(cid)
        if cuenta.get(b, 0) >= n:
            continue
        cuenta[b] = cuenta.get(b, 0) + 1
        it = actuales.get(iid) or {"id": iid, "category_id": cid, "category_name": cid,
                                   "title": titulo, "price": precio, "url": url}
        it["tipo"] = "reparar" if cid in REPARACION else "infravalorado"
        out.append(it)
    return out


# --- Precio medio incremental por tipo de anuncio (Welford) ---------------------------------
def media_de(db: sqlite3.Connection, clave: str) -> tuple[float, int] | None:
    r = db.execute("SELECT n, media FROM precios WHERE clave=?", (clave,)).fetchone()
    return (r[1], r[0]) if r else None


def aprender(db: sqlite3.Connection, clave: str, precio: float) -> None:
    """Añade un precio a la media/varianza acumuladas de esa clave (una pasada, sin guardar la lista)."""
    if precio <= 0:
        return
    r = db.execute("SELECT n, media, m2 FROM precios WHERE clave=?", (clave,)).fetchone()
    n, media, m2 = r if r else (0, 0.0, 0.0)
    n += 1
    d = precio - media
    media += d / n
    m2 += d * (precio - media)
    db.execute("INSERT OR REPLACE INTO precios VALUES(?,?,?,?)", (clave, n, media, m2))


def puntuar(precio: float, reventa: float, coste_rep: float, confianza: str,
            merece: bool = True, media: float | None = None) -> int:
    """0 = no comprar bajo ningún concepto · 100 = no lo dejes pasar. Se calcula en código."""
    if precio <= 0 or reventa <= 0:
        return 0
    inversion = precio + coste_rep
    neto = reventa - inversion
    if neto <= 0:
        return 0
    p = (min(neto / precio, 1.0) * 45 + min(neto / 100.0, 1.0) * 25
         + {"alta": 15, "media": 8}.get(confianza, 0)
         + (min(max((media - precio) / media, 0.0) / 0.4, 1.0) * 15 if media and media > 0 else 7))
    if not merece:
        p = min(p, 25)
    if inversion > TOPE_INVERSION:
        p = min(p, 40)
    return int(round(min(p, 100)))


def texto_anuncio(i: int, it: dict) -> str:
    km = it.get("km_casa")
    ref = it.get("market_ref_price") or 0
    med = f" | precio medio visto en esta categoría: {it['_media']:.0f} €" if it.get("_media") else ""
    return (
        f"[{i}] {it.get('title','')} | {it.get('price')} € | {it.get('city','?')}"
        f"{f' ({km:.0f} km)' if km is not None else ''} | categoría: {it.get('category_name')}"
        f"{f' | ref. mercado: {ref:.0f} €' if ref else ''}"
        f"{med}\n"
        f"    {(it.get('description') or '').strip()[:1200]}"
    )


# --- Fase 1: texto ---------------------------------------------------------------------
SIS1 = """Eres el filtro previo de un revendedor español de segunda mano que sabe de electrónica y tiene soldador.
Recibes anuncios de Wallapop. Marca pasa=true si hay una oportunidad POSIBLE: (a) está roto/averiado pero la
avería parece barata de arreglar (cable, conector, condensador, pocos tornillos, soldadura, limpieza, software),
o (b) el vendedor parece no conocer el valor de lo que vende (precio muy por debajo de lo normal, producto
antiguo/valioso descrito sin detalle), aunque funcione. Sé permisivo: ante la duda, pasa=true.
Descarta (pasa=false): estafas, piezas sueltas o cajas vacías, averías caras o imposibles (pantalla rota de TV
grande, placa base quemada sin esquema, bloqueos por iCloud/cuenta), precios absurdos, o nada que ganar.
Responde para cada anuncio con su número n, pasa y un motivo de pocas palabras.""" + NOTA_FOCO
ESQ1 = {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "n": {"type": "INTEGER"}, "pasa": {"type": "BOOLEAN"}, "motivo": {"type": "STRING"}},
    "required": ["n", "pasa", "motivo"]}}


def fase1(lote: list[dict]) -> dict[int, dict]:
    txt = "\n\n".join(texto_anuncio(i, it) for i, it in enumerate(lote))
    res = gemini([{"text": txt}], SIS1, ESQ1)
    return {r["n"]: r for r in res if isinstance(r.get("n"), int)}


# --- Fase 2: fotos ----------------------------------------------------------------------
SIS2 = """Eres un técnico y revendedor español de segunda mano (taller con soldador, sabe de electrónica) que
evalúa un anuncio de Wallapop con sus fotos para decidir si merece la pena comprarlo, arreglarlo si hace falta y
revenderlo en Wallapop en Cádiz. Sé realista y prudente: no inventes; si no se ve o no se sabe, dilo y baja la
confianza. Comprueba si las fotos casan con la descripción (estado real, daños, piezas que faltan, modelo exacto).
- coste_reparacion: euros de piezas/herramienta, 0 si no hay que reparar. Si la avería no es arreglable con soldador
  y herramientas básicas, o no se sabe cuál es, pon reparable=false.
- precio_reventa: lo que se pediría de forma realista por el aparato ya listo (arreglado o tal cual) y se vendería
  en un mes en Wallapop, en euros. 0 si no lo sabes.
- confianza: alta solo si el modelo y el fallo están claros; baja si hay dudas serias.
- busqueda_comparables: 2-5 palabras (marca + modelo) para buscar el mismo producto en Wallapop.
- merece_la_pena: false si tú NO lo comprarías con estos datos (avería fuera de alcance, sin margen real, dudas
  serias); que_hacer debe ser coherente con esto: si es false, di en una frase por qué no.
- que_hacer: pasos concretos y breves (qué revisar/arreglar). preguntas_vendedor: 1-3 preguntas clave.""" + NOTA_FOCO
ESQ2 = {"type": "OBJECT", "properties": {
    "modelo": {"type": "STRING"}, "busqueda_comparables": {"type": "STRING"},
    "estado_real": {"type": "STRING"}, "fotos_coinciden": {"type": "BOOLEAN"},
    "fallo": {"type": "STRING"}, "reparable": {"type": "BOOLEAN"},
    "coste_reparacion": {"type": "NUMBER"}, "precio_reventa": {"type": "NUMBER"},
    "confianza": {"type": "STRING", "enum": ["alta", "media", "baja"]},
    "que_hacer": {"type": "STRING"}, "preguntas_vendedor": {"type": "STRING"},
    "riesgos": {"type": "STRING"}, "merece_la_pena": {"type": "BOOLEAN"}},
    "required": ["merece_la_pena", "modelo", "busqueda_comparables", "estado_real", "fotos_coinciden", "fallo", "reparable",
                 "coste_reparacion", "precio_reventa", "confianza", "que_hacer", "preguntas_vendedor", "riesgos"]}


def foto(url: str) -> dict | None:
    chica = re.sub(r"pictureSize=W\d+", "pictureSize=W640", url)
    try:
        with urllib.request.urlopen(urllib.request.Request(chica, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as r:
            return {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(r.read()).decode()}}
    except Exception:
        return None


def fase2(it: dict) -> dict:
    partes: list[dict] = [{"text": texto_anuncio(0, it)}]
    partes += [f for f in (foto(u) for u in (it.get("images") or [])[:MAX_FOTOS]) if f]
    return gemini(partes, SIS2, ESQ2)


def mediana_comparables(consulta: str, precio_ref: float) -> tuple[float, int] | None:
    """Mediana de precios de anuncios parecidos en Wallapop (usa el WallapopScraper del bot)."""
    try:
        sys.path.insert(0, str(BOT))
        from scraper import WallapopScraper  # type: ignore
        res = WallapopScraper(delay_seconds=0.5).search(
            consulta, max_items=40, latitude=CASA[0], longitude=CASA[1])
    except Exception:
        return None
    precios = [r["price"] for r in res
               if r.get("price") and not r.get("reserved") and not RE_AVERIA.search(r.get("title", ""))
               and r["price"] > max(5.0, precio_ref * 0.4)]
    if len(precios) < 5:
        return None
    return float(statistics.median(precios)), len(precios)


# --- Salida -------------------------------------------------------------------------------
def tarjeta(it: dict, a: dict, v: str, neto: float, html_fmt: bool = True) -> str:
    esc = html.escape if html_fmt else (lambda s: s)
    km = it.get("km_casa")
    donde = f"{it.get('city','?')}" + (f" ({km:.0f} km de Chiclana)" if km is not None else "")
    icono = "✅" if v == "digno" else "👀"
    enlace = it.get("url", "")
    titulo = esc(it.get("title", ""))
    cab = f'<a href="{enlace}">{titulo}</a>' if html_fmt else f"{titulo}\n{enlace}"
    comp = f" (mediana de {a['_n_comp']} parecidos)" if a.get("_n_comp") else ""
    return (
        f"{icono} <b>{a.get('_score', 0)}/100</b> · {v.upper()} · confianza {a['confianza']}\n{cab}\n"
        f"📍 {esc(donde)}\n"
        f"💶 Pide {it.get('price'):g} € → reventa ≈ {a['_reventa']:g} €{comp}\n"
        f"🔧 Reparación ≈ {a['coste_reparacion']:g} € · beneficio neto ≈ <b>{neto:+.0f} €</b>\n\n"
        f"<b>Qué falla:</b> {esc(a['fallo'])}\n<b>Qué hacer:</b> {esc(a['que_hacer'])}\n"
        f"<b>Pregunta al vendedor:</b> {esc(a['preguntas_vendedor'])}\n<b>Ojo:</b> {esc(a['riesgos'])}"
    ).replace("<b>", "<b>" if html_fmt else "").replace("</b>", "</b>" if html_fmt else "")


def telegram(texto: str, bot: str = "") -> None:
    suf = f"_{bot}" if bot else ""
    tok, chat = ENV.get(f"TELEGRAM_BOT_TOKEN{suf}"), ENV.get(f"TELEGRAM_CHAT_ID{suf}")
    if not tok or not chat:
        print("⚠️ sin credenciales de Telegram", file=sys.stderr)
        return
    cuerpo = json.dumps({"chat_id": chat, "text": texto[:4000], "parse_mode": "HTML",
                         "disable_web_page_preview": True}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", cuerpo,
                                 {"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=30).read()
    except Exception as e:
        print(f"⚠️ Telegram falló: {e}", file=sys.stderr)


def linea(it: dict, a: dict | None, score: int) -> str:
    ico = "🟢" if score >= 70 else "🟡" if score >= 40 else "⚪"
    t = html.escape(it.get("title", "")[:55])
    extra = f" → ≈{a['_reventa']:g} € ({a['_neto']:+.0f} €)" if a and a.get("_reventa") else ""
    return f'{ico} <b>{score}</b> · <a href="{it.get("url","")}">{t}</a> · {it.get("price") or 0:g} €{extra}'


def imprimiendo() -> bool:
    try:
        with urllib.request.urlopen(MOONRAKER, timeout=5) as r:
            return json.load(r)["result"]["status"]["print_stats"]["state"] in ("printing", "paused")
    except Exception:
        return False  # sin respuesta de Moonraker: no hay impresión que proteger


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--horas", type=int, default=3, help="ventana de anuncios nuevos")
    ap.add_argument("--limite", type=int, default=400, help="máx. anuncios en fase 1")
    ap.add_argument("--max-fotos", type=int, default=30, help="máx. anuncios en fase 2")
    ap.add_argument("--cat", action="append", help="solo estas categorías")
    ap.add_argument("--ultimos", type=int, help="reanaliza y reenvía los N últimos anuncios de cada bot")
    ap.add_argument("--sin-telegram", action="store_true")
    ap.add_argument("--sin-guardar", action="store_true", help="no apunta los ids como analizados")
    ap.add_argument("--forzar", action="store_true", help="ignora el guardián de impresión")
    args = ap.parse_args()

    if not args.forzar and imprimiendo():
        print("Impresión en curso: no analizo ahora.")
        return 0

    (AQUI / "informes").mkdir(exist_ok=True)
    db = sqlite3.connect(AQUI / "analisis.db")
    db.execute("CREATE TABLE IF NOT EXISTS analizados(item_id TEXT PRIMARY KEY, fecha TEXT, fase INT, veredicto TEXT, datos TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS precios(clave TEXT PRIMARY KEY, n INT, media REAL, m2 REAL)")
    if args.ultimos:
        cands = ultimos(args.ultimos)
        args.max_fotos = max(args.max_fotos, 400)
    else:
        hechos = {r[0] for r in db.execute("SELECT item_id FROM analizados")}
        cands = [c for c in candidatos(args.horas, set(args.cat) if args.cat else None)
                 if c["id"] not in hechos][: args.limite]
    if not cands:
        return 0
    print(f"Candidatos: {len(cands)} · modelo {MODELO}")
    hoy = dt.date.today().isoformat()

    def apuntar(it, fase, ver, datos):
        if not args.sin_guardar:
            db.execute("INSERT OR REPLACE INTO analizados VALUES(?,?,?,?,?)",
                       (it["id"], hoy, fase, ver, json.dumps(datos, ensure_ascii=False)))
            db.commit()

    for it in cands:  # la media de la categoría se pasa al modelo y se actualiza anuncio a anuncio
        m = media_de(db, f"{it.get('category_id')}|*")
        if m and m[1] >= 5:
            it["_media"] = m[0]

    fallos = {"fase 1": 0, "fase 2": 0}
    resultados: list[tuple[dict, dict | None, str, float, int]] = []  # (anuncio, análisis, veredicto, neto, puntuación)

    # Fase 1
    pasan = []
    for i in range(0, len(cands), MAX_FASE1_POR_LLAMADA):
        lote = cands[i:i + MAX_FASE1_POR_LLAMADA]
        try:
            res = fase1(lote)
        except RuntimeError as e:
            print(f"⚠️ fase 1: {e}", file=sys.stderr)
            fallos["fase 1"] += len(lote)
            continue
        for n, it in enumerate(lote):
            r = res.get(n)
            aprender(db, f"{it.get('category_id')}|*", float(it.get("price") or 0))
            if r is None or r["pasa"]:
                pasan.append(it)  # sin respuesta = permisivo
            else:
                apuntar(it, 1, "descartar", r)
                resultados.append((it, None, "descartar", 0.0, 5))
        db.commit()
        time.sleep(1)
    print(f"Pasan a fotos: {len(pasan)} de {len(cands)}")

    # Fase 2
    for it in pasan[: args.max_fotos]:
        try:
            a = fase2(it)
        except RuntimeError as e:
            print(f"⚠️ fase 2 ({it['id']}): {e}", file=sys.stderr)
            fallos["fase 2"] += 1
            continue
        precio = float(it.get("price") or 0)
        reventa = float(a["precio_reventa"] or 0)
        if not a["reparable"] and it["tipo"] == "reparar":
            reventa = 0.0
        comp = mediana_comparables(a["busqueda_comparables"], precio) if reventa > 0 else None
        if comp:
            reventa = min(reventa, comp[0]) if reventa else comp[0]  # el menor: prudencia
            a["_n_comp"] = comp[1]
        if not a["fotos_coinciden"] and a["confianza"] == "alta":
            a["confianza"] = "media"
        a["_reventa"] = reventa
        coste = float(a["coste_reparacion"] or 0)
        v, neto = veredicto(precio, reventa, coste, a["confianza"])
        merece = bool(a.get("merece_la_pena", True))
        if not merece:
            v = "descartar"
        clave = f"{it.get('category_id')}|{(a.get('modelo') or '').strip().lower()}"
        m = media_de(db, clave)
        score = puntuar(precio, reventa, coste, a["confianza"], merece, m[0] if m and m[1] >= 3 else None)
        aprender(db, clave, precio)
        a["_neto"], a["_score"] = neto, score
        apuntar(it, 2, v, a)
        print(f"  {score:3}/100 {v:9} {neto:+6.0f} € · {it['title'][:50]} ({precio:g} €)")
        resultados.append((it, a, v, neto, score))
        time.sleep(1)
    db.commit()

    # Informe
    dignos = [r for r in resultados if r[2] == "digno"]
    mirar = [r for r in resultados if r[2] == "mirar"]
    lineas = [f"# Informe {hoy}\n", f"Modelo {MODELO} · {len(cands)} anuncios · {len(pasan)} a fotos · "
              f"{USO['llamadas']} llamadas · {USO['in']} tokens de entrada / {USO['out']} de salida\n"]
    for it, a, v, neto, sc in sorted(resultados, key=lambda r: -r[4]):
        if a and v != "descartar":
            lineas.append(re.sub(r"<[^>]+>", "", tarjeta(it, a, v, neto, False)) + "\n")
    (AQUI / "informes" / f"{hoy}{'-ultimos' if args.ultimos else ''}.md").write_text("\n".join(lineas))

    if not args.sin_telegram:
        por_bot: dict[str, list] = {}
        for r in resultados:
            por_bot.setdefault(bot_de(r[0].get("category_id", "")), []).append(r)
        for b, rs in por_bot.items():
            rs.sort(key=lambda r: -r[4])
            for it, a, v, neto, sc in rs:  # ficha completa a lo que de verdad importa
                if a and v in ("digno", "mirar") and sc >= 50:
                    telegram(tarjeta(it, a, v, neto), b)
                    time.sleep(1)
            lista = [linea(it, a, sc) for it, a, v, neto, sc in rs]
            cab = "🎯 <b>Puntuación 0-100</b> (0 = ni lo mires · 100 = no lo dejes pasar)\n"
            for k in range(0, len(lista), 12):
                telegram(cab + "\n".join(lista[k:k + 12]), b)
                time.sleep(1)
        if sum(fallos.values()):
            telegram(f"⚠️ Analista: Gemini falló en {fallos['fase 1']} anuncios (texto) y "
                     f"{fallos['fase 2']} (fotos); se reintentan en la próxima pasada.")
    print(f"Dignos {len(dignos)} · para mirar {len(mirar)} · tokens {USO['in']}/{USO['out']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
