"""Benchmark do motor analitico em escala de producao (dados SINTETICOS com o cabecalho real do BI).

    python scripts/benchmark_mcp.py [n_registros]

Compara, no servidor (sem rede e sem o tempo do ChatGPT):
  ANTES  : o caminho do incidente: paginar buscar_emplacamentos de 50 em 50 e somar no cliente
  DEPOIS : radar_de_mercado (1 chamada) e consultas tipicas do motor
Rede e geracao do ChatGPT ficam fora: sao medidas em producao pelo log (campo ms de cada ferramenta).
"""
import datetime as dt
import json
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_emplacamentos.analitico import Motor  # noqa: E402
from portal.dados import Base  # noqa: E402
from portal.skill_ref import carregar_skill  # noqa: E402
from tests.sintetico import gerar_xlsx  # noqa: E402
from tests.sintetico_bi import CABECALHO_REAL, MODELOS, MUNICIPIOS, cnpj_valido, linhas_bi  # noqa: E402


def gerar(n):
    random.seed(5)
    molde = linhas_bi()[0]
    empresas = [(cnpj_valido(f"{10000000 + i:08d}0001"), f"EMPRESA SINTETICA {i} LTDA") for i in range(3000)]
    out = []
    for i in range(n):
        marca, cod, modelo, seg, sub, tr = random.choice(MODELOS)
        cm, mun, uf = random.choice(MUNICIPIOS)
        c14, nome = empresas[min(int(random.paretovariate(1.2)) - 1, len(empresas) - 1)]
        d = dt.date(2021, 8, 1) + dt.timedelta(days=random.randrange(1950))
        out.append({**molde, "DATA EMPLACAMENTO": d, "CHASSI": f"9BENCH{i:011d}", "PLACA": f"BEN{i:05d}",
                    "MARCA": marca, "COD MODELO": cod, "MODELO": modelo, "SEGMENTO": seg, "SUBSEGMENTO": sub,
                    "TRAÇÃO": tr, "COD MUNICIPIO EMPLACAMENTO": cm, "MUNICIPIO EMPLACAMENTO": mun,
                    "ESTADO EMPLACAMENTO": uf, "CNPJ EMPRESA": c14, "NOME EMPRESA": nome})
    return out


def medir(fn, vezes=5):
    ts = []
    for _ in range(vezes):
        t = time.perf_counter()
        fn()
        ts.append(1000 * (time.perf_counter() - t))
    ts.sort()
    return {"mediana_ms": round(statistics.median(ts), 1), "p95_ms": round(ts[min(len(ts) - 1, int(.95 * len(ts)))], 1)}


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 24103
    tmp = Path(tempfile.mkdtemp())
    linhas = gerar(n)
    arq = gerar_xlsx(tmp / "bench.xlsx", linhas, CABECALHO_REAL)
    carregar_skill().atualizar(tmp / "dados", [arq], esperado=n, fonte_atualizada="03/12/2026",
                               periodo="01/08/2021 a 03/12/2026", agora=dt.datetime(2026, 12, 4))
    base = Base(tmp / "dados")
    ano = [l for l in linhas if l["DATA EMPLACAMENTO"].year == 2026]

    def antes():
        pagina, total, por_seg = 1, None, {}
        while True:
            r = base.novos({"de": "2026-01-01", "ate": "2026-12-31", "carga": "todas"}, pagina=pagina, por=50)
            for l in r["linhas"]:
                por_seg[l.get("segmento")] = por_seg.get(l.get("segmento"), 0) + 1
            total = r["total"]
            if pagina >= r["paginas"]:
                return pagina, total, por_seg
            pagina += 1

    t = time.perf_counter()
    paginas, total, _ = antes()
    ms_antes = round(1000 * (time.perf_counter() - t))

    motor = Motor(base)
    t = time.perf_counter()
    snap = motor.snapshot()
    ms_snap = round(1000 * (time.perf_counter() - t))

    def radar_frio():
        motor._cache.clear()
        return motor.radar("2026-01-01", "2026-12-31", top_n=10)

    r = radar_frio()
    assert r["resumo"]["emplacamentos"] == len(ano) == total, "radar nao bate com a contagem direta"
    res = {
        "registros": n, "registros_2026": len(ano),
        "antes": {"chamadas_mcp": paginas, "ms_servidor_total": ms_antes,
                  "observacao": "so o tempo do servidor; em producao cada chamada ainda paga rede + ChatGPT "
                                "(~0,5 s medidos no log em 10/12)"},
        "depois": {"chamadas_mcp": 1, "snapshot_construcao_ms": ms_snap,
                   "radar_completo_frio": medir(radar_frio),
                   "radar_completo_cache": medir(lambda: motor.radar("2026-01-01", "2026-12-31", top_n=10)),
                   "ranking_clientes_frio": medir(lambda: (motor._cache.clear(), motor.ranking_de_clientes(
                       "2026-01-01", "2026-12-31"))),
                   "analise_3_dimensoes_frio": medir(lambda: (motor._cache.clear(), motor.analisar(
                       "2026-01-01", "2026-12-31", None, ["uf_emplacamento", "segmento", "marca"], limite=200))),
                   "comparar_periodos_frio": medir(lambda: (motor._cache.clear(), motor.comparar_periodos(
                       "2026-01-01", agrupar_por="marca"))),
                   "resolver_entidade": medir(lambda: motor.resolver_entidade("empresa sintetica 12", "empresa")),
                   "reconciliacao": r["contrato"]["validacao"]["reconciliacao"]},
        "reducao_de_chamadas_pct": round(100 * (1 - 1 / paginas), 1),
        "snapshot_id": snap.id,
    }
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
