"""Quando o robo roda: uma exportacao com sucesso por dia, a partir do horario (Brasilia), com no maximo
2 rodadas por dia e 1 hora de espaco entre elas. Estado em JSON simples, sem dado pessoal."""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

FUSO = timezone(timedelta(hours=-3))        # Brasilia (sem horario de verao desde 2019)
MAX_RODADAS_DIA = 2
ESPACO_S = 3600


def _local(agora):
    return agora.astimezone(FUSO)


def _hoje(agora):
    return _local(agora).date().isoformat()


def decidir(estado, agora, horario="06:30", primeira=False, max_rodadas=MAX_RODADAS_DIA, espaco_s=ESPACO_S):
    local = _local(agora)
    hoje = estado if estado.get("dia") == local.date().isoformat() else {}
    if hoje.get("sucesso") or hoje.get("rodadas", 0) >= max_rodadas:
        return False
    ultima = hoje.get("ultima_rodada")
    if ultima and (agora - datetime.fromisoformat(ultima)).total_seconds() < espaco_s:
        return False
    h, m = (int(x) for x in horario.split(":"))
    if (local.hour, local.minute) >= (h, m):
        return True
    return bool(primeira) and not hoje.get("rodadas")


def registrar(estado, agora, resultado, forcado=None):
    hoje = estado if estado.get("dia") == _hoje(agora) else {}
    return {"forcado": forcado or estado.get("forcado"), "dia": _hoje(agora), "rodadas": hoje.get("rodadas", 0) + 1, "sucesso": bool(resultado.get("ok")) or bool(hoje.get("sucesso")),
            "ultima_rodada": agora.isoformat(), "ultimo": {**resultado, "quando": agora.isoformat()}}


def carregar_estado(caminho):
    try:
        e = json.loads(Path(caminho).read_text(encoding="utf-8"))
        return e if isinstance(e, dict) else {}
    except (OSError, ValueError):
        return {}


def salvar_estado(caminho, estado):
    p = Path(caminho)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(estado, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


_RESUMO = ("ok", "categoria", "motivo", "esperado", "fonte_atualizada", "periodo", "arquivo", "tentativas", "login", "captcha")


def ciclo(caminho_estado, agora, horario, primeira, rodar, forcar=None):
    """Se for hora, roda UMA exportacao, grava o estado (resumo sem etapas) e devolve o resultado; senao None.
    `forcar`: codigo de rodada manual; roda uma unica vez por codigo, mesmo acima do limite do dia."""
    estado = carregar_estado(caminho_estado)
    forcada = bool(forcar) and estado.get("forcado") != forcar
    if not forcada and not decidir(estado, agora, horario, primeira=primeira):
        return None
    try:
        r = rodar()
    except Exception as e:                       # qualquer erro vira rodada registrada: nunca entra em laco
        r = {"ok": False, "categoria": "inesperado", "motivo": f"{type(e).__name__}: {str(e)[:150]}"}
    salvar_estado(caminho_estado, registrar(estado, agora, {k: r[k] for k in _RESUMO if k in r},
                                            forcado=forcar if forcada else None))
    return r


def laco(caminho_estado, horario, primeira, rodar, intervalo_s=60, ciclos=None, relogio=None, dormir=None,
         ao_terminar=None, forcar=None):
    """Fica de pe: a cada `intervalo_s` confere a agenda. `primeira` vale so para o 1o ciclo apos subir."""
    import time
    relogio = relogio or (lambda: datetime.now(timezone.utc))
    dormir = dormir or time.sleep
    n = 0
    while ciclos is None or n < ciclos:
        r = ciclo(caminho_estado, relogio(), horario, primeira and n == 0, rodar, forcar=forcar)
        if r is not None and ao_terminar:
            ao_terminar(r)
        n += 1
        dormir(intervalo_s)
