"""Camada de leitura do banco da skill. SOMENTE LEITURA.

- Abre o SQLite com mode=ro + PRAGMA query_only (nunca escreve).
- Nomes de coluna vem sempre da tabela `colunas` (lista permitida); valores sempre parametrizados.
- Placa, chassi e demais identificadores saem mascarados por padrao.
- Nao presume o esquema: descobre os "papeis" (marca, uf, data...) pelos nomes reais das colunas.
"""
import datetime as dt
import json
import re
import sqlite3
import time
from pathlib import Path

from portal.seguranca import mascarar_celula, mascarar_chave, mascarar_linha
from portal.skill_ref import carregar_skill

DB_NOME = "emplacamentos.db"
RESERVADAS = ("chave", "primeira_carga", "atualizado_em")
SQL_SEGURO = re.compile(r"^[a-z0-9_]+$")
DIMENSOES = ("marca", "modelo", "uf", "municipio")
FILTROS_LINHA = {"carga", "marca", "modelo", "uf", "municipio", "de", "ate", "q"}
FILTROS_MERCADO = {"marca", "modelo", "uf", "municipio", "de", "ate"}
BUSCA_MIN = 4
LIMITE_POR_PAGINA = 200

# Nomes (ja normalizados) que cada "papel" pode ter no export. A ordem e a prioridade.
ALIASES = {
    "chassi": ["chassi", "chassis", "numero_chassi", "n_chassi"],
    "placa": ["placa", "placa_veiculo"],
    "marca": ["marca", "fabricante", "montadora"],
    "modelo": ["modelo", "modelo_veiculo", "modelo_comercial"],
    "data": ["data_emplacamento", "data_do_emplacamento", "dt_emplacamento", "data_de_emplacamento",
             "emplacamento", "data"],
    "uf": ["uf", "estado", "uf_emplacamento", "uf_do_emplacamento", "estado_emplacamento"],
    "municipio": ["municipio", "cidade", "municipio_emplacamento", "municipio_do_emplacamento"],
    "tipo_pessoa": ["tipo_pessoa", "tipo_de_pessoa"],
    "cnpj": ["cnpj_empresa", "cnpj_cliente", "cnpj"],
}
SEM_VALOR = "(sem valor)"


class ErroConsulta(ValueError):
    """Parametro invalido numa consulta. Vira HTTP 422 na API."""


def _data_valida(texto, nome):
    try:
        return dt.datetime.strptime(str(texto), "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise ErroConsulta(f"'{nome}' deve estar no formato AAAA-MM-DD") from None


def _like(texto):
    return "%" + texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


STATUS_COLETOR = "coletor_status.json"   # escrito pelo coletor do servidor; so contagens, nunca dado pessoal


class Base:
    def __init__(self, dados_dir, agora=None):
        self.dados = Path(dados_dir)
        self.db = self.dados / DB_NOME
        self._agora = agora or dt.datetime.now
        self._ver = (None, 0.0, None)  # (assinatura do arquivo, quando, resultado)

    # ------------------------------------------------------------ conexao

    def _con(self):
        con = sqlite3.connect(self.db.resolve().as_uri() + "?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only = ON")
        return con

    def coletor(self):
        """Estado do coletor automatico (publicado por ele em coletor_status.json)."""
        try:
            st = json.loads((self.dados / STATUS_COLETOR).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"existe": False}
        ts, intervalo = st.get("batimento_ts"), st.get("intervalo_s") or 60
        parado = not isinstance(ts, (int, float)) or (time.time() - ts) > intervalo * 3
        return {"existe": True, "parado": parado, **{k: st.get(k) for k in (
            "batimento", "aguardando", "rejeitados", "ultimo_sucesso", "ultimo_erro")}}

    def existe(self):
        if not self.db.is_file() or self.db.stat().st_size == 0:
            return False
        try:
            con = self._con()
            try:
                con.execute("SELECT 1 FROM emplacamentos LIMIT 1").fetchall()
                con.execute("SELECT 1 FROM colunas LIMIT 1").fetchall()
                return True
            finally:
                con.close()
        except sqlite3.Error:
            return False

    # ------------------------------------------------------------- esquema

    def colunas(self):
        if not self.existe():
            return []
        con = self._con()
        try:
            return [{"sql": r["sql"], "original": r["original"]}
                    for r in con.execute("SELECT sql, original FROM colunas ORDER BY ordem")
                    if SQL_SEGURO.match(r["sql"])]
        finally:
            con.close()

    def papeis(self):
        presentes = {c["sql"] for c in self.colunas()}
        return {p: next((a for a in aliases if a in presentes), None) for p, aliases in ALIASES.items()}

    def _masc(self, slug, valor, papeis):
        return mascarar_celula(slug, valor, papeis)

    # --------------------------------------------------------------- cargas

    def _cargas(self, con):
        return [(r[0], r[1]) for r in con.execute(
            "SELECT primeira_carga, COUNT(*) FROM emplacamentos GROUP BY primeira_carga "
            "ORDER BY primeira_carga DESC")]

    # --------------------------------------------------------------- painel

    def _verificacao(self):
        """skill.verificar() le a base inteira para o hash: guarda por 60s e por assinatura do arquivo."""
        st = self.db.stat()
        assinatura = (st.st_mtime_ns, st.st_size)
        antes, quando, res = self._ver
        if antes == assinatura and time.monotonic() - quando < 60:
            return res
        res = carregar_skill().verificar(self.dados)
        self._ver = (assinatura, time.monotonic(), res)
        return res

    def painel(self):
        if not self.existe():
            return {"existe": False}
        skill = carregar_skill()
        st = skill.status(self.dados, agora=self._agora())
        ver = self._verificacao()
        con = self._con()
        try:
            cargas = self._cargas(con)
            ult = con.execute("SELECT tipo, quando, resumo FROM execucoes ORDER BY id DESC LIMIT 1").fetchone()
        finally:
            con.close()
        ultima_carga = cargas[0][0] if cargas else None
        so_inicial = len(cargas) <= 1
        ultima_exec = None
        if ult:
            try:
                resumo = json.loads(ult["resumo"])
            except (TypeError, ValueError):
                resumo = {}
            ultima_exec = {"tipo": ult["tipo"], "quando": ult["quando"], "resumo": resumo}
        dias = st.get("dias_desde_ultimo_export")
        alertas, saude = [], "ok"
        integra = bool(ver.get("base_integra") and ver.get("backup_integro") and ver.get("backup_identico_a_base"))
        if not integra:
            saude = "critico"
            alertas.append("Base ou backup nao conferem. Rode 'verificar' na skill antes de confiar nos numeros.")
        if dias is not None and dias >= 3:
            saude = "critico" if dias >= 7 else (saude if saude == "critico" else "atencao")
            alertas.append(f"Ultima atualizacao ha {dias} dias.")
        if ultima_exec and ultima_exec["tipo"] == "pulo":
            saude = saude if saude == "critico" else "atencao"
            alertas.append("A ultima execucao foi um pulo: " + str(ultima_exec["resumo"].get("motivo", "")))
        if not st.get("backup_espelho"):
            alertas.append("Pasta espelho do backup nao configurada (recomendado).")
        return {
            "existe": True, "total": st["total"], "chave": st["chave"],
            "fonte_atualizada": st.get("fonte_atualizada"), "periodo": st.get("periodo"),
            "ultimo_export": st.get("ultimo_export"), "dias_desde_ultimo_export": dias,
            "backup": {"ultimo": st.get("ultimo_backup"), "quantidade": st.get("backups"),
                       "base_integra": bool(ver.get("base_integra")), "integro": bool(ver.get("backup_integro")),
                       "identico": bool(ver.get("backup_identico_a_base")),
                       "espelho_configurado": bool(st.get("backup_espelho"))},
            "ultima_execucao": ultima_exec,
            "carga_ultima": ultima_carga,
            "novos_ultima_carga": 0 if so_inicial else cargas[0][1],
            "carga_inicial_apenas": so_inicial,
            "saude": saude, "alertas": alertas,
        }

    # ---------------------------------------------------------------- filtros

    def _where(self, filtros, permitidos, papeis, cargas=None, busca_sensivel=True):
        desconhecidos = set(filtros) - permitidos
        if desconhecidos:
            raise ErroConsulta("filtro nao suportado: " + ", ".join(sorted(desconhecidos)))
        cl, pr = [], []
        for campo in ("marca", "modelo", "uf", "municipio"):
            if filtros.get(campo) not in (None, ""):
                col = papeis.get(campo)
                if not col:
                    raise ErroConsulta(f"filtro '{campo}' indisponivel: a base nao tem essa coluna")
                cl.append(f'"{col}" = ?')
                pr.append(str(filtros[campo]))
        de, ate = filtros.get("de"), filtros.get("ate")
        if de or ate:
            col = papeis.get("data")
            if not col:
                raise ErroConsulta("filtro de periodo indisponivel: a base nao tem coluna de data")
            if de:
                cl.append(f'substr("{col}", 1, 10) >= ?')
                pr.append(_data_valida(de, "de"))
            if ate:
                cl.append(f'substr("{col}", 1, 10) <= ?')
                pr.append(_data_valida(ate, "ate"))
        q = (filtros.get("q") or "").strip()
        if q:
            if len(q) < BUSCA_MIN:
                raise ErroConsulta(f"a busca precisa de pelo menos {BUSCA_MIN} caracteres")
            # sem busca_sensivel (MCP), chassi e chave ficam fora: busca por trecho viraria oraculo para
            # reconstruir o chassi inteiro a partir da mascara
            papeis_busca = ("chassi", "placa", "modelo", "municipio", "marca") if busca_sensivel else \
                ("placa", "modelo", "municipio", "marca")
            alvos = [papeis[p] for p in papeis_busca if papeis.get(p)]
            partes = (["chave LIKE ? ESCAPE '\\'"] if busca_sensivel else []) + \
                [f'"{c}" LIKE ? ESCAPE \'\\\'' for c in alvos]
            cl.append("(" + " OR ".join(partes) + ")")
            pr.extend([_like(q)] * len(partes))
        if cargas is not None:
            carga = filtros.get("carga") or "ultima"
            datas = [c for c, _ in cargas]
            if carga == "todas":
                pass
            elif carga == "ultima":
                if datas:
                    cl.append("primeira_carga = ?")
                    pr.append(datas[0])
            elif carga in datas:
                cl.append("primeira_carga = ?")
                pr.append(carga)
            elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", carga):
                cl.append("substr(primeira_carga, 1, 10) = ?")
                pr.append(carga)
            else:
                raise ErroConsulta("carga invalida")
        return (" WHERE " + " AND ".join(cl)) if cl else "", pr

    def _selecionar(self, con, filtros, pagina, por, papeis, busca_sensivel=True):
        cols = self.colunas()
        cargas = self._cargas(con)
        where, pr = self._where(filtros, FILTROS_LINHA, papeis, cargas, busca_sensivel)
        total = con.execute(f"SELECT COUNT(*) FROM emplacamentos{where}", pr).fetchone()[0]
        por = max(1, min(int(por), LIMITE_POR_PAGINA))
        pagina = max(1, int(pagina))
        data = papeis.get("data")
        ordem = (f'"{data}" DESC, ' if data else "") + "rowid DESC"
        nomes = ", ".join(f'"{c["sql"]}"' for c in cols)
        sql = (f"SELECT rowid AS _id, primeira_carga{', ' + nomes if nomes else ''} "
               f"FROM emplacamentos{where} ORDER BY {ordem} LIMIT ? OFFSET ?")
        rows = con.execute(sql, [*pr, por, (pagina - 1) * por]).fetchall()
        return cols, cargas, total, por, pagina, rows

    # ------------------------------------------------------------------ novos

    def novos(self, filtros, pagina=1, por=25, busca_sensivel=True):
        vazio = {"total": 0, "pagina": 1, "por": por, "paginas": 0, "linhas": [], "colunas": [],
                 "carga": None, "carga_inicial": False}
        if not self.existe():
            return vazio
        papeis = self.papeis()
        con = self._con()
        try:
            cols, cargas, total, por, pagina, rows = self._selecionar(con, filtros, pagina, por, papeis,
                                                                      busca_sensivel)
        finally:
            con.close()
        linhas = []
        for r in rows:
            l = {"_id": r["_id"], "primeira_carga": r["primeira_carga"]}
            l.update(mascarar_linha({c["sql"]: r[c["sql"]] for c in cols}, papeis, "lista"))
            linhas.append(l)
        carga = filtros.get("carga") or "ultima"
        escolhida = cargas[0][0] if carga == "ultima" and cargas else carga
        return {"total": total, "pagina": pagina, "por": por, "paginas": -(-total // por),
                "linhas": linhas, "colunas": cols, "papeis": papeis, "carga": escolhida,
                "carga_inicial": bool(cargas) and escolhida == cargas[-1][0]}

    def exportar(self, filtros, limite=5000, com_info=False):
        """(cabecalho, linhas) mascarados, no maximo `limite` linhas.

        Com com_info=True devolve tambem {"total", "exportadas", "truncado"}: o corte nunca e silencioso."""
        if not self.existe():
            return ([], [], {"total": 0, "exportadas": 0, "truncado": False}) if com_info else ([], [])
        papeis = self.papeis()
        cols = self.colunas()
        linhas, pagina, total = [], 1, 0
        con = self._con()
        try:
            while len(linhas) < limite:
                _cols, _cargas, total, por, _pg, rows = self._selecionar(
                    con, filtros, pagina, LIMITE_POR_PAGINA, papeis)
                for r in rows:
                    m = mascarar_linha({c["sql"]: r[c["sql"]] for c in cols}, papeis, "lista")
                    linhas.append([m[c["sql"]] for c in cols])
                    if len(linhas) >= limite:
                        break
                if not rows or pagina * por >= total:
                    break
                pagina += 1
        finally:
            con.close()
        if com_info:
            return cols, linhas, {"total": total, "exportadas": len(linhas), "truncado": len(linhas) < total}
        return cols, linhas

    def revelar(self, id_linha):
        """Linha COMPLETA (sem mascara). So a API chama isto, e sempre registra a auditoria."""
        if not self.existe():
            return None
        cols = self.colunas()
        con = self._con()
        try:
            nomes = ", ".join(f'"{c["sql"]}"' for c in cols)
            r = con.execute(f"SELECT rowid AS _id, primeira_carga{', ' + nomes if nomes else ''} "
                            f"FROM emplacamentos WHERE rowid = ?", (int(id_linha),)).fetchone()
        finally:
            con.close()
        if r is None:
            return None
        return {"_id": r["_id"], "primeira_carga": r["primeira_carga"], **{c["sql"]: r[c["sql"]] for c in cols}}

    # ---------------------------------------------------------------- mercado

    def _contagem(self, con, col, filtros, papeis):
        where, pr = self._where(filtros, FILTROS_MERCADO, papeis)
        rows = con.execute(f'SELECT COALESCE(NULLIF("{col}", \'\'), ?) AS r, COUNT(*) AS n '
                           f"FROM emplacamentos{where} GROUP BY r ORDER BY n DESC, r", [SEM_VALOR, *pr]).fetchall()
        return {r["r"]: r["n"] for r in rows}

    def mercado(self, dimensao, filtros, comparar=None, topo=15):
        if dimensao not in DIMENSOES:
            raise ErroConsulta("dimensao invalida: use " + ", ".join(DIMENSOES))
        if not self.existe():
            return {"dimensao": dimensao, "disponivel": False, "linhas": [], "total": 0}
        papeis = self.papeis()
        col = papeis.get(dimensao)
        if not col:
            return {"dimensao": dimensao, "disponivel": False, "linhas": [], "total": 0}
        con = self._con()
        try:
            atual = self._contagem(con, col, filtros, papeis)
            comp = None
            if comparar:
                base = {k: v for k, v in filtros.items() if k not in ("de", "ate")}
                comp = self._contagem(con, col, {**base, **{k: comparar[k] for k in ("de", "ate") if comparar.get(k)}}, papeis)
        finally:
            con.close()
        total = sum(atual.values())
        rotulos = sorted(set(atual) | set(comp or {}), key=lambda r: (-atual.get(r, 0), -(comp or {}).get(r, 0), r))
        linhas = []
        for r in rotulos[:topo]:
            n = atual.get(r, 0)
            l = {"rotulo": r, "total": n, "pct": round(100 * n / total, 1) if total else 0.0}
            if comp is not None:
                c = comp.get(r, 0)
                l.update(total_comp=c, delta=n - c, delta_pct=round(100 * (n - c) / c, 1) if c else None)
            linhas.append(l)
        resto = rotulos[topo:]
        if resto:
            n = sum(atual.get(r, 0) for r in resto)
            l = {"rotulo": "Outros", "total": n, "pct": round(100 * n / total, 1) if total else 0.0}
            if comp is not None:
                c = sum(comp.get(r, 0) for r in resto)
                l.update(total_comp=c, delta=n - c, delta_pct=round(100 * (n - c) / c, 1) if c else None)
            linhas.append(l)
        out = {"dimensao": dimensao, "disponivel": True, "total": total, "linhas": linhas}
        if comp is not None:
            out["total_comp"] = sum(comp.values())
        return out

    def serie_mensal(self, dimensao="marca", topo=8, filtros=None):
        filtros = filtros or {}
        vazio = {"dimensao": dimensao, "disponivel": False, "meses": [], "series": {}, "participacao": {}}
        if dimensao not in DIMENSOES:
            raise ErroConsulta("dimensao invalida: use " + ", ".join(DIMENSOES))
        if not self.existe():
            return vazio
        papeis = self.papeis()
        dim, data = papeis.get(dimensao), papeis.get("data")
        if not dim or not data:
            return vazio
        con = self._con()
        try:
            where, pr = self._where(filtros, FILTROS_MERCADO, papeis)
            extra = f' AND "{data}" != \'\'' if where else f' WHERE "{data}" != \'\''
            rows = con.execute(
                f'SELECT substr("{data}", 1, 7) AS mes, COALESCE(NULLIF("{dim}", \'\'), ?) AS r, COUNT(*) AS n '
                f"FROM emplacamentos{where}{extra} GROUP BY mes, r", [SEM_VALOR, *pr]).fetchall()
        finally:
            con.close()
        if not rows:
            return {**vazio, "disponivel": True}
        por_rotulo = {}
        for r in rows:
            por_rotulo[r["r"]] = por_rotulo.get(r["r"], 0) + r["n"]
        ordenados = sorted(por_rotulo, key=lambda k: (-por_rotulo[k], k))
        principais = ordenados[:topo]
        grupos = principais + (["Outras"] if len(ordenados) > topo else [])
        meses = sorted({r["mes"] for r in rows})
        a, m = map(int, meses[0].split("-"))
        zf, zm = map(int, meses[-1].split("-"))
        todos = []
        while (a, m) <= (zf, zm):
            todos.append(f"{a:04d}-{m:02d}")
            a, m = (a + 1, 1) if m == 12 else (a, m + 1)
        idx = {mes: i for i, mes in enumerate(todos)}
        series = {g: [0] * len(todos) for g in grupos}
        for r in rows:
            g = r["r"] if r["r"] in principais else "Outras"
            series[g][idx[r["mes"]]] += r["n"]
        totais = [sum(series[g][i] for g in grupos) for i in range(len(todos))]
        part = {g: [round(100 * series[g][i] / totais[i], 1) if totais[i] else 0.0 for i in range(len(todos))]
                for g in grupos}
        return {"dimensao": dimensao, "disponivel": True, "meses": todos, "series": series,
                "participacao": part, "totais": totais}

    # -------------------------------------------------------------- historico

    def alteracoes(self, pagina=1, por=25):
        if not self.existe():
            return {"total": 0, "pagina": 1, "por": por, "linhas": []}
        papeis = self.papeis()
        nome = {c["sql"]: c["original"] for c in self.colunas()}
        por, pagina = max(1, min(int(por), LIMITE_POR_PAGINA)), max(1, int(pagina))
        con = self._con()
        try:
            total = con.execute("SELECT COUNT(*) FROM emplacamentos_historico").fetchone()[0]
            pag = con.execute("SELECT id, chave, dados, substituido_em FROM emplacamentos_historico "
                              "ORDER BY id DESC LIMIT ? OFFSET ?", (por, (pagina - 1) * por)).fetchall()
            linhas = []
            for h in pag:
                antes = json.loads(h["dados"])
                seguinte = con.execute("SELECT dados FROM emplacamentos_historico WHERE chave = ? AND id > ? "
                                       "ORDER BY id LIMIT 1", (h["chave"], h["id"])).fetchone()
                if seguinte:
                    depois = json.loads(seguinte["dados"])
                else:
                    atual = con.execute("SELECT * FROM emplacamentos WHERE chave = ?", (h["chave"],)).fetchone()
                    depois = {k: atual[k] for k in atual.keys() if k not in RESERVADAS and atual[k] not in (None, "")} if atual else {}
                campos = []
                for sql in sorted(set(antes) | set(depois), key=lambda s: list(nome).index(s) if s in nome else 10**6):
                    a, d = antes.get(sql, ""), depois.get(sql, "")
                    if a != d:
                        campos.append({"sql": sql, "campo": nome.get(sql, sql),
                                       "antes": self._masc(sql, a, papeis), "depois": self._masc(sql, d, papeis)})
                linhas.append({"id": h["id"], "chave": mascarar_chave(h["chave"]),
                               "substituido_em": h["substituido_em"], "campos": campos})
        finally:
            con.close()
        return {"total": total, "pagina": pagina, "por": por, "paginas": -(-total // por), "linhas": linhas}

    def execucoes(self, limite=50):
        if not self.existe():
            return []
        con = self._con()
        try:
            rows = con.execute("SELECT id, tipo, quando, resumo FROM execucoes ORDER BY id DESC LIMIT ?",
                               (max(1, min(int(limite), 500)),)).fetchall()
        finally:
            con.close()
        out = []
        for r in rows:
            try:
                resumo = json.loads(r["resumo"])
            except (TypeError, ValueError):
                resumo = {}
            out.append({"id": r["id"], "tipo": r["tipo"], "quando": r["quando"], "resumo": resumo})
        return out

    # ----------------------------------------------------------- opcoes de filtro

    def valores_filtros(self):
        if not self.existe():
            return {"marca": [], "modelo": [], "uf": [], "municipio": [], "cargas": []}
        papeis = self.papeis()
        con = self._con()
        try:
            out = {}
            for dim in DIMENSOES:
                col = papeis.get(dim)
                out[dim] = [r[0] for r in con.execute(
                    f'SELECT DISTINCT "{col}" FROM emplacamentos WHERE "{col}" != \'\' ORDER BY 1 LIMIT 500')] if col else []
            out["cargas"] = [c for c, _ in self._cargas(con)]
        finally:
            con.close()
        return out
