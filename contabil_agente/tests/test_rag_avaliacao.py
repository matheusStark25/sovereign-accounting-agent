"""Portão de qualidade da busca na legislação, nos dois conjuntos de perguntas: se o recall@5, o MRR ou a abstenção do modo
padrão caírem abaixo do medido, o CI falha.

- Calibração (``avaliacao.yaml``, 72 perguntas do corpus e 14 de fora): onde os limiares, o corte dos pares em 256 tokens,
  o ``RECLASSIFICAR`` e o modo padrão foram escolhidos. As comparações entre etapas valem aqui.
- Separado (``avaliacao_separada.yaml``, 24 + 6): escrito com a configuração congelada, rodado uma vez em 26/11/2026 e
  nunca usado para ajustar nada. Aqui só há pisos, e o SHA-256 do arquivo é conferido: mudar uma pergunta reprova o build.

Os pisos ficam ``FOLGA`` (2) perguntas abaixo do medido em cada conjunto: uma de folga e uma pelo processador. Os modelos em
int8 arredondam um pouco diferente em outra CPU, e quase empates trocam de lugar: no runner do GitHub (CI 45917631281, em
27/11/2026), o padrão deu 19 de 24 no separado e MRR 0,67, contra 20 e 0,684 na máquina do autor. Com uma pergunta só de
folga, o CI ficava exatamente no piso. Os pisos comparam contagens inteiras, nunca o float da fração (ver ``_quantas``).
No GitHub Actions, as duas tabelas vão para o resumo da execução e viram uma anotação pública, passe ou falhe o teste. O
portão roda nas duas arquiteturas (x86_64 e aarch64, a do servidor da demonstração), com os mesmos pisos, e a tabela e a
anotação dizem em qual processador foram medidas.
"""

import hashlib
import os
import platform
import subprocess
import sys
import textwrap
from fractions import Fraction

import pytest

from contabil_agente.rag import avaliacao
from contabil_agente.rag.busca import MODO_PADRAO, MODOS
from contabil_agente.rag.corpus import carregar_corpus
from contabil_agente.tests import rag_comum

# Medido em 26/11/2026 (protocolo de 3 voltas, Ryzen 3 3200G parado), modo padrão (híbrido + reclassificação):
# - calibração: recall@5 65/72, MRR@10 0,725; 10 de 14 fora do corpus recusadas; 66 de 72 com trecho; artigo certo chega
#   ao modelo em 62 de 72;
# - separado: recall@5 20/24, MRR@10 0,684; 4 de 6 recusadas; 20 de 24 com trecho; artigo certo chega em 18 de 24.
MEDIDO = {
    "calibracao": {"acertos_5": 65, "mrr": 0.7247, "recusadas": 10, "respondidas": 66, "relevante": 62, "perguntas": 72, "fora": 14},
    "separado": {"acertos_5": 20, "mrr": 0.684, "recusadas": 4, "respondidas": 20, "relevante": 18, "perguntas": 24, "fora": 6},
}
FOLGA = 2  # perguntas: uma de folga e uma pela diferença de processador (ver o topo do arquivo)
TETO_LATENCIA_P95_MS = 20_000  # folga larga: pega erro grosseiro (modelo recarregado a cada busca), não a CPU do runner


@pytest.fixture(scope="module", params=list(avaliacao.CONJUNTOS))
def conjunto(request):
    return request.param


@pytest.fixture(scope="module")
def perguntas(conjunto):
    return avaliacao.carregar_perguntas(avaliacao.CONJUNTOS[conjunto])


@pytest.fixture(scope="module")
def resultados(request, base_legislacao, conjunto, perguntas):
    medidos = avaliacao.avaliar(base_legislacao, perguntas, MODOS)
    resumo = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumo:
        with open(resumo, "a", encoding="utf-8") as f:
            f.write(f"### Busca na legislação: {avaliacao.TITULOS[conjunto]} ({platform.machine()})\n\n{avaliacao.tabela_markdown(medidos)}\n\n")
        padrao = medidos[MODO_PADRAO]
        aviso = (f"::notice title=Busca na legislação ({conjunto} em {platform.machine()})::recall@5 {padrao.recall[5]:.2f} "
                 f"({_quantas(padrao.recall[5], padrao.perguntas)} de {padrao.perguntas}), MRR@10 {padrao.mrr:.3f}, "
                 f"p50 {padrao.latencia_ms_p50:.0f} ms, p95 {padrao.latencia_ms_p95:.0f} ms")
        # numa linha só dela: no modo -q, o write_line saía colado nos pontos de progresso e o GitHub não lia o comando
        rag_comum.anunciar(request.config, aviso)
    return medidos


def test_gabarito_confere_com_o_texto_da_lei(conjunto, perguntas):
    assert avaliacao.conferir_gabarito(perguntas, carregar_corpus()) == []
    com_resposta = [p for p in perguntas if p.tem_resposta]
    assert (len(com_resposta), len(perguntas) - len(com_resposta)) == (MEDIDO[conjunto]["perguntas"], MEDIDO[conjunto]["fora"])
    assert len({p.pergunta for p in perguntas}) == len(perguntas)  # sem pergunta repetida


# O SHA-256 registrado antes da execução única (26/11/2026 19:27:53). Mudar uma pergunta do conjunto separado reprova o
# build: um conjunto novo precisa de registro novo, com a configuração congelada, e de uma execução única nova.
SHA256_DO_CONJUNTO_SEPARADO = "2179bc553abca16b00da886ac0c602b221bd736267fcdaa214f2383130d4ee37"


def test_o_conjunto_separado_e_o_registrado_antes_da_execucao():
    conteudo = avaliacao.CAMINHO_DO_CONJUNTO_SEPARADO.read_bytes().replace(b"\r\n", b"\n")  # o mesmo em qualquer checkout
    assert hashlib.sha256(conteudo).hexdigest() == SHA256_DO_CONJUNTO_SEPARADO


def test_o_conjunto_separado_nao_repete_pergunta_nem_artigo_da_calibracao():
    calibracao = avaliacao.carregar_perguntas(avaliacao.CAMINHO_DAS_PERGUNTAS)
    separado = avaliacao.carregar_perguntas(avaliacao.CAMINHO_DO_CONJUNTO_SEPARADO)
    assert not {p.pergunta for p in separado} & {p.pergunta for p in calibracao}
    assert not {e for p in separado for e in p.esperado} & {e for p in calibracao for e in p.esperado}


def _quantas(fracao, perguntas):
    """Quantas perguntas uma fração (acertos / perguntas) representa. O piso compara contagens, não floats: 19/24 em float
    fica um tiquinho abaixo da fração exata, e o piso de 19 de 24 reprovava quem acertou 19 (CI 45917631281)."""
    return round(fracao * perguntas)


def test_o_piso_compara_contagens_e_nao_o_float_da_fracao():
    assert 19 / 24 < Fraction(19, 24) and 64 / 72 < Fraction(64, 72)  # por que comparar o float com a fração exata falhava
    assert _quantas(19 / 24, 24) == 19 and _quantas(64 / 72, 72) == 64 and _quantas(61 / 72, 72) == 61
    # no limite passa, uma abaixo reprova: o runner do GitHub (19 de 24) fica uma pergunta acima do piso do separado
    piso = MEDIDO["separado"]["acertos_5"] - FOLGA
    assert _quantas(piso / 24, 24) >= piso and not _quantas((piso - 1) / 24, 24) >= piso and 19 > piso


def test_portao_do_modo_padrao(conjunto, resultados):
    medido, padrao = MEDIDO[conjunto], resultados[MODO_PADRAO]
    tabela = avaliacao.tabela_markdown(resultados)
    assert _quantas(padrao.recall[5], medido["perguntas"]) >= medido["acertos_5"] - FOLGA, tabela
    assert padrao.mrr >= medido["mrr"] - FOLGA / medido["perguntas"], tabela
    assert padrao.latencia_ms_p95 < TETO_LATENCIA_P95_MS


def test_fora_do_corpus_a_busca_diz_que_nao_achou_e_o_artigo_certo_chega_ao_modelo(conjunto, resultados):
    """A abstenção e o que chega ao modelo, com ``FOLGA`` perguntas abaixo do medido (ver MEDIDO e o topo do arquivo)."""
    medido, padrao = MEDIDO[conjunto], resultados[MODO_PADRAO]
    assert padrao.recusadas_fora_do_corpus >= medido["recusadas"] - FOLGA
    assert padrao.respondidas >= medido["respondidas"] - FOLGA
    assert _quantas(padrao.recall_relevante_5, medido["perguntas"]) >= medido["relevante"] - FOLGA


def test_cada_etapa_paga_o_que_custa_na_calibracao(conjunto, resultados):
    """Só o que a medição mostra, e só na calibração (no conjunto separado, o que der é publicado como deu):

    - a reclassificação melhora o recall@5 e o MRR sobre o híbrido;
    - nos 20 trechos que o cross-encoder lê (recall@20), o híbrido acha pelo menos o que os vetores acham sozinhos.

    O que a medição NÃO mostra fica fora daqui: que o BM25 se paga (nos 20, híbrido e vetores empatam), ou que o híbrido
    com reclassificação ganha de vetores com reclassificação (empatam, com uma pergunta de diferença para cada lado).
    """
    if conjunto != "calibracao":
        pytest.skip("comparações entre etapas: só no conjunto de calibração")
    hibrido, final = resultados["hibrido"], resultados[MODO_PADRAO]
    assert final.recall[5] > hibrido.recall[5] and final.mrr > hibrido.mrr
    assert hibrido.recall[20] >= resultados["vetor"].recall[20]


def test_o_aviso_do_portao_sai_numa_linha_so_dele_depois_dos_pontos_de_progresso(tmp_path):
    """O ``::notice`` só vira anotação se começar a linha. Um pytest de dentro, em ``-q`` como o do CI, roda dois testes
    antes (os pontos de progresso) e depois a fixture que anuncia. A linha tem de sair inteira. Antes do conserto ela saía
    colada nos pontos (``..::notice``), como no log do CI 46984140147."""
    teste = tmp_path / "test_aviso.py"
    teste.write_text(textwrap.dedent('''
        import pytest
        from contabil_agente.tests.rag_comum import anunciar

        def test_antes_1():
            pass

        def test_antes_2():
            pass

        @pytest.fixture(scope="module")
        def tabela(request):
            anunciar(request.config, "::notice title=Busca (teste em x86_64)::recall@5 0.90 (65 de 72)")
            return 1

        def test_passa(tabela):
            assert tabela == 1
    '''), encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(teste)],
                       cwd=rag_comum.RAIZ, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "::notice title=Busca (teste em x86_64)::recall@5 0.90 (65 de 72)" in r.stdout.splitlines(), r.stdout


def test_percentil_interpolado():
    assert avaliacao._percentil([10, 20, 30, 40], 0.5) == 25 and avaliacao._percentil([5], 0.95) == 5 and avaliacao._percentil([], 0.5) == 0
