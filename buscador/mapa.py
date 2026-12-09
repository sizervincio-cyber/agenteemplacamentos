"""Funcoes puras para montar o mapa estrutural das telas SEM carregar conteudo de tabela nem segredo."""
import re
from urllib.parse import urlsplit

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
MAX_TEXTO = 60


def url_publica(url):
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}{p.path}"


def ocultar(texto, segredos=()):
    for s in sorted({s for s in segredos if s}, key=len, reverse=True):
        texto = texto.replace(s, "***")
    return _EMAIL.sub("***@***", texto)


def curto(texto):
    t = " ".join((texto or "").split())
    return t if len(t) <= MAX_TEXTO else t[: MAX_TEXTO - 1] + "…"


def extrair_rotulos(linhas, rotulos):
    """Para cada rotulo conhecido, devolve a primeira linha nao vazia logo abaixo dele (valor de card)."""
    limpas = [" ".join(l.split()) for l in linhas]
    achados = {}
    for rotulo in rotulos:
        for i, l in enumerate(limpas):
            if l.upper() == rotulo.upper():
                prox = next((x for x in limpas[i + 1:i + 4] if x), None)
                if prox and len(prox) <= 80:
                    achados[rotulo] = prox
                break
    return achados
