"""Modelos da busca: revisão fixa, SHA-256 conferido no download e de novo ao carregar; nada de arquivo pela metade."""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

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


def _arquivos_que_a_busca_carrega(maquina):
    """Importa a busca num processo novo com ``platform.machine()`` respondendo ``maquina`` desde o começo, como num
    processador de verdade, e diz o arquivo e o SHA-256 que o Reclassificador, a subida da API e o baixar-modelos usam."""
    codigo = chr(10).join([
        "import inspect, json, platform",
        f"platform.machine = lambda: {maquina!r}",
        "from contabil_agente.rag import busca, embeddings, modelos",
        "padrao = inspect.signature(embeddings.Reclassificador.__init__).parameters['modelo'].default",
        "print(json.dumps({'reclassificador': [padrao.onnx.caminho, padrao.onnx.sha256],",
        "                  'subida_da_busca': busca.RECLASSIFICADOR.onnx.caminho,",
        "                  'baixar_modelos': [m.onnx.caminho for m in modelos.MODELOS]}))",
    ])
    r = subprocess.run([sys.executable, "-c", codigo], cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.mark.parametrize("maquina", ["x86_64", "AMD64", "aarch64", "arm64"])
def test_todo_processador_carrega_os_mesmos_arquivos_medidos(maquina):
    # Um arquivo só em toda família: o uint8 x uint8 não satura no AVX2 e dá contas inteiras exatas no ARM. A variante
    # "arm64" do repositório é outra quantização, que daria notas diferentes das publicadas (ver a docstring de modelos.py).
    assert _arquivos_que_a_busca_carrega(maquina) == {
        "reclassificador": ["onnx/model_quint8_avx2.onnx", "6c2513767fb63d008a4377bef7a7a3555433d9436342bb53e35a3a72ffc52d4b"],
        "subida_da_busca": "onnx/model_quint8_avx2.onnx",
        "baixar_modelos": ["onnx/model_quantized.onnx", "onnx/model_quint8_avx2.onnx"],
    }
