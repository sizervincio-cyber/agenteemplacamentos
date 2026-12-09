#!/usr/bin/env python3
"""Gera o hash PBKDF2 da senha do portal (para PORTAL_SENHA_HASH).

A senha e pedida no terminal (nao aparece na tela nem no historico do shell).
Uso: export PORTAL_SENHA_HASH="$(python scripts/gerar_senha.py)"
"""
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from portal.seguranca import gerar_hash_senha  # noqa: E402

MINIMO = 12


def main():
    s1 = getpass.getpass("Nova senha do portal: ", stream=sys.stderr)
    if len(s1) < MINIMO:
        print(f"A senha precisa ter pelo menos {MINIMO} caracteres.", file=sys.stderr)
        return 1
    if getpass.getpass("Repita a senha: ", stream=sys.stderr) != s1:
        print("As senhas nao conferem.", file=sys.stderr)
        return 1
    print(gerar_hash_senha(s1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
