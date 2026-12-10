"""OAuth 2.1 do MCP (Authorization Code + PKCE, registro dinamico de cliente), guardado em SQLite.

- Quem autoriza e o dono: a tela /entrar pede a MESMA senha do portal (hash pbkdf2, nunca a senha).
- Tokens e codigos sao guardados so como hash SHA-256: um vazamento do arquivo nao entrega acesso.
- Codigo vale 5 min e uma vez; token de acesso 1 h; token de renovacao 30 dias (renovar troca o par).
"""
import hashlib
import json
import secrets
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlsplit

from mcp.server.auth.provider import (AccessToken, AuthorizationCode, AuthorizationParams, RefreshToken,
                                      RegistrationError, TokenError, construct_redirect_uri)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

ESCOPO = "emplacamentos:ler"
VIDA_CODIGO = 300
VIDA_ACESSO = 3600
VIDA_RENOVACAO = 30 * 24 * 3600
VIDA_PEDIDO = 600
VIDA_REENVIO = 120   # reenvio do formulario (toque duplo, voltar) devolve o mesmo callback por 2 min

# Callbacks aceitos no registro dinamico (licao do MCP do Torre Tecar: sem lista, qualquer site registra um cliente
# e manda o dono a tela de senha). Item terminado em "/" aceita caminhos abaixo; ":*" aceita qualquer porta
# (loopback de apps locais, RFC 8252). Outros clientes (ex.: Muse) entram por MCP_REDIRECTS sem mexer no codigo.
REDIRECTS_PADRAO = (
    "https://chatgpt.com/connector_platform_oauth_redirect",
    "https://chatgpt.com/connector/oauth/",
    "https://claude.ai/api/mcp/auth_callback",
    "https://claude.com/api/mcp/auth_callback",
    "http://localhost:*",
    "http://127.0.0.1:*",
)


def redirect_permitido(uri, lista):
    """True se o redirect_uri bate com um item da lista, sem truques de userinfo, fragmento ou '..'."""
    try:
        u = urlsplit(uri or "")
        _ = u.port   # porta invalida levanta ValueError
    except ValueError:
        return False
    if u.scheme not in ("https", "http") or not u.hostname or u.username or u.password or u.fragment:
        return False
    if ".." in u.path or "\\" in uri:
        return False
    for item in lista:
        if item.endswith(":*"):
            esq = urlsplit(item[:-2])
            if u.scheme == esq.scheme and u.hostname == esq.hostname and u.port:
                return True
        elif item.endswith("/"):
            esq = urlsplit(item)
            if (u.scheme, u.hostname, u.port) == (esq.scheme, esq.hostname, esq.port) and \
                    u.path.startswith(esq.path) and len(u.path) > len(esq.path):
                return True
        elif uri == item:
            return True
    return False


def _h(valor):
    return hashlib.sha256(valor.encode("utf-8")).hexdigest()


class Armazem:
    """SQLite pequeno com tres tabelas: clientes, pedidos de login e credenciais (codigo/acesso/renovacao)."""

    def __init__(self, arquivo):
        self.arquivo = Path(arquivo)
        self.arquivo.parent.mkdir(parents=True, exist_ok=True)
        with self._con() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS clientes (id TEXT PRIMARY KEY, dados TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS pedidos (id TEXT PRIMARY KEY, cliente TEXT, dados TEXT, expira REAL);
                CREATE TABLE IF NOT EXISTS credenciais (hash TEXT PRIMARY KEY, tipo TEXT, dados TEXT, expira REAL);
            """)

    def _con(self):
        c = sqlite3.connect(self.arquivo, timeout=10)
        c.execute("PRAGMA journal_mode=WAL")
        return c

    def por(self, tabela, chave, valor, dados, expira=None):
        with self._con() as c:
            if tabela == "clientes":
                c.execute("INSERT OR REPLACE INTO clientes VALUES (?, ?)", (chave, dados))
            elif tabela == "pedidos":
                c.execute("INSERT OR REPLACE INTO pedidos VALUES (?, ?, ?, ?)", (chave, valor, dados, expira))
            else:
                c.execute("INSERT OR REPLACE INTO credenciais VALUES (?, ?, ?, ?)", (chave, valor, dados, expira))

    def pegar(self, sql, args):
        with self._con() as c:
            return c.execute(sql, args).fetchone()

    def apagar(self, sql, args):
        with self._con() as c:
            c.execute(sql, args)

    def podar(self):
        agora = time.time()
        with self._con() as c:
            c.execute("DELETE FROM pedidos WHERE expira < ?", (agora,))
            c.execute("DELETE FROM credenciais WHERE expira IS NOT NULL AND expira < ?", (agora,))


class Provedor:
    """Implementa o OAuthAuthorizationServerProvider do SDK oficial do MCP."""

    def __init__(self, arquivo, url_publica, recurso=None, redirects=REDIRECTS_PADRAO):
        self.db = Armazem(arquivo)
        self.redirects = tuple(redirects)
        self.url_publica = url_publica.rstrip("/")
        self.recurso = recurso or self.url_publica + "/mcp"   # token sempre amarrado a este MCP

    # ---------------------------------------------------------------- clientes

    async def get_client(self, client_id):
        r = self.db.pegar("SELECT dados FROM clientes WHERE id = ?", (client_id,))
        return OAuthClientInformationFull.model_validate_json(r[0]) if r else None

    async def register_client(self, client_info):
        recusados = [str(u) for u in (client_info.redirect_uris or []) if not redirect_permitido(str(u), self.redirects)]
        if recusados or not client_info.redirect_uris:
            # o callback recusado vai para o log (nao e segredo) para liberar um cliente novo via MCP_REDIRECTS
            print(json.dumps({"evento": "registro_recusado", "redirect_uris": recusados[:5]}), flush=True)
            raise RegistrationError(error="invalid_redirect_uri",
                                    error_description="redirect_uri fora da lista de aplicativos permitidos")
        self.db.por("clientes", client_info.client_id, None, client_info.model_dump_json())

    # -------------------------------------------------------------- autorizacao

    async def authorize(self, client, params: AuthorizationParams):
        self.db.podar()
        pedido = secrets.token_urlsafe(24)
        self.db.por("pedidos", pedido, client.client_id, params.model_dump_json(), time.time() + VIDA_PEDIDO)
        return f"{self.url_publica}/entrar?pedido={pedido}"

    def pedido(self, pedido_id):
        """(cliente_id, AuthorizationParams) de um pedido vivo, ou None."""
        if not pedido_id or ":" in pedido_id:      # ids sao token_urlsafe; "ok:" e reservado aos aprovados
            return None
        r = self.db.pegar("SELECT cliente, dados, expira FROM pedidos WHERE id = ?", (pedido_id,))
        if not r or r[2] < time.time():
            return None
        return r[0], AuthorizationParams.model_validate_json(r[1])

    def aprovado(self, pedido_id):
        """URL de volta de um pedido aprovado ha menos de VIDA_REENVIO segundos, ou None."""
        if not pedido_id or ":" in pedido_id:
            return None
        r = self.db.pegar("SELECT dados, expira FROM pedidos WHERE id = ?", ("ok:" + pedido_id,))
        return r[0] if r and r[1] >= time.time() else None

    def origem_do_callback(self, pedido_id):
        """Origem (esquema://host[:porta]) do callback do pedido, para a CSP form-action da tela."""
        achado = self.pedido(pedido_id)
        if not achado:
            return None
        partes = urlsplit(str(achado[1].redirect_uri))
        return f"{partes.scheme}://{partes.netloc}" if partes.scheme in ("http", "https") and partes.netloc else None

    def aprovar(self, pedido_id):
        """Senha conferida: troca o pedido (uso unico) por um codigo e devolve a URL de volta ao cliente."""
        achado = self.pedido(pedido_id)
        if not achado:
            return None
        cliente_id, params = achado
        self.db.apagar("DELETE FROM pedidos WHERE id = ?", (pedido_id,))
        codigo = secrets.token_urlsafe(32)
        ac = AuthorizationCode(code=codigo, scopes=params.scopes or [ESCOPO], expires_at=time.time() + VIDA_CODIGO,
                               client_id=cliente_id, code_challenge=params.code_challenge,
                               redirect_uri=params.redirect_uri,
                               redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
                               resource=params.resource or self.recurso, subject="dono")
        self.db.por("credenciais", _h(codigo), "codigo", ac.model_dump_json(), ac.expires_at)
        destino = construct_redirect_uri(str(params.redirect_uri), code=codigo, state=params.state)
        self.db.por("pedidos", "ok:" + pedido_id, cliente_id, destino, time.time() + VIDA_REENVIO)
        return destino

    async def load_authorization_code(self, client, authorization_code):
        r = self.db.pegar("SELECT dados, expira FROM credenciais WHERE hash = ? AND tipo = 'codigo'",
                          (_h(authorization_code),))
        if not r or r[1] < time.time():
            return None
        ac = AuthorizationCode.model_validate_json(r[0])
        return ac if ac.client_id == client.client_id else None

    async def exchange_authorization_code(self, client, authorization_code):
        self.db.apagar("DELETE FROM credenciais WHERE hash = ?", (_h(authorization_code.code),))  # uso unico
        return self._emitir(client.client_id, authorization_code.scopes, authorization_code.resource)

    # ------------------------------------------------------------------ tokens

    def _emitir(self, cliente_id, escopos, recurso):
        agora = int(time.time())
        acesso, renovacao = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        at = AccessToken(token=acesso, client_id=cliente_id, scopes=escopos, expires_at=agora + VIDA_ACESSO,
                         resource=recurso, subject="dono")
        rt = RefreshToken(token=renovacao, client_id=cliente_id, scopes=escopos,
                          expires_at=agora + VIDA_RENOVACAO, resource=recurso, subject="dono")
        self.db.por("credenciais", _h(acesso), "acesso", at.model_dump_json(exclude={"token"}), at.expires_at)
        self.db.por("credenciais", _h(renovacao), "renovacao", rt.model_dump_json(exclude={"token"}), rt.expires_at)
        return OAuthToken(access_token=acesso, token_type="Bearer", expires_in=VIDA_ACESSO,
                          scope=" ".join(escopos), refresh_token=renovacao)

    def _carregar(self, token, tipo, modelo):
        r = self.db.pegar("SELECT dados, expira FROM credenciais WHERE hash = ? AND tipo = ?", (_h(token), tipo))
        if not r or (r[1] is not None and r[1] < time.time()):
            return None
        return modelo.model_validate({**json.loads(r[0]), "token": token})

    async def load_refresh_token(self, client, refresh_token):
        rt = self._carregar(refresh_token, "renovacao", RefreshToken)
        return rt if rt and rt.client_id == client.client_id else None

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        if not set(scopes or []) <= set(refresh_token.scopes):
            raise TokenError(error="invalid_scope", error_description="escopo maior que o concedido")
        self.db.apagar("DELETE FROM credenciais WHERE hash = ?", (_h(refresh_token.token),))  # rotacao
        return self._emitir(client.client_id, scopes or refresh_token.scopes, refresh_token.resource)

    async def load_access_token(self, token):
        return self._carregar(token, "acesso", AccessToken)

    async def revoke_token(self, token):
        self.db.apagar("DELETE FROM credenciais WHERE hash = ?", (_h(token.token),))

    async def exchange_identity_assertion(self, client, params):
        raise TokenError(error="unsupported_grant_type", error_description="nao suportado")
