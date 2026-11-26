"""Fixtures dos testes do pacote: a busca na legislação de verdade, e nenhum teste usa sem pedir um índice da máquina."""

import pytest

from contabil_agente.tests import rag_comum


@pytest.fixture(autouse=True)
def _sem_indice_da_maquina(monkeypatch, tmp_path_factory):
    """Um índice construído na pasta padrão (``contabil_agente/data``) não pode mudar o resultado de outro teste."""
    monkeypatch.setenv("RAG_INDICE", str(tmp_path_factory.getbasetemp() / "sem-indice" / "legislacao.sqlite"))


@pytest.fixture(scope="session")
def base_legislacao():
    """As 12 leis indexadas com os modelos de verdade (construído uma vez e guardado em cache entre execuções)."""
    return rag_comum.base_completa()


@pytest.fixture(scope="session")
def modelos_rag():
    return rag_comum.modelos()
