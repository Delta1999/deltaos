"""Envía a Telegram (por bot) los averiados viables de averiados_viab.py. Uso en la caja: python averiados_envio.py viab.json [puntuacion_minima=50]"""
import json,sys,html,time
sys.path.insert(0,'/home/Jose/analista')
import analista as a
d=json.load(open(sys.argv[1]))
MIN=int(sys.argv[2]) if len(sys.argv)>2 else 50
ico=lambda s:'🟢' if s>=70 else '🟡' if s>=40 else '🔴'
for bot in ("","WILLY"):
    xs=sorted([x for x in d if a.bot_de(x["cid"])==bot and x["s"]>=MIN],key=lambda x:-x["s"])
    cur=f"🔧 <b>Averiados puntuados · bot {'WILLY' if bot else 'principal'} ({len(xs)})</b>\n<i>0 = no lo compres ni de coña · 100 = no dejes pasar la oportunidad. Leído el anuncio completo. Coste = estimación de piezas, sin mano de obra.</i>\n\n"
    for x in xs:
        tot=f' → total ≈ {x["p"]+x["c"]:g} €' if x.get("c") else ''
        co=f' · arreglo ≈ {x["c"]} €{tot}' if x.get("c") else ''
        l=f'{ico(x["s"])} <a href="{x["u"]}">{html.escape(x["t"][:55])}</a> · {x["p"]:g} € · {x["s"]}/100{co}\n   <i>{html.escape(x["n"])}</i>\n'
        if len(cur)+len(l)>3800: a.telegram(cur,bot);time.sleep(1.2);cur=""
        cur+=l
    a.telegram(cur,bot);time.sleep(1.2)
    print(bot or 'principal',len(xs))
