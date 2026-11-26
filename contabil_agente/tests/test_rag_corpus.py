"""Corpus da busca na legislação: o que está versionado (as 12 leis, limpas) e a atualização a partir do planalto.gov.br,
com as travas (só planalto, por HTTPS; nada gravado se uma lei perder artigos demais)."""

import hashlib
import json
import re
from datetime import date
from pathlib import Path

import httpx
import pytest

from contabil_agente.rag import corpus
from contabil_agente.rag.corpus import ErroDeCorpus, Fonte, LeiExtraida, atualizar_corpus, carregar_corpus, carregar_fontes, impressao_do_corpus
from contabil_agente.rag.planalto import Artigo, Dispositivo

NOTA = re.compile(r"\((Reda[çc][ãa]o dada|Inclu[íi]d|Acrescid|Acrescentad|Revogad|Vide |Vig[êe]ncia|Renumerad|Vetad)", re.IGNORECASE)


@pytest.fixture(scope="module")
def leis():
    return carregar_corpus()


# ----------------------------------------------------------------------------- o corpus versionado
def test_as_doze_leis_do_manifesto_estao_no_repositorio_com_a_procedencia(leis):
    fontes = carregar_fontes()
    assert [l.fonte.id for l in leis] == [f.id for f in fontes] and len(fontes) == 12
    for lei in leis:
        assert lei.fonte.url.startswith("https://www.planalto.gov.br/ccivil_03/")
        assert re.fullmatch(r"[0-9a-f]{64}", lei.sha256_da_pagina) and date.fromisoformat(lei.consultado_em)
        assert lei.versao_do_extrator == corpus.VERSAO_DO_EXTRATOR and lei.artigos
    total = {l.fonte.id: len(l.artigos) for l in leis}
    assert total["clt"] > 800 and sum(total.values()) > 1300


def test_so_texto_em_vigor_sem_nota_sem_html_e_sem_artigo_vazio(leis):
    for lei in leis:
        for artigo in lei.artigos:
            assert any(len(d.texto) > 14 for d in artigo.dispositivos), (lei.fonte.id, artigo.numero)
            for d in artigo.dispositivos:
                assert not NOTA.search(d.texto), (lei.fonte.id, artigo.numero, d.texto[:120])
                assert not re.search(r"</?[a-z]+[ >/]", d.texto), (lei.fonte.id, artigo.numero)


def test_artigos_conhecidos_com_o_texto_de_hoje(leis):
    por_lei = {l.fonte.id: {a.numero: a for a in l.artigos} for l in leis}
    ferias = por_lei["clt"]["130"]
    assert ferias.ancora == "art130" and "30 (trinta) dias corridos" in ferias.dispositivos[1].texto
    assert ferias.hierarquia[1] == "Capítulo IV – Das férias anuais"
    assert "§ 4º" not in [d.rotulo for d in por_lei["clt"]["59"].dispositivos]  # revogado pela reforma de 2017
    assert "484-A" in por_lei["clt"]  # incluído pela reforma: o sufixo vira parte do número
    assert "R$ 5.000,00" in " ".join(d.texto for d in por_lei["lei-9250-1995"]["3-A"].dispositivos)  # Lei 15.270/2025
    assert por_lei["lei-12506-2011"]["1"].dispositivos[1].rotulo == "Parágrafo único"


def test_cada_arquivo_tem_um_artigo_por_linha():
    texto = (corpus.PASTA_CORPUS / "lei-4090-1962.json").read_text(encoding="utf-8")
    linhas_de_artigo = [l for l in texto.splitlines() if l.startswith('  {"numero"')]
    assert len(linhas_de_artigo) == len(json.loads(texto)["artigos"]) == 4


def test_impressao_do_corpus_e_estavel_e_muda_com_uma_virgula(leis):
    assert impressao_do_corpus(leis) == impressao_do_corpus(carregar_corpus())
    lei = leis[1]
    artigo = lei.artigos[0]
    mexido = Artigo(artigo.numero, artigo.ancora, artigo.hierarquia,
                    (Dispositivo("caput", "caput", artigo.dispositivos[0].texto + ","),) + artigo.dispositivos[1:])
    outra = LeiExtraida(lei.fonte, lei.consultado_em, lei.pagina_modificada_em, lei.sha256_da_pagina, lei.versao_do_extrator,
                        (mexido,) + lei.artigos[1:])
    assert impressao_do_corpus([outra]) != impressao_do_corpus([lei])


# ----------------------------------------------------------------------------- manifesto
def _manifesto(pasta: Path, url: str) -> None:
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "fontes.yaml").write_text(f"fontes:\n  - id: lei-x\n    sigla: Lei X\n    nome: Lei X de teste\n    url: {url}\n", encoding="utf-8")


@pytest.mark.parametrize("url", ["http://www.planalto.gov.br/ccivil_03/leis/lx.htm", "https://planalto.gov.br.exemplo.com/lx.htm",
                                 "https://www.exemplo.com/lx.htm"])
def test_manifesto_so_aceita_o_planalto_por_https(tmp_path, url):
    _manifesto(tmp_path, url)
    with pytest.raises(ErroDeCorpus):
        carregar_fontes(tmp_path / "fontes.yaml")


# ----------------------------------------------------------------------------- atualização
URL = "https://www.planalto.gov.br/ccivil_03/leis/lx.htm"


def _pagina(n_artigos: int) -> bytes:
    artigos = "".join(f'<p><a name="art{i}"></a>Art. {i}º Texto do artigo {i}. (Incluído pela Lei nº 1, de 2000)</p>' for i in range(1, n_artigos + 1))
    return f"<html><body>{artigos}<p>Brasília, 1 de janeiro de 2000; 179º da Independência e 112º da República.</p></body></html>".encode("cp1252")


def _cliente(respostas):
    pedidos = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(str(pedido.url))
        return respostas(pedido)

    cliente = httpx.Client(transport=httpx.MockTransport(responder), follow_redirects=True)
    cliente.pedidos = pedidos
    return cliente


def test_atualizacao_grava_o_texto_limpo_com_a_procedencia(tmp_path):
    _manifesto(tmp_path, URL)
    conteudo = _pagina(3)
    cliente = _cliente(lambda p: httpx.Response(200, content=conteudo, headers={"last-modified": "Thu, 23 Apr 2026 23:00:36 GMT"}))
    [a] = atualizar_corpus(pasta=tmp_path, cliente=cliente, hoje=date(2026, 11, 25))
    assert (a.fonte, a.artigos_antes, a.artigos_depois, a.mudou) == ("lei-x", 0, 3, True)
    lei = carregar_corpus(tmp_path)[0]
    assert lei.consultado_em == "2026-11-25" and lei.pagina_modificada_em.startswith("Thu, 23 Apr 2026")
    assert lei.artigos[0].dispositivos[0].texto == "Art. 1º. Texto do artigo 1."
    assert lei.sha256_da_pagina == hashlib.sha256(conteudo).hexdigest()
    # mesma página de novo: nada muda, nem a data da consulta
    [b] = atualizar_corpus(pasta=tmp_path, cliente=cliente, hoje=date(2026, 12, 1))
    assert b.mudou is False and carregar_corpus(tmp_path)[0].consultado_em == "2026-11-25"


def test_atualizacao_que_perde_artigos_demais_nao_grava_nada(tmp_path):
    _manifesto(tmp_path, URL)
    atualizar_corpus(pasta=tmp_path, cliente=_cliente(lambda p: httpx.Response(200, content=_pagina(20))))
    antes = (tmp_path / "lei-x.json").read_bytes()
    with pytest.raises(ErroDeCorpus, match="Nada foi gravado"):
        atualizar_corpus(pasta=tmp_path, cliente=_cliente(lambda p: httpx.Response(200, content=_pagina(10))))
    assert (tmp_path / "lei-x.json").read_bytes() == antes
    atualizar_corpus(pasta=tmp_path, cliente=_cliente(lambda p: httpx.Response(200, content=_pagina(10))), forcar=True)
    assert len(carregar_corpus(tmp_path)[0].artigos) == 10


def test_redirecionamento_para_fora_do_planalto_e_recusado(tmp_path):
    _manifesto(tmp_path, URL)

    def responder(pedido):
        if pedido.url.host == "www.planalto.gov.br":
            return httpx.Response(302, headers={"location": "https://www.exemplo.com/lx.htm"})
        return httpx.Response(200, content=_pagina(3))

    with pytest.raises(ErroDeCorpus, match="fora do planalto"):
        atualizar_corpus(pasta=tmp_path, cliente=_cliente(responder))
    assert not (tmp_path / "lei-x.json").exists()


def test_falha_de_rede_tenta_de_novo_e_depois_desiste_sem_gravar(tmp_path):
    _manifesto(tmp_path, URL)
    cliente = _cliente(lambda p: httpx.Response(503))
    with pytest.raises(httpx.HTTPStatusError):
        atualizar_corpus(pasta=tmp_path, cliente=cliente)
    assert len(cliente.pedidos) == 3 and not (tmp_path / "lei-x.json").exists()


def test_arquivo_que_nao_bate_com_o_manifesto_e_recusado(tmp_path):
    _manifesto(tmp_path, URL)
    atualizar_corpus(pasta=tmp_path, cliente=_cliente(lambda p: httpx.Response(200, content=_pagina(2))))
    _manifesto(tmp_path, "https://www.planalto.gov.br/ccivil_03/leis/outra.htm")
    with pytest.raises(ErroDeCorpus, match="não corresponde"):
        carregar_corpus(tmp_path)


def test_fonte_sem_arquivo_diz_como_gerar():
    with pytest.raises(ErroDeCorpus, match="atualizar-legislacao"):
        corpus.carregar_lei(Fonte("nao-existe", "X", "X", URL), corpus.PASTA_CORPUS)
