"""Busca híbrida na legislação: BM25 e vetores fundidos por RRF, com reclassificação por cross-encoder.

1. BM25 (FTS5) acha a palavra exata da lei ("aviso prévio", "férias em dobro", "40%"); a busca vetorial (E5) acha o
   sentido ("posso vender parte das férias?" -> abono pecuniário). Cada uma traz ``CANDIDATOS`` trechos.
2. RRF (Reciprocal Rank Fusion, Cormack et al., 2009): nota = soma de 1/(60 + posição) nas duas listas. Funde pela
   posição, sem precisar calibrar a escala de notas tão diferentes.
3. Reclassificação: o cross-encoder lê a pergunta junto com cada um dos ``RECLASSIFICAR`` primeiros e reordena.

A pergunta passa pelo mascaramento de CPF, CNPJ, PIS e chave antes de virar vetor ou consulta (nada sai daqui: os modelos
rodam na própria máquina). Os modos existem para a avaliação comparar cada etapa (``avaliacao.py``); o modo padrão é o
que a avaliação mostrou ser o melhor.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from prometheus_client import Counter, Gauge, Histogram

from contabil_agente.documentos.validadores import mascarar_identificadores

from .embeddings import Embeddings, Reclassificador
from .indice import ErroDeIndice, Indice, TrechoIndexado
from .modelos import EMBEDDINGS, RECLASSIFICADOR, ErroDeModelo, garantir

logger = logging.getLogger(__name__)

# "vetor+reclassificacao" existe para a avaliação mostrar se o BM25 se paga: o cross-encoder lê só a lista dos vetores
MODOS = ("bm25", "vetor", "hibrido", "vetor+reclassificacao", "hibrido+reclassificacao")
MODO_PADRAO = "hibrido+reclassificacao"
RRF_K = 60
CANDIDATOS = 30
# Quantos candidatos da fusão o cross-encoder lê. Na calibração (avaliacao.yaml, 72 perguntas do corpus): com 20, recall@5 0,90
# e MRR 0,72; com 16 ou 12, o recall@5 perdia de 2 a 3 perguntas. Em CPU fraca, RAG_RECLASSIFICAR (menos candidatos) ou
# RAG_MODO=hibrido (sem reclassificar) trocam qualidade por tempo.
RECLASSIFICAR = 20
TAMANHO_MAXIMO_DA_PERGUNTA = 500
K_MAXIMO = 20  # a avaliação pede os 20 que o cross-encoder lê (recall@20); o chat e a API pedem no máximo 8

# Relevância pela nota do cross-encoder (pares de até 256 tokens, ver embeddings.TOKENS_DO_PAR), em dois níveis, calibrados
# só no conjunto de calibração (avaliacao.yaml, 72 perguntas do corpus e 14 de fora):
# - o melhor trecho precisa passar de LIMIAR_DE_RELEVANCIA, senão a busca responde "não encontrei". Isso recusa 10 das 14
#   perguntas fora do corpus e custa 6 das 72 do corpus (em 3 o 1º trecho estava errado; nas outras 3 estava certo, com
#   nota baixa). O sistema prefere dizer que não achou a citar um artigo que não responde;
# - passando o melhor, os outros entram se passarem de LIMIAR_DO_TRECHO: o artigo certo às vezes vem em 2º ou 3º lugar com
#   nota entre -3,5 e -3,0, e o piso antigo (-3,0) deixava 2 respostas sem ele. Com -3,5, o artigo certo chega ao modelo
#   em 62 das 72.
LIMIAR_DE_RELEVANCIA = -2.0
LIMIAR_DO_TRECHO = -3.5

BUSCAS = Counter("agente_rag_buscas_total", "Buscas na legislação (RAG), por modo e resultado", ["modo", "resultado"])
LATENCIA = Histogram("agente_rag_latencia_segundos", "Latência da busca na legislação, por etapa", ["etapa"],
                     buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10))
TRECHOS = Gauge("agente_rag_trechos_indexados", "Trechos de lei no índice carregado")


class ErroDeBusca(ValueError):
    """Pedido de busca inválido (pergunta vazia, modo ou fonte que não existe)."""


@dataclass(frozen=True)
class Resultado:
    trecho: TrechoIndexado
    nota: float  # a nota que definiu a ordem (RRF, cosseno, BM25 ou cross-encoder, conforme o modo)
    posicao_bm25: Optional[int] = None
    posicao_vetor: Optional[int] = None
    nota_reclassificacao: Optional[float] = None
    relevante: bool = True  # vai para o modelo (ver marcar_relevancia)


def marcar_relevancia(resultados: Sequence[Resultado]) -> List[Resultado]:
    """Com reclassificação, o melhor trecho decide se a busca achou alguma coisa e os outros precisam do piso; sem ela não há
    nota absoluta de relevância, e todos contam. ``resultados`` vem do melhor para o pior."""
    if not resultados or resultados[0].nota_reclassificacao is None:
        return list(resultados)
    achou = resultados[0].nota_reclassificacao >= LIMIAR_DE_RELEVANCIA
    return [replace(r, relevante=achou and (r.nota_reclassificacao or float("-inf")) >= LIMIAR_DO_TRECHO) for r in resultados]


@dataclass(frozen=True)
class Busca:
    pergunta: str  # já mascarada
    modo: str
    resultados: Tuple[Resultado, ...]
    tempos: Mapping[str, float] = field(default_factory=dict)  # segundos por etapa


def caminho_do_indice(env: Optional[Mapping[str, str]] = None) -> Path:
    """``RAG_INDICE``, ou ``<DATA_DIR>/rag/legislacao.sqlite``."""
    env = os.environ if env is None else env
    if (env.get("RAG_INDICE") or "").strip():
        return Path(env["RAG_INDICE"].strip())
    dados = (env.get("DATA_DIR") or "").strip()
    raiz = Path(dados) if dados else Path(__file__).resolve().parent.parent / "data"
    return raiz / "rag" / "legislacao.sqlite"


def legislacao_do_ambiente(env: Optional[Mapping[str, str]] = None) -> Optional["BaseLegislacao"]:
    """A base pronta para a API e o servidor MCP, ou ``None``. Índice, modelo ou configuração com problema desliga só a busca,
    com erro no log: o resto do sistema (cálculo, chat, documentos) continua no ar."""
    try:
        return BaseLegislacao.do_ambiente(env)
    except (ErroDeIndice, ErroDeModelo, ErroDeBusca, OSError) as exc:
        logger.error("Busca na legislação desligada: %s", exc)
        return None


def fundir_rrf(listas: Sequence[Sequence[int]], k: int = RRF_K) -> List[Tuple[int, float]]:
    """Reciprocal Rank Fusion: soma de 1/(k + posição) de cada id nas listas (posição começa em 1). Empate: menor id."""
    notas: Dict[int, float] = {}
    for lista in listas:
        for posicao, ident in enumerate(lista, 1):
            notas[ident] = notas.get(ident, 0.0) + 1.0 / (k + posicao)
    return sorted(notas.items(), key=lambda par: (-par[1], par[0]))


class BaseLegislacao:
    """O índice e os modelos, prontos para buscar. Os modelos só carregam na primeira busca (e uma vez só)."""

    def __init__(self, indice: Indice, embeddings: Optional[Embeddings] = None, reclassificador: Optional[Reclassificador] = None,
                 modo_padrao: str = MODO_PADRAO, raiz_dos_modelos: Optional[Path] = None, reclassificar: int = RECLASSIFICAR):
        if modo_padrao not in MODOS:
            raise ErroDeBusca(f"Modo desconhecido: {modo_padrao}.")
        if not 1 <= reclassificar <= CANDIDATOS * 2:
            raise ErroDeBusca(f"Reclassificar de 1 a {CANDIDATOS * 2} candidatos.")
        self.indice = indice
        self.modo_padrao = modo_padrao
        self.reclassificar = reclassificar
        self._embeddings = embeddings
        self._reclassificador = reclassificador
        self._raiz = raiz_dos_modelos
        self._trava = threading.Lock()
        self.fontes = {f["id"]: f for f in indice.meta.get("fontes", [])}
        TRECHOS.set(float(indice.meta.get("trechos", 0)))

    @classmethod
    def do_ambiente(cls, env: Optional[Mapping[str, str]] = None) -> Optional["BaseLegislacao"]:
        """A base configurada (índice em ``RAG_INDICE``, modelos em ``RAG_MODELOS_DIR``), ou ``None`` se não houver índice.

        Índice presente sem os modelos é erro de instalação: levanta ``ErroDeModelo`` em vez de ficar sem a busca calado.
        """
        env = os.environ if env is None else env
        caminho = caminho_do_indice(env)
        if not caminho.is_file():
            logger.info("Sem índice da legislação em %s: a ferramenta consultar_legislacao fica desligada.", caminho)
            return None
        from .modelos import pasta_de_modelos

        raiz = pasta_de_modelos(env)
        modo = (env.get("RAG_MODO") or MODO_PADRAO).strip()
        bruto = (env.get("RAG_RECLASSIFICAR") or "").strip()
        if bruto and not bruto.isdigit():
            raise ErroDeBusca(f"RAG_RECLASSIFICAR precisa ser um número inteiro: {bruto!r}.")
        garantir(EMBEDDINGS, raiz, baixar=False)
        if "reclassificacao" in modo:
            garantir(RECLASSIFICADOR, raiz, baixar=False)
        return cls(Indice(caminho), modo_padrao=modo, raiz_dos_modelos=raiz, reclassificar=int(bruto) if bruto else RECLASSIFICAR)

    @property
    def embeddings(self) -> Embeddings:
        if self._embeddings is None:
            with self._trava:
                if self._embeddings is None:
                    self._embeddings = Embeddings(self._raiz)
        return self._embeddings

    @property
    def reclassificador(self) -> Reclassificador:
        if self._reclassificador is None:
            with self._trava:
                if self._reclassificador is None:
                    self._reclassificador = Reclassificador(self._raiz)
        return self._reclassificador

    def aquecer(self) -> None:
        """Carrega os modelos agora (na subida do servidor), para a primeira pergunta não pagar esse tempo."""
        self.embeddings.pergunta("aquecimento")
        if "reclassificacao" in self.modo_padrao:
            self.reclassificador.pontuar("aquecimento", ["aquecimento"])

    def buscar(self, pergunta: str, k: int = 5, fonte: Optional[str] = None, modo: Optional[str] = None) -> Busca:
        modo = modo or self.modo_padrao
        if modo not in MODOS:
            raise ErroDeBusca(f"Modo desconhecido: {modo}. Use: {', '.join(MODOS)}.")
        if fonte is not None and fonte not in self.fontes:
            raise ErroDeBusca(f"Fonte desconhecida: {fonte}. Use: {', '.join(self.fontes)}.")
        texto, _ = mascarar_identificadores(" ".join((pergunta or "").split()))
        if not texto:
            raise ErroDeBusca("Pergunta vazia.")
        texto = texto[:TAMANHO_MAXIMO_DA_PERGUNTA]
        k = max(1, min(int(k), K_MAXIMO))
        tempos: Dict[str, float] = {}
        inicio = time.perf_counter()
        try:
            resultados = self._buscar(texto, k, fonte, modo, tempos)
        except ErroDeBusca:
            raise  # pedido inválido não é falha do sistema
        except Exception:
            # Toda outra falha conta para o alerta BuscaNaLegislacaoComErro: as exceções do ONNX Runtime e do tokenizers
            # herdam direto de Exception, e a do índice corrompido é sqlite3.DatabaseError (nenhuma é OSError ou RuntimeError).
            BUSCAS.labels(modo, "erro").inc()
            raise
        tempos["total"] = time.perf_counter() - inicio
        for etapa, segundos in tempos.items():
            LATENCIA.labels(etapa).observe(segundos)
        BUSCAS.labels(modo, "ok" if any(r.relevante for r in resultados) else "sem_resultado").inc()
        return Busca(texto, modo, tuple(resultados), tempos)

    def _buscar(self, texto: str, k: int, fonte: Optional[str], modo: str, tempos: Dict[str, float]) -> List[Resultado]:
        base, _, reclassifica = modo.partition("+")  # "vetor+reclassificacao" -> ("vetor", "reclassificacao")
        lexica: List[Tuple[int, float]] = []
        semantica: List[Tuple[int, float]] = []
        if base != "vetor":
            t = time.perf_counter()
            lexica = self.indice.bm25(texto, CANDIDATOS, fonte)
            tempos["bm25"] = time.perf_counter() - t
        if base != "bm25":
            t = time.perf_counter()
            vetor = self.embeddings.pergunta(texto)
            semantica = self.indice.vetorial(vetor, CANDIDATOS, fonte)
            tempos["vetor"] = time.perf_counter() - t

        pos_bm25 = {i: p for p, (i, _) in enumerate(lexica, 1)}
        pos_vetor = {i: p for p, (i, _) in enumerate(semantica, 1)}
        if base == "bm25":
            ordem = lexica
        elif base == "vetor":
            ordem = semantica
        else:
            ordem = fundir_rrf([[i for i, _ in lexica], [i for i, _ in semantica]])

        notas_reclassificacao: Dict[int, float] = {}
        if reclassifica and ordem:
            t = time.perf_counter()
            candidatos = [i for i, _ in ordem[:self.reclassificar]]
            trechos = self.indice.trechos(candidatos)
            notas = self.reclassificador.pontuar(texto, [f"{trechos[i].contexto}\n{trechos[i].texto}" for i in candidatos])
            notas_reclassificacao = dict(zip(candidatos, notas))
            ordem = sorted(notas_reclassificacao.items(), key=lambda par: (-par[1], par[0]))
            tempos["reclassificacao"] = time.perf_counter() - t

        escolhidos = ordem[:k]
        trechos = self.indice.trechos([i for i, _ in escolhidos])
        return marcar_relevancia([Resultado(trechos[i], float(nota), pos_bm25.get(i), pos_vetor.get(i), notas_reclassificacao.get(i))
                                  for i, nota in escolhidos if i in trechos])
