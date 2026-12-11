"""Configuración de esta instalación: nombre de activación, funciones encendidas, datos propios y botones.

Vive en config.json (fuera de git). Sin ese archivo arranca el núcleo: voz y panel; lo que necesita
aparatos o cuentas propias queda apagado. Se edita en el panel (botón «Config») y se aplica al reiniciar.
Las claves secretas no van aquí, sino en .env.
"""
import json
import os
import re
from pathlib import Path

DIR = Path(__file__).resolve().parent
ARCHIVO = DIR / "config.json"
ENV = DIR / ".env"
ACCIONES_RATON = {"nada": "Nada", "escuchar": "Escuchar / dormir", "privacidad": "Privacidad sí/no",
                  "silencio": "Silencio total sí/no"}


def _f(id, nombre, descripcion, como, herramientas=(), campos=(), activa=False, tarjeta=None):
    return {"id": id, "nombre": nombre, "descripcion": descripcion, "como": como, "herramientas": list(herramientas),
            "campos": list(campos), "activa": activa, "tarjeta": tarjeta}


def _c(clave, etiqueta, ejemplo="", env=None):
    """Un dato que pide una función. Con `env` es secreto: se guarda en .env y nunca vuelve al panel."""
    return {"clave": clave, "etiqueta": etiqueta, "ejemplo": ejemplo, "env": env}


# Siempre activo (no aparece como opción): voz, panel, dormir, reiniciar.
FUNCIONES = [
    _f("pc", "Controlar el ordenador", "Abrir programas y webs, volumen, brillo, modo oscuro, ventanas, portapapeles, "
       "avisos de escritorio y órdenes de terminal (lo que cambia algo pide confirmación).", "«Delta, baja el volumen»",
       ["abrir", "ejecutar_shell", "volumen", "brillo", "modo_oscuro", "notificar", "portapapeles", "ventanas",
        "ventiladores", "energia", "leer_pegado"], activa=True),
    _f("pantalla", "Ver tu pantalla", "Mira la pantalla solo cuando se lo pides: una captura o en directo.",
       "«¿Qué pone aquí?»", ["mirar_detalle", "ver_en_vivo"], activa=True),
    _f("memoria", "Memoria y notas", "Recuerda datos tuyos y guarda notas en este ordenador.",
       "«Recuerda que el coche pasa la ITV en mayo»",
       ["recordar", "olvidar", "buscar_memoria", "anotar_mejora", "nota_guardar", "nota_listar", "nota_buscar",
        "nota_borrar"], activa=True),
    _f("avisos", "Avisos, alarmas y no molestar", "Recordatorios a una hora, alarmas y modo silencio.",
       "«Avísame a las seis de sacar la basura»",
       ["programar_aviso", "ver_avisos", "cancelar_aviso", "parar_alarma", "no_molestar", "silencio_total"],
       activa=True, tarjeta="agenda"),
    _f("musica", "Música y tele", "Pone y controla música y los canales en abierto de Mediaset.",
       "«Pon música tranquila»", ["poner_musica", "controlar_musica", "poner_tele"], activa=True),
    _f("clima", "El tiempo", "El tiempo actual y la previsión de tres días.", "«¿Va a llover mañana?»",
       ["consultar_clima", "fijar_ubicacion"], activa=True, tarjeta="clima"),
    _f("documentos", "Documentos e informes", "Crea y convierte documentos y los edita contigo en el panel.",
       "«Hazme un PDF con esto»", ["crear_documento", "convertir_documento", "buscar", "editar_informe", "pasar_cos"],
       activa=True),
    _f("habitos", "Hábitos", "Apunta hábitos diarios y te hace el resumen.", "«Marca que hoy he leído»",
       ["habitos_ver", "habitos_marcar", "habitos_configurar", "habitos_resumen", "habitos_recordatorio"], activa=True),
    _f("skills", "Skills", "Busca, instala y usa skills (instalar pide confirmación).", "«Busca una skill para PDF»",
       ["buscar_skills", "instalar_skill", "usar_skill", "sincronizar_skills"], activa=True),
    _f("conectores", "Conectores MCP", "Usa los servidores MCP que tengas configurados.", "«¿Qué conectores tienes?»",
       ["conectores"]),
    _f("claude", "Claude Code", "Le pasa a Claude Code las preguntas y tareas de programación, también para mejorar "
       "a Delta. Necesita tener `claude` instalado y con sesión iniciada.", "«Pregúntale a Claude cómo va el proyecto»",
       ["preguntar_a_claude", "hablar_con_claude", "mejorar_delta", "estado_claude", "cancelar_claude",
        "responder_permiso", "ver_trabajos", "estado_proyectos"],
       [_c("carpeta_proyectos", "Carpeta de proyectos donde trabaja Claude", "~/proyectos")]),
    _f("agentes", "Otros agentes (Antigravity, Cherry, equipo)", "Plan B cuando Claude no tiene cuota y trabajo en "
       "equipo de agentes.", "«Pásaselo a Antigravity»", ["antigravity", "cherry", "equipo_agentes"]),
    _f("impresora", "Impresora 3D (Klipper/Moonraker)", "Estado, historial y aviso al terminar. Solo lectura: nunca "
       "manda órdenes a la impresora.", "«¿Cómo va la impresora?»",
       ["estado_impresora", "historial_impresora", "programar_aviso_impresora"],
       [_c("moonraker_url", "Dirección de Moonraker", "http://192.168.1.50:7125")], tarjeta="imp"),
    _f("caja", "Caja auxiliar (mini-servidor Linux en casa)", "Un equipo pequeño siempre encendido, al que se entra "
       "por SSH con clave: cámara en la web del móvil, página de «PC apagado» y búsquedas de chollos (estas necesitan "
       "tu propio buscador instalado en la caja).", "Se usa desde la web del móvil y el panel", [],
       [_c("caja_ssh", "Acceso SSH a la caja", "root@192.168.1.10"),
        _c("caja_tailscale", "Nombre de la caja en Tailscale (cámara)", "caja.tailXXXX.ts.net"),
        _c("caja_chollos", "Carpeta del buscador de chollos en la caja (opcional)", "/home/usuario/buscador")]),
    _f("firetv", "Fire TV del salón", "Abre apps, usa el mando y muestra el panel en la tele. Necesita ADB por red.",
       "«Pon Netflix en la tele»", ["tele_salon"], [_c("firetv_ip", "IP del Fire TV", "192.168.1.60")]),
    _f("movil", "Tu móvil (KDE Connect)", "Lee notificaciones, hace sonar el móvil, manda imágenes y SMS (siempre "
       "preguntando antes).", "«Haz sonar mi móvil»",
       ["notificaciones_movil", "responder_notificacion", "enviar_sms", "sonar_movil", "enviar_imagen_movil",
        "enviar_al_movil"]),
    _f("movil_web", "Delta en el móvil (Tailscale)", "Hablar y ver el panel desde el móvil por tu red Tailscale.",
       "Abre https://tu-equipo.tu-tailnet.ts.net/movil", [],
       [_c("dominio_tailscale", "Nombre de este equipo en Tailscale", "equipo.tailXXXX.ts.net")]),
    _f("vision", "Visión por cámara", "Sabe si estás delante y reconoce gestos con una cámara. Necesita los modelos "
       "de visión.", "«Activa la visión»", ["vision"]),
    _f("estudio", "Estudio", "Temario, calendario de exámenes y apuntes a partir de la clase.", "«¿Qué tengo que estudiar?»",
       ["estudio_ver", "estudio_resumen", "estudio_apuntar", "estudio_tema", "estudio_calendario", "clase_a_apuntes"],
       [_c("carpeta_temario", "Carpeta del temario", "~/Documentos/Temario"),
        _c("archivo_resumen", "PDF resumen del temario (opcional)", "~/Documentos/resumen.pdf"),
        _c("ical_url", "Dirección secreta iCal del calendario", env="ESTUDIO_ICAL_SECRET_URL")]),
    _f("diseno3d", "Pipeline de diseño 3D (WORMHOLE)", "Solo si tienes el repositorio WORMHOLE: verifica diseños y "
       "ejecuta sus herramientas.", "«Verifica el diseño»", ["ejecutar_herramienta_wormhole", "verificar_diseno"],
       [_c("carpeta_wormhole", "Carpeta de WORMHOLE", "~/WORMHOLE")]),
]
POR_ID = {f["id"]: f for f in FUNCIONES}

GENERALES = [  # datos que no cuelgan de ninguna función
    _c("clave_gemini", "Clave de la API de Gemini (obligatoria)", env="GEMINI_API_KEY"),
    _c("clave_gemini_2", "Segunda clave de Gemini (opcional)", env="GEMINI_API_KEY_2"),
    _c("instruccion_extra", "Cómo quieres que te trate o qué debe saber (opcional)", "Llámame de tú"),
    _c("noticias_temas", "Temas de las noticias del panel, separados por comas (opcional)", "tecnología, ciencia"),
]


def _limpia(c):
    """config.json (o lo que mande el panel) reducido a lo que se entiende; lo demás se ignora."""
    c = c if isinstance(c, dict) else {}
    nombre = re.sub(r"\s+", " ", str(c.get("nombre") or "")).strip()
    nombre = nombre if re.fullmatch(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ ]{2,24}", nombre) else "Delta"
    fun = c.get("funciones") if isinstance(c.get("funciones"), dict) else {}
    datos = c.get("datos") if isinstance(c.get("datos"), dict) else {}
    claves = [x["clave"] for f in FUNCIONES for x in f["campos"] if not x["env"]] + \
             [x["clave"] for x in GENERALES if not x["env"]]
    raton = c.get("raton") if isinstance(c.get("raton"), dict) else {}
    disp = str(raton.get("dispositivo") or "")
    botones = []
    for b in raton.get("botones") or []:
        try:
            codigo = int(b["codigo"])
        except (KeyError, TypeError, ValueError):
            continue
        corta, larga = (b.get(k) if b.get(k) in ACCIONES_RATON else "nada" for k in ("corta", "larga"))
        botones.append({"codigo": codigo, "corta": corta, "larga": larga})
    return {"nombre": nombre,
            "funciones": {f["id"]: bool(fun.get(f["id"], f["activa"])) for f in FUNCIONES},
            "datos": {k: str(datos.get(k) or "").strip()[:2000] for k in claves},
            "raton": {"dispositivo": disp if disp.startswith("/dev/input/") else "", "botones": botones[:8]}}


def leer():
    """Lo guardado ahora mismo en disco (para la pantalla de configuración)."""
    try:
        return _limpia(json.loads(ARCHIVO.read_text()))
    except (OSError, ValueError):
        return _limpia({})


ACTUAL = leer()  # lo que está en marcha: los cambios se aplican al reiniciar


def nombre():
    return ACTUAL["nombre"]


def activa(id):
    return ACTUAL["funciones"].get(id, False)


def dato(clave):
    return ACTUAL["datos"].get(clave, "")


def ruta(clave):
    """La carpeta de un dato, o None si no se ha puesto."""
    v = dato(clave)
    return Path(v).expanduser() if v else None


def herramientas_apagadas():
    return {h for f in FUNCIONES if not activa(f["id"]) for h in f["herramientas"]}


def tarjetas_apagadas():
    return {f["tarjeta"] for f in FUNCIONES if f["tarjeta"] and not activa(f["id"])}


def _env():
    try:
        return ENV.read_text().splitlines()
    except OSError:
        return []


def _poner_env(var, valor):
    """Cambia o añade una variable en .env sin tocar las demás líneas."""
    valor = valor.strip()
    if not valor or re.search(r"[\s\"'$`\\]", valor):  # run.sh lo lee con la shell
        return False
    patron = re.compile(rf"^\s*(export\s+)?{re.escape(var)}=")
    lineas = _env()
    i = next((i for i, l in enumerate(lineas) if patron.match(l)), None)
    linea = f"export {var}={valor}"
    if i is None:
        lineas.append(linea)
    else:
        lineas[i] = linea
    fd = os.open(ENV, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write("\n".join(lineas) + "\n")
    return True


def guardar(c, secretos=None):
    """Escribe config.json y, si vienen, los secretos en .env (una caja vacía no borra lo que había)."""
    limpia = _limpia(c)
    ARCHIVO.write_text(json.dumps(limpia, ensure_ascii=False, indent=1) + "\n")
    permitidas = {x["env"] for x in GENERALES + [x for f in FUNCIONES for x in f["campos"]] if x["env"]}
    for var, valor in (secretos or {}).items():
        if var in permitidas and isinstance(valor, str) and valor.strip():
            _poner_env(var, valor)
    return limpia


def para_panel():
    """Todo lo que pinta la pantalla de configuración. De los secretos solo dice si están puestos."""
    puestas = {m.group(1) for l in _env() if (m := re.match(r"\s*(?:export\s+)?(\w+)=.+", l))}
    secretos = [x["env"] for x in GENERALES + [x for f in FUNCIONES for x in f["campos"]] if x["env"]]
    return {"config": leer(), "funciones": FUNCIONES, "generales": GENERALES, "acciones_raton": ACCIONES_RATON,
            "secretos": {v: v in puestas for v in secretos}, "pendiente": leer() != ACTUAL}
