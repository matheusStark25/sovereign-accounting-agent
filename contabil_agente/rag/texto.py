"""Termos para o BM25: minúsculas, sem palavras vazias, com o radical em português (Snowball) e sem acento.

"Férias vencidas" e "ferias vencida" viram os mesmos termos ("feri venc"), no texto da lei e na pergunta. Números ficam
(o "40" da multa do FGTS, o "130" do artigo).
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import List

import snowballstemmer

VERSAO_DOS_TERMOS = 1  # muda quando a regra dos termos muda (palavras vazias, radical): o índice precisa ser refeito
_PALAVRA = re.compile(r"[a-zà-öø-ÿ]+|\d+")
# palavras vazias do português (sem acento, comparadas depois de tirar o acento da palavra)
PALAVRAS_VAZIAS = frozenset("""
a ao aos aquela aquelas aquele aqueles aquilo as ate com como contra da das de dela delas dele deles depois do dos e ela
elas ele eles em entre era eram essa essas esse esses esta estao estas este estes eu foi foram ha isso isto ja la lhe lhes
mais mas me mesma mesmo meu minha muito na nas nao nem no nos nossa nosso num numa o os ou para pela pelas pelo pelos por
qual quais quando que quem se sem ser seu seus so sua suas tambem te tem ter teu tua um uma umas uns voce voces vos
eh qto quanto quantos quanta quantas sobre algum alguma alguns algumas cada outro outra outros outras todo toda todos todas
""".split())


def sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))


@lru_cache(maxsize=1)
def _radical():
    return snowballstemmer.stemmer("portuguese")


def termos(texto: str) -> List[str]:
    """Os termos de ``texto`` para o índice BM25 (na ordem em que aparecem, com repetição)."""
    radical = _radical()
    saida: List[str] = []
    for palavra in _PALAVRA.findall((texto or "").lower()):
        if palavra.isdigit():
            saida.append(palavra.lstrip("0") or "0")
            continue
        simples = sem_acento(palavra)
        if len(simples) < 2 or simples in PALAVRAS_VAZIAS:
            continue
        saida.append(sem_acento(radical.stemWord(palavra)))
    return saida


def consulta_fts(texto: str, maximo: int = 32) -> str:
    """A consulta do FTS5: os termos distintos, cada um entre aspas, ligados por OR.

    Entre aspas, nada do que a pessoa escreve vira operador do FTS5 (NEAR, AND, ``*``, ``:``). Termos só têm letras de a
    a z e dígitos, então não há aspas para escapar. Vazio quando não sobra termo (só palavras vazias).
    """
    distintos = list(dict.fromkeys(termos(texto)))[:maximo]
    return " OR ".join(f'"{t}"' for t in distintos)
