"""Viabilidad de averiados de Wallapop (modus operandi).

1. Sacar de ultimos(N) los anuncios 'averiado/para reparar' -> JSON de entrada
   (campos i,t,p,u,c,cid,desc).
2. Este script clasifica cada uno (fallo, coste de arreglo, valor sano, margen) y
   puntúa 0-100; las notas manuales (OV) son de anuncios leídos uno a uno.
3. Los finalistas (>=50) se abren en la web del anuncio para leer la descripción
   completa y se corrigen antes de enviar con averiados_envio.py (por bot, con
   enlace, precio, puntuación y coste del arreglo).
Uso: python averiados_viab.py entrada.json salida.json
"""
import sys
import json,re,sys
d=json.load(open(sys.argv[1]))
NOAV=re.compile(r'^(motor|repuestos? |recambios? |pantalla (de )?repuesto|pantalla macbook|fuente alim|cabezal|bisel|caja filtro|cerradura|elevalunas|retrovisor|faro|piloto|tapa|guarnecido|sistema audio|pack \d|lote de \d+ agujas|kit |mecanismo|reparaci[oó]n drift|bloque|set de piezas|lote 10 bater|cuadro )|bmw x1|repuesto del cuerpo',re.I)
def tvv(s):
    m=re.search(r'(\d{2})\s?(?:pulgadas|"|”|\'|’’|‘‘|pulg)',s) or re.search(r'\b(\d{2})["”]',s)
    n=int(m.group(1)) if m else 0
    return 45 if n and n<=32 else 80 if n<=43 and n else 110 if n<=50 and n else 140 if n<=55 and n else 220 if n<=65 and n else 300 if n else 90
FAM=[
(r'ps4 pro|playstation 4 pro',150,'PS4 Pro'),
(r'mando.*(ps5|dualsense)|dualsense',35,'mando PS5'),
(r'mandos?|dualshock|pro controller|joy-?con',20,'mando'),
(r'ps4|playstation 4',100,'PS4'),
(r'ps2|playstation 2|ps3',45,'PS2/3'),
(r'dreamcast',80,'Dreamcast'),
(r'switch lite',90,'Switch Lite'),(r'switch oled',170,'Switch OLED'),(r'switch',130,'Switch'),
(r'3ds',90,'3DS'),(r'game boy|gba',60,'Game Boy'),
(r'macbook air',280,'MacBook Air'),(r'macbook pro|macbook',350,'MacBook'),(r'imac',400,'iMac'),
(r'dyson.*v11|v11',200,'Dyson V11'),(r'v10',150,'Dyson V10'),(r'v8',110,'Dyson V8'),(r'v7',90,'Dyson V7'),(r'dyson',100,'Dyson'),
(r'conga|roomba|robot aspirador|dreame|lefant|navibot',90,'robot aspirador'),
(r'patinete|scooter|xiaomi m365',170,'patinete'),(r'bicicleta|bici\b',150,'bici'),
(r'impresora 3d',130,'impresora 3D'),(r'dron|drone|mavic|dji',200,'dron'),
(r'thermomix',220,'Thermomix'),(r'nikon|objetivo|bronica',150,'óptica/cámara'),
(r'gopro',120,'GoPro'),(r'iphone',200,'iPhone'),(r'samsung a\d',100,'móvil'),
(r'amplificador|ecualizador|marantz|yamaha|pioneer|technics',100,'HiFi'),
(r'reloj|citizen|seiko|casio',70,'reloj'),
(r'jbl|altavoz|auricular|sony wh|ultimate ears|buds',50,'audio'),(r'plancha.*ghd|ghd',70,'plancha ghd'),
(r'port[aá]til|ordenador|torre|pc\b|laptop|dell|asus|acer|hp |lenovo|msi|razer|surface|sony vaio|toshiba|teclast|sobremesa',130,'ordenador'),
(r'monitor',60,'monitor'),
(r'tv|televis|smart tv|plasma|oled|qled',None,'TV'),
(r'taladro|dewalt|milwaukee|cortasetos|atornillador|herramienta',90,'herramienta'),
(r'nespresso|cafetera|delonghi|krups',60,'cafetera'),
]
def fam(s):
    for r,v,l in FAM:
        if re.search(r,s):
            return (tvv(s) if v is None else v),l
    return None,None
CAR=re.compile(r'pantalla (rota|da[nñ]ada|averiada)|cristal roto|rotura|panel|golpe|rayas verticales|franjas|rota\b|roto\b')
PLA=re.compile(r'tarjeta madre|quemada|mojó|l[ií]quido|placa base|fallo en placa|placa (completa|estropeada)|pcb|main|falla placa')
BAR=re.compile(r'bater[ií]a|pasta t[eé]rmica|caliente|joystick|stick|drift|puerto de carga|conector|cargador|cable|boquilla|embozado|atascad|gatillo|carcasa|alimentaci[oó]n|fuente|volumen')
MED=re.compile(r'no enciende|no funciona|no arranca|no da imagen|averiad|estropead|defectuos|lector|hdmi|l[ií]neas|luz azul|se apaga|no carga')
PZ=re.compile(r'piezas|repuestos?|despiece|reparar')
OV={0:(85,'No cierra el diafragma: suele ser la palanca/muelle, arreglo casero o ~30 €. Nikkor 105 f/2.5 Ai arreglado vale ~250-300 €.'),
1:(70,'PS4 Pro "no enciende": a menudo fuente o HDMI/APU; una Pro sana vale ~150 €. Riesgo medio.'),
3:(15,'TV 65" "nueva con plásticos" por 80 €: casi seguro panel roto o fraude; evitar.'),
10:(90,'iPhone 11, solo falla el puerto de carga: flex ~25 €, el móvil vale ~180-200 €. Muy viable.'),
20:(10,'"No arranca, bloqueado": casi seguro bloqueo iCloud/EFI. No recuperable: no comprar.'),
22:(45,'Dron DJI Spark con 3 baterías muertas: cada batería ~35 €. Compensa solo si el dron está sano.'),
28:(20,'TCL 55" panel roto: un panel nuevo cuesta más que el TV reparado. No compensa.'),
29:(25,'MacBook Pro mojado + pantalla muerta: líquido suele dejar placa dañada. Descartar.'),
30:(30,'MSI i7 7ª gen con GTX 1070, fallo de placa y sin RAM ni discos: solo como donante de piezas.'),
44:(90,'PS4 que se apaga por "demasiado caliente": pasta térmica + limpieza (~5 €). Una PS4 sana vale ~100 €.'),
45:(90,'PS4 Slim, solo hay que cambiar el conector de alimentación (~8 €). Muy viable.'),
17:(80,'PS4 con HDMI dañado: puerto HDMI ~15-35 € con soldadura. Viable si sabes soldar.'),
18:(70,'PS4 fat "no da imagen": típicamente HDMI. Viable con riesgo medio.'),
61:(0,'REPUESTO'),97:(0,'REPUESTO'),
68:(35,'3DS rosa: puerto de carga ~10 € pero la consola vale ~90 € y piden 79. Poco margen.'),
77:(30,'Switch "no carga" con USB ya cambiado: probable CI de carga/batería. Margen escaso a 90 €.'),
104:(70,'Thermomix TM31, solo carcasa dañada y motor OK: sana vale ~200-250 €. Muy viable si la carcasa es barata.'),
119:(20,'MBP 2016 con parpadeos: flexgate, reparación ~100 €. No compensa a 200 €.'),
121:(10,'Bloqueado por contraseña: no recuperable. No comprar.'),
139:(10,'Placa madre quemada: solo piezas.'),
147:(90,'Impresora Two Trees con cabezal embozado: boquilla/limpieza ~5 €. Muy viable.'),
154:(65,'Samsung UE50TU8005 con luz azul tenue: típicamente tiras LED (~25-40 €). Un 50" vale ~140 €.'),
159:(60,'iMac 27" 5K i7 32GB, panel roto pero funciona: panel nuevo caro. Útil como donante o con monitor externo.'),
177:(80,'Lenovo IdeaPad 330 enciende pero no arranca sistema: probable disco/Windows. Reinstalar o SSD ~25 €. Muy viable.'),
181:(90,'Artillery Sidewinder X1: ES TU MODELO. Falla el motor del extrusor (~10 €), el resto "perfecto". Muy viable.'),
200:(65,'Dyson V11 Absolute "no funciona": a menudo batería (~40 €). Sana vale ~200 €. Viable con riesgo.'),
201:(65,'Dyson V11 "se puede reparar" con cabezales: sana vale ~200 €. Viable con riesgo.'),
206:(70,'GoPro Hero 8 enciende pero no arranca: puede ser batería o firmware. Vale ~120 €; a 30 € muy buen riesgo.'),
207:(50,'Mavic Pro Platinum "para reparar" sin explicar el fallo. Vale ~350 € sano; pregunta qué le pasa.'),
208:(80,'Mavic Mini con gimbal atascado: reparación ~30-40 €; el dron vale ~180 €. Muy viable.'),
212:(60,'Seiko Kinetic: capacitor ~30 €; el reloj vale ~100 €.'),
213:(60,'Seiko Kinetic 5M62: cambiar acumulador ~30 €; reloj vale ~100 €. Viable.'),
215:(15,'MBP 2017 sin teclado/Touch Bar: top case ~150-200 €. No compensa.'),
216:(45,'MBP 15" nuevo casi, panel roto: panel ~200 €; el equipo sano vale ~600 €. Marginal.'),
217:(40,'MBP 15" 2013 panel dañado: funciona con monitor externo, panel ~120 €.'),
218:(85,'MBP 15" 2013 solo necesita batería (~40 €): sano vale ~250 €. Muy viable.'),
219:(60,'MBP 2015 "posible fallo de batería o placa": batería ~40 € lo más probable. Viable con riesgo.'),
222:(40,'MBP 15" 2015 panel roto, funciona con monitor: panel ~150 €. Marginal.'),
223:(25,'MBP 2015 con teclado malo: top case ~100 €; no compensa.'),
264:(15,'Samsung UE50TU8005K con pantalla averiada: panel caro. No compensa.'),
356:(10,'Samsung 75" panel roto: no compensa reparar.'),
365:(55,'Samsung UE46B7000 con rayas verticales: T-CON/flex ~25 €. Un 46" vale ~70 €. Margen pequeño.'),
370:(40,'Sharp 32" se apaga al rato: fuente ~20 €, pero un 32" vale ~40 €.'),
375:(60,'LG 49LH5100 falla placa: main usada ~35 €; vale ~130 €. Viable.'),
377:(70,'LG 49UB850V fallo en PCB main: main ~30 €; vale ~130 €. Viable.'),
323:(40,'Mando DS4 con drift: stick ~5 €, pero un mando vale ~25 €. Margen mínimo.'),
337:(65,'PS4 Slim sin lector BluRay: lector ~30 €; vale ~110 €. Viable.'),
334:(70,'PS4 Fat 1TB solo con USB frontales muertos: funciona; carga mandos por cable aparte. Muy buen precio.'),
}
out=[]
for x in d:
    s=(x['t']+' '+x['desc']).lower()
    if NOAV.search(x['t']) or OV.get(x['i'],(1,))[0]==0: continue
    v,l=fam(s)
    if x['i'] in OV:
        sc,nota=OV[x['i']]
    else:
        sd=bool(x['desc'].strip())
        if v is None:
            sc,nota=None,None
        if CAR.search(s) and re.search(r'tv|televis|pantalla|monitor',s):
            f='panel roto';c=.8*v if v else 0;p=.9
        elif PLA.search(s):
            f='placa/electrónica';c=.5*v if v else 0;p=.6
        elif BAR.search(s):
            f='avería simple (batería/conector/etc.)';c=.12*v if v else 0;p=.85
        elif MED.search(s):
            f='no funciona, causa sin concretar';c=.35*v if v else 0;p=.55
        else:
            f='para piezas, sin diagnóstico';c=.4*v if v else 0;p=.45
        if not sd: p*=.85
        if v is None: 
            sc=None
        else:
            m=p*v-x['p']-c-8
            sc=max(5,min(65,round(50+m/v*80)))
            if re.search(r'piezas|despiece',x['t'].lower()): sc=min(sc,35)
            nota=f"{l}: fallo «{f}»{'' if sd else ' (sin descripción, solo título)'}; arreglo ≈ {c:.0f} €, sano vale ≈ {v} €, margen esperado ≈ {m:+.0f} €."
        if sc is None: sc=30;nota='Sin referencia de valor; solo viable si lo conoces.'
    out.append(dict(c=(round(c) if x['i'] not in OV and v else None),i=x['i'],t=x['t'],p=x['p'],u=x['u'],cid=x['cid'],s=sc,n=nota))
json.dump(out,open(sys.argv[2],'w'),ensure_ascii=False)
import collections
print(len(out),sum(1 for o in out if o['s']>=50),collections.Counter(o['s']//10*10 for o in out))
for o in sorted(out,key=lambda o:-o['s'])[:25]:print(o['s'],o['p'],o['t'][:40],'|',o['n'][:90])
