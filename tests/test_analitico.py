"""Motor analitico: cada numero e conferido contra uma contagem INDEPENDENTE em Python sobre as linhas da fixture
(oraculo), nunca contra o proprio motor. Base sintetica com o cabecalho real do BI."""
import datetime as dt
import json
from collections import Counter

import pytest

from mcp_emplacamentos.analitico import Motor, NAO_INFORMADO, PF_ROTULO
from portal.dados import Base, ErroConsulta
from portal.identidade import analisar_cnpj
from tests.sintetico_bi import (CNPJ_RUIM, PF_NOME, RAIZ_ALFA, RAIZ_BETA, RAIZ_GAMA, RAIZ_ORGAO, criar_base_bi)


@pytest.fixture(scope="module")
def bi(tmp_path_factory):
    meta = criar_base_bi(tmp_path_factory.mktemp("bi") / "dados")
    return {**meta, "motor": Motor(Base(meta["dados"]), lambda: {"fonte_atualizada": "2026-12-03"})}


def _ano(linhas, ano):
    return [l for l in linhas if l["DATA EMPLACAMENTO"].year == ano]


def _raiz(l):
    a = analisar_cnpj(l["CNPJ EMPRESA"])
    return a["raiz"] if l["TIPO PESSOA"] == "JURIDICA" and a["status"] == "valido" else None


# ------------------------------------------------------------------ base e oraculo

def test_fixture_tem_o_que_o_teste_precisa(bi):
    assert analisar_cnpj(CNPJ_RUIM)["status"] != "valido"
    assert len(bi["linhas"]) == 40


def test_total_e_segmentos_batem_com_o_oraculo(bi):
    l26 = _ano(bi["linhas"], 2026)
    r = bi["motor"].participacao_por_segmento("2026-01-01", "2026-12-31")
    esperado = Counter(l["SEGMENTO"] or NAO_INFORMADO for l in l26)
    assert {s["segmento"]: s["quantidade"] for s in r["resultado"]} == dict(esperado)
    assert r["contrato"]["universo_referencia"]["quantidade"] == len(l26)
    assert r["contrato"]["validacao"]["reconciliacao"] == "aprovada"
    assert "LEVES" in r["classificacoes_encontradas"]        # classificacao fora do padrao nao some
    pes = next(s for s in r["resultado"] if s["segmento"] == "PESADOS")
    sub = Counter(l["SUBSEGMENTO"] for l in l26 if l["SEGMENTO"] == "PESADOS")
    assert {x["subsegmento"]: x["quantidade"] for x in pes["subsegmentos"]} == dict(sub)
    assert pes["share"] == round(100 * esperado["PESADOS"] / len(l26), 2)


def test_ranking_de_clientes_por_raiz_com_nome_original_do_bi(bi):
    l26 = _ano(bi["linhas"], 2026)
    r = bi["motor"].ranking_de_clientes("2026-01-01", "2026-12-31", limite=3)
    por_raiz = Counter(_raiz(l) for l in l26 if _raiz(l))
    topo = r["resultado"][0]
    raiz_topo, n_topo = por_raiz.most_common(1)[0]
    assert topo["raiz_cnpj"].replace(".", "") == raiz_topo and topo["quantidade"] == n_topo
    # nomes vem da base: matriz declarada vence a grafia da filial
    alfa = next(x for x in r["resultado"] if x["raiz_cnpj"].replace(".", "") == RAIZ_ALFA)
    assert alfa["cliente"] == "TRANSPORTES ALFA LTDA" and alfa["estabelecimentos"] == 2
    assert "TRANSP. ALFA LTDA" in alfa["outras_grafias_na_base"]
    assert alfa["municipio_matriz"] == "GOIANIA" and alfa["cnae"] == "4930202"
    assert alfa["principais_marcas"][0]["marca"] == "MARCA NORTE"
    assert r["contrato"]["validacao"]["reconciliacao"] == "aprovada"
    assert r["contrato"]["validacao"]["soma_dos_grupos"] == len(l26)


def test_orgao_publico_consolida_por_raiz_ou_separa_por_estabelecimento(bi):
    m = bi["motor"]
    pj = m.ranking_de_clientes("2026-01-01", "2026-12-31", limite=20)["resultado"]
    est = m.ranking_de_clientes("2026-01-01", "2026-12-31", consolidacao="ESTABELECIMENTO", limite=20)["resultado"]
    orgao = [x for x in pj if x.get("raiz_cnpj", "").replace(".", "") == RAIZ_ORGAO]
    unidades = [x for x in est if x.get("raiz_cnpj", "").replace(".", "") == RAIZ_ORGAO]
    assert len(orgao) == 1 and orgao[0]["quantidade"] == 7
    assert sorted(u["quantidade"] for u in unidades) == [3, 4] and all("/" in u["cnpj"] for u in unidades)
    with pytest.raises(ErroConsulta, match="grupo economico"):
        m.ranking_de_clientes(consolidacao="GRUPO_ECONOMICO_CONFIRMADO")


def test_pessoa_fisica_entra_na_conta_mas_o_nome_nao_sai(bi):
    m = bi["motor"]
    r = m.ranking_de_clientes(limite=50)
    texto = json.dumps(r, ensure_ascii=False)
    assert "FULANO" not in texto
    # regra do proprietario: PF nao e identificavel, cada emplacamento = 1 comprador -> fora do ranking
    assert all(x["tipo_pessoa"] == "PESSOA_JURIDICA" for x in r["resultado"])
    assert any("pessoa fisica" in a for a in r["contrato"]["avisos_relevantes"])
    # nome de pessoa fisica nao e filtro (nao vira oraculo)
    assert m.analisar(filtros={"cliente": PF_NOME})["resultado"][0]["quantidade"] == 0
    assert m.resolver_entidade("Fulano Ficticio", "empresa")["status"] == "nao_encontrado"


def test_cnpj_invalido_fica_separado_e_sinalizado(bi):
    r = bi["motor"].ranking_de_clientes(limite=50)
    delta = next(x for x in r["resultado"] if x["cliente"] == "DELTA FRETES LTDA")
    assert delta["cnpj_validado"] is False and "raiz_cnpj" not in delta
    assert any("sem CNPJ valido" in a for a in r["contrato"]["avisos_relevantes"])


def test_top_modelos_pesados_com_empate_deterministico(bi):
    l26 = [l for l in _ano(bi["linhas"], 2026) if l["SEGMENTO"] == "PESADOS"]
    esperado = Counter((l["MARCA"], l["MODELO"]) for l in l26)
    r = bi["motor"].ranking_de_modelos("2026-01-01", "2026-12-31", {"segmento": "PESADOS"}, limite=2)
    got = {(x["marca"], x["modelo"]): x["quantidade"] for x in r["resultado"]}
    assert all(got[k] == esperado[k] for k in got)
    corte = sorted(esperado.values(), reverse=True)[1]
    assert len(r["resultado"]) == sum(1 for v in esperado.values() if v >= corte)   # empates entram
    assert r["contrato"]["universo_referencia"]["quantidade"] == len(l26)
    assert all(x["share"] == round(100 * x["quantidade"] / len(l26), 2) for x in r["resultado"])
    # configuracoes diferentes do mesmo modelo nao se fundem
    nx = [x["modelo"] for x in bi["motor"].ranking_de_modelos(limite=50)["resultado"] if x["modelo"].startswith("NX")]
    assert sorted(nx) == ["NX 540 6X4", "NX540 6X2"]


def test_posicoes_com_empate_sao_iguais_e_ordem_e_estavel(bi):
    r1 = bi["motor"].analisar(agrupar_por=["marca"], limite=50)["resultado"]
    r2 = bi["motor"].analisar(agrupar_por=["marca"], limite=50)["resultado"]
    assert r1 == r2
    for a, b in zip(r1, r1[1:]):
        assert (a["posicao"] == b["posicao"]) == (a["quantidade"] == b["quantidade"])


def test_analise_multidimensional_e_reconciliacao(bi):
    l26 = _ano(bi["linhas"], 2026)
    r = bi["motor"].analisar("2026-01-01", "2026-12-31", {"uf_emplacamento": ["GO", "DF"]},
                             ["uf_emplacamento", "marca"], ["quantidade", "share", "compradores_distintos"], limite=50)
    esperado = Counter((l["ESTADO EMPLACAMENTO"], l["MARCA"]) for l in l26 if l["ESTADO EMPLACAMENTO"] in ("GO", "DF"))
    assert {(x["uf_emplacamento"], x["marca"]): x["quantidade"] for x in r["resultado"]} == dict(esperado)
    assert r["contrato"]["validacao"]["reconciliacao"] == "aprovada"
    assert r["contrato"]["filtros"] == {"uf_emplacamento": ["GO", "DF"]}


def test_municipio_homonimo_nao_funde_entre_ufs(bi):
    r = bi["motor"].analisar(agrupar_por=["municipio_emplacamento"], limite=50)
    palmas = [x for x in r["resultado"] if x["municipio_emplacamento"] == "PALMAS"]
    assert sorted(x["uf_emplacamento"] for x in palmas) == ["PR", "TO"]
    assert any("homonimos" in a for a in r["contrato"]["avisos_relevantes"])


def test_filtro_ignora_acento_e_caixa(bi):
    m = bi["motor"]
    a = m.analisar(filtros={"municipio_emplacamento": "goiania"})["resultado"][0]["quantidade"]
    b = m.analisar(filtros={"municipio": "GOIÂNIA"})["resultado"][0]["quantidade"]
    assert a == b == sum(1 for l in bi["linhas"] if l["MUNICIPIO EMPLACAMENTO"] == "GOIÂNIA")


def test_denominador_explicito_e_mes_incompleto_avisado(bi):
    r = bi["motor"].analisar("2026-01-01", "2026-12-31", {"segmento": "PESADOS"}, ["marca"])
    c = r["contrato"]
    assert "segmento = PESADOS" in c["universo_referencia"]["descricao"]
    assert c["periodo_efetivo"]["ate"] <= "2026-12-31" and c["snapshot_id"] and c["result_id"]
    assert any("2026-12" in a and "incompleto" in a for a in c["avisos_relevantes"])


def test_registro_sem_segmento_aparece_como_nao_informado(bi):
    r = bi["motor"].analisar(agrupar_por=["segmento"], limite=50)
    assert any(x["segmento"] == NAO_INFORMADO and x["quantidade"] == 1 for x in r["resultado"])


def test_comparar_periodos_janela_equivalente(bi):
    linhas = bi["linhas"]
    r = bi["motor"].comparar_periodos("2026-01-01", "2026-06-30", agrupar_por="marca")
    a = sum(1 for l in linhas if dt.date(2026, 1, 1) <= l["DATA EMPLACAMENTO"] <= dt.date(2026, 6, 30))
    b = sum(1 for l in linhas if dt.date(2025, 1, 1) <= l["DATA EMPLACAMENTO"] <= dt.date(2025, 6, 30))
    assert r["total"]["atual"] == a and r["total"]["anterior"] == b
    assert r["total"]["crescimento_pct"] == round(100 * (a - b) / b, 2)
    norte = next(x for x in r["resultado"] if x["marca"] == "MARCA NORTE")
    assert norte["variacao_pp"] == round(norte["share_atual"] - norte["share_anterior"], 2)
    # periodo atual alem do fim da base: corta os dois na mesma data
    r2 = bi["motor"].comparar_periodos("2026-01-01", "2026-12-31")
    assert r2["contrato"]["periodo_anterior"]["ate"] == "2025-12-02"


def test_recorrencia_conta_dias_de_compra_e_nao_preve(bi):
    r = bi["motor"].analisar_recorrencia(cnpj=RAIZ_GAMA)
    g = r["resultado"][0]
    assert g["dias_de_compra"] == 3 and g["unidades"] == 5
    assert g["intervalo_mediano_dias"] == 107     # 03/03 -> 04/04 (32) -> 03/10 (182): mediana 107
    assert r["contrato"]["natureza"]["janela_indicativa"] == "inferencia"
    assert any("nao" in a and "previsao" in a for a in r["contrato"]["avisos_relevantes"])


def test_radar_completo_em_uma_chamada_e_coerente(bi):
    l26 = _ano(bi["linhas"], 2026)
    r = bi["motor"].radar("2026-01-01", "2026-12-31", top_n=10)
    assert r["resumo"]["emplacamentos"] == len(l26)
    assert sum(g["quantidade"] for g in r["geografia"]) == len(l26)
    assert r["contrato"]["validacao"]["reconciliacao"] == "aprovada"
    assert r["universo_pesados"] == sum(1 for l in l26 if l["SEGMENTO"] == "PESADOS")
    assert all(m["segmento"] == "PESADOS" for m in r["top_modelos_pesados"])
    assert r["top_clientes"][0]["cliente"] and "FULANO" not in json.dumps(r, ensure_ascii=False)
    assert {a["segmento"] for a in r["aplicacoes"]} >= {"PESADOS", "SEMIPESADOS"}


# ------------------------------------------------------------------ resolucao de entidades

@pytest.mark.parametrize("texto,tipo,esperado", [
    ("transp alfa", "empresa", "TRANSPORTES ALFA LTDA"),
    ("Transportadora Alfa", "empresa", "TRANSPORTES ALFA LTDA"),
    ("beta logistica sa", "empresa", "BETA LOGISTICA S/A"),
    ("BETA LOGISTICA S.A.", "empresa", "BETA LOGISTICA S/A"),
    (RAIZ_BETA, "empresa", "BETA LOGISTICA S/A"),
    ("Goiaania", "municipio", "GOIÂNIA"),
    ("Aparecida", "municipio", "APARECIDA DE GOIÂNIA"),
    ("NX 540 6X4", "modelo", "NX 540 6X4"),
])
def test_resolver_entidade_resolve(bi, texto, tipo, esperado):
    r = bi["motor"].resolver_entidade(texto, tipo)
    assert r["status"] == "resolvido", r
    assert r["candidatos"][0]["valor"] == esperado


def test_resolver_modelo_ambiguo_lista_configuracoes_sem_fundir(bi):
    r = bi["motor"].resolver_entidade("nx540", "modelo")
    assert r["status"] == "ambiguo"
    assert {c["valor"] for c in r["candidatos"][:2]} == {"NX 540 6X4", "NX540 6X2"}


def test_resolver_municipio_homonimo_usa_a_uf(bi):
    r = bi["motor"].resolver_entidade("Palmas TO", "municipio")
    assert r["status"] == "resolvido" and r["candidatos"][0]["uf"] == "TO"
    amb = bi["motor"].resolver_entidade("Palmas", "municipio")
    assert amb["status"] == "ambiguo" and {c["uf"] for c in amb["candidatos"]} == {"TO", "PR"}


def test_nomes_parecidos_de_raizes_diferentes_nao_se_fundem(bi):
    r = bi["motor"].resolver_entidade("alfa", "empresa")
    raizes = {c.get("raiz_cnpj") for c in r["candidatos"]}
    assert len(raizes) == len(r["candidatos"])


# ------------------------------------------------------------------ perfil

def test_perfil_cliente_com_contato_de_pj_e_historico(bi):
    p = bi["motor"].perfil_cliente(cnpj=RAIZ_ALFA)
    ident, hist = p["identificacao"], p["historico"]
    alfa = [l for l in bi["linhas"] if _raiz(l) == RAIZ_ALFA]
    assert ident["razao_social"] == "TRANSPORTES ALFA LTDA" and len(ident["estabelecimentos"]) == 2
    assert hist["emplacamentos"] == len(alfa)
    assert {a["ano"]: a["quantidade"] for a in hist["por_ano"]} == dict(
        Counter(str(l["DATA EMPLACAMENTO"].year) for l in alfa))
    assert ident["contato"]["telefones"] and ident["contato"]["endereco"]["log_descricao"] == "RUA FICTICIA"
    assert p["recorrencia"]["dias_de_compra"] == 6   # inclui o registro sem segmento (02/12)
    assert "9SINT" not in json.dumps(p)


def test_perfil_por_nome_ambiguo_pede_escolha(bi):
    p = bi["motor"].perfil_cliente(nome="LTDA")
    assert p["status"] in ("ambiguo", "nao_encontrado")


# ------------------------------------------------------------------ seguranca do motor

def test_chassi_nao_entra_no_snapshot(bi):
    snap = bi["motor"].snapshot()
    colunas = [r[1] for r in snap.sql("PRAGMA table_info(fato)")]
    assert not any("chassi" == c or c.startswith("n_chassi") for c in colunas)
    amostra = json.dumps(snap.sql("SELECT * FROM fato LIMIT 50"))
    assert "9SINT" not in amostra and "SCANIA" not in json.dumps(colunas).upper()


@pytest.mark.parametrize("ruim", ["chassi", "telefone1", "cpf", "x; DROP TABLE fato", "classificacao_scania"])
def test_dimensao_fora_do_catalogo_e_recusada(bi, ruim):
    with pytest.raises(ErroConsulta):
        bi["motor"].analisar(agrupar_por=[ruim])


def test_injecao_em_filtro_e_valor(bi):
    r = bi["motor"].analisar(filtros={"marca": "X' OR '1'='1"})
    assert r["resultado"][0]["quantidade"] == 0


def test_snapshot_muda_quando_a_base_e_atualizada(tmp_path):
    from tests.sintetico import criar_base
    meta = criar_base(tmp_path / "dados", segunda_carga=False)
    m = Motor(Base(meta["dados"]))
    s1 = m.snapshot().id
    assert m.analisar()["resultado"][0]["quantidade"] == 60
    criar_base(tmp_path / "dados2")      # mesma rotina, outra pasta: copia a base nova por cima
    import shutil
    shutil.copy(tmp_path / "dados2" / "emplacamentos.db", tmp_path / "dados" / "emplacamentos.db")
    assert m.snapshot().id != s1 and m.analisar()["resultado"][0]["quantidade"] == 65


def test_selo_so_declara_verificada_com_tudo_aprovado(bi):
    sem_backup = bi["motor"].selo({}, {})
    assert sem_backup["integridade"] == "parcial"
    assert {c["verificacao"] for c in sem_backup["verificacoes"]} >= {"snapshot igual a base",
                                                                     "chassi sem duplicidade"}
    painel = {"backup": {"base_integra": True, "integro": True, "identico": True},
              "_execucoes": [{"tipo": "carga", "resumo": {"esperado": 40}}]}
    assert bi["motor"].selo(painel, {})["integridade"] == "verificada"
    ruim = {**painel, "backup": {"base_integra": False, "integro": True, "identico": True}}
    assert bi["motor"].selo(ruim, {})["integridade"] == "falhou"


# ------------------------------------------------------------------ incidente: PF sem nome virou "cliente" (10/12)

@pytest.fixture(scope="module")
def bi_pf(tmp_path_factory):
    from tests.sintetico_bi import pf_sem_nome
    meta = criar_base_bi(tmp_path_factory.mktemp("bi_pf") / "dados", extras=pf_sem_nome(12))
    return {**meta, "motor": Motor(Base(meta["dados"]), lambda: {"fonte_atualizada": "2026-12-03"})}


def test_pf_sem_nome_nao_vira_um_comprador_no_ranking(bi_pf):
    """Na base real as PF vem sem nome: 132 linhas de PF de GO viravam o '5o maior cliente'."""
    r = bi_pf["motor"].ranking_de_clientes("2026-01-01", "2026-12-31", limite=50)
    assert all(x["quantidade"] < 12 for x in r["resultado"]), r["resultado"][:3]
    assert any("1 comprador" in a for a in r["contrato"]["avisos_relevantes"])


def test_pf_sem_nome_nao_conta_como_um_comprador_distinto(bi_pf):
    m = bi_pf["motor"]
    todos = m.analisar("2026-01-01", "2026-12-31", metricas=["compradores_distintos"])
    pj = m.analisar("2026-01-01", "2026-12-31", filtros={"tipo_pessoa": "JURIDICA"}, metricas=["compradores_distintos"])
    # regra do proprietario: cada emplacamento de PF conta como 1 comprador (com ou sem nome)
    pf26 = sum(1 for l in _ano(bi_pf["linhas"], 2026) if l["TIPO PESSOA"] == "FISICA")
    assert pf26 >= 13
    assert todos["resultado"][0]["compradores_distintos"] == pj["resultado"][0]["compradores_distintos"] + pf26


def test_agrupar_por_cliente_com_pf_sem_nome_nao_quebra(bi_pf):
    r = bi_pf["motor"].analisar("2026-01-01", "2026-12-31", agrupar_por=["cliente"], limite=50)
    assert sum(x["quantidade"] for x in r["resultado"]) == len(_ano(bi_pf["linhas"], 2026))


def test_agrupar_por_cliente_junta_pf_numa_linha_com_um_comprador_por_veiculo(bi_pf):
    pf26 = sum(1 for l in _ano(bi_pf["linhas"], 2026) if l["TIPO PESSOA"] == "FISICA")
    r = bi_pf["motor"].analisar("2026-01-01", "2026-12-31", agrupar_por=["cliente"], limite=50,
                                metricas=["quantidade", "compradores_distintos"])
    pf = [x for x in r["resultado"] if x["cliente"] == PF_ROTULO]
    assert len(pf) == 1 and pf[0]["quantidade"] == pf26 and pf[0]["compradores_distintos"] == pf26
