#!/usr/bin/env python3
"""Confere que a skill vendorizada em skill/ continua identica, byte a byte.

Uso: python scripts/verificar_skill.py
Saida 0 = ok. Saida 1 = arquivo alterado, faltando ou sobrando.
A skill NAO deve ser editada aqui: mudancas viram proposta por escrito.
"""
import hashlib
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PASTA = RAIZ / "skill"
ARQUIVO_HASHES = PASTA / "HASHES.sha256"
IGNORAR = {"__pycache__", ".pytest_cache"}


def ler_esperados(arquivo=ARQUIVO_HASHES):
    esperados = {}
    for linha in Path(arquivo).read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#"):
            continue
        h, _, caminho = linha.partition("  ")
        esperados[caminho.strip()] = h.strip().lower()
    return esperados


def sha256(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(65536), b""):
            h.update(bloco)
    return h.hexdigest()


def arquivos_da_skill(pasta=PASTA):
    achados = set()
    for p in Path(pasta).rglob("*"):
        if p.is_file() and not (set(p.relative_to(pasta).parts) & IGNORAR) and p.name != "HASHES.sha256":
            achados.add(p.relative_to(pasta).as_posix())
    return achados


def verificar(pasta=PASTA, arquivo_hashes=ARQUIVO_HASHES):
    esperados = ler_esperados(arquivo_hashes)
    problemas = []
    for caminho, esperado in sorted(esperados.items()):
        alvo = Path(pasta) / caminho
        if not alvo.is_file():
            problemas.append(f"FALTANDO: {caminho}")
        elif sha256(alvo) != esperado:
            problemas.append(f"ALTERADO: {caminho}")
    for extra in sorted(arquivos_da_skill(pasta) - set(esperados)):
        problemas.append(f"NAO REGISTRADO: {extra}")
    return problemas


def main():
    problemas = verificar()
    if problemas:
        print("Skill vendorizada NAO confere:")
        for p in problemas:
            print(" -", p)
        return 1
    print(f"OK: {len(ler_esperados())} arquivos da skill identicos aos hashes registrados.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
