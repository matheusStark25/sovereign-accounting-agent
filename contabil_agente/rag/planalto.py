"""Leitura das leis publicadas no planalto.gov.br: só o texto em vigor, artigo por artigo, com a estrutura da lei.

O planalto publica o texto compilado com a redação antiga riscada (``<strike>``, ``<s>`` ou ``text-decoration:
line-through``) antes da redação nova, e notas como "(Redação dada pela Lei nº 13.467, de 2017)". Aqui:

- o texto riscado sai inteiro: o índice nunca cita uma redação revogada;
- as notas de alteração saem do texto, e o dispositivo que só tinha a nota ("(Revogado)", "(VETADO)") some;
- cada artigo guarda a âncora da página (``art130``), o que permite citar com link direto;
- títulos, capítulos e seções viram a hierarquia do artigo (contexto para a busca e para a citação);
- linhas de tabela (como a tabela progressiva do IRRF) ficam como "célula | célula | célula".

A leitura para na assinatura da lei, no aviso "Este texto não substitui o publicado no DOU" ou no primeiro anexo: os
anexos ficam de fora.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterator, List, Optional, Set, Tuple

import lxml.html

# ----------------------------------------------------------------------------- texto
_ESPACOS = re.compile(r"[ \t\r\n\f\v  -   　]+")
_INVISIVEIS = re.compile("[­​-‍⁠﻿]")

# Notas do planalto sobre a história do dispositivo: sempre entre parênteses e começando por uma destas palavras (às vezes
# depois de "Parágrafo único", "Inciso", "Alínea"...). Um parêntese de texto de lei ("(trinta) dias", "(Lei de
# Arbitragem)") não começa assim.
_VERBOS_DE_NOTA = (
    r"reda[çc][ãa]o|inclu[íi]d[oa]s?|inclus[ãa]o|acrescid[oa]s?|acrescentad[oa]s?|renumerad[oa]s?|revogad[oa]s?|vide\b|"
    r"vig[êe]ncia|produ[çc][ãa]o de efeitos?|regulamento|regulamenta[çc][ãa]o|promulga[çc][ãa]o|express[ãa]o|vetad[oa]s?|"
    r"declarad[oa]s?|suspens[oa]s?|execu[çc][ãa]o suspensa|restabelecid[oa]s?|restaurad[oa]s?|retificad[oa]s?|"
    r"convertid[oa]s?|mantid[oa]s?|partes? mantid|revigorad[oa]s?|repristinad[oa]s?|suprimid[oa]s?|transformad[oa]s?|"
    r"efic[áa]cia|sem efic[áa]cia|em vigor|fica sem efeito|valores e al[íi]quotas|(?:vide )?adi[n ]|vide adc"
)
_ABRE_NOTA = rf"\(\s*(?:(?:par[áa]grafo|inciso|al[íi]nea|artigo|item|caput)s?\s+(?:[úu]nico\s+|\d+[º°o]?\s+)?)?(?:{_VERBOS_DE_NOTA})"
_NOTA = re.compile(_ABRE_NOTA + r"[^()]*(?:\([^()]*\)[^()]*)*\)", re.IGNORECASE)
# nota que abre e não fecha no mesmo parágrafo (na página, o ")" ficou fora do link da nota)
_NOTA_ABERTA = re.compile(_ABRE_NOTA + r"[^()]*$", re.IGNORECASE)
# link de nota sem parênteses no fim do dispositivo ("... desta Lei. Produção de efeitos"); "Da Vigência" (nome de
# capítulo) não é nota
_NOTA_NO_FIM = re.compile(r"(?<![Dd][aoe] )(?<![Dd][ao]s )\b(?:Produ[çc][ãa]o de efeitos?|Vig[êe]ncia(?: encerrada)?|Regulamento|Mensagem de veto)$")
# pedaço de nota que ficou sozinho num parágrafo (a abertura do parêntese estava no texto riscado, por exemplo)
_FRAGMENTO_DE_NOTA = re.compile(
    r"^[,(\s]*(?:com\s+)?(?:vig[êe]ncia|produ[çc][ãa]o de efeitos?|regulamento|texto compilado|mensagem de veto|vide\b|"
    r"suprimid|restaurad|revogad|inclu[íi]d|acrescentad|reda[çc][ãa]o dada|convers[ãa]o da medida)",
    re.IGNORECASE,
)
_ORDINAL = r"(?:\s?[º°o](?![A-Za-zÀ-ÿ]))?"
_ART = re.compile(rf"^Art(?:igo)?\s*\.{{0,2}}\s*(\d{{1,4}}(?:\.\d{{3}})*){_ORDINAL}(?:\s?-([A-Z]{{1,3}})(?![A-Za-zÀ-ÿ]))?\s*[.\-–—:]?\s*(.*)$")
_PAR = re.compile(rf"^§\s*(\d{{1,3}}){_ORDINAL}(?:-([A-Z]{{1,2}})(?![A-Za-zÀ-ÿ]))?\s*[.\-–—:]?\s*(.*)$")
_PAR_UNICO = re.compile(r"^Par[áa]grafo\s+[úu]nico\s*[.\-–—:]?\s*(.*)$", re.IGNORECASE)
_INCISO = re.compile(r"^([IVXLCDM]{1,7})(?:-([A-Z]))?\s*[-–—]\s*(.*)$")
_ALINEA = re.compile(r"^([a-z]{1,2})\)\s*(.*)$")
_DIVISAO = re.compile(
    r"^(PARTE|LIVRO|T[ÍI]TULO|CAP[ÍI]TULO|SE[ÇC][ÃA]O|SUBSE[ÇC][ÃA]O)\s+"
    r"([IVXLCDM]+(?:-[A-Z])?|[ÚU]NIC[OA]|\d+|ESPECIAL|GERAL|PRELIMINAR)\b\s*[.\-–—:]?\s*(.*)$",
    re.IGNORECASE,
)
_NIVEIS = {"parte": 0, "livro": 1, "titulo": 2, "capitulo": 3, "secao": 4, "subsecao": 5}
_NIVEL_SEM_ROTULO = 6  # nome de seção em maiúsculas que aparece sem "Seção" antes
_ROTULOS_DIVISAO = {"parte": "Parte", "livro": "Livro", "titulo": "Título", "capitulo": "Capítulo", "secao": "Seção", "subsecao": "Subseção"}
_NOME_DE_DIVISAO = re.compile(r"^(?:D[AO]S?|DE|DISPOSI[ÇC][ÕO]ES)\s+[A-ZÀ-Ý]")
_ASSINATURA = re.compile(r"^(Bras[íi]lia|Rio de Janeiro|Capital Federal)\s*,.*\b(1[89]|20)\d{2}\b.*(Independ[êe]ncia|Rep[úu]blica)", re.IGNORECASE)
_NOMES_QUE_ASSINAM = re.compile(r"^(?:[A-ZÀ-Ý][A-ZÀ-Ý.]+\s+){1,6}[A-ZÀ-Ý][A-ZÀ-Ý.]+\s+[A-ZÀ-Ý][a-zà-ÿ]+(?:\s+[A-Za-zÀ-ÿ.]+)*$")
_FIM_DA_LEI = re.compile(r"^Este texto n[ãa]o substitui", re.IGNORECASE)
_ANEXO = re.compile(r"^ANEXOS?(?:\s+[IVXLC]+)?\b")  # em maiúsculas, no começo do parágrafo: o título do anexo
_SEM_CONTEUDO = re.compile(r"^[\s.;:,\-–—()]*$")
_SO_ROTULO = re.compile(r"^(?:[IVXLCDM]{1,7}|[a-z])[.)]?$")  # o rótulo sobrou sozinho: o texto do dispositivo estava riscado


def _sem_acento(texto: str) -> str:
    return texto.translate(str.maketrans("ÁÀÂÃÉÊÍÓÔÕÚÇáàâãéêíóôõúç", "AAAAEEIOOOUCaaaaeeiooouc"))


def limpar_texto(texto: str, aparar_traco: bool = True) -> str:
    """Espaços simples, sem invisíveis e sem as notas de alteração do planalto.

    ``aparar_traco``: tira o traço que sobra no fim quando a nota saiu ("texto -"); numa célula de tabela o "-" é o valor.
    """
    t = _ESPACOS.sub(" ", _INVISIVEIS.sub("", texto)).strip()
    anterior = None
    while anterior != t:  # notas encaixadas ou seguidas: "(Vide Lei nº 1, de 2000) (Vigência)"
        anterior, t = t, _NOTA_NO_FIM.sub("", _NOTA_ABERTA.sub("", _NOTA.sub(" ", t))).strip()
    t = _ESPACOS.sub(" ", t).strip()
    t = re.sub(r"\s+([.,;:])", r"\1", t)
    return t.rstrip(" -–—") if aparar_traco and t.endswith(("-", "–", "—")) else t


def decodificar(conteudo: bytes, content_type: Optional[str] = None) -> str:
    """Texto da página. O planalto publica quase tudo em windows-1252, às vezes sem declarar."""
    if conteudo.startswith(b"\xef\xbb\xbf"):
        return conteudo[3:].decode("utf-8", errors="replace")
    charset = None
    if content_type:
        m = re.search(r"charset=[\"']?([\w-]+)", content_type, re.IGNORECASE)
        charset = m.group(1) if m else None
    if not charset:
        m = re.search(rb"<meta[^>]+charset\s*=\s*[\"']?([\w-]+)", conteudo[:8192], re.IGNORECASE)
        charset = m.group(1).decode("ascii", errors="ignore") if m else None
    charset = (charset or "windows-1252").lower()
    if charset in ("iso-8859-1", "iso8859-1", "latin-1", "latin1", "us-ascii", "ascii"):
        charset = "windows-1252"  # o padrão do HTML trata esses rótulos como windows-1252
    try:
        return conteudo.decode(charset)
    except (LookupError, UnicodeDecodeError):
        return conteudo.decode("windows-1252", errors="replace")


# ----------------------------------------------------------------------------- estrutura
@dataclass(frozen=True)
class Dispositivo:
    tipo: str  # caput | paragrafo | inciso | alinea | tabela | texto
    rotulo: str  # "caput", "§ 1º", "Parágrafo único", "I", "a)", ""
    texto: str  # como aparece, sem as notas: "§ 1º É vedado descontar..."


@dataclass(frozen=True)
class Artigo:
    numero: str  # "130", "130-A", "3-A", "1"
    ancora: str  # "art130" (vazio quando a página não tem âncora)
    hierarquia: Tuple[str, ...]
    dispositivos: Tuple[Dispositivo, ...]

    @property
    def rotulo(self) -> str:
        return rotulo_do_artigo(self.numero)


def rotulo_do_artigo(numero: str) -> str:
    """"1" -> "Art. 1º"; "130-A" -> "Art. 130-A"; "3-A" -> "Art. 3º-A" (ordinal até o nove, como na lei)."""
    base, _, sufixo = numero.partition("-")
    ordinal = "º" if base.isdigit() and int(base) < 10 else ""
    return f"Art. {base}{ordinal}" + (f"-{sufixo}" if sufixo else "")


def rotulo_do_paragrafo(numero: str, sufixo: Optional[str] = None) -> str:
    ordinal = "º" if int(numero) < 10 else ""
    return f"§ {numero}{ordinal}" + (f"-{sufixo}" if sufixo else "")


def _conteudo(d: Dispositivo, numero: str) -> str:
    """O texto do dispositivo sem o rótulo: serve para saber se sobrou alguma coisa depois de tirar as notas."""
    if d.tipo in ("tabela", "texto"):
        return d.texto
    if d.tipo == "caput":
        return d.texto[len(rotulo_do_artigo(numero)) + 1:]  # o caput é "Art. 130. <texto>"
    return d.texto[len(d.rotulo):]


@dataclass
class _ArtigoEmMontagem:
    numero: str
    ancora: str
    hierarquia: Tuple[str, ...]
    dispositivos: List[Dispositivo] = field(default_factory=list)

    def fechar(self, ultimo: bool = False) -> Optional[Artigo]:
        uteis = [d for d in self.dispositivos if not _SEM_CONTEUDO.match(_conteudo(d, self.numero))]
        if ultimo:  # o nome de quem assinou pode ter ficado colado no último artigo
            while uteis and uteis[-1].tipo == "texto" and _parece_assinatura(uteis[-1].texto):
                uteis.pop()
        if not any(d.tipo not in ("tabela", "texto") for d in uteis):
            return None  # revogado ou vetado: não sobrou dispositivo em vigor
        return Artigo(self.numero, self.ancora, self.hierarquia, tuple(uteis))


def _parece_assinatura(texto: str) -> bool:
    letras = [c for c in texto if c.isalpha()]
    tudo_maiusculo = bool(letras) and all(c.isupper() for c in letras)
    sem_pontuacao_final = not texto.rstrip().endswith((".", ";", ":", ")"))
    return sem_pontuacao_final and (bool(_NOMES_QUE_ASSINAM.match(texto)) or (tudo_maiusculo and not _NOME_DE_DIVISAO.match(texto)))


# ----------------------------------------------------------------------------- HTML
def _remover_riscados(doc: lxml.html.HtmlElement) -> None:
    classes: Set[str] = set()
    for estilo in doc.iter("style"):
        for m in re.finditer(r"\.([\w-]+)\s*\{[^}]*line-through", estilo.text or "", re.IGNORECASE):
            classes.add(m.group(1))
    caminho = ("//strike|//s|//del|//*[@style][contains(translate(@style, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', "
               "'abcdefghijklmnopqrstuvwxyz'), 'line-through')]")
    for classe in sorted(classes):
        caminho += f"|//*[contains(concat(' ', normalize-space(@class), ' '), ' {classe} ')]"
    for el in doc.xpath(caminho):
        if el.getparent() is not None:
            el.drop_tree()  # o texto que vem depois do riscado (``tail``) fica


def _documento(html: str) -> lxml.html.HtmlElement:
    """A página sem o texto riscado, sem scripts e estilos, com espaço no lugar de cada ``<br>``."""
    doc = lxml.html.document_fromstring(html)
    _remover_riscados(doc)  # antes de tirar os estilos: uma classe CSS pode ser a que risca
    for lixo in doc.xpath("//script|//style|//head"):
        if lixo.getparent() is not None:
            lixo.drop_tree()
    for br in doc.iter("br"):
        br.tail = " " + (br.tail or "")
    return doc


def _texto(el: lxml.html.HtmlElement) -> str:
    return _ESPACOS.sub(" ", el.text_content()).strip()


def _centralizado(el: lxml.html.HtmlElement) -> bool:
    alinhamento = (el.get("align") or "").lower()
    estilo = (el.get("style") or "").lower().replace(" ", "")
    return alinhamento == "center" or "text-align:center" in estilo or el.tag.lower() in ("h1", "h2", "h3", "h4", "h5", "h6")


@dataclass(frozen=True)
class _Bloco:
    texto: str
    centralizado: bool
    tabela: bool
    ancoras: Tuple[str, ...]


def _blocos(doc: lxml.html.HtmlElement) -> Iterator[_Bloco]:
    """Os parágrafos e as linhas de tabela, na ordem da página (o parágrafo de dentro da célula não se repete)."""
    consumidos: Set[lxml.html.HtmlElement] = set()
    for el in doc.iter():
        if not isinstance(el.tag, str) or el in consumidos:
            continue
        tag = el.tag.lower()
        if tag == "tr":
            if any(_ART.match(limpar_texto(_texto(p))) for p in el.iter("p")):
                continue  # tabela de diagramação: os artigos estão dentro dela, um parágrafo por vez
            consumidos.update(el.iter())
            celulas = [limpar_texto(_texto(c), aparar_traco=False) for c in el if isinstance(c.tag, str) and c.tag.lower() in ("td", "th")]
            linha = " | ".join(c for c in celulas if c)
            if linha:
                yield _Bloco(linha, False, True, ())
        elif tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6", "li"):
            consumidos.update(el.iter())
            texto = _texto(el)
            if texto:
                yield _Bloco(texto, _centralizado(el), False, tuple(a.get("name") or "" for a in el.iter("a") if a.get("name")))


def _nome_da_divisao(texto: str) -> str:
    texto = texto.strip(" .-–—")
    if texto.isupper():
        texto = texto.lower()
    return texto[:1].upper() + texto[1:]


def _fim_da_lei(texto: str) -> bool:
    assinatura = bool(_NOMES_QUE_ASSINAM.match(texto)) and not texto.rstrip().endswith((".", ";", ":", ")"))
    return bool(_ASSINATURA.match(texto) or _FIM_DA_LEI.match(texto) or _ANEXO.match(texto)) or assinatura


def extrair_artigos(html: str, inicio: Optional[str] = None) -> List[Artigo]:
    """Os artigos em vigor da página, na ordem da lei.

    ``inicio``: expressão regular do parágrafo onde a lei começa (a CLT vem depois do decreto-lei que a aprova, que tem o
    seu próprio "Art. 1º"). Sem ``inicio``, a leitura começa no primeiro artigo.
    """
    doc = _documento(html)
    comeco = re.compile(inicio, re.IGNORECASE) if inicio else None
    comecou = comeco is None
    artigos: List[Artigo] = []
    vistos: Set[str] = set()
    atual: Optional[_ArtigoEmMontagem] = None
    divisoes: List[Tuple[int, str]] = []
    divisao_sem_nome: Optional[int] = None  # posição em ``divisoes`` do rótulo que espera o nome no parágrafo seguinte

    def fechar(ultimo: bool = False) -> None:
        nonlocal atual
        if atual is not None:
            artigo = atual.fechar(ultimo)
            if artigo is not None:
                artigos.append(artigo)
        atual = None

    def nova_divisao(nivel: int, rotulo: str) -> None:
        nonlocal divisoes
        divisoes = [d for d in divisoes if d[0] < nivel] + [(nivel, rotulo)]

    for bloco in _blocos(doc):
        texto = limpar_texto(bloco.texto, aparar_traco=not bloco.tabela)
        if not comecou:
            comecou = bool(comeco and comeco.search(texto))
            continue
        if not texto or (not bloco.tabela and len(texto) <= 200 and (_FRAGMENTO_DE_NOTA.match(texto) or _SO_ROTULO.match(texto))):
            continue
        if (artigos or atual) and not bloco.tabela and _fim_da_lei(texto):
            break

        m = _DIVISAO.match(texto)
        if m and not bloco.tabela and len(texto) <= 200:
            fechar()
            tipo = _sem_acento(m.group(1)).lower()
            nome = _nome_da_divisao(m.group(3)) if m.group(3).strip(" .-–—") else ""
            rotulo = f"{_ROTULOS_DIVISAO[tipo]} {m.group(2).upper()}"
            nova_divisao(_NIVEIS[tipo], f"{rotulo} – {nome}" if nome else rotulo)
            divisao_sem_nome = None if nome else len(divisoes) - 1
            continue

        m = _ART.match(texto)
        if m and not bloco.tabela:
            fechar()
            divisao_sem_nome = None
            numero = m.group(1).replace(".", "") + (f"-{m.group(2)}" if m.group(2) else "")
            if numero in vistos:
                continue  # número repetido (o texto de outra norma citado na página): vale o primeiro
            vistos.add(numero)
            ancora = next((a for a in bloco.ancoras if re.match(r"^art\d", a, re.IGNORECASE)), "")
            atual = _ArtigoEmMontagem(numero, ancora, tuple(d[1] for d in divisoes))
            atual.dispositivos.append(Dispositivo("caput", "caput", f"{rotulo_do_artigo(numero)}. {m.group(3).strip()}".rstrip()))
            continue

        if not bloco.tabela and len(texto) <= 200:
            if divisao_sem_nome is not None and atual is None:
                nivel, rotulo = divisoes[divisao_sem_nome]
                divisoes[divisao_sem_nome] = (nivel, f"{rotulo} – {_nome_da_divisao(texto)}")
                divisao_sem_nome = None
                continue
            if texto.isupper() and _NOME_DE_DIVISAO.match(texto):
                fechar()  # nome de seção sem o rótulo "Seção" antes ("DA CONTRIBUIÇÃO DO SEGURADO...")
                nova_divisao(_NIVEL_SEM_ROTULO, _nome_da_divisao(texto))
                continue
        if atual is None:
            continue  # preâmbulo, ementa ou título que não é de divisão: fora do índice

        if bloco.tabela:
            atual.dispositivos.append(Dispositivo("tabela", "", texto))
            continue
        m = _PAR.match(texto)
        if m:
            rotulo = rotulo_do_paragrafo(m.group(1), m.group(2))
            atual.dispositivos.append(Dispositivo("paragrafo", rotulo, f"{rotulo} {m.group(3).strip()}".rstrip()))
            continue
        m = _PAR_UNICO.match(texto)
        if m:
            atual.dispositivos.append(Dispositivo("paragrafo", "Parágrafo único", f"Parágrafo único. {m.group(1).strip()}".rstrip()))
            continue
        m = _INCISO.match(texto)
        if m:
            rotulo = m.group(1) + (f"-{m.group(2)}" if m.group(2) else "")
            atual.dispositivos.append(Dispositivo("inciso", rotulo, f"{rotulo} – {m.group(3).strip()}".rstrip(" –")))
            continue
        m = _ALINEA.match(texto)
        if m:
            atual.dispositivos.append(Dispositivo("alinea", f"{m.group(1)})", texto))
            continue
        atual.dispositivos.append(Dispositivo("texto", "", texto))
    fechar(ultimo=True)
    return artigos
