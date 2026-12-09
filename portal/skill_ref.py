"""Carrega a skill vendorizada SEM modifica-la e sem gravar bytecode dentro de skill/.

Reutilizamos as funcoes publicas de leitura (status, verificar) em vez de reimplementa-las.
"""
import sys
import types
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / "skill" / "atualizar-emplacamentos" / "scripts" / "base_emplacamentos.py"
_cache = None


def carregar_skill():
    global _cache
    if _cache is None:
        mod = types.ModuleType("base_emplacamentos_skill")
        mod.__file__ = str(SCRIPT)
        codigo = compile(SCRIPT.read_text(encoding="utf-8"), str(SCRIPT), "exec")
        sys.modules.setdefault("base_emplacamentos_skill", mod)
        exec(codigo, mod.__dict__)
        _cache = mod
    return _cache
