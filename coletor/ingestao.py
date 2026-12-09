"""Ingestao por pasta: pega exports soltos em `entrada/` e os aplica com a skill `atualizar-emplacamentos`.

A skill NAO e editada nem reimplementada: toda a validacao, backup e publicacao continuam nela. Este modulo so
decide QUANDO chamar e O QUE FAZER com o resultado:

- arquivo ainda sendo copiado (modificado ha menos de `estabilidade_s`)  -> espera
- skill aceitou                                                           -> arquivo consumido, status atualizado
- skill recusou (ErroValidacao: nada foi gravado)                        -> arquivo vai para `rejeitados/` + erro.json
- falha de banco/backup, base nao integra                                -> restaura do ultimo backup; arquivo fica
- uma instancia por vez (flock); batimento permite healthcheck e alerta no portal.

O status publicado (`coletor_status.json`) NUNCA carrega dado pessoal: so contagens e categorias de erro.
O erro completo (que pode citar um chassi) fica apenas em `rejeitados/*.erro.json`, no disco do servidor.
"""
import datetime as dt
import fcntl
import json
import os
import re
import shutil
from pathlib import Path

from portal.dados import STATUS_COLETOR
from portal.skill_ref import carregar_skill

EXTENSOES = {".xlsx", ".xlsm", ".csv"}
ESTABILIDADE_PADRAO_S = 60
INTERVALO_PADRAO_S = 60
TOLERANCIA_BATIMENTOS = 3          # parado = sem batimento ha mais de 3 intervalos
_CAMPOS_META = ("esperado", "chave", "fonte_atualizada", "periodo")

# Mensagem publica por categoria (jamais o texto da skill, que pode citar valores de linhas).
MENSAGENS = {
    "total_diferente": "o total do export nao bate com o card informado; arquivo recusado, base intacta",
    "chave_duplicada": "o export repete a mesma chave com dados diferentes; arquivo recusado, base intacta",
    "sem_linhas": "o export nao tem linhas utilizaveis; arquivo recusado, base intacta",
    "formato": "arquivo ilegivel ou formato nao suportado; arquivo recusado, base intacta",
    "metadados": "arquivo de metadados ilegivel; arquivo recusado, base intacta",
    "validacao": "a validacao da skill recusou o arquivo; base intacta (detalhe em rejeitados/ no servidor)",
    "base_restaurada": "a base publicada estava danificada e foi restaurada do ultimo backup",
    "backup": "falha ao gravar ou conferir o backup; o arquivo sera tentado de novo",
}


def _classificar(msg):
    m = msg.lower()
    if "card da pagina" in m or "esperado" in m:
        return "total_diferente"
    if "mais de uma vez" in m:
        return "chave_duplicada"
    if "nao tem linhas" in m or "nenhuma linha" in m or "nenhum arquivo" in m:
        return "sem_linhas"
    if "nao consegui abrir" in m or "formato nao suportado" in m or "cabecalho" in m or "coluna" in m:
        return "formato"
    return "validacao"


def _iso(agora):
    return agora.isoformat(timespec="seconds")


def _ler_status(dados):
    try:
        return json.loads((Path(dados) / STATUS_COLETOR).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _gravar_status(dados, status):
    destino = Path(dados) / STATUS_COLETOR
    tmp = destino.with_name("." + destino.name + ".tmp")
    tmp.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, destino)


def saude(dados, intervalo_s=INTERVALO_PADRAO_S, agora=None):
    """True se o coletor deu sinal de vida recentemente (usado no healthcheck do container)."""
    agora = agora or dt.datetime.now()
    ts = _ler_status(dados).get("batimento_ts")
    if not isinstance(ts, (int, float)):
        return False
    return (agora.timestamp() - ts) <= intervalo_s * TOLERANCIA_BATIMENTOS


def _candidatos(entrada):
    achados = []
    for p in Path(entrada).iterdir():
        n = p.name
        if not p.is_file() or n.startswith((".", "~$")) or p.suffix.lower() not in EXTENSOES:
            continue
        achados.append(p)
    return sorted(achados, key=lambda p: (p.stat().st_mtime, p.name))


def _inteiro(valor):
    return int(re.sub(r"[.\s]", "", str(valor)))


def _ler_meta(arquivo):
    """Metadados opcionais em `<arquivo>.json`. Devolve ({}, None) ou ({...}, sidecar_path)."""
    lado = arquivo.with_name(arquivo.name + ".json")
    if not lado.is_file():
        return {}, None
    bruto = json.loads(lado.read_text(encoding="utf-8"))
    if not isinstance(bruto, dict):
        raise ValueError("metadados devem ser um objeto JSON")
    meta = {k: bruto[k] for k in _CAMPOS_META if bruto.get(k) not in (None, "")}
    if "esperado" in meta:
        meta["esperado"] = _inteiro(meta["esperado"])
    return meta, lado


def _rejeitar(entrada, arquivo, sidecar, agora, tipo, detalhe):
    pasta = Path(entrada) / "rejeitados"
    pasta.mkdir(exist_ok=True)
    prefixo = f"{agora:%Y%m%d-%H%M%S}_"
    destino = pasta / (prefixo + arquivo.name)
    shutil.move(str(arquivo), destino)
    if sidecar is not None and sidecar.exists():
        shutil.move(str(sidecar), pasta / (prefixo + sidecar.name))
    (pasta / (destino.name + ".erro.json")).write_text(
        json.dumps({"quando": _iso(agora), "tipo": tipo, "detalhe": detalhe}, ensure_ascii=False, indent=1),
        encoding="utf-8")


def _tentar_restaurar(dados, agora):
    """Se a base publicada nao esta integra, volta ao ultimo backup. True se restaurou."""
    skill = carregar_skill()
    try:
        integra = skill.verificar(dados).get("base_integra", False)
    except Exception:
        integra = False
    if integra or not (Path(dados) / skill.DB_NOME).exists():
        return False
    skill.restaurar(dados, agora=agora)
    return True


def ciclo(dados, entrada, agora=None, estabilidade_s=ESTABILIDADE_PADRAO_S, intervalo_s=INTERVALO_PADRAO_S):
    """Um passe pela pasta de entrada. Nunca levanta por causa de um arquivo ruim."""
    agora = agora or dt.datetime.now()
    dados, entrada = Path(dados), Path(entrada)
    dados.mkdir(parents=True, exist_ok=True)
    entrada.mkdir(parents=True, exist_ok=True)
    resumo = {"resultado": "ok", "processados": 0, "erros": 0, "aguardando": 0}

    with open(dados / ".coletor.lock", "w") as trava:
        try:
            fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return {**resumo, "resultado": "ocupado"}
        _processar(dados, entrada, agora, estabilidade_s, intervalo_s, resumo)
    return resumo


def _processar(dados, entrada, agora, estabilidade_s, intervalo_s, resumo):
    skill = carregar_skill()
    status = _ler_status(dados)
    erro_novo = None

    prontos = []
    for arq in _candidatos(entrada):
        if agora.timestamp() - arq.stat().st_mtime < estabilidade_s:
            resumo["aguardando"] += 1
        else:
            prontos.append(arq)

    if prontos and _tentar_restaurar(dados, agora):
        erro_novo = {"quando": _iso(agora), "tipo": "base_restaurada", "mensagem": MENSAGENS["base_restaurada"]}
        resumo["erros"] += 1
        prontos = []                                   # os arquivos ficam; entram no proximo ciclo

    for arq in prontos:
        sidecar = None
        try:
            meta, sidecar = _ler_meta(arq)
        except (ValueError, OSError) as e:
            _rejeitar(entrada, arq, arq.with_name(arq.name + ".json"), agora, "metadados", type(e).__name__)
            erro_novo = {"quando": _iso(agora), "tipo": "metadados", "mensagem": MENSAGENS["metadados"]}
            resumo["erros"] += 1
            continue
        try:
            r = skill.atualizar(dados, [arq], mover=True, agora=agora, **meta)
        except skill.ErroValidacao as e:
            tipo = _classificar(str(e))
            _rejeitar(entrada, arq, sidecar, agora, tipo, str(e))
            erro_novo = {"quando": _iso(agora), "tipo": tipo, "mensagem": MENSAGENS[tipo]}
            resumo["erros"] += 1
            continue
        except Exception as e:                         # ErroBackup, banco danificado, I/O
            if _tentar_restaurar(dados, agora):
                tipo = "base_restaurada"
            elif isinstance(e, skill.ErroBackup):
                tipo = "backup"
            else:
                _rejeitar(entrada, arq, sidecar, agora, "formato", type(e).__name__)
                erro_novo = {"quando": _iso(agora), "tipo": "formato", "mensagem": MENSAGENS["formato"]}
                resumo["erros"] += 1
                continue
            erro_novo = {"quando": _iso(agora), "tipo": tipo, "mensagem": MENSAGENS[tipo]}
            resumo["erros"] += 1
            break                                      # arquivo permanece; tenta de novo no proximo ciclo
        if sidecar is not None:
            sidecar.unlink(missing_ok=True)
        resumo["processados"] += 1
        status["ultimo_sucesso"] = {
            "quando": _iso(agora), "linhas_lidas": r["linhas_lidas"], "novos": r["novos"],
            "alterados": r["alterados"], "total_depois": r["total_depois"], "avisos": len(r["avisos"]),
        }
        erro_novo = None
        status["ultimo_erro"] = None

    rejeitados = Path(entrada) / "rejeitados"
    status.update({
        "versao": 1, "batimento": _iso(agora), "batimento_ts": agora.timestamp(),
        "intervalo_s": intervalo_s, "aguardando": resumo["aguardando"],
        "rejeitados": len([p for p in rejeitados.iterdir() if p.suffix.lower() in EXTENSOES])
        if rejeitados.is_dir() else 0,
    })
    status.setdefault("ultimo_sucesso", None)
    if erro_novo is not None:
        status["ultimo_erro"] = erro_novo
    status.setdefault("ultimo_erro", None)
    _gravar_status(dados, status)
