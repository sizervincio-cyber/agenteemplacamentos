"""Agenda diaria do robo: 1 exportacao com sucesso por dia, no maximo 2 rodadas, nunca martelando o site."""
from datetime import datetime, timedelta, timezone

from buscador.agenda import FUSO, carregar_estado, decidir, registrar, salvar_estado

BRT = FUSO


def t(h, m=0, dia=9):
    return datetime(2026, 12, dia, h, m, tzinfo=BRT)


def test_so_roda_a_partir_do_horario():
    assert decidir({}, t(6, 29), "06:30") is False
    assert decidir({}, t(6, 30), "06:30") is True


def test_horario_e_lido_em_brasilia_mesmo_com_relogio_utc():
    utc = datetime(2026, 12, 9, 9, 30, tzinfo=timezone.utc)      # 06:30 em Brasilia
    assert decidir({}, utc, "06:30") is True
    assert decidir({}, utc - timedelta(minutes=1), "06:30") is False


def test_ao_iniciar_roda_antes_do_horario_se_ainda_nao_tentou_hoje():
    assert decidir({}, t(3), "06:30", primeira=True) is True
    e = registrar({}, t(3), {"ok": False, "categoria": "x", "motivo": "y"})
    assert decidir(e, t(3, 5), "06:30", primeira=True) is False


def test_sucesso_encerra_o_dia_e_o_dia_seguinte_recomeca():
    e = registrar({}, t(6, 31), {"ok": True})
    assert decidir(e, t(23), "06:30") is False
    assert decidir(e, t(6, 30, dia=10), "06:30") is True


def test_falha_espera_uma_hora_e_para_na_segunda_rodada():
    e = registrar({}, t(6, 31), {"ok": False, "categoria": "download", "motivo": "m"})
    assert decidir(e, t(7, 0), "06:30") is False             # muito cedo
    assert decidir(e, t(7, 32), "06:30") is True
    e = registrar(e, t(7, 32), {"ok": False, "categoria": "download", "motivo": "m"})
    assert decidir(e, t(12), "06:30") is False               # 2 rodadas no dia: chega


def test_estado_persiste_em_arquivo_e_arquivo_corrompido_recomeca(tmp_path):
    p = tmp_path / "agenda.json"
    e = registrar({}, t(6, 31), {"ok": True, "esperado": 24103})
    salvar_estado(p, e)
    assert carregar_estado(p)["ultimo"]["esperado"] == 24103
    p.write_text("{nao e json", encoding="utf-8")
    assert carregar_estado(p) == {}
    assert carregar_estado(tmp_path / "nao_existe.json") == {}


def test_ciclo_roda_uma_vez_grava_estado_e_resume_o_resultado(tmp_path):
    from buscador.agenda import ciclo
    chamadas = []

    def rodar():
        chamadas.append(1)
        return {"ok": True, "esperado": 24103, "arquivo": "x.xlsx", "etapas": [{"muito": "grande"}], "cliques": []}

    p = tmp_path / "agenda.json"
    r = ciclo(p, t(6, 31), "06:30", False, rodar)
    assert r["ok"] is True and "etapas" not in carregar_estado(p)["ultimo"]
    assert ciclo(p, t(6, 32), "06:30", False, rodar) is None        # ja fez hoje
    assert chamadas == [1]


def test_ciclo_transforma_excecao_em_falha_registrada(tmp_path):
    from buscador.agenda import ciclo

    def rodar():
        raise RuntimeError("quebrou")

    p = tmp_path / "agenda.json"
    r = ciclo(p, t(6, 31), "06:30", False, rodar)
    assert r["ok"] is False and r["categoria"] == "inesperado"
    assert carregar_estado(p)["rodadas"] == 1


def test_laco_so_chama_a_exportacao_na_hora_e_dorme_entre_ciclos(tmp_path):
    from buscador.agenda import laco
    horas = iter([t(6, 0), t(6, 31), t(6, 32)])
    rodadas, sonos = [], []
    laco(tmp_path / "agenda.json", "06:30", False, lambda: rodadas.append(1) or {"ok": True},
         intervalo_s=60, ciclos=3, relogio=lambda: next(horas), dormir=sonos.append)
    assert rodadas == [1] and sonos == [60, 60, 60]


def test_rodada_forcada_roda_uma_vez_por_codigo_mesmo_acima_do_limite(tmp_path):
    from buscador.agenda import ciclo
    p = tmp_path / "agenda.json"
    e = registrar({}, t(6, 31), {"ok": False, "categoria": "x"})
    e = registrar(e, t(7, 40), {"ok": False, "categoria": "x"})
    salvar_estado(p, e)
    n = []
    assert ciclo(p, t(7, 45), "06:30", False, lambda: n.append(1) or {"ok": False}) is None   # limite do dia
    assert ciclo(p, t(7, 45), "06:30", False, lambda: n.append(1) or {"ok": False}, forcar="a1") is not None
    assert ciclo(p, t(8, 0), "06:30", True, lambda: n.append(1) or {"ok": False}, forcar="a1") is None  # reinicio: nao repete
    assert carregar_estado(p)["forcado"] == "a1" and n == [1]
    assert ciclo(p, t(23, 0, dia=10), "06:30", False, lambda: {"ok": True}, forcar="a1")["ok"] is True  # dia normal segue
