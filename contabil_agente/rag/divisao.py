"""Divisão das leis em trechos para o índice, seguindo a estrutura da lei (nunca no meio de um dispositivo).

Cada artigo vira um ou mais trechos. A unidade é o caput (com os seus incisos e alíneas) ou um parágrafo (idem); unidades
seguidas se juntam até ``LIMITE_DE_CARACTERES``, e uma unidade maior que isso se divide entre incisos (ou entre frases,
se um dispositivo sozinho passar do limite). Assim a citação de cada trecho é exata: "CLT, art. 130" quando o trecho é o
artigo inteiro, "CLT, art. 477, §§ 6º a 10" quando é parte dele.

O texto que vai para a busca leva um cabeçalho com a lei, a hierarquia (capítulo, seção) e a citação; o trecho que só
tem parágrafos leva também o começo do caput, que diz do que o artigo trata. A pessoa vê só o texto da lei.

CPF, CNPJ, PIS e chave de acesso válidos são trocados por ``[CPF]``, ``[CNPJ]``... antes de qualquer coisa ser indexada
(texto de lei não costuma ter, mas o índice nunca guarda um identificador pessoal).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Sequence, Tuple
from urllib.parse import quote

from contabil_agente.documentos.validadores import mascarar_identificadores

from .corpus import LeiExtraida
from .planalto import Artigo, Dispositivo

LIMITE_DE_CARACTERES = 1200  # ~300 tokens: cabe com folga nos 512 do modelo, junto com o cabeçalho
CONTEXTO_DO_CAPUT = 220  # caracteres do caput repetidos no texto de busca dos trechos que só têm parágrafos
VERSAO_DA_DIVISAO = 1


@dataclass(frozen=True)
class Trecho:
    chave: str  # "clt:477:2" (fonte, artigo, parte)
    fonte: str
    sigla: str
    artigo: str
    citacao: str  # "CLT, art. 477, §§ 6º a 10"
    url: str  # com a âncora do artigo, quando a página tem
    hierarquia: Tuple[str, ...]
    texto: str  # o texto da lei, como a pessoa lê
    contexto: str  # cabeçalho que só entra na busca
    identificadores_mascarados: int = 0

    @property
    def texto_para_busca(self) -> str:
        return f"{self.contexto}\n{self.texto}"


def parametros() -> dict:
    """O que define a divisão: entra no identificador do índice."""
    return {"versao": VERSAO_DA_DIVISAO, "limite": LIMITE_DE_CARACTERES, "contexto_do_caput": CONTEXTO_DO_CAPUT}


def _unidades(artigo: Artigo) -> List[List[Dispositivo]]:
    unidades: List[List[Dispositivo]] = [[]]
    for d in artigo.dispositivos:
        if d.tipo == "paragrafo" and unidades[-1]:
            unidades.append([])
        unidades[-1].append(d)
    return [u for u in unidades if u]


def _tamanho(dispositivos: Sequence[Dispositivo]) -> int:
    return sum(len(d.texto) + 1 for d in dispositivos)


def _frases(d: Dispositivo, limite: int) -> List[Dispositivo]:
    """Um dispositivo maior que o limite, dividido entre frases (ou entre palavras, se uma frase passar do limite)."""
    partes: List[str] = []
    atual = ""
    for frase in re.split(r"(?<=[.;:])\s+", d.texto):
        while len(frase) > limite:  # frase gigante (tabela colada num parágrafo, por exemplo): corta em espaço
            corte = frase.rfind(" ", 0, limite)
            corte = corte if corte > limite // 2 else limite
            if atual:
                partes.append(atual)
                atual = ""
            partes.append(frase[:corte].strip())
            frase = frase[corte:].strip()
        if atual and len(atual) + 1 + len(frase) > limite:
            partes.append(atual)
            atual = frase
        else:
            atual = f"{atual} {frase}".strip()
    if atual:
        partes.append(atual)
    return [Dispositivo(d.tipo, d.rotulo, p) for p in partes]


def _quebrar(unidade: List[Dispositivo], limite: int) -> List[List[Dispositivo]]:
    if _tamanho(unidade) <= limite:
        return [unidade]
    pedacos: List[List[Dispositivo]] = [[]]
    for d in unidade:
        for parte in (_frases(d, limite) if len(d.texto) > limite else [d]):
            if pedacos[-1] and _tamanho(pedacos[-1]) + len(parte.texto) + 1 > limite:
                pedacos.append([])
            pedacos[-1].append(parte)
    return [p for p in pedacos if p]


def _rotulo_da_unidade(unidade: Sequence[Dispositivo]) -> str:
    primeiro = unidade[0]
    return "caput" if primeiro.tipo == "caput" else primeiro.rotulo if primeiro.tipo == "paragrafo" else "caput"


def _citacao(sigla: str, artigo: Artigo, rotulos: List[str], artigo_inteiro: bool) -> str:
    base = f"{sigla}, {artigo.rotulo[0].lower()}{artigo.rotulo[1:]}"  # "CLT, art. 130"
    if artigo_inteiro:
        return base
    tem_caput = "caput" in rotulos
    paragrafos = [r for r in rotulos if r != "caput"]
    partes = []
    if tem_caput:
        partes.append("caput")
    if paragrafos:
        if paragrafos == ["Parágrafo único"]:
            partes.append("parágrafo único")
        elif len(paragrafos) == 1:
            partes.append(paragrafos[0])
        else:
            nums = [p.replace("§ ", "") for p in paragrafos]
            ligacao = " e " if len(nums) == 2 else " a "
            partes.append(f"§§ {nums[0]}{ligacao}{nums[-1]}")
    return f"{base}, " + " e ".join(partes)


def _cabecalho(lei: LeiExtraida, artigo: Artigo, citacao: str) -> str:
    hierarquia = " > ".join(artigo.hierarquia[-3:])
    return f"{lei.fonte.nome}. {hierarquia + '. ' if hierarquia else ''}{citacao}."


def dividir_artigo(lei: LeiExtraida, artigo: Artigo, limite: int = LIMITE_DE_CARACTERES) -> List[Trecho]:
    pedacos: List[Tuple[str, List[Dispositivo]]] = []
    for unidade in _unidades(artigo):
        rotulo = _rotulo_da_unidade(unidade)
        pedacos += [(rotulo, p) for p in _quebrar(unidade, limite)]
    grupos: List[List[Tuple[str, List[Dispositivo]]]] = [[]]
    for rotulo, dispositivos in pedacos:
        if grupos[-1] and sum(_tamanho(d) for _, d in grupos[-1]) + _tamanho(dispositivos) > limite:
            grupos.append([])
        grupos[-1].append((rotulo, dispositivos))

    caput = next((d.texto for d in artigo.dispositivos if d.tipo == "caput"), "")
    url = lei.fonte.url + (f"#{quote(artigo.ancora, safe='')}" if artigo.ancora else "")
    trechos = []
    for i, grupo in enumerate(grupos, 1):
        rotulos = list(dict.fromkeys(r for r, _ in grupo))
        citacao = _citacao(lei.fonte.sigla, artigo, rotulos, artigo_inteiro=len(grupos) == 1)
        texto, mascarados = mascarar_identificadores("\n".join(d.texto for _, ds in grupo for d in ds))
        contexto = _cabecalho(lei, artigo, citacao)
        if "caput" not in rotulos and caput:  # só parágrafos: o começo do caput diz do que o artigo trata
            corte = caput.rfind(" ", 0, CONTEXTO_DO_CAPUT)
            inicio = caput if len(caput) <= CONTEXTO_DO_CAPUT else caput[:corte if corte > CONTEXTO_DO_CAPUT // 2 else CONTEXTO_DO_CAPUT] + "…"
            contexto += f" {inicio}"
        contexto, mascarados_no_contexto = mascarar_identificadores(contexto)
        trechos.append(Trecho(f"{lei.fonte.id}:{artigo.numero}:{i}", lei.fonte.id, lei.fonte.sigla, artigo.numero, citacao, url,
                              artigo.hierarquia, texto, contexto, mascarados + mascarados_no_contexto))
    return trechos


def dividir(leis: Sequence[LeiExtraida], limite: int = LIMITE_DE_CARACTERES) -> List[Trecho]:
    """Todos os trechos do corpus, na ordem das leis e dos artigos (a mesma entrada dá sempre a mesma saída)."""
    return [t for lei in leis for artigo in lei.artigos for t in dividir_artigo(lei, artigo, limite)]
