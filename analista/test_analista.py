"""Comprobación de los umbrales del veredicto. Ejecutar: python3 test_analista.py"""
from analista import veredicto, puntuar, aprender, media_de
import sqlite3

# digno: neto >= 25 € y >= 30 % del precio, inversión <= 300
assert veredicto(40, 100, 10, "alta") == ("digno", 50)
# mismo caso pero con confianza baja -> solo para mirar
assert veredicto(40, 100, 10, "baja")[0] == "mirar"
# beneficio justo, bajo el 30 % -> para mirar (>= 15 €)
assert veredicto(100, 120, 0, "alta")[0] == "mirar"
# beneficio < 15 € -> descartar
assert veredicto(50, 60, 0, "alta")[0] == "descartar"
# inversión por encima de 300 € nunca es digno ni mirar
assert veredicto(280, 500, 30, "alta")[0] == "descartar"
# sin precio de reventa -> descartar
assert veredicto(30, 0, 0, "alta")[0] == "descartar"
# puntuación 0-100
assert puntuar(40, 100, 10, "alta", True, 80) >= 80          # chollo claro
assert puntuar(100, 90, 0, "alta") == 0                      # sin margen -> 0
assert puntuar(30, 0, 0, "alta") == 0                        # sin reventa -> 0
assert puntuar(40, 100, 10, "alta", False) <= 25             # el modelo no lo compraría
assert puntuar(280, 600, 30, "alta") <= 40                   # inversión por encima del tope
assert puntuar(40, 100, 10, "alta") > puntuar(40, 100, 10, "baja")
# precio medio incremental
db = sqlite3.connect(":memory:")
db.execute("CREATE TABLE precios(clave TEXT PRIMARY KEY, n INT, media REAL, m2 REAL)")
for p in (10, 20, 30):
    aprender(db, "x", p)
assert media_de(db, "x") == (20.0, 3)
print("OK")

# Bot enfocado: las categorías foco_* se analizan y no hay filtro de texto residual
import analista as _a
assert {"foco_macbook", "foco_imac", "foco_bambu_a1"} <= _a.INFRAVALORADO and not _a.FILTROS_TEXTO
assert "pantalla" in _a.SIS2 and "pantalla" in _a.SIS1
print("OK foco")
