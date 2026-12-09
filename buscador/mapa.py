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


# ---------------------------------------------------------------- cards da tela EXPORTAR EXCEL

_RX_QTD = re.compile(r"QUANTIDADE DE REGISTROS\s*:?\s*([\d.\s]*\d)", re.I)
_RX_FONTE = re.compile(r"[ÚU]LTIMA ATUALIZA[ÇC][ÃA]O\w*\s*:?\s*(\d{2}/\d{2}/\d{4})", re.I)
_RX_PERIODO = re.compile(r"PER[ÍI]ODO SELECIONADO\s*:?\s*([^\n]+)", re.I)
_RX_PREFILTRO = re.compile(r"Pr[ée]-?Filtros[^:\n]*:\s*([^\n]+)", re.I)
_RX_CHASSIS = re.compile(r"Chassis Enriquecidos\s*:?\s*\n?\s*(\S+)", re.I)
_FILTROS_ESPERADOS = ("apenas pj e pf", "caminhao", "segmentos pesados e semi-pesados")


def _sem_acento(t):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


def ler_cartoes(textos):
    """Extrai dos textos dos cards: esperado (int), fonte_atualizada, periodo, prefiltros, chassis_enriquecidos.
    Campo nao encontrado simplesmente nao entra no resultado."""
    achados = {}
    for t in textos:
        for chave, rx in (("esperado", _RX_QTD), ("fonte_atualizada", _RX_FONTE), ("periodo", _RX_PERIODO),
                          ("prefiltros", _RX_PREFILTRO), ("chassis_enriquecidos", _RX_CHASSIS)):
            m = rx.search(t or "")
            if m and chave not in achados:
                v = m.group(1).strip()
                achados[chave] = int(re.sub(r"\D", "", v)) if chave == "esperado" else v
    return achados


def validar_cartoes(c):
    """None se pode exportar; senao (categoria, motivo). Pre-filtro diferente mistura recortes e contamina a base."""
    faltam = [k for k in ("esperado", "fonte_atualizada", "periodo", "prefiltros", "chassis_enriquecidos") if k not in c]
    if faltam:
        return "leitura", "nao li na pagina: " + ", ".join(faltam)
    filtros = _sem_acento(c["prefiltros"]).lower()
    if not all(f in filtros for f in _FILTROS_ESPERADOS):
        return "prefiltro_diferente", "pre-filtros diferentes do esperado: " + curto(c["prefiltros"])
    if _sem_acento(c["chassis_enriquecidos"]).upper() != "SIM":
        return "prefiltro_diferente", "Chassis Enriquecidos = " + curto(c["chassis_enriquecidos"])
    return None
