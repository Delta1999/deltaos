"""Panel personalizable: ocultar/mover/perfiles/horario, sin tocar disposicion.json real."""
import disposicion as D

D.ARCHIVO = D.Path("/tmp/_disp_test.json")
D.ARCHIVO.unlink(missing_ok=True)
D._cache[:] = [None, {}]

e = D.efectiva("12:00")
assert e["ocultas"] == [] and e["orden"] == list(D.TARJETAS) and e["perfil"] == "", e
assert D.orden("ocultar clima").startswith("Hecho")
assert D.efectiva("12:00")["ocultas"] == ["clima"]
assert D.orden("ocultar tiempo").startswith("Hecho")  # alias, sin duplicar
assert D.efectiva("12:00")["ocultas"] == ["clima"]
assert D.orden("mover imp 1").startswith("Hecho") and D.efectiva("12:00")["orden"][0] == "imp"
assert D.orden("mover imp 9").startswith("Error") and D.orden("ocultar nada").startswith("Error")
assert D.orden("guardar_perfil noche").startswith("Hecho")
assert D.orden("restablecer").startswith("Hecho") and D.efectiva("12:00")["ocultas"] == []
assert D.orden("horario noche 22:00-07:00").startswith("Hecho")
assert D.efectiva("23:30")["perfil"] == "noche" and D.efectiva("23:30")["ocultas"] == ["clima"]  # cruza la medianoche
assert D.efectiva("03:00")["perfil"] == "noche" and D.efectiva("12:00")["perfil"] == ""
assert D.orden("horario fantasma 1:00-2:00").startswith("Error") and D.orden("horario noche mal").startswith("Error")
assert D.orden("usar_perfil").startswith("Hecho") and D.efectiva("12:00")["perfil"] == ""
assert D.orden("usar_perfil noche").startswith("Hecho") and D.efectiva("12:00")["perfil"] == "noche"
assert D.orden("borrar_perfil noche").startswith("Hecho") and D.efectiva("23:30")["perfil"] == ""
assert D.orden("baila").startswith("Error")
assert D._limpia({"orden": ["clima", "x", "clima"], "ocultas": ["x", "sis"]}) == {"ocultas": ["sis"], "orden": ["clima", "hero", "frases", "imp", "agenda", "sis"]}
D.ARCHIVO.unlink(missing_ok=True)
print("test_disposicion OK")
