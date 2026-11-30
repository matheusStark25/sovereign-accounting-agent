"""Os dois modelos locais da busca na legislação, fixados por revisão e conferidos por SHA-256.

Os pesos vêm do Hugging Face, sempre do mesmo commit do repositório de origem, e só entram no sistema se o tamanho e o
SHA-256 baterem com os daqui: um arquivo trocado na origem é recusado. Depois de baixados, ficam em ``RAG_MODELOS_DIR``
e o sistema funciona sem internet (a imagem Docker já sai com eles).

- Embeddings: ``intfloat/multilingual-e5-small`` (licença MIT, 384 dimensões, treinado para busca), na versão ONNX
  quantizada em int8 por canal com ``reduce_range`` publicada em ``Xenova/multilingual-e5-small``. O ``reduce_range``
  evita a saturação da multiplicação em int8 nos processadores que só têm AVX2.
- Reclassificação: ``cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`` (Apache-2.0), treinado no mMARCO, que inclui
  português. O mesmo commit publica uma versão ONNX quantizada para cada família de processador, e cada máquina usa a
  sua (``reclassificador()``): no x86-64, os pesos uint8 (``model_quint8_avx2``), que não saturam a multiplicação em int8
  dos processadores que só têm AVX2; no ARM64 (o servidor da demonstração, um Ampere A1), os pesos int8 com sinal
  (``model_qint8_arm64``), para a instrução de produto escalar dos núcleos Neoverse. Os embeddings são o mesmo arquivo
  nas duas famílias.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Dict, Iterable, Optional, Tuple

import httpx

from contabil_agente.resilience import com_retry

logger = logging.getLogger(__name__)

ORIGEM = "https://huggingface.co"
_BLOCO = 1 << 20


class ErroDeModelo(RuntimeError):
    """O modelo não está disponível (não baixado, sem rede ou arquivo incompleto)."""


class ErroDeIntegridade(ErroDeModelo):
    """O arquivo baixado não tem o tamanho ou o SHA-256 esperado: não é usado e não se tenta de novo."""


# O nome que o sistema dá ao processador (``platform.machine()``: "x86_64" no Linux, "AMD64" no Windows, "aarch64" no
# Linux ARM, "arm64" no macOS) e a família da variante fixada.
_FAMILIAS = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "arm64", "arm64": "arm64"}


def arquitetura(maquina: Optional[str] = None) -> str:
    """A família do processador desta máquina (ou de ``maquina``): ``x86_64`` ou ``arm64``. Outra família é erro, não palpite:
    rodar uma variante feita para outro processador daria notas diferentes das medidas sem ninguém saber."""
    nome = (platform.machine() if maquina is None else maquina).strip().lower()
    if nome not in _FAMILIAS:
        raise ErroDeModelo(f"Processador {nome or 'desconhecido'}: os modelos da busca têm variante fixada só para x86_64 e arm64.")
    return _FAMILIAS[nome]


@dataclass(frozen=True)
class ArquivoDoModelo:
    caminho: str  # dentro do repositório de origem, ex.: "onnx/model_quantized.onnx"
    sha256: str
    tamanho: int


@dataclass(frozen=True)
class Modelo:
    nome: str
    repositorio: str
    revisao: str  # o commit do repositório: o mesmo arquivo sempre
    licenca: str
    onnx: ArquivoDoModelo
    tokenizador: ArquivoDoModelo
    max_tokens: int

    @property
    def arquivos(self) -> Tuple[ArquivoDoModelo, ArquivoDoModelo]:
        return (self.onnx, self.tokenizador)

    @property
    def impressao(self) -> str:
        """Identidade do modelo (origem, revisão e conteúdo): entra no identificador do índice."""
        dados = {"repositorio": self.repositorio, "revisao": self.revisao, "arquivos": {a.caminho: a.sha256 for a in self.arquivos}}
        return hashlib.sha256(json.dumps(dados, sort_keys=True).encode("utf-8")).hexdigest()

    def pasta(self, raiz: Path) -> Path:
        return raiz / self.repositorio.replace("/", "--") / self.revisao

    def url(self, arquivo: ArquivoDoModelo) -> str:
        return f"{ORIGEM}/{self.repositorio}/resolve/{self.revisao}/{arquivo.caminho}"


EMBEDDINGS = Modelo(
    nome="multilingual-e5-small",
    repositorio="Xenova/multilingual-e5-small",
    revisao="761b726dd34fb83930e26aab4e9ac3899aa1fa78",
    licenca="MIT (pesos de intfloat/multilingual-e5-small)",
    onnx=ArquivoDoModelo("onnx/model_quantized.onnx", "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193", 118308185),
    tokenizador=ArquivoDoModelo("tokenizer.json", "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39", 17082730),
    max_tokens=512,
)

_RECLASSIFICADOR_X86_64 = Modelo(
    nome="mmarco-mMiniLMv2-L12-H384-v1",
    repositorio="cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
    revisao="1427fd652930e4ba29e8149678df786c240d8825",
    licenca="Apache-2.0",
    onnx=ArquivoDoModelo("onnx/model_quint8_avx2.onnx", "6c2513767fb63d008a4377bef7a7a3555433d9436342bb53e35a3a72ffc52d4b", 118620016),
    tokenizador=ArquivoDoModelo("tokenizer.json", "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626", 17082660),
    max_tokens=512,
)

# Uma variante por família, no mesmo commit e com o mesmo tokenizador: só o ONNX muda. O SHA-256 do ARM64 é o do LFS do
# Hugging Face nesse commit (os mesmos bytes das variantes AVX-512, que também usam int8 com sinal).
RECLASSIFICADORES: Dict[str, Modelo] = {
    "x86_64": _RECLASSIFICADOR_X86_64,
    "arm64": replace(_RECLASSIFICADOR_X86_64, onnx=ArquivoDoModelo(
        "onnx/model_qint8_arm64.onnx", "1825907d6c1a9001ff78124780bbde20a614a8c3df3b63409cf3c72c6fe5c8b4", 118620017)),
}


def reclassificador(maquina: Optional[str] = None) -> Modelo:
    """A variante do cross-encoder fixada para o processador desta máquina (ou de ``maquina``, um nome de ``platform.machine()``)."""
    return RECLASSIFICADORES[arquitetura(maquina)]


def modelos_da_maquina(maquina: Optional[str] = None) -> Tuple[Modelo, Modelo]:
    """Os dois modelos que esta máquina usa: os embeddings (o mesmo arquivo em toda família) e a sua variante do cross-encoder."""
    return (EMBEDDINGS, reclassificador(maquina))


# A variante deste processador, escolhida uma vez ao importar: é o que a busca (busca.py) e o Reclassificador
# (embeddings.py) usam. Os dois arquivos fazem parte da configuração congelada da avaliação (o registro do conjunto
# separado guarda o SHA-256 deles) e por isso seguem importando estes nomes, sem mudar um byte. Processador sem variante
# fixada para aqui, com o erro de arquitetura(), em vez de rodar o arquivo de outro processador.
RECLASSIFICADOR = reclassificador()
MODELOS = modelos_da_maquina()


def pasta_de_modelos(env: Optional[dict] = None) -> Path:
    """``RAG_MODELOS_DIR`` ou ``~/.cache/sovereign-accounting-agent/modelos`` (fora de ``DATA_DIR``: os testes trocam o
    ``DATA_DIR`` a cada execução e os modelos têm 270 MB)."""
    env = os.environ if env is None else env
    bruto = (env.get("RAG_MODELOS_DIR") or "").strip()
    return Path(bruto) if bruto else Path.home() / ".cache" / "sovereign-accounting-agent" / "modelos"


def sha256_do_arquivo(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(_BLOCO), b""):
            h.update(bloco)
    return h.hexdigest()


def _confere(caminho: Path, arquivo: ArquivoDoModelo) -> bool:
    return caminho.is_file() and caminho.stat().st_size == arquivo.tamanho and sha256_do_arquivo(caminho) == arquivo.sha256


def _baixar(cliente: httpx.Client, url: str, destino: Path, arquivo: ArquivoDoModelo) -> None:
    parcial = destino.with_name(destino.name + ".parcial")
    h, tamanho = hashlib.sha256(), 0
    try:
        with cliente.stream("GET", url) as resposta:
            resposta.raise_for_status()
            with open(parcial, "wb") as f:
                for bloco in resposta.iter_bytes(_BLOCO):
                    tamanho += len(bloco)
                    if tamanho > arquivo.tamanho:
                        raise ErroDeIntegridade(f"{arquivo.caminho}: maior que os {arquivo.tamanho} bytes esperados.")
                    h.update(bloco)
                    f.write(bloco)
        if tamanho != arquivo.tamanho or h.hexdigest() != arquivo.sha256:
            raise ErroDeIntegridade(f"{arquivo.caminho}: tamanho ou SHA-256 diferente do fixado (o arquivo da origem mudou?).")
        os.replace(parcial, destino)
    finally:
        parcial.unlink(missing_ok=True)


def garantir(modelo: Modelo, raiz: Optional[Path] = None, baixar: bool = True, cliente: Optional[httpx.Client] = None) -> Tuple[Path, Path]:
    """Os caminhos locais (ONNX, tokenizador) do modelo, conferidos; baixa o que faltar se ``baixar``."""
    pasta = modelo.pasta(raiz or pasta_de_modelos())
    caminhos = []
    proprio = cliente is None
    try:
        for arquivo in modelo.arquivos:
            destino = pasta / arquivo.caminho
            if not _confere(destino, arquivo):
                if not baixar:
                    raise ErroDeModelo(f"O modelo {modelo.nome} ({arquivo.caminho}) não foi baixado em {pasta}. "
                                       "Rode: python -m agente_v2.cli baixar-modelos")
                if cliente is None:
                    cliente = httpx.Client(follow_redirects=True, timeout=httpx.Timeout(30.0, read=120.0))
                destino.parent.mkdir(parents=True, exist_ok=True)
                logger.info("Baixando %s (%s, %.0f MB)", arquivo.caminho, modelo.repositorio, arquivo.tamanho / 1e6)
                try:
                    com_retry(_baixar, cliente, modelo.url(arquivo), destino, arquivo, tentativas=3,
                              excecoes=(httpx.HTTPError, OSError), nao_repetir=(ErroDeIntegridade,))
                except httpx.HTTPError as exc:
                    raise ErroDeModelo(f"Não consegui baixar {arquivo.caminho} de {modelo.repositorio}: {type(exc).__name__}.") from exc
            caminhos.append(destino)
    finally:
        if proprio and cliente is not None:
            cliente.close()
    return caminhos[0], caminhos[1]


def garantir_todos(modelos: Iterable[Modelo] = MODELOS, raiz: Optional[Path] = None, baixar: bool = True) -> None:
    for modelo in modelos:
        garantir(modelo, raiz, baixar=baixar)
