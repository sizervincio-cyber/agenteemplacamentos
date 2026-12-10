"""Ferramentas 3.0 pelo protocolo MCP (HTTP + OAuth), sobre a base sintetica com o cabecalho real do BI."""
import json

import pytest

from mcp_emplacamentos.servidor import Config, criar_app
from portal.seguranca import gerar_hash_senha
from tests.sintetico_bi import RAIZ_ALFA, criar_base_bi
from tests.test_mcp import (REDIRECT, SENHA, URL, _cliente, _ferramenta, _rpc, _token,  # noqa: F401
                            anyio_backend)

pytestmark = pytest.mark.anyio


@pytest.fixture
def bi(tmp_path):
    return criar_base_bi(tmp_path / "dados")


@pytest.fixture
def app(bi, tmp_path):
    return criar_app(Config(dados=bi["dados"], estado=tmp_path / "estado", url_publica=URL,
                            senha_hash=gerar_hash_senha(SENHA, 1000), redirects=(REDIRECT,)))


async def test_pergunta_do_incidente_sai_em_uma_chamada(app, bi):
    """'Mapa de 2026 por segmento, 10 maiores clientes e 10 pesados mais vendidos': antes ~120 chamadas."""
    async with _cliente(app) as c:
        tok, _ = await _token(c)
        r = await _ferramenta(c, tok["access_token"], "radar_de_mercado",
                              {"de": "2026-01-01", "ate": "2026-12-31", "top_n": 10})
        total26 = sum(1 for l in bi["linhas"] if l["DATA EMPLACAMENTO"].year == 2026)
        assert r["resumo"]["emplacamentos"] == total26
        assert sum(s["quantidade"] for s in r["segmentos"]) == total26
        assert r["top_clientes"][0]["cliente"] in {"TRANSPORTES ALFA LTDA", "BETA LOGISTICA S/A",
                                                   "ORGAO FEDERAL EXEMPLO"}
        assert r["top_modelos_pesados"] and r["contrato"]["validacao"]["reconciliacao"] == "aprovada"
        texto = json.dumps(r, ensure_ascii=False)
        assert "9SINT" not in texto and "FULANO" not in texto and "auditoria" not in texto.lower()


async def test_filtros_como_objeto_passam_pelo_schema(app):
    async with _cliente(app) as c:
        tok, _ = await _token(c)
        r = await _ferramenta(c, tok["access_token"], "analisar_emplacamentos",
                              {"filtros": {"segmento": "pesados", "uf_emplacamento": ["GO", "DF"]},
                               "agrupar_por": ["marca"], "limite": 5})
        assert r["contrato"]["filtros"] == {"segmento": ["pesados"], "uf_emplacamento": ["GO", "DF"]}
        assert r["resultado"] and all("marca" in x for x in r["resultado"])


async def test_erro_de_dimensao_volta_legivel(app):
    async with _cliente(app) as c:
        tok, _ = await _token(c)
        res = (await _rpc(c, tok["access_token"], "tools/call",
                          {"name": "analisar_emplacamentos", "arguments": {"agrupar_por": ["chassi"]}})).json()["result"]
        assert res["isError"] and "desconhecida" in res["content"][0]["text"]


async def test_busca_mostra_razao_social_de_pj_e_nao_acha_por_trecho_de_chassi(app):
    async with _cliente(app) as c:
        tok, _ = await _token(c)
        r = await _ferramenta(c, tok["access_token"], "buscar_emplacamentos", {"por_pagina": 50})
        texto = json.dumps(r["dados"], ensure_ascii=False)
        assert "TRANSPORTES ALFA LTDA" in texto and "9SINT0000" not in texto and "FULANO" not in texto
        assert "RUA FICTICIA" not in texto                                  # endereco so no perfil
        oraculo = await _ferramenta(c, tok["access_token"], "buscar_emplacamentos", {"busca": "SINT00000000001"})
        assert oraculo["dados"]["total"] == 0


async def test_perfil_e_search_fetch_de_empresa(app):
    async with _cliente(app) as c:
        tok, _ = await _token(c)
        p = await _ferramenta(c, tok["access_token"], "perfil_cliente", {"cnpj": RAIZ_ALFA})
        assert p["identificacao"]["razao_social"] == "TRANSPORTES ALFA LTDA" and p["identificacao"]["contato"]
        achados = (await _ferramenta(c, tok["access_token"], "search", {"query": "transp alfa"}))["results"]
        alvo = next(a for a in achados if a["id"] == f"empresa:{RAIZ_ALFA}")
        doc = await _ferramenta(c, tok["access_token"], "fetch", {"id": alvo["id"]})
        assert "TRANSPORTES ALFA LTDA" in doc["text"] and "emplacamentos" in doc["text"]


async def test_perfil_tem_freio_por_conexao(app):
    async with _cliente(app) as c:
        tok, _ = await _token(c)
        for _ in range(30):
            await _rpc(c, tok["access_token"], "tools/call",
                       {"name": "perfil_cliente", "arguments": {"cnpj": RAIZ_ALFA}})
        res = (await _rpc(c, tok["access_token"], "tools/call",
                          {"name": "perfil_cliente", "arguments": {"cnpj": RAIZ_ALFA}})).json()["result"]
        assert res["isError"] and "limite de perfis" in res["content"][0]["text"]


async def test_instrucoes_do_servidor_guiam_o_comportamento(app):
    async with _cliente(app) as c:
        tok, _ = await _token(c)
        r = await _rpc(c, tok["access_token"], "initialize",
                       {"protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "teste", "version": "1"}})
        instr = r.json()["result"]["instructions"]
        for trecho in ("radar_de_mercado", "NUNCA percorra", "NAO pesquise empresas na internet", "Comece pelo resultado"):
            assert trecho in instr


async def test_selo_so_quando_pedido_e_com_verificacoes(app):
    async with _cliente(app) as c:
        tok, _ = await _token(c)
        ferramentas = {t["name"]: t for t in (await _rpc(c, tok["access_token"], "tools/list")).json()["result"]["tools"]}
        assert "SO QUANDO O USUARIO PEDIR" in ferramentas["selo_de_integridade"]["description"]
        s = await _ferramenta(c, tok["access_token"], "selo_de_integridade")
        assert s["integridade"] in ("verificada", "parcial", "falhou") and s["verificacoes"]


def test_autoverificacao_so_loga_numeros_e_rotulos_agregados(app, bi):
    from mcp_emplacamentos.servidor import autoverificar
    r = autoverificar(app.motor)
    texto = json.dumps(r, ensure_ascii=False)
    assert r["total_ano"] == sum(1 for l in bi["linhas"] if l["DATA EMPLACAMENTO"].year == 2026)
    assert sum(r["segmentos"].values()) == r["total_ano"] == sum(r["ufs"].values())
    assert r["reconciliacao"] == "aprovada" and r["ms"]["radar_frio"] >= 0
    for proibido in ("ALFA", "BETA", "FULANO", "9SINT", "11222333", "RUA"):
        assert proibido not in texto


async def _erro(c, tok, nome, args):
    res = (await _rpc(c, tok, "tools/call", {"name": nome, "arguments": args})).json()["result"]
    assert res["isError"], res
    return res["content"][0]["text"]


async def test_busca_nao_varre_a_base_pagina_a_pagina(app):
    """Incidente de 10/12: o ChatGPT paginou buscar_emplacamentos 132 vezes para montar ranking."""
    async with _cliente(app) as c:
        tok, _ = await _token(c)
        a = tok["access_token"]
        await _ferramenta(c, a, "buscar_emplacamentos", {"pagina": 3, "por_pagina": 5})
        texto = await _erro(c, a, "buscar_emplacamentos", {"pagina": 4, "por_pagina": 5})
        assert "radar_de_mercado" in texto and "ranking_de_clientes" in texto


async def test_busca_tem_freio_por_conexao_e_nao_afeta_outra(app):
    async with _cliente(app) as c:
        tok_a, _ = await _token(c)
        tok_b, _ = await _token(c)
        for _ in range(20):
            await _ferramenta(c, tok_a["access_token"], "buscar_emplacamentos", {"por_pagina": 1})
        texto = await _erro(c, tok_a["access_token"], "buscar_emplacamentos", {"por_pagina": 1})
        assert "radar_de_mercado" in texto and "analisar_emplacamentos" in texto
        await _ferramenta(c, tok_b["access_token"], "buscar_emplacamentos", {"por_pagina": 1})
        await _ferramenta(c, tok_a["access_token"], "radar_de_mercado", {"blocos": ["resumo"]})


async def test_busca_avisa_que_nao_e_para_contar(app):
    async with _cliente(app) as c:
        tok, _ = await _token(c)
        r = await _ferramenta(c, tok["access_token"], "buscar_emplacamentos", {"por_pagina": 5})
        assert any("radar_de_mercado" in a for a in r["avisos"])
