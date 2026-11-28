#!/usr/bin/env python3
"""Búsquedas de chollos «a la carta» (se piden desde el deck de DeltaOS).

Corre en la caja de la impresora, junto a deal_hunter.py, y lo REUTILIZA (scan_once:
Wallapop + Vinted, filtros, deals.db, Telegram) sin tocar watches.json: cada búsqueda
se convierte en una categoría efímera modo «tope» (avisa de todo lo válido bajo el precio máximo).

Subcomandos (los datos entran por stdin como JSON, nunca por la línea de comandos):
  lista            -> JSON con las búsquedas guardadas
  guardar          -> stdin: una búsqueda; la crea o la actualiza
  borrar ID
  ahora ID         -> la lanza ya y avisa por Telegram
  debidas          -> (timer) lanza las activas cuya cadencia ha vencido
  resultados       -> resumen de lo encontrado por cada búsqueda
  resultados ID    -> los anuncios guardados de esa búsqueda (para verlos/descargarlos)
"""
from __future__ import annotations

import fcntl
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
FICHERO = BASE / "a_la_carta.json"
CERROJO = BASE / ".a_la_carta.lock"
RESULTADOS = BASE / "a_la_carta_resultados"
MAX_RESULTADOS = 500
ID_OK = re.compile(r"[a-z0-9_]{1,40}")
MIN_CADENCIA, MAX_CADENCIA = 5, 1440  # el timer pasa cada 5 min


def _limpio(s: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(s)).strip()


def validar(b: dict) -> dict:
    texto = _limpio(b.get("texto", ""))
    if not 2 <= len(texto) <= 80:
        raise ValueError("el objeto a buscar debe tener entre 2 y 80 caracteres")
    cad = int(b.get("cadencia_min", 30))
    if not MIN_CADENCIA <= cad <= MAX_CADENCIA:
        raise ValueError(f"la cadencia va de {MIN_CADENCIA} a {MAX_CADENCIA} minutos")
    pmin, pmax = float(b.get("precio_min", 0)), float(b.get("precio_max", 0))
    if not 0 <= pmin <= pmax <= 100000 or pmax <= 0:
        raise ValueError("rango de precio no válido")
    palabras = [_limpio(p) for p in (b.get("palabras") or []) if _limpio(p)]
    if len(palabras) > 8 or any(len(p) > 40 for p in palabras):
        raise ValueError("máximo 8 palabras clave de hasta 40 caracteres")
    bid = str(b.get("id") or "")
    if bid and not re.fullmatch(r"[a-z0-9_]{1,40}", bid):
        raise ValueError("id no válido")
    return {"id": bid, "texto": texto, "cadencia_min": cad, "precio_min": pmin, "precio_max": pmax,
            "palabras": palabras, "activa": bool(b.get("activa", True)), "vinted": bool(b.get("vinted", True))}


class Cerrojo:
    def __enter__(self):
        self.f = open(CERROJO, "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        self.f.close()


def cargar() -> list[dict]:
    try:
        return json.loads(FICHERO.read_text(encoding="utf-8")).get("busquedas", [])
    except FileNotFoundError:
        return []


def guardar_todo(lista: list[dict]) -> None:
    tmp = FICHERO.with_suffix(".tmp")
    tmp.write_text(json.dumps({"busquedas": lista}, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(FICHERO)


def imprimiendo() -> bool:
    """Moonraker, solo GET: si se está imprimiendo no se carga la caja."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:7125/printer/objects/query?print_stats", timeout=3) as r:
            return json.load(r)["result"]["status"]["print_stats"]["state"] == "printing"
    except Exception:
        return False


def categoria(b: dict) -> dict:
    from deal_hunter import strip_accents
    cat = {
        "id": "carta_" + b["id"], "name": f"🔎 A la carta: {b['texto']}", "modo": "tope",
        "vinted": b["vinted"], "queries": [b["texto"]],
        "min_valid_price": b["precio_min"], "max_valid_price": b["precio_max"], "max_deal_price": b["precio_max"],
    }
    if b["palabras"]:
        cat["must_match_regex"] = "".join(f"(?=.*{re.escape(strip_accents(p))})" for p in b["palabras"])
    return cat


def lanzar(b: dict) -> dict:
    import deal_hunter as dh
    cfg = {"global_max_price": b["precio_max"], "latitude": 40.4168, "longitude": -3.7038,
           "vinted": b["vinted"], "categories": [categoria(b)]}
    deals = dh.scan_once(cfg, dh.DealDatabase(dh.DEFAULT_DB_PATH), notify_telegram=True, max_alerts_per_scan=8)
    guardar_resultados(b["id"], deals)
    return {"id": b["id"], "chollos": len(deals),
            "top": [{"t": d["title"][:80], "p": d["price"], "u": d["url"]} for d in deals[:5]]}


def guardar_resultados(bid: str, deals: list[dict]) -> None:
    """Acumula (sin repetir url) lo encontrado, para consultarlo y descargarlo desde el deck."""
    if not deals or not ID_OK.fullmatch(bid):
        return
    RESULTADOS.mkdir(exist_ok=True)
    f = RESULTADOS / f"{bid}.json"
    try:
        viejos = json.loads(f.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        viejos = []
    vistas = {x.get("url") for x in viejos}
    ahora = time.strftime("%Y-%m-%d %H:%M")
    for d in deals:
        if d.get("url") in vistas:
            continue
        reg = {k: (v[:300] if isinstance(v, str) else v) for k, v in d.items() if isinstance(v, (str, int, float, bool))}
        reg["encontrado"] = ahora
        viejos.append(reg)
        vistas.add(d.get("url"))
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(viejos[-MAX_RESULTADOS:], ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def leer_resultados(bid: str) -> list[dict]:
    try:
        return json.loads((RESULTADOS / f"{bid}.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return []


def marcar(bid: str) -> None:
    with Cerrojo():
        lista = cargar()
        for x in lista:
            if x["id"] == bid:
                x["ultima"] = time.time()
        guardar_todo(lista)


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "lista":
        print(json.dumps({"busquedas": cargar(), "imprimiendo": imprimiendo()}, ensure_ascii=False))
    elif cmd == "guardar":
        b = validar(json.load(sys.stdin))
        with Cerrojo():
            lista = cargar()
            if not b["id"]:
                if len(lista) >= 20:
                    raise ValueError("máximo 20 búsquedas guardadas")
                b["id"] = "b" + str(int(time.time()))
            viejo = next((x for x in lista if x["id"] == b["id"]), None)
            b["ultima"] = viejo.get("ultima", 0) if viejo else 0
            lista = [x for x in lista if x["id"] != b["id"]] + [b]
            guardar_todo(lista)
        print(json.dumps({"ok": True, "id": b["id"]}))
    elif cmd == "borrar" and len(sys.argv) == 3:
        with Cerrojo():
            guardar_todo([x for x in cargar() if x["id"] != sys.argv[2]])
        if ID_OK.fullmatch(sys.argv[2]):
            (RESULTADOS / f"{sys.argv[2]}.json").unlink(missing_ok=True)
        print(json.dumps({"ok": True}))
    elif cmd == "ahora" and len(sys.argv) == 3:
        b = next((x for x in cargar() if x["id"] == sys.argv[2]), None)
        if not b:
            raise ValueError("no existe esa búsqueda")
        res = lanzar(b)
        marcar(b["id"])
        print(json.dumps(res, ensure_ascii=False))
    elif cmd == "resultados":
        if len(sys.argv) == 3:
            if not ID_OK.fullmatch(sys.argv[2]):
                raise ValueError("id no válido")
            print(json.dumps({"id": sys.argv[2], "items": leer_resultados(sys.argv[2])}, ensure_ascii=False))
        else:
            print(json.dumps({"resumen": [{"id": b["id"], "texto": b["texto"], "n": len(leer_resultados(b["id"]))} for b in cargar()]}, ensure_ascii=False))
    elif cmd == "debidas":
        if imprimiendo():
            print("imprimiendo: salto")
            return 0
        ahora = time.time()
        for b in cargar():
            if b.get("activa") and ahora - b.get("ultima", 0) >= b["cadencia_min"] * 60:
                print(json.dumps(lanzar(b), ensure_ascii=False))
                marcar(b["id"])
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # el PC lee esta línea
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(1)
