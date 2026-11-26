"""O corpus da busca: as leis do ``corpus/fontes.yaml``, guardadas no repositório já extraídas (só os artigos em vigor).

O índice é sempre construído a partir destes arquivos, nunca direto da internet: o mesmo corpus dá o mesmo índice, os
testes não dependem do planalto.gov.br estar no ar e cada mudança no texto de uma lei aparece no diff do repositório,
um artigo por linha. Para atualizar, ``atualizar_corpus`` baixa as páginas de novo (``cli atualizar-legislacao``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit

import httpx
import yaml

from contabil_agente.resilience import com_retry

from .planalto import Artigo, Dispositivo, decodificar, extrair_artigos

logger = logging.getLogger(__name__)

PASTA_CORPUS = Path(__file__).resolve().parent / "corpus"
MANIFESTO = PASTA_CORPUS / "fontes.yaml"
VERSAO_DO_EXTRATOR = 1  # muda quando a leitura do HTML muda: o corpus precisa ser extraído de novo
HOSTS_PERMITIDOS = frozenset({"www.planalto.gov.br", "planalto.gov.br"})
TAMANHO_MAXIMO_DA_PAGINA = 20 * 1024 * 1024
QUEDA_MAXIMA = 0.10  # uma atualização que perde mais de 10% dos artigos é recusada (página quebrada ou fora do ar)
# O servidor do planalto derruba a conexão de cliente cujo User-Agent não segue o formato "Mozilla/5.0 (compatible; ...)",
# o mesmo que os robôs de busca usam. Este segue o formato e se apresenta como robô, com um nome genérico.
USER_AGENT = "Mozilla/5.0 (compatible; legislacao-indexer/1.0)"


class ErroDeCorpus(RuntimeError):
    """Manifesto inválido, arquivo do corpus ausente ou atualização recusada."""


@dataclass(frozen=True)
class Fonte:
    id: str
    sigla: str  # o nome curto usado na citação: "CLT", "Lei 8.036/1990"
    nome: str
    url: str
    inicio: Optional[str] = None


@dataclass(frozen=True)
class LeiExtraida:
    fonte: Fonte
    consultado_em: str  # data da consulta (AAAA-MM-DD)
    pagina_modificada_em: str  # cabeçalho Last-Modified da página
    sha256_da_pagina: str
    versao_do_extrator: int
    artigos: Tuple[Artigo, ...]


def carregar_fontes(manifesto: Path = MANIFESTO) -> List[Fonte]:
    with open(manifesto, encoding="utf-8") as f:
        bruto = yaml.safe_load(f) or {}
    fontes = []
    for item in bruto.get("fontes") or []:
        try:
            fonte = Fonte(id=str(item["id"]), sigla=str(item["sigla"]), nome=str(item["nome"]), url=str(item["url"]),
                          inicio=str(item["inicio"]) if item.get("inicio") else None)
        except (KeyError, TypeError) as exc:
            raise ErroDeCorpus(f"Fonte incompleta no manifesto: {item!r}") from exc
        _conferir_url(fonte.url)
        fontes.append(fonte)
    ids = [f.id for f in fontes]
    if not fontes or len(ids) != len(set(ids)):
        raise ErroDeCorpus("O manifesto precisa ter fontes, sem id repetido.")
    return fontes


def _conferir_url(url: str) -> None:
    partes = urlsplit(url)
    if partes.scheme != "https" or partes.hostname not in HOSTS_PERMITIDOS:
        raise ErroDeCorpus(f"Fonte fora do planalto.gov.br (ou sem HTTPS): {url}")


# ----------------------------------------------------------------------------- arquivo .json de cada lei
def _artigo_para_json(a: Artigo) -> Dict[str, Any]:
    return {"numero": a.numero, "ancora": a.ancora, "hierarquia": list(a.hierarquia),
            "dispositivos": [[d.tipo, d.rotulo, d.texto] for d in a.dispositivos]}


def _artigo_do_json(bruto: Dict[str, Any]) -> Artigo:
    return Artigo(str(bruto["numero"]), str(bruto.get("ancora") or ""), tuple(bruto.get("hierarquia") or ()),
                  tuple(Dispositivo(str(t), str(r), str(x)) for t, r, x in bruto["dispositivos"]))


def salvar_lei(lei: LeiExtraida, pasta: Path = PASTA_CORPUS) -> Path:
    """Grava ``<id>.json``: cabeçalho com a procedência e um artigo por linha (o diff mostra o artigo que mudou)."""
    cabecalho = {"fonte": lei.fonte.id, "url": lei.fonte.url, "consultado_em": lei.consultado_em,
                 "pagina_modificada_em": lei.pagina_modificada_em, "sha256_da_pagina": lei.sha256_da_pagina,
                 "versao_do_extrator": lei.versao_do_extrator}
    linhas = ["{"] + [f" {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}," for k, v in cabecalho.items()]
    artigos = [json.dumps(_artigo_para_json(a), ensure_ascii=False, separators=(",", ":")) for a in lei.artigos]
    linhas += [' "artigos": ['] + [f"  {a}," for a in artigos[:-1]] + [f"  {artigos[-1]}" if artigos else ""] + [" ]", "}"]
    destino = pasta / f"{lei.fonte.id}.json"
    temporario = destino.with_name(destino.name + ".tmp")
    temporario.write_bytes(("\n".join(l for l in linhas if l != "") + "\n").encode("utf-8"))
    os.replace(temporario, destino)
    return destino


def carregar_lei(fonte: Fonte, pasta: Path = PASTA_CORPUS) -> LeiExtraida:
    caminho = pasta / f"{fonte.id}.json"
    if not caminho.is_file():
        raise ErroDeCorpus(f"Falta {caminho.name} no corpus. Rode: python -m agente_v2.cli atualizar-legislacao")
    bruto = json.loads(caminho.read_text(encoding="utf-8"))
    if bruto.get("fonte") != fonte.id or bruto.get("url") != fonte.url:
        raise ErroDeCorpus(f"{caminho.name} não corresponde à fonte {fonte.id} do manifesto (id ou endereço diferente).")
    return LeiExtraida(fonte, str(bruto["consultado_em"]), str(bruto.get("pagina_modificada_em") or ""),
                       str(bruto["sha256_da_pagina"]), int(bruto["versao_do_extrator"]),
                       tuple(_artigo_do_json(a) for a in bruto["artigos"]))


def carregar_corpus(pasta: Path = PASTA_CORPUS, manifesto: Optional[Path] = None) -> List[LeiExtraida]:
    """Todas as leis do manifesto, na ordem dele."""
    return [carregar_lei(f, pasta) for f in carregar_fontes(manifesto or pasta / "fontes.yaml")]


def impressao_do_corpus(leis: Sequence[LeiExtraida]) -> str:
    """SHA-256 do conteúdo do corpus (fonte, endereço, versão do extrator e artigos): não muda com a formatação do arquivo."""
    h = hashlib.sha256()
    for lei in leis:
        h.update(json.dumps([lei.fonte.id, lei.fonte.sigla, lei.fonte.url, lei.versao_do_extrator,
                             [_artigo_para_json(a) for a in lei.artigos]], ensure_ascii=False, sort_keys=True).encode("utf-8"))
    return h.hexdigest()


# ----------------------------------------------------------------------------- atualização a partir do planalto.gov.br
@dataclass(frozen=True)
class Atualizacao:
    fonte: str
    artigos_antes: int
    artigos_depois: int
    mudou: bool


def _baixar_pagina(cliente: httpx.Client, url: str) -> Tuple[bytes, Dict[str, str]]:
    _conferir_url(url)
    with cliente.stream("GET", url) as resposta:
        resposta.raise_for_status()
        final = str(resposta.url)
        _conferir_url(final)  # um redirecionamento para fora do planalto é recusado
        partes, total = [], 0
        for bloco in resposta.iter_bytes():
            total += len(bloco)
            if total > TAMANHO_MAXIMO_DA_PAGINA:
                raise ErroDeCorpus(f"Página grande demais: {url}")
            partes.append(bloco)
        return b"".join(partes), {k.lower(): v for k, v in resposta.headers.items()}


def atualizar_corpus(fontes: Optional[Sequence[Fonte]] = None, pasta: Path = PASTA_CORPUS, cliente: Optional[httpx.Client] = None,
                     hoje: Optional[date] = None, forcar: bool = False) -> List[Atualizacao]:
    """Baixa cada página, extrai os artigos em vigor e regrava o ``.json``. Nada é gravado se uma lei perder mais de 10% dos
    artigos em relação ao arquivo atual (a não ser com ``forcar``): é mais provável a página ter mudado de formato."""
    fontes = list(fontes or carregar_fontes(pasta / "fontes.yaml"))
    proprio = cliente is None
    cliente = cliente or httpx.Client(follow_redirects=True, timeout=httpx.Timeout(30.0, read=90.0), headers={"User-Agent": USER_AGENT})
    novas: List[Tuple[LeiExtraida, Atualizacao]] = []
    try:
        for fonte in fontes:
            conteudo, cabecalhos = com_retry(_baixar_pagina, cliente, fonte.url, tentativas=3, excecoes=(httpx.HTTPError,),
                                             nao_repetir=(ErroDeCorpus,))
            artigos = tuple(extrair_artigos(decodificar(conteudo, cabecalhos.get("content-type")), fonte.inicio))
            antes = None
            try:
                antes = carregar_lei(fonte, pasta)
            except ErroDeCorpus:
                pass
            n_antes = len(antes.artigos) if antes else 0
            if not artigos or (not forcar and n_antes and len(artigos) < n_antes * (1 - QUEDA_MAXIMA)):
                raise ErroDeCorpus(f"{fonte.id}: a extração deu {len(artigos)} artigos (antes eram {n_antes}). Nada foi gravado.")
            lei = LeiExtraida(fonte, (hoje or date.today()).isoformat(), cabecalhos.get("last-modified", ""),
                              hashlib.sha256(conteudo).hexdigest(), VERSAO_DO_EXTRATOR, artigos)
            mudou = antes is None or impressao_do_corpus([antes]) != impressao_do_corpus([lei])
            if not mudou and antes is not None:
                lei = antes  # mesmo texto: mantém a data da consulta anterior e o arquivo não muda
            novas.append((lei, Atualizacao(fonte.id, n_antes, len(artigos), mudou)))
            logger.info("%s: %d artigos em vigor%s", fonte.id, len(artigos), " (mudou)" if mudou else "")
    finally:
        if proprio:
            cliente.close()
    for lei, _ in novas:  # só grava depois de todas as leis darem certo
        salvar_lei(lei, pasta)
    return [a for _, a in novas]
