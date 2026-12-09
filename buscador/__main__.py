"""python -m buscador diagnostico   -> loga uma vez, mapeia as telas e imprime a estrutura (sem dado pessoal)."""
import json
import os
import sys

from buscador.credenciais import ARQUIVO_PADRAO, ErroCredenciais, carregar_credenciais


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] != ["diagnostico"]:
        print("uso: python -m buscador diagnostico", file=sys.stderr)
        return 2
    try:
        cred = carregar_credenciais(os.environ.get("BI_CREDENCIAIS", ARQUIVO_PADRAO))
    except ErroCredenciais as e:
        print(f"BUSCADOR sem credenciais: {e}", flush=True)
        return 0                      # sem credencial nao e falha de servico; o relato esta no log
    from buscador.diagnostico import diagnosticar
    args = ["--no-sandbox", "--disable-dev-shm-usage"] if os.environ.get("BUSCADOR_SEM_SANDBOX", "1") == "1" else []
    r = diagnosticar(cred, os.environ.get("BUSCADOR_SAIDA", "/diagnostico"), args_navegador=args)
    for etapa in r["etapas"]:
        print("ETAPA " + json.dumps(etapa, ensure_ascii=False, separators=(",", ":")), flush=True)
    print("HOSTS " + json.dumps(r["hosts"], separators=(",", ":")), flush=True)
    print(f"RESULTADO login={r['login']} captcha={r['captcha']} erro={r['erro']}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
