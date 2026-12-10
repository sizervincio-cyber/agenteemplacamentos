"""API e interface do portal. SOMENTE LEITURA sobre o banco da skill.

Regras que valem para todas as rotas:
- /api/* exige login (exceto /api/saude e /api/login). Nao existe modo sem login.
- Valor de dado pessoal nunca vai para log; placa e chassi saem mascarados.
- POST exige o cabecalho X-Portal (e Origin igual ao Host, quando presente): defesa contra CSRF.
"""
import base64
import csv
import datetime as dt
import io
import ipaddress
import json
import logging
import os
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from portal.dados import FILTROS_LINHA, FILTROS_MERCADO, Base, ErroConsulta
from portal.robo import Robo
from portal.seguranca import LimiteJanela, verificar_senha

ESTATICOS = Path(__file__).resolve().parent / "static"
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


@dataclass
class Config:
    dados: Path
    senha_hash: str
    segredo: str
    cookie_seguro: bool = False
    limite_export: int = 5000
    log_dir: Path = field(default_factory=lambda: Path("logs"))
    limite_requisicoes_min: int = 240
    limite_revelar_min: int = 30
    limite_export_min: int = 6
    tentativas_login: int = 5
    max_sessao_s: int = 8 * 3600
    diagnostico: Path | None = None     # pasta do robo do BI (status + fotos desfocadas), somente leitura


def config_do_ambiente(env=None):
    env = os.environ if env is None else env
    senha_hash = env.get("PORTAL_SENHA_HASH", "")
    if not senha_hash and env.get("PORTAL_SENHA_HASH_B64"):
        # Docker Compose interpreta '$' em .env; em base64 o hash viaja sem cifrao.
        try:
            senha_hash = base64.b64decode(env["PORTAL_SENHA_HASH_B64"], validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            raise RuntimeError("PORTAL_SENHA_HASH_B64 nao e base64 valido de um hash. "
                               "Gere com: python scripts/gerar_senha.py --base64") from None
    if not senha_hash:
        raise RuntimeError("Defina PORTAL_SENHA_HASH ou PORTAL_SENHA_HASH_B64 (gere com: python scripts/gerar_senha.py). "
                           "O portal nao sobe sem login.")
    if len(senha_hash.split("$")) != 4 or not senha_hash.startswith("pbkdf2$"):
        raise RuntimeError("PORTAL_SENHA_HASH nao e um hash valido. Gere com: python scripts/gerar_senha.py")
    segredo = env.get("PORTAL_SEGREDO", "")
    if not segredo:
        raise RuntimeError("Defina PORTAL_SEGREDO (string aleatoria longa, assina o cookie de sessao).")
    if len(segredo) < 32:
        raise RuntimeError("PORTAL_SEGREDO precisa ter pelo menos 32 caracteres.")
    return Config(
        dados=Path(env.get("PORTAL_DADOS", "dados")), senha_hash=senha_hash, segredo=segredo,
        cookie_seguro=env.get("PORTAL_COOKIE_SEGURO", "0") in ("1", "true", "sim"),
        limite_export=int(env.get("PORTAL_LIMITE_EXPORT", "5000")),
        log_dir=Path(env.get("PORTAL_LOG_DIR", "logs")),
        diagnostico=Path(env["PORTAL_DIAGNOSTICO"]) if env.get("PORTAL_DIAGNOSTICO") else None)


class SemQueryNoLog(logging.Filter):
    """O log de acesso do uvicorn grava a URL inteira. A busca (chassi, placa) viaja na query string,
    entao ela e cortada aqui: fica so o caminho, ex.: /api/novos?..."""

    def filter(self, record):
        a = record.args
        if isinstance(a, tuple) and len(a) >= 3 and isinstance(a[2], str) and "?" in a[2]:
            record.args = (*a[:2], a[2].split("?", 1)[0] + "?...", *a[3:])
        return True


def proteger_logs():
    log = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, SemQueryNoLog) for f in log.filters):
        log.addFilter(SemQueryNoLog())


def _celula_csv(valor):
    """Evita injecao de formula ao abrir o CSV no Excel."""
    v = "" if valor is None else str(valor)
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


class Auditoria:
    """JSONL com quem fez o que. NUNCA grava valor de dado pessoal nem a senha."""

    def __init__(self, pasta):
        self.arquivo = Path(pasta) / "auditoria.jsonl"
        self._trava = threading.Lock()

    def registrar(self, evento, ip, *, obrigatorio=False, **detalhe):
        """Grava o evento. Se nao conseguir: eventos de acesso (login) seguem e avisam no stderr; os que entregam
        dado pessoal (obrigatorio=True) sao recusados com 503, porque nao pode haver acesso sem registro."""
        linha = json.dumps({"quando": dt.datetime.now().isoformat(timespec="seconds"), "evento": evento,
                            "ip": ip, **detalhe}, ensure_ascii=False)
        try:
            with self._trava:
                self.arquivo.parent.mkdir(parents=True, exist_ok=True)
                novo = not self.arquivo.exists()
                with open(self.arquivo, "a", encoding="utf-8") as f:
                    f.write(linha + "\n")
                if novo:
                    try:
                        os.chmod(self.arquivo, 0o600)
                    except OSError:
                        pass
        except OSError as exc:
            sys.stderr.write(f"AUDITORIA INDISPONIVEL ({type(exc).__name__}) ao registrar '{evento}'. "
                             f"Confira o dono e a permissao de {self.arquivo.parent}.\n")
            if obrigatorio:
                raise HTTPException(status_code=503, detail="auditoria indisponivel; operacao recusada") from exc


class LoginIn(BaseModel):
    senha: str = Field(min_length=1, max_length=200)


def _ip(request):
    """IP do visitante, usado nos limites e na auditoria.

    Atras do tunel (Tailscale Funnel na rede privada do projeto) a conexao chega de um IP privado e o
    tunel ACRESCENTA o IP real ao fim do X-Forwarded-For. So nesse caso o cabecalho vale, e so o ultimo
    item: o resto pode ter sido inventado pelo visitante. Conexao de IP publico nunca escolhe o proprio IP."""
    par = request.client.host if request.client else "?"
    xff = request.headers.get("x-forwarded-for")
    if xff:
        try:
            if ipaddress.ip_address(par).is_private:
                return str(ipaddress.ip_address(xff.split(",")[-1].strip()))
        except ValueError:
            pass
    return par


def _filtros(request, permitidos, ignorar=()):
    """Pega da query string so os filtros conhecidos. Qualquer outro parametro e erro (422)."""
    f = {}
    for k, v in request.query_params.items():
        if k in ignorar:
            continue
        if k not in permitidos:
            raise ErroConsulta(f"parametro nao suportado: {k}")
        f[k] = v
    return f


def criar_app(config):
    proteger_logs()
    base = Base(config.dados)
    robo = Robo(config.diagnostico)
    audit = Auditoria(config.log_dir)
    lim_global = LimiteJanela(config.limite_requisicoes_min, 60)
    lim_login = LimiteJanela(config.tentativas_login, 900)
    lim_revelar = LimiteJanela(config.limite_revelar_min, 60)
    lim_export = LimiteJanela(config.limite_export_min, 60)

    app = FastAPI(title="Agente de Emplacamentos", docs_url=None, redoc_url=None, openapi_url=None)

    def exigir_login(request: Request):
        if not request.session.get("ok"):
            raise HTTPException(status_code=401, detail="nao autenticado")

    @app.exception_handler(ErroConsulta)
    async def _erro_consulta(_request, exc):
        return JSONResponse({"erro": str(exc)}, status_code=422)

    # ---- middlewares (o ultimo adicionado e o mais externo)

    @app.middleware("http")
    async def protecoes(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            if not lim_global.tentar(_ip(request)):
                return JSONResponse({"erro": "muitas requisicoes"}, status_code=429)
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                origem = request.headers.get("origin")
                if request.headers.get("x-portal") != "1" or (
                        origem and urlparse(origem).netloc != request.headers.get("host", "")):
                    return JSONResponse({"erro": "requisicao recusada"}, status_code=403)
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Content-Security-Policy"] = CSP
        if request.url.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        if config.cookie_seguro:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return resp

    app.add_middleware(SessionMiddleware, secret_key=config.segredo, session_cookie="portal_sessao",
                       max_age=config.max_sessao_s, same_site="strict", https_only=config.cookie_seguro)

    # ---- acesso

    @app.get("/api/saude")
    def saude():
        return {"ok": True}

    @app.post("/api/login")
    def login(dados: LoginIn, request: Request):
        ip = _ip(request)
        if lim_login.bloqueado(ip):
            audit.registrar("login_bloqueado", ip)
            raise HTTPException(status_code=429, detail="tentativas demais; aguarde alguns minutos")
        if not verificar_senha(dados.senha, config.senha_hash):
            lim_login.registrar(ip)
            audit.registrar("login_falha", ip)
            raise HTTPException(status_code=401, detail="senha incorreta")
        lim_login.limpar(ip)
        request.session.clear()
        request.session["ok"] = True
        audit.registrar("login_ok", ip)
        return {"ok": True}

    @app.post("/api/logout")
    def logout(request: Request):
        request.session.clear()
        return {"ok": True}

    @app.get("/api/eu", dependencies=[Depends(exigir_login)])
    def eu():
        return {"autenticado": True}

    # ---- leitura

    @app.get("/api/painel", dependencies=[Depends(exigir_login)])
    def painel():
        return base.painel()

    @app.get("/api/filtros", dependencies=[Depends(exigir_login)])
    def filtros():
        return base.valores_filtros()

    @app.get("/api/novos", dependencies=[Depends(exigir_login)])
    def novos(request: Request, pagina: int = Query(1, ge=1), por: int = Query(25, ge=1, le=200)):
        return base.novos(_filtros(request, FILTROS_LINHA, ("pagina", "por")), pagina, por)

    @app.get("/api/mercado", dependencies=[Depends(exigir_login)])
    def mercado(request: Request, dimensao: str = "marca", topo: int = Query(15, ge=1, le=50)):
        f = _filtros(request, FILTROS_MERCADO | {"comp_de", "comp_ate"}, ("dimensao", "topo"))
        comparar = {"de": f.pop("comp_de", None), "ate": f.pop("comp_ate", None)}
        return base.mercado(dimensao, f, comparar if any(comparar.values()) else None, topo)

    @app.get("/api/serie", dependencies=[Depends(exigir_login)])
    def serie(request: Request, dimensao: str = "marca", topo: int = Query(8, ge=1, le=20)):
        return base.serie_mensal(dimensao, topo, _filtros(request, FILTROS_MERCADO, ("dimensao", "topo")))

    @app.get("/api/alteracoes", dependencies=[Depends(exigir_login)])
    def alteracoes(pagina: int = Query(1, ge=1), por: int = Query(25, ge=1, le=200)):
        return base.alteracoes(pagina, por)

    @app.get("/api/coletor", dependencies=[Depends(exigir_login)])
    def coletor():
        return base.coletor()

    @app.get("/api/robo", dependencies=[Depends(exigir_login)])
    def robo_estado():
        return robo.estado()

    @app.get("/api/robo/foto/{nome}", dependencies=[Depends(exigir_login)])
    def robo_foto(nome: str):
        p = robo.foto(nome)
        if p is None:
            raise HTTPException(status_code=404, detail="foto nao encontrada")
        return FileResponse(p, media_type="image/png", headers={"Cache-Control": "no-store"})

    @app.get("/api/execucoes", dependencies=[Depends(exigir_login)])
    def execucoes(limite: int = Query(50, ge=1, le=500)):
        return base.execucoes(limite)

    # ---- acoes sensiveis (sempre auditadas)

    @app.post("/api/revelar/{id_linha}", dependencies=[Depends(exigir_login)])
    def revelar(id_linha: int, request: Request):
        ip = _ip(request)
        if not lim_revelar.tentar(ip):
            raise HTTPException(status_code=429, detail="limite de revelacoes por minuto")
        linha = base.revelar(id_linha)
        if linha is None:
            raise HTTPException(status_code=404, detail="registro nao encontrado")
        audit.registrar("revelar", ip, obrigatorio=True, id_linha=id_linha)  # sem registro, nada e entregue
        return linha

    @app.get("/api/exportar.csv", dependencies=[Depends(exigir_login)])
    def exportar(request: Request):
        ip = _ip(request)
        if not lim_export.tentar(ip):
            raise HTTPException(status_code=429, detail="limite de exportacoes por minuto")
        f = _filtros(request, FILTROS_LINHA)
        cols, linhas, info = base.exportar(f, config.limite_export, com_info=True)
        audit.registrar("exportar", ip, obrigatorio=True, linhas=len(linhas), busca=bool(f.get("q")),
                        truncado=info["truncado"], filtros={k: v for k, v in f.items() if k != "q"})
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow([_celula_csv(c["original"]) for c in cols])
        for l in linhas:
            w.writerow([_celula_csv(v) for v in l])
        nome = "emplacamentos_mascarado"
        if info["truncado"]:  # o corte aparece no nome do arquivo, para quem abre no Excel
            nome += f'_PARCIAL_{info["exportadas"]}_de_{info["total"]}'
        return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{nome}.csv"',
                                 "X-Total-Registros": str(info["total"]),
                                 "X-Exportadas": str(info["exportadas"]),
                                 "X-Truncado": "1" if info["truncado"] else "0"})

    # ---- interface

    if ESTATICOS.is_dir():
        app.mount("/static", StaticFiles(directory=ESTATICOS), name="static")

        @app.get("/", include_in_schema=False)
        def index():
            return FileResponse(ESTATICOS / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def app_do_ambiente():
    """Para: uvicorn portal.app:app_do_ambiente --factory"""
    return criar_app(config_do_ambiente())
