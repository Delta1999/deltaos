"""Claves de Gemini en rotación: al agotarse la cuota de una (429/402) se pasa a la siguiente.

Las claves viven en .env: GEMINI_API_KEY, GEMINI_API_KEY_2, GEMINI_API_KEY_3…
"""
import re
import threading
from pathlib import Path

from google import genai

_ENV = Path(__file__).with_name(".env")
_cerrojo = threading.Lock()
_i = 0
_clientes = {}  # un cliente por clave y nunca se sueltan: si el GC cierra uno, se cae el httpx de quien aún lo usa


def claves():
    """Las claves de .env en orden (la sin sufijo primero)."""
    try:
        t = _ENV.read_text()
    except OSError:
        return []
    ks = re.findall(r"(?m)^(?:export\s+)?GEMINI_API_KEY(?:_(\d+))?=['\"]?([^'\"\s]+)", t)
    return [k for _, k in sorted(ks, key=lambda x: int(x[0] or 1))]


def es_cuota(e):
    """429 (cuota o límite), 402 (créditos prepago agotados) o 401 (clave no válida): vale la pena probar con otra
    clave. Sin el 401, rotar a una clave mala dejaba todas las llamadas siguientes pegadas a ella."""
    return getattr(e, "code", None) in (401, 402, 429)


def rotar():
    """Pasa a la siguiente clave; devuelve su número (1-based)."""
    global _i
    with _cerrojo:
        n = len(claves())
        _i = (_i + 1) % n if n else 0
        return _i + 1


def cliente(**kw):
    """Cliente de la clave actual (api_key explícita: si no, el SDK prefiere GOOGLE_API_KEY del entorno)."""
    with _cerrojo:
        ks = claves()
        if not ks:
            raise RuntimeError("no hay GEMINI_API_KEY en .env")
        k = ks[_i % len(ks)]
        if k not in _clientes:
            _clientes[k] = genai.Client(api_key=k, **kw)
        return _clientes[k]


if __name__ == "__main__":  # comprobación: la rotación da la vuelta y es_cuota distingue los códigos
    import unittest.mock as m
    with m.patch.object(__import__(__name__), "claves", return_value=["a", "b"]):
        _i = 0
        assert rotar() == 2 and rotar() == 1
    assert es_cuota(type("E", (), {"code": 429})()) and es_cuota(type("E", (), {"code": 402})())
    assert es_cuota(type("E", (), {"code": 401})())
    assert not es_cuota(type("E", (), {"code": 503})())
    print("ok", len(claves()), "claves")
