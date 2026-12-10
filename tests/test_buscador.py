"""Buscador (parte 2): robo que loga no site com usuario e senha e, por enquanto, so MAPEIA as telas (diagnostico).

Principios testados: credencial so de arquivo 600; senha nunca aparece em saida, log ou arquivo; uma unica tentativa
de login (sem martelar o site); para sozinho diante de captcha; nenhuma linha de tabela vai para o mapa; screenshots
com os dados desfocados. O site e FALSO (tests/site_falso.py)."""
import json
import os
import stat

import pytest

from buscador.credenciais import ErroCredenciais, carregar_credenciais
from buscador.mapa import extrair_rotulos, ocultar, url_publica
from tests import site_falso


# ------------------------------------------------------------------ credenciais

def escrever(tmp_path, texto, modo=0o600):
    p = tmp_path / "bi.env"
    p.write_text(texto, encoding="utf-8")
    p.chmod(modo)
    return p


def test_credenciais_lidas_do_arquivo_sem_interpretar_shell(tmp_path):
    p = escrever(tmp_path, '# comentario\nBI_USUARIO=a@b.c\nBI_SENHA=Sen#ha $x "y"=1\nBI_URL=https://exemplo.invalid/x\n')
    c = carregar_credenciais(p)
    assert c == {"usuario": "a@b.c", "senha": 'Sen#ha $x "y"=1', "url": "https://exemplo.invalid/x"}


def test_url_padrao_e_a_do_dashboard(tmp_path):
    c = carregar_credenciais(escrever(tmp_path, "BI_USUARIO=a\nBI_SENHA=b\n"))
    assert c["url"] == "https://bi-scania.com.br/dashboard-truck"


def test_arquivo_ausente_ou_incompleto_e_recusado_sem_vazar_valores(tmp_path):
    with pytest.raises(ErroCredenciais, match="ausente"):
        carregar_credenciais(tmp_path / "nao_existe.env")
    with pytest.raises(ErroCredenciais) as e:
        carregar_credenciais(escrever(tmp_path, "BI_USUARIO=a\nBI_SENHA=\n"))
    assert "BI_SENHA" in str(e.value)


def test_arquivo_legivel_por_outros_e_recusado(tmp_path):
    p = escrever(tmp_path, "BI_USUARIO=a\nBI_SENHA=segredo-x\n", modo=0o644)
    with pytest.raises(ErroCredenciais, match="600") as e:
        carregar_credenciais(p)
    assert "segredo-x" not in str(e.value)


# ------------------------------------------------------------------ funcoes puras do mapa

def test_url_publica_corta_query_e_fragmento():
    assert url_publica("https://x.invalid/a/b?token=SEGREDO&u=1#frag") == "https://x.invalid/a/b"


def test_extrair_rotulos_pega_so_o_valor_logo_abaixo():
    linhas = ["QUANTIDADE DE REGISTROS", "24.103", "", "ÚLTIMA ATUALIZAÇÃO", "09/12/2026", "outra coisa"]
    r = extrair_rotulos(linhas, ["QUANTIDADE DE REGISTROS", "ÚLTIMA ATUALIZAÇÃO", "PERÍODO SELECIONADO"])
    assert r == {"QUANTIDADE DE REGISTROS": "24.103", "ÚLTIMA ATUALIZAÇÃO": "09/12/2026"}


def test_ocultar_remove_segredos_e_emails():
    t = ocultar("erro com Sen#ha e dono@exemplo.com", ["Sen#ha"])
    assert "Sen#ha" not in t and "dono@exemplo.com" not in t


# ------------------------------------------------------------------ robo contra o site falso

pw = pytest.importorskip("playwright.sync_api", reason="playwright ausente: roda no CI dentro da imagem")
from buscador.diagnostico import diagnosticar  # noqa: E402

os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/opt/pw-browsers")


@pytest.fixture
def site():
    srv, url, chamadas = site_falso.iniciar()
    yield url, chamadas
    srv.shutdown()


def rodar(url, tmp_path, senha=site_falso.SENHA):
    cred = {"usuario": site_falso.USUARIO, "senha": senha, "url": url}
    return diagnosticar(cred, tmp_path / "saida", args_navegador=["--no-sandbox"])


def tudo(tmp_path, r):
    return json.dumps(r, ensure_ascii=False) + "".join(
        p.read_text(encoding="utf-8") for p in (tmp_path / "saida").glob("*.json"))


def test_diagnostico_loga_navega_e_mapeia(site, tmp_path):
    url, chamadas = site
    r = rodar(url, tmp_path)
    assert r["login"] == "ok" and r["captcha"] is False and chamadas["login"] == 1
    etapas = {e["etapa"]: e for e in r["etapas"]}
    assert {"login", "apos_login", "menu_caminhoes", "exportar_excel"} <= set(etapas)
    assert any(i["tipo"] == "password" for i in etapas["login"]["inputs"])
    # menu de SPA: renderizado depois do carregamento e feito de div (nao e botao nem link)
    assert "Caminhões" in etapas["apos_login"]["clicaveis"]
    assert etapas["exportar_excel"]["rotulos"]["QUANTIDADE DE REGISTROS"] == "24.103"
    assert "Exportar dados" in etapas["exportar_excel"]["botoes"]
    assert "127.0.0.1" in " ".join(r["hosts"])
    assert (tmp_path / "saida" / "exportar_excel.png").stat().st_size > 1000


def test_senha_usuario_linhas_e_tokens_nunca_aparecem_na_saida(site, tmp_path):
    url, _ = site
    r = rodar(url, tmp_path)
    saida = tudo(tmp_path, r)
    for proibido in (site_falso.SENHA, site_falso.USUARIO, "SINT0000", "SIN1A01", "SEGREDO"):
        assert proibido not in saida


def test_senha_errada_tem_uma_unica_tentativa_e_nao_insiste(site, tmp_path):
    url, chamadas = site
    r = rodar(url, tmp_path, senha="errada")
    assert r["login"] == "falhou" and chamadas["login"] == 1
    assert "errada" not in tudo(tmp_path, r)


def test_captcha_para_antes_de_digitar_a_senha(tmp_path):
    srv, url, chamadas = site_falso.iniciar(com_captcha=True)
    try:
        r = rodar(url, tmp_path)
    finally:
        srv.shutdown()
    assert r["captcha"] is True and r["login"] == "nao_tentado" and chamadas["login"] == 0


def test_registra_o_post_do_login_so_com_caminho_e_status(site, tmp_path):
    url, _ = site
    r = rodar(url, tmp_path)
    assert r["login_post"]["status"] in (200, 302) and r["login_post"]["caminho"] == "/login"
    assert "?" not in json.dumps(r["login_post"])


def test_senha_errada_mostra_o_aviso_da_tela_e_o_status(site, tmp_path):
    url, _ = site
    r = rodar(url, tmp_path, senha="errada")
    assert r["login"] == "falhou"
    assert any("inválidas" in a for e in r["etapas"] for a in e["avisos"])


def test_site_spa_com_botao_e_envio_atrasado_loga_sem_falso_negativo(tmp_path):
    srv, url, chamadas = site_falso.iniciar(spa=True)
    try:
        r = rodar(url, tmp_path)
    finally:
        srv.shutdown()
    assert r["login"] == "ok" and chamadas["login"] == 1 and r["login_post"]["status"] == 200
    assert {"menu_caminhoes", "exportar_excel"} <= {e["etapa"] for e in r["etapas"]}


def test_spa_com_senha_errada_e_rejeicao_clara_com_uma_unica_tentativa(tmp_path):
    srv, url, chamadas = site_falso.iniciar(spa=True)
    try:
        r = rodar(url, tmp_path, senha="errada")
    finally:
        srv.shutdown()
    assert r["login"] == "falhou" and r["login_post"]["status"] == 401 and chamadas["login"] == 1


def test_mapa_traz_aria_labels_linhas_de_texto_e_cliques_sem_celulas_de_tabela(site, tmp_path):
    url, _ = site
    r = rodar(url, tmp_path)
    etapas = {e["etapa"]: e for e in r["etapas"]}
    assert "button:Caminhões" in etapas["apos_login"]["aria"]
    texto = etapas["exportar_excel"]["linhas_texto"]
    assert "QUANTIDADE DE REGISTROS" in texto and "CHASSI" in texto            # cabecalho de coluna e rotulo, sim
    assert not any("SINT" in l or "SIN1A01" in l for l in texto)               # celula de tabela, nunca
    assert any("Caminhões" in c["alvo"] for c in r["cliques"]) and r["cliques"][0]["etapa"] == "menu_caminhoes"
    assert all("?" not in c["alvo"] for c in r["cliques"])


def test_mapa_traz_o_esboco_do_dom_externo_para_achar_menus_so_de_icone(site, tmp_path):
    url, _ = site
    r = rodar(url, tmp_path)
    esboco = {e["etapa"]: e for e in r["etapas"]}["apos_login"]["esboco"]
    assert any(l.strip().startswith("div#nav") for l in esboco) and any("#m" in l and "button" in l for l in esboco)
    assert all(len(l) <= 160 for l in esboco) and len(esboco) <= 160


def test_mapa_lista_visuais_do_power_bi_sem_texto_de_tabela(site, tmp_path):
    url, _ = site
    r = rodar(url, tmp_path)
    etapas = {e["etapa"]: e for e in r["etapas"]}
    v = etapas["apos_login"]["visuais"]
    assert any(x["classe"].startswith("visual-actionButton") and x["aria"] == "Menu da pagina" and len(x["caixa"]) == 4 for x in v)
    assert "SINT" not in json.dumps(etapas["exportar_excel"]["visuais"])


def test_menu_so_no_relatorio_abre_o_icone_do_canto_e_acha_exportar_excel(tmp_path):
    srv, url, chamadas = site_falso.iniciar(menu_pbi=True)
    try:
        r = rodar(url, tmp_path)
    finally:
        srv.shutdown()
    etapas = [e["etapa"] for e in r["etapas"]]
    assert etapas == ["login", "apos_login", "menu_caminhoes", "menu_relatorio", "exportar_excel"]
    assert r["erro"] is None and r["cliques"][0]["etapa"] == "menu_relatorio"
    assert r["etapas"][-1]["rotulos"]["QUANTIDADE DE REGISTROS"] == "24.103"


# ------------------------------------------------------------------ leitura e validacao dos cards (puro)

from buscador.mapa import ler_cartoes, validar_cartoes  # noqa: E402

CARTOES_OK = [
    "QUANTIDADE DE REGISTROS: 24.103",
    "ÚLTIMA ATUALIZAÇÃO: 02/12/2026",
    "PERÍODO SELECIONADO: 01/08/2021 A 08/12/2026",
    "Pré-Filtros realizados: Apenas PJ e PF | Caminhão | Segmentos Pesados e Semi-Pesados",
    "Chassis Enriquecidos\nSIM",
]


def test_cartoes_lidos_do_texto_da_pagina():
    c = ler_cartoes(CARTOES_OK)
    assert c == {"esperado": 24103, "fonte_atualizada": "02/12/2026", "periodo": "01/08/2021 A 08/12/2026",
                 "prefiltros": "Apenas PJ e PF | Caminhão | Segmentos Pesados e Semi-Pesados", "chassis_enriquecidos": "SIM"}
    assert validar_cartoes(c) is None


def test_cartoes_ausentes_viram_erro_de_leitura_e_nao_chute():
    c = ler_cartoes(["ÚLTIMA ATUALIZAÇÃO: 02/12/2026"])
    assert validar_cartoes(c)[0] == "leitura"


@pytest.mark.parametrize("mexer", [
    lambda t: [x.replace("Caminhão", "Ônibus") for x in t],
    lambda t: [x.replace("Apenas PJ e PF", "Todos") for x in t],
    lambda t: [x.replace("SIM", "NÃO") for x in t],
])
def test_prefiltro_ou_chassis_diferente_barra_a_exportacao(mexer):
    r = validar_cartoes(ler_cartoes(mexer(CARTOES_OK)))
    assert r is not None and r[0] == "prefiltro_diferente"


# ------------------------------------------------------------------ exportacao (robo completo contra o site falso)

import zipfile  # noqa: E402

from buscador.exportar import exportar  # noqa: E402


def exportar_em(url, tmp_path, senha=site_falso.SENHA):
    cred = {"usuario": site_falso.USUARIO, "senha": senha, "url": url}
    destino = tmp_path / "entrada"
    destino.mkdir(exist_ok=True)
    r = exportar(cred, destino, tmp_path / "saida", args_navegador=["--no-sandbox"], tempo_ms=15000, espera_download_s=20)
    return r, destino


def arquivos(destino):
    return sorted(p.name for p in destino.iterdir())


def test_exportacao_baixa_o_xlsx_e_grava_o_sidecar_para_o_coletor(tmp_path):
    srv, url, chamadas = site_falso.iniciar(exportacao=True)
    try:
        r, destino = exportar_em(url, tmp_path)
    finally:
        srv.shutdown()
    assert r["ok"] is True, r
    nomes = arquivos(destino)
    xlsx = [n for n in nomes if n.endswith(".xlsx")]
    assert len(xlsx) == 1 and nomes == sorted([xlsx[0], xlsx[0] + ".json"])      # nada de arquivo parcial sobrando
    assert zipfile.is_zipfile(destino / xlsx[0])
    meta = json.loads((destino / (xlsx[0] + ".json")).read_text(encoding="utf-8"))
    assert meta == {"esperado": 24103, "fonte_atualizada": "02/12/2026", "periodo": "01/08/2021 A 08/12/2026"}
    assert chamadas["downloads"] == ["layout"] and chamadas["login"] == 1
    assert site_falso.SENHA not in json.dumps(r, ensure_ascii=False)
    assert r["esperado"] == 24103 and r["arquivo"] == xlsx[0]


def test_exportacao_funciona_quando_os_tres_pontos_nao_tem_rotulo(tmp_path):
    srv, url, chamadas = site_falso.iniciar(exportacao=True, mais_sem_rotulo=True)
    try:
        r, destino = exportar_em(url, tmp_path)
    finally:
        srv.shutdown()
    assert r["ok"] is True, r


def test_falha_do_powerbi_tenta_aba_nova_e_depois_dados_resumidos(tmp_path):
    srv, url, chamadas = site_falso.iniciar(exportacao=True, falhas_export=2, rede_ocupada=True)
    try:
        r, destino = exportar_em(url, tmp_path)
    finally:
        srv.shutdown()
    assert r["ok"] is True, r
    assert chamadas["downloads"] == ["layout", "layout", "resumido"]
    assert [t["ok"] for t in r["tentativas"]] == [False, False, True]
    assert chamadas["login"] == 1                      # a sessao e reaproveitada: uma unica tentativa de login


def test_tres_falhas_nao_deixam_arquivo_nem_sidecar(tmp_path):
    srv, url, chamadas = site_falso.iniciar(exportacao=True, falhas_export=9)
    try:
        r, destino = exportar_em(url, tmp_path)
    finally:
        srv.shutdown()
    assert r["ok"] is False and r["categoria"] == "download"
    assert "criar o arquivo" in r["motivo"]
    assert arquivos(destino) == [] and len(chamadas["downloads"]) == 3


def test_prefiltro_diferente_aborta_antes_de_baixar(tmp_path):
    srv, url, chamadas = site_falso.iniciar(exportacao=True, prefiltro="Todos | Onibus")
    try:
        r, destino = exportar_em(url, tmp_path)
    finally:
        srv.shutdown()
    assert r["ok"] is False and r["categoria"] == "prefiltro_diferente"
    assert chamadas["downloads"] == [] and arquivos(destino) == []


def test_capacidade_do_powerbi_indisponivel_para_na_hora_sem_insistir(tmp_path):
    srv, url, chamadas = site_falso.iniciar(exportacao=True, sem_capacidade=True)
    try:
        r, destino = exportar_em(url, tmp_path)
    finally:
        srv.shutdown()
    assert r["ok"] is False and r["categoria"] == "capacidade_indisponivel"
    assert len(r["tentativas"]) == 1 and arquivos(destino) == []
    assert r["tentativas"][0]["motivo"]                   # cada tentativa guarda o proprio motivo


def test_cards_que_demoram_a_carregar_sao_esperados(tmp_path):
    srv, url, chamadas = site_falso.iniciar(exportacao=True, cards_atrasados=True)
    try:
        r, destino = exportar_em(url, tmp_path)
    finally:
        srv.shutdown()
    assert r["ok"] is True, r["tentativas"]


def test_exportar_dados_coberto_por_camada_invisivel_e_clicado_por_outro_metodo(tmp_path):
    # Power BI real (09/12): o menu abriu, mas o clique normal em "Exportar dados" estourou o tempo e o dialogo nunca abriu.
    srv, url, chamadas = site_falso.iniciar(exportacao=True, menu_coberto=True)
    try:
        r, destino = exportar_em(url, tmp_path)
    finally:
        srv.shutdown()
    assert r["ok"] is True, r["cliques"]
    assert chamadas["downloads"] == ["layout"] and len(r["tentativas"]) == 1
    exp = [c["alvo"] for c in r["cliques"] if c["etapa"] == "exportar_dados"]
    assert any("intercepts pointer events" in a for a in exp), exp      # o log diz POR QUE o clique normal falhou
    assert exp[-1] == "metodo=js", exp                                  # e qual metodo abriu o dialogo


def test_botao_exportar_do_dialogo_coberto_tambem_e_clicado_uma_unica_vez(tmp_path):
    srv, url, chamadas = site_falso.iniciar(exportacao=True, exportar_coberto=True)
    try:
        r, destino = exportar_em(url, tmp_path)
    finally:
        srv.shutdown()
    assert r["ok"] is True, r["cliques"]
    assert chamadas["downloads"] == ["layout"]                          # nunca exporta duas vezes
    conf = [c["alvo"] for c in r["cliques"] if c["etapa"] == "confirmar_exportar"]
    assert any("intercepts pointer events" in a for a in conf), conf
