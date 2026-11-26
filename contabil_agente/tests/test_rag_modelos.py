"""Modelos da busca: revisão fixa, SHA-256 conferido no download e de novo ao carregar; nada de arquivo pela metade."""

import hashlib
import re

import httpx
import pytest

from contabil_agente.rag import modelos
from contabil_agente.rag.modelos import ArquivoDoModelo, ErroDeIntegridade, ErroDeModelo, Modelo, garantir

ONNX, TOKENIZADOR = b"pesos-do-modelo" * 1000, b'{"version": "1.0"}'


def modelo_de_teste(onnx=ONNX, tokenizador=TOKENIZADOR, revisao="a" * 40):
    return Modelo("teste", "org/teste", revisao, "MIT",
                  ArquivoDoModelo("onnx/model.onnx", hashlib.sha256(onnx).hexdigest(), len(onnx)),
                  ArquivoDoModelo("tokenizer.json", hashlib.sha256(tokenizador).hexdigest(), len(tokenizador)), 512)


def servidor(conteudos):
    pedidos = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(pedido.url.path)
        nome = pedido.url.path.split("/resolve/")[1].split("/", 1)[1]
        return httpx.Response(200, content=conteudos[nome]) if nome in conteudos else httpx.Response(404)

    cliente = httpx.Client(transport=httpx.MockTransport(responder))
    return cliente, pedidos


def test_baixa_da_revisao_fixa_confere_e_depois_nao_baixa_de_novo(tmp_path):
    modelo = modelo_de_teste()
    cliente, pedidos = servidor({"onnx/model.onnx": ONNX, "tokenizer.json": TOKENIZADOR})
    onnx, tokenizador = garantir(modelo, tmp_path, cliente=cliente)
    assert onnx.read_bytes() == ONNX and tokenizador.read_bytes() == TOKENIZADOR
    assert pedidos == [f"/org/teste/resolve/{'a' * 40}/onnx/model.onnx", f"/org/teste/resolve/{'a' * 40}/tokenizer.json"]
    garantir(modelo, tmp_path, cliente=cliente)
    assert len(pedidos) == 2  # já estava conferido: sem rede


def test_arquivo_trocado_na_origem_e_recusado_sem_tentar_de_novo_e_sem_deixar_nada(tmp_path):
    modelo = modelo_de_teste()
    adulterado = ONNX[:-1] + b"X"  # mesmo tamanho, outro conteúdo
    cliente, pedidos = servidor({"onnx/model.onnx": adulterado, "tokenizer.json": TOKENIZADOR})
    with pytest.raises(ErroDeIntegridade):
        garantir(modelo, tmp_path, cliente=cliente)
    assert len(pedidos) == 1  # integridade não se resolve tentando de novo
    assert not list(tmp_path.rglob("*.onnx*"))


def test_arquivo_maior_que_o_esperado_para_no_meio(tmp_path):
    cliente, _ = servidor({"onnx/model.onnx": ONNX + b"lixo" * 100, "tokenizer.json": TOKENIZADOR})
    with pytest.raises(ErroDeIntegridade, match="maior"):
        garantir(modelo_de_teste(), tmp_path, cliente=cliente)


def test_arquivo_local_corrompido_e_baixado_de_novo(tmp_path):
    modelo = modelo_de_teste()
    cliente, pedidos = servidor({"onnx/model.onnx": ONNX, "tokenizer.json": TOKENIZADOR})
    onnx, _ = garantir(modelo, tmp_path, cliente=cliente)
    onnx.write_bytes(b"x" * len(ONNX))  # alguém mexeu no arquivo
    garantir(modelo, tmp_path, cliente=cliente)
    assert onnx.read_bytes() == ONNX and len(pedidos) == 3


def test_sem_permissao_para_baixar_diz_o_comando(tmp_path):
    with pytest.raises(ErroDeModelo, match="baixar-modelos"):
        garantir(modelo_de_teste(), tmp_path, baixar=False)


def test_sem_rede_vira_erro_de_modelo(tmp_path):
    def cair(pedido):
        raise httpx.ConnectError("sem rede")

    with pytest.raises(ErroDeModelo, match="Não consegui baixar"):
        garantir(modelo_de_teste(), tmp_path, cliente=httpx.Client(transport=httpx.MockTransport(cair)))


def test_os_modelos_de_verdade_sao_fixados_por_commit_e_sha256():
    for modelo in modelos.MODELOS:
        assert re.fullmatch(r"[0-9a-f]{40}", modelo.revisao), modelo.nome
        for arquivo in modelo.arquivos:
            assert re.fullmatch(r"[0-9a-f]{64}", arquivo.sha256) and arquivo.tamanho > 0
        assert f"/resolve/{modelo.revisao}/" in modelo.url(modelo.onnx)
    assert modelos.EMBEDDINGS.impressao != modelo_de_teste().impressao
    assert modelo_de_teste(revisao="b" * 40).impressao != modelo_de_teste().impressao


def test_pasta_dos_modelos_vem_do_ambiente(tmp_path):
    assert modelos.pasta_de_modelos({"RAG_MODELOS_DIR": str(tmp_path)}) == tmp_path
    assert modelos.pasta_de_modelos({}).name == "modelos"
