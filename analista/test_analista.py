"""Comprobación de los umbrales del veredicto. Ejecutar: python3 test_analista.py"""
from analista import veredicto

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
print("OK")
