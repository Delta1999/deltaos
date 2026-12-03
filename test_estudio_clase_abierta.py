"""clase_abierta: la clase recién abierta (solo en la sesión de Chrome) y la que está a la vista ganan al historial viejo."""
import os
import tempfile
import time
from pathlib import Path

import estudio_clase as e

# el perfil que se lee es el del Chrome que hay instalado (flatpak en Bazzite)
if (Path.home() / ".var/app/com.google.Chrome").is_dir():
    assert list(e.CHROME.glob("*/History")), e.CHROME

d = Path(tempfile.mkdtemp())
(d / "Default/Sessions").mkdir(parents=True)
e.CHROME = d
e._en_historial = lambda: [("https://app.procivil.es/content/video/111?title=Vieja%20T1", time.time() - 3600)]
(d / "Default/Sessions/Session_1").write_bytes(
    b"\x00\x01https://app.procivil.es/content/video/222?title=Nueva%20T2%20-%20Paco%20Arriola\x00\x02junk")
e._ventanas = lambda: []
assert e.clase_abierta() == ("https://app.procivil.es/content/video/222?title=Nueva%20T2%20-%20Paco%20Arriola",
                             "Nueva T2 - Paco Arriola")
e._ventanas = lambda: ["Vieja T1 - Google Chrome"]  # la que se ve manda aunque sea más vieja
os.utime(d / "Default/Sessions/Session_1", (time.time(),) * 2)
assert e.clase_abierta()[0].endswith("/111?title=Vieja%20T1")
e._en_historial = lambda: []
(d / "Default/Sessions/Session_1").write_bytes(b"nada")
assert e.clase_abierta() is None
print("ok")
