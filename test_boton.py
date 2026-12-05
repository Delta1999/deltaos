"""El botón Armoury alterna entre dormida del todo (muda, sorda, escondida) y despierta."""
import acciones
import panel

vistas, activadas = [], []
panel.vista = vistas.append
acciones.activar = lambda: activadas.append(True)
acciones.dormir_ahora = lambda: acciones.ST.update(activo=False)
ST = acciones.ST

panel._cmd(ST, "boton")
assert ST["privacidad"] and acciones.silencio_total() and not ST["activo"] and vistas[-1] == "oculto"
panel._cmd(ST, "boton")
assert not ST["privacidad"] and not acciones.silencio_total() and vistas[-1] == "panel" and activadas
# solo privacidad (ZOOM del ratón) no cuenta como dormida: el botón la duerme del todo
ST["privacidad"] = True
panel._cmd(ST, "boton")
assert acciones.silencio_total() and vistas[-1] == "oculto"
print("OK")
