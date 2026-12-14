"""Isola os testes da API: nenhum teste grava na pasta de dados real."""

import pytest


@pytest.fixture(autouse=True)
def dados_isolados(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "dados"))
    monkeypatch.setenv("RAG_INDICE", str(tmp_path / "dados" / "rag" / "legislacao.sqlite"))  # sem índice, salvo o teste que monta um
    monkeypatch.setenv("AGENTE_ENV", "dev")
    # Nenhum teste da API baixa as listas de IP do Claude e do ChatGPT da internet. Um app montado em modo de produção
    # (como no teste da documentação) ligaria a atualização em segundo plano, com acesso à rede e uma linha que sobra
    # viva até o fim da suíte. O teste que confere a ligação troca este método pelo dele.
    monkeypatch.setattr("contabil_agente.conector.faixas.FaixasDasPlataformas.iniciar", lambda self, *a, **k: None)
    monkeypatch.delenv("VAULT_ADDR", raising=False)
    monkeypatch.delenv("VAULT_URL", raising=False)
