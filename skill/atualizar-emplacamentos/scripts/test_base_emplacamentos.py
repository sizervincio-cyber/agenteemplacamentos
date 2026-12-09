"""Testes da base cumulativa de emplacamentos.

Rodar:  python -m unittest discover -s scripts -p "test_*.py"
Os dados abaixo sao ficticios (chassis e placas inventados).
"""
import contextlib
import csv
import datetime as dt
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parent))
import base_emplacamentos as be  # noqa: E402

CAB = ["DATA EMPLACAMENTO", "CHASSI", "PLACA", "COD MODELO", "MODELO", "MARCA",
       "SEGMENTO", "SUBSEGMENTO", "TRAÇÃO", "POTÊNCIA", "MOTORIZAÇÃO", "COMBUSTÍVEL"]


def linha(n, data="13/10/2026", placa=None, marca="SCANIA", **extra):
    base = {
        "DATA EMPLACAMENTO": data, "CHASSI": f"9BSTESTE{n:09d}",
        "PLACA": f"TST{n:04d}" if placa is None else placa,
        "COD MODELO": 300587, "MODELO": "SCANIA/R560 A6X4", "MARCA": marca,
        "SEGMENTO": "PESADOS", "SUBSEGMENTO": "RODOVIARIO", "TRAÇÃO": "6X4",
        "POTÊNCIA": 560, "MOTORIZAÇÃO": "Trator", "COMBUSTÍVEL": "Diesel",
    }
    base.update(extra)
    return base


def criar_xlsx(caminho, linhas, cabecalho=None, rodape=False):
    cab = list(cabecalho or CAB)
    for l in linhas:
        for c in l:
            if c not in cab and cabecalho is None:
                cab.append(c)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(cab)
    for l in linhas:
        ws.append([l.get(c) for c in cab])
    if rodape:
        ws.append([])
        ws.append(["Applied filters:\nChassis Enriquecidos is SIM"])
    wb.save(caminho)
    return caminho


class Caso(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.dados = self.tmp / "dados"
        self.t0 = dt.datetime(2026, 12, 9, 7, 0, 0)

    def dia(self, n):
        return self.t0 + dt.timedelta(days=n)

    def export(self, nome, linhas, **kw):
        return criar_xlsx(self.tmp / nome, linhas, **kw)

    def base(self):
        con = sqlite3.connect(self.dados / "emplacamentos.db")
        con.row_factory = sqlite3.Row
        try:
            return {r["chave"]: dict(r) for r in con.execute("SELECT * FROM emplacamentos")}
        finally:
            con.close()

    def backups(self):
        pasta = self.dados / "backups"
        return sorted(pasta.glob("emplacamentos_*.db")) if pasta.exists() else []

    def carga_inicial(self, n=3):
        x = self.export("inicial.xlsx", [linha(i) for i in range(1, n + 1)])
        return be.atualizar(self.dados, [x], agora=self.dia(0))


class CargaInicial(Caso):
    def test_carga_inicial_grava_todas_as_linhas(self):
        r = self.carga_inicial(3)
        self.assertTrue(r["carga_inicial"])
        self.assertEqual(r["novos"], 3)
        self.assertEqual(r["total_depois"], 3)
        self.assertEqual(len(self.base()), 3)

    def test_carga_inicial_arquiva_o_export_bruto(self):
        self.carga_inicial(3)
        self.assertEqual(len(list((self.dados / "exports").glob("*.xlsx"))), 1)


class Incremental(Caso):
    def test_segunda_carga_adiciona_apenas_os_novos(self):
        self.carga_inicial(3)
        x = self.export("d1.xlsx", [linha(i) for i in range(1, 6)])
        r = be.atualizar(self.dados, [x], agora=self.dia(1))
        self.assertFalse(r["carga_inicial"])
        self.assertEqual((r["novos"], r["inalterados"], r["total_depois"]), (2, 3, 5))
        self.assertEqual(len(self.base()), 5)

    def test_mesmo_arquivo_duas_vezes_nao_muda_nada(self):
        self.carga_inicial(3)
        x = self.export("d1.xlsx", [linha(i) for i in range(1, 4)])
        r = be.atualizar(self.dados, [x], agora=self.dia(1))
        self.assertEqual((r["novos"], r["alterados"], r["complementados"]), (0, 0, 0))
        self.assertEqual(r["total_depois"], 3)

    def test_linha_ausente_no_export_permanece_na_base(self):
        self.carga_inicial(3)
        x = self.export("d1.xlsx", [linha(1)])
        r = be.atualizar(self.dados, [x], agora=self.dia(1))
        self.assertEqual(r["total_depois"], 3)
        self.assertEqual(r["ausentes_no_export"], 2)
        self.assertEqual(len(self.base()), 3)

    def test_valor_alterado_atualiza_e_guarda_versao_anterior(self):
        self.carga_inicial(3)
        x = self.export("d1.xlsx", [linha(1, placa="NOVA001"), linha(2), linha(3)])
        r = be.atualizar(self.dados, [x], agora=self.dia(1))
        self.assertEqual(r["alterados"], 1)
        self.assertEqual(self.base()["9BSTESTE000000001"]["placa"], "NOVA001")
        con = sqlite3.connect(self.dados / "emplacamentos.db")
        hist = con.execute("SELECT chave, dados FROM emplacamentos_historico").fetchall()
        con.close()
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0][0], "9BSTESTE000000001")
        self.assertEqual(json.loads(hist[0][1])["placa"], "TST0001")

    def test_campo_vazio_no_export_nao_apaga_valor_existente(self):
        self.carga_inicial(3)
        x = self.export("d1.xlsx", [linha(1, placa=""), linha(2), linha(3)])
        r = be.atualizar(self.dados, [x], agora=self.dia(1))
        self.assertEqual(self.base()["9BSTESTE000000001"]["placa"], "TST0001")
        self.assertEqual(r["alterados"], 0)
        self.assertEqual(r["vazios_ignorados"], 1)

    def test_campo_antes_vazio_e_complementado_sem_historico(self):
        x0 = self.export("d0.xlsx", [linha(1, placa=""), linha(2)])
        be.atualizar(self.dados, [x0], agora=self.dia(0))
        x1 = self.export("d1.xlsx", [linha(1, placa="CHEGOU1"), linha(2)])
        r = be.atualizar(self.dados, [x1], agora=self.dia(1))
        self.assertEqual((r["complementados"], r["alterados"]), (1, 0))
        self.assertEqual(self.base()["9BSTESTE000000001"]["placa"], "CHEGOU1")
        con = sqlite3.connect(self.dados / "emplacamentos.db")
        n = con.execute("SELECT COUNT(*) FROM emplacamentos_historico").fetchone()[0]
        con.close()
        self.assertEqual(n, 0)

    def test_coluna_nova_e_incorporada(self):
        self.carga_inicial(2)
        x = self.export("d1.xlsx", [linha(1, CIDADE="GOIANIA"), linha(2, CIDADE="ANAPOLIS")])
        r = be.atualizar(self.dados, [x], agora=self.dia(1))
        self.assertEqual(r["colunas_novas"], ["CIDADE"])
        self.assertEqual(r["alterados"], 0)
        self.assertEqual(self.base()["9BSTESTE000000002"]["cidade"], "ANAPOLIS")

    def test_arquivo_de_novos_lista_somente_os_inseridos(self):
        r0 = self.carga_inicial(3)
        self.assertIsNone(r0["arquivo_novos"])  # carga inicial nao gera "novos do dia"
        x = self.export("d1.xlsx", [linha(i) for i in range(1, 6)])
        r = be.atualizar(self.dados, [x], agora=self.dia(1))
        with open(r["arquivo_novos"], encoding="utf-8-sig", newline="") as f:
            linhas = list(csv.DictReader(f, delimiter=";"))
        self.assertEqual(sorted(l["CHASSI"] for l in linhas),
                         ["9BSTESTE000000004", "9BSTESTE000000005"])

    def test_resumo_conta_novos_por_marca(self):
        self.carga_inicial(1)
        x = self.export("d1.xlsx", [linha(1), linha(2, marca="VOLVO"), linha(3, marca="VOLVO")])
        r = be.atualizar(self.dados, [x], agora=self.dia(1))
        self.assertEqual(r["novos_por_marca"], {"VOLVO": 2})


class Backup(Caso):
    def test_apos_atualizar_backup_mais_recente_e_identico_a_base(self):
        self.carga_inicial(3)
        x = self.export("d1.xlsx", [linha(i) for i in range(1, 6)])
        r = be.atualizar(self.dados, [x], agora=self.dia(1))
        ultimo = self.backups()[-1]
        self.assertEqual(Path(r["backup"]), ultimo)
        self.assertEqual(be.impressao_digital(ultimo),
                         be.impressao_digital(self.dados / "emplacamentos.db"))
        con = sqlite3.connect(ultimo)
        self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM emplacamentos").fetchone()[0], 5)
        con.close()

    def test_execucao_sem_mudanca_nao_cria_backup_novo(self):
        self.carga_inicial(3)
        antes = self.backups()
        x = self.export("d1.xlsx", [linha(i) for i in range(1, 4)])
        be.atualizar(self.dados, [x], agora=self.dia(1))
        self.assertEqual(self.backups(), antes)

    def test_base_alterada_fora_da_rotina_ganha_backup_antes_da_mesclagem(self):
        self.carga_inicial(3)
        con = sqlite3.connect(self.dados / "emplacamentos.db")
        con.execute("UPDATE emplacamentos SET placa='MANUAL1' WHERE chave='9BSTESTE000000001'")
        con.commit()
        con.close()
        x = self.export("d1.xlsx", [linha(2), linha(3), linha(4)])
        be.atualizar(self.dados, [x], agora=self.dia(1))
        pre = [b for b in self.backups() if b.name.endswith("_antes.db")]
        self.assertEqual(len(pre), 1)
        con = sqlite3.connect(pre[0])
        placa = con.execute("SELECT placa FROM emplacamentos WHERE chave='9BSTESTE000000001'").fetchone()[0]
        total = con.execute("SELECT COUNT(*) FROM emplacamentos").fetchone()[0]
        con.close()
        self.assertEqual((placa, total), ("MANUAL1", 3))

    def test_backup_que_nao_confere_aborta_e_preserva_a_base(self):
        casos = {
            "integridade": ("_integridade", lambda orig: (lambda p: "corrompido" if str(p).endswith(".tmp") else orig(p))),
            "conteudo": ("impressao_digital", lambda orig: (lambda p: "x" if str(p).endswith(".tmp") else orig(p))),
        }
        for nome, (func, fabrica) in casos.items():
            with self.subTest(nome):
                self.carga_inicial(3) if not (self.dados / "emplacamentos.db").exists() else None
                antes = be.impressao_digital(self.dados / "emplacamentos.db")
                qtd_backups = len(self.backups())
                x = self.export(f"d1_{nome}.xlsx", [linha(i) for i in range(1, 6)])
                with mock.patch.object(be, func, side_effect=fabrica(getattr(be, func))):
                    with self.assertRaises(be.ErroBackup):
                        be.atualizar(self.dados, [x], agora=self.dia(1))
                self.assertEqual(be.impressao_digital(self.dados / "emplacamentos.db"), antes)
                self.assertEqual(len(self.base()), 3)
                self.assertEqual(len(self.backups()), qtd_backups)
                self.assertEqual(list(self.dados.glob(".emplacamentos.trabalho.db*")), [])
                self.assertEqual(list((self.dados / "backups").glob("*.tmp")), [])

    def test_restaurar_recupera_o_ultimo_backup(self):
        self.carga_inicial(3)
        con = sqlite3.connect(self.dados / "emplacamentos.db")
        con.execute("DELETE FROM emplacamentos")
        con.commit()
        con.close()
        r = be.restaurar(self.dados, agora=self.dia(1))
        self.assertEqual(r["total_depois"], 3)
        self.assertEqual(len(self.base()), 3)
        # o estado danificado tambem fica guardado antes de ser substituido
        self.assertTrue(Path(r["copia_do_estado_anterior"]).exists())

    def test_retencao_mantem_recentes_e_um_por_mes(self):
        pasta = self.tmp / "bk"
        pasta.mkdir()
        d = dt.date(2026, 10, 1)
        for i in range(40):  # 01/10 a 09/11
            dia = d + dt.timedelta(days=i)
            (pasta / f"emplacamentos_{dia:%Y%m%d}-070000_depois.db").write_text("x")
        be.aplicar_retencao(pasta, "emplacamentos_*.db", manter=5)
        restantes = sorted(p.name for p in pasta.iterdir())
        self.assertEqual(restantes, [
            "emplacamentos_20261031-070000_depois.db",
            "emplacamentos_20261105-070000_depois.db", "emplacamentos_20261106-070000_depois.db",
            "emplacamentos_20261107-070000_depois.db", "emplacamentos_20261108-070000_depois.db",
            "emplacamentos_20261109-070000_depois.db",
        ])

    def test_backup_espelho_recebe_copia(self):
        espelho = self.tmp / "nuvem"
        self.carga_inicial(2)
        be.definir_config(self.dados, "backup_espelho", str(espelho))
        x = self.export("d1.xlsx", [linha(i) for i in range(1, 4)])
        r = be.atualizar(self.dados, [x], agora=self.dia(1))
        copia = espelho / Path(r["backup"]).name
        self.assertTrue(copia.exists())
        self.assertEqual(be.impressao_digital(copia),
                         be.impressao_digital(self.dados / "emplacamentos.db"))


class Validacao(Caso):
    def test_esperado_divergente_aborta_sem_alterar_a_base(self):
        self.carga_inicial(3)
        antes = be.impressao_digital(self.dados / "emplacamentos.db")
        x = self.export("d1.xlsx", [linha(i) for i in range(1, 6)])
        with self.assertRaises(be.ErroValidacao):
            be.atualizar(self.dados, [x], esperado=10, agora=self.dia(1))
        self.assertEqual(be.impressao_digital(self.dados / "emplacamentos.db"), antes)

    def test_esperado_divergente_vira_aviso_quando_card_nao_e_comparavel(self):
        self.carga_inicial(3)
        be.definir_config(self.dados, "conferir_card", "nao")
        x = self.export("d1.xlsx", [linha(i) for i in range(1, 6)])
        r = be.atualizar(self.dados, [x], esperado=10, agora=self.dia(1))
        self.assertEqual(r["novos"], 2)
        self.assertTrue(any("esperado" in a.lower() for a in r["avisos"]))

    def test_arquivo_sem_coluna_chassi_e_recusado(self):
        self.carga_inicial(2)
        antes = be.impressao_digital(self.dados / "emplacamentos.db")
        x = criar_xlsx(self.tmp / "outro.xlsx", [{"NOME": "a", "VALOR": 1}], cabecalho=["NOME", "VALOR"])
        with self.assertRaises(be.ErroValidacao):
            be.atualizar(self.dados, [x], agora=self.dia(1))
        self.assertEqual(be.impressao_digital(self.dados / "emplacamentos.db"), antes)

    def test_chave_repetida_com_dados_diferentes_aborta(self):
        x = self.export("d0.xlsx", [linha(1, placa="AAA0001"), linha(1, placa="BBB0002"), linha(2)])
        with self.assertRaises(be.ErroValidacao):
            be.atualizar(self.dados, [x], agora=self.dia(0))
        self.assertFalse((self.dados / "emplacamentos.db").exists())

    def test_chave_composta_aceita_chassi_repetido(self):
        x = self.export("d0.xlsx", [linha(1, placa="AAA0001"), linha(1, placa="BBB0002"), linha(2)])
        r = be.atualizar(self.dados, [x], chave="CHASSI,PLACA", agora=self.dia(0))
        self.assertEqual(r["total_depois"], 3)

    def test_linhas_duplicadas_identicas_contam_uma_vez(self):
        x = self.export("d0.xlsx", [linha(1), linha(1), linha(2)])
        r = be.atualizar(self.dados, [x], agora=self.dia(0))
        self.assertEqual((r["total_depois"], r["duplicadas_identicas"]), (2, 1))

    def test_export_muito_menor_que_o_anterior_gera_aviso(self):
        self.carga_inicial(10)
        x = self.export("d1.xlsx", [linha(1), linha(2)])
        r = be.atualizar(self.dados, [x], agora=self.dia(1))
        self.assertTrue(any("menor" in a.lower() for a in r["avisos"]))

    def test_arquivo_vazio_e_recusado(self):
        x = self.export("vazio.xlsx", [])
        with self.assertRaises(be.ErroValidacao):
            be.atualizar(self.dados, [x], agora=self.dia(0))


class Leitura(Caso):
    def test_rodape_de_filtros_aplicados_nao_vira_linha(self):
        x = self.export("d0.xlsx", [linha(1), linha(2)], rodape=True)
        lido = be.ler_export(x)
        self.assertEqual(len(lido["linhas"]), 2)
        self.assertEqual(lido["rodape"], 1)

    def test_data_brasileira_e_datetime_viram_iso(self):
        x = self.export("d0.xlsx", [linha(1, data="13/10/2026"),
                                    linha(2, data=dt.datetime(2026, 10, 10))])
        datas = sorted(l["data_emplacamento"] for l in be.ler_export(x)["linhas"])
        self.assertEqual(datas, ["2026-10-10", "2026-10-13"])

    def test_numero_inteiro_nao_ganha_ponto_zero(self):
        x = self.export("d0.xlsx", [linha(1, **{"POTÊNCIA": 560.0})])
        self.assertEqual(be.ler_export(x)["linhas"][0]["potencia"], "560")

    def test_cabecalho_fora_da_primeira_linha_e_encontrado(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["TABELA DE EXPORTAÇÃO"])
        ws.append(CAB)
        ws.append([linha(1)[c] for c in CAB])
        wb.save(self.tmp / "t.xlsx")
        self.assertEqual(len(be.ler_export(self.tmp / "t.xlsx")["linhas"]), 1)

    def test_le_export_csv_com_ponto_e_virgula(self):
        caminho = self.tmp / "d0.csv"
        with open(caminho, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(CAB)
            for i in (1, 2):
                w.writerow([linha(i)[c] for c in CAB])
        r = be.atualizar(self.dados, [caminho], agora=self.dia(0))
        self.assertEqual(r["total_depois"], 2)
        self.assertEqual(self.base()["9BSTESTE000000001"]["tracao"], "6X4")


class Operacao(Caso):
    def test_status_de_base_inexistente(self):
        self.assertEqual(be.status(self.dados), {"existe": False})

    def test_status_informa_total_fonte_e_ultimo_export(self):
        x = self.export("d0.xlsx", [linha(1), linha(2)])
        be.atualizar(self.dados, [x], esperado=2, fonte_atualizada="30/11/2026",
                     periodo="01/08/2021 a 08/12/2026", agora=self.dia(0))
        s = be.status(self.dados, agora=self.dia(3))
        self.assertEqual((s["total"], s["fonte_atualizada"], s["ultimo_esperado"]),
                         (2, "2026-11-30", 2))
        self.assertEqual(s["dias_desde_ultimo_export"], 3)
        self.assertEqual(s["chave"], ["CHASSI"])

    def test_registrar_pulo_nao_toca_nos_dados(self):
        self.carga_inicial(3)
        antes = be.impressao_digital(self.dados / "emplacamentos.db")
        be.registrar_pulo(self.dados, "fonte sem atualizacao", agora=self.dia(1))
        self.assertEqual(be.impressao_digital(self.dados / "emplacamentos.db"), antes)
        con = sqlite3.connect(self.dados / "emplacamentos.db")
        tipos = [r[0] for r in con.execute("SELECT tipo FROM execucoes ORDER BY id")]
        con.close()
        self.assertEqual(tipos, ["atualizacao", "pulo"])

    def test_localizar_download_pega_o_mais_recente_na_janela(self):
        pasta = self.tmp / "Downloads"
        pasta.mkdir()
        agora = dt.datetime(2026, 12, 9, 7, 30)
        for nome, minutos in (("data.xlsx", 15), ("data (1).xlsx", 2), ("antigo.xlsx", 300)):
            p = pasta / nome
            p.write_text("x")
            ts = (agora - dt.timedelta(minutes=minutos)).timestamp()
            os.utime(p, (ts, ts))
        self.assertEqual(be.localizar_download(pasta, minutos=20, agora=agora).name, "data (1).xlsx")

    def test_localizar_download_sem_arquivo_recente_falha(self):
        pasta = self.tmp / "Downloads"
        pasta.mkdir()
        agora = dt.datetime(2026, 12, 9, 7, 30)
        p = pasta / "antigo.xlsx"
        p.write_text("x")
        ts = (agora - dt.timedelta(hours=5)).timestamp()
        os.utime(p, (ts, ts))
        with self.assertRaises(be.ErroValidacao):
            be.localizar_download(pasta, minutos=20, agora=agora)

    def test_mover_remove_a_origem_somente_apos_sucesso(self):
        x = self.export("d0.xlsx", [linha(1), linha(2)])
        be.atualizar(self.dados, [x], mover=True, agora=self.dia(0))
        self.assertFalse(x.exists())
        ruim = criar_xlsx(self.tmp / "ruim.xlsx", [{"NOME": "a"}], cabecalho=["NOME"])
        with self.assertRaises(be.ErroValidacao):
            be.atualizar(self.dados, [ruim], mover=True, agora=self.dia(1))
        self.assertTrue(ruim.exists())

    def test_espelho_csv_tem_todas_as_linhas(self):
        self.carga_inicial(3)
        with open(self.dados / "emplacamentos_atual.csv", encoding="utf-8-sig", newline="") as f:
            linhas = list(csv.DictReader(f, delimiter=";"))
        self.assertEqual(len(linhas), 3)
        self.assertIn("TRAÇÃO", linhas[0])
        self.assertIn("PRIMEIRA CARGA", linhas[0])

    def test_verificar_confirma_base_e_backup(self):
        self.carga_inicial(3)
        v = be.verificar(self.dados)
        self.assertTrue(v["ok"])
        self.assertTrue(v["backup_identico_a_base"])

    def test_cli_atualizar_retorna_0_e_imprime_json(self):
        x = self.export("d0.xlsx", [linha(1), linha(2)])
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = be.main(["atualizar", "--dados", str(self.dados), "--arquivo", str(x)])
        self.assertEqual(codigo, 0)
        self.assertEqual(json.loads(saida.getvalue())["total_depois"], 2)

    def test_cli_validacao_retorna_2_e_explica(self):
        x = self.export("d0.xlsx", [linha(1), linha(2)])
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = be.main(["atualizar", "--dados", str(self.dados), "--arquivo", str(x),
                              "--esperado", "99"])
        self.assertEqual(codigo, 2)
        r = json.loads(saida.getvalue())
        self.assertFalse(r["ok"])
        self.assertIn("99", r["erro"])


if __name__ == "__main__":
    unittest.main()
