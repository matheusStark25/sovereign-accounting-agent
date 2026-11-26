"""Conferência das citações da resposta: todo artigo citado precisa ter vindo de uma ferramenta nesta conversa.

O modelo pode lembrar um número de artigo "de cabeça" e errar. Aqui, cada citação de artigo da resposta é comparada com o
que apareceu nos resultados das ferramentas desta resposta (os trechos da ``consultar_legislacao`` e as normas que as outras
ferramentas trazem, como a da tabela do IRRF ou a base legal das verbas da rescisão):

- com a lei junto ("(CLT, art. 130)", "art. 130 da CLT", "Lei 8.036/1990, art. 18"), o par lei + artigo precisa ter vindo de
  uma ferramenta. O artigo certo de outra lei ganha o aviso, e também a lei que não está na base;
- sem a lei ("art. 130"), vale o número: basta o artigo ter aparecido em alguma ferramenta.

Os nomes de cada lei saem de ``corpus/fontes.yaml``: a sigla, o número com e sem "nº", o ano com 2 ou 4 dígitos, o ato
citado no nome (a CLT também é o Decreto-Lei 5.452/1943) e os apelidos por extenso. Norma fora da base (outra lei, um
decreto, a Constituição) é reconhecida pelo tipo e pelo número, para conferir o que outra ferramenta trouxe.

Este módulo não importa nada da busca: o chat usa a conferência mesmo sem o índice instalado.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

import yaml

from contabil_agente.security.injecao import AVISO_REMOVIDO

MANIFESTO = Path(__file__).resolve().parent / "corpus" / "fontes.yaml"

AVISO_SEM_FONTE = ("Atenção: {quais} {verbo} da legislação consultada pelo sistema nesta resposta; confira na fonte oficial "
                   "antes de usar.")
# campos de resultado que não são evidência: o eco da pergunta (o modelo poderia "citar" o artigo que ele mesmo perguntou) e
# as instruções (o exemplo de citação "(CLT, art. 130)" não prova que o art. 130 veio)
_NAO_E_FONTE = frozenset({"pergunta_buscada", "como_citar", "observacao", "base", "aviso_do_sistema"})

# ----------------------------------------------------------------------------- reconhecimento
# Os padrões rodam na resposta da IA e no resultado das ferramentas, textos que um usuário pode influenciar. Por isso nenhum
# tem retrocesso explosivo (ReDoS): todo espaço é possessivo (``\s*+``), o separador é "espaços e no máximo uma vírgula"
# sem duas formas de casar o mesmo texto, e as repetições são possessivas. Os testes passam entradas adversárias de 100 mil
# caracteres e exigem menos de 200 ms em cada.
_SEPARADOR = r"\s*+(?:,\s*+)?"
_NUMERO_DO_ARTIGO = r"(\d{1,4}(?:\.\d{3})?)(?:\s?[º°o](?![A-Za-zÀ-ÿ]))?(?:\s?-\s?([A-Z])(?![A-Za-zÀ-ÿ]))?"
_ARTIGO = re.compile(r"\b(arts?\.|artigos?)\s*+" + _NUMERO_DO_ARTIGO, re.IGNORECASE)
# o resto de uma lista ("arts. 477 e 478", "arts. 129 a 145"): casado de uma vez, e os números tirados com findall
_NUMERO_SEM_GRUPOS = _NUMERO_DO_ARTIGO.replace(r"(\d{1,4}", r"(?:\d{1,4}").replace(r"([A-Z])", r"[A-Z]")
_RESTO_DA_LISTA = re.compile(r"(?:\s*+(?:,|e|a|até)\s*+" + _NUMERO_SEM_GRUPOS + r")*+", re.IGNORECASE)
_NUMEROS_DA_LISTA = re.compile(r"\s*+(?:,|e|a|até)\s*+" + _NUMERO_DO_ARTIGO, re.IGNORECASE)
# entre o artigo e a lei: "art. 18, § 1º, da Lei 8.036", "art. 7º, XVII, da CF", "art. 484-A, I, a, da CLT"
_QUALIFICADOR = (r"§§?\s*+\d+[º°o]?(?:\s*+(?:,|e)\s*+\d+[º°o]?)*+|par[áa]grafo\s++[úu]nico|p\.\s?u\.|caput"
                 r"|incisos?\s++(?-i:[IVXLC]+)(?:\s*+(?:,|e)\s*+(?-i:[IVXLC]+))*+|(?-i:[IVXLC]+)\b"
                 r"|al[íi]neas?\s++[\"“']?(?-i:[a-z])[\"”']?|(?-i:[a-z])(?=\s*+,)")
_ATE_A_LEI = re.compile(r"(?:" + _SEPARADOR + r"(?:" + _QUALIFICADOR + r"))*+" + _SEPARADOR + r"d[oa]s?\s++", re.IGNORECASE)
_ANTES_DO_ARTIGO = re.compile(r"[\s,(]{0,4}")  # "CLT, art. 130", "(CLT, art. 130)", "CLT art. 137"
_MAXIMO_ANTES_DO_ARTIGO = 4
_LEI_NUMERADA = (
    r"(?P<tipo>lei\s++complementar|decreto[\s-]++lei|decreto|lei|(?-i:LC|DL))\.?\s*+(?:n[º°o.]{1,2}\s*+|número\s++)?"
    r"(?P<num>\d{1,3}(?:\.\d{3}){1,2}|\d{1,6})(?!\.?\d)"  # lei tem até 6 dígitos: número gigante não vira int enorme
    r"(?:\s*+/\s*+(?P<ano>\d{4}|\d{2})(?!\d)"
    r"|,?\s++de\s++(?:\d{1,2}[º°o]?\s++de\s++[a-zç]++\s++de\s++)?(?P<ano_extenso>\d{4})(?!\d))?"
)
_CONSTITUICAO = r"(?-i:\bCF(?:/88)?\b)|(?-i:Constituição)(?:\s++Federal)?"
_TIPOS = {"lei complementar": "lc", "lc": "lc", "decreto-lei": "decreto-lei", "decreto lei": "decreto-lei", "dl": "decreto-lei",
          "decreto": "decreto", "lei": "lei"}
_NOMES_DOS_TIPOS = {"lc": "LC", "decreto-lei": "Decreto-Lei", "decreto": "Decreto", "lei": "Lei"}


@dataclass(frozen=True)
class Norma:
    chave: str  # o id do corpus ("clt", "lei-8036-1990") ou, fora da base, tipo e número ("lei:7418", "cf")
    rotulo: str  # como aparece no aviso: "CLT", "Lei 8.036/1990", "Lei 7.418/1985"
    na_base: bool


@dataclass(frozen=True)
class Citacao:
    artigo: str  # "130", "484-A"
    norma: Optional[Norma] = None  # None: a resposta citou só o número

    @property
    def rotulo(self) -> str:
        return f"{self.norma.rotulo}, art. {self.artigo}" if self.norma else f"art. {self.artigo}"


def _ano(bruto: Optional[str]) -> Optional[int]:
    if not bruto:
        return None
    ano = int(bruto)
    return ano if ano >= 100 else (1900 + ano if ano >= 30 else 2000 + ano)


def _com_pontos(numero: str) -> str:
    return f"{int(numero):,}".replace(",", ".")


@dataclass
class _Normas:
    """Os nomes das leis da base (de ``fontes.yaml``) e o reconhecedor de menções a normas num texto."""

    numeradas: Dict[Tuple[str, str], Tuple[Norma, Optional[int]]] = field(default_factory=dict)  # (tipo, número) -> (norma, ano)
    nomes: Dict[str, Norma] = field(default_factory=dict)  # sigla ou apelido (como escrito) -> norma
    padrao: Optional["re.Pattern[str]"] = None

    def montar(self) -> "_Normas":
        nomes = sorted(self.nomes, key=len, reverse=True)
        siglas = [re.escape(n) for n in nomes if n.isupper()]
        apelidos = [re.escape(n).replace(r"\ ", r"\s++") for n in nomes if not n.isupper()]
        partes = [_LEI_NUMERADA, _CONSTITUICAO]
        if siglas:
            partes.append(r"(?-i:\b(?:" + "|".join(siglas) + r")\b)")
        if apelidos:
            partes.append(r"\b(?:" + "|".join(apelidos) + r")\b")
        # toda menção começa no início de uma palavra: o \b descarta de cara as outras posições do texto
        self.padrao = re.compile(r"\b(?:" + "|".join(f"(?:{p})" for p in partes) + ")", re.IGNORECASE)
        return self

    def norma(self, m: "re.Match[str]") -> Norma:
        if m.group("num"):
            tipo = _TIPOS[" ".join(m.group("tipo").lower().replace("-", " ").split()).replace("decreto lei", "decreto-lei")]
            numero = m.group("num").replace(".", "")
            ano = _ano(m.group("ano") or m.group("ano_extenso"))
            na_base = self.numeradas.get((tipo, numero))
            if na_base and (ano is None or na_base[1] is None or ano == na_base[1]):
                return na_base[0]
            rotulo = f"{_NOMES_DOS_TIPOS[tipo]} {_com_pontos(numero)}" + (f"/{ano}" if ano else "")
            return Norma(f"{tipo}:{numero}" + (f"/{ano}" if na_base and ano else ""), rotulo, False)
        texto = " ".join(m.group(0).split())
        if texto in self.nomes:
            return self.nomes[texto]
        for nome, norma in self.nomes.items():  # apelido escrito com outra caixa ("consolidação das leis do trabalho")
            if nome.lower() == texto.lower():
                return norma
        return Norma("cf", "CF", False)  # o que sobra do padrão é a Constituição

    def mencoes(self, texto: str) -> List[Tuple[int, int, Norma]]:
        assert self.padrao is not None
        return [(m.start(), m.end(), self.norma(m)) for m in self.padrao.finditer(texto)]


@lru_cache(maxsize=1)
def normas_da_base(manifesto: Path = MANIFESTO) -> _Normas:
    with open(manifesto, encoding="utf-8") as f:
        fontes = (yaml.safe_load(f) or {}).get("fontes") or []
    normas = _Normas()
    padrao = re.compile(_LEI_NUMERADA, re.IGNORECASE)
    for fonte in fontes:
        norma = Norma(str(fonte["id"]), str(fonte["sigla"]), True)
        for texto in (str(fonte["sigla"]), str(fonte.get("nome") or "")):
            for m in padrao.finditer(texto):  # "Lei 8.036/1990", "Lei nº 13.709, de 14 de agosto de 2018", "Decreto-Lei nº 5.452..."
                tipo = _TIPOS[" ".join(m.group("tipo").lower().replace("-", " ").split()).replace("decreto lei", "decreto-lei")]
                normas.numeradas.setdefault((tipo, m.group("num").replace(".", "")), (norma, _ano(m.group("ano") or m.group("ano_extenso"))))
        if not padrao.search(str(fonte["sigla"])):  # sigla sem número: "CLT", "LGPD"
            normas.nomes[str(fonte["sigla"])] = norma
        for apelido in fonte.get("apelidos") or []:
            normas.nomes[" ".join(str(apelido).split())] = norma
    return normas.montar()


def citacoes(texto: str, normas: Optional[_Normas] = None) -> List[Citacao]:
    """As citações de artigo em ``texto`` (sem repetição), cada uma com a norma quando ela vem junto (antes ou depois)."""
    texto = texto or ""
    normas = normas or normas_da_base()
    mencoes = normas.mencoes(texto)  # em ordem e sem sobreposição: os fins também crescem
    por_inicio = {inicio: norma for inicio, _, norma in mencoes}
    fins = [termino for _, termino, _ in mencoes]
    achadas: Dict[Tuple[str, Optional[Norma]], None] = {}  # sem repetição, na ordem em que aparecem
    for m in _ARTIGO.finditer(texto):
        numeros = [m.group(2, 3)]
        fim = m.end()
        if m.group(1).lower() in ("arts.", "artigos"):
            resto = _RESTO_DA_LISTA.match(texto, fim)
            if resto is not None and resto.end() > fim:
                numeros += _NUMEROS_DA_LISTA.findall(texto, fim, resto.end())
                fim = resto.end()
        norma = None
        depois = _ATE_A_LEI.match(texto, fim)
        if depois is not None and depois.end() in por_inicio:
            norma = por_inicio[depois.end()]
        else:  # só a última menção que termina antes do artigo pode estar colada nele ("CLT, art. 130")
            i = bisect_right(fins, m.start()) - 1
            if i >= 0 and m.start() - fins[i] <= _MAXIMO_ANTES_DO_ARTIGO and _ANTES_DO_ARTIGO.fullmatch(texto, fins[i], m.start()):
                norma = mencoes[i][2]
        for numero, letra in numeros:
            artigo = numero.replace(".", "").lstrip("0") or "0"
            achadas[(artigo + (f"-{letra.upper()}" if letra else ""), norma)] = None
    return [Citacao(artigo, norma) for artigo, norma in achadas]


def artigos_citados(texto: str) -> Set[str]:
    """Os números de artigo citados em ``texto``, normalizados: "art. 1º" -> "1", "art. 484-A" -> "484-A"."""
    return {c.artigo for c in citacoes(texto)}


# ----------------------------------------------------------------------------- evidência das ferramentas
def evidencia(resultado: object) -> object:
    """O que conta como fonte de artigo num resultado de ferramenta: o conteúdo devolvido, sem o eco, sem as instruções e sem
    o trecho que a blindagem retirou (o modelo não leu o texto dele, então a citação não tem lastro)."""
    if isinstance(resultado, dict):
        return {k: evidencia(v) for k, v in resultado.items() if k not in _NAO_E_FONTE}
    if isinstance(resultado, list):
        return [evidencia(v) for v in resultado if not (isinstance(v, dict) and v.get("texto") == AVISO_REMOVIDO)]
    return resultado


@dataclass
class Evidencias:
    """Os artigos que as ferramentas trouxeram nesta resposta: os pares (norma, artigo) e, para a citação sem a lei, os números."""

    pares: Set[Tuple[str, str]] = field(default_factory=set)
    numeros: Set[str] = field(default_factory=set)

    def acrescentar(self, texto: str) -> None:
        for c in citacoes(texto):
            self.numeros.add(c.artigo)
            if c.norma is not None:
                self.pares.add((c.norma.chave, c.artigo))

    def sustenta(self, c: Citacao) -> bool:
        return (c.norma.chave, c.artigo) in self.pares if c.norma is not None else c.artigo in self.numeros


# ----------------------------------------------------------------------------- conferência
def _ordem(c: Citacao) -> Tuple[int, str, str]:
    base, _, sufixo = c.artigo.partition("-")
    return (int(base) if base.isdigit() else 0, sufixo, c.norma.rotulo if c.norma else "")


def _rotulo(sem_fonte: List[Citacao]) -> str:
    if all(c.norma is None for c in sem_fonte):  # só números: "a citação do art. 7", "as citações dos arts. 7 e 8"
        artigos = [c.artigo for c in sem_fonte]
        if len(artigos) == 1:
            return f"a citação do art. {artigos[0]}"
        return "as citações dos arts. " + ", ".join(artigos[:-1]) + f" e {artigos[-1]}"
    rotulos = [f"“{c.rotulo}”" for c in sem_fonte]
    if len(rotulos) == 1:
        return f"a citação {rotulos[0]}"
    return "as citações " + ", ".join(rotulos[:-1]) + f" e {rotulos[-1]}"


def conferir_citacoes(resposta: str, consultados: Iterable[Dict[str, str]], evidencias: Evidencias) -> Tuple[str, List[Dict[str, object]], List[str]]:
    """A resposta (com aviso, se citou artigo sem fonte), as fontes consultadas (com ``citada``) e as citações sem fonte
    ("7" para o artigo citado sem a lei; "Lei 8.036/1990, art. 18" com ela)."""
    citadas = citacoes(resposta)
    sem_fonte: List[Citacao] = []
    for c in sorted(set(citadas), key=_ordem):
        if not evidencias.sustenta(c):
            sem_fonte.append(c)
    if sem_fonte:
        verbo = "não veio" if len(sem_fonte) == 1 else "não vieram"
        resposta = f"{resposta.rstrip()}\n\n{AVISO_SEM_FONTE.format(quais=_rotulo(sem_fonte), verbo=verbo)}"
    pares_citados = {(c.norma.chave, c.artigo) for c in citadas if c.norma is not None}
    numeros_citados = {c.artigo for c in citadas if c.norma is None}
    fontes: List[Dict[str, object]] = []
    vistas = set()
    for item in consultados:
        citacao = str(item.get("citacao") or "")
        if not citacao or citacao in vistas:
            continue
        vistas.add(citacao)
        propria = citacoes(citacao)
        citada = any((c.norma is not None and (c.norma.chave, c.artigo) in pares_citados) or c.artigo in numeros_citados for c in propria)
        fontes.append({"citacao": citacao, "link": str(item.get("link") or ""), "citada": citada})
    return resposta, fontes, [c.artigo if c.norma is None else c.rotulo for c in sem_fonte]
