import pytest

from tests.sintetico import criar_base


@pytest.fixture
def base_sintetica(tmp_path):
    """Base com 2 cargas: 60 iniciais + 5 novos + 1 alterado (tudo sintetico)."""
    return criar_base(tmp_path / "dados")


@pytest.fixture
def base_so_primeira_carga(tmp_path):
    return criar_base(tmp_path / "dados", segunda_carga=False)
