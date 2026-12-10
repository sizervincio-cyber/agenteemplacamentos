"""python -m mcp_emplacamentos  ->  Streamable HTTP em 0.0.0.0:8000 (/mcp), atras do tunel.

Sem MCP_URL_PUBLICA (o endereco .ts.net so existe depois da 1a subida do Tailscale) o processo sobe EM ESPERA:
responde /saude e devolve 503 para todo o resto. Assim o deploy nao entra em laco de reinicio e nada fica exposto.
"""
import os
import sys

import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route

from mcp_emplacamentos.servidor import config_do_ambiente, criar_app


def app_de_espera():
    async def saude(_r):
        return PlainTextResponse("em espera: defina MCP_URL_PUBLICA")

    async def indisponivel(_r):
        return JSONResponse({"erro": "MCP ainda nao configurado"}, status_code=503)

    return Starlette(routes=[Route("/saude", saude),
                             Route("/{caminho:path}", indisponivel, methods=["GET", "POST", "PUT", "DELETE"])])


def main():
    if os.environ.get("MCP_URL_PUBLICA", "").strip():
        app = criar_app(config_do_ambiente())
    else:
        print('{"evento": "em_espera", "motivo": "MCP_URL_PUBLICA vazia"}', file=sys.stdout, flush=True)
        app = app_de_espera()
    # access_log: metodo, caminho e status de cada requisicao (sem corpo e sem cabecalho: token nao aparece)
    uvicorn.run(app, host="0.0.0.0", port=8000, proxy_headers=False, server_header=False, log_level="info",
                access_log=True)


if __name__ == "__main__":
    main()
