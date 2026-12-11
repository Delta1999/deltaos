"""Configuración: núcleo por defecto, limpieza de datos y secretos en .env (.venv/bin/python test_config.py)"""
import tempfile
from pathlib import Path

import config

t = Path(tempfile.mkdtemp())
config.ARCHIVO, config.ENV = t / "config.json", t / ".env"

c = config.leer()
assert c["nombre"] == "Delta" and c["funciones"]["pc"] and not c["funciones"]["impresora"], c
c = config.guardar({"nombre": "  Jarvis  ", "funciones": {"impresora": True}, "datos": {"moonraker_url": " http://x ", "otra": "no"},
                    "raton": {"dispositivo": "/etc/passwd", "botones": [{"codigo": "125", "corta": "escuchar", "larga": "rm"}, {}]}},
                   {"GEMINI_API_KEY": "abc123", "PATH": "no", "GEMINI_API_KEY_2": "con espacios"})
assert c["nombre"] == "Jarvis" and c["funciones"]["impresora"] and c["datos"]["moonraker_url"] == "http://x"
assert "otra" not in c["datos"] and c["raton"] == {"dispositivo": "", "botones": [{"codigo": 125, "corta": "escuchar", "larga": "nada"}]}
assert config.ENV.read_text() == "export GEMINI_API_KEY=abc123\n" and config.ENV.stat().st_mode & 0o777 == 0o600
config.ENV.write_text("OTRA=1\nGEMINI_API_KEY=vieja\n")
config.guardar(c, {"GEMINI_API_KEY": "nueva", "GEMINI_API_KEY_2": ""})
assert config.ENV.read_text() == "OTRA=1\nexport GEMINI_API_KEY=nueva\n"
p = config.para_panel()
assert p["secretos"]["GEMINI_API_KEY"] is True and "nueva" not in str(p)
assert config.guardar({"nombre": "<script>"})["nombre"] == "Delta"
print("OK: configuración")
