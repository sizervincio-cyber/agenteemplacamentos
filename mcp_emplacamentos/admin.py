"""Administracao das conexoes OAuth (uso do dono, dentro do conteiner; NUNCA exposto pelo MCP).

    docker exec agenteemplacamentos-mcp python -m mcp_emplacamentos.admin conexoes
    docker exec agenteemplacamentos-mcp python -m mcp_emplacamentos.admin revogar <client_id>

Cada conta do ChatGPT/Claude que conecta com a senha unica vira um cliente OAuth proprio. Revogar um cliente apaga
so os tokens dele; as outras conexoes continuam. A senha unica nao identifica a pessoa: o que distingue conexoes e o
client_id (e o nome/callback que o aplicativo declarou no registro).
"""
import json
import sqlite3
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

ARQUIVO_PADRAO = Path("/estado/oauth.db")


def _con(arquivo):
    return sqlite3.connect(Path(arquivo), timeout=10)


def conexoes(arquivo=ARQUIVO_PADRAO):
    """Lista clientes com quantidade de credenciais vivas. Sem token, sem hash, sem segredo."""
    agora = time.time()
    with _con(arquivo) as c:
        clientes = c.execute("SELECT id, dados FROM clientes ORDER BY id").fetchall()
        vivos = {}
        for (dados,) in c.execute("SELECT dados FROM credenciais WHERE tipo IN ('acesso','renovacao') "
                                  "AND (expira IS NULL OR expira >= ?)", (agora,)):
            cid = json.loads(dados).get("client_id")
            vivos[cid] = vivos.get(cid, 0) + 1
    out = []
    for cid, dados in clientes:
        d = json.loads(dados)
        uris = d.get("redirect_uris") or []
        out.append({"cliente": cid, "nome": d.get("client_name"), "registrado_em": d.get("client_id_issued_at"),
                    "callback": urlsplit(str(uris[0])).hostname if uris else None,
                    "tokens_ativos": vivos.get(cid, 0)})
    return out


def revogar(arquivo, cliente_id):
    """Apaga os tokens e codigos do cliente indicado. Devolve quantos foram apagados."""
    with _con(arquivo) as c:
        alvo = [h for h, dados in c.execute("SELECT hash, dados FROM credenciais")
                if json.loads(dados).get("client_id") == cliente_id]
        c.executemany("DELETE FROM credenciais WHERE hash = ?", [(h,) for h in alvo])
    return len(alvo)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["conexoes"]:
        print(json.dumps(conexoes(), ensure_ascii=False, indent=2))
    elif argv[:1] == ["revogar"] and len(argv) == 2:
        print(json.dumps({"revogadas": revogar(ARQUIVO_PADRAO, argv[1])}))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
