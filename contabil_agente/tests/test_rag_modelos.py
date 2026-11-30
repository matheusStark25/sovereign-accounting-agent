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
    for modelo in (modelos.EMBEDDINGS, *modelos.RECLASSIFICADORES.values()):
        assert re.fullmatch(r"[0-9a-f]{40}", modelo.revisao), modelo.nome
        for arquivo in modelo.arquivos:
            assert re.fullmatch(r"[0-9a-f]{64}", arquivo.sha256) and arquivo.tamanho > 0
        assert f"/resolve/{modelo.revisao}/" in modelo.url(modelo.onnx)
    assert modelos.EMBEDDINGS.impressao != modelo_de_teste().impressao
    assert modelo_de_teste(revisao="b" * 40).impressao != modelo_de_teste().impressao


@pytest.mark.parametrize("maquina, familia, onnx", [
    ("x86_64", "x86_64", "onnx/model_quint8_avx2.onnx"),   # Linux
    ("AMD64", "x86_64", "onnx/model_quint8_avx2.onnx"),    # Windows
    ("aarch64", "arm64", "onnx/model_qint8_arm64.onnx"),   # Linux ARM (o Ampere A1 da demonstração)
    ("arm64", "arm64", "onnx/model_qint8_arm64.onnx"),     # macOS
])
def test_cada_processador_usa_a_variante_fixada_do_reclassificador(maquina, familia, onnx):
    assert modelos.arquitetura(maquina) == familia
    escolhido = modelos.reclassificador(maquina)
    assert escolhido.onnx.caminho == onnx and escolhido is modelos.RECLASSIFICADORES[familia]
    assert modelos.modelos_da_maquina(maquina) == (modelos.EMBEDDINGS, escolhido)  # os embeddings são os mesmos


def test_variante_arm64_fixada_com_os_bytes_publicados_no_mesmo_commit():
    arm, x86 = modelos.RECLASSIFICADORES["arm64"], modelos.RECLASSIFICADORES["x86_64"]
    assert arm.onnx == ArquivoDoModelo("onnx/model_qint8_arm64.onnx",
                                       "1825907d6c1a9001ff78124780bbde20a614a8c3df3b63409cf3c72c6fe5c8b4", 118620017)
    # só o ONNX muda: mesma origem, mesmo commit, mesmo tokenizador e mesmo limite de tokens
    for campo in ("nome", "repositorio", "revisao", "licenca", "tokenizador", "max_tokens"):
        assert getattr(arm, campo) == getattr(x86, campo), campo
    assert arm.impressao != x86.impressao  # a identidade do modelo diz qual arquivo rodou
    assert arm.url(arm.onnx).endswith("/resolve/1427fd652930e4ba29e8149678df786c240d8825/onnx/model_qint8_arm64.onnx")


@pytest.mark.parametrize("maquina", ["riscv64", "ppc64le", "armv7l", "i686", ""])
def test_processador_sem_variante_fixada_e_erro_claro_e_nao_palpite(maquina):
    with pytest.raises(ErroDeModelo, match="só para x86_64 e arm64"):
        modelos.reclassificador(maquina)


def _importar_a_busca_num_processador(maquina):
    """Importa a busca num processo novo, com ``platform.machine()`` respondendo ``maquina`` desde o começo (como num
    processador de verdade: a variante é escolhida ao importar) e diz o arquivo que cada parte vai carregar."""
    codigo = "\n".join([
        "import inspect, json, platform",
        f"platform.machine = lambda: {maquina!r}",
        "from contabil_agente.rag import busca, embeddings, modelos",
        "padrao = inspect.signature(embeddings.Reclassificador.__init__).parameters['modelo'].default",
        "print(json.dumps({'reclassificador': padrao.onnx.caminho, 'subida_da_busca': busca.RECLASSIFICADOR.onnx.caminho,",
        "                  'baixar_modelos': [m.onnx.caminho for m in modelos.MODELOS]}))",
    ])
    return subprocess.run([sys.executable, "-c", codigo], cwd=Path(__file__).resolve().parents[2],
                          capture_output=True, text=True, timeout=180)


@pytest.mark.parametrize("maquina, onnx", [("aarch64", "onnx/model_qint8_arm64.onnx"), ("x86_64", "onnx/model_quint8_avx2.onnx")])
def test_a_busca_o_reclassificador_e_o_download_usam_a_variante_do_processador(maquina, onnx):
    r = _importar_a_busca_num_processador(maquina)
    assert r.returncode == 0, r.stderr
    # o padrão do Reclassificador, o que a subida da API confere (BaseLegislacao.do_ambiente) e o que baixar-modelos baixa
    assert json.loads(r.stdout) == {"reclassificador": onnx, "subida_da_busca": onnx,
                                    "baixar_modelos": ["onnx/model_quantized.onnx", onnx]}


def test_processador_sem_variante_nao_carrega_a_busca_e_diz_por_que():
    r = _importar_a_busca_num_processador("riscv64")
    assert r.returncode != 0 and "Processador riscv64: os modelos da busca têm variante fixada só para x86_64 e arm64" in r.stderr


def test_a_variante_desta_maquina_e_a_que_o_modulo_expoe():
    assert modelos.RECLASSIFICADOR is modelos.reclassificador() and modelos.MODELOS == modelos.modelos_da_maquina()


def test_erro_de_modelo_faltando_diz_qual_arquivo(tmp_path):
    with pytest.raises(ErroDeModelo, match=r"\(onnx/model_qint8_arm64\.onnx\) não foi baixado"):
        garantir(modelos.reclassificador("aarch64"), tmp_path, baixar=False)


def test_pasta_dos_modelos_vem_do_ambiente(tmp_path):
    assert modelos.pasta_de_modelos({"RAG_MODELOS_DIR": str(tmp_path)}) == tmp_path
    assert modelos.pasta_de_modelos({}).name == "modelos"
