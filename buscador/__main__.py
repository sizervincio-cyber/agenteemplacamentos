"""python -m buscador diagnostico   -> loga uma vez, mapeia as telas e imprime a estrutura (sem dado pessoal).
python -m buscador exportar      -> uma exportacao agora: xlsx + .json em BUSCADOR_DESTINO (a pasta do coletor).
python -m buscador agendar       -> fica de pe e exporta 1x por dia a partir de BUSCADOR_HORARIO (Brasilia)."""
import json
import os
import sys
from pathlib import Path

from buscador.credenciais import ARQUIVO_PADRAO, ErroCredenciais, carregar_credenciais

USO = "uso: python -m buscador diagnostico|exportar|agendar"


def _args_navegador():
    return ["--no-sandbox", "--disable-dev-shm-usage"] if os.environ.get("BUSCADOR_SEM_SANDBOX", "1") == "1" else []


def _saida():
    return os.environ.get("BUSCADOR_SAIDA", "/diagnostico")


def _imprimir_etapas(r):
    for etapa in r.get("etapas", []):
        print("ETAPA " + json.dumps(etapa, ensure_ascii=False, separators=(",", ":")), flush=True)
    print("HOSTS " + json.dumps(r.get("hosts", []), separators=(",", ":")), flush=True)


def _exportar_agora():
    cred = carregar_credenciais(os.environ.get("BI_CREDENCIAIS", ARQUIVO_PADRAO))   # relida a cada rodada
    from buscador.exportar import exportar
    return exportar(cred, os.environ.get("BUSCADOR_DESTINO", "/entrada"), _saida(), args_navegador=_args_navegador())


def _relatar(r):
    if not r.get("ok"):
        _imprimir_etapas(r)               # so na falha: o mapa das telas ajuda a ver onde parou
    tent = " | ".join(f"{t['n']}:{'ok' if t['ok'] else t.get('categoria')}" + ("" if t["ok"] else f" ({t.get('motivo')})")
                      for t in r.get("tentativas", []))
    # sempre: no sucesso mostra qual metodo de clique funcionou no Power BI real; na falha, por que nao funcionou
    print("CLIQUES " + json.dumps(r.get("cliques", []), ensure_ascii=False, separators=(",", ":")), flush=True)
    print(f"EXPORTACAO ok={r.get('ok')} categoria={r.get('categoria')} motivo={r.get('motivo')} "
          f"esperado={r.get('esperado')} fonte_atualizada={r.get('fonte_atualizada')} arquivo={r.get('arquivo')} "
          f"tentativas={tent}", flush=True)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv else ""
    if cmd not in ("diagnostico", "exportar", "agendar"):
        print(USO, file=sys.stderr)
        return 2
    if cmd == "agendar":
        from buscador.agenda import laco
        horario = os.environ.get("BUSCADOR_HORARIO", "06:30")
        primeira = os.environ.get("BUSCADOR_AO_INICIAR", "0") == "1"
        print(f"BUSCADOR agenda: 1 exportacao por dia a partir de {horario} (Brasilia); ao iniciar={primeira}", flush=True)

        def rodar():
            try:
                return _exportar_agora()
            except ErroCredenciais as e:
                return {"ok": False, "categoria": "credenciais", "motivo": str(e)}

        laco(Path(_saida()) / "agenda.json", horario, primeira, rodar,
             intervalo_s=int(os.environ.get("BUSCADOR_INTERVALO", "60")), ao_terminar=_relatar,
             forcar=os.environ.get("BUSCADOR_FORCAR") or None)
        return 0
    try:
        cred = carregar_credenciais(os.environ.get("BI_CREDENCIAIS", ARQUIVO_PADRAO))
    except ErroCredenciais as e:
        print(f"BUSCADOR sem credenciais: {e}", flush=True)
        return 0                      # sem credencial nao e falha de servico; o relato esta no log
    if cmd == "exportar":
        r = _exportar_agora()
        _relatar(r)
        return 0 if r.get("ok") else 1
    from buscador.diagnostico import diagnosticar
    r = diagnosticar(cred, _saida(), args_navegador=_args_navegador())
    _imprimir_etapas(r)
    print(f"RESULTADO login={r['login']} captcha={r['captcha']} erro={r['erro']}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
