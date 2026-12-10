"""Base SINTETICA com o CABECALHO REAL do export do BI (49 colunas). Nada aqui vem da fonte real.

Feita para provar o motor analitico contra uma contagem independente (oraculo em Python puro):
- marcas e empresas ficticias; CNPJs ficticios com DV valido (gerados), um CNPJ com DV errado;
- mesma raiz com matriz e filial e duas grafias de razao social; orgao publico com varias unidades;
- pessoa fisica (nome tem de continuar protegido); segmento fora do padrao ("LEVES") e segmento vazio;
- municipios homonimos em UFs diferentes (PALMAS-TO e PALMAS-PR), grafia com e sem acento;
- modelos com configuracoes diferentes que nao podem ser fundidos (NX 540 6X4 x NX540 6X2);
- emplacamentos em 2025 e 2026 para comparar periodos; compra em lote (varios no mesmo dia).
"""
import datetime as dt
import random
from pathlib import Path

from portal.skill_ref import carregar_skill
from tests.sintetico import gerar_xlsx

CABECALHO_REAL = [
    "DATA EMPLACAMENTO", "CHASSI", "PLACA", "COD MODELO", "MODELO", "MARCA", "SEGMENTO", "SUBSEGMENTO", "TRAÇÃO",
    "POTÊNCIA", "MOTORIZAÇÃO", "COMBUSTIVEL", "CNPJ CONCESSIONARIO EMPLACAMENTO", "CONCESSIONARIO EMPLACAMENTO",
    "COD MUNICIPIO EMPLACAMENTO", "MUNICIPIO EMPLACAMENTO", "ESTADO EMPLACAMENTO", "CONCESSÃO SCANIA", "CASA SCANIA",
    "ANO FABRICACAO", "ANO MODELO", "TIPO PESSOA", "CNPJ EMPRESA", "NOME EMPRESA", "CLASSIFICAÇÃO SCANIA",
    "EMPRESA MATRIZ-FILIAL", "DATA ABERTURA RF", "CNAE RF", "ATIVIDADE ECONOMICA", "CNAE AGRUPADO", "LOG DESCRICAO",
    "LOG NUMERO", "LOG COMPLEMENTO", "LOG BAIRRO", "LOG CIDADE", "LOG ESTADO", "LOG CEP", "DDD1", "TELEFONE1", "DDD2",
    "TELEFONE2", "DDD CELULAR1", "CELULAR1", "CIDADE (MATRIZ)", "UF (MATRIZ)",
]


def cnpj_valido(base12):
    """Completa 12 digitos com os 2 DV (modulo 11)."""
    v = [int(c) for c in base12]
    for pesos in ((5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2), (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)):
        r = sum(a * b for a, b in zip(v, pesos)) % 11
        v.append(0 if r < 2 else 11 - r)
    return "".join(map(str, v))


RAIZ_ALFA, RAIZ_BETA, RAIZ_GAMA, RAIZ_ORGAO = "11222333", "22333444", "33444555", "44555666"
EMPRESAS = {
    # chave: (cnpj14, nome, matriz_filial, municipio matriz, uf matriz, cnae, atividade, agrupado)
    "alfa_matriz": (cnpj_valido(RAIZ_ALFA + "0001"), "TRANSPORTES ALFA LTDA", "MATRIZ", "GOIANIA", "GO",
                    "4930202", "TRANSPORTE RODOVIARIO DE CARGA", "TRANSPORTE"),
    "alfa_filial": (cnpj_valido(RAIZ_ALFA + "0002"), "TRANSP. ALFA LTDA", "FILIAL", "GOIANIA", "GO",
                    "4930202", "TRANSPORTE RODOVIARIO DE CARGA", "TRANSPORTE"),
    "beta": (cnpj_valido(RAIZ_BETA + "0001"), "BETA LOGISTICA S/A", "MATRIZ", "BRASILIA", "DF",
             "5211701", "ARMAZENS GERAIS", "LOGISTICA"),
    "beta_grafia": (cnpj_valido(RAIZ_BETA + "0001"), "BETA LOGISTICA S.A.", "MATRIZ", "BRASILIA", "DF",
                    "5211701", "ARMAZENS GERAIS", "LOGISTICA"),
    "gama": (cnpj_valido(RAIZ_GAMA + "0001"), "GAMA AGRO LTDA", "MATRIZ", "RIO VERDE", "GO",
             "0115600", "CULTIVO DE SOJA", "AGRONEGOCIO"),
    "orgao_a": (cnpj_valido(RAIZ_ORGAO + "0101"), "ORGAO FEDERAL EXEMPLO", "FILIAL", "BRASILIA", "DF",
                "8411600", "ADMINISTRACAO PUBLICA EM GERAL", "PUBLICO"),
    "orgao_b": (cnpj_valido(RAIZ_ORGAO + "0202"), "ORGAO FEDERAL EXEMPLO", "FILIAL", "BRASILIA", "DF",
                "8411600", "ADMINISTRACAO PUBLICA EM GERAL", "PUBLICO"),
    "cnpj_ruim": ("55666777000100", "DELTA FRETES LTDA", "MATRIZ", "PALMAS", "TO",
                  "4930202", "TRANSPORTE RODOVIARIO DE CARGA", "TRANSPORTE"),
}
CNPJ_RUIM = EMPRESAS["cnpj_ruim"][0]
PF_NOME = "FULANO FICTICIO DA SILVA"

MODELOS = [  # (marca, cod, modelo, segmento, subsegmento, tracao)
    ("MARCA NORTE", "N540A", "NX 540 6X4", "PESADOS", "RODOVIARIO", "6X4"),
    ("MARCA NORTE", "N540B", "NX540 6X2", "PESADOS", "RODOVIARIO", "6X2"),
    ("MARCA SUL", "S2653", "TR 2653S", "PESADOS", "VOCACIONAL", "6X4"),
    ("MARCA SUL", "S1719", "TR 1719", "SEMIPESADOS", "DISTRIBUICAO", "4X2"),
    ("MARCA LESTE", "L560", "ZR 560", "PESADOS", "RODOVIARIO", "6X4"),
    ("MARCA LESTE", "L2430", "ZR 24.300", "SEMIPESADOS", "RODOVIARIO", "6X2"),
    ("MARCA OESTE", "O0917", "OX 9.170", "LEVES", "URBANO", "4X2"),
]
MUNICIPIOS = [("5208707", "GOIÂNIA", "GO"), ("5201405", "APARECIDA DE GOIÂNIA", "GO"), ("5300108", "BRASÍLIA", "DF"),
              ("1721000", "PALMAS", "TO"), ("4117602", "PALMAS", "PR")]
CONCESSIONARIAS = [(cnpj_valido("66777888" + "0001"), "CONCESSIONARIA CENTRAL LTDA"),
                   (cnpj_valido("77888999" + "0001"), "DISTRIBUIDORA PLANALTO S/A")]

# (empresa, modelo_idx, municipio_idx, data, quantidade) - roteiro explicito: o oraculo le daqui
ROTEIRO = [
    ("alfa_matriz", 0, 0, dt.date(2025, 3, 10), 3), ("alfa_matriz", 0, 0, dt.date(2026, 2, 5), 4),
    ("alfa_filial", 1, 1, dt.date(2026, 5, 20), 2), ("alfa_matriz", 4, 0, dt.date(2026, 9, 1), 3),
    ("beta", 3, 2, dt.date(2026, 1, 15), 5), ("beta_grafia", 5, 2, dt.date(2026, 6, 10), 2),
    ("beta", 3, 2, dt.date(2025, 6, 10), 2),
    ("gama", 2, 0, dt.date(2026, 3, 3), 2), ("gama", 2, 0, dt.date(2026, 10, 3), 2),
    ("gama", 6, 1, dt.date(2026, 4, 4), 1),
    ("orgao_a", 3, 2, dt.date(2026, 7, 7), 4), ("orgao_b", 3, 2, dt.date(2026, 8, 8), 3),
    ("cnpj_ruim", 4, 3, dt.date(2026, 11, 11), 2), ("cnpj_ruim", 5, 4, dt.date(2026, 11, 12), 1),
    ("PF", 1, 3, dt.date(2026, 4, 1), 1), ("PF", 1, 3, dt.date(2025, 4, 1), 1),
    ("alfa_matriz", 0, 0, dt.date(2026, 12, 1), 1),
]


def linhas_bi():
    random.seed(11)
    linhas, n = [], 0
    for emp, mi, mu, data, qtd in ROTEIRO:
        marca, cod, modelo, seg, sub, tracao = MODELOS[mi]
        cod_mun, mun, uf = MUNICIPIOS[mu]
        for _ in range(qtd):
            n += 1
            conc = CONCESSIONARIAS[n % 2]
            if emp == "PF":
                pj = {"TIPO PESSOA": "FISICA", "CNPJ EMPRESA": "", "NOME EMPRESA": PF_NOME,
                      "EMPRESA MATRIZ-FILIAL": "", "CIDADE (MATRIZ)": "", "UF (MATRIZ)": ""}
            else:
                c14, nome, mf, cm, um, cnae, ativ, agr = EMPRESAS[emp]
                pj = {"TIPO PESSOA": "JURIDICA", "CNPJ EMPRESA": c14, "NOME EMPRESA": nome,
                      "EMPRESA MATRIZ-FILIAL": mf, "CIDADE (MATRIZ)": cm, "UF (MATRIZ)": um, "CNAE RF": cnae,
                      "ATIVIDADE ECONOMICA": ativ, "CNAE AGRUPADO": agr, "DATA ABERTURA RF": "2001-05-04"}
            linhas.append({
                "DATA EMPLACAMENTO": data, "CHASSI": f"9SINT{n:012d}", "PLACA": f"SIN{n:04d}",
                "COD MODELO": cod, "MODELO": modelo, "MARCA": marca, "SEGMENTO": seg, "SUBSEGMENTO": sub,
                "TRAÇÃO": tracao, "POTÊNCIA": "540", "MOTORIZAÇÃO": "DIESEL 13L", "COMBUSTIVEL": "DIESEL",
                "CNPJ CONCESSIONARIO EMPLACAMENTO": conc[0], "CONCESSIONARIO EMPLACAMENTO": conc[1],
                "COD MUNICIPIO EMPLACAMENTO": cod_mun, "MUNICIPIO EMPLACAMENTO": mun, "ESTADO EMPLACAMENTO": uf,
                "CONCESSÃO SCANIA": "X", "CASA SCANIA": "Y", "CLASSIFICAÇÃO SCANIA": "Z",
                "ANO FABRICACAO": str(data.year), "ANO MODELO": str(data.year + 1),
                "LOG DESCRICAO": "RUA FICTICIA", "LOG NUMERO": str(n), "LOG BAIRRO": "CENTRO",
                "LOG CIDADE": "GOIANIA", "LOG ESTADO": "GO", "LOG CEP": "74000000",
                "DDD1": "62", "TELEFONE1": f"3000{n:04d}", "DDD CELULAR1": "62", "CELULAR1": f"99000{n:04d}", **pj,
            })
    # um registro sem segmento (classificacao ausente na fonte)
    sem = dict(linhas[-1])
    sem.update({"CHASSI": "9SINTSEMSEGMENT01", "PLACA": "SINX999", "SEGMENTO": "", "SUBSEGMENTO": "",
                "DATA EMPLACAMENTO": dt.date(2026, 12, 2)})
    linhas.append(sem)
    return linhas


def pf_sem_nome(qtd, uf_linha_modelo=None):
    """Pessoas fisicas como o BI real entrega: sem nome e sem CNPJ (cada uma e um comprador desconhecido)."""
    base = next(l for l in linhas_bi() if l["TIPO PESSOA"] == "FISICA")
    extras = []
    for i in range(qtd):
        l = dict(base)
        l.update({"NOME EMPRESA": "", "CHASSI": f"9SINTPFSEMNOME{i:03d}", "PLACA": f"PFS{i:04d}",
                  "DATA EMPLACAMENTO": dt.date(2026, 5, 1 + i)})
        extras.append(l)
    return extras


def criar_base_bi(dados_dir, extras=()):
    skill = carregar_skill()
    dados = Path(dados_dir)
    dados.mkdir(parents=True, exist_ok=True)
    linhas = linhas_bi() + list(extras)
    arq = gerar_xlsx(dados.parent / "sint_bi.xlsx", linhas, CABECALHO_REAL)
    skill.atualizar(dados, [arq], esperado=len(linhas), fonte_atualizada="03/12/2026",
                    periodo="01/08/2021 a 03/12/2026", agora=dt.datetime(2026, 12, 4, 8, 30))
    return {"dados": dados, "linhas": linhas}
