"""Servico do coletor: roda um ciclo a cada COLETOR_INTERVALO segundos. `--saude` serve de healthcheck."""
import datetime as dt
import os
import signal
import sys
import time
from pathlib import Path

from coletor.ingestao import ESTABILIDADE_PADRAO_S, INTERVALO_PADRAO_S, ciclo, saude


def _config():
    return (Path(os.environ.get("COLETOR_DADOS", "/dados")),
            Path(os.environ.get("COLETOR_ENTRADA", "/entrada")),
            int(os.environ.get("COLETOR_INTERVALO", INTERVALO_PADRAO_S)),
            int(os.environ.get("COLETOR_ESTABILIDADE", ESTABILIDADE_PADRAO_S)))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    dados, entrada, intervalo, estab = _config()
    if "--saude" in argv:
        return 0 if saude(dados, intervalo) else 1
    parar = []
    for sinal in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sinal, lambda *_: parar.append(1))
    print(f"coletor: observando {entrada} a cada {intervalo}s", flush=True)
    while not parar:
        try:
            r = ciclo(dados, entrada, estabilidade_s=estab, intervalo_s=intervalo)
            if r["processados"] or r["erros"]:
                print(f"{dt.datetime.now():%F %T} coletor: {r}", flush=True)
        except Exception as e:  # o laco nunca morre por um ciclo ruim
            print(f"{dt.datetime.now():%F %T} coletor: ciclo falhou: {type(e).__name__}", file=sys.stderr, flush=True)
        for _ in range(intervalo):
            if parar:
                break
            time.sleep(1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
