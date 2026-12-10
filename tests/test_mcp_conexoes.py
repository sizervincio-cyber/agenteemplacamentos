"""P0 OAuth: UMA identidade (a senha do portal), VARIOS clientes OAuth (cada conta do ChatGPT), sessoes independentes.

Regras provadas aqui:
- cada conexao recebe o proprio client_id e os proprios tokens; autorizar B e C nao derruba A;
- revogar uma conexao nao afeta as outras; reiniciar o servidor nao derruba ninguem;
- codigo de uso unico, redirect diferente do registrado, token de outro recurso e token vencido sao recusados;
- o log de OAuth mostra cada etapa (registro, autorizacao, token) sem segredo nenhum.
"""
import json
import time
from urllib.parse import parse_qs, urlparse

import pytest

from mcp_emplacamentos.oauth import Provedor
from mcp_emplacamentos.servidor import Config, criar_app
from portal.seguranca import gerar_hash_senha
from tests.test_mcp import (REDIRECT, SENHA, URL, _cliente, _pedir_autorizacao, _registrar, _rpc,  # noqa: F401
                            anyio_backend)

pytestmark = pytest.mark.anyio


def _cfg(base, estado):
    return Config(dados=base["dados"], estado=estado, url_publica=URL, senha_hash=gerar_hash_senha(SENHA, 1000),
                  redirects=(REDIRECT,))


@pytest.fixture
def estado(tmp_path):
    return tmp_path / "estado"


@pytest.fixture
def app(base_sintetica, estado):
    return criar_app(_cfg(base_sintetica, estado))


async def _conectar(c):
    """Uma conta do ChatGPT conectando: registro proprio + senha unica do dono + troca do codigo."""
    client_id = await _registrar(c)
    pedido, verificador = await _pedir_autorizacao(c, client_id)
    r = await c.post("/entrar", data={"pedido": pedido, "senha": SENHA})
    assert r.status_code == 302, r.text
    codigo = parse_qs(urlparse(r.headers["location"]).query)["code"][0]
    t = await c.post("/token", data={"grant_type": "authorization_code", "code": codigo, "client_id": client_id,
                                     "redirect_uri": REDIRECT, "code_verifier": verificador, "resource": URL + "/mcp"})
    assert t.status_code == 200, t.text
    return {"client_id": client_id, **t.json(), "codigo": codigo, "verificador": verificador}


async def _vivo(c, token):
    return (await _rpc(c, token, "tools/list")).status_code == 200


async def test_tres_contas_com_a_mesma_senha_recebem_conexoes_independentes(app):
    async with _cliente(app) as c:
        a = await _conectar(c)
        assert await _vivo(c, a["access_token"])
        b, d = await _conectar(c), await _conectar(c)
        assert len({a["client_id"], b["client_id"], d["client_id"]}) == 3
        assert len({a["access_token"], b["access_token"], d["access_token"]}) == 3
        for x in (a, b, d):                                   # A continua viva depois de B e C
            assert await _vivo(c, x["access_token"])


async def test_revogar_uma_conexao_nao_derruba_as_outras(app):
    async with _cliente(app) as c:
        a, b, d = await _conectar(c), await _conectar(c), await _conectar(c)
        r = await c.post("/revoke", data={"token": b["access_token"], "client_id": b["client_id"]})
        assert r.status_code == 200, r.text
        assert not await _vivo(c, b["access_token"])
        assert await _vivo(c, a["access_token"]) and await _vivo(c, d["access_token"])


async def test_renovacao_de_uma_conexao_nao_mexe_nas_outras(app):
    async with _cliente(app) as c:
        a, b = await _conectar(c), await _conectar(c)
        n = await c.post("/token", data={"grant_type": "refresh_token", "refresh_token": b["refresh_token"],
                                         "client_id": b["client_id"]})
        assert n.status_code == 200
        assert await _vivo(c, a["access_token"]) and await _vivo(c, n.json()["access_token"])
        # o refresh de uma conta nao serve para outra
        x = await c.post("/token", data={"grant_type": "refresh_token", "refresh_token": a["refresh_token"],
                                         "client_id": b["client_id"]})
        assert x.status_code == 400


async def test_reinicio_do_servidor_mantem_as_conexoes(base_sintetica, estado):
    async with _cliente(criar_app(_cfg(base_sintetica, estado))) as c:
        a = await _conectar(c)
    async with _cliente(criar_app(_cfg(base_sintetica, estado))) as c:   # processo novo, mesmo volume
        assert await _vivo(c, a["access_token"])
        n = await c.post("/token", data={"grant_type": "refresh_token", "refresh_token": a["refresh_token"],
                                         "client_id": a["client_id"]})
        assert n.status_code == 200


async def test_codigo_de_autorizacao_nao_pode_ser_reusado(app):
    async with _cliente(app) as c:
        a = await _conectar(c)
        de_novo = await c.post("/token", data={"grant_type": "authorization_code", "code": a["codigo"],
                                               "client_id": a["client_id"], "redirect_uri": REDIRECT,
                                               "code_verifier": a["verificador"], "resource": URL + "/mcp"})
        assert de_novo.status_code == 400 and de_novo.json()["error"] == "invalid_grant"


async def test_codigo_de_uma_conta_nao_serve_para_outra(app):
    async with _cliente(app) as c:
        a_id, b_id = await _registrar(c), await _registrar(c)
        pedido, verificador = await _pedir_autorizacao(c, a_id)
        r = await c.post("/entrar", data={"pedido": pedido, "senha": SENHA})
        codigo = parse_qs(urlparse(r.headers["location"]).query)["code"][0]
        t = await c.post("/token", data={"grant_type": "authorization_code", "code": codigo, "client_id": b_id,
                                         "redirect_uri": REDIRECT, "code_verifier": verificador})
        assert t.status_code == 400


async def test_redirect_diferente_do_registrado_e_recusado(app):
    async with _cliente(app) as c:
        cid = await _registrar(c)
        r = await c.get("/authorize", params={"response_type": "code", "client_id": cid,
                                              "redirect_uri": "https://cliente.exemplo/outro",
                                              "code_challenge": "x" * 43, "code_challenge_method": "S256",
                                              "state": "s"})
        assert r.status_code == 400 and "/entrar" not in r.headers.get("location", "")


async def test_autorizacoes_simultaneas_da_mesma_conta_nao_se_atropelam(app):
    async with _cliente(app) as c:
        cid = await _registrar(c)
        p1, v1 = await _pedir_autorizacao(c, cid)
        p2, v2 = await _pedir_autorizacao(c, cid)
        r2 = await c.post("/entrar", data={"pedido": p2, "senha": SENHA})
        r1 = await c.post("/entrar", data={"pedido": p1, "senha": SENHA})
        tokens = []
        for r, v in ((r1, v1), (r2, v2)):
            codigo = parse_qs(urlparse(r.headers["location"]).query)["code"][0]
            t = await c.post("/token", data={"grant_type": "authorization_code", "code": codigo, "client_id": cid,
                                             "redirect_uri": REDIRECT, "code_verifier": v})
            assert t.status_code == 200, t.text
            tokens.append(t.json()["access_token"])
        assert all([await _vivo(c, t) for t in tokens])


async def test_token_emitido_para_outro_recurso_e_recusado(app, estado):
    async with _cliente(app) as c:
        a = await _conectar(c)
        intruso = Provedor(estado / "oauth.db", URL)._emitir(a["client_id"], ["emplacamentos:ler"],
                                                             "https://outro-servico.exemplo/mcp")
        assert not await _vivo(c, intruso.access_token)


async def test_token_vencido_e_recusado(app, estado):
    import sqlite3
    async with _cliente(app) as c:
        a = await _conectar(c)
        with sqlite3.connect(estado / "oauth.db") as con:
            con.execute("UPDATE credenciais SET expira = ? WHERE tipo = 'acesso'", (time.time() - 1,))
        r = await _rpc(c, a["access_token"], "tools/list")
        assert r.status_code == 401 and "invalid_token" in r.headers.get("www-authenticate", "")


async def test_tela_de_senha_nao_trava_a_volta_ao_aplicativo(app):
    # Evidencia de producao (10/12, 16:03): no fluxo do pacote de plugin o callback do ChatGPT segue adiante
    # (state "codex_scheme__"); uma CSP form-action presa a origens fixas pode cortar essa cadeia e o /token
    # nunca chega. A tela nao tem conteudo de terceiros, entao form-action nao protege nada aqui.
    async with _cliente(app) as c:
        pedido, _ = await _pedir_autorizacao(c, await _registrar(c))
        csp = (await c.get("/entrar", params={"pedido": pedido})).headers["content-security-policy"]
        assert "form-action" not in csp and "default-src 'none'" in csp and "frame-ancestors 'none'" in csp


async def test_log_de_oauth_mostra_cada_etapa_sem_segredo(app, capsys):
    async with _cliente(app) as c:
        capsys.readouterr()
        a = await _conectar(c)
        await c.post("/token", data={"grant_type": "authorization_code", "code": "codigo-falso",
                                     "client_id": a["client_id"], "redirect_uri": REDIRECT,
                                     "code_verifier": "v" * 43})
    saida = capsys.readouterr().out
    eventos = [json.loads(l) for l in saida.splitlines() if l.startswith("{")]
    oauth = [e for e in eventos if e.get("evento") == "oauth"]
    etapas = [(e["etapa"], e["status"]) for e in oauth]
    assert ("registro", 201) in etapas and ("autorizacao", 302) in etapas and ("token", 200) in etapas
    erro = next(e for e in oauth if e["etapa"] == "token" and e["status"] == 400)
    assert erro["erro"] == "invalid_grant" and erro["grant_type"] == "authorization_code"
    assert all(e.get("cliente", "")[:8] == a["client_id"][:8] for e in oauth if e["etapa"] != "registro")
    for segredo in (a["access_token"], a["refresh_token"], a["codigo"], a["verificador"], SENHA, "codigo-falso"):
        assert segredo not in saida


def test_admin_lista_conexoes_e_revoga_so_a_escolhida(tmp_path):
    import asyncio
    from mcp.shared.auth import OAuthClientInformationFull
    from mcp_emplacamentos import admin
    p = Provedor(tmp_path / "oauth.db", URL, redirects=(REDIRECT,))
    for i, nome in enumerate(("ChatGPT", "ChatGPT", "Claude")):
        info = OAuthClientInformationFull(client_id=f"cli-{i}", client_name=nome, redirect_uris=[REDIRECT],
                                          token_endpoint_auth_method="none")
        asyncio.run(p.register_client(info))
        p._emitir(f"cli-{i}", ["emplacamentos:ler"], URL + "/mcp")
    lista = admin.conexoes(tmp_path / "oauth.db")
    assert [x["cliente"] for x in lista] == ["cli-0", "cli-1", "cli-2"]
    assert all(x["tokens_ativos"] == 2 and x["callback"] == "cliente.exemplo" for x in lista)
    assert admin.revogar(tmp_path / "oauth.db", "cli-1") == 2
    depois = {x["cliente"]: x["tokens_ativos"] for x in admin.conexoes(tmp_path / "oauth.db")}
    assert depois == {"cli-0": 2, "cli-1": 0, "cli-2": 2}
    texto = json.dumps(lista)
    assert "token" not in texto.replace("tokens_ativos", "")
