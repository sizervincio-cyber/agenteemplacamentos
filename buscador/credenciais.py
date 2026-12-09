"""Credenciais so de arquivo, nunca de argumento, variavel exportada ou chat. O arquivo e lido como texto puro
(sem shell), precisa ter permissao 600 e nenhuma mensagem de erro repete valor algum."""
import os
import stat
from pathlib import Path

URL_PADRAO = "https://bi-scania.com.br/dashboard-truck"
ARQUIVO_PADRAO = "/segredos/bi.env"


class ErroCredenciais(Exception):
    pass


def carregar_credenciais(caminho=ARQUIVO_PADRAO):
    p = Path(caminho)
    if not p.is_file():
        raise ErroCredenciais(f"arquivo de credenciais ausente: {p}")
    if os.stat(p).st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise ErroCredenciais(f"{p} esta legivel por outros usuarios; ajuste a permissao para 600 (chmod 600)")
    valores = {}
    for linha in p.read_text(encoding="utf-8").splitlines():
        if not linha.strip() or linha.lstrip().startswith("#") or "=" not in linha:
            continue
        chave, _, valor = linha.partition("=")
        valores[chave.strip()] = valor
    faltando = [k for k in ("BI_USUARIO", "BI_SENHA") if not valores.get(k)]
    if faltando:
        raise ErroCredenciais("faltam no arquivo de credenciais: " + ", ".join(faltando))
    return {"usuario": valores["BI_USUARIO"], "senha": valores["BI_SENHA"],
            "url": valores.get("BI_URL") or URL_PADRAO}
