"""Do corpus ao índice: carrega as leis, divide em trechos, separa os suspeitos, gera os vetores e grava o SQLite."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from . import divisao
from .corpus import PASTA_CORPUS, LeiExtraida, carregar_corpus, impressao_do_corpus
from .embeddings import Embeddings
from .indice import FORMATO, construir, identificador, separar_quarentena
from .modelos import EMBEDDINGS, Modelo
from .texto import VERSAO_DOS_TERMOS

logger = logging.getLogger(__name__)


def metadados(leis: Sequence[LeiExtraida], modelo: Modelo = EMBEDDINGS) -> Dict[str, Any]:
    """O que define o índice (e a procedência de cada lei), antes de qualquer vetor ser calculado."""
    return {
        "corpus": impressao_do_corpus(leis),
        "modelo": modelo.impressao,
        "modelo_nome": f"{modelo.repositorio}@{modelo.revisao}",
        "divisao": divisao.parametros(),
        "fontes": [{"id": l.fonte.id, "sigla": l.fonte.sigla, "nome": l.fonte.nome, "url": l.fonte.url,
                    "consultado_em": l.consultado_em, "artigos": len(l.artigos)} for l in leis],
    }


def identificador_esperado(leis: Sequence[LeiExtraida], modelo: Modelo = EMBEDDINGS) -> str:
    """O identificador que o índice deste corpus com este modelo vai ter (sem construir nada)."""
    return identificador({**metadados(leis, modelo), "formato": FORMATO, "termos": VERSAO_DOS_TERMOS})


def indexar(caminho: Path, pasta_corpus: Path = PASTA_CORPUS, embeddings: Optional[Embeddings] = None,
            raiz_dos_modelos: Optional[Path] = None, baixar_modelos: bool = True) -> Dict[str, Any]:
    """Constrói o índice em ``caminho`` a partir do corpus versionado. Devolve os metadados gravados (com o identificador)."""
    inicio = time.perf_counter()
    leis = carregar_corpus(pasta_corpus)
    trechos = divisao.dividir(leis)
    aceitos, quarentena = separar_quarentena(trechos)
    for suspeito in quarentena:
        logger.warning("Trecho em quarentena (não indexado): %s (%s)", suspeito["citacao"], ", ".join(suspeito["motivos"]))
    modelo = embeddings or Embeddings(raiz_dos_modelos, baixar=baixar_modelos)
    vetores = modelo.trechos([t.texto_para_busca for t in aceitos])
    meta = {**metadados(leis, modelo.modelo), "quarentena": quarentena,
            "identificadores_mascarados": sum(t.identificadores_mascarados for t in trechos)}
    meta = construir(caminho, aceitos, vetores, meta)
    logger.info("Índice %s: %d trechos de %d leis em %.1f s", meta["indice_id"][:12], len(aceitos), len(leis), time.perf_counter() - inicio)
    return meta
