"""Coletor do servidor: pega .xlsx/.csv soltos na pasta `entrada/`, roda a skill (sem edita-la) e publica a base.

Principios testados: nunca toca na base se a skill recusar; nunca reprocessa arquivo rejeitado; ignora arquivo
ainda sendo copiado; so uma instancia por vez; status/alerta sem nenhum dado pessoal; autocura a partir do backup.
Dados 100% sinteticos (gerados pela propria skill em pasta temporaria).
"""
import datetime as dt
import fcntl
import json
import os

import pytest

from coletor.ingestao import ciclo, saude
from portal.dados import STATUS_COLETOR, Base
from portal.skill_ref import carregar_skill
from tests.sintetico import gerar_xlsx, linha_sintetica

AGORA = dt.datetime(2026, 12, 9, 12, 0, 0)


@pytest.fixture
def amb(tmp_path):
    dados, entrada = tmp_path / "dados", tmp_path / "entrada"
    dados.mkdir()
    entrada.mkdir()
    return dados, entrada


def soltar(entrada, nome, de=1, ate=60, idade_s=3600, linhas=None):
    """Cria um export sintetico na entrada, com mtime antigo (ja 'estavel')."""
    linhas = linhas if linhas is not None else [linha_sintetica(i) for i in range(de, ate + 1)]
    caminho = gerar_xlsx(entrada / nome, linhas)
    t = AGORA.timestamp() - idade_s
    os.utime(caminho, (t, t))
    return caminho


def status(dados):
    return json.loads((dados / STATUS_COLETOR).read_text(encoding="utf-8"))


# ------------------------------------------------------------------ caminho feliz

def test_primeira_carga_cria_a_base_publica_e_limpa_a_entrada(amb):
    dados, entrada = amb
    soltar(entrada, "export1.xlsx")
    r = ciclo(dados, entrada, agora=AGORA)
    assert r["processados"] == 1 and r["erros"] == 0
    assert Base(dados).existe() and carregar_skill().verificar(dados)["ok"] is True
    assert not list(entrada.glob("*.xlsx"))                       # entrada limpa
    assert list((dados / "exports").glob("export_*"))              # o bruto fica arquivado pela skill
    s = status(dados)
    assert s["ultimo_sucesso"]["linhas_lidas"] == 60 and s["ultimo_sucesso"]["novos"] == 60
    assert s["aguardando"] == 0 and s["ultimo_erro"] is None


def test_varios_arquivos_entram_do_mais_antigo_para_o_mais_novo(amb):
    dados, entrada = amb
    soltar(entrada, "b_novo.xlsx", de=1, ate=65, idade_s=3600)   # contem os 60 + 5 novos
    soltar(entrada, "a_velho.xlsx", de=1, ate=60, idade_s=7200)
    r = ciclo(dados, entrada, agora=AGORA)
    assert r["processados"] == 2
    st = carregar_skill().status(dados, agora=AGORA)
    assert st["total"] == 65


def test_arquivo_ainda_sendo_copiado_e_ignorado_ate_ficar_estavel(amb):
    dados, entrada = amb
    soltar(entrada, "export.xlsx", idade_s=5)                      # 5 s atras: pode estar no meio do scp
    r = ciclo(dados, entrada, agora=AGORA, estabilidade_s=60)
    assert r["processados"] == 0 and r["aguardando"] == 1 and not Base(dados).existe()
    r = ciclo(dados, entrada, agora=AGORA + dt.timedelta(seconds=120), estabilidade_s=60)
    assert r["processados"] == 1 and Base(dados).existe()


def test_ignora_temporarios_ocultos_e_outros_tipos(amb):
    dados, entrada = amb
    for nome in (".oculto.xlsx", "~$aberto.xlsx", "texto.txt", "parcial.xlsx.part", "export.xlsx.json"):
        (entrada / nome).write_text("x")
        os.utime(entrada / nome, (AGORA.timestamp() - 3600,) * 2)
    r = ciclo(dados, entrada, agora=AGORA)
    assert r["processados"] == 0 and r["aguardando"] == 0 and r["erros"] == 0


def test_metadados_opcionais_em_arquivo_ao_lado(amb):
    dados, entrada = amb
    soltar(entrada, "export.xlsx")
    (entrada / "export.xlsx.json").write_text(json.dumps(
        {"esperado": "60", "fonte_atualizada": "01/12/2026", "periodo": "01/08/2026 a 01/12/2026"}))
    assert ciclo(dados, entrada, agora=AGORA)["processados"] == 1
    assert not (entrada / "export.xlsx.json").exists()             # sidecar some junto com o arquivo
    assert carregar_skill().status(dados, agora=AGORA)["fonte_atualizada"] == "2026-12-01"


# ------------------------------------------------------------------ recusas (a base nunca e tocada)

def test_total_diferente_do_esperado_e_rejeitado_e_a_base_fica_intacta(amb):
    dados, entrada = amb
    soltar(entrada, "ok.xlsx", idade_s=7200)
    ciclo(dados, entrada, agora=AGORA)
    antes = carregar_skill().impressao_digital(dados / "emplacamentos.db")
    soltar(entrada, "novo.xlsx", de=1, ate=70)
    (entrada / "novo.xlsx.json").write_text(json.dumps({"esperado": 999}))
    r = ciclo(dados, entrada, agora=AGORA)
    assert r["processados"] == 0 and r["erros"] == 1
    assert carregar_skill().impressao_digital(dados / "emplacamentos.db") == antes
    rej = sorted(p.name for p in (entrada / "rejeitados").iterdir())
    assert any(n.endswith("novo.xlsx") for n in rej) and any(n.endswith(".erro.json") for n in rej)
    assert not list(entrada.glob("*.xlsx"))
    assert status(dados)["ultimo_erro"]["tipo"] == "total_diferente"
    # e nao reprocessa o rejeitado no ciclo seguinte
    r2 = ciclo(dados, entrada, agora=AGORA)
    assert r2["processados"] == 0 and r2["erros"] == 0


def test_metadado_ilegivel_rejeita_o_arquivo(amb):
    dados, entrada = amb
    soltar(entrada, "export.xlsx")
    (entrada / "export.xlsx.json").write_text("{isto nao e json")
    r = ciclo(dados, entrada, agora=AGORA)
    assert r["erros"] == 1 and not Base(dados).existe()


def test_status_e_alerta_nunca_trazem_dado_pessoal(amb):
    dados, entrada = amb
    dup = [linha_sintetica(1), dict(linha_sintetica(1), MODELO="Modelo Diferente")]  # mesmo chassi, dados diferentes
    soltar(entrada, "dup.xlsx", linhas=dup)
    r = ciclo(dados, entrada, agora=AGORA)
    assert r["erros"] == 1
    texto = (dados / STATUS_COLETOR).read_text(encoding="utf-8")
    assert "SINT0000" not in texto and "Modelo" not in texto      # nem chassi nem conteudo de linha
    assert status(dados)["ultimo_erro"]["tipo"] == "chave_duplicada"


# ------------------------------------------------------------------ concorrencia e saude

def test_so_uma_instancia_por_vez(amb):
    dados, entrada = amb
    soltar(entrada, "export.xlsx")
    with open(dados / ".coletor.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        r = ciclo(dados, entrada, agora=AGORA)
    assert r["resultado"] == "ocupado" and r["processados"] == 0
    assert (entrada / "export.xlsx").exists() and not Base(dados).existe()


def test_batimento_prova_que_o_coletor_esta_vivo(amb):
    dados, entrada = amb
    assert saude(dados, intervalo_s=60, agora=AGORA) is False      # nunca rodou
    ciclo(dados, entrada, agora=AGORA)
    assert saude(dados, intervalo_s=60, agora=AGORA + dt.timedelta(seconds=100)) is True
    assert saude(dados, intervalo_s=60, agora=AGORA + dt.timedelta(seconds=400)) is False


# ------------------------------------------------------------------ autocura

def test_base_corrompida_e_restaurada_do_backup_e_o_arquivo_e_tentado_de_novo(amb):
    dados, entrada = amb
    soltar(entrada, "export1.xlsx", idade_s=7200)
    ciclo(dados, entrada, agora=AGORA)
    banco = dados / "emplacamentos.db"
    metade = banco.read_bytes()[: banco.stat().st_size // 2]
    banco.write_bytes(metade)                                      # corrompe a base publicada
    soltar(entrada, "export2.xlsx", de=1, ate=65)
    ciclo(dados, entrada, agora=AGORA)                             # falha, restaura do backup
    assert carregar_skill().verificar(dados)["ok"] is True
    assert (entrada / "export2.xlsx").exists()                     # nao foi descartado: sera tentado de novo
    r = ciclo(dados, entrada, agora=AGORA)
    assert r["processados"] == 1 and carregar_skill().status(dados, agora=AGORA)["total"] == 65


# ------------------------------------------------------------------ API do portal

def test_api_coletor_exige_login_e_mostra_o_estado(amb, tmp_path):
    from fastapi.testclient import TestClient
    from portal.app import Config, criar_app
    from portal.seguranca import gerar_hash_senha
    dados, entrada = amb
    cfg = Config(dados=dados, senha_hash=gerar_hash_senha("senha-de-teste-123", 1000), segredo="s" * 48,
                 log_dir=tmp_path / "logs")
    with TestClient(criar_app(cfg)) as c:
        assert c.get("/api/coletor").status_code == 401
        assert c.post("/api/login", json={"senha": "senha-de-teste-123"}, headers={"X-Portal": "1"}).status_code == 200
        assert c.get("/api/coletor").json() == {"existe": False}
        arq = soltar(entrada, "export.xlsx")
        agora = dt.datetime.now()
        os.utime(arq, (agora.timestamp() - 3600,) * 2)
        ciclo(dados, entrada, agora=agora)
        j = c.get("/api/coletor").json()
        assert j["existe"] is True and j["parado"] is False and j["ultimo_sucesso"]["linhas_lidas"] == 60
        assert "SINT0000" not in json.dumps(j)
