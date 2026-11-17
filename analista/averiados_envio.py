"""Envía a Telegram (por bot) los averiados viables de averiados_viab.py. Uso en la caja: python averiados_envio.py viab.json"""
import json,sys,html,time
sys.path.insert(0,'/home/Jose/analista')
import analista as a
d=json.load(open(sys.argv[1]))
for bot in ("","WILLY"):
    xs=sorted([x for x in d if a.bot_de(x["cid"])==bot and x["s"]>=50],key=lambda x:-x["s"])
    cur=f"🔧 <b>Averiados con arreglo viable · bot {'WILLY' if bot else 'principal'} ({len(xs)})</b>\n<i>Leído título y descripción. Coste = estimación de piezas, sin mano de obra.</i>\n\n"
    for x in xs:
        tot=f' → total ≈ {x["p"]+x["c"]:g} €' if x.get("c") else ''
        co=f' · arreglo ≈ {x["c"]} €{tot}' if x.get("c") else ''
        l=f'🔧 <a href="{x["u"]}">{html.escape(x["t"][:55])}</a> · {x["p"]:g} € · {x["s"]}/100{co}\n   <i>{html.escape(x["n"])}</i>\n'
        if len(cur)+len(l)>3800: a.telegram(cur,bot);time.sleep(1.2);cur=""
        cur+=l
    a.telegram(cur,bot);time.sleep(1.2)
    print(bot or 'principal',len(xs))
