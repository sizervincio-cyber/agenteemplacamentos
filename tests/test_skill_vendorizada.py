"""F0: a skill vendorizada nao pode ter sido alterada, e os testes dela continuam passando."""
import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SKILL = RAIZ / "skill" / "atualizar-emplacamentos"


def _carregar_verificador():
    spec = importlib.util.spec_from_file_location("verificar_skill", RAIZ / "scripts" / "verificar_skill.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_hashes_da_skill_conferem():
    v = _carregar_verificador()
    assert v.verificar() == []


def test_verificador_detecta_arquivo_alterado(tmp_path):
    v = _carregar_verificador()
    copia = tmp_path / "skill"
    shutil.copytree(RAIZ / "skill", copia, ignore=shutil.ignore_patterns("__pycache__"))
    alvo = copia / "atualizar-emplacamentos" / "scripts" / "base_emplacamentos.py"
    alvo.write_bytes(alvo.read_bytes() + b"\n# adulterado\n")
    problemas = v.verificar(copia, copia / "HASHES.sha256")
    assert any("ALTERADO" in p and "base_emplacamentos.py" in p for p in problemas)


def test_verificador_detecta_arquivo_faltando_e_extra(tmp_path):
    v = _carregar_verificador()
    copia = tmp_path / "skill"
    shutil.copytree(RAIZ / "skill", copia, ignore=shutil.ignore_patterns("__pycache__"))
    (copia / "atualizar-emplacamentos" / "SKILL.md").unlink()
    (copia / "atualizar-emplacamentos" / "intruso.py").write_text("print('x')")
    problemas = v.verificar(copia, copia / "HASHES.sha256")
    assert any("FALTANDO" in p and "SKILL.md" in p for p in problemas)
    assert any("NAO REGISTRADO" in p and "intruso.py" in p for p in problemas)


def test_baseline_41_testes_da_skill_passam(tmp_path):
    """Roda os testes da propria skill numa COPIA (nao suja o repositorio)."""
    copia = tmp_path / "skill_copia"
    shutil.copytree(SKILL, copia, ignore=shutil.ignore_patterns("__pycache__"))
    r = subprocess.run(
        [sys.executable, "-I", "-m", "pytest", "-q", "-p", "no:cacheprovider",
         str(copia / "scripts" / "test_base_emplacamentos.py")],
        capture_output=True, text=True, cwd=tmp_path, timeout=300)
    saida = r.stdout + r.stderr
    assert r.returncode == 0, saida
    assert re.search(r"\b41 passed\b", saida), saida
