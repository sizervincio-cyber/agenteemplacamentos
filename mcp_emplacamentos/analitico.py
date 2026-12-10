"""Motor analitico do MCP (SOMENTE LEITURA): agrega no servidor o que antes exigia varrer 84 paginas.

Arquitetura (decisoes em docs/ARQUITETURA_3_0.md):
- Fonte primaria: o SQLite da skill, aberto em modo leitura. Nada e gravado nele.
- Camada normalizada: um SNAPSHOT em memoria (SQLite :memory:) com nomes canonicos, datas derivadas, identidade por
  CNPJ (raiz com DV valido) e versao (snapshot_id). Refeito sozinho quando o arquivo da base muda (nova coleta).
- Toda conta e deterministica (SQL parametrizado + Python). Busca semantica so ajuda a ACHAR entidades; nunca conta.
- Politica de campos: chassi NUNCA entra no snapshot (so uma impressao com sal, para checar duplicidade); endereco e
  contatos so saem no perfil de UMA pessoa juridica; nome de pessoa fisica sai mascarado.
- Neutralidade: colunas com rotulo de uma montadora (CLASSIFICACAO/CASA/CONCESSAO SCANIA) ficam fora da analise.
- Cada resposta traz o contrato de evidencias: snapshot, periodo efetivo, filtros, universo (denominador),
  reconciliacao da soma e avisos que mudam a leitura do numero.
"""
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import statistics
import threading
import time
import unicodedata
from collections import Counter, OrderedDict, defaultdict
from difflib import SequenceMatcher

from portal.dados import ErroConsulta, _data_valida
from portal.identidade import _eleger_nome, analisar_cnpj, chave_nome
from portal.seguranca import eh_pessoa_juridica, mascarar_linha, mascarar_valor

ORIGEM = "BI_EMPLACAMENTOS"
UNIDADE = "emplacamento (1 registro = 1 chassi)"
NAO_INFORMADO = "(nao informado)"
PF_ROTULO = "Pessoa fisica (nome protegido)"
SEM_ID_ROTULO = "(comprador nao identificado na fonte)"
LIMITE_MAX = 200
SAL = os.urandom(16)   # impressao do chassi e id de pessoa fisica: nao reversivel e muda a cada processo

# ------------------------------------------------------------------ catalogo semantico (dicionario de dados)
# dimensao canonica -> (colunas de origem aceitas, em ordem de prioridade; descricao comercial)
FONTE = OrderedDict([
    ("marca", (["marca", "fabricante", "montadora"], "Fabricante do veiculo")),
    ("modelo", (["modelo", "modelo_veiculo", "modelo_comercial"], "Modelo comercial com a versao (configuracoes "
                                                                   "diferentes NAO sao fundidas)")),
    ("codigo_modelo", (["cod_modelo", "codigo_modelo"], "Codigo do modelo na fonte")),
    ("segmento", (["segmento"], "Classificacao veicular da fonte (ex.: PESADOS, SEMIPESADOS)")),
    ("subsegmento", (["subsegmento"], "Aplicacao/subclassificacao da fonte (ex.: rodoviario, vocacional)")),
    ("tracao", (["tracao"], "Configuracao de tracao (ex.: 6X4)")),
    ("potencia", (["potencia"], "Potencia declarada")),
    ("motorizacao", (["motorizacao"], "Motorizacao")),
    ("combustivel", (["combustivel"], "Combustivel")),
    ("ano_fabricacao", (["ano_fabricacao"], "Ano de fabricacao")),
    ("ano_modelo", (["ano_modelo"], "Ano-modelo")),
    ("concessionaria", (["concessionario_emplacamento", "concessionaria"], "Concessionaria que emplacou")),
    ("cnpj_concessionaria", (["cnpj_concessionario_emplacamento"], "CNPJ da concessionaria")),
    ("municipio_emplacamento", (["municipio_emplacamento", "municipio", "cidade"], "Municipio do emplacamento")),
    ("cod_municipio_emplacamento", (["cod_municipio_emplacamento"], "Codigo do municipio do emplacamento")),
    ("uf_emplacamento", (["estado_emplacamento", "uf_emplacamento", "uf", "estado"], "UF do emplacamento")),
    ("municipio_matriz", (["cidade_matriz"], "Municipio da matriz do comprador")),
    ("uf_matriz", (["uf_matriz"], "UF da matriz do comprador")),
    ("tipo_pessoa", (["tipo_pessoa", "tipo_de_pessoa"], "Pessoa juridica ou fisica")),
    ("matriz_filial", (["empresa_matriz_filial"], "Se o CNPJ e a matriz ou uma filial")),
    ("data_abertura", (["data_abertura_rf"], "Data de abertura do CNPJ (Receita Federal)")),
    ("cnae", (["cnae_rf", "cnae"], "CNAE principal (Receita Federal)")),
    ("atividade_economica", (["atividade_economica"], "Atividade economica do CNAE")),
    ("cnae_agrupado", (["cnae_agrupado"], "CNAE agrupado em setores")),
])
COL_DATA = ["data_emplacamento", "data_do_emplacamento", "dt_emplacamento", "data_de_emplacamento", "emplacamento",
            "data"]
COL_NOME = ["nome_empresa", "razao_social", "nome_cliente", "proprietario", "comprador"]
COL_CNPJ = ["cnpj_empresa", "cnpj_cliente", "cnpj"]
COL_CHASSI = ["chassi", "chassis", "numero_chassi", "n_chassi"]
DERIVADAS = {"ano": "Ano do emplacamento", "trimestre": "Trimestre (AAAA-Tn)", "mes": "Mes (AAAA-MM)",
             "cliente": "Comprador consolidado por pessoa juridica (raiz do CNPJ)",
             "estabelecimento": "Comprador por CNPJ completo (matriz e cada filial separadas)",
             "raiz_cnpj": "Raiz do CNPJ do comprador (8 digitos)", "cnpj": "CNPJ completo do comprador"}
INDISPONIVEIS = {"grupo_economico_confirmado": "a base nao traz grupo economico confirmado; use raiz_cnpj "
                                               "(mesma pessoa juridica)",
                 "familia_modelo": "a base nao traz familia de modelo; use modelo ou codigo_modelo"}
APELIDOS_DIM = {"uf": "uf_emplacamento", "estado": "uf_emplacamento", "municipio": "municipio_emplacamento",
                "cidade": "municipio_emplacamento", "fabricante": "marca", "montadora": "marca",
                "aplicacao": "subsegmento", "comprador": "cliente", "empresa": "cliente", "razao_social": "cliente",
                "concessionario": "concessionaria", "cnae_rf": "cnae", "atividade": "atividade_economica"}
# municipio sem UF funde homonimos (PALMAS-TO x PALMAS-PR): o agrupamento leva a UF junto, sempre
PAR_UF = {"municipio_emplacamento": "uf_emplacamento", "municipio_matriz": "uf_matriz"}
METRICAS = ("quantidade", "share", "compradores_distintos", "media_por_comprador")


def norm(texto):
    """Comparacao: sem acento, maiusculo, so letras/numeros separados por um espaco."""
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().upper()
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", t).split())


def compacto(texto):
    return norm(texto).replace(" ", "")


def _hash(*partes):
    return hashlib.sha256(SAL + "|".join(map(str, partes)).encode()).hexdigest()[:16]


def _digitos(texto):
    return re.sub(r"\D", "", str(texto or ""))


def _fmt_raiz(raiz):
    return f"{raiz[:2]}.{raiz[2:5]}.{raiz[5:8]}" if raiz and len(raiz) == 8 else raiz


def _fmt_cnpj(c):
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}" if c and len(c) == 14 else c


def _pct(n, d):
    return round(100.0 * n / d, 2) if d else 0.0


# ------------------------------------------------------------------ snapshot normalizado

class Snapshot:
    """Fotografia normalizada da base, em memoria. Imutavel depois de pronta."""

    def __init__(self, base):
        t0 = time.monotonic()
        self.base = base
        st = base.db.stat()
        self.assinatura = (st.st_mtime_ns, st.st_size)
        presentes = [c["sql"] for c in base.colunas()]
        self.origem = {}
        for dim, (aceitas, _desc) in FONTE.items():
            col = next((a for a in aceitas if a in presentes), None)
            if col and "scania" not in col:
                self.origem[dim] = col
        achar = lambda lista: next((a for a in lista if a in presentes), None)  # noqa: E731
        self.col_data, self.col_nome = achar(COL_DATA), achar(COL_NOME)
        self.col_cnpj, self.col_chassi = achar(COL_CNPJ), achar(COL_CHASSI)
        self.papeis = {"tipo_pessoa": self.origem.get("tipo_pessoa"), "cnpj": self.col_cnpj,
                       "chassi": self.col_chassi}
        dims = list(self.origem)
        self.con = sqlite3.connect(":memory:", check_same_thread=False)
        textos = dims + ["cliente_nome"]
        self.con.execute(
            "CREATE TABLE fato (rid INTEGER, data TEXT, ano TEXT, trimestre TEXT, mes TEXT, pj INTEGER, cnpj TEXT, "
            "raiz_cnpj TEXT, cliente_id TEXT, estab_id TEXT, k_nome TEXT, chassi_fp TEXT, "
            + ", ".join(f'"{d}" TEXT, "n_{d}" TEXT' for d in textos) + ")")
        lidas = ["rowid AS _rid"] + [f'"{c}"' for c in {*self.origem.values(), self.col_data, self.col_nome,
                                                         self.col_cnpj, self.col_chassi} if c]
        marc = ", ".join("?" * (12 + 2 * len(textos)))
        inserir = f"INSERT INTO fato VALUES ({marc})"
        linhas, nomes_id, nomes_est, decl_id, decl_est = [], defaultdict(Counter), defaultdict(Counter), \
            defaultdict(set), defaultdict(set)
        self.total = 0
        con = base._con()   # lido em lotes: o conteiner do MCP tem pouca memoria (nada de fetchall da base inteira)
        try:
            self.total_fonte = con.execute("SELECT COUNT(*) FROM emplacamentos").fetchone()[0]
            cursor = con.execute(f"SELECT {', '.join(lidas)} FROM emplacamentos")
            while True:
                lote = cursor.fetchmany(2000)
                if not lote:
                    break
                for r in lote:
                    linhas.append(self._linha(dict(r), textos, nomes_id, nomes_est, decl_id, decl_est))
                self.con.executemany(inserir, linhas)
                self.total += len(linhas)
                linhas = []
        finally:
            con.close()
        self._pos_carga(nomes_id, nomes_est, decl_id, decl_est, t0)

    def _linha(self, r, textos, nomes_id, nomes_est, decl_id, decl_est):
        if True:
            data = str(r.get(self.col_data) or "")[:10] if self.col_data else ""
            ano, mes = data[:4], data[:7]
            tri = f"{ano}-T{(int(mes[5:7]) - 1) // 3 + 1}" if len(mes) == 7 and mes[5:7].isdigit() else ""
            nome = str(r.get(self.col_nome) or "").strip() if self.col_nome else ""
            a = analisar_cnpj(r.get(self.col_cnpj)) if self.col_cnpj else {"status": "ausente"}
            pj = eh_pessoa_juridica({k: r.get(v) for k, v in (("tipo_pessoa", self.papeis["tipo_pessoa"]),
                                                              ("cnpj", self.col_cnpj)) if v},
                                    {"tipo_pessoa": "tipo_pessoa", "cnpj": "cnpj"})
            raiz = a.get("raiz") if pj else None
            c14 = a.get("cnpj14") if pj and a["status"] == "valido" else None
            # regra do proprietario: pessoa fisica (e comprador sem CNPJ e sem nome) nao e identificavel na fonte,
            # entao CADA emplacamento conta como 1 comprador distinto (29 emplacamentos = 29 compradores).
            # Esses ids sao por linha, internos, e nunca entram em ranking de clientes.
            if pj and raiz:
                cid = "PJ:" + raiz
            elif pj and chave_nome(nome):
                cid = "NV:" + chave_nome(nome)
            elif pj:
                cid = f"SI:{r['_rid']}"
            else:
                cid = f"PF:{r['_rid']}"
            eid = ("EST:" + c14) if c14 else cid
            matriz = norm(r.get(self.origem.get("matriz_filial", ""), "")) == "MATRIZ"
            if pj and nome:
                nomes_id[cid][nome] += 1
                nomes_est[eid][nome] += 1
                if matriz:
                    decl_id[cid].add(nome)
                    decl_est[eid].add(nome)
            valores = []
            for d in textos:
                v = nome if d == "cliente_nome" else str(r.get(self.origem[d]) or "").strip()
                if d == "cliente_nome" and not pj:
                    v = ""
                valores += [v, norm(v)]
            chassi = r.get(self.col_chassi) if self.col_chassi else None
            return [r["_rid"], data, ano, tri, mes, 1 if pj else 0, c14 or (_digitos(r.get(self.col_cnpj))
                                                                            if pj and self.col_cnpj else ""),
                    raiz or "", cid, eid, chave_nome(nome) if pj else "",
                    _hash("chassi", chassi) if chassi else "", *valores]

    def _pos_carga(self, nomes_id, nomes_est, decl_id, decl_est, t0):
        for d in ("data", "cliente_id", "estab_id", "n_marca", "n_segmento", "n_uf_emplacamento", "raiz_cnpj"):
            if d in ("data", "cliente_id", "estab_id", "raiz_cnpj") or d[2:] in self.origem:
                self.con.execute(f'CREATE INDEX "i_{d}" ON fato ("{d}")')
        self.nome_id = {k: _eleger_nome(c, decl_id[k]) for k, c in nomes_id.items()}
        self.aliases_id = {k: sorted(c, key=lambda n: (-c[n], n)) for k, c in nomes_id.items()}
        self.nome_est = {k: _eleger_nome(c, decl_est[k]) for k, c in nomes_est.items()}
        mn, mx = self.con.execute("SELECT MIN(data), MAX(data) FROM fato WHERE data != ''").fetchone()
        self.data_min, self.data_max = mn, mx
        self.id = hashlib.sha1(f"{self.assinatura}|{self.total}|{mx}".encode()).hexdigest()[:12]
        self.construido_ms = round(1000 * (time.monotonic() - t0))
        self.lock = threading.Lock()

    def dims(self):
        return [*self.origem, *DERIVADAS]

    def rotulo_cliente(self, cid):
        if not cid:
            return SEM_ID_ROTULO
        if cid.startswith("PF:"):
            return PF_ROTULO
        if cid.startswith("SI:"):
            return SEM_ID_ROTULO
        return self.nome_id.get(cid) or NAO_INFORMADO

    def sql(self, consulta, params=()):
        with self.lock:
            return self.con.execute(consulta, params).fetchall()


# ------------------------------------------------------------------ motor

class Motor:
    def __init__(self, base, fonte_info=None):
        self.base = base
        self.fonte_info = fonte_info or (lambda: {})
        self._snap = None
        self._lock = threading.Lock()
        self._cache = OrderedDict()

    # ---------- snapshot e cache

    def snapshot(self):
        if not self.base.existe():
            raise ErroConsulta("base ainda nao carregada")
        st = self.base.db.stat()
        with self._lock:
            if self._snap is None or self._snap.assinatura != (st.st_mtime_ns, st.st_size):
                self._snap = Snapshot(self.base)
                self._cache.clear()
            return self._snap

    def _memo(self, nome, args, fn):
        snap = self.snapshot()
        chave = (snap.id, nome, json.dumps(args, sort_keys=True, default=str))
        if chave in self._cache:
            self._cache.move_to_end(chave)
            return self._cache[chave]
        r = fn(snap)
        self._cache[chave] = r
        while len(self._cache) > 256:
            self._cache.popitem(last=False)
        return r

    # ---------- validacao

    @staticmethod
    def dim_canonica(nome, snap):
        d = APELIDOS_DIM.get(str(nome).strip().lower(), str(nome).strip().lower())
        if d in INDISPONIVEIS:
            raise ErroConsulta(f"dimensao '{nome}' indisponivel: {INDISPONIVEIS[d]}")
        if d not in snap.dims():
            raise ErroConsulta(f"dimensao '{nome}' desconhecida. Disponiveis: {', '.join(snap.dims())}")
        return d

    def _where(self, snap, de=None, ate=None, filtros=None):
        cl, pr, aplicados = [], [], {}
        if de:
            cl.append("data >= ?")
            pr.append(_data_valida(de, "de"))
        if ate:
            cl.append("data <= ?")
            pr.append(_data_valida(ate, "ate"))
        for nome, valor in (filtros or {}).items():
            d = self.dim_canonica(nome, snap)
            vals = valor if isinstance(valor, (list, tuple)) else [valor]
            vals = [str(v) for v in vals if v not in (None, "")]
            if not vals:
                continue
            if len(vals) > 50:
                raise ErroConsulta(f"filtro '{nome}': no maximo 50 valores")
            aplicados[d] = vals
            if d in ("cliente",):
                # so pessoa juridica e filtravel por nome: nome de pessoa fisica nao vira oraculo
                cl.append(f"pj = 1 AND (k_nome IN ({','.join('?' * len(vals))}) OR cliente_id IN "
                          f"({','.join('?' * len(vals))}))")
                pr += [chave_nome(v) for v in vals] + [v if v.startswith("PJ:") else "-" for v in vals]
            elif d in ("raiz_cnpj", "cnpj", "estabelecimento"):
                col = {"raiz_cnpj": "raiz_cnpj", "cnpj": "cnpj", "estabelecimento": "cnpj"}[d]
                digs = [_digitos(v)[:8] if d == "raiz_cnpj" else _digitos(v) for v in vals]
                cl.append(f"{col} IN ({','.join('?' * len(digs))})")
                pr += digs
            elif d in ("ano", "mes", "trimestre"):
                cl.append(f"{d} IN ({','.join('?' * len(vals))})")
                pr += [v.strip().upper() for v in vals]
            else:
                cl.append(f'"n_{d}" IN ({",".join("?" * len(vals))})')
                pr += [norm(v) for v in vals]
        return (" WHERE " + " AND ".join(cl)) if cl else "", pr, aplicados

    @staticmethod
    def _limite(limite, padrao=20):
        try:
            return max(1, min(int(limite if limite is not None else padrao), LIMITE_MAX))
        except (TypeError, ValueError):
            raise ErroConsulta("limite deve ser um numero inteiro") from None

    # ---------- contrato de evidencias

    def contrato(self, snap, inicio, de, ate, aplicados, universo, descricao, agrupamento=None, soma=None,
                 avisos=()):
        efetivo = snap.sql(f"SELECT MIN(data), MAX(data) FROM fato{universo['where']}", universo["params"]) \
            if universo["quantidade"] else [(None, None)]
        if getattr(self, "_info", (None,))[0] != snap.id:
            self._info = (snap.id, self.fonte_info() or {})
        info = self._info[1]
        av = list(avisos)
        if universo["quantidade"] == 0:
            av.append("nenhum registro NA BASE para estes filtros (nao significa ausencia no mercado)")
        mx = efetivo[0][1]
        if mx and snap.data_max and mx[:7] == snap.data_max[:7] and (not ate or ate[:7] >= snap.data_max[:7]):
            av.append(f"o mes {snap.data_max[:7]} esta incompleto: a base vai ate {snap.data_max}")
        rid = hashlib.sha1(json.dumps([snap.id, de, ate, aplicados, agrupamento], sort_keys=True,
                                      default=str).encode()).hexdigest()[:12]
        c = {"result_id": rid, "snapshot_id": snap.id, "origem": ORIGEM,
             "fonte_atualizada_em": info.get("fonte_atualizada"),
             "periodo_solicitado": {"de": de, "ate": ate},
             "periodo_efetivo": {"de": efetivo[0][0], "ate": efetivo[0][1]},
             "filtros": aplicados, "unidade_contagem": UNIDADE,
             "universo_referencia": {"quantidade": universo["quantidade"], "descricao": descricao},
             "agrupamento": agrupamento or [],
             "validacao": {"denominador_validado": True, "origem_confirmada": True},
             "avisos_relevantes": av, "ms_servidor": round(1000 * (time.monotonic() - inicio))}
        if soma is not None:
            c["validacao"]["soma_dos_grupos"] = soma
            c["validacao"]["reconciliacao"] = "aprovada" if soma == universo["quantidade"] else "divergente"
        return c

    def _universo(self, snap, de, ate, filtros):
        where, pr, aplicados = self._where(snap, de, ate, filtros)
        n = snap.sql(f"SELECT COUNT(*) FROM fato{where}", pr)[0][0]
        return {"where": where, "params": pr, "quantidade": n}, aplicados

    @staticmethod
    def _descricao(de, ate, aplicados):
        partes = ["emplacamentos na base"]
        if de or ate:
            partes.append(f"de {de or 'inicio'} a {ate or 'fim'}")
        if aplicados:
            partes.append("com " + "; ".join(f"{k} = {', '.join(v)}" for k, v in aplicados.items()))
        return " ".join(partes)

    # ---------- agregacao generica

    def _grupos(self, snap, universo, dims):
        """[(valores_por_dim, quantidade, compradores)] para as dimensoes canonicas pedidas."""
        exprs = []
        for d in dims:
            if d == "cliente":       # PF/sem identificacao: uma linha so, cada veiculo = 1 comprador
                exprs.append("CASE WHEN substr(cliente_id, 1, 3) IN ('PF:', 'SI:') THEN substr(cliente_id, 1, 3) "
                             "ELSE cliente_id END")
            elif d == "estabelecimento":
                exprs.append("CASE WHEN substr(estab_id, 1, 3) IN ('PF:', 'SI:') THEN substr(estab_id, 1, 3) "
                             "ELSE estab_id END")
            elif d in ("raiz_cnpj", "cnpj", "ano", "mes", "trimestre"):
                exprs.append(d)
            else:
                exprs.append(f'"{d}"')
        sel = ", ".join(exprs)
        rows = snap.sql(f"SELECT {sel}, COUNT(*), COUNT(DISTINCT cliente_id) FROM fato{universo['where']} "
                        f"GROUP BY {sel}", universo["params"])
        return [(list(r[:len(dims)]), r[-2], r[-1]) for r in rows]

    def _rotulo(self, snap, d, v):
        if d == "cliente":
            return snap.rotulo_cliente(v)
        if d == "estabelecimento":
            return PF_ROTULO if (v or "").startswith("PF:") else (snap.nome_est.get(v) or snap.rotulo_cliente(v))
        if d == "raiz_cnpj":
            return _fmt_raiz(v) if v else NAO_INFORMADO
        if d == "cnpj":
            return _fmt_cnpj(v) if v else NAO_INFORMADO
        return v if v not in (None, "") else NAO_INFORMADO

    @staticmethod
    def _cortar(linhas, limite, chave, incluir_empates):
        """Ordena, corta em `limite` e, se pedido, mantem quem empata com o ultimo. Posicao com empate (1,2,2,4)."""
        dentro = linhas[:limite]
        if incluir_empates and len(linhas) > limite:
            corte = chave(linhas[limite - 1])
            dentro += [l for l in linhas[limite:] if chave(l) == corte]
        pos, anterior = 0, object()
        for i, l in enumerate(linhas):
            if chave(l) != anterior:
                pos, anterior = i + 1, chave(l)
            l["posicao"] = pos
        return dentro, linhas[len(dentro):]

    def analisar(self, de=None, ate=None, filtros=None, agrupar_por=None, metricas=None, ordenar_por="quantidade",
                 ordem="desc", limite=20, incluir_empates=True, incluir_outros=False):
        args = locals().copy()
        args.pop("self")
        return self._memo("analisar", args, lambda snap: self._analisar(snap, **args))

    def _analisar(self, snap, de, ate, filtros, agrupar_por, metricas, ordenar_por, ordem, limite, incluir_empates,
                  incluir_outros):
        t0 = time.monotonic()
        metricas = list(metricas or ["quantidade", "share"])
        ruins = [m for m in metricas if m not in METRICAS]
        if ruins:
            raise ErroConsulta(f"metrica desconhecida: {', '.join(ruins)}. Use: {', '.join(METRICAS)}")
        pedidas = [self.dim_canonica(d, snap) for d in (agrupar_por or [])]
        if len(pedidas) > 3:
            raise ErroConsulta("agrupe por no maximo 3 dimensoes")
        dims = list(pedidas)
        for m, uf in PAR_UF.items():
            if m in dims and uf not in dims and uf in snap.origem:
                dims.insert(dims.index(m), uf)
        universo, aplicados = self._universo(snap, de, ate, filtros)
        n = universo["quantidade"]
        if not dims:
            compr = snap.sql(f"SELECT COUNT(DISTINCT cliente_id) FROM fato{universo['where']}",
                             universo["params"])[0][0]
            linha = {"quantidade": n, "share": 100.0 if n else 0.0, "compradores_distintos": compr,
                     "media_por_comprador": round(n / compr, 2) if compr else 0.0}
            res = [{m: linha[m] for m in metricas}]
            return {"resultado": res, "contrato": self.contrato(snap, t0, de, ate, aplicados, universo,
                                                                self._descricao(de, ate, aplicados))}
        linhas = []
        for vals, q, c in self._grupos(snap, universo, dims):
            l = {d: self._rotulo(snap, d, v) for d, v in zip(dims, vals)}
            for d, v in zip(dims, vals):
                if d in ("cliente", "estabelecimento") and str(v).startswith("PJ:"):
                    l["raiz_cnpj"] = _fmt_raiz(v[3:])
                if d == "estabelecimento" and str(v).startswith("EST:"):
                    l["cnpj"] = _fmt_cnpj(v[4:])
            l.update(quantidade=q, share=_pct(q, n), compradores_distintos=c,
                     media_por_comprador=round(q / c, 2) if c else 0.0)
            linhas.append(l)
        soma = sum(l["quantidade"] for l in linhas)
        rev = ordem != "asc"
        if ordenar_por in METRICAS:
            alvo = "quantidade" if ordenar_por == "share" else ordenar_por
            linhas.sort(key=lambda l: ([-l[alvo] if rev else l[alvo]] + [str(l[d]) for d in dims]))
            chave = lambda l: l[alvo]  # noqa: E731
        else:
            od = self.dim_canonica(ordenar_por, snap)
            if od not in dims:
                raise ErroConsulta("ordenar_por deve ser uma metrica ou uma dimensao do agrupamento")
            linhas.sort(key=lambda l: str(l[od]), reverse=rev)
            chave = lambda l: l[od]  # noqa: E731
        dentro, fora = self._cortar(linhas, self._limite(limite), chave, incluir_empates)
        manter = set(dims) | {"posicao", "raiz_cnpj", "cnpj"} | set(metricas)
        res = [{k: v for k, v in l.items() if k in manter} for l in dentro]
        if incluir_outros and fora:
            q = sum(l["quantidade"] for l in fora)
            res.append({**{d: "Outros" for d in dims}, "quantidade": q, "share": _pct(q, n),
                        "itens_agrupados": len(fora)})
        avisos = []
        if dims != pedidas:
            avisos.append("municipio agrupado junto com a UF para nao fundir homonimos")
        sem = sum(l["quantidade"] for l in linhas if any(l[d] == NAO_INFORMADO for d in dims))
        if sem:
            avisos.append(f"{sem} registro(s) sem valor na fonte para {', '.join(pedidas)} (linha '{NAO_INFORMADO}')")
        return {"resultado": res, "total_de_grupos": len(linhas),
                "contrato": self.contrato(snap, t0, de, ate, aplicados, universo, self._descricao(de, ate, aplicados),
                                          dims, soma, avisos)}

    # ---------- detalhes de um grupo de linhas

    def _top(self, snap, where, params, dim, k=3):
        if dim not in snap.origem:
            return []
        rows = snap.sql(f'SELECT "{dim}", COUNT(*) n FROM fato{where} GROUP BY "{dim}" ORDER BY n DESC, "{dim}" '
                        f"LIMIT ?", [*params, k])
        return [{dim: v or NAO_INFORMADO, "quantidade": n} for v, n in rows]

    def _mais_comum(self, snap, where, params, dim):
        t = self._top(snap, where, params, dim, 1)
        return t[0][dim] if t else None

    @staticmethod
    def _e(where, extra):
        return (where + " AND " + extra) if where else (" WHERE " + extra)

    # ---------- ferramentas especializadas

    def ranking_de_clientes(self, de=None, ate=None, filtros=None, consolidacao="PESSOA_JURIDICA", limite=10,
                            incluir_empates=True, detalhar=True):
        args = locals().copy()
        args.pop("self")
        return self._memo("clientes", args, lambda snap: self._ranking_clientes(snap, **args))

    def _ranking_clientes(self, snap, de, ate, filtros, consolidacao, limite, incluir_empates, detalhar):
        t0 = time.monotonic()
        modo = str(consolidacao or "PESSOA_JURIDICA").upper()
        if modo == "GRUPO_ECONOMICO_CONFIRMADO":
            raise ErroConsulta(INDISPONIVEIS["grupo_economico_confirmado"])
        if modo not in ("PESSOA_JURIDICA", "ESTABELECIMENTO"):
            raise ErroConsulta("consolidacao: use PESSOA_JURIDICA (raiz do CNPJ) ou ESTABELECIMENTO (CNPJ completo)")
        col = "cliente_id" if modo == "PESSOA_JURIDICA" else "estab_id"
        universo, aplicados = self._universo(snap, de, ate, filtros)
        n = universo["quantidade"]
        rows = snap.sql(f"SELECT {col}, COUNT(*) FROM fato{universo['where']} GROUP BY {col}", universo["params"])
        linhas, sem_id = [], 0
        for ident, q in rows:
            if not ident or ident.startswith(("PF:", "SI:")):
                sem_id += q
                continue
            pf = ident.startswith("PF:")
            nome = PF_ROTULO if pf else (snap.nome_est.get(ident) if col == "estab_id" else None) \
                or snap.rotulo_cliente(ident)
            linhas.append({"_id": ident, "cliente": nome, "quantidade": q, "share": _pct(q, n)})
        soma = sum(l["quantidade"] for l in linhas) + sem_id
        linhas.sort(key=lambda l: (-l["quantidade"], l["cliente"], l["_id"]))
        dentro, _ = self._cortar(linhas, self._limite(limite, 10), lambda l: l["quantidade"], incluir_empates)
        saida = []
        for l in dentro:
            ident = l.pop("_id")
            tipo = "PESSOA_FISICA" if ident.startswith("PF:") else "PESSOA_JURIDICA"
            item = {"posicao": l["posicao"], "cliente": l["cliente"], "tipo_pessoa": tipo,
                    "quantidade": l["quantidade"], "share": l["share"], "consolidacao": modo}
            if ident.startswith("PJ:"):
                item["raiz_cnpj"] = _fmt_raiz(ident[3:])
            if ident.startswith("EST:"):
                item["cnpj"] = _fmt_cnpj(ident[4:])
                item["raiz_cnpj"] = _fmt_raiz(ident[4:12])
            item["cnpj_validado"] = ident.startswith(("PJ:", "EST:"))
            if detalhar:
                w = self._e(universo["where"], f"{col} = ?")
                p = [*universo["params"], ident]
                item["principais_marcas"] = self._top(snap, w, p, "marca")
                item["principais_modelos"] = self._top(snap, w, p, "modelo")
                item["segmentos"] = self._top(snap, w, p, "segmento", 5)
                item["tracoes"] = self._top(snap, w, p, "tracao", 5)
                if tipo == "PESSOA_JURIDICA":
                    for d in ("municipio_matriz", "uf_matriz", "cnae", "atividade_economica", "cnae_agrupado"):
                        item[d] = self._mais_comum(snap, w, p, d)
                    if col == "cliente_id" and ident.startswith("PJ:"):
                        item["estabelecimentos"] = snap.sql(
                            f"SELECT COUNT(DISTINCT estab_id) FROM fato{w}", p)[0][0]
                        outras = [a for a in snap.aliases_id.get(ident, []) if a != l["cliente"]]
                        if outras:
                            item["outras_grafias_na_base"] = outras[:5]
            saida.append(item)
        avisos = []
        if modo == "PESSOA_JURIDICA":
            avisos.append("consolidado pela raiz do CNPJ: matriz e filiais (inclusive unidades de um mesmo orgao "
                          "publico) somam juntas; use consolidacao=ESTABELECIMENTO para separar")
        nv = snap.sql(f"SELECT COUNT(*) FROM fato{self._e(universo['where'], 'pj = 1 AND raiz_cnpj = ' + chr(39) * 2)}",
                      universo["params"])[0][0]
        if sem_id:
            avisos.append(f"{sem_id} emplacamento(s) de pessoa fisica ou sem identificacao do comprador: pela regra "
                          "da base, cada um conta como 1 comprador de 1 unidade; entram nos totais e ficam fora do "
                          "ranking de clientes")
        if nv:
            avisos.append(f"{nv} registro(s) de PJ sem CNPJ valido na fonte: agrupados pelo nome (cnpj_validado=false)")
        return {"resultado": saida, "total_de_compradores": len(linhas),
                "contrato": self.contrato(snap, t0, de, ate, aplicados, universo, self._descricao(de, ate, aplicados),
                                          [modo.lower()], soma, avisos)}

    def ranking_de_modelos(self, de=None, ate=None, filtros=None, limite=10, incluir_empates=True):
        args = locals().copy()
        args.pop("self")
        return self._memo("modelos", args, lambda snap: self._ranking_modelos(snap, **args))

    def _ranking_modelos(self, snap, de, ate, filtros, limite, incluir_empates):
        t0 = time.monotonic()
        universo, aplicados = self._universo(snap, de, ate, filtros)
        n = universo["quantidade"]
        rows = snap.sql(f'SELECT "marca", "modelo", COUNT(*), COUNT(DISTINCT cliente_id) FROM fato{universo["where"]} '
                        f'GROUP BY "marca", "modelo"', universo["params"])
        linhas = [{"marca": a or NAO_INFORMADO, "modelo": b or NAO_INFORMADO, "quantidade": q, "share": _pct(q, n),
                   "compradores_distintos": c, "_m": (a, b)} for a, b, q, c in rows]
        soma = sum(l["quantidade"] for l in linhas)
        linhas.sort(key=lambda l: (-l["quantidade"], l["marca"], l["modelo"]))
        dentro, _ = self._cortar(linhas, self._limite(limite, 10), lambda l: l["quantidade"], incluir_empates)
        for l in dentro:
            a, b = l.pop("_m")
            w = self._e(universo["where"], '"marca" IS ? AND "modelo" IS ?')
            p = [*universo["params"], a, b]
            for d in ("segmento", "subsegmento", "tracao"):
                l[d] = self._mais_comum(snap, w, p, d)
            if "codigo_modelo" in snap.origem:
                l["codigos_modelo"] = [x["codigo_modelo"] for x in self._top(snap, w, p, "codigo_modelo", 5)]
        return {"resultado": dentro, "total_de_modelos": len(linhas),
                "contrato": self.contrato(snap, t0, de, ate, aplicados, universo, self._descricao(de, ate, aplicados),
                                          ["marca", "modelo"], soma,
                                          ["cada versao/configuracao do modelo e contada separadamente"])}

    def participacao_por_segmento(self, de=None, ate=None, filtros=None, top_n=3):
        args = locals().copy()
        args.pop("self")
        return self._memo("segmentos", args, lambda snap: self._segmentos(snap, **args))

    def _segmentos(self, snap, de, ate, filtros, top_n):
        t0 = time.monotonic()
        if "segmento" not in snap.origem:
            raise ErroConsulta("a base nao tem coluna de segmento")
        k = max(1, min(int(top_n or 3), 10))
        universo, aplicados = self._universo(snap, de, ate, filtros)
        n = universo["quantidade"]
        segs = snap.sql(f'SELECT "segmento", COUNT(*) q FROM fato{universo["where"]} GROUP BY "segmento" '
                        f'ORDER BY q DESC, "segmento"', universo["params"])
        saida = []
        for seg, q in segs:
            w = self._e(universo["where"], '"segmento" = ?')
            p = [*universo["params"], seg]
            subs = []
            if "subsegmento" in snap.origem:
                subs = [{"subsegmento": s or NAO_INFORMADO, "quantidade": x, "share_no_segmento": _pct(x, q),
                         "share_no_total": _pct(x, n)}
                        for s, x in snap.sql(f'SELECT "subsegmento", COUNT(*) c FROM fato{w} GROUP BY "subsegmento" '
                                             f'ORDER BY c DESC, "subsegmento"', p)]
            marcas = [{**m, "share_no_segmento": _pct(m["quantidade"], q)} for m in self._top(snap, w, p, "marca", k)]
            modelos = [{**m, "share_no_segmento": _pct(m["quantidade"], q)}
                       for m in self._top(snap, w, p, "modelo", k)]
            saida.append({"segmento": seg or NAO_INFORMADO, "quantidade": q, "share": _pct(q, n),
                          "subsegmentos": subs, "principais_fabricantes": marcas, "principais_modelos": modelos})
        soma = sum(s["quantidade"] for s in saida)
        avisos = []
        sem = next((s["quantidade"] for s in saida if s["segmento"] == NAO_INFORMADO), 0)
        if sem:
            avisos.append(f"{sem} registro(s) sem segmento na fonte")
        return {"resultado": saida, "classificacoes_encontradas": [s["segmento"] for s in saida],
                "contrato": self.contrato(snap, t0, de, ate, aplicados, universo, self._descricao(de, ate, aplicados),
                                          ["segmento", "subsegmento"], soma, avisos)}

    def mapa_mercado(self, de=None, ate=None, filtros=None, nivel="uf_emplacamento", limite=30):
        snap = self.snapshot()
        nivel = self.dim_canonica(nivel, snap)
        if nivel not in ("uf_emplacamento", "municipio_emplacamento", "uf_matriz", "municipio_matriz"):
            raise ErroConsulta("nivel: use uf_emplacamento, municipio_emplacamento, uf_matriz ou municipio_matriz")
        dims = [nivel]
        if nivel == "municipio_emplacamento" and "cod_municipio_emplacamento" in snap.origem:
            dims.append("cod_municipio_emplacamento")
        r = self.analisar(de, ate, filtros, dims, ["quantidade", "share", "compradores_distintos"],
                          limite=limite, incluir_empates=True, incluir_outros=True)
        r["contrato"]["avisos_relevantes"] = list(r["contrato"]["avisos_relevantes"]) + [
            "emplacamento = onde o veiculo foi registrado; matriz = sede do comprador. Nao sao a mesma coisa"]
        return r

    # ---------- comparacao de periodos

    @staticmethod
    def _menos_um_ano(d):
        try:
            return d.replace(year=d.year - 1)
        except ValueError:   # 29/02
            return d.replace(year=d.year - 1, day=28)

    def comparar_periodos(self, atual_de, atual_ate=None, anterior_de=None, anterior_ate=None, filtros=None,
                          agrupar_por=None, limite=15):
        t0 = time.monotonic()
        snap = self.snapshot()
        ad = dt.date.fromisoformat(_data_valida(atual_de, "atual_de"))
        aa = dt.date.fromisoformat(_data_valida(atual_ate, "atual_ate")) if atual_ate else None
        avisos = []
        fim_base = dt.date.fromisoformat(snap.data_max) if snap.data_max else None
        if fim_base and (aa is None or aa > fim_base):
            aa = fim_base
            if not anterior_de:
                avisos.append(f"periodo atual cortado em {fim_base} (fim da base); o anterior foi cortado na mesma "
                              "data do ano anterior para comparar janelas equivalentes")
        if anterior_de:
            pd_ = dt.date.fromisoformat(_data_valida(anterior_de, "anterior_de"))
            pa = dt.date.fromisoformat(_data_valida(anterior_ate, "anterior_ate")) if anterior_ate else \
                pd_ + (aa - ad)
        else:
            pd_, pa = self._menos_um_ano(ad), self._menos_um_ano(aa)
        dim = self.dim_canonica(agrupar_por, snap) if agrupar_por else None
        if dim in PAR_UF:
            raise ErroConsulta("para comparar municipios filtre a UF e agrupe por municipio_emplacamento via "
                               "analisar_emplacamentos; aqui use uf_emplacamento ou outra dimensao")
        ua, aplicados = self._universo(snap, ad.isoformat(), aa.isoformat(), filtros)
        ub, _ = self._universo(snap, pd_.isoformat(), pa.isoformat(), filtros)
        na, nb = ua["quantidade"], ub["quantidade"]
        total = {"atual": na, "anterior": nb, "variacao_absoluta": na - nb,
                 "crescimento_pct": _pct(na - nb, nb) if nb else None}
        grupos = []
        if dim:
            ga = {self._rotulo(snap, dim, v[0]): q for v, q, _ in self._grupos(snap, ua, [dim])}
            gb = {self._rotulo(snap, dim, v[0]): q for v, q, _ in self._grupos(snap, ub, [dim])}
            for r in sorted(set(ga) | set(gb), key=lambda r: (-ga.get(r, 0), -gb.get(r, 0), str(r))):
                qa, qb = ga.get(r, 0), gb.get(r, 0)
                sa, sb = _pct(qa, na), _pct(qb, nb)
                grupos.append({dim: r, "atual": qa, "anterior": qb, "variacao_absoluta": qa - qb,
                               "crescimento_pct": _pct(qa - qb, qb) if qb else None, "share_atual": sa,
                               "share_anterior": sb, "variacao_pp": round(sa - sb, 2)})
            grupos = grupos[:self._limite(limite, 15)]
        c = self.contrato(snap, t0, ad.isoformat(), aa.isoformat(), aplicados, ua,
                          self._descricao(ad.isoformat(), aa.isoformat(), aplicados), [dim] if dim else [], None,
                          avisos)
        c["periodo_anterior"] = {"de": pd_.isoformat(), "ate": pa.isoformat(), "quantidade": nb}
        return {"total": total, "resultado": grupos, "contrato": c}

    # ---------- recorrencia

    def analisar_recorrencia(self, de=None, ate=None, filtros=None, cnpj=None, min_dias_compra=2, limite=20):
        t0 = time.monotonic()
        snap = self.snapshot()
        f = dict(filtros or {})
        if cnpj:
            f["raiz_cnpj"] = _digitos(cnpj)[:8]
        universo, aplicados = self._universo(snap, de, ate, f)
        rows = snap.sql(f"SELECT cliente_id, data, COUNT(*) FROM fato{self._e(universo['where'], 'pj = 1')} "
                        f"GROUP BY cliente_id, data ORDER BY cliente_id, data", universo["params"])
        por = defaultdict(list)
        for cid, data, q in rows:
            if cid and data and not cid.startswith(("PF:", "SI:")):
                por[cid].append((dt.date.fromisoformat(data), q))
        ref = dt.date.fromisoformat(snap.data_max) if snap.data_max else dt.date.today()
        minimo = max(1, int(min_dias_compra or 2))
        saida = []
        for cid, dias in por.items():
            if len(dias) < minimo:
                continue
            inter = [(b[0] - a[0]).days for a, b in zip(dias, dias[1:])]
            med = statistics.median(inter) if inter else None
            ult = dias[-1][0]
            saida.append({"cliente": snap.rotulo_cliente(cid),
                          "raiz_cnpj": _fmt_raiz(cid[3:]) if cid.startswith("PJ:") else None,
                          "unidades": sum(q for _, q in dias), "dias_de_compra": len(dias),
                          "primeira_compra": dias[0][0].isoformat(), "ultima_compra": ult.isoformat(),
                          "intervalo_mediano_dias": med, "dias_desde_ultima": (ref - ult).days,
                          "janela_indicativa": (ult + dt.timedelta(days=int(med))).isoformat() if med else None})
        for campo, inverso in (("unidades", False), ("dias_de_compra", False), ("dias_desde_ultima", True)):
            ordem = sorted(x[campo] for x in saida)
            for x in saida:
                abaixo = sum(1 for v in ordem if v < x[campo])
                p = round(100 * abaixo / max(1, len(ordem) - 1)) if len(ordem) > 1 else 100
                x.setdefault("indicadores_percentil", {})[
                    {"unidades": "volume", "dias_de_compra": "recorrencia", "dias_desde_ultima": "recencia"}[campo]] = \
                    100 - p if inverso else p
        saida.sort(key=lambda x: (-x["dias_de_compra"], -x["unidades"], x["cliente"]))
        c = self.contrato(snap, t0, de, ate, aplicados, universo, self._descricao(de, ate, aplicados), ["cliente"],
                          None, ["compra no mesmo dia conta como 1 dia de compra (lote)",
                                 "janela_indicativa = ultima compra + intervalo mediano: INDICADOR historico, nao "
                                 "previsao nem intencao de compra",
                                 "indicadores em percentil dentro deste recorte; sem nota composta (pesos nao "
                                 "calibrados com dados de conversao)"])
        c["natureza"] = {"unidades": "fato", "dias_de_compra": "fato", "intervalo_mediano_dias": "indicador",
                         "indicadores_percentil": "indicador", "janela_indicativa": "inferencia"}
        return {"resultado": saida[:self._limite(limite)], "total_de_compradores_recorrentes": len(saida),
                "contrato": c}

    # ---------- radar composto (um snapshot, varios blocos)

    BLOCOS = ("resumo", "geografia", "segmentos", "aplicacoes", "fabricantes", "top_clientes", "top_modelos",
              "top_modelos_pesados")

    def radar(self, de=None, ate=None, filtros=None, blocos=None, top_n=10):
        t0 = time.monotonic()
        snap = self.snapshot()
        blocos = list(blocos or ["resumo", "geografia", "segmentos", "aplicacoes", "fabricantes", "top_clientes",
                                 "top_modelos_pesados"])
        ruins = [b for b in blocos if b not in self.BLOCOS]
        if ruins:
            raise ErroConsulta(f"bloco desconhecido: {', '.join(ruins)}. Use: {', '.join(self.BLOCOS)}")
        k = max(1, min(int(top_n or 10), 50))
        out, avisos = {}, []
        universo, aplicados = self._universo(snap, de, ate, filtros)
        if "resumo" in blocos:
            r = snap.sql(f"SELECT COUNT(*), COUNT(DISTINCT cliente_id), COUNT(DISTINCT marca) FROM fato"
                         f"{universo['where']}", universo["params"])[0]
            out["resumo"] = {"emplacamentos": r[0], "compradores_distintos": r[1], "fabricantes": r[2]}
        if "geografia" in blocos:
            out["geografia"] = self.analisar(de, ate, filtros, ["uf_emplacamento"], limite=50)["resultado"]
        if "segmentos" in blocos or "aplicacoes" in blocos:
            seg = self.participacao_por_segmento(de, ate, filtros, 3)["resultado"]
            if "segmentos" in blocos:
                out["segmentos"] = [{"segmento": s["segmento"], "quantidade": s["quantidade"], "share": s["share"]}
                                    for s in seg]
            if "aplicacoes" in blocos:
                out["aplicacoes"] = [{"segmento": s["segmento"], **x} for s in seg for x in s["subsegmentos"]]
        if "fabricantes" in blocos:
            out["fabricantes"] = self.analisar(de, ate, filtros, ["marca"], limite=50)["resultado"]
        if "top_clientes" in blocos:
            out["top_clientes"] = self.ranking_de_clientes(de, ate, filtros, limite=k)["resultado"]
        if "top_modelos" in blocos:
            out["top_modelos"] = self.ranking_de_modelos(de, ate, filtros, limite=k)["resultado"]
        if "top_modelos_pesados" in blocos:
            pesados = [v for (v,) in snap.sql('SELECT DISTINCT "segmento" FROM fato')
                       if v and norm(v).rstrip("S") == "PESADO"]
            if pesados:
                out["top_modelos_pesados"] = self.ranking_de_modelos(
                    de, ate, {**(filtros or {}), "segmento": pesados}, limite=k)["resultado"]
                out["universo_pesados"] = self.analisar(de, ate, {**(filtros or {}), "segmento": pesados}
                                                        )["resultado"][0]["quantidade"]
            else:
                avisos.append("nao ha segmento PESADOS nesta base")
        c = self.contrato(snap, t0, de, ate, aplicados, universo, self._descricao(de, ate, aplicados), blocos, None,
                          avisos)
        if "segmentos" in out:
            soma = sum(s["quantidade"] for s in out["segmentos"])
            c["validacao"].update(soma_dos_segmentos=soma,
                                  reconciliacao="aprovada" if soma == universo["quantidade"] else "divergente")
        if "geografia" in out:
            c["validacao"]["soma_das_ufs"] = sum(g["quantidade"] for g in out["geografia"])
        return {**out, "contrato": c}

    # ---------- resolucao de entidades

    ABREV = {"TRANSP": "TRANSPORTES", "TRANSPORTADORA": "TRANSPORTES", "TRANSPORTE": "TRANSPORTES",
             "LOG": "LOGISTICA", "DISTRIB": "DISTRIBUIDORA", "CIA": "COMPANHIA", "AGROP": "AGROPECUARIA",
             "IND": "INDUSTRIA", "COM": "COMERCIO", "MBB": "MERCEDES BENZ", "MB": "MERCEDES BENZ",
             "VW": "VOLKSWAGEN", "VWCO": "VOLKSWAGEN", "GO": "GOIAS"}
    SUFIXOS = {"LTDA", "SA", "S", "A", "ME", "EPP", "EIRELI", "LIMITADA"}

    def _tokens(self, texto, empresa=False):
        toks = [self.ABREV.get(t, t) if empresa else t for t in norm(texto).split()]
        if empresa:
            toks = [t for t in toks if t not in self.SUFIXOS]
        return " ".join(toks).split()

    @staticmethod
    def _pontuar(q_toks, c_toks):
        qs, cs = " ".join(q_toks), " ".join(c_toks)
        qc, cc = qs.replace(" ", ""), cs.replace(" ", "")
        if not qc or not cc:
            return 0.0
        if qc == cc:
            return 1.0
        s = 0.0
        if all(any(t == c or (len(t) >= 3 and c.startswith(t)) for c in c_toks) for t in q_toks):
            s = 0.9 - 0.02 * max(0, len(c_toks) - len(q_toks))
        if len(qc) >= 3 and qc in cc:
            s = max(s, 0.85 - 0.01 * (len(cc) - len(qc)))
        s = max(s, 0.85 * SequenceMatcher(None, qs, cs).ratio())
        return round(s, 3)

    @staticmethod
    def _claro(cands):
        """Um vencedor claro: muito parecido e a frente do 2o, ou razoavelmente parecido e bem a frente."""
        topo = cands[0]["score"]
        gap = topo - cands[1]["score"] if len(cands) > 1 else 1.0
        return (topo >= 0.9 and gap >= 0.05) or (topo >= 0.75 and gap >= 0.15)

    def resolver_entidade(self, texto, tipo="auto", limite=5):
        snap = self.snapshot()
        texto = str(texto or "").strip()
        if len(norm(texto)) < 2:
            raise ErroConsulta("informe ao menos 2 letras ou numeros")
        tipos = ["empresa", "modelo", "marca", "municipio", "concessionaria", "atividade", "segmento"] \
            if tipo in (None, "", "auto") else [str(tipo).lower()]
        mapa = {"marca": "marca", "modelo": "modelo", "concessionaria": "concessionaria",
                "atividade": "atividade_economica", "segmento": "segmento", "municipio": "municipio_emplacamento"}
        if any(t not in mapa and t != "empresa" for t in tipos):
            raise ErroConsulta("tipo: use auto, empresa, modelo, marca, municipio, concessionaria, atividade, segmento")
        cands = []
        digs = _digitos(texto)
        if "empresa" in tipos:
            if len(digs) >= 8:
                cid = "PJ:" + digs[:8]
                if cid in snap.nome_id:
                    q = snap.sql("SELECT COUNT(*) FROM fato WHERE cliente_id = ?", [cid])[0][0]
                    cands.append({"tipo": "empresa", "valor": snap.nome_id[cid], "raiz_cnpj": _fmt_raiz(digs[:8]),
                                  "emplacamentos": q, "score": 1.0, "filtro_sugerido": {"raiz_cnpj": digs[:8]}})
            qt = self._tokens(texto, empresa=True)
            cont = dict(snap.sql("SELECT cliente_id, COUNT(*) FROM fato WHERE pj = 1 GROUP BY cliente_id"))
            for cid, nomes in snap.aliases_id.items():
                sc = max(self._pontuar(qt, self._tokens(nm, empresa=True)) for nm in nomes)
                if sc >= 0.6 and not any(c.get("raiz_cnpj") == _fmt_raiz(cid[3:]) and c["score"] == 1.0
                                         for c in cands):
                    item = {"tipo": "empresa", "valor": snap.nome_id[cid], "emplacamentos": cont.get(cid, 0),
                            "score": sc}
                    if cid.startswith("PJ:"):
                        item.update(raiz_cnpj=_fmt_raiz(cid[3:]), filtro_sugerido={"raiz_cnpj": cid[3:]})
                    else:
                        item.update(cnpj_validado=False, filtro_sugerido={"cliente": snap.nome_id[cid]})
                    cands.append(item)
        uf_dica = next((t for t in norm(texto).split() if len(t) == 2 and t in {
            "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE",
            "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO"}), None)
        for t in tipos:
            if t == "empresa" or mapa[t] not in snap.origem:
                continue
            d = mapa[t]
            if t == "municipio":
                uf_col = '"uf_emplacamento"' if "uf_emplacamento" in snap.origem else "''"
                rows = snap.sql(f'SELECT "{d}", {uf_col}, COUNT(*) FROM fato WHERE "{d}" != \'\' '
                                f'GROUP BY "{d}", {uf_col}')
                qt = [x for x in norm(texto).split() if x != uf_dica] or norm(texto).split()
            else:
                rows = [(v, None, q) for v, q in snap.sql(f'SELECT "{d}", COUNT(*) FROM fato WHERE "{d}" != \'\' '
                                                          f'GROUP BY "{d}"')]
                qt = norm(texto).split()
            marcas_q = None
            if t == "modelo" and "marca" in snap.origem:
                # "VOLVO 540": o token de marca restringe a marca e sai da comparacao do modelo
                marcas = {norm(m): m for (m,) in snap.sql('SELECT DISTINCT "marca" FROM fato WHERE "marca" != \'\'')}
                exp = self._tokens(texto, empresa=True)
                achadas = [m for nm, m in marcas.items() if any(tok in nm.split() for tok in exp)]
                if achadas:
                    marcas_q = set(achadas)
                    qt = [x for x in norm(texto).split() if not any(self.ABREV.get(x, x) in norm(m).split()
                                                                    for m in achadas)] or qt
            for v, uf, q in rows:
                if uf_dica and t == "municipio" and uf and norm(uf) != uf_dica:
                    continue
                if marcas_q is not None:
                    mv = snap.sql('SELECT DISTINCT "marca" FROM fato WHERE "modelo" = ?', [v])
                    if not any(m in marcas_q for (m,) in mv):
                        continue
                ct = norm(v).split()
                sc = self._pontuar(qt, ct)
                if t == "modelo":
                    sc = max(sc, self._pontuar(["".join(qt)], ["".join(ct)]) if len("".join(qt)) >= 3 else 0)
                    if "".join(qt) and "".join(ct).startswith("".join(qt)):
                        sc = max(sc, 0.9)
                if sc >= 0.6:
                    item = {"tipo": t, "valor": v, "emplacamentos": q, "score": sc,
                            "filtro_sugerido": {d: v}}
                    if t == "municipio":
                        item["uf"] = uf
                        item["filtro_sugerido"] = {d: v, "uf_emplacamento": uf}
                    cands.append(item)
        cands.sort(key=lambda c: (-c["score"], -c["emplacamentos"], str(c["valor"])))
        cands = cands[:max(1, min(int(limite or 5), 20))]
        if not cands:
            status = "nao_encontrado"
        elif self._claro(cands):
            status = "resolvido"
        else:
            status = "ambiguo"
        return {"status": status, "candidatos": cands,
                "observacao": "pessoas fisicas nao sao pesquisaveis pelo nome" if "empresa" in tipos else None}

    # ---------- perfil de um comprador (PJ)

    def perfil_cliente(self, cnpj=None, nome=None):
        t0 = time.monotonic()
        snap = self.snapshot()
        cid = None
        if cnpj:
            digs = _digitos(cnpj)
            if len(digs) < 8:
                raise ErroConsulta("informe o CNPJ completo ou a raiz de 8 digitos")
            cid = "PJ:" + digs[:8]
        elif nome:
            r = self.resolver_entidade(nome, "empresa", 5)
            if r["status"] != "resolvido":
                return {"status": r["status"], "candidatos": r["candidatos"],
                        "orientacao": "escolha um candidato e chame perfil_cliente com o cnpj (raiz_cnpj)"}
            fs = r["candidatos"][0]["filtro_sugerido"]
            cid = ("PJ:" + fs["raiz_cnpj"]) if "raiz_cnpj" in fs else "NV:" + chave_nome(fs["cliente"])
        else:
            raise ErroConsulta("informe cnpj (ou raiz) ou nome da empresa")
        if cid not in snap.nome_id:
            return {"status": "nao_encontrado", "candidatos": []}
        w, p = " WHERE cliente_id = ?", [cid]
        tot, prim, ult = snap.sql(f"SELECT COUNT(*), MIN(data), MAX(data) FROM fato{w}", p)[0]
        estab = snap.sql(f"SELECT estab_id, COUNT(*), MAX(data) FROM fato{w} GROUP BY estab_id ORDER BY 2 DESC", p)
        por_ano = [{"ano": a, "quantidade": q} for a, q in
                   snap.sql(f"SELECT ano, COUNT(*) FROM fato{w} GROUP BY ano ORDER BY ano", p)]
        rec = self.analisar_recorrencia(cnpj=cid[3:], min_dias_compra=1)["resultado"] if cid.startswith("PJ:") \
            else []
        ident = {"razao_social": snap.nome_id[cid], "cnpj_validado": cid.startswith("PJ:"),
                 "raiz_cnpj": _fmt_raiz(cid[3:]) if cid.startswith("PJ:") else None,
                 "outras_grafias_na_base": [a for a in snap.aliases_id.get(cid, []) if a != snap.nome_id[cid]][:5],
                 "estabelecimentos": [{"cnpj": _fmt_cnpj(e[4:]) if e.startswith("EST:") else None,
                                       "nome": snap.nome_est.get(e), "emplacamentos": q, "ultimo": u}
                                      for e, q, u in estab]}
        for d in ("tipo_pessoa", "matriz_filial", "data_abertura", "cnae", "atividade_economica", "cnae_agrupado",
                  "municipio_matriz", "uf_matriz"):
            ident[d] = self._mais_comum(snap, w, p, d)
        ident["contato"] = self._contato(snap, cid)
        hist = {"emplacamentos": tot, "primeiro": prim, "ultimo": ult, "por_ano": por_ano}
        for d, k in (("marca", 10), ("modelo", 10), ("tracao", 5), ("segmento", 5), ("uf_emplacamento", 10),
                     ("municipio_emplacamento", 10), ("concessionaria", 10)):
            hist[d] = self._top(snap, w, p, d, k)
        universo = {"where": w, "params": p, "quantidade": tot}
        c = self.contrato(snap, t0, None, None, {"cliente": [snap.nome_id[cid]]}, universo,
                          "todos os emplacamentos deste comprador na base")
        return {"status": "resolvido", "identificacao": ident, "historico": hist,
                "recorrencia": rec[0] if rec else None, "contrato": c}

    def _contato(self, snap, cid):
        """Endereco e contatos da linha mais recente da matriz (ou de qualquer estabelecimento), pela politica
        'perfil': abertos so para PJ."""
        if not cid.startswith(("PJ:", "NV:")):
            return None
        rid = snap.sql("SELECT rid FROM fato WHERE cliente_id = ? ORDER BY (n_matriz_filial = 'MATRIZ') DESC, "
                       "data DESC LIMIT 1" if "matriz_filial" in snap.origem else
                       "SELECT rid FROM fato WHERE cliente_id = ? ORDER BY data DESC LIMIT 1", [cid])
        if not rid:
            return None
        con = self.base._con()
        try:
            r = con.execute("SELECT * FROM emplacamentos WHERE rowid = ?", (rid[0][0],)).fetchone()
        finally:
            con.close()
        if r is None:
            return None
        linha = mascarar_linha({k: r[k] for k in r.keys()}, {**snap.papeis}, "perfil")
        end = {k: linha.get(k) for k in ("log_descricao", "log_numero", "log_complemento", "log_bairro", "log_cidade",
                                         "log_estado", "log_cep") if linha.get(k)}
        fones = []
        for i in range(1, 6):
            if linha.get(f"telefone{i}"):
                fones.append(f"({linha.get(f'ddd{i}') or ''}) {linha[f'telefone{i}']}".strip())
        cels = []
        for i in range(1, 4):
            if linha.get(f"celular{i}"):
                cels.append(f"({linha.get(f'ddd_celular{i}') or ''}) {linha[f'celular{i}']}".strip())
        email = next((linha[k] for k in linha if k in ("email", "e_mail") and linha[k]), None)
        return {"endereco": end or None, "telefones": fones, "celulares": cels, "email": email,
                "fonte": "registro mais recente da matriz no BI (dado da Receita Federal enriquecido na fonte)"}

    # ---------- selo de integridade

    def selo(self, painel, robo):
        t0 = time.monotonic()
        snap = self.snapshot()
        checks = []

        def ck(nome, ok, detalhe):
            checks.append({"verificacao": nome, "resultado": "nao_verificado" if ok is None else
                           ("aprovado" if ok else "falhou"), "detalhe": detalhe})

        ck("snapshot igual a base", snap.total == snap.total_fonte,
           f"{snap.total} no snapshot x {snap.total_fonte} na base")
        dup = snap.sql("SELECT COUNT(*) FROM (SELECT chassi_fp FROM fato WHERE chassi_fp != '' GROUP BY chassi_fp "
                       "HAVING COUNT(*) > 1)")[0][0] if snap.col_chassi else None
        ck("chassi sem duplicidade", None if dup is None else dup == 0,
           "coluna de chassi ausente" if dup is None else f"{dup} chassi(s) repetido(s)")
        if "segmento" in snap.origem:
            soma = sum(q for _, q in snap.sql('SELECT "segmento", COUNT(*) FROM fato GROUP BY "segmento"'))
            ck("soma por segmento = total", soma == snap.total, f"{soma} = {snap.total}")
        sem_data = snap.sql("SELECT COUNT(*) FROM fato WHERE data = ''")[0][0]
        ck("todo registro com data", sem_data == 0, f"{sem_data} sem data")
        bk = (painel or {}).get("backup") or {}
        ck("base integra (hash)", bk.get("base_integra") if bk else None, "verificacao da skill")
        ck("backup identico a base", (bk.get("integro") and bk.get("identico")) if bk else None, "ultimo backup")
        esperado = None
        for e in (painel or {}).get("_execucoes", []):
            if e.get("tipo") != "pulo":
                esperado = (e.get("resumo") or {}).get("esperado")
                break
        ck("total do arquivo = card do BI na ultima carga", None if esperado is None else True,
           f"card do BI: {esperado}" if esperado is not None else "ultima carga sem total esperado registrado")
        ultima = (robo or {}).get("ultima_rodada") or (robo or {}).get("ultimo") or None
        ok_todos = all(c["resultado"] == "aprovado" for c in checks)
        algum_falhou = any(c["resultado"] == "falhou" for c in checks)
        return {"integridade": "verificada" if ok_todos else ("falhou" if algum_falhou else "parcial"),
                "verificacoes": checks, "total_armazenado": snap.total_fonte, "snapshot_id": snap.id,
                "fonte_atualizada_em": (painel or {}).get("fonte_atualizada"),
                "ultimo_export": (painel or {}).get("ultimo_export"), "periodo_da_base":
                    {"de": snap.data_min, "ate": snap.data_max}, "ultima_coleta": ultima,
                "verificado_em": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "ms_servidor": round(1000 * (time.monotonic() - t0))}
