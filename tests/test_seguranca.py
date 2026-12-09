"""Mascaramento, senha e limitadores (funcoes puras)."""
from portal.seguranca import (LimiteJanela, gerar_hash_senha, mascarar_celula, mascarar_chave,
                              mascarar_valor, tipo_sensivel, verificar_senha)


def test_mascara_chassi_mantem_inicio_e_fim():
    m = mascarar_valor("9BSSINT0000000007", "chassi")
    assert m.startswith("9BS") and m.endswith("0007") and set(m[3:-4]) == {"*"} and len(m) == 17


def test_mascara_placa_e_generico():
    assert mascarar_valor("ABC1D23", "placa") == "ABC****"
    assert mascarar_valor("Fulano de Tal", "generico") == "F***"
    assert mascarar_valor("", "chassi") == "" and mascarar_valor(None, "placa") == ""


def test_chassi_muito_curto_nao_vaza():
    assert mascarar_valor("AB12", "chassi") == "A***"


def test_colunas_sensiveis_por_nome():
    p = {"chassi": "chassi", "placa": "placa"}
    for slug in ("chassi", "cpf_cnpj", "cpf", "proprietario", "telefone", "e_mail", "nome_comprador"):
        assert tipo_sensivel(slug, p) is not None, slug
    for slug in ("marca", "modelo", "uf", "municipio", "data_emplacamento", "chassis_enriquecidos", "placa", "cnpj"):
        assert tipo_sensivel(slug, p) is None, slug


def test_celula_nao_sensivel_passa_intacta():
    assert mascarar_celula("marca", "Marca Alfa") == "Marca Alfa"
    assert mascarar_celula("marca", None) == ""


def test_chave_composta_e_mascarada_por_parte():
    m = mascarar_chave("SINT0000000000007|SIN7A07")
    assert "|" in m and "SINT0000000000007" not in m


def test_senha_ok_e_errada():
    h = gerar_hash_senha("correta-123", iteracoes=1000)
    assert verificar_senha("correta-123", h) is True
    assert verificar_senha("errada", h) is False
    assert "correta-123" not in h


def test_hash_malformado_nao_quebra():
    for lixo in ("", "abc", "pbkdf2$x$y$z", "outro$1$a$b"):
        assert verificar_senha("x", lixo) is False


def test_hashes_da_mesma_senha_diferem_por_sal():
    assert gerar_hash_senha("a", 1000) != gerar_hash_senha("a", 1000)


def test_limite_janela_bloqueia_e_libera_com_o_tempo():
    t = [0.0]
    lim = LimiteJanela(3, 10, relogio=lambda: t[0])
    assert [lim.tentar("ip") for _ in range(4)] == [True, True, True, False]
    assert lim.tentar("outro") is True
    t[0] = 11
    assert lim.tentar("ip") is True


def test_limpar_zera_a_contagem():
    lim = LimiteJanela(1, 60)
    lim.tentar("ip")
    assert lim.bloqueado("ip")
    lim.limpar("ip")
    assert not lim.bloqueado("ip")


# Nomes de coluna do export real (54 colunas; so os NOMES, nenhum dado). Dado de contato e endereco ficam
# mascarados por padrao; o que e analise de mercado (modelo, UF, cidade, concessionaria, CNAE) fica visivel.
SLUGS_REAIS_SENSIVEIS = (
    "nome_empresa", "log_descricao", "log_numero", "log_complemento", "log_bairro", "log_cep",
    "telefone1", "telefone2", "telefone3", "telefone4", "telefone5", "celular1", "celular2", "ddd_celular1",
    "ddd_celular2", "email",

)
SLUGS_REAIS_ABERTOS = (
    "placa", "cnpj_empresa", "cnpj_concessionario_emplacamento",  # abertos por decisao do dono
    "data_emplacamento", "cod_modelo", "modelo", "marca", "segmento", "subsegmento", "tracao", "potencia",
    "motorizacao", "combustivel", "concessionario_emplacamento", "cod_municipio_emplacamento",
    "municipio_emplacamento", "estado_emplacamento", "concessao_scania", "casa_scania", "ano_fabricacao",
    "ano_modelo", "tipo_pessoa", "classificacao_scania", "empresa_matriz_filial", "data_abertura_rf", "cnae_rf",
    "atividade_economica", "cnae_agrupado", "log_cidade", "log_estado", "ddd1",
    "cidade_matriz", "uf_matriz",
)


def test_colunas_reais_de_contato_e_endereco_sao_mascaradas():
    p = {"chassi": "chassi", "placa": "placa"}
    for slug in SLUGS_REAIS_SENSIVEIS:
        assert tipo_sensivel(slug, p) is not None, f"{slug} deveria vir mascarada"
    for slug in SLUGS_REAIS_ABERTOS:
        assert tipo_sensivel(slug, p) is None, f"{slug} deveria ficar visivel (analise de mercado)"


def test_uf_do_export_real_e_reconhecida():
    from portal.dados import ALIASES
    assert "estado_emplacamento" in ALIASES["uf"]
