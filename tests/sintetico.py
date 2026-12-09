"""Dados SINTETICOS para testes. Nada aqui vem da fonte real.

Todo registro e ficticio: chassi comeca com SINT, placa com SIN, marcas sao "Marca Alfa/Beta/Gama".
A base e criada pela PROPRIA skill (base_emplacamentos.atualizar), em diretorio temporario,
para o portal ser testado contra o formato real do banco, nao contra uma imitacao.
"""
import datetime as dt
import random
from pathlib import Path

import openpyxl

from portal.skill_ref import carregar_skill

CABECALHO = ["CHASSI", "PLACA", "MARCA", "MODELO", "DATA EMPLACAMENTO", "UF", "MUNICIPIO", "PROPRIETARIO"]
MARCAS = ["Marca Alfa", "Marca Alfa", "Marca Alfa", "Marca Beta", "Marca Beta", "Marca Gama"]
UFS = ["SP", "MG", "PR", "RS", "GO"]


def linha_sintetica(i):
    marca = MARCAS[i % len(MARCAS)]
    uf = UFS[i % len(UFS)]
    return {
        "CHASSI": f"SINT{i:013d}",
        "PLACA": f"SIN{i % 10}A{i:02d}"[:7],
        "MARCA": marca,
        "MODELO": f"Modelo {marca[-1]}{i % 3 + 1}",
        "DATA EMPLACAMENTO": dt.date(2026, 8, 1) + dt.timedelta(days=i * 2),
        "UF": uf,
        "MUNICIPIO": f"Cidade {uf}-{i % 2 + 1}",
        "PROPRIETARIO": f"Proprietario Ficticio {i}",
    }


def gerar_xlsx(caminho, linhas, cabecalho=None):
    cabecalho = cabecalho or CABECALHO
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["DADOS SINTETICOS PARA TESTE"])
    ws.append(cabecalho)
    for l in linhas:
        ws.append([l.get(c, "") for c in cabecalho])
    wb.save(caminho)
    return Path(caminho)


T1 = dt.datetime(2026, 12, 1, 10, 0, 0)
T2 = dt.datetime(2026, 12, 8, 10, 0, 0)


def criar_base(dados_dir, segunda_carga=True, cabecalho=None, n_inicial=60):
    """Cria dados/emplacamentos.db com a skill. Devolve metadados do que foi carregado."""
    skill = carregar_skill()
    dados = Path(dados_dir)
    dados.mkdir(parents=True, exist_ok=True)
    random.seed(7)
    base = [linha_sintetica(i) for i in range(1, n_inicial + 1)]
    arq1 = gerar_xlsx(dados.parent / "sint_carga1.xlsx", base, cabecalho)
    skill.atualizar(dados, [arq1], esperado=len(base), fonte_atualizada="01/12/2026",
                    periodo="01/08/2026 a 01/12/2026", agora=T1)
    meta = {"dados": dados, "total_inicial": len(base), "total": len(base), "novos": 0,
            "chave_alterada": None}
    if segunda_carga:
        novos = [linha_sintetica(i) for i in range(n_inicial + 1, n_inicial + 6)]
        alterada = dict(base[9])
        alterada["MUNICIPIO"] = "Cidade Corrigida"
        carga2 = base[:9] + [alterada] + base[10:] + novos
        arq2 = gerar_xlsx(dados.parent / "sint_carga2.xlsx", carga2, cabecalho)
        skill.atualizar(dados, [arq2], esperado=len(carga2), fonte_atualizada="08/12/2026",
                        periodo="01/08/2026 a 08/12/2026", agora=T2)
        meta.update(total=len(carga2), novos=len(novos), chave_alterada=alterada["CHASSI"],
                    municipio_antes=base[9]["MUNICIPIO"])
    return meta
