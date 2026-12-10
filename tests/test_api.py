"""F2: API e acesso. Base sintetica; sem login = 401; nada de dado pessoal em resposta mascarada nem em log."""
import datetime as dt
import json

import pytest
from fastapi.testclient import TestClient

from portal.app import Config, config_do_ambiente, criar_app, _celula_csv
from portal.seguranca import gerar_hash_senha

SENHA = "senha-de-teste-123"
H = {"X-Portal": "1"}
ROTAS_GET = ["/api/eu", "/api/painel", "/api/filtros", "/api/novos", "/api/mercado?dimensao=marca",
             "/api/serie", "/api/alteracoes", "/api/execucoes", "/api/exportar.csv"]


def _cfg(base, tmp_path, **kw):
    return Config(dados=base["dados"], senha_hash=gerar_hash_senha(SENHA, 1000), segredo="s" * 48,
                  log_dir=tmp_path / "logs", **kw)


@pytest.fixture
def cliente(base_sintetica, tmp_path):
    with TestClient(criar_app(_cfg(base_sintetica, tmp_path))) as c:
        yield c


@pytest.fixture
def logado(cliente):
    r = cliente.post("/api/login", json={"senha": SENHA}, headers=H)
    assert r.status_code == 200, r.text
    return cliente


# ------------------------------------------------------------------ acesso

def test_saude_e_publica_e_nao_vaza_nada(cliente):
    r = cliente.get("/api/saude")
    assert r.status_code == 200 and r.json() == {"ok": True}


@pytest.mark.parametrize("rota", ROTAS_GET)
def test_sem_login_e_401(cliente, rota):
    assert cliente.get(rota).status_code == 401


def test_revelar_sem_login_e_401(cliente):
    assert cliente.post("/api/revelar/1", headers=H).status_code == 401


def test_login_errado_401_e_certo_200(cliente):
    assert cliente.post("/api/login", json={"senha": "errada"}, headers=H).status_code == 401
    assert cliente.get("/api/eu").status_code == 401
    assert cliente.post("/api/login", json={"senha": SENHA}, headers=H).status_code == 200
    assert cliente.get("/api/eu").json() == {"autenticado": True}


def test_logout_encerra_a_sessao(logado):
    assert logado.post("/api/logout", headers=H).status_code == 200
    assert logado.get("/api/painel").status_code == 401


def test_forca_bruta_bloqueia_ate_com_senha_certa(base_sintetica, tmp_path):
    with TestClient(criar_app(_cfg(base_sintetica, tmp_path))) as c:
        for _ in range(5):
            assert c.post("/api/login", json={"senha": "x"}, headers=H).status_code == 401
        assert c.post("/api/login", json={"senha": SENHA}, headers=H).status_code == 429


def test_cookie_de_sessao_e_httponly_e_samesite_strict(cliente):
    r = cliente.post("/api/login", json={"senha": SENHA}, headers=H)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_cookie_seguro_quando_configurado(base_sintetica, tmp_path):
    cfg = _cfg(base_sintetica, tmp_path, cookie_seguro=True)
    with TestClient(criar_app(cfg), base_url="https://testserver") as c:
        r = c.post("/api/login", json={"senha": SENHA}, headers=H)
        assert "secure" in r.headers["set-cookie"].lower()


# ----------------------------------------------------------------- CSRF

def test_post_sem_cabecalho_portal_e_403(cliente):
    assert cliente.post("/api/login", json={"senha": SENHA}).status_code == 403


def test_post_com_origem_de_outro_site_e_403(cliente):
    r = cliente.post("/api/login", json={"senha": SENHA}, headers={**H, "Origin": "https://malicioso.example"})
    assert r.status_code == 403


def test_post_com_mesma_origem_passa(cliente):
    r = cliente.post("/api/login", json={"senha": SENHA}, headers={**H, "Origin": "http://testserver"})
    assert r.status_code == 200


# ------------------------------------------------------------- cabecalhos

def test_cabecalhos_de_seguranca(logado):
    r = logado.get("/api/painel")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"


# ---------------------------------------------------------------- dados

def test_painel(logado):
    j = logado.get("/api/painel").json()
    assert j["existe"] and j["total"] == 65 and j["novos_ultima_carga"] == 5


def test_respostas_nunca_trazem_dado_pessoal_cru(logado):
    for rota in ["/api/novos?carga=todas&por=200", "/api/alteracoes", "/api/painel", "/api/execucoes",
                 "/api/filtros", "/api/mercado?dimensao=marca", "/api/serie",
                 "/api/novos?carga=todas&q=SINT0000000000007"]:
        corpo = logado.get(rota).text
        assert "SINT0000" not in corpo and "Ficticio" not in corpo, rota  # chassi e proprietario nunca crus; placa e aberta por decisao do dono


def test_novos_com_filtros_e_paginacao(logado):
    j = logado.get("/api/novos", params={"carga": "todas", "marca": "Marca Gama", "por": 5, "pagina": 1}).json()
    assert j["total"] > 0 and len(j["linhas"]) <= 5
    assert all(l["marca"] == "Marca Gama" for l in j["linhas"])


def test_parametros_invalidos_viram_422_sem_vazar_detalhe(logado):
    assert logado.get("/api/novos?q=ab").status_code == 422
    assert logado.get("/api/novos?coluna_inventada=1").status_code == 422
    assert logado.get("/api/novos?de=ontem").status_code == 422
    assert logado.get("/api/mercado?dimensao=chassi").status_code == 422
    assert logado.get("/api/novos?pagina=0").status_code == 422
    assert logado.get("/api/novos?por=100000").status_code == 422


def test_injecao_sql_e_neutra(logado):
    r = logado.get("/api/novos", params={"carga": "todas", "marca": "x' OR '1'='1"})
    assert r.status_code == 200 and r.json()["total"] == 0
    r = logado.get("/api/novos", params={"carga": "todas", "q": "'; DROP TABLE emplacamentos; --"})
    assert r.status_code == 200 and r.json()["total"] == 0
    assert logado.get("/api/painel").json()["total"] == 65


def test_mercado_e_serie(logado):
    j = logado.get("/api/mercado?dimensao=marca").json()
    assert j["total"] == 65 and j["linhas"][0]["rotulo"] == "Marca Alfa"
    comp = logado.get("/api/mercado", params={"dimensao": "marca", "de": "2026-10-01", "ate": "2026-10-31",
                                              "comp_de": "2026-09-01", "comp_ate": "2026-09-30"}).json()
    assert "total_comp" in comp
    assert logado.get("/api/serie").json()["meses"][0] == "2026-08"


def test_alteracoes_e_execucoes(logado):
    assert logado.get("/api/alteracoes").json()["total"] == 1
    assert len(logado.get("/api/execucoes").json()) == 2


# ----------------------------------------------- revelar, exportar, auditoria

def _auditoria(tmp_path):
    arq = tmp_path / "logs" / "auditoria.jsonl"
    return arq.read_text(encoding="utf-8") if arq.exists() else ""


def test_revelar_devolve_completo_e_audita_sem_dado(logado, tmp_path):
    linha = logado.get("/api/novos", params={"carga": "todas", "q": "SINT0000000000007"}).json()["linhas"][0]
    r = logado.post(f"/api/revelar/{linha['_id']}", headers=H)
    assert r.status_code == 200 and r.json()["chassi"] == "SINT0000000000007"
    log = _auditoria(tmp_path)
    assert '"revelar"' in log and str(linha["_id"]) in log
    assert "SINT0000" not in log and "Ficticio" not in log and "SIN7A07" not in log


def test_revelar_id_inexistente_404(logado):
    assert logado.post("/api/revelar/99999", headers=H).status_code == 404


def test_exportar_csv_mascarado_limitado_e_auditado(base_sintetica, tmp_path):
    cfg = _cfg(base_sintetica, tmp_path, limite_export=10)
    with TestClient(criar_app(cfg)) as c:
        c.post("/api/login", json={"senha": SENHA}, headers=H)
        r = c.get("/api/exportar.csv", params={"carga": "todas"})
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        assert "attachment" in r.headers["content-disposition"]
        linhas = [l for l in r.text.splitlines() if l.strip()]
        assert len(linhas) == 1 + 10
        assert "SINT0000" not in r.text and "Ficticio" not in r.text
        # corte nunca e silencioso: cabecalhos e nome do arquivo dizem que e parcial
        assert r.headers["x-truncado"] == "1" and r.headers["x-total-registros"] == "65"
        assert r.headers["x-exportadas"] == "10"
        assert "PARCIAL_10_de_65" in r.headers["content-disposition"]
        log = _auditoria(tmp_path)
        assert '"exportar"' in log and "SINT0000" not in log


def test_exportar_com_busca_nao_registra_o_texto_buscado(base_sintetica, tmp_path):
    with TestClient(criar_app(_cfg(base_sintetica, tmp_path))) as c:
        c.post("/api/login", json={"senha": SENHA}, headers=H)
        c.get("/api/exportar.csv", params={"carga": "todas", "q": "SINT0000000000007"})
        assert "SINT0000" not in _auditoria(tmp_path)


def test_celula_csv_neutraliza_formulas():
    assert _celula_csv("=1+1").startswith("'")
    assert _celula_csv("+cmd").startswith("'") and _celula_csv("@x").startswith("'")
    assert _celula_csv("-1").startswith("'")
    assert _celula_csv("normal") == "normal"


def test_login_ok_e_falha_sao_auditados_sem_senha(base_sintetica, tmp_path):
    with TestClient(criar_app(_cfg(base_sintetica, tmp_path))) as c:
        c.post("/api/login", json={"senha": "errada-secreta"}, headers=H)
        c.post("/api/login", json={"senha": SENHA}, headers=H)
    log = _auditoria(tmp_path)
    assert "login_falha" in log and "login_ok" in log
    assert "errada-secreta" not in log and SENHA not in log
    for linha in log.splitlines():
        json.loads(linha)


# --------------------------------------------------------- limite global

def test_limite_global_de_requisicoes(base_sintetica, tmp_path):
    cfg = _cfg(base_sintetica, tmp_path, limite_requisicoes_min=5)
    with TestClient(criar_app(cfg)) as c:
        codigos = [c.get("/api/saude").status_code for _ in range(7)]
    assert codigos[:5] == [200] * 5 and 429 in codigos[5:]


def test_limite_de_revelar_por_minuto(base_sintetica, tmp_path):
    cfg = _cfg(base_sintetica, tmp_path, limite_revelar_min=2)
    with TestClient(criar_app(cfg)) as c:
        c.post("/api/login", json={"senha": SENHA}, headers=H)
        cod = [c.post("/api/revelar/1", headers=H).status_code for _ in range(4)]
    assert cod[:2] == [200, 200] and cod[2] == 429


# -------------------------------------------------- configuracao / boot

def test_nao_sobe_sem_senha_ou_segredo(monkeypatch, tmp_path):
    for k in ("PORTAL_SENHA_HASH", "PORTAL_SEGREDO"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("PORTAL_DADOS", str(tmp_path))
    with pytest.raises(RuntimeError, match="PORTAL_SENHA_HASH"):
        config_do_ambiente()
    monkeypatch.setenv("PORTAL_SENHA_HASH", gerar_hash_senha("x", 1000))
    with pytest.raises(RuntimeError, match="PORTAL_SEGREDO"):
        config_do_ambiente()
    monkeypatch.setenv("PORTAL_SEGREDO", "curto")
    with pytest.raises(RuntimeError, match="32"):
        config_do_ambiente()
    monkeypatch.setenv("PORTAL_SEGREDO", "x" * 40)
    assert config_do_ambiente().dados == tmp_path


def test_hash_de_senha_invalido_nao_sobe(monkeypatch, tmp_path):
    monkeypatch.setenv("PORTAL_DADOS", str(tmp_path))
    monkeypatch.setenv("PORTAL_SENHA_HASH", "senha-em-texto-puro")
    monkeypatch.setenv("PORTAL_SEGREDO", "x" * 40)
    with pytest.raises(RuntimeError, match="hash"):
        config_do_ambiente()


def test_base_sem_primeira_carga_responde_sem_quebrar(tmp_path):
    cfg = Config(dados=tmp_path / "nada", senha_hash=gerar_hash_senha(SENHA, 1000), segredo="s" * 48,
                 log_dir=tmp_path / "logs")
    with TestClient(criar_app(cfg)) as c:
        c.post("/api/login", json={"senha": SENHA}, headers=H)
        assert c.get("/api/painel").json() == {"existe": False}
        assert c.get("/api/novos").json()["total"] == 0
        assert c.get("/api/execucoes").json() == []


# ------------------------------------------- log de acesso sem query string

def test_log_de_acesso_do_uvicorn_nao_grava_a_busca(base_sintetica, tmp_path):
    import logging
    criar_app(_cfg(base_sintetica, tmp_path))
    capturado = []

    class Cap(logging.Handler):
        def emit(self, record):
            capturado.append(record.getMessage())

    log = logging.getLogger("uvicorn.access")
    h = Cap()
    log.addHandler(h)
    log.setLevel(logging.INFO)
    try:
        log.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET",
                 "/api/novos?carga=todas&q=SINT0000000000007&por=25", "1.1", 200)
    finally:
        log.removeHandler(h)
    assert capturado and "SINT0000" not in capturado[0]
    assert "/api/novos" in capturado[0]


# ---------------------------------------- hash em base64 (compose interpreta '$')

def test_hash_pode_vir_em_base64_sem_cifrao(monkeypatch, tmp_path):
    import base64
    h = gerar_hash_senha("x" * 12, 1000)
    b64 = base64.b64encode(h.encode()).decode()
    assert "$" not in b64
    monkeypatch.setenv("PORTAL_DADOS", str(tmp_path))
    monkeypatch.delenv("PORTAL_SENHA_HASH", raising=False)
    monkeypatch.setenv("PORTAL_SENHA_HASH_B64", b64)
    monkeypatch.setenv("PORTAL_SEGREDO", "x" * 40)
    assert config_do_ambiente().senha_hash == h


def test_hash_base64_invalido_nao_sobe(monkeypatch, tmp_path):
    monkeypatch.setenv("PORTAL_DADOS", str(tmp_path))
    monkeypatch.delenv("PORTAL_SENHA_HASH", raising=False)
    monkeypatch.setenv("PORTAL_SENHA_HASH_B64", "###nao-e-base64###")
    monkeypatch.setenv("PORTAL_SEGREDO", "x" * 40)
    with pytest.raises(RuntimeError, match="hash"):
        config_do_ambiente()


# ------------------------------------------------- auditoria que nao consegue gravar (bug real do deploy)
# No servidor a pasta de logs nasceu do root e o usuario do portal nao conseguia gravar: o login dava 500 mesmo
# com a senha certa. Login nao pode depender do log; ja o acesso a dado pessoal (revelar/exportar) nao pode
# acontecer sem registro.

@pytest.fixture
def cliente_log_quebrado(base_sintetica, tmp_path):
    arquivo = tmp_path / "arquivo-comum"
    arquivo.write_text("x")  # um arquivo no lugar de pasta: qualquer gravacao em baixo dele falha
    cfg = Config(dados=base_sintetica["dados"], senha_hash=gerar_hash_senha(SENHA, 1000), segredo="s" * 48,
                 log_dir=arquivo / "logs")
    with TestClient(criar_app(cfg), raise_server_exceptions=False) as c:
        yield c


def test_login_funciona_mesmo_se_o_log_nao_grava(cliente_log_quebrado):
    c = cliente_log_quebrado
    assert c.post("/api/login", json={"senha": "errada"}, headers=H).status_code == 401
    assert c.post("/api/login", json={"senha": SENHA}, headers=H).status_code == 200
    assert c.get("/api/painel").status_code == 200


def test_revelar_e_exportar_recusam_se_o_log_nao_grava(cliente_log_quebrado):
    c = cliente_log_quebrado
    assert c.post("/api/login", json={"senha": SENHA}, headers=H).status_code == 200
    r = c.post("/api/revelar/1", headers=H)
    assert r.status_code == 503 and "auditoria" in r.json()["detail"]
    r = c.get("/api/exportar.csv")
    assert r.status_code == 503


# ------------------------------------------------------------------ robo do BI (status + fotos desfocadas)

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture
def logado_robo(base_sintetica, tmp_path):
    diag = tmp_path / "diagnostico"
    diag.mkdir()
    hoje = dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))).date().isoformat()  # "hoje" em Brasilia, nunca fixo
    (diag / "agenda.json").write_text(json.dumps({
        "dia": hoje, "rodadas": 1, "sucesso": True, "ultima_rodada": "2026-12-09T09:31:00+00:00",
        "ultimo": {"ok": True, "esperado": 24103, "fonte_atualizada": "02/12/2026", "arquivo": "emplacamentos_x.xlsx",
                   "tentativas": [{"n": 1, "modo": "Dados com layout atual", "ok": True}], "quando": "2026-12-09T09:31:00+00:00"}}),
        encoding="utf-8")
    for nome in ("login.png", "exportar_excel.png", "dialogo_exportar.png"):
        (diag / nome).write_bytes(PNG)
    (diag / "mapa.json").write_text("{}", encoding="utf-8")
    with TestClient(criar_app(_cfg(base_sintetica, tmp_path, diagnostico=diag))) as c:
        assert c.post("/api/login", json={"senha": SENHA}, headers=H).status_code == 200
        yield c


def test_robo_exige_login(cliente):
    assert cliente.get("/api/robo").status_code == 401
    assert cliente.get("/api/robo/foto/login.png").status_code == 401


def test_robo_mostra_a_ultima_rodada_e_lista_as_fotos_em_ordem_do_fluxo(logado_robo):
    r = logado_robo.get("/api/robo").json()
    assert r["existe"] is True and r["ultimo"]["esperado"] == 24103 and r["sucesso_hoje"] is True
    assert [f["nome"] for f in r["fotos"]] == ["login.png", "exportar_excel.png", "dialogo_exportar.png"]


def test_foto_do_robo_e_servida_como_png_e_so_da_pasta(logado_robo):
    r = logado_robo.get("/api/robo/foto/exportar_excel.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content == PNG
    for ruim in ("mapa.json", "..%2Fsegredos%2Fbi.env", "nao_existe.png", "ETAPA.PNG"):
        assert logado_robo.get(f"/api/robo/foto/{ruim}").status_code == 404


def test_robo_sem_pasta_configurada_responde_que_nao_existe(logado):
    assert logado.get("/api/robo").json() == {"existe": False}


def test_exportar_csv_completo_nao_e_marcado_como_parcial(base_sintetica, tmp_path):
    cfg = _cfg(base_sintetica, tmp_path, limite_export=5000)
    with TestClient(criar_app(cfg)) as c:
        c.post("/api/login", json={"senha": SENHA}, headers=H)
        r = c.get("/api/exportar.csv", params={"carga": "todas"})
        assert r.headers["x-truncado"] == "0" and r.headers["x-exportadas"] == "65"
        assert "PARCIAL" not in r.headers["content-disposition"]


# ------------------------------------------- atras do tunel (Tailscale Funnel na rede do projeto)

def _login_errado(c, xff):
    return c.post("/api/login", json={"senha": "x"}, headers={**H, "X-Forwarded-For": xff}).status_code


def test_atras_do_tunel_o_bloqueio_e_por_visitante_e_nao_para_todos(base_sintetica, tmp_path):
    # o tunel chega por um IP privado da rede do projeto e informa o visitante real no X-Forwarded-For
    with TestClient(criar_app(_cfg(base_sintetica, tmp_path)), client=("172.18.0.9", 50000)) as c:
        for _ in range(5):
            assert _login_errado(c, "203.0.113.7") == 401
        assert _login_errado(c, "203.0.113.7") == 429          # o atacante fica bloqueado
        r = c.post("/api/login", json={"senha": SENHA}, headers={**H, "X-Forwarded-For": "198.51.100.20"})
        assert r.status_code == 200                              # quem chega de outro IP continua entrando


def test_x_forwarded_for_falso_nao_engana_o_bloqueio(base_sintetica, tmp_path):
    # o visitante pode mandar um X-Forwarded-For inventado; o tunel acrescenta o IP real no FIM. Vale o ultimo.
    with TestClient(criar_app(_cfg(base_sintetica, tmp_path)), client=("172.18.0.9", 50000)) as c:
        for i in range(5):
            assert _login_errado(c, f"10.0.0.{i}, 203.0.113.7") == 401
        assert _login_errado(c, "1.2.3.4, 203.0.113.7") == 429


def test_x_forwarded_for_so_vale_quando_vem_da_rede_privada(base_sintetica, tmp_path):
    # conexao direta de IP publico (sem tunel) nao pode escolher o proprio IP pelo cabecalho
    with TestClient(criar_app(_cfg(base_sintetica, tmp_path)), client=("93.184.216.34", 50000)) as c:
        for i in range(5):
            assert _login_errado(c, f"198.51.100.{i}") == 401
        assert _login_errado(c, "198.51.100.99") == 429
