"""Seguranca do portal: mascaramento (LGPD), senha, limite de tentativas.

Regra: NUNCA colocar valor de dado pessoal em log. Aqui so existem funcoes puras.
"""
import base64
import hashlib
import hmac
import re
import secrets
import time
from collections import defaultdict, deque

# ------------------------------------------------------------------ mascaramento

_SENSIVEL = re.compile(
    r"(^|_)(cpf|documento|telefone\d*|celular\d*|email|e_mail|proprietario|endereco|renavam|comprador|"
    r"cep|logradouro|razao_social|nome_empresa|nome_cliente)(_|$)"
    r"|^log_(descricao|numero|complemento|bairro)$")
_ALIAS_CHASSI = {"chassi", "chassis", "numero_chassi", "n_chassi"}
_ALIAS_PLACA = {"placa", "placa_veiculo"}


def tipo_sensivel(slug, papeis=None):
    """Devolve 'chassi', 'placa', 'generico' ou None para uma coluna (pelo nome SQL dela)."""
    papeis = papeis or {}
    if slug == papeis.get("chassi") or slug in _ALIAS_CHASSI:
        return "chassi"
    # DECISAO DO DONO DO PORTAL: placa e CNPJ aparecem sem mascara (CNPJ e dado de empresa; nao ha CPF nessa
    # coluna no export real). Chassi, contato, endereco e nome continuam mascarados.
    if _SENSIVEL.search(slug):
        return "generico"
    return None


def mascarar_valor(valor, tipo):
    v = "" if valor is None else str(valor)
    if not v:
        return ""
    if tipo == "chassi":
        n = len(v)
        return v[:3] + "*" * (n - 7) + v[-4:] if n >= 8 else v[:1] + "*" * (n - 1)
    if tipo == "placa":
        return v[:3] + "*" * max(len(v) - 3, 1)
    return v[:1] + "***"


def mascarar_celula(slug, valor, papeis=None):
    t = tipo_sensivel(slug, papeis)
    return mascarar_valor(valor, t) if t else ("" if valor is None else valor)


# ----------------------------------------------------- politica central de exposicao (linha inteira)
# Decisao do dono (10/12/2026): so o CHASSI tem mascara obrigatoria por regra comercial. O resto segue a natureza do
# dado: empresa (PJ) e dado empresarial; pessoa fisica e dado pessoal (LGPD).
#   chassi ...................... sempre mascarado
#   CPF, documento, RENAVAM ..... sempre mascarados
#   nome (razao social) ......... aberto se a linha e de PJ; mascarado se PF ou se nao da para saber
#   endereco e contatos ......... PJ: mascarados em LISTAS (anti-raspagem), abertos no PERFIL de uma empresa;
#                                 PF: sempre mascarados
#   placa, CNPJ, CNAE, cidade ... abertos
_SEMPRE = re.compile(r"(^|_)(cpf|documento|renavam|rg)(_|$)")
_NOME = re.compile(r"(^|_)(proprietario|comprador|razao_social|nome_empresa|nome_cliente)(_|$)")
_CONTATO = re.compile(r"(^|_)(telefone\d*|celular\d*|email|e_mail|endereco|cep|logradouro)(_|$)"
                      r"|^log_(descricao|numero|complemento|bairro|cep)$")


def _sem_acento_maiusculo(texto):
    import unicodedata
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return " ".join(t.upper().split())


def eh_pessoa_juridica(linha, papeis=None):
    """PJ pela coluna TIPO PESSOA; sem ela, por CNPJ com DV valido. Na duvida: False (protege)."""
    from portal.identidade import analisar_cnpj
    papeis = papeis or {}
    tipo = _sem_acento_maiusculo(linha.get(papeis.get("tipo_pessoa") or "tipo_pessoa"))
    if tipo:
        if "JURIDIC" in tipo or tipo in ("PJ", "J"):
            return True
        if "FISIC" in tipo or tipo in ("PF", "F"):
            return False
    cnpj = linha.get(papeis.get("cnpj") or "cnpj_empresa")
    return bool(cnpj) and analisar_cnpj(cnpj)["status"] == "valido"


def classe_do_campo(slug, papeis=None):
    """'chassi' | 'sempre' | 'nome' | 'contato' | None (aberto)."""
    papeis = papeis or {}
    if slug == papeis.get("chassi") or slug in _ALIAS_CHASSI:
        return "chassi"
    if _SEMPRE.search(slug):
        return "sempre"
    if _NOME.search(slug):
        return "nome"
    if _CONTATO.search(slug):
        return "contato"
    return None


def mascarar_linha(linha, papeis=None, contexto="lista"):
    """Aplica a politica a uma linha (dict slug -> valor). contexto: 'lista' ou 'perfil' (uma empresa)."""
    pj = eh_pessoa_juridica(linha, papeis)
    out = {}
    for slug, valor in linha.items():
        if slug == "chave":
            out[slug] = mascarar_chave(valor)
            continue
        classe = classe_do_campo(slug, papeis)
        if classe == "chassi":
            out[slug] = mascarar_valor(valor, "chassi")
        elif classe == "sempre" or (classe == "nome" and not pj) or \
                (classe == "contato" and not (pj and contexto == "perfil")):
            out[slug] = mascarar_valor(valor, "generico")
        else:
            out[slug] = "" if valor is None else valor
    return out


def mascarar_chave(chave):
    """A chave da base (padrao CHASSI, ou composta 'CHASSI|PLACA') e sempre tratada como sensivel."""
    return "|".join(mascarar_valor(p, "chassi") for p in str(chave or "").split("|"))


# ------------------------------------------------------------------------- senha

_ITER = 600_000


def gerar_hash_senha(senha, iteracoes=_ITER):
    sal = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), sal, iteracoes)
    return f"pbkdf2${iteracoes}${base64.b64encode(sal).decode()}${base64.b64encode(h).decode()}"


def verificar_senha(senha, hash_guardado):
    try:
        esquema, it, sal_b64, h_b64 = hash_guardado.split("$")
        if esquema != "pbkdf2":
            return False
        calc = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), base64.b64decode(sal_b64), int(it))
        return hmac.compare_digest(calc, base64.b64decode(h_b64))
    except (ValueError, TypeError):
        return False


# ------------------------------------------------------------------- limitadores

class LimiteJanela:
    """Maximo de `maximo` eventos por `janela` segundos, por chave (ex.: IP). Em memoria."""

    def __init__(self, maximo, janela, relogio=time.monotonic):
        self.maximo, self.janela, self.relogio = maximo, janela, relogio
        self._eventos = defaultdict(deque)

    def _podar(self, chave):
        q, agora = self._eventos[chave], self.relogio()
        while q and agora - q[0] > self.janela:
            q.popleft()
        return q

    def bloqueado(self, chave):
        return len(self._podar(chave)) >= self.maximo

    def registrar(self, chave):
        self._podar(chave).append(self.relogio())

    def tentar(self, chave):
        """Registra e devolve True se ainda cabe; False se estourou."""
        if self.bloqueado(chave):
            return False
        self.registrar(chave)
        return True

    def limpar(self, chave):
        self._eventos.pop(chave, None)
