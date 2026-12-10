"""F1: camada de leitura. Tudo contra base SINTETICA criada pela skill."""
import sqlite3

import pytest

from portal.dados import Base, ErroConsulta
from tests.sintetico import criar_base


def test_base_inexistente_nao_quebra(tmp_path):
    b = Base(tmp_path / "vazio")
    assert b.existe() is False
    assert b.painel()["existe"] is False
    assert b.novos({})["total"] == 0
    assert b.execucoes() == []


def test_arquivo_db_vazio_nao_quebra(tmp_path):
    d = tmp_path / "dados"
    d.mkdir()
    (d / "emplacamentos.db").write_bytes(b"")
    b = Base(d)
    assert b.painel()["existe"] is False
    assert b.novos({})["total"] == 0


def test_abre_somente_leitura(base_sintetica):
    b = Base(base_sintetica["dados"])
    con = b._con()
    try:
        with pytest.raises(sqlite3.OperationalError):
            con.execute("DELETE FROM emplacamentos")
        with pytest.raises(sqlite3.OperationalError):
            con.execute("INSERT INTO config(k, v) VALUES ('x', 'y')")
    finally:
        con.close()


def test_leitura_nao_altera_o_banco(base_sintetica):
    db = base_sintetica["dados"] / "emplacamentos.db"
    antes = db.read_bytes()
    b = Base(base_sintetica["dados"])
    b.painel(); b.novos({}); b.mercado("marca", {}); b.serie_mensal(); b.alteracoes(); b.execucoes()
    assert db.read_bytes() == antes


def test_papeis_sao_descobertos_pelas_colunas_reais(base_sintetica):
    b = Base(base_sintetica["dados"])
    p = b.papeis()
    assert p["chassi"] == "chassi" and p["placa"] == "placa" and p["marca"] == "marca"
    assert p["data"] == "data_emplacamento" and p["uf"] == "uf" and p["municipio"] == "municipio"
    assert p["modelo"] == "modelo"


def test_papeis_aceitam_cabecalho_alternativo(tmp_path):
    cab = ["CHASSI", "PLACA", "FABRICANTE", "MODELO", "DATA DO EMPLACAMENTO", "ESTADO", "CIDADE"]
    criar_base(tmp_path / "dados", segunda_carga=False, cabecalho=cab)
    p = Base(tmp_path / "dados").papeis()
    assert p["marca"] == "fabricante" and p["uf"] == "estado" and p["municipio"] == "cidade"
    assert p["data"] == "data_do_emplacamento"


def test_papel_ausente_vira_none_e_nao_quebra(tmp_path):
    criar_base(tmp_path / "dados", segunda_carga=False, cabecalho=["CHASSI", "PLACA", "MARCA"])
    b = Base(tmp_path / "dados")
    assert b.papeis()["uf"] is None
    assert b.mercado("uf", {}) == {"dimensao": "uf", "disponivel": False, "linhas": [], "total": 0}


def test_painel_reusa_status_e_verificacao_da_skill(base_sintetica):
    p = Base(base_sintetica["dados"]).painel()
    assert p["existe"] is True
    assert p["total"] == base_sintetica["total"] == 65
    assert p["fonte_atualizada"] == "2026-12-08"
    assert p["backup"]["integro"] is True and p["backup"]["identico"] is True
    assert p["ultima_execucao"]["tipo"] == "atualizacao"
    assert p["novos_ultima_carga"] == 5
    assert p["carga_inicial_apenas"] is False


def test_painel_primeira_carga_nao_inventa_novos(base_so_primeira_carga):
    p = Base(base_so_primeira_carga["dados"]).painel()
    assert p["total"] == 60
    assert p["novos_ultima_carga"] == 0
    assert p["carga_inicial_apenas"] is True


def test_novos_por_carga_padrao_ultima(base_sintetica):
    r = Base(base_sintetica["dados"]).novos({})
    assert r["carga"].startswith("2026-12-08")
    assert r["total"] == 5
    assert len(r["linhas"]) == 5


def test_novos_todas_as_cargas_e_paginacao(base_sintetica):
    b = Base(base_sintetica["dados"])
    r = b.novos({"carga": "todas"}, pagina=1, por=20)
    assert r["total"] == 65 and len(r["linhas"]) == 20 and r["paginas"] == 4
    r4 = b.novos({"carga": "todas"}, pagina=4, por=20)
    assert len(r4["linhas"]) == 5


def test_filtros_marca_uf_e_periodo(base_sintetica):
    b = Base(base_sintetica["dados"])
    r = b.novos({"carga": "todas", "marca": "Marca Gama"}, por=100)
    assert r["total"] > 0 and all(l["marca"] == "Marca Gama" for l in r["linhas"])
    r = b.novos({"carga": "todas", "uf": "SP", "de": "2026-09-01", "ate": "2026-09-30"}, por=100)
    assert r["total"] > 0
    assert all(l["uf"] == "SP" and "2026-09-01" <= l["data_emplacamento"] <= "2026-09-30" for l in r["linhas"])


def test_chassi_vem_mascarado_e_placa_aparece_por_decisao_do_dono(base_sintetica):
    r = Base(base_sintetica["dados"]).novos({"carga": "todas"}, por=100)
    for l in r["linhas"]:
        assert "*" in l["chassi"] and not l["chassi"].startswith("SINT0")
        assert "*" not in l["placa"] and l["placa"].startswith("SIN")  # decisao do dono: placa sem mascara
        assert "*" in l["proprietario"]
        assert "Ficticio" not in l["proprietario"]
        assert "chave" not in l
    assert r["colunas"][0]["sql"] in {c["sql"] for c in r["colunas"]}


def test_busca_exata_por_chassi_funciona_mas_devolve_mascarado(base_sintetica):
    b = Base(base_sintetica["dados"])
    r = b.novos({"carga": "todas", "q": "SINT0000000000007"})
    assert r["total"] == 1
    assert "*" in r["linhas"][0]["chassi"]


def test_busca_curta_demais_e_recusada(base_sintetica):
    with pytest.raises(ErroConsulta):
        Base(base_sintetica["dados"]).novos({"carga": "todas", "q": "SI"})


def test_injecao_em_filtro_e_neutra(base_sintetica):
    b = Base(base_sintetica["dados"])
    r = b.novos({"carga": "todas", "marca": "x' OR '1'='1"}, por=100)
    assert r["total"] == 0
    r = b.novos({"carga": "todas", "q": "'; DROP TABLE emplacamentos; --"})
    assert r["total"] == 0
    assert b.painel()["total"] == 65


def test_filtro_desconhecido_e_recusado(base_sintetica):
    with pytest.raises(ErroConsulta):
        Base(base_sintetica["dados"]).novos({"carga": "todas", "coluna_inventada": "1"})


def test_data_invalida_e_recusada(base_sintetica):
    with pytest.raises(ErroConsulta):
        Base(base_sintetica["dados"]).novos({"de": "ontem"})


def test_mercado_por_marca_soma_100_por_cento(base_sintetica):
    r = Base(base_sintetica["dados"]).mercado("marca", {})
    assert r["disponivel"] is True and r["total"] == 65
    assert sum(l["total"] for l in r["linhas"]) == 65
    assert abs(sum(l["pct"] for l in r["linhas"]) - 100) < 0.2
    assert r["linhas"][0]["rotulo"] == "Marca Alfa"  # a maior fatia na fixture


def test_mercado_dimensao_invalida_e_recusada(base_sintetica):
    with pytest.raises(ErroConsulta):
        Base(base_sintetica["dados"]).mercado("chassi", {})
    with pytest.raises(ErroConsulta):
        Base(base_sintetica["dados"]).mercado("marca; DROP TABLE x", {})


def test_mercado_comparativo_entre_periodos(base_sintetica):
    r = Base(base_sintetica["dados"]).mercado(
        "marca", {"de": "2026-10-01", "ate": "2026-10-31"},
        comparar={"de": "2026-09-01", "ate": "2026-09-30"})
    assert all("total_comp" in l and "delta" in l for l in r["linhas"])
    assert r["total_comp"] > 0


def test_serie_mensal_por_marca_com_participacao(base_sintetica):
    s = Base(base_sintetica["dados"]).serie_mensal()
    assert s["meses"][0] == "2026-08" and s["meses"][-1] == "2026-12"
    assert set(s["series"]) == {"Marca Alfa", "Marca Beta", "Marca Gama"}
    for i, _m in enumerate(s["meses"]):
        soma = sum(s["participacao"][k][i] for k in s["series"])
        assert abs(soma - 100) < 0.5
    assert sum(sum(v) for v in s["series"].values()) == 65


def test_alteracoes_mostram_antes_e_depois(base_sintetica):
    r = Base(base_sintetica["dados"]).alteracoes()
    assert r["total"] == 1
    a = r["linhas"][0]
    campo = next(c for c in a["campos"] if c["campo"] == "MUNICIPIO")
    assert campo["antes"] == base_sintetica["municipio_antes"]
    assert campo["depois"] == "Cidade Corrigida"
    assert "*" in a["chave"]
    assert a["substituido_em"].startswith("2026-12-08")


def test_execucoes_listam_cargas_em_ordem_recente(base_sintetica):
    ex = Base(base_sintetica["dados"]).execucoes()
    assert [e["tipo"] for e in ex] == ["atualizacao", "atualizacao"]
    assert ex[0]["quando"] > ex[1]["quando"]
    assert ex[0]["resumo"]["novos"] == 5 and ex[0]["resumo"]["alterados"] == 1


def test_valores_para_filtros(base_sintetica):
    v = Base(base_sintetica["dados"]).valores_filtros()
    assert v["marca"] == ["Marca Alfa", "Marca Beta", "Marca Gama"]
    assert "SP" in v["uf"]
    assert v["cargas"][0].startswith("2026-12-08")


def test_revelar_devolve_linha_completa_so_por_id(base_sintetica):
    b = Base(base_sintetica["dados"])
    linha = b.novos({"carga": "todas", "q": "SINT0000000000007"})["linhas"][0]
    cheia = b.revelar(linha["_id"])
    assert cheia["chassi"] == "SINT0000000000007"
    assert cheia["proprietario"].startswith("Proprietario Ficticio")
    assert b.revelar(999999) is None


def test_exportacao_respeita_limite_e_mascara(base_sintetica):
    b = Base(base_sintetica["dados"])
    cab, linhas = b.exportar({"carga": "todas"}, limite=10)
    assert len(linhas) == 10
    idx = [c["sql"] for c in cab].index("chassi")
    assert all("*" in l[idx] for l in linhas)


# ------------------------------------------------ todas as colunas do export

def test_todas_as_colunas_do_export_chegam_ao_portal(tmp_path):
    """O export real tem colunas que o portal nao conhece: nenhuma pode ser perdida."""
    from tests.sintetico import CABECALHO, gerar_xlsx, linha_sintetica, T1
    from portal.skill_ref import carregar_skill
    extras = [f"CAMPO EXTRA {i:02d}" for i in range(1, 21)] + ["CPF CNPJ", "Chassis Enriquecidos", "Combustível (Nº)"]
    cab = CABECALHO + extras
    linhas = []
    for i in range(1, 11):
        l = linha_sintetica(i)
        l.update({c: f"v{i}-{n}" for n, c in enumerate(extras)})
        l["CPF CNPJ"], l["Chassis Enriquecidos"] = f"000{i}00011", "SIM"
        linhas.append(l)
    dados = tmp_path / "dados"
    arq = gerar_xlsx(tmp_path / "c.xlsx", linhas, cab)
    carregar_skill().atualizar(dados, [arq], esperado=10, fonte_atualizada="01/12/2026", agora=T1)

    b = Base(dados)
    originais = [c["original"] for c in b.colunas()]
    assert originais == cab, "ordem e nomes dos cabecalhos devem ser preservados"

    r = b.novos({"carga": "todas"}, por=50)
    assert [c["original"] for c in r["colunas"]] == cab
    for l in r["linhas"]:
        assert all(c["sql"] in l for c in r["colunas"])
    assert any(l["campo_extra_07"].startswith("v") for l in r["linhas"])
    assert all("*" in l["cpf_cnpj"] for l in r["linhas"])            # sensivel desconhecida: mascarada
    assert all(l["chassis_enriquecidos"] == "SIM" for l in r["linhas"])  # flag nao sensivel: intacta

    cabecalho, linhas_exp = b.exportar({"carga": "todas"})
    assert [c["original"] for c in cabecalho] == cab
    assert all(len(l) == len(cab) for l in linhas_exp)

    completa = b.revelar(r["linhas"][0]["_id"])
    assert {c["sql"] for c in r["colunas"]} <= set(completa)


# ------------------------------------------- datas gravadas como texto dd/mm/aaaa

def _base_datas_texto(tmp_path):
    """Base criada pela skill com a data como TEXTO brasileiro (caso a celula do Excel nao seja data)."""
    from tests import sintetico
    skill = sintetico.carregar_skill()
    dados = tmp_path / "dados"
    dados.mkdir()
    linhas = []
    for i in range(1, 31):
        l = sintetico.linha_sintetica(i)
        l["DATA EMPLACAMENTO"] = l["DATA EMPLACAMENTO"].strftime("%d/%m/%Y")
        linhas.append(l)
    arq = sintetico.gerar_xlsx(tmp_path / "texto.xlsx", linhas)
    skill.atualizar(dados, [arq], esperado=len(linhas), fonte_atualizada="01/12/2026",
                    periodo="01/08/2026 a 01/12/2026", agora=sintetico.T1)
    return dados, linhas


def test_periodo_funciona_com_data_em_texto_brasileiro(tmp_path):
    dados, linhas = _base_datas_texto(tmp_path)
    b = Base(dados)
    esperado = sum(1 for l in linhas if l["DATA EMPLACAMENTO"][3:5] == "09")
    r = b.novos({"carga": "todas", "de": "2026-09-01", "ate": "2026-09-30"}, por=100)
    assert esperado > 0 and r["total"] == esperado


def test_serie_mensal_funciona_com_data_em_texto_brasileiro(tmp_path):
    dados, linhas = _base_datas_texto(tmp_path)
    s = Base(dados).serie_mensal()
    assert s["meses"][0] == "2026-08" and s["meses"][-1] == "2026-09"
    assert sum(sum(v) for v in s["series"].values()) == len(linhas)


def test_exportacao_informa_quando_foi_cortada(base_sintetica):
    b = Base(base_sintetica["dados"])
    _cab, linhas, info = b.exportar({"carga": "todas"}, limite=10, com_info=True)
    assert len(linhas) == 10 and info == {"total": 65, "exportadas": 10, "truncado": True}
    _cab, linhas, info = b.exportar({"carga": "todas"}, limite=5000, com_info=True)
    assert info == {"total": 65, "exportadas": 65, "truncado": False}
