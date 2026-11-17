"""Modos de rendimiento del portátil (eco / normal / turbo) y ventiladores a tope, para la tarjeta Sistema del panel.

Escribe en /sys y /proc con `sudo -n` (el usuario tiene sudo sin contraseña). Solo valores de esta tabla: nada llega del panel sin pasar por ella.
El arranque lo sigue fijando cpu-thermal-tune.service (equivale a «eco+»: 15/30 W, sin turbo); aquí se cambia en caliente, no se persiste.
"""
import subprocess
from pathlib import Path

RAPL = "/sys/class/powercap/intel-rapl:0"
PSTATE = "/sys/devices/system/cpu/intel_pstate/no_turbo"
EPP = "/sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference"
FAN = Path("/proc/acpi/ibm/fan")

# (EPP, PL1 µW, PL2 µW, no_turbo) — i5-8250U, TDP 15 W
MODOS = {
    "eco":    ("power",               8_000_000, 12_000_000, 1),
    "normal": ("balance_performance", 15_000_000, 25_000_000, 1),
    "turbo":  ("performance",         20_000_000, 28_000_000, 0),
}


def _leer(p):
    try:
        return Path(p).read_text().strip()
    except OSError:
        return None


def modo_actual():
    """El modo cuyo ajuste coincide con el real; None si es otro (p. ej. el de arranque)."""
    try:
        real = (_leer(EPP), int(_leer(f"{RAPL}/constraint_0_power_limit_uw")), int(_leer(PSTATE)))
    except (TypeError, ValueError):
        return None
    for nombre, (epp, pl1, _pl2, nt) in MODOS.items():
        if real == (epp, pl1, nt):
            return nombre
    return None


def ventiladores_a_tope():
    try:
        return any(l.split()[-1] in ("full-speed", "disengaged", "7") for l in FAN.read_text().splitlines() if l.startswith("level:"))
    except (OSError, IndexError):
        return False


def estado():
    return {"modo": modo_actual(), "fan": ventiladores_a_tope(), "fan_ok": FAN.exists()}


def _root(script):
    r = subprocess.run(["sudo", "-n", "sh", "-c", script], capture_output=True, text=True, timeout=8)
    if r.returncode:
        raise OSError(r.stderr.strip() or f"sudo salió con {r.returncode}")


def aplicar_modo(modo):
    epp, pl1, pl2, nt = MODOS[modo]  # KeyError si no es uno de los tres
    _root(f"for f in /sys/devices/system/cpu/cpu*/cpufreq/energy_performance_preference; do echo {epp} > $f; done; "
          f"echo {pl1} > {RAPL}/constraint_0_power_limit_uw; echo {pl2} > {RAPL}/constraint_1_power_limit_uw; echo {nt} > {PSTATE}")


def fijar_ventiladores(a_tope):
    # thinkfan reescribe el nivel cada pocos segundos: se para mientras esté «a tope» y se arranca al soltarlo
    if a_tope:
        _root("systemctl stop thinkfan; echo level disengaged > /proc/acpi/ibm/fan")
    else:
        _root("echo level auto > /proc/acpi/ibm/fan; systemctl start thinkfan")


if __name__ == "__main__":
    assert set(MODOS) == {"eco", "normal", "turbo"}
    assert MODOS["eco"][1] < MODOS["normal"][1] < MODOS["turbo"][1]
    print(estado())
