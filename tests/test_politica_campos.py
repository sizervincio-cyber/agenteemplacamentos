"""Politica CENTRAL de exposicao de campos (decisao do dono, 10/12/2026).

- Chassi: SEMPRE mascarado, em qualquer contexto.
- Razao social: aberta para pessoa juridica; nome de pessoa fisica continua mascarado (LGPD).
- Endereco e contatos de PJ: mascarados em listas (anti-raspagem em massa), abertos no perfil de UMA empresa.
- Contato e endereco de pessoa fisica, CPF e RENAVAM: sempre mascarados.
"""
import pytest

from portal.seguranca import eh_pessoa_juridica, mascarar_linha

PAPEIS = {"chassi": "chassi", "placa": "placa", "tipo_pessoa": "tipo_pessoa", "cnpj": "cnpj_empresa"}
CNPJ_OK = "11222333000181"
PJ = {"chassi": "9BWZZZ377VT004251", "placa": "ABC1D23", "tipo_pessoa": "JURIDICA", "cnpj_empresa": CNPJ_OK,
      "nome_empresa": "TRANSPORTES EXEMPLO LTDA", "telefone1": "32221234", "celular1": "999887766",
      "log_descricao": "RUA DAS FLORES", "log_numero": "100", "log_cep": "74000000", "email": "contato@ex.com",
      "log_cidade": "GOIANIA", "cnae_rf": "4930202", "marca": "MARCA X"}
PF = {**PJ, "tipo_pessoa": "FISICA", "cnpj_empresa": "", "nome_empresa": "FULANO DE TAL"}


@pytest.mark.parametrize("contexto", ["lista", "perfil"])
def test_chassi_nunca_sai_inteiro(contexto):
    for linha in (PJ, PF):
        out = mascarar_linha(linha, PAPEIS, contexto)
        assert out["chassi"] != linha["chassi"] and "377VT00" not in out["chassi"]


def test_razao_social_de_pessoa_juridica_aparece_inteira():
    out = mascarar_linha(PJ, PAPEIS, "lista")
    assert out["nome_empresa"] == "TRANSPORTES EXEMPLO LTDA"
    assert out["cnpj_empresa"] == CNPJ_OK and out["placa"] == "ABC1D23" and out["cnae_rf"] == "4930202"


def test_contatos_de_pj_so_no_perfil():
    lista = mascarar_linha(PJ, PAPEIS, "lista")
    perfil = mascarar_linha(PJ, PAPEIS, "perfil")
    for campo in ("telefone1", "celular1", "log_descricao", "log_cep", "email"):
        assert lista[campo] != PJ[campo], campo
        assert perfil[campo] == PJ[campo], campo
    assert lista["log_cidade"] == "GOIANIA"


@pytest.mark.parametrize("contexto", ["lista", "perfil"])
def test_pessoa_fisica_continua_protegida(contexto):
    out = mascarar_linha(PF, PAPEIS, contexto)
    for campo in ("nome_empresa", "telefone1", "celular1", "log_descricao", "email"):
        assert out[campo] != PF[campo], campo
    assert "FULANO" not in str(out)


def test_cpf_e_renavam_sempre_mascarados():
    linha = {**PJ, "cpf": "12345678909", "renavam": "00123456789"}
    out = mascarar_linha(linha, PAPEIS, "perfil")
    assert out["cpf"] != "12345678909" and out["renavam"] != "00123456789"


def test_sem_tipo_de_pessoa_decide_pelo_cnpj_valido_senao_protege():
    papeis = {**PAPEIS, "tipo_pessoa": None}
    assert eh_pessoa_juridica({"cnpj_empresa": CNPJ_OK}, papeis)
    assert not eh_pessoa_juridica({"cnpj_empresa": "123"}, papeis)
    assert not eh_pessoa_juridica({}, {})
    sem = {k: v for k, v in PJ.items() if k != "tipo_pessoa"}
    assert mascarar_linha(sem, papeis, "lista")["nome_empresa"] == "TRANSPORTES EXEMPLO LTDA"
    assert mascarar_linha({**sem, "cnpj_empresa": ""}, papeis, "lista")["nome_empresa"] != "TRANSPORTES EXEMPLO LTDA"


@pytest.mark.parametrize("valor,pj", [("JURIDICA", True), ("JURÍDICA", True), ("PJ", True), ("J", True),
                                      ("PESSOA JURIDICA", True), ("FISICA", False), ("PF", False), ("", False)])
def test_tipo_de_pessoa_em_varias_grafias(valor, pj):
    assert eh_pessoa_juridica({"tipo_pessoa": valor, "cnpj_empresa": ""}, PAPEIS) is pj


def test_proprietario_sem_identificacao_de_pj_segue_mascarado():
    # base sem tipo de pessoa nem CNPJ (ex.: export antigo): nada de nome aberto
    out = mascarar_linha({"chassi": "SINT0000000000001", "proprietario": "Proprietario Ficticio 1"}, {}, "lista")
    assert "Ficticio" not in out["proprietario"]
