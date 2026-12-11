"""Compone el PDF anotado sin tocar el texto del tema: subrayados azul/rojo y notas al margen como anotaciones
(editables en Okular; la página solo se ensancha si no le sobra margen), esquemas a mano y resumen de la clase."""
import html
import json
import re
import subprocess
import tempfile
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

import pymupdf

AQUI = Path(__file__).parent / "estudio"
# marca de agua y pie de la academia: no es temario (ni para leerlo ni para medir el margen)
RUIDO = re.compile(r"P\s?R\s?O\s?C\s?I\s?V\s?I\s?L|IVIL\.ES|INGRESO G[Cc]|Todos los derechos", re.I)

# azul: concepto o definición enfatizada; rojo: lo lioso, trampas de examen, excepciones, plazos, mayorías y cifras
FONDO = {"azul": (.62, .8, 1), "rojo": (1, .55, .55)}
COLOR = {"pregunta_fija": "rojo", "ojo": "rojo", "dato": "rojo",
         "concepto": "azul", "explicacion": "azul", "anadido": "azul"}
TINTA = (0, .1, .45)  # notas del margen, en azul oscuro para que no se confundan con el tema
ANCHO_NOTA = 130  # pt de la columna de notas
ICONO = 20  # franja del borde para las adhesivas, que no tapen el texto de las notas
MAX_PALABRAS = 20
SIN_GLIFO = {"→": "->", "←": "<-", "↔": "<->", "⇒": "=>", "★": "*", "✓": "ok", "✗": "x", "≠": "=/=",
             "≤": "<=", "≥": ">=", "—": "-", "–": "-", "“": '"', "”": '"', "‘": "'", "’": "'", "…": "..."}

_helv = pymupdf.Font("helv")


def _limpia(t):
    for a, b in SIN_GLIFO.items():
        t = t.replace(a, b)
    return t.strip()


# ── Buscar el fragmento en la página (tolerante a guiones, saltos y tildes) ──

def _norm(w):
    w = unicodedata.normalize("NFKD", w.lower())
    return re.sub(r"[^a-z0-9ñ]", "", "".join(c for c in w if not unicodedata.combining(c)))


def buscar(palabras, frag):
    """palabras = page.get_text('words'). Devuelve los rectángulos (uno por línea) del fragmento o []."""
    toks = []  # «re- comendación» copiado del PDF también va junto
    for x in frag.split():
        if toks and toks[-1].endswith("-"):
            toks[-1] += x
        else:
            toks.append(x)
    toks = [t for t in map(_norm, toks) if t]
    seq, idx = [], []  # palabra normalizada y sus índices; «Euro-» + «peo» se juntan en una
    for i, w in enumerate(palabras):
        t = _norm(w[4])
        if not t:
            continue
        if idx and palabras[idx[-1][-1]][4].endswith("-"):
            seq[-1] += t
            idx[-1].append(i)
        else:
            seq.append(t)
            idx.append([i])
    if not toks or not seq:
        return []
    m = SequenceMatcher(None, seq, toks, autojunk=False)
    b = max(m.get_matching_blocks(), key=lambda x: x.size)
    if b.size < max(2, round(len(toks) * .6)) and not (len(toks) == 1 and b.size == 1):
        return []
    ini = max(b.a - b.b, 0)  # el fragmento entero alrededor del trozo que casa
    lineas = {}
    for i in (j for grupo in idx[ini:ini + len(toks)] for j in grupo):
        x0, y0, x1, y1, _, bl, ln, _ = palabras[i]
        lineas.setdefault((bl, ln), pymupdf.Rect(x0, y0, x1, y1)).include_rect(pymupdf.Rect(x0, y0, x1, y1))
    return list(lineas.values())


def situar(W, p, frags):
    """Página (0-based) donde casan más fragmentos: la que dice el modelo, las vecinas y por último todo el tema.
    El modelo se equivoca a menudo de página (cuenta la impresa, o la de otro lote)."""
    cerca = sorted(range(len(W)), key=lambda i: (abs(i - p), i))
    for paginas in (cerca[:1], cerca[1:41], cerca[41:]):
        cuenta = {i: sum(bool(buscar(W[i], f)) for f in frags) for i in paginas}
        mejor = max(cuenta, key=cuenta.get, default=None)
        if mejor is not None and cuenta[mejor]:
            return mejor
    return None


def subrayar(page, rects, color, info=""):
    a = page.add_highlight_annot(quads=[r.quad for r in rects])
    a.set_colors(stroke=FONDO[color])
    a.set_info(content=info, title="Delta")  # firma: lo que no lleve «Delta» lo anotó el usuario (ver tocado_a_mano)
    a.update()


# ── Notas del margen ─────────────────────────────────────────────────────────

def etiquetada(etiqueta, texto):
    """«[ETIQUETA] nota» telegráfica: el margen no admite párrafos, así que se corta aunque el modelo se pase."""
    texto = re.sub(r"^\W*(ojo test|ojo|regla|ejemplo|conexi[oó]n)\b\W*[:\]]\s*", "", _limpia(texto), flags=re.I)
    palabras = f"[{etiqueta}] {texto}".split()
    return " ".join(palabras[:MAX_PALABRAS]) + ("..." if len(palabras) > MAX_PALABRAS else "")


def margen_libre(src):
    """Puntos en blanco a la derecha del texto y las imágenes, en la página que menos tenga."""
    libre = src[0].rect.width
    for pg in src:
        W = pg.rect.width
        cajas = [b[:4] for b in pg.get_text("blocks") if not RUIDO.search(b[4])]
        cajas += [i["bbox"] for i in pg.get_image_info() if i["bbox"][2] - i["bbox"][0] < W * .9]  # no el fondo
        libre = min([libre] + [W - c[2] for c in cajas])
    return max(libre, 0)


def _envolver(texto, size, ancho):
    lineas, cur = [], ""
    for w in texto.split():
        prueba = f"{cur} {w}".strip()
        if _helv.text_length(prueba, size) <= ancho or not cur:
            cur = prueba
        else:
            lineas.append(cur)
            cur = w
    return lineas + ([cur] if cur else [])


def _colocar(notas, alto, size):
    """Cada nota a la altura de su párrafo; empuja hacia abajo (y hacia arriba al final) para que no se pisen."""
    blq = [_envolver(n["texto"], size, ANCHO_NOTA - 8) for n in notas]
    altos = [len(b) * size * 1.25 + 5 for b in blq]
    ys, cur = [], 14
    for n, h in zip(notas, altos):
        y = max(n["y"] - 2, cur)
        ys.append(y)
        cur = y + h + 4
    tope = alto - 14
    for i in range(len(ys) - 1, -1, -1):
        ys[i] = min(ys[i], tope - altos[i])
        tope = ys[i] - 4
    return ys, blq, altos, not ys or ys[0] >= 10


def margen(page, notas):
    """Notas como FreeText en la columna derecha; las que no caben (primero las azules) quedan como nota adhesiva."""
    notas = sorted(notas, key=lambda n: n["y"])
    fuera = []
    while True:
        for size in (7.5, 7):
            ys, blq, altos, cabe = _colocar(notas, page.rect.height, size)
            if cabe:
                break
        if cabe:
            break
        i = max(range(len(notas)), key=lambda i: (notas[i]["color"] == "azul", i))
        fuera.append(notas.pop(i))
    x0 = page.rect.width - ANCHO_NOTA - ICONO - 2
    for n, y, lineas, h in zip(notas, ys, blq, altos):
        a = page.add_freetext_annot(pymupdf.Rect(x0, y, x0 + ANCHO_NOTA, y + h), "\n".join(lineas),
                                    fontsize=size, fontname="helv", text_color=TINTA)
        a.set_info(title="Delta")
        a.update()
    for n in fuera:
        a = page.add_text_annot((page.rect.width - 20, min(n["y"], page.rect.height - 20)), n["texto"])
        a.set_info(title="Delta")
        a.update()


# ── Esquemas y resumen: HTML a mano (rough.js) → PDF con Chromium ─────────────

PLANTILLA = """<!doctype html><html><head><meta charset="utf-8"><style>
@font-face{font-family:Kalam;src:url('fuentes/Kalam-Regular.ttf')}@font-face{font-family:KalamB;src:url('fuentes/Kalam-Bold.ttf')}
@font-face{font-family:Caveat;src:url('fuentes/Caveat.ttf')}
@page{size:__W__pt __H__pt;margin:0}*{box-sizing:border-box}html,body{margin:0}
.hoja{width:__W__pt;height:__H__pt;position:relative;overflow:hidden;page-break-after:always;padding:46pt 40pt 36pt 64pt;
 background:#fffdf6 linear-gradient(#d6e4f5 1px,transparent 1px) 0 0/100% 18pt;font-family:Kalam,cursive;color:#1b2a5c}
.hoja:before{content:"";position:absolute;left:46pt;top:0;bottom:0;border-left:1.5px solid #e9a0a0}
h1{font-family:KalamB;font-size:26pt;margin:0 0 6pt;display:inline-block;position:relative}
h1 span{position:relative;z-index:1}.sub{font-family:Caveat;font-size:17pt;color:#555;margin:0 0 10pt}
.lienzo{position:absolute;left:64pt;right:30pt;top:105pt;bottom:70pt}.arbol{position:absolute;left:0;top:0;transform-origin:0 0}
.arbol.v>.r{flex-direction:column}.arbol.v>.r>.hijos{flex-direction:row;align-items:flex-start;margin:34pt 0 0;gap:22pt}
.arbol.v>.r>.hijos>.r{flex-direction:column;align-items:flex-start}.arbol.v>.r>.hijos>.r>.hijos{margin:10pt 0 0 26pt}
.r{display:flex;align-items:center}.hijos{display:flex;flex-direction:column;gap:7pt;margin-left:38pt}
.n{padding:4pt 9pt;font-size:13pt;line-height:1.15;max-width:200pt;position:relative;z-index:1}
.t-titulo{font-family:KalamB;font-size:18pt;max-width:150pt}.t-rama{font-family:KalamB}.t-dato{font-size:12.5pt}
.t-ojo{font-size:12.5pt;color:#c0142a}.t-ojo:before{content:"¡ojo! ";font-family:KalamB}
svg.capa{position:absolute;left:0;top:0;overflow:visible;z-index:0}
.pie{position:absolute;left:64pt;right:40pt;bottom:22pt;font-family:Caveat;font-size:21pt;line-height:1.1;color:#7a1020}
.texto{font-size:13.5pt;line-height:1.35}.texto h2{font-family:KalamB;font-size:17pt;margin:12pt 0 4pt}
.texto li{margin:2pt 0}.pag{font-family:Caveat;color:#888;font-size:13pt}
.caja{border:2px solid #2e8b57;border-radius:10pt 4pt 12pt 5pt;padding:4pt 9pt;margin:5pt 0;transform:rotate(-.4deg)}
.caja b{font-family:KalamB;color:#2e7d4f}
</style><script src="rough.js"></script></head><body>__CUERPO__<script>
const PLUMAS=['#1d4fa3','#c0392b','#1e8449','#7d3c98','#d35400','#0e6e7d'];
document.fonts.ready.then(()=>{document.querySelectorAll('.lienzo').forEach(lz=>{
 const a=lz.querySelector('.arbol'),esc=()=>Math.min(1.9,lz.clientWidth/a.scrollWidth,lz.clientHeight/a.scrollHeight);
 // árbol ancho y bajo = media hoja vacía: probar raíz arriba con las ramas en columnas y quedarse con lo que salga más grande
 const kh=esc();a.classList.add('v');if(esc()<=kh)a.classList.remove('v');const k=esc();
 const raiz=a.querySelector(':scope>.r');
 a.style.transform=`scale(${k})`;a.style.top=Math.max(0,(lz.clientHeight-a.scrollHeight*k)/2)+'px';const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.classList.add('capa');
 svg.setAttribute('width',a.scrollWidth);svg.setAttribute('height',a.scrollHeight);a.prepend(svg);const rc=rough.svg(svg);
 const R=e=>{const b=e.getBoundingClientRect(),o=a.getBoundingClientRect();return{x:(b.left-o.left)/k,y:(b.top-o.top)/k,w:b.width/k,h:b.height/k}};
 a.querySelectorAll('.n').forEach(n=>{const r=R(n),c=n.dataset.pluma,t=n.dataset.tipo;n.style.color=t==='ojo'?'#c0142a':c;
  if(t==='titulo')svg.append(rc.rectangle(r.x,r.y,r.w,r.h,{stroke:c,strokeWidth:2.2,fill:'#ffe066',fillStyle:'hachure',hachureGap:5,roughness:1.6}));
  else if(t==='rama')svg.append(rc.rectangle(r.x,r.y,r.w,r.h,{stroke:c,strokeWidth:1.4,roughness:1.3}));
  else if(t==='ojo')svg.append(rc.ellipse(r.x+r.w/2,r.y+r.h/2,r.w+16,r.h+12,{stroke:'#c0142a',strokeWidth:1.3,roughness:1.8}));
  else svg.append(rc.line(r.x+6,r.y+r.h-3,r.x+r.w-6,r.y+r.h-3,{stroke:'#f4d03f',strokeWidth:7,roughness:1.2}));
  const p=n.parentElement.parentElement.closest('.r');if(!p)return;const q=R(p.querySelector(':scope>.n'));
  const v=a.classList.contains('v');
  if(v&&p===raiz){const x1=q.x+q.w/2,y1=q.y+q.h+2,x2=r.x+r.w/2,y2=r.y-3,m=(y1+y2)/2;  // raíz → columna
   svg.append(rc.path(`M${x1} ${y1} C${x1} ${m},${x2} ${m},${x2} ${y2}`,{stroke:c,strokeWidth:1.2,roughness:.9}));
   svg.append(rc.linearPath([[x2-4,y2-6],[x2,y2],[x2+4,y2-6]],{stroke:c,strokeWidth:1.2}));return}
  if(v&&p.parentElement.parentElement===raiz){const x1=q.x+12,y1=q.y+q.h+2,x2=r.x-3,y2=r.y+r.h/2;  // rama → hijos debajo
   svg.append(rc.linearPath([[x1,y1],[x1,y2],[x2,y2]],{stroke:c,strokeWidth:1.2,roughness:.8}));
   svg.append(rc.linearPath([[x2-6,y2-4],[x2,y2],[x2-6,y2+4]],{stroke:c,strokeWidth:1.2}));return}
  const x1=q.x+q.w+2,y1=q.y+q.h/2,x2=r.x-3,y2=r.y+r.h/2,m=(x1+x2)/2;
  svg.append(rc.path(`M${x1} ${y1} C${m} ${y1},${m} ${y2},${x2} ${y2}`,{stroke:c,strokeWidth:1.2,roughness:.9}));
  svg.append(rc.linearPath([[x2-6,y2-4],[x2,y2],[x2-6,y2+4]],{stroke:c,strokeWidth:1.2}))});});
 document.querySelectorAll('h1').forEach(h=>{const s=document.createElementNS('http://www.w3.org/2000/svg','svg');
  s.setAttribute('style','position:absolute;left:-6pt;top:0;overflow:visible');s.setAttribute('width',h.offsetWidth+12);s.setAttribute('height',h.offsetHeight);
  s.append(rough.svg(s).rectangle(0,h.offsetHeight*.45,h.offsetWidth+12,h.offsetHeight*.45,{fill:'#ffe066',fillStyle:'solid',stroke:'none',roughness:2}));h.prepend(s)});
 document.title='ok';});
</script></body></html>"""


def _arbol(nodos):
    hijos = {}
    for n in nodos:
        hijos.setdefault(n.get("padre") or "", []).append(n)
    raices = hijos.get("", []) or nodos[:1]
    plumas = ["#1d4fa3", "#c0392b", "#1e8449", "#7d3c98", "#d35400", "#0e6e7d"]

    def rama(n, pluma, nivel, vistos):
        if n["id"] in vistos:
            return ""
        vistos.add(n["id"])
        sub = "".join(rama(h, plumas[i % len(plumas)] if nivel == 0 else pluma, nivel + 1, vistos)
                      for i, h in enumerate(hijos.get(n["id"], [])))
        return (f'<div class="r"><div class="n t-{n["tipo"]}" data-tipo="{n["tipo"]}" data-pluma="{pluma}">'
                f'{html.escape(re.sub(r"^(\W*ojo\b\W*)+", "", n["texto"], flags=re.I) if n["tipo"] == "ojo" else n["texto"])}</div>' + (f'<div class="hijos">{sub}</div>' if sub else "") + "</div>")
    return "".join(rama(r, "#1b2a5c", 0, set()) for r in raices)


def _chromium(cuerpo, ancho, alto, destino):
    with tempfile.TemporaryDirectory() as tmp:
        f = AQUI / f".tmp_{destino.stem}.html"  # junto a fuentes/ y rough.js
        f.write_text(PLANTILLA.replace("__W__", str(ancho)).replace("__H__", str(alto)).replace("__CUERPO__", cuerpo))
        try:
            subprocess.run(["chromium-browser", "--headless=new", f"--user-data-dir={tmp}", "--no-pdf-header-footer",
                            "--virtual-time-budget=8000", "--allow-file-access-from-files",
                            f"--print-to-pdf={destino}", f.as_uri()], capture_output=True, timeout=120, check=True)
        finally:
            f.unlink(missing_ok=True)
    return pymupdf.open(destino)


def esquema_pdf(e, ancho, alto, destino):
    cuerpo = (f'<div class="hoja"><h1><span>{html.escape(e["titulo"])}</span></h1>'
              f'<div class="lienzo"><div class="arbol">{_arbol(e["nodos"])}</div></div>'
              f'<div class="pie">{html.escape(e.get("pie", ""))}</div></div>')
    return _chromium(cuerpo, ancho, alto, destino)


def _min(n):
    return n.get("minuto", "").strip("[] ")


def resumen_pdf(an, sueltas, ancho, alto, destino):
    esc = html.escape
    fijas = [n for n in an["notas"] if n["tipo"] == "pregunta_fija"]
    anad = [n for n in an["notas"] if n["tipo"] == "anadido"]
    li = lambda n: f'<li>{esc(n["nota"])} <span class="pag">pág. {n["pagina"]} · {esc(_min(n))}</span></li>'
    mn = "".join(f'<div class="caja"><b>{esc(m["regla"])}</b> — {esc(m["significa"])} <span class="pag">'
                 f'{"truco del profe" if m["origen"] == "profesor" else "regla sugerida"} · pág. {m["pagina"]}</span></div>'
                 for m in an["mnemotecnias"])
    cuerpo = (f'<div class="hoja" style="height:auto;min-height:{alto}pt"><h1><span>Clase de {esc(an.get("profesor") or "la academia")}</span></h1>'
              f'<p class="sub">Lo que hay que saberse de esta clase</p><div class="texto">{"".join(f"<p>{esc(x)}</p>" for x in (an["resumen"] if isinstance(an["resumen"], list) else [an["resumen"]]))}'
              f'<h2>Preguntas fijas ({len(fijas)})</h2><ul>{"".join(map(li, fijas))}</ul>'
              f'<h2>Reglas para memorizar</h2>{mn}'
              + (f'<h2>Dicho en clase y no está en el tema</h2><ul>{"".join(map(li, anad))}</ul>' if anad else "")
              + (f'<h2>Más notas del profe</h2><ul>{"".join(map(li, sueltas))}</ul>' if sueltas else "")
              + "</div></div>")
    return _chromium(cuerpo, ancho, alto, destino)


def tocado_a_mano(pdf):
    """¿Tiene anotaciones que no puso Delta (hechas en Okular)? Entonces no se puede pisar sin guardar copia."""
    with pymupdf.open(pdf) as d:
        return any(a.info.get("title") != "Delta" for pg in d for a in pg.annots())


# ── Composición ──────────────────────────────────────────────────────────────

def componer(tema_pdf, an, sub, destino, trabajo):
    src = pymupdf.open(tema_pdf)
    W, H = src[0].rect.width, src[0].rect.height
    ancho = W + max(ANCHO_NOTA + ICONO + 10 - margen_libre(src), 0)  # solo se ensancha lo que falte
    out = pymupdf.open()
    W_src = [pg.get_text("words") for pg in src]
    por_pag = {}

    def poner(clave, item, pagina, frags):
        q = situar(W_src, pagina - 1, frags) if frags else None
        d = por_pag.setdefault(pagina - 1 if q is None else q, {"notas": [], "mnemo": [], "sub": []})
        if item not in d[clave]:  # los lotes del subrayado a veces repiten fragmentos
            d[clave].append(item)

    for n in an["notas"]:
        poner("notas", n, n["pagina"], n["subrayar"])
    for m in an["mnemotecnias"]:
        poner("mnemo", m, m["pagina"], [m["subrayar"]])
    for s in sub:
        for color in ("rojo", "azul"):
            for f in s[color]:
                poner("sub", (color, f), s["pagina"], [f])
    esquemas = {}
    for i, e in enumerate(an["esquemas"]):
        esquemas.setdefault(e["despues_de_pagina"] - 1, []).append((i, e))

    tot = {"frag": 0, "ok": 0, "notas": 0, "sueltas": []}
    toc, mapa = [], {}
    for p in range(len(src)):
        pg = out.new_page(width=ancho, height=H)
        pg.show_pdf_page(pymupdf.Rect(0, 0, W, H), src, p)
        mapa[p] = len(out)
        d = por_pag.get(p)
        if d:
            palabras = W_src[p]
            notas, puesto = [], []  # puesto: zonas ya subrayadas; lo dicho en clase manda sobre el estudio

            def marcar(frags, color, info=""):
                rects = []
                for f in frags:
                    tot["frag"] += 1
                    if r := buscar(palabras, f):
                        tot["ok"] += 1
                        rects += r
                        subrayar(pg, r, color, info)
                puesto.extend(rects)
                return rects

            r_mnemo = [buscar(palabras, m["subrayar"]) for m in d["mnemo"]]
            pisado = [x for r in r_mnemo for x in r]
            for n in d["notas"]:
                color = COLOR[n["tipo"]]
                rects = marcar(n["subrayar"], color, f'{n.get("profe") or "Profe"} ({_min(n)}): {n["cita"]}')
                if not rects:
                    tot["sueltas"].append(n)
                    continue
                tot["notas"] += 1
                if n["tipo"] in ("dato", "explicacion") and any(r.intersects(x) for r in rects for x in pisado):
                    continue  # la nota de la mnemotecnia ya lo dice: sería el mismo truco dos veces
                etiqueta = "OJO TEST" if n["tipo"] == "pregunta_fija" else n["etiqueta"]
                notas.append({"y": min(r.y0 for r in rects), "color": color, "texto": etiquetada(etiqueta, n["nota"])})
            for m in d["mnemo"]:
                r = marcar([m["subrayar"]], "azul", m["significa"])
                origen = "" if m["origen"] == "profesor" else "(propuesta) "
                notas.append({"y": min((x.y0 for x in r), default=H * .7), "color": "azul",
                              "texto": etiquetada("REGLA", f'{origen}{m["regla"]} = {m["significa"]}')})
            for color, f in d["sub"]:
                tot["frag"] += 1
                if r := buscar(palabras, f):
                    tot["ok"] += 1
                    if not any((a & b).get_area() > a.get_area() * .5 for a in r for b in puesto):
                        subrayar(pg, r, color)
                        puesto += r
            margen(pg, notas)
        for i, e in esquemas.get(p, []):
            tmp = trabajo / f"esquema{i:02d}.pdf"
            out.insert_pdf(esquema_pdf(e, ancho, H, tmp))
            toc.append([1, f'Esquema: {e["titulo"]}', len(out)])
    res = resumen_pdf(an, [n for n in tot["sueltas"] if n["tipo"] != "anadido"], ancho, H, trabajo / "resumen.pdf")
    out.insert_pdf(res, start_at=1)
    n_res = len(res)
    toc = [[1, "Resumen de la clase", 2]] + [[l, t, pg + (n_res if pg > 1 else 0)] for l, t, pg in toc]
    toc += [[l, t, mapa.get(pg - 1, 0) + (n_res if mapa.get(pg - 1, 0) > 1 else 0)] for l, t, pg in src.get_toc()]
    out.set_toc(sorted(toc, key=lambda x: x[2]))
    out.save(destino, garbage=3, deflate=True)
    cob = tot["ok"] / max(tot["frag"], 1)
    return (f"PDF: {len(out)} págs ({len(an['esquemas'])} esquemas, resumen de {n_res}); subrayados anclados "
            f"{tot['ok']}/{tot['frag']} ({cob:.0%}); notas en margen {tot['notas']}, al resumen {len(tot['sueltas'])}")


if __name__ == "__main__":  # prueba rápida de buscar()
    p = [(0, 0, 10, 10, "El", 0, 0, 0), (11, 0, 30, 10, "Tribunal", 0, 0, 1), (31, 0, 50, 10, "Euro-", 0, 0, 2),
         (0, 12, 20, 22, "peo", 0, 1, 0), (21, 12, 40, 22, "tiene", 0, 1, 1), (41, 12, 60, 22, "sede", 0, 1, 2)]
    r = buscar(p, "Tribunal Europeo tiene sede")
    assert len(r) == 2 and (r[0].x0, r[0].x1, r[1].x1) == (11, 50, 60), r
    assert buscar(p, "nada que ver aquí") == []
    t = etiquetada("OJO TEST", "OJO TEST: confunden hábiles → naturales " + "x " * 30)
    assert t.startswith("[OJO TEST] confunden hábiles -> naturales") and len(t.split()) == MAX_PALABRAS, t
    pg = pymupdf.open().new_page(width=700, height=300)  # con notas de sobra: las adhesivas no tapan el margen
    margen(pg, [{"y": 20 + i * 5, "texto": "nota " * 18, "color": "rojo"} for i in range(12)])
    cajas = {k: [a.rect for a in pg.annots() if a.type[1] == k] for k in ("FreeText", "Text")}
    assert cajas["Text"] and not any(f.intersects(t) for f in cajas["FreeText"] for t in cajas["Text"]), cajas
    print("ok", json.dumps([tuple(x) for x in r]))
