"""Busca híbrida nas 12 leis de verdade: fusão RRF, modos, filtros, pergunta mascarada, métricas e a ligação com o ambiente."""

import logging
import sqlite3

import pytest
from onnxruntime.capi.onnxruntime_pybind11_state import Fail
from prometheus_client import REGISTRY

from contabil_agente.rag import busca as modulo
from contabil_agente.rag.busca import MODOS, BaseLegislacao, ErroDeBusca, Resultado, fundir_rrf, legislacao_do_ambiente, marcar_relevancia
from contabil_agente.rag.indice import TrechoIndexado
from contabil_agente.rag.modelos import ErroDeModelo
from contabil_agente.tests import rag_comum


def test_rrf_soma_o_inverso_da_posicao_e_desempata_pelo_id():
    fundido = fundir_rrf([[1, 2, 3], [3, 1, 4]], k=60)
    assert [i for i, _ in fundido] == [1, 3, 2, 4]
    assert fundido[0][1] == pytest.approx(1 / 61 + 1 / 62) and fundido[-1][1] == pytest.approx(1 / 63)
    assert [i for i, _ in fundir_rrf([[7], [5]])] == [5, 7]  # mesma nota: menor id primeiro (ordem estável)


def test_cada_modo_traz_o_artigo_das_ferias(base_legislacao):
    for modo in MODOS:
        busca = base_legislacao.buscar("quantos dias de férias depois de um ano de trabalho", k=5, modo=modo)
        assert busca.modo == modo and len(busca.resultados) == 5
        assert any((r.trecho.fonte, r.trecho.artigo) == ("clt", "130") for r in busca.resultados), modo
        assert busca.tempos["total"] > 0


def test_vetor_com_reclassificacao_nao_usa_o_bm25(base_legislacao):
    busca = base_legislacao.buscar("quantos dias de férias depois de um ano de trabalho", modo="vetor+reclassificacao")
    assert "bm25" not in busca.tempos and {"vetor", "reclassificacao", "total"} <= set(busca.tempos)
    assert all(r.posicao_bm25 is None and r.posicao_vetor is not None and r.nota_reclassificacao is not None for r in busca.resultados)


def test_o_modo_padrao_reclassifica_e_cita_com_link(base_legislacao):
    busca = base_legislacao.buscar("qual o prazo para pagar as verbas da rescisão?")
    primeiro = busca.resultados[0]
    assert busca.modo == "hibrido+reclassificacao" and primeiro.nota_reclassificacao is not None
    assert primeiro.trecho.citacao.startswith("CLT, art. 477") and primeiro.trecho.url.startswith("https://www.planalto.gov.br/")
    assert {"bm25", "vetor", "reclassificacao", "total"} <= set(busca.tempos)


def test_filtro_por_lei_e_limites_de_k(base_legislacao):
    busca = base_legislacao.buscar("multa", k=50, fonte="lei-9430-1996", modo="hibrido")
    assert len(busca.resultados) == modulo.K_MAXIMO == 20 and {r.trecho.fonte for r in busca.resultados} == {"lei-9430-1996"}
    assert len(base_legislacao.buscar("multa", k=0, modo="bm25").resultados) == 1


def test_pergunta_vazia_modo_ou_lei_inexistente_sao_recusados(base_legislacao):
    for kwargs in ({"pergunta": "   "}, {"pergunta": "férias", "modo": "magico"}, {"pergunta": "férias", "fonte": "lei-que-nao-existe"}):
        with pytest.raises(ErroDeBusca):
            base_legislacao.buscar(**kwargs)


def test_cpf_da_pergunta_e_mascarado_antes_de_virar_vetor_ou_consulta(base_legislacao):
    busca = base_legislacao.buscar("o empregado do CPF 529.982.247-25 tem direito a quantos dias de férias?", modo="hibrido")
    assert "529.982.247-25" not in busca.pergunta and "[CPF]" in busca.pergunta


def test_metricas_de_busca_e_latencia_vao_para_o_prometheus(base_legislacao):
    def valor(nome, rotulos):
        return REGISTRY.get_sample_value(nome, rotulos) or 0.0

    antes = valor("agente_rag_buscas_total", {"modo": "bm25", "resultado": "ok"})
    latencias = valor("agente_rag_latencia_segundos_count", {"etapa": "total"})
    base_legislacao.buscar("aviso prévio proporcional", modo="bm25")
    assert valor("agente_rag_buscas_total", {"modo": "bm25", "resultado": "ok"}) == antes + 1
    assert valor("agente_rag_latencia_segundos_count", {"etapa": "total"}) == latencias + 1
    BaseLegislacao(base_legislacao.indice)  # o índice carregado publica quantos trechos tem
    assert valor("agente_rag_trechos_indexados", {}) == base_legislacao.indice.meta["trechos"]


def _erros(modo):
    return REGISTRY.get_sample_value("agente_rag_buscas_total", {"modo": modo, "resultado": "erro"}) or 0.0


@pytest.mark.parametrize("erro", [Fail("falha no ONNX Runtime"), sqlite3.DatabaseError("database disk image is malformed"),
                                  Exception("falha do tokenizers")], ids=["onnxruntime", "sqlite", "tokenizers"])
def test_toda_falha_real_da_busca_conta_para_o_alerta(base_legislacao, monkeypatch, erro):
    """As classes que o ONNX Runtime, o SQLite e o tokenizers levantam de verdade. Nenhuma é OSError ou RuntimeError: contar só
    essas deixava o alerta BuscaNaLegislacaoComErro calado justamente nas falhas reais."""
    def quebrar(*_args, **_kwargs):
        raise erro

    antes = _erros(base_legislacao.modo_padrao)
    monkeypatch.setattr(base_legislacao, "_buscar", quebrar)
    with pytest.raises(type(erro)):
        base_legislacao.buscar("férias")
    assert _erros(base_legislacao.modo_padrao) == antes + 1


def test_pedido_invalido_nao_conta_como_falha_do_sistema(base_legislacao, monkeypatch):
    antes = _erros(base_legislacao.modo_padrao)
    with pytest.raises(ErroDeBusca):
        base_legislacao.buscar("férias", fonte="lei-que-nao-existe")

    def recusar(*_args, **_kwargs):
        raise ErroDeBusca("pedido que a busca não aceita")

    monkeypatch.setattr(base_legislacao, "_buscar", recusar)
    with pytest.raises(ErroDeBusca):
        base_legislacao.buscar("férias")
    assert _erros(base_legislacao.modo_padrao) == antes


def test_o_melhor_trecho_decide_se_achou_e_os_outros_precisam_do_piso():
    trecho = TrechoIndexado(1, "k", "clt", "CLT", "1", "CLT, art. 1º", "https://www.planalto.gov.br/x", "", "t", "c")

    def com_notas(*notas):
        return [r.relevante for r in marcar_relevancia([Resultado(trecho, n, nota_reclassificacao=n) for n in notas])]

    limiar, piso = modulo.LIMIAR_DE_RELEVANCIA, modulo.LIMIAR_DO_TRECHO
    assert com_notas(limiar, limiar - 0.5, piso, piso - 0.01) == [True, True, True, False]  # o melhor passou: o resto, pelo piso
    assert com_notas(limiar - 0.01, piso + 0.5) == [False, False]  # o melhor não passou: a busca não achou nada
    assert all(r.relevante for r in marcar_relevancia([Resultado(trecho, 0.5), Resultado(trecho, 0.1)]))  # sem reclassificação
    assert marcar_relevancia([]) == []


def test_sem_indice_a_busca_fica_desligada_e_indice_sem_modelos_e_erro_de_instalacao(tmp_path, caplog):
    assert BaseLegislacao.do_ambiente({"RAG_INDICE": str(tmp_path / "nao-existe.sqlite")}) is None
    ambiente = {"RAG_INDICE": str(rag_comum.indice_completo()), "RAG_MODELOS_DIR": str(tmp_path / "vazia")}
    with pytest.raises(ErroDeModelo):
        BaseLegislacao.do_ambiente(ambiente)
    with caplog.at_level(logging.ERROR):
        assert legislacao_do_ambiente(ambiente) is None
    assert "Busca na legislação desligada" in caplog.text


def test_indice_e_modelos_do_ambiente_montam_a_base_pronta():
    from contabil_agente.rag.modelos import pasta_de_modelos

    ambiente = {"RAG_INDICE": str(rag_comum.indice_completo()), "RAG_MODELOS_DIR": str(pasta_de_modelos()), "RAG_MODO": "hibrido"}
    base = BaseLegislacao.do_ambiente(ambiente)
    assert base.modo_padrao == "hibrido" and len(base.fontes) == 12
    assert base.buscar("teletrabalho").resultados[0].trecho.fonte == "clt"
