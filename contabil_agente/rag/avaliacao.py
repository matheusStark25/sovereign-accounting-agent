"""Avaliação da busca: recall@k, MRR@10 e latência em cada modo (BM25, vetor, híbrido e híbrido com reclassificação).

O acerto é no nível do artigo: a pergunta acertou no top-k se algum dos k trechos for de um dos artigos esperados (um
artigo longo vira vários trechos, e qualquer um deles leva à citação certa). ``conferir_gabarito`` garante que cada
artigo esperado existe no corpus e contém a evidência.

São dois conjuntos de perguntas (``CONJUNTOS``):
- calibração (``avaliacao.yaml``): onde os limiares de relevância, o ``RECLASSIFICAR`` e o modo padrão foram escolhidos.
  Os números dele são otimistas por construção;
- separado (``avaliacao_separada.yaml``): escrito depois, com os parâmetros congelados, em artigos que não aparecem na
  calibração, e nunca usado para ajustar nada. É ele que diz quanto do calibrado vale para perguntas novas.

As perguntas sem resposta no corpus medem a abstenção: com a reclassificação, a nota do melhor trecho de uma pergunta
fora do corpus fica abaixo de ``LIMIAR_DE_RELEVANCIA``, e a ferramenta avisa que não achou em vez de citar um artigo que
não responde (ver ``limiar_sugerido``).
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import yaml

from .busca import MODOS, BaseLegislacao, Busca
from .corpus import LeiExtraida

CAMINHO_DAS_PERGUNTAS = Path(__file__).resolve().parent / "avaliacao.yaml"
CAMINHO_DO_CONJUNTO_SEPARADO = Path(__file__).resolve().parent / "avaliacao_separada.yaml"
CONJUNTOS = {"calibracao": CAMINHO_DAS_PERGUNTAS, "separado": CAMINHO_DO_CONJUNTO_SEPARADO}
TITULOS = {"calibracao": "Conjunto de calibração (avaliacao.yaml): os parâmetros foram escolhidos nele",
           "separado": "Conjunto separado (avaliacao_separada.yaml): nunca usado para ajustar nada"}
# recall@20 é o da lista que o cross-encoder lê (RECLASSIFICAR = 20): é nele que se vê se a fusão traz mais que uma busca só
KS = (1, 3, 5, 10, 20)


@dataclass(frozen=True)
class Pergunta:
    pergunta: str
    esperado: Tuple[Tuple[str, str], ...] = ()  # (fonte, artigo); vazio = fora do corpus
    evidencia: str = ""

    @property
    def tem_resposta(self) -> bool:
        return bool(self.esperado)


@dataclass
class ResultadoDoModo:
    modo: str
    recall: Dict[int, float]
    mrr: float
    latencia_ms_p50: float
    latencia_ms_p95: float
    perguntas: int
    falhas: List[Dict[str, object]] = field(default_factory=list)  # pergunta, esperado e o que veio no top-3
    notas_com_resposta: List[float] = field(default_factory=list)  # nota do 1º trecho (só com reclassificação)
    notas_sem_resposta: List[float] = field(default_factory=list)
    # o que o modelo de fato recebe: só os trechos relevantes entre os 5 primeiros (abaixo do limiar, nada vai)
    recall_relevante_5: float = 0.0
    respondidas: int = 0  # perguntas com resposta no corpus em que algum trecho passou do limiar
    recusadas_fora_do_corpus: int = 0  # perguntas fora do corpus em que nenhum trecho passou (a busca disse que não achou)
    fora_do_corpus: int = 0


def carregar_perguntas(caminho: Path = CAMINHO_DAS_PERGUNTAS) -> List[Pergunta]:
    with open(caminho, encoding="utf-8") as f:
        bruto = yaml.safe_load(f) or {}
    perguntas = []
    for item in bruto.get("perguntas") or []:
        esperado = tuple(tuple(str(e).split(":", 1)) for e in item.get("esperado") or ())
        if any(len(e) != 2 for e in esperado):
            raise ValueError(f"esperado no formato fonte:artigo: {item!r}")
        perguntas.append(Pergunta(str(item["pergunta"]), esperado, str(item.get("evidencia") or "")))
    return perguntas


def _normal(texto: str) -> str:
    return " ".join(texto.split()).casefold()


def conferir_gabarito(perguntas: Iterable[Pergunta], leis: Sequence[LeiExtraida]) -> List[str]:
    """Problemas do gabarito: artigo esperado que não existe no corpus, ou evidência que não está no texto dele."""
    artigos = {(l.fonte.id, a.numero): _normal(" ".join(d.texto for d in a.dispositivos)) for l in leis for a in l.artigos}
    problemas = []
    for p in perguntas:
        if not p.tem_resposta:
            continue
        faltando = [f"{f}:{a}" for f, a in p.esperado if (f, a) not in artigos]
        if faltando:
            problemas.append(f"{p.pergunta!r}: artigo fora do corpus {faltando}")
        elif not p.evidencia or not any(_normal(p.evidencia) in artigos[e] for e in p.esperado):
            problemas.append(f"{p.pergunta!r}: a evidência {p.evidencia!r} não está no artigo esperado")
    return problemas


def _percentil(valores: Sequence[float], q: float) -> float:
    ordenados = sorted(valores)
    if not ordenados:
        return 0.0
    posicao = (len(ordenados) - 1) * q
    baixo, alto = math.floor(posicao), math.ceil(posicao)
    return ordenados[baixo] + (ordenados[alto] - ordenados[baixo]) * (posicao - baixo)


def medir(perguntas: Sequence[Pergunta], buscas: Sequence[Busca], modo: str, tempos_ms: Sequence[float]) -> ResultadoDoModo:
    """As métricas de um modo a partir das buscas já feitas (uma por pergunta, na mesma ordem) e das latências medidas."""
    com_resposta = [p for p in perguntas if p.tem_resposta]
    acertos = {k: 0 for k in KS}
    reciprocos: List[float] = []
    tempos = list(tempos_ms)
    resultado = ResultadoDoModo(modo, {}, 0.0, 0.0, 0.0, len(com_resposta), fora_do_corpus=len(perguntas) - len(com_resposta))
    acertos_relevantes = 0
    for p, busca in zip(perguntas, buscas):
        nota = busca.resultados[0].nota_reclassificacao if busca.resultados else None
        relevantes = [r for r in busca.resultados[:5] if r.relevante]
        if not p.tem_resposta:
            resultado.recusadas_fora_do_corpus += not relevantes
            if nota is not None:
                resultado.notas_sem_resposta.append(nota)
            continue
        if nota is not None:
            resultado.notas_com_resposta.append(nota)
        esperado = set(p.esperado)
        resultado.respondidas += bool(relevantes)
        acertos_relevantes += any((r.trecho.fonte, r.trecho.artigo) in esperado for r in relevantes)
        posicao = next((i for i, r in enumerate(busca.resultados, 1) if (r.trecho.fonte, r.trecho.artigo) in esperado), None)
        for k in KS:
            acertos[k] += posicao is not None and posicao <= k
        reciprocos.append(1.0 / posicao if posicao and posicao <= 10 else 0.0)  # MRR@10: depois da 10ª posição não conta
        if posicao is None or posicao > 5:
            resultado.falhas.append({"pergunta": p.pergunta, "esperado": [f"{f}:{a}" for f, a in p.esperado], "posicao": posicao,
                                     "veio": [r.trecho.citacao for r in busca.resultados[:3]]})
    n = max(1, len(com_resposta))
    resultado.recall = {k: acertos[k] / n for k in KS}
    resultado.mrr = sum(reciprocos) / n
    resultado.recall_relevante_5 = acertos_relevantes / n
    resultado.latencia_ms_p50 = _percentil(tempos, 0.50)
    resultado.latencia_ms_p95 = _percentil(tempos, 0.95)
    return resultado


def avaliar(base: BaseLegislacao, perguntas: Optional[Sequence[Pergunta]] = None, modos: Sequence[str] = MODOS,
            repeticoes: int = 1) -> Dict[str, ResultadoDoModo]:
    """Todas as perguntas em todos os modos, com o protocolo da tabela do README: aquece os modelos (a latência não conta o
    carregamento), intercala os modos pergunta a pergunta (o ruído da máquina pesa igual em todos), faz ``repeticoes``
    voltas e tira a latência (p50, p95) de todas as medidas; a qualidade sai da primeira volta (a busca é determinística)."""
    perguntas = list(perguntas if perguntas is not None else carregar_perguntas())
    base.aquecer()
    buscas: Dict[str, List[Busca]] = {modo: [] for modo in modos}
    tempos: Dict[str, List[float]] = {modo: [] for modo in modos}
    for volta in range(max(1, repeticoes)):
        for p in perguntas:
            for modo in modos:
                busca = base.buscar(p.pergunta, k=max(KS), modo=modo)
                tempos[modo].append(busca.tempos["total"] * 1000)
                if volta == 0:
                    buscas[modo].append(busca)
    return {modo: medir(perguntas, buscas[modo], modo, tempos[modo]) for modo in modos}


def limiar_sugerido(resultado: ResultadoDoModo) -> Optional[float]:
    """Ponto médio entre a menor nota de pergunta com resposta e a maior de pergunta fora do corpus, se elas se separam."""
    if not resultado.notas_com_resposta or not resultado.notas_sem_resposta:
        return None
    menor, maior = min(resultado.notas_com_resposta), max(resultado.notas_sem_resposta)
    return (menor + maior) / 2 if menor > maior else None


NOMES_DOS_MODOS = {"bm25": "BM25 (FTS5)", "vetor": "Vetores (E5)", "hibrido": "Híbrido (RRF)",
                   "vetor+reclassificacao": "Vetores + reclassificação", "hibrido+reclassificacao": "Híbrido + reclassificação"}


def tabela_markdown(resultados: Dict[str, ResultadoDoModo]) -> str:
    from .busca import MODO_PADRAO

    linhas = ["| Modo | " + " | ".join(f"recall@{k}" for k in KS) + " | MRR@10 | latência p50 | latência p95 |",
              "|---|" + "---|" * (len(KS) + 3)]
    for modo, r in resultados.items():
        nome = NOMES_DOS_MODOS.get(modo, modo) + (" (padrão)" if modo == MODO_PADRAO else "")
        linhas.append(f"| {nome} | " + " | ".join(f"{r.recall[k]:.2f}" for k in KS)
                      + f" | {r.mrr:.2f} | {r.latencia_ms_p50:.0f} ms | {r.latencia_ms_p95:.0f} ms |")
    com = resultados.get(MODO_PADRAO)
    if com is not None:
        linhas.append("")
        linhas.append(f"Abstenção (nota do cross-encoder abaixo do limiar): {com.recusadas_fora_do_corpus} de {com.fora_do_corpus} perguntas "
                      f"fora do corpus sem trecho; {com.respondidas} de {com.perguntas} perguntas do corpus com trecho; o artigo certo "
                      f"entre os trechos que chegam ao modelo em {com.recall_relevante_5:.2f} delas.")
    return "\n".join(linhas)


def resumo(resultados: Dict[str, ResultadoDoModo]) -> Dict[str, object]:
    """O modo padrão em números: recall, MRR, latência e a separação das notas do cross-encoder entre perguntas com e sem
    resposta no corpus (o que ``avaliar-legislacao --detalhes`` mostra)."""
    from .busca import MODO_PADRAO

    r = resultados.get(MODO_PADRAO) or next(iter(resultados.values()))
    return {"modo": r.modo, "perguntas": r.perguntas,
            "metricas": {"recall_at_1": round(r.recall[1], 4), "recall_at_5": round(r.recall[5], 4), "mrr_at_10": round(r.mrr, 4)},
            "latencia_ms": {"p50": round(r.latencia_ms_p50, 1), "p95": round(r.latencia_ms_p95, 1)},
            "separacao": {"menor_nota_com_resposta": min(r.notas_com_resposta, default=None),
                          "maior_nota_sem_resposta": max(r.notas_sem_resposta, default=None),
                          "mediana_com_resposta": statistics.median(r.notas_com_resposta) if r.notas_com_resposta else None}}
