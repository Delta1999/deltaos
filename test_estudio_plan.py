"""Plan de estudio (.venv/bin/python test_estudio_plan.py)
El parser iCal (repeticiones, excepciones, zonas, días enteros, canceladas), las fechas dichas de palabra,
encontrar un tema por lo dicho, el repaso espaciado y la agenda, sin tocar la base ni el calendario de verdad."""
import asyncio
import tempfile
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import estudio_plan as E

E.BD = Path(tempfile.mkdtemp()) / "e.db"
E._con = None
MAD = ZoneInfo("Europe/Madrid")

# ---------- iCal ----------
ICS = """BEGIN:VCALENDAR\r
VERSION:2.0\r
BEGIN:VEVENT\r
UID:penal@x\r
DTSTART;TZID=Europe/Madrid:20261103T170000\r
DTEND;TZID=Europe/Madrid:20261103T190000\r
RRULE:FREQ=WEEKLY;BYDAY=TU,TH;UNTIL=20261126T225959Z\r
EXDATE;TZID=Europe/Madrid:20261110T170000\r
SUMMARY:Clase de penal\\, tema 4\r
LOCATION:ProCivil\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:penal@x\r
RECURRENCE-ID;TZID=Europe/Madrid:20261112T170000\r
DTSTART;TZID=Europe/Madrid:20261113T100000\r
DTEND;TZID=Europe/Madrid:20261113T120000\r
SUMMARY:Clase de penal (movida)\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:simulacro@x\r
DTSTART:20261120T090000Z\r
DTEND:20261120T110000Z\r
SUMMARY:Simulacro\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:jornada@x\r
DTSTART;VALUE=DATE:20261121\r
DTEND;VALUE=DATE:20261123\r
SUMMARY:Jornadas\r
DESCRIPTION:una línea larga que\r
  sigue aquí\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:semanal-dia@x\r
DTSTART;VALUE=DATE:20261102\r
DTEND;VALUE=DATE:20261103\r
RRULE:FREQ=WEEKLY;UNTIL=20261116\r
SUMMARY:Entrega semanal\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:anulada@x\r
DTSTART:20261105T160000Z\r
SUMMARY:Anulada\r
STATUS:CANCELLED\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:vieja@x\r
DTSTART:20250101T100000Z\r
DTEND:20250101T110000Z\r
SUMMARY:Fuera de rango\r
END:VEVENT\r
END:VCALENDAR\r
"""
f = E.parsear_ical(ICS, date(2026, 11, 1), date(2026, 11, 30), local=MAD)
penal = [x for x in f if x[2].startswith("Clase de penal")]
assert [x[0] for x in penal] == ["2026-11-03T17:00", "2026-11-05T17:00", "2026-11-13T10:00", "2026-11-17T17:00",
                                 "2026-11-19T17:00", "2026-11-24T17:00", "2026-11-26T17:00"], penal
assert penal[0][1] == "2026-11-03T19:00" and penal[0][2] == "Clase de penal, tema 4" and penal[0][3] == "ProCivil"
assert ("2026-11-13T10:00", "2026-11-13T12:00", "Clase de penal (movida)", "") in f
assert ("2026-11-20T10:00", "2026-11-20T12:00", "Simulacro", "") in f          # UTC → hora de Madrid (+1 en noviembre)
assert ("2026-11-21", "2026-11-22", "Jornadas", "") in f                        # DTEND de día entero es exclusivo
assert [x[0] for x in f if x[2] == "Entrega semanal"] == ["2026-11-02", "2026-11-09", "2026-11-16"]
assert not [x for x in f if x[2] in ("Anulada", "Fuera de rango")]
# horario de verano: una clase semanal a las 17:00 sigue a las 17:00 tras el cambio de hora
ver = E.parsear_ical(ICS.replace("20261103T", "20261020T").replace("UNTIL=20261126T225959Z", "COUNT=4"),
                     date(2026, 10, 1), date(2026, 10, 31), local=MAD)
assert [x[0] for x in ver if x[2].startswith("Clase de penal,")] == [
    "2026-10-20T17:00", "2026-10-22T17:00", "2026-10-27T17:00", "2026-10-29T17:00"], ver

# inglés, ortografía y psicotécnicos no se apuntan
assert all(E.no_apuntar(x) for x in ("Inglés B1", "INGLES", "Ortografía", "Clase de orto", "Psicotécnicos", "psicos"))
assert not any(E.no_apuntar(x) for x in ("Clase de penal, tema 4", "Simulacro", "Constitución", "Derechos humanos"))
# grupo de mañana, clases tutor y seminarios tampoco; el de tarde y el avanzado sí
assert all(E.no_apuntar(x) for x in ("📚 T9 Derecho Procesal (1ªP Curso PRO/PRO militares - Mañana) - Jesús Rico",
                                     "📚 T1 DDHH (1ºP Curso PRO/PRO militares - mañana)", "👥 CLASE TUTOR: Configura tu planning IA",
                                     "⭐ T9.5 Seminario Estatuto de la Víctima - Paco Arriola", "⭐ 3.- Seminario Oposytores"))
assert all(E.no_apuntar(x) for x in ("📅 Presentación Planning PRO MILITARES - OCTUBRE [Curso 133] - Paco Arriola",
                                     "📅 Presentación Planning (Pro Militares - NOVIEMBRE) - Paco Arriola",
                                     "🏋🏻‍♀️ Entrenamiento y 🍏 plan nutricional OCTUBRE - Javier", "🇬🇧 Sesión informativa Curso B2 - Laura"))
assert not any(E.no_apuntar(x) for x in ("📊 GLOBAL CLASES OCTUBRE 2 - COMPLETO PAPEL + PLATAFORMA",))
assert not any(E.no_apuntar(x) for x in ("📚 T9 Derecho Procesal (1ªP Curso PRO/PRO militares - Tarde) - Jesús Rico",
                                         "📚 T9 Derecho Procesal (1ªP Curso PRO Avanzado/PRO militares) - Jesús Rico",
                                         "📚 T5 Unión Europea (Curso PRO Militares) - Andrea"))

# ---------- fechas dichas ----------
h = date(2026, 11, 6)   # viernes
assert E._dia("", h) == E._dia("hoy", h) == "2026-11-06"
assert E._dia("mañana", h) == "2026-11-07" and E._dia("pasado mañana", h) == "2026-11-08"
assert E._dia("el lunes", h) == "2026-11-09" and E._dia("viernes", h) == "2026-11-06"
assert E._dia("12/11", h) == "2026-11-12" and E._dia("2026-12-01", h) == "2026-12-01"
assert E._dia("cuando sea", h) is None
assert E._hora("9") == "09:00" and E._hora("18:30") == "18:30" and E._hora("") == ""

# ---------- temas ----------
E._sembrar()
n_temas = E._bd().execute("SELECT count(*) FROM temas").fetchone()[0]
assert n_temas == 23, n_temas
assert E.buscar_tema("4") == E.buscar_tema("tema 4") == E.buscar_tema("el cuatro") == 4
assert E.buscar_tema("uno") == 1 and E.buscar_tema("veintitres") == 23
assert E.buscar_tema("99") is None and E.buscar_tema("") is None

t = E.actualizar_tema(4, "estudiado", hoy=h)
assert t["estado"] == "estudiado" and t["fecha_repaso"] == "2026-11-07"
fechas = []
for _ in range(7):
    fechas.append(E.actualizar_tema(4, "repasado", hoy=h)["fecha_repaso"])
assert fechas == ["2026-11-09", "2026-11-13", "2026-11-21", "2026-12-06", "2027-01-05", "2027-01-05", "2027-01-05"], fechas
assert E.actualizar_tema(4, pda="0,8", hoy=h)["pda"] == 80 and E.actualizar_tema(4, pda="65", hoy=h)["pda"] == 65
assert E.actualizar_tema(4, fecha_repaso="lunes", hoy=h)["fecha_repaso"] == "2026-11-09"
for malo in ({"accion": "volar"}, {"pda": "150"}, {"fecha_repaso": "nunca"}):
    try:
        E.actualizar_tema(4, hoy=h, **malo)
        raise AssertionError(malo)
    except ValueError:
        pass

# ---------- agenda y vistas ----------
i = E.anadir_tarea("2026-11-06", "  test de penal ", "10", 4)
E.anadir_tarea("2026-11-02", "esquema del tema 2")
d = E.datos_dia("2026-11-06", h)
assert d["tareas"][0]["texto"] == "test de penal" and d["tareas"][0]["hora"] == "10:00"
assert [t["texto"] for t in d["atrasadas"]] == ["esquema del tema 2"]
assert [t["n"] for t in E.datos_dia("2026-11-09", h)["repasos"]] == [4]
E.tarea_hecha(i)
assert E.datos_dia("2026-11-06", h)["tareas"][0]["hecha"] == 1
r = asyncio.run(E.estudio_apuntar("esquema", "02/11", accion="hecha"))
assert "marcado como hecho" in r, r
assert not E.datos_dia("2026-11-06", h)["atrasadas"]
m = E.datos_mes(2026, 11)
assert m["dias"]["2026-11-06"]["tareas"] == 1 and m["dias"]["2026-11-06"]["hechas"] == 1
E._bd().execute("INSERT INTO clases VALUES('2026-11-06T17:00','2026-11-06T19:00','Clase de penal','ProCivil')")
assert "Clase de penal" in E.resumen_dia("2026-11-06")
print("ok")
