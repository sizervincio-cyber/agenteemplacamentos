"""Leitura (somente) do que o robo do BI deixa em /diagnostico: resumo da agenda e fotos desfocadas das telas.
Nunca serve outro arquivo: so PNG com nome simples, de dentro da pasta."""
import datetime as dt
import json
import re
from pathlib import Path

ORDEM = ("login", "apos_login", "menu_caminhoes", "menu_relatorio", "exportar_excel", "menu_tabela", "dialogo_exportar",
         "falha_1", "falha_2", "falha_3")
_NOME = re.compile(r"^[a-z0-9_]{1,40}\.png$")


class Robo:
    def __init__(self, pasta=None, agora=None):
        self.pasta = Path(pasta) if pasta else None
        self._agora = agora or (lambda: dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))))

    def estado(self):
        if self.pasta is None or not self.pasta.is_dir():
            return {"existe": False}
        try:
            ag = json.loads((self.pasta / "agenda.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            ag = {}
        fotos = [p for p in self.pasta.glob("*.png") if _NOME.match(p.name)]
        posicao = {n: i for i, n in enumerate(ORDEM)}
        fotos.sort(key=lambda p: (posicao.get(p.stem, len(ORDEM)), p.name))
        hoje = self._agora().date().isoformat()
        return {"existe": True, "dia": ag.get("dia"), "rodadas_hoje": ag.get("rodadas", 0) if ag.get("dia") == hoje else 0,
                "sucesso_hoje": bool(ag.get("sucesso")) and ag.get("dia") == hoje, "ultima_rodada": ag.get("ultima_rodada"),
                "ultimo": ag.get("ultimo"),
                "fotos": [{"nome": p.name, "quando": dt.datetime.fromtimestamp(p.stat().st_mtime, dt.timezone.utc).isoformat()}
                          for p in fotos]}

    def foto(self, nome):
        if self.pasta is None or not _NOME.match(nome or ""):
            return None
        p = self.pasta / nome
        return p if p.is_file() else None
