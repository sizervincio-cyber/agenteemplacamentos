"""F6: identidade por CNPJ (comprador e canal). Funcoes puras, dados 100% sinteticos.

Regra do prompt mestre: identidade juridica = raiz de 8 posicoes com digito verificador valido.
Grafias diferentes da mesma raiz = UMA identidade (com todas as grafias como aliases).
Mesmo nome com raizes diferentes = conflito a revisar, nunca fusao automatica.
"""
import random

import pytest

from portal.identidade import analisar_cnpj, chave_nome, corrigir_mojibake, resolver_identidades


def cnpj_com_dv(base12):
    """Oraculo do teste: calcula os 2 digitos verificadores (modulo 11) do CNPJ numerico."""
    d = [int(c) for c in base12]
    for pesos in ([5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]):
        r = sum(a * b for a, b in zip(d, pesos)) % 11
        d.append(0 if r < 2 else 11 - r)
    return base12 + "".join(map(str, d[12:]))


# ------------------------------------------------------------------ CNPJ

def test_cnpj_com_mascara_valido_extrai_raiz_e_filial():
    r = analisar_cnpj("11.222.333/0001-81")
    assert r["status"] == "valido"
    assert (r["cnpj14"], r["raiz"], r["filial"]) == ("11222333000181", "11222333", "0001")


def test_zero_a_esquerda_e_preservado():
    r = analisar_cnpj("00.000.000/0001-91")
    assert r["status"] == "valido" and r["raiz"] == "00000000" and r["cnpj14"] == "00000000000191"


def test_numero_do_excel_que_perdeu_zero_a_esquerda_e_restaurado_e_sinalizado():
    r = analisar_cnpj(360305000104)  # 00.360.305/0001-04 gravado como numero
    assert r["status"] == "valido" and r["cnpj14"] == "00360305000104" and r["zero_restaurado"] is True
    assert analisar_cnpj(3.60305000104e11)["cnpj14"] == "00360305000104"  # float inteiro do Excel


def test_digito_verificador_errado_nao_gera_raiz():
    r = analisar_cnpj("11.222.333/0001-82")
    assert r["status"] == "dv_invalido" and r["raiz"] is None and r["cnpj14"] == "11222333000182"


def test_digitos_repetidos_sao_invalidos():
    assert analisar_cnpj("11111111111111")["status"] == "dv_invalido"


@pytest.mark.parametrize("valor", ["1234", "12345678901", "123456789012345", "12.345"])
def test_tamanho_errado_e_invalido_e_nunca_e_completado_com_zeros(valor):
    r = analisar_cnpj(valor)
    assert r["status"] == "tamanho_invalido" and r["raiz"] is None and r["cnpj14"] is None


@pytest.mark.parametrize("valor", [None, "", "   ", "N/I", "nan", "NULL", "-"])
def test_ausente(valor):
    assert analisar_cnpj(valor)["status"] == "ausente"


def test_cnpj_alfanumerico_oficial_e_validado():
    r = analisar_cnpj("12.ABC.345/01DE-35")  # exemplo da IN RFB 2229/2024
    assert r["status"] == "valido" and r["raiz"] == "12ABC345" and r["filial"] == "01DE"
    assert analisar_cnpj("12abc34501de35")["status"] == "valido"
    assert analisar_cnpj("12ABC34501DE36")["status"] == "dv_invalido"


# ------------------------------------------------------------------ chave de comparacao do nome

@pytest.mark.parametrize("grafia", ["ALFA VEICULOS S.A.", "ALFA VEICULOS S/A", "ALFA VEICULOS S.A",
                                    "ALFAVEICULOSS.A.", "Alfa Veiculos S A", "alfa  veiculos  sa",
                                    "ALFA VEICULOS LTDA.", "Álfa Veículos Limitada"])
def test_sufixos_e_grafias_equivalentes_dao_a_mesma_chave(grafia):
    assert chave_nome(grafia) == chave_nome("ALFA VEICULOS S.A.")


def test_nao_remove_termos_distintivos_nem_numeros():
    assert chave_nome("TRANSPORTES 2 IRMAOS LTDA") != chave_nome("TRANSPORTES 3 IRMAOS LTDA")
    assert chave_nome("CASA DO CAMINHAO LTDA") != chave_nome("DO CAMINHAO LTDA")
    assert chave_nome("CASA") == "CASA"  # 'SA' colado numa palavra nao e sufixo


def test_acentos_pontuacao_e_caixa_nao_distinguem():
    assert chave_nome("Concessionária São José Ltda.") == chave_nome("CONCESSIONARIA SAO JOSE LIMITADA")


def test_nome_vazio_ou_ausente():
    assert chave_nome(None) == "" and chave_nome("  ") == "" and chave_nome("N/I") == ""


def test_mojibake_e_corrigido_so_quando_a_volta_e_exata():
    assert corrigir_mojibake("SÃƒO JOSÃ‰ LTDA") == "SÃO JOSÉ LTDA"
    assert corrigir_mojibake("SÃO JOSÉ LTDA") == "SÃO JOSÉ LTDA"          # texto correto fica como esta
    assert corrigir_mojibake("CONCESSIONARIA � X") == "CONCESSIONARIA � X"  # irrecuperavel: nao inventa
    assert chave_nome("SÃƒO JOSÃ‰ LTDA") == chave_nome("SÃO JOSÉ LTDA")


# ------------------------------------------------------------------ resolucao de identidade

RAIZ_A = "11222333"
A1, A2 = cnpj_com_dv(RAIZ_A + "0001"), cnpj_com_dv(RAIZ_A + "0002")
RAIZ_B = "44555666"
B1 = cnpj_com_dv(RAIZ_B + "0001")


def grupos_regressao():
    """Espelha o caso do prompt (varias grafias da mesma raiz), com nomes e numeros inventados."""
    return [
        {"cnpj": A1, "nome": "ALFA VEICULOS S.A.", "qtd": 2614},
        {"cnpj": A1, "nome": "ALFA VEICULOS S/A", "qtd": 1927},
        {"cnpj": A1, "nome": "ALFA VEICULOS S.A", "qtd": 101},
        {"cnpj": A1, "nome": "ALFAVEICULOSS.A.", "qtd": 57},
        {"cnpj": A1, "nome": "Alfa Veiculos S A", "qtd": 5},
        {"cnpj": A2, "nome": "ALFA VEICULOS S.A.", "qtd": 40},   # filial: mesmo nome, outro estabelecimento
    ]


def test_regressao_mesma_raiz_com_varias_grafias_e_uma_identidade_so():
    r = resolver_identidades(grupos_regressao(), "canal")
    assert len(r["identidades"]) == 1
    i = r["identidades"][0]
    assert i["id"] == f"channel:{RAIZ_A}" and i["raiz"] == RAIZ_A and i["validada"] is True
    assert i["eventos"] == 2614 + 1927 + 101 + 57 + 5 + 40
    assert len(i["aliases"]) == 5                                      # grafias originais distintas
    assert {a["nome"]: a["eventos"] for a in i["aliases"]}["ALFA VEICULOS S.A."] == 2654
    assert i["nome_canonico"] == "ALFA VEICULOS S.A."
    assert [e["cnpj14"] for e in i["estabelecimentos"]] == [A1, A2]  # nenhum estabelecimento perdido
    assert [e["id"] for e in i["estabelecimentos"]] == [f"channel_branch:{A1}", f"channel_branch:{A2}"]
    assert r["conflitos"] == []


def test_comprador_usa_outro_namespace_de_id():
    r = resolver_identidades(grupos_regressao(), "comprador")
    assert r["identidades"][0]["id"] == f"buyer:{RAIZ_A}"


def test_mesmo_nome_com_raizes_diferentes_nao_se_une_e_vira_conflito():
    g = [{"cnpj": A1, "nome": "BETA PECAS LTDA", "qtd": 10}, {"cnpj": B1, "nome": "Beta Pecas Ltda.", "qtd": 7}]
    r = resolver_identidades(g, "canal")
    assert {i["raiz"] for i in r["identidades"]} == {RAIZ_A, RAIZ_B}
    assert len(r["conflitos"]) == 1
    c = r["conflitos"][0]
    assert c["raizes"] == sorted([RAIZ_A, RAIZ_B]) and c["eventos"] == 17


def test_sem_cnpj_ou_dv_invalido_fica_nao_validado_e_separado_por_nome():
    g = [{"cnpj": None, "nome": "SEM CNPJ S.A.", "qtd": 3}, {"cnpj": "", "nome": "Sem Cnpj S/A", "qtd": 2},
         {"cnpj": "11.222.333/0001-82", "nome": "DV RUIM LTDA", "qtd": 4}, {"cnpj": A1, "nome": "OK LTDA", "qtd": 1}]
    r = resolver_identidades(g, "canal")
    nv = [i for i in r["identidades"] if not i["validada"]]
    assert len(nv) == 2 and all(i["raiz"] is None for i in nv)
    assert all(i["id"].startswith("channel_unverified:") for i in nv)
    assert sorted(i["eventos"] for i in nv) == [4, 5]                # os dois sem CNPJ colapsam so pelo nome
    cob = r["cobertura"]
    assert cob["eventos"] == 10 and cob["validados"] == 1 and cob["nao_validados"] == 9
    assert cob["por_status"] == {"valido": 1, "ausente": 5, "dv_invalido": 4}


def test_nome_canonico_prefere_matriz_declarada_e_depois_frequencia():
    g = [{"cnpj": A1, "nome": "NOME POPULAR", "qtd": 90},
         {"cnpj": A1, "nome": "NOME DA MATRIZ S.A.", "qtd": 3, "matriz_declarada": True}]
    assert resolver_identidades(g, "comprador")["identidades"][0]["nome_canonico"] == "NOME DA MATRIZ S.A."


def test_empate_na_eleicao_do_nome_e_deterministico():
    g = [{"cnpj": A1, "nome": "ZETA LTDA", "qtd": 5}, {"cnpj": A1, "nome": "ALFA LTDA", "qtd": 5}]
    assert resolver_identidades(g, "canal")["identidades"][0]["nome_canonico"] == "ALFA LTDA"


def test_nome_canonico_nao_escolhe_grafia_com_mojibake_se_houver_limpa():
    g = [{"cnpj": A1, "nome": "SÃƒO JOSÃ‰ LTDA", "qtd": 9}, {"cnpj": A1, "nome": "SÃO JOSÉ LTDA", "qtd": 8}]
    i = resolver_identidades(g, "canal")["identidades"][0]
    assert i["nome_canonico"] == "SÃO JOSÉ LTDA" and len(i["aliases"]) == 2


def test_reconciliacao_total_e_ordem_independente_da_entrada():
    g = grupos_regressao() + [{"cnpj": B1, "nome": "BETA", "qtd": 7}, {"cnpj": None, "nome": "X", "qtd": 2}]
    r1 = resolver_identidades(g, "canal")
    assert sum(i["eventos"] for i in r1["identidades"]) == sum(x["qtd"] for x in g) == r1["cobertura"]["eventos"]
    for semente in range(5):
        emb = g[:]
        random.Random(semente).shuffle(emb)
        assert resolver_identidades(emb, "canal") == r1


def test_ordenacao_por_eventos_com_desempate_alfabetico_e_sem_marca_fixa():
    g = [{"cnpj": B1, "nome": "ZZZ", "qtd": 5}, {"cnpj": A1, "nome": "AAA", "qtd": 5},
         {"cnpj": cnpj_com_dv("77888999" + "0001"), "nome": "MMM", "qtd": 9}]
    nomes = [i["nome_canonico"] for i in resolver_identidades(g, "canal")["identidades"]]
    assert nomes == ["MMM", "AAA", "ZZZ"]


def test_papel_desconhecido_e_erro():
    with pytest.raises(ValueError):
        resolver_identidades([], "fabricante")
