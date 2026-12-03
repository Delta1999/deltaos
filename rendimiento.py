"""Modos de rendimiento del portátil (eco / normal / turbo) y ventiladores a tope, para la tarjeta Sistema del panel y el deck.

ROG Ally: el modo es un perfil de asusd (`asusctl`, sin root) y los ventiladores se fijan en el hwmon «asus»
con `sudo -n` (el usuario tiene sudo sin contraseña). Solo valores de estas tablas: nada llega del panel sin pasar por ellas.
"""
import subprocess
from pathlib import Path

PERFIL = Path("/sys/firmware/acpi/platform_profile")
HWMON = Path("/sys/class/hwmon")
# modo del panel -> (perfil de asusctl, lo que se lee en platform_profile)
MODOS = {"eco": ("Quiet", "quiet"), "normal": ("Balanced", "balanced"), "turbo": ("Performance", "performance")}


def _leer(p):
    try:
        return Path(p).read_text().strip()
    except OSError:
        return None


def ventilador():
    """Carpeta hwmon del ventilador de la Ally, o None si este equipo no la tiene."""
    return next((h for h in HWMON.glob("hwmon*") if _leer(h / "name") == "asus" and (h / "pwm1_enable").exists()), None)


def modo_actual():
    """El modo cuyo perfil coincide con el real; None si es otro."""
    real = _leer(PERFIL)
    return next((m for m, (_, p) in MODOS.items() if p == real), None)


def ventiladores_a_tope():
    h = ventilador()
    return bool(h) and _leer(h / "pwm1_enable") == "0"


def estado():
    return {"modo": modo_actual(), "fan": ventiladores_a_tope(), "fan_ok": ventilador() is not None}


def _orden(argv):
    r = subprocess.run(argv, capture_output=True, text=True, timeout=8)
    if r.returncode:
        raise OSError(r.stderr.strip() or f"{argv[0]} salió con {r.returncode}")


def aplicar_modo(modo):
    _orden(["asusctl", "profile", "set", MODOS[modo][0]])  # KeyError si no es uno de los tres


def fijar_ventiladores(a_tope):
    h = ventilador()
    if not h:
        raise OSError("este equipo no tiene control de ventilador")
    # asus-wmi: 0 = a tope, 2 = automático (pwm2_enable da error de E/S en la Ally: no se toca)
    _orden(["sudo", "-n", "sh", "-c", f"echo {0 if a_tope else 2} > {h}/pwm1_enable"])


if __name__ == "__main__":
    assert set(MODOS) == {"eco", "normal", "turbo"}
    print(estado())
