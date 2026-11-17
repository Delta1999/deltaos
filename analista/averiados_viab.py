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
# Finalistas leídos en la web del anuncio: i:(puntuación 0-100, coste del arreglo en €, nota).
# 0 = no lo compres ni de coña; 100 = no dejes pasar la oportunidad. Coste = piezas/lo que falta, sin mano de obra.
FIN={
181:(97,15,'TU modelo: solo falla el motor del extrusor, «el resto está perfecto». Motor ~15 €; una Sidewinder X1 sana vale 150-200 €.'),
45:(95,10,'Solo hay que cambiar el conector de alimentación (~10 €), fallo ya diagnosticado. Una PS4 Slim sana vale ~100 €.'),
10:(92,25,'Solo falla el puerto de carga (flex ~25 €); resto perfecto, batería 85 %. Un iPhone 11 sano vale 150-190 €. Grietas en el cristal de la cámara.'),
44:(90,10,'Aviso de sobrecalentamiento y se apaga: pasta térmica + limpieza (~10 €). PS4 Fat 1 TB sana vale ~100 €.'),
147:(88,8,'Hotend/boquilla atascada y estructura metálica robusta; arreglo ~8 €. Impresora sana vale ~130 €.'),
205:(88,28,'Dyson V8 que solo necesita batería (~28 €); trae cargador y cepillo. Sana vale ~110 €.'),
334:(85,15,'Solo muertos los dos USB frontales, el resto va bien: placa USB ~15 €. PS4 Fat 1 TB sana ~100 €.'),
209:(85,0,'OJO: por el texto NO está averiado (1 batería, 54 ciclos, protectores, sin mochila). Un Mavic Air 1 vale 200-250 €. Chollo si es cierto.'),
17:(82,25,'HDMI dañado (sin vídeo): puerto ~25 € con soldadura. A 25 € el total sale ~50 € frente a ~100 € sana.'),
104:(82,25,'TM31 con defecto solo de carcasa, motor funciona; similares 230-300 €. Total ≈ 175 €.'),
218:(80,60,'Batería explícita (~60 € en Amazon): total ≈ 180 € frente a ~250 € sano. MBP 15 Retina de 2013.'),
1:(80,20,'PS4 Pro sin encender; pide reinstalar por USB y ha estado 1-2 años parada: lo probable es firmware/HDD. Pro sana ~150 €.'),
0:(75,30,'No cierra el diafragma (solo f/2.5): reparación mecánica ~30 €. Nikkor 105 f/2.5 Ai sano vale 250-350 €.'),
198:(70,28,'Dyson V7 Motorhead que dejó de cargar: batería nueva ~28 €, completo con accesorios. Total ≈ 77 € vs ~90 €: margen justo.'),
206:(65,25,'GoPro Hero 8 enciende y no termina de arrancar; incluye 2 baterías. Riesgo alto pero apuesta barata: sana vale 100-150 €.'),
337:(62,25,'PS4 Slim 1 TB, lector Blu-ray roto (~25 €), firmware 11.02 (jailbreak) y sin mando. Total ≈ 95-110 € vs ~110 €.'),
137:(60,10,'Samsung 48" enciende con imagen y sonido; solo baja el volumen solo (probable mando/firmware). Pesa: recogida. Vale ~120 €.'),
207:(58,90,'Mavic Pro con gimbal/lente suelta, mando y maletín, sin cable de carga y sin devolución. Gimbal ~80 € → total ≈ 240 € vs 300-350 €.'),
269:(55,28,'Dyson V8 Motorhead sin velocidad máxima (probable batería ~28 €); cargador y soporte de pared. Total ≈ 88 € vs ~110 €.'),
177:(55,25,'Lenovo IdeaPad 330: enciende, logo y no arranca sistema (probable disco): SSD ~25 €, con cargador. Total ≈ 115 €, vale ~130 €.'),
326:(55,35,'PS4 Pro que no enciende, sin cables ni mandos, «algo negociable». Arreglo ~25 € + cables ~10 € → total ≈ 95 € vs ~150 €.'),
329:(55,25,'PS4 que no enciende, con cables; para reparar o piezas. Apuesta: total ≈ 60 € si es fuente, vale ~100 €.'),
197:(50,20,'Dyson V7 Fluffy sin cargador, sin probar, con grieta. Cargador ~20 € → total ≈ 55 € vs ~90 €.'),
154:(50,35,'Samsung 50" 4K con luz azul tenue y sin imagen: típicamente tiras LED (~35 €) o main. Total ≈ 85 € vs ~140 €.'),
114:(50,25,'PS4 Slim que no enciende, sin abrir. Fallo desconocido: ~25 € si es fuente. Total ≈ 65 € vs ~110 €.'),
18:(48,35,'PS4 Fat sin salida de vídeo, sin cables ni accesorios. HDMI ~25 € + cables ~10 € → total ≈ 75 € vs ~100 €.'),
377:(45,35,'LG 49UB850V pantalla negra y sin sonido (placa principal ~35 €), 35 €. Total ≈ 70 € vs ~120 €; televisor voluminoso.'),
257:(45,18,'Geeetech I3 sin terminar, falta la fuente (~18 €). Total ≈ 38 €, pero es un proyecto a medias.'),
219:(45,60,'MBP 2015 que no arranca: batería (~60 €) o placa (no compensa). Total ≈ 160 € vs ~250 €. Recogida solo en Alcorcón.'),
159:(42,250,'iMac 27" 5K, 32 GB: panel roto en un lateral, pero funciona. Panel ≈ 250 € → no compensa; vale como monitor/donante.'),
201:(42,40,'Dyson V11 «se puede reparar» sin diagnóstico real, con cabezales. Batería ~40 € → total ≈ 140 € vs ~200 €. Apuesta.'),
213:(40,30,'Seiko Kinetic 5M62 que funciona, solo cambiar el acumulador (~30 €), solo el reloj: total ≈ 100 €, vale ~100 €. Sin margen.'),
200:(38,40,'Dyson V11 Absolute «podría ser la batería u otra avería, no revisado», 110 €: caro para un fallo desconocido. Total ≈ 150 € vs ~200 €.'),
338:(35,45,'PS4 Slim: luz azul un segundo y se apaga, sin disco duro (~20 €) y carcasa dañada. Total ≈ 110 € vs ~110 €.'),
179:(35,25,'PS4 firmware 12.0: pasta térmica ya cambiada, se apagó hace 6 meses y no enciende. Total ≈ 75 € vs ~100 €, sin jailbreak.'),
84:(35,60,'MBP 15" italiano: no arranca macOS (pantalla blanca con carpeta) y batería dañada. Total ≈ 160+ € vs ~250 €.'),
212:(30,30,'Seiko Kinetic Auto Relay «para reparar o piezas», sin decir el fallo. Vale ~70-100 €; apuesta a ciegas.'),
302:(25,15,'JBL Endurance Peak 3: batería dura 2 h; auriculares pequeños, abrirlos es difícil. Valen ~50 €.'),
7:(25,25,'Acer Aspire 5750G (i5-2450M, 4 GB): funciona, solo batería sin carga. Equipo antiguo: vale ~100 €. No compensa.'),
376:(25,20,'LG TV sin descripción ni datos, 10 €: apuesta mínima pero aparato voluminoso y fallo desconocido.'),
13:(20,40,'Sony Vaio Core 2 Duo, batería muerta y conector de carga sensible (soldar): equipo viejo, valor casi nulo.'),
176:(10,30,'Dell Inspiron 5150 (Pentium 4), pantalla no arranca: retro, valor casi nulo; solo coleccionismo.'),
375:(12,35,'LG 49LH5100 «falla placa» (placa ~35 €): total ≈ 115 € vs ~130 €. No merece la pena.'),
365:(10,60,'Samsung 46" con líneas verticales, colgado en pared y pesado: T-Con/panel. No compensa.'),
}
CO={}
for _i,(_s,_c,_n) in FIN.items():
    OV[_i]=(_s,_n);CO[_i]=_c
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
            sc=max(5,min(95,round(50+m/v*80)))
            if re.search(r'piezas|despiece',x['t'].lower()): sc=min(sc,35)
            nota=f"{l}: fallo «{f}»{'' if sd else ' (sin descripción, solo título)'}; arreglo ≈ {c:.0f} €, sano vale ≈ {v} €, margen esperado ≈ {m:+.0f} €."
        if sc is None: sc=30;nota='Sin referencia de valor; solo viable si lo conoces.'
    out.append(dict(c=(CO[x['i']] if x['i'] in CO else round(c) if x['i'] not in OV and v else None),i=x['i'],t=x['t'],p=x['p'],u=x['u'],cid=x['cid'],s=sc,n=nota))
json.dump(out,open(sys.argv[2],'w'),ensure_ascii=False)
import collections
print(len(out),sum(1 for o in out if o['s']>=50),collections.Counter(o['s']//10*10 for o in out))
for o in sorted(out,key=lambda o:-o['s'])[:25]:print(o['s'],o['p'],o['t'][:40],'|',o['n'][:90])
