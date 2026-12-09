#!/usr/bin/env python3
"""Base cumulativa de emplacamentos (SQLite) com backup verificado.

Uso (sempre devolve JSON na saida; codigo 0 = ok, 2 = validacao, 3 = banco/backup):

  python base_emplacamentos.py status    --dados DADOS
  python base_emplacamentos.py localizar-download [--pasta DOWNLOADS] [--minutos 20]
  python base_emplacamentos.py atualizar --dados DADOS --arquivo EXPORT.xlsx
                                         [--esperado 24076] [--fonte-atualizada 30/11/2026]
                                         [--periodo "01/08/2021 a 08/12/2026"] [--chave CHASSI] [--mover]
  python base_emplacamentos.py pulo      --dados DADOS --motivo "..."
  python base_emplacamentos.py verificar --dados DADOS
  python base_emplacamentos.py restaurar --dados DADOS [--arquivo BACKUP.db]
  python base_emplacamentos.py config    --dados DADOS [--definir backup_espelho=PASTA]

Principios: nunca apaga registro; export so adiciona, completa ou atualiza (guardando a
versao anterior); a base nova so substitui a antiga depois que o backup dela foi gravado
e conferido; qualquer validacao que falhe aborta sem tocar na base.
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import unicodedata
from pathlib import Path

DB_NOME = "emplacamentos.db"
CHAVE_PADRAO = "CHASSI"
RESERVADAS = {"chave", "primeira_carga", "atualizado_em"}
CONFIG_VALIDAS = {"backup_espelho", "conferir_card", "manter_backups"}
MANTER_PADRAO = 30
LIMITE_QUEDA = 0.95  # export com menos de 95% das linhas do anterior gera aviso


class ErroValidacao(Exception):
    """Entrada ou export inadequado. Nada foi gravado."""


class ErroBackup(Exception):
    """Falha ao gravar ou conferir backup, ou ao publicar a base."""


# ---------------------------------------------------------------- utilidades

def _iso(agora):
    return agora.isoformat(timespec="seconds")


def _slug(texto):
    s = unicodedata.normalize("NFKD", str(texto))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    if not s:
        return None
    if s[0].isdigit() or s in RESERVADAS:
        s = "c_" + s
    return s


def _cabecalho_limpo(v):
    return " ".join(str(v).replace("\xa0", " ").split())


def _valor(v):
    """Normaliza qualquer celula para texto: datas em ISO, inteiros sem '.0', sem espacos sobrando."""
    if v is None:
        return ""
    if isinstance(v, dt.datetime):
        if v.time() == dt.time(0):
            return v.date().isoformat()
        return v.isoformat(timespec="seconds")
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(v)
    if isinstance(v, int):
        return str(v)
    s = str(v).replace("\xa0", " ").strip()
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", s)
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    return s


def _lista_chave(chave):
    return [p.strip().upper() for p in str(chave).split(",") if p.strip()]


def _log(dados, obj):
    try:
        Path(dados).mkdir(parents=True, exist_ok=True)
        with open(Path(dados) / "log_execucoes.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass


def _ro(caminho):
    con = sqlite3.connect(Path(caminho).resolve().as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _esquema(con):
    con.execute("CREATE TABLE IF NOT EXISTS emplacamentos "
                "(chave TEXT PRIMARY KEY, primeira_carga TEXT, atualizado_em TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS colunas "
                "(ordem INTEGER PRIMARY KEY, sql TEXT UNIQUE, original TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS emplacamentos_historico "
                "(id INTEGER PRIMARY KEY AUTOINCREMENT, chave TEXT, dados TEXT, substituido_em TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS execucoes "
                "(id INTEGER PRIMARY KEY AUTOINCREMENT, tipo TEXT, quando TEXT, resumo TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS config (k TEXT PRIMARY KEY, v TEXT)")


def _abrir_rw(dados):
    Path(dados).mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(Path(dados) / DB_NOME, isolation_level=None)
    con.row_factory = sqlite3.Row
    _esquema(con)
    return con


def _ler_config(dados):
    db = Path(dados) / DB_NOME
    if not db.exists():
        return {}
    try:
        con = _ro(db)
        try:
            return {r["k"]: r["v"] for r in con.execute("SELECT k, v FROM config")}
        finally:
            con.close()
    except sqlite3.Error:
        return {}


def _contar(db):
    con = _ro(db)
    try:
        return con.execute("SELECT COUNT(*) FROM emplacamentos").fetchone()[0]
    finally:
        con.close()


def _integridade(db):
    con = _ro(db)
    try:
        return con.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        con.close()


def impressao_digital(caminho):
    """Hash do conteudo de dados (registros, historico, colunas). Ignora execucoes e config,
    para que registrar uma execucao sem mudanca nao faca o backup parecer desatualizado."""
    h = hashlib.sha256()
    con = _ro(caminho)
    try:
        for tabela, ordem in (("colunas", "ordem"), ("emplacamentos", "chave"),
                              ("emplacamentos_historico", "id")):
            h.update(tabela.encode())
            for row in con.execute(f"SELECT * FROM {tabela} ORDER BY {ordem}"):
                h.update(repr(tuple(row)).encode("utf-8"))
    finally:
        con.close()
    return h.hexdigest()


# ------------------------------------------------------------------ leitura

def _planilhas(caminho):
    """Devolve uma lista de 'planilhas', cada uma uma lista de linhas (listas de valores)."""
    caminho = Path(caminho)
    ext = caminho.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except ImportError:
            raise ErroValidacao("falta a biblioteca openpyxl. Rode: python -m pip install openpyxl")
        try:
            wb = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
        except Exception as e:  # arquivo corrompido, nao e xlsx, baixado pela metade
            raise ErroValidacao(f"{caminho.name}: nao consegui abrir como planilha ({e})")
        try:
            folhas = []
            for ws in wb.worksheets:
                ws.reset_dimensions()
                folhas.append([list(r) for r in ws.iter_rows(values_only=True)])
            return folhas
        finally:
            wb.close()
    if ext == ".csv":
        for enc in ("utf-8-sig", "cp1252"):
            try:
                with open(caminho, encoding=enc, newline="") as f:
                    texto = f.read()
                break
            except UnicodeDecodeError:
                continue
        primeira = next((l for l in texto.splitlines() if l.strip()), "")
        sep = max((";", ",", "\t"), key=primeira.count)
        return [list(csv.reader(texto.splitlines(), delimiter=sep))]
    raise ErroValidacao(f"{caminho.name}: formato nao suportado (use .xlsx ou .csv)")


_RODAPE = re.compile(r"\s*(applied filters|filtros aplicados)", re.I)


def ler_export(caminho, chave=CHAVE_PADRAO):
    caminho = Path(caminho)
    chaves = _lista_chave(chave)
    chaves_slug = [_slug(c) for c in chaves]
    for folha in _planilhas(caminho):
        topo = None
        for i, linha in enumerate(folha[:30]):
            slugs = {_slug(_cabecalho_limpo(c)) for c in linha if c not in (None, "")}
            if all(s in slugs for s in chaves_slug):
                topo = i
                break
        if topo is not None:
            break
    else:
        raise ErroValidacao(f"{caminho.name}: nao encontrei a coluna {', '.join(chaves)} "
                            f"nas primeiras 30 linhas. Confira se exportou a tabela certa.")
    colunas = []  # (indice, sql, original)
    vistos = {}
    for idx, cel in enumerate(folha[topo]):
        if cel in (None, ""):
            continue
        original = _cabecalho_limpo(cel)
        sql = _slug(original)
        if not sql:
            continue
        if sql in vistos:
            raise ErroValidacao(f"{caminho.name}: cabecalho repetido ('{vistos[sql]}' e '{original}').")
        vistos[sql] = original
        colunas.append((idx, sql, original))
    linhas, sem_chave, rodape = [], [], 0
    for bruta in folha[topo + 1:]:
        todas = [_valor(c) for c in bruta]
        preenchidas = [t for t in todas if t]
        if not preenchidas:
            continue
        if len(preenchidas) == 1 and _RODAPE.match(preenchidas[0]):
            rodape += 1
            continue
        vals = {sql: (todas[idx] if idx < len(todas) else "") for idx, sql, _ in colunas}
        if all(vals[s] for s in chaves_slug):
            linhas.append(vals)
        elif len(preenchidas) == 1:
            rodape += 1
        else:
            sem_chave.append(vals)
    return {"arquivo": caminho.name, "colunas": [(s, o) for _, s, o in colunas],
            "linhas": linhas, "sem_chave": sem_chave, "rodape": rodape,
            "linhas_lidas": len(linhas) + len(sem_chave)}


# ------------------------------------------------------------------- backup

def _ultimo_backup(dados):
    pasta = Path(dados) / "backups"
    achados = sorted(pasta.glob("emplacamentos_*.db")) if pasta.exists() else []
    return achados[-1] if achados else None


def _criar_backup(origem, pasta, agora, tipo):
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    t = agora
    while True:
        destino = pasta / f"emplacamentos_{t:%Y%m%d-%H%M%S}_{tipo}.db"
        if not destino.exists():
            break
        t += dt.timedelta(seconds=1)
    tmp = destino.with_name(destino.name + ".tmp")
    tmp.unlink(missing_ok=True)
    src = sqlite3.connect(Path(origem).resolve().as_uri() + "?mode=ro", uri=True)
    dst = sqlite3.connect(tmp)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    try:
        ok = _integridade(tmp) == "ok" and impressao_digital(tmp) == impressao_digital(origem)
    except sqlite3.Error:
        ok = False
    if not ok:
        tmp.unlink(missing_ok=True)
        raise ErroBackup(f"o backup {destino.name} nao passou na conferencia (integridade/conteudo). "
                         f"A base nao foi alterada.")
    os.replace(tmp, destino)
    return destino


def aplicar_retencao(pasta, padrao, manter=MANTER_PADRAO):
    """Mantem os 'manter' mais recentes e o ultimo arquivo de cada mes. Arquivo sem data no nome nunca e apagado."""
    arquivos = sorted(Path(pasta).glob(padrao), key=lambda p: p.name)
    if len(arquivos) <= manter:
        return []
    manter_set = set(arquivos[-manter:]) if manter > 0 else set()
    por_mes = {}
    for p in arquivos:
        m = re.search(r"(\d{4})(\d{2})\d{2}-\d{6}", p.name)
        if m:
            por_mes[m.group(1) + m.group(2)] = p
        else:
            manter_set.add(p)
    manter_set |= set(por_mes.values())
    removidos = []
    for p in arquivos:
        if p not in manter_set:
            try:
                p.unlink()
                removidos.append(p.name)
            except OSError:
                pass
    return removidos


# ------------------------------------------------------------------ gravacao

def _escrever_csv(destino, cabecalho, linhas):
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name(destino.name + ".tmp")
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(cabecalho)
        for l in linhas:
            w.writerow(["" if v is None else v for v in l])
    os.replace(tmp, destino)


def _espelho_csv(dados):
    con = _ro(Path(dados) / DB_NOME)
    try:
        cols = [(r["sql"], r["original"]) for r in con.execute("SELECT sql, original FROM colunas ORDER BY ordem")]
        sel = ", ".join([f'"{s}"' for s, _ in cols] + ["primeira_carga", "atualizado_em"])
        _escrever_csv(Path(dados) / "emplacamentos_atual.csv",
                      [o for _, o in cols] + ["PRIMEIRA CARGA", "ATUALIZADO EM"],
                      (tuple(r) for r in con.execute(f"SELECT {sel} FROM emplacamentos ORDER BY rowid")))
    finally:
        con.close()
    return str(Path(dados) / "emplacamentos_atual.csv")


def _mesclar(con, colunas, por_chave, agora, carga_inicial, chave_lista):
    ts = _iso(agora)
    st = {"novos": [], "alterados": 0, "complementados": 0, "inalterados": 0, "vazios_ignorados": 0,
          "colunas_novas": [], "amostra_alterados": []}
    con.execute("BEGIN")
    try:
        cols = {r["sql"]: r["original"] for r in con.execute("SELECT sql, original FROM colunas ORDER BY ordem")}
        prox = (con.execute("SELECT COALESCE(MAX(ordem), 0) FROM colunas").fetchone()[0]) + 1
        for sql, original in colunas:
            if sql not in cols:
                con.execute(f'ALTER TABLE emplacamentos ADD COLUMN "{sql}" TEXT')
                con.execute("INSERT INTO colunas(ordem, sql, original) VALUES (?,?,?)", (prox, sql, original))
                cols[sql] = original
                prox += 1
                if not carga_inicial:
                    st["colunas_novas"].append(original)
        todas = list(cols)
        atuais = {r["chave"]: dict(r) for r in con.execute("SELECT * FROM emplacamentos")}
        for k, row in por_chave.items():
            atual = atuais.get(k)
            if atual is None:
                st["novos"].append((k, row))
                continue
            alterar, completar, vazio = {}, {}, False
            for c, novo in row.items():
                cur = atual.get(c) or ""
                if novo == "":
                    vazio = vazio or cur != ""
                    continue
                if cur == novo:
                    continue
                if cur == "":
                    completar[c] = novo
                else:
                    alterar[c] = novo
            st["vazios_ignorados"] += vazio
            if alterar:
                st["alterados"] += 1
                antes = {c: v for c, v in atual.items() if c not in RESERVADAS and v not in (None, "")}
                con.execute("INSERT INTO emplacamentos_historico(chave, dados, substituido_em) VALUES (?,?,?)",
                            (k, json.dumps(antes, ensure_ascii=False), ts))
                novos_valores = {**completar, **alterar}
                sets = ", ".join(f'"{c}"=?' for c in novos_valores) + ", atualizado_em=?"
                con.execute(f"UPDATE emplacamentos SET {sets} WHERE chave=?", (*novos_valores.values(), ts, k))
                if len(st["amostra_alterados"]) < 5:
                    st["amostra_alterados"].append(
                        {"chave": k, "campos": {c: [atual.get(c) or "", v] for c, v in alterar.items()}})
            elif completar:
                st["complementados"] += 1
                sets = ", ".join(f'"{c}"=?' for c in completar)
                con.execute(f"UPDATE emplacamentos SET {sets} WHERE chave=?", (*completar.values(), k))
            else:
                st["inalterados"] += 1
        if st["novos"]:
            nomes = ", ".join(["chave", "primeira_carga"] + [f'"{c}"' for c in todas])
            marcas = ", ".join("?" * (2 + len(todas)))
            con.executemany(f"INSERT INTO emplacamentos ({nomes}) VALUES ({marcas})",
                            [(k, ts, *[row.get(c, "") for c in todas]) for k, row in st["novos"]])
        con.execute("INSERT OR REPLACE INTO config(k, v) VALUES ('chave', ?)", (",".join(chave_lista),))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    st["todas"] = cols
    return st


# ----------------------------------------------------------------- operacoes

def atualizar(dados, arquivos, esperado=None, chave=None, fonte_atualizada=None, periodo=None,
              mover=False, agora=None):
    agora = agora or dt.datetime.now()
    dados = Path(dados)
    try:
        return _atualizar(dados, [Path(a) for a in arquivos], esperado, chave,
                          _valor(fonte_atualizada) if fonte_atualizada else None, periodo, mover, agora)
    except (ErroValidacao, ErroBackup) as e:
        _log(dados, {"tipo": "erro", "quando": _iso(agora), "erro": str(e)})
        raise


def _atualizar(dados, arquivos, esperado, chave, fonte_atualizada, periodo, mover, agora):
    if not arquivos:
        raise ErroValidacao("nenhum arquivo informado")
    for a in arquivos:
        if not a.exists():
            raise ErroValidacao(f"arquivo nao encontrado: {a}")
    vivo = dados / DB_NOME
    cfg = _ler_config(dados)
    chave_lista = _lista_chave(chave or cfg.get("chave") or CHAVE_PADRAO)
    if chave and cfg.get("chave") and _lista_chave(cfg["chave"]) != chave_lista:
        raise ErroValidacao(f"a base ja usa a chave '{cfg['chave']}' e foi pedida '{chave}'. "
                            f"Nao da para trocar a chave de uma base existente.")
    chaves_slug = [_slug(c) for c in chave_lista]

    lidos = [ler_export(a, ",".join(chave_lista)) for a in arquivos]
    linhas_lidas = sum(l["linhas_lidas"] for l in lidos)
    if linhas_lidas == 0:
        raise ErroValidacao("o export nao tem linhas de dados (so cabecalho).")
    por_chave, dup_ident = {}, 0
    for l in lidos:
        for row in l["linhas"]:
            k = "|".join(row[s].upper() for s in chaves_slug)
            if k in por_chave:
                if por_chave[k] == row:
                    dup_ident += 1
                    continue
                dif = sorted(c for c in row if por_chave[k].get(c) != row[c])
                raise ErroValidacao(
                    f"a chave {k} aparece mais de uma vez com dados diferentes (colunas: {', '.join(dif)}). "
                    f"Se o mesmo {'/'.join(chave_lista)} puder repetir de verdade, faca a carga inicial "
                    f"com uma chave composta, por exemplo --chave \"CHASSI,PLACA\". Nada foi gravado.")
            por_chave[k] = row
    if not por_chave:
        raise ErroValidacao("nenhuma linha do export tem a chave preenchida. Nada foi gravado.")

    avisos = []
    if esperado is not None and linhas_lidas != esperado:
        msg = (f"o export tem {linhas_lidas} linhas, mas o card da pagina mostra {esperado} "
               f"(esperado {esperado}).")
        if cfg.get("conferir_card", "sim") == "nao":
            avisos.append(msg)
        else:
            raise ErroValidacao(msg + " Provavel exportacao truncada ou pagina com filtro diferente. "
                                      "Nada foi gravado.")
    sem_chave = [r for l in lidos for r in l["sem_chave"]]
    colunas, vistos = [], set()
    for l in lidos:
        for sql, original in l["colunas"]:
            if sql not in vistos:
                vistos.add(sql)
                colunas.append((sql, original))

    existe = vivo.exists()
    total_antes = _contar(vivo) if existe else 0
    carga_inicial = total_antes == 0
    anterior_linhas = None
    if existe:
        con = _ro(vivo)
        try:
            for r in con.execute("SELECT resumo FROM execucoes WHERE tipo='atualizacao' ORDER BY id DESC"):
                anterior_linhas = json.loads(r["resumo"]).get("linhas_lidas")
                break
        finally:
            con.close()
    if anterior_linhas and linhas_lidas < anterior_linhas * LIMITE_QUEDA:
        avisos.append(f"o export tem {linhas_lidas} linhas, menor que o anterior ({anterior_linhas}). "
                      f"Confira periodo e filtros da pagina.")
    if sem_chave:
        avisos.append(f"{len(sem_chave)} linhas sem {'/'.join(chave_lista)} nao foram gravadas "
                      f"(salvas em rejeitadas/).")

    pasta_bk = dados / "backups"
    backup_antes = None
    if existe and total_antes > 0:
        ultimo = _ultimo_backup(dados)
        try:
            igual = ultimo is not None and impressao_digital(ultimo) == impressao_digital(vivo)
        except sqlite3.Error:
            igual = False
        if not igual:
            backup_antes = _criar_backup(vivo, pasta_bk, agora, "antes")

    trabalho = dados / ".emplacamentos.trabalho.db"
    dados.mkdir(parents=True, exist_ok=True)
    for suf in ("", "-journal"):
        (dados / (trabalho.name + suf)).unlink(missing_ok=True)
    if existe:
        src = _ro(vivo)
        dst = sqlite3.connect(trabalho)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    con = sqlite3.connect(trabalho, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        _esquema(con)
        st = _mesclar(con, colunas, por_chave, agora, carga_inicial, chave_lista)
        novos = st["novos"]
        mudou = bool(novos or st["alterados"] or st["complementados"] or st["colunas_novas"])
        presentes = st["alterados"] + st["complementados"] + st["inalterados"]
        ausentes = max(0, total_antes - presentes)
        total_depois = con.execute("SELECT COUNT(*) FROM emplacamentos").fetchone()[0]
        if ausentes and not carga_inicial:
            avisos.append(f"{ausentes} registros da base nao vieram neste export (foram mantidos).")
        if st["alterados"] > max(50, total_antes * 0.01):
            avisos.append(f"{st['alterados']} registros existentes foram alterados, volume acima do normal. "
                          f"Veja amostra_alterados.")
        r = {
            "ok": True, "carga_inicial": carga_inicial, "linhas_lidas": linhas_lidas, "esperado": esperado,
            "novos": len(novos), "alterados": st["alterados"], "complementados": st["complementados"],
            "inalterados": st["inalterados"], "ausentes_no_export": ausentes,
            "vazios_ignorados": st["vazios_ignorados"], "duplicadas_identicas": dup_ident,
            "sem_chave": len(sem_chave), "colunas_novas": st["colunas_novas"],
            "total_antes": total_antes, "total_depois": total_depois,
            "novos_por_marca": {}, "novos_periodo": None, "amostra_alterados": st["amostra_alterados"],
            "fonte_atualizada": fonte_atualizada, "periodo": periodo,
            "avisos": avisos, "backup": None, "backup_antes": str(backup_antes) if backup_antes else None,
            "backup_espelho": None, "arquivo_novos": None, "csv_atual": None,
            "export_arquivado": [], "base": str(vivo),
        }
        if novos and not carga_inicial:
            marcas = {}
            for _, row in novos:
                m = row.get("marca") or "(sem marca)"
                marcas[m] = marcas.get(m, 0) + 1
            r["novos_por_marca"] = dict(sorted(marcas.items(), key=lambda kv: -kv[1]))
            datas = sorted(row["data_emplacamento"] for _, row in novos if row.get("data_emplacamento"))
            if datas:
                r["novos_periodo"] = {"de": datas[0], "ate": datas[-1]}
        resumo = {k: r[k] for k in ("linhas_lidas", "esperado", "novos", "alterados", "complementados",
                                    "inalterados", "total_depois", "fonte_atualizada", "periodo")}
        resumo["arquivos"] = [a.name for a in arquivos]
        con.execute("INSERT INTO execucoes(tipo, quando, resumo) VALUES ('atualizacao', ?, ?)",
                    (_iso(agora), json.dumps(resumo, ensure_ascii=False)))
        cols_orig = st["todas"]
    except BaseException:
        con.close()
        for suf in ("", "-journal"):
            (dados / (trabalho.name + suf)).unlink(missing_ok=True)
        raise
    con.close()

    if not mudou:
        # nada novo: so registra a execucao na base viva, sem backup e sem arquivar o export
        vivo_rw = sqlite3.connect(vivo, isolation_level=None)
        try:
            vivo_rw.execute("INSERT INTO execucoes(tipo, quando, resumo) VALUES ('atualizacao', ?, ?)",
                            (_iso(agora), json.dumps(resumo, ensure_ascii=False)))
        finally:
            vivo_rw.close()
        trabalho.unlink(missing_ok=True)
        _finalizar(r, arquivos, mover, avisos)
        _log(dados, {"tipo": "atualizacao", "quando": _iso(agora), **{k: v for k, v in r.items() if k != "amostra_alterados"}})
        return r

    try:
        if _integridade(trabalho) != "ok":
            raise ErroBackup("a base de trabalho falhou na checagem de integridade. A base nao foi alterada.")
        depois = _criar_backup(trabalho, pasta_bk, agora, "depois")
        r["backup"] = str(depois)
        espelho = cfg.get("backup_espelho")
        manter = int(cfg.get("manter_backups") or MANTER_PADRAO)
        if espelho:
            try:
                Path(espelho).mkdir(parents=True, exist_ok=True)
                shutil.copy2(depois, Path(espelho) / depois.name)
                if impressao_digital(Path(espelho) / depois.name) != impressao_digital(depois):
                    raise OSError("copia diferente do original")
                r["backup_espelho"] = str(Path(espelho) / depois.name)
                aplicar_retencao(espelho, "emplacamentos_*.db", manter)
            except OSError as e:
                avisos.append(f"nao consegui copiar o backup para a pasta espelho ({e}). Backup local ok.")
        try:
            os.replace(trabalho, vivo)
        except OSError as e:
            raise ErroBackup(f"nao consegui publicar a base nova ({e}); algum programa pode estar com o "
                             f"arquivo aberto. O backup {depois.name} ja esta salvo e a base antiga foi mantida.")
    finally:
        trabalho.unlink(missing_ok=True)

    aplicar_retencao(pasta_bk, "emplacamentos_*.db", manter)
    r["csv_atual"] = _espelho_csv(dados)
    if novos and not carga_inicial:
        nome = f"novos_{agora:%Y%m%d-%H%M%S}.csv"
        _escrever_csv(dados / "novos" / nome,
                      list(cols_orig.values()) + ["PRIMEIRA CARGA"],
                      ([row.get(c, "") for c in cols_orig] + [_iso(agora)] for _, row in novos))
        r["arquivo_novos"] = str(dados / "novos" / nome)
    if sem_chave:
        _escrever_csv(dados / "rejeitadas" / f"sem_chave_{agora:%Y%m%d-%H%M%S}.csv",
                      list(cols_orig.values()), ([row.get(c, "") for c in cols_orig] for row in sem_chave))
    for i, a in enumerate(arquivos):
        try:
            destino = dados / "exports" / f"export_{agora:%Y%m%d-%H%M%S}{'' if i == 0 else f'-{i + 1}'}_{a.name}"
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(a, destino)
            r["export_arquivado"].append(str(destino))
        except OSError as e:
            avisos.append(f"nao consegui arquivar o export bruto {a.name} ({e}).")
    aplicar_retencao(dados / "exports", "export_*", manter)
    _finalizar(r, arquivos, mover, avisos)
    _log(dados, {"tipo": "atualizacao", "quando": _iso(agora), **{k: v for k, v in r.items() if k != "amostra_alterados"}})
    return r


def _finalizar(r, arquivos, mover, avisos):
    if mover:
        for a in arquivos:
            try:
                os.remove(a)
            except OSError as e:
                avisos.append(f"nao consegui apagar o arquivo baixado {a.name} ({e}). Pode apagar na mao.")


def registrar_pulo(dados, motivo, agora=None):
    agora = agora or dt.datetime.now()
    db = Path(dados) / DB_NOME
    if db.exists():
        con = sqlite3.connect(db, isolation_level=None)
        try:
            con.execute("INSERT INTO execucoes(tipo, quando, resumo) VALUES ('pulo', ?, ?)",
                        (_iso(agora), json.dumps({"motivo": motivo}, ensure_ascii=False)))
        finally:
            con.close()
    _log(dados, {"tipo": "pulo", "quando": _iso(agora), "motivo": motivo})
    return {"ok": True, "motivo": motivo}


def status(dados, agora=None):
    agora = agora or dt.datetime.now()
    db = Path(dados) / DB_NOME
    if not db.exists():
        return {"existe": False}
    con = _ro(db)
    try:
        total = con.execute("SELECT COUNT(*) FROM emplacamentos").fetchone()[0]
        cfg = {r["k"]: r["v"] for r in con.execute("SELECT k, v FROM config")}
        execs = [(r["quando"], json.loads(r["resumo"]))
                 for r in con.execute("SELECT quando, resumo FROM execucoes WHERE tipo='atualizacao' ORDER BY id DESC")]
    finally:
        con.close()
    pick = lambda campo: next((res[campo] for _, res in execs if res.get(campo) is not None), None)
    ultimo = _ultimo_backup(dados)
    pasta = Path(dados) / "backups"
    return {
        "existe": True, "total": total, "chave": _lista_chave(cfg.get("chave", CHAVE_PADRAO)),
        "conferir_card": cfg.get("conferir_card", "sim"), "backup_espelho": cfg.get("backup_espelho"),
        "ultimo_export": execs[0][0] if execs else None,
        "dias_desde_ultimo_export": (agora.date() - dt.datetime.fromisoformat(execs[0][0]).date()).days if execs else None,
        "fonte_atualizada": pick("fonte_atualizada"), "periodo": pick("periodo"),
        "ultimo_esperado": pick("esperado"), "ultima_linhas_lidas": execs[0][1].get("linhas_lidas") if execs else None,
        "backups": len(list(pasta.glob("emplacamentos_*.db"))) if pasta.exists() else 0,
        "ultimo_backup": ultimo.name if ultimo else None,
    }


def verificar(dados):
    db = Path(dados) / DB_NOME
    if not db.exists():
        return {"ok": False, "erro": "base inexistente"}
    r = {"base_integra": False, "total": None, "ultimo_backup": None, "backup_integro": False,
         "backup_identico_a_base": False, "backups": 0}
    try:
        r["base_integra"] = _integridade(db) == "ok"
        r["total"] = _contar(db)
        ultimo = _ultimo_backup(dados)
        pasta = Path(dados) / "backups"
        r["backups"] = len(list(pasta.glob("emplacamentos_*.db"))) if pasta.exists() else 0
        if ultimo:
            r["ultimo_backup"] = ultimo.name
            r["backup_integro"] = _integridade(ultimo) == "ok"
            r["backup_identico_a_base"] = impressao_digital(ultimo) == impressao_digital(db)
    except sqlite3.Error as e:
        r["erro"] = str(e)
    r["ok"] = r["base_integra"] and r["backup_integro"] and r["backup_identico_a_base"]
    return r


def restaurar(dados, arquivo=None, agora=None):
    agora = agora or dt.datetime.now()
    dados = Path(dados)
    origem = Path(arquivo) if arquivo else _ultimo_backup(dados)
    if origem is None or not origem.exists():
        raise ErroValidacao("nenhum backup encontrado para restaurar")
    try:
        integro = _integridade(origem) == "ok"
    except sqlite3.Error:
        integro = False
    if not integro:
        raise ErroBackup(f"o backup {origem.name} esta corrompido; tente um anterior com --arquivo")
    vivo = dados / DB_NOME
    copia = None
    if vivo.exists():
        copia = dados / "estado_anterior" / f"emplacamentos_{agora:%Y%m%d-%H%M%S}_antes_da_restauracao.db"
        copia.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(vivo, copia)
    tmp = dados / ".emplacamentos.restauracao.db"
    shutil.copy2(origem, tmp)
    os.replace(tmp, vivo)
    _espelho_csv(dados)
    _log(dados, {"tipo": "restauracao", "quando": _iso(agora), "backup_usado": origem.name})
    return {"ok": True, "backup_usado": origem.name, "total_depois": _contar(vivo),
            "copia_do_estado_anterior": str(copia) if copia else None}


def definir_config(dados, chave, valor):
    if chave not in CONFIG_VALIDAS:
        raise ErroValidacao(f"configuracao desconhecida '{chave}'. Validas: {', '.join(sorted(CONFIG_VALIDAS))}")
    if chave == "conferir_card" and valor not in ("sim", "nao"):
        raise ErroValidacao("conferir_card aceita 'sim' ou 'nao'")
    if chave == "manter_backups" and not str(valor).isdigit():
        raise ErroValidacao("manter_backups aceita um numero inteiro")
    con = _abrir_rw(dados)
    try:
        con.execute("INSERT OR REPLACE INTO config(k, v) VALUES (?, ?)", (chave, str(valor)))
        return {"ok": True, "config": {r["k"]: r["v"] for r in con.execute("SELECT k, v FROM config")}}
    finally:
        con.close()


def localizar_download(pasta=None, minutos=20, agora=None):
    agora = agora or dt.datetime.now()
    pasta = Path(pasta) if pasta else Path.home() / "Downloads"
    if not pasta.is_dir():
        raise ErroValidacao(f"pasta de downloads nao encontrada: {pasta}")
    limite = agora - dt.timedelta(minutes=minutos)
    achados = [p for p in pasta.iterdir()
               if p.is_file() and p.suffix.lower() in (".xlsx", ".csv") and not p.name.startswith("~$")
               and dt.datetime.fromtimestamp(p.stat().st_mtime) >= limite]
    if not achados:
        raise ErroValidacao(f"nenhum .xlsx/.csv baixado nos ultimos {minutos} minutos em {pasta}. "
                            f"A exportacao pode ter falhado ou ido para outra pasta.")
    return max(achados, key=lambda p: p.stat().st_mtime)


# ----------------------------------------------------------------------- CLI

def _inteiro_br(texto):
    return int(re.sub(r"[.\s]", "", texto))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="base_emplacamentos", description="Base cumulativa de emplacamentos")
    sub = ap.add_subparsers(dest="cmd", required=True)
    dados_padrao = os.environ.get("EMPLACAMENTOS_DADOS", "dados")

    def com_dados(p):
        p.add_argument("--dados", default=dados_padrao)
        return p

    p = com_dados(sub.add_parser("atualizar"))
    p.add_argument("--arquivo", nargs="+", required=True)
    p.add_argument("--esperado", type=_inteiro_br)
    p.add_argument("--chave")
    p.add_argument("--fonte-atualizada")
    p.add_argument("--periodo")
    p.add_argument("--mover", action="store_true")
    com_dados(sub.add_parser("status"))
    com_dados(sub.add_parser("verificar"))
    p = com_dados(sub.add_parser("restaurar"))
    p.add_argument("--arquivo")
    p = com_dados(sub.add_parser("pulo"))
    p.add_argument("--motivo", required=True)
    p = com_dados(sub.add_parser("config"))
    p.add_argument("--definir", metavar="CHAVE=VALOR")
    p = sub.add_parser("localizar-download")
    p.add_argument("--pasta")
    p.add_argument("--minutos", type=int, default=20)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "atualizar":
            r = atualizar(a.dados, a.arquivo, esperado=a.esperado, chave=a.chave,
                          fonte_atualizada=a.fonte_atualizada, periodo=a.periodo, mover=a.mover)
        elif a.cmd == "status":
            r = status(a.dados)
        elif a.cmd == "verificar":
            r = verificar(a.dados)
        elif a.cmd == "restaurar":
            r = restaurar(a.dados, a.arquivo)
        elif a.cmd == "pulo":
            r = registrar_pulo(a.dados, a.motivo)
        elif a.cmd == "config":
            if a.definir:
                k, _, v = a.definir.partition("=")
                r = definir_config(a.dados, k.strip(), v.strip())
            else:
                r = {"ok": True, "config": _ler_config(a.dados)}
        else:
            f = localizar_download(a.pasta, a.minutos)
            r = {"ok": True, "arquivo": str(f), "bytes": f.stat().st_size}
        print(json.dumps(r, ensure_ascii=False, indent=2, default=str))
        return 0
    except ErroValidacao as e:
        print(json.dumps({"ok": False, "tipo_erro": "validacao", "erro": str(e)}, ensure_ascii=False, indent=2))
        return 2
    except (ErroBackup, sqlite3.Error, OSError) as e:
        print(json.dumps({"ok": False, "tipo_erro": "banco_ou_backup", "erro": str(e)}, ensure_ascii=False, indent=2))
        return 3


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
