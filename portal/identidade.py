"""F6: identidade por CNPJ para comprador e canal. FUNCOES PURAS (sem banco, sem estado).

Regras (prompt mestre v3, secoes 4 e 12):
- Identidade juridica = raiz de 8 posicoes de um CNPJ com digito verificador (DV) valido. Nunca se atribui raiz por nome.
- Grafias diferentes da mesma raiz = UMA identidade; todas as grafias originais viram aliases (com contagem).
- Mesmo nome com raizes diferentes = CONFLITO para revisao. Nunca ha fusao automatica entre raizes.
- A chave de comparacao do nome (sem acento, pontuacao, espacos e sufixo juridico final) serve so para detectar
  conflitos e eleger o nome canonico. O texto original e sempre preservado.
- CNPJ sem raiz valida (ausente, tamanho errado, DV errado) fica como identidade NAO VALIDADA, agrupada so pelo nome.
- Resultado deterministico: a ordem da entrada nao muda a saida; empates se resolvem alfabeticamente.
"""
import re
import unicodedata
from collections import defaultdict

PAPEIS = {
    "canal": ("channel", "channel_branch", "channel_unverified"),
    "comprador": ("buyer", "buyer_branch", "buyer_unverified"),
}
_AUSENTES = {"", "N/I", "NI", "NAN", "NULL", "NONE", "-", "--", "N/A", "NA", "S/I"}
_PESOS1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
_PESOS2 = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)


# ------------------------------------------------------------------ CNPJ

def _dv_correto(c14):
    """Valida o DV (modulo 11). Vale para o CNPJ numerico e para o alfanumerico (valor = codigo ASCII - 48)."""
    if len(set(c14)) == 1 or not c14[12:].isdigit():
        return False
    v = [ord(c) - 48 for c in c14[:12]]
    for pesos in (_PESOS1, _PESOS2):
        r = sum(a * b for a, b in zip(v, pesos)) % 11
        v.append(0 if r < 2 else 11 - r)
    return v[12] == int(c14[12]) and v[13] == int(c14[13])


def _res(status, cnpj14=None, raiz=None, filial=None, zero=False):
    return {"status": status, "cnpj14": cnpj14, "raiz": raiz, "filial": filial, "zero_restaurado": zero}


def analisar_cnpj(valor):
    """status: valido | dv_invalido | tamanho_invalido | ausente. So 'valido' tem raiz."""
    if valor is None:
        return _res("ausente")
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    s = str(valor).strip().upper()
    if s in _AUSENTES:
        return _res("ausente")
    limpo = re.sub(r"[^0-9A-Z]", "", s)
    if not limpo:
        return _res("ausente")
    if limpo.isdigit() and len(limpo) in (12, 13):  # o Excel perdeu zeros a esquerda: so restaura se o DV fechar
        c14 = limpo.zfill(14)
        if _dv_correto(c14):
            return _res("valido", c14, c14[:8], c14[8:12], zero=True)
        return _res("tamanho_invalido")
    if len(limpo) != 14:
        return _res("tamanho_invalido")
    if _dv_correto(limpo):
        return _res("valido", limpo, limpo[:8], limpo[8:12])
    return _res("dv_invalido", limpo)


# ------------------------------------------------------------------ nome

def _para_bytes(texto):
    saida = bytearray()
    for ch in texto:
        try:
            saida += ch.encode("cp1252")
        except UnicodeEncodeError:
            if ord(ch) < 256:  # controles C1 (ex.: \x81) que o cp1252 nao tem
                saida.append(ord(ch))
            else:
                raise
    return bytes(saida)


def corrigir_mojibake(texto):
    """UTF-8 lido como cp1252 ('SÃƒO JOSÃ‰'). So corrige se a volta for exata e o texto encolher; senao devolve igual."""
    if not isinstance(texto, str) or not any(m in texto for m in ("Ã", "Â", "â€")):
        return texto
    try:
        novo = _para_bytes(texto).decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return texto
    return novo if len(novo) < len(texto) else texto


_SUFIXO = re.compile(
    r"(?:S\s*[./]\s*A\.?|(?<![A-Z0-9])S\s+A|(?<![A-Z0-9])SA|(?<![A-Z0-9])LTDA|(?<![A-Z0-9])LIMITADA)[\s.,;-]*$")


def chave_nome(nome):
    """Chave de COMPARACAO (nunca exibida): sem acento, caixa, pontuacao, espacos e sufixo juridico final."""
    if nome is None:
        return ""
    s = unicodedata.normalize("NFKD", corrigir_mojibake(str(nome)).upper())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = _SUFIXO.sub("", s.strip())
    chave = re.sub(r"[^0-9A-Z]", "", s)
    return "" if chave in _AUSENTES else chave


# ------------------------------------------------------------------ resolucao

def _eleger_nome(contagem, declaradas):
    """Matriz declarada primeiro; depois a chave mais frequente; dentro dela, grafia sem mojibake e mais frequente."""
    if declaradas:
        return min(declaradas, key=lambda n: (-contagem[n], n))
    por_chave = defaultdict(list)
    for n in contagem:
        por_chave[chave_nome(n)].append(n)
    chave = min(por_chave, key=lambda k: (-sum(contagem[n] for n in por_chave[k]), k))
    return min(por_chave[chave], key=lambda n: (corrigir_mojibake(n) != n, -contagem[n], n))


def resolver_identidades(grupos, papel):
    """grupos: [{cnpj, nome, qtd, matriz_declarada?}] (um por par cnpj+nome distinto, com a contagem de eventos)."""
    if papel not in PAPEIS:
        raise ValueError(f"papel desconhecido: {papel!r} (use 'canal' ou 'comprador')")
    pref, pref_filial, pref_nv = PAPEIS[papel]
    baldes = {}
    por_status = defaultdict(int)
    for g in grupos:
        qtd = int(g.get("qtd", 0))
        nome = "" if g.get("nome") is None else str(g["nome"])
        a = analisar_cnpj(g.get("cnpj"))
        por_status[a["status"]] += qtd
        if a["status"] == "valido":
            chave = ("v", a["raiz"])
        else:
            chave = ("n", chave_nome(nome))
        b = baldes.setdefault(chave, {"aliases": defaultdict(int), "estab": defaultdict(int), "decl": set(),
                                      "status": set(), "eventos": 0})
        b["aliases"][nome] += qtd
        b["eventos"] += qtd
        b["status"].add(a["status"])
        if a["status"] == "valido":
            b["estab"][a["cnpj14"]] += qtd
        if g.get("matriz_declarada"):
            b["decl"].add(nome)

    identidades = []
    for (tipo, ref), b in baldes.items():
        validada = tipo == "v"
        nome_can = _eleger_nome(b["aliases"], b["decl"])
        identidades.append({
            "id": f"{pref}:{ref}" if validada else f"{pref_nv}:{ref or 'SEM_NOME'}",
            "raiz": ref if validada else None,
            "validada": validada,
            "nome_canonico": nome_can,
            "eventos": b["eventos"],
            "aliases": sorted(({"nome": n, "eventos": q} for n, q in b["aliases"].items()),
                              key=lambda x: (-x["eventos"], x["nome"])),
            "estabelecimentos": [{"id": f"{pref_filial}:{c}", "cnpj14": c, "filial": c[8:12], "eventos": q}
                                 for c, q in sorted(b["estab"].items())],
            "status_cnpj": sorted(b["status"]),
        })
    identidades.sort(key=lambda i: (-i["eventos"], i["nome_canonico"], i["id"]))

    por_nome = defaultdict(lambda: defaultdict(int))  # chave do nome -> {raiz: eventos}; so raizes validas
    for i in identidades:
        if i["validada"]:
            for al in i["aliases"]:
                k = chave_nome(al["nome"])
                if k:
                    por_nome[k][i["raiz"]] += al["eventos"]
    conflitos = sorted(({"chave": k, "raizes": sorted(r), "eventos": sum(r.values())}
                        for k, r in por_nome.items() if len(r) > 1), key=lambda c: (-c["eventos"], c["chave"]))

    total = sum(i["eventos"] for i in identidades)
    validados = sum(i["eventos"] for i in identidades if i["validada"])
    return {"identidades": identidades, "conflitos": conflitos,
            "cobertura": {"eventos": total, "validados": validados, "nao_validados": total - validados,
                          "identidades": len(identidades), "validadas": sum(1 for i in identidades if i["validada"]),
                          "por_status": dict(por_status)}}
