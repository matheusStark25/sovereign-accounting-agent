"""Os modelos locais rodando no ONNX Runtime (CPU, sem PyTorch): embeddings E5 e reclassificação com cross-encoder.

- ``Embeddings``: o E5 espera o prefixo "query: " na pergunta e "passage: " no trecho; o vetor é a média dos tokens
  (só os de verdade, pela máscara de atenção), normalizada. Com vetor normalizado, a distância de cosseno do índice é
  1 menos o produto interno.
- ``Reclassificador``: lê a pergunta e o trecho juntos e dá uma nota de relevância (logit). Mais lento que comparar
  vetores, por isso só reordena os poucos candidatos que a busca híbrida trouxe.

Uma sessão do ONNX Runtime atende várias threads ao mesmo tempo; o tokenizador também.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from .modelos import EMBEDDINGS, RECLASSIFICADOR, Modelo, garantir

PREFIXO_DA_PERGUNTA = "query: "
PREFIXO_DO_TRECHO = "passage: "
# Um texto (ou um par) por vez. Na quantização dinâmica, a escala do int8 é calculada sobre o lote inteiro: em lote, o vetor
# de um trecho (e a nota de um par) mudaria conforme os outros textos que vieram junto. Sozinho, cada resultado só depende
# do próprio texto (o índice é reprodutível) e, sem preenchimento, foi também o mais rápido na CPU (14 trechos/s contra 10
# com lotes de 8, num Ryzen 3 3200G).
LOTE_DE_TRECHOS = 1
LOTE_DE_PARES = 1
# O cross-encoder lê no máximo 256 tokens por par <pergunta, trecho> (o modelo aceita 512); o que passa disso é o fim do
# trecho, nunca a pergunta. Medido no conjunto de calibração (86 perguntas, 3 voltas, num Ryzen 3 3200G parado): a mediana
# da busca caiu de 2,26 s para 1,73 s, o recall@5 foi de 63 para 65 de 72 e o MRR de 0,733 para 0,725 (menos que uma
# pergunta). Cortar em 384 não ganhava tempo; reclassificar menos candidatos perdia de 2 a 3 perguntas no recall@5.
TOKENS_DO_PAR = 256


def _threads() -> int:
    bruto = (os.environ.get("RAG_THREADS") or "").strip()
    return int(bruto) if bruto.isdigit() and int(bruto) > 0 else max(1, min(4, os.cpu_count() or 1))


class _ModeloONNX:
    def __init__(self, modelo: Modelo, raiz: Optional[Path] = None, baixar: bool = False):
        caminho_onnx, caminho_tokenizador = garantir(modelo, raiz, baixar=baixar)
        self.modelo = modelo
        self.tokenizador = Tokenizer.from_file(str(caminho_tokenizador))
        pad = self.tokenizador.token_to_id("<pad>")
        self.tokenizador.enable_padding(pad_id=pad if pad is not None else 0, pad_token="<pad>")
        opcoes = ort.SessionOptions()
        opcoes.intra_op_num_threads = _threads()
        opcoes.inter_op_num_threads = 1
        opcoes.log_severity_level = 3  # só erros
        self.sessao = ort.InferenceSession(str(caminho_onnx), sess_options=opcoes, providers=["CPUExecutionProvider"])
        self._entradas = {e.name for e in self.sessao.get_inputs()}

    def _alimentar(self, ids: np.ndarray, mascara: np.ndarray) -> dict:
        entrada = {"input_ids": ids, "attention_mask": mascara}
        if "token_type_ids" in self._entradas:
            entrada["token_type_ids"] = np.zeros_like(ids)
        return entrada


def _matrizes(codificados) -> Tuple[np.ndarray, np.ndarray]:
    return (np.asarray([c.ids for c in codificados], dtype=np.int64), np.asarray([c.attention_mask for c in codificados], dtype=np.int64))


class Embeddings(_ModeloONNX):
    dimensao = 384

    def __init__(self, raiz: Optional[Path] = None, baixar: bool = False, modelo: Modelo = EMBEDDINGS):
        super().__init__(modelo, raiz, baixar)
        self.tokenizador.enable_truncation(max_length=modelo.max_tokens)

    def _vetores(self, textos: Sequence[str]) -> np.ndarray:
        if not textos:
            return np.zeros((0, self.dimensao), dtype=np.float32)
        # do mais curto para o mais longo (com lote maior que 1, tamanhos parecidos gastam menos com preenchimento)
        ordem = sorted(range(len(textos)), key=lambda i: (len(textos[i]), i))
        saida = np.zeros((len(textos), self.dimensao), dtype=np.float32)
        for inicio in range(0, len(ordem), LOTE_DE_TRECHOS):
            indices = ordem[inicio:inicio + LOTE_DE_TRECHOS]
            ids, mascara = _matrizes(self.tokenizador.encode_batch([textos[i] for i in indices]))
            estados = self.sessao.run(["last_hidden_state"], self._alimentar(ids, mascara))[0]
            peso = mascara[..., None].astype(np.float32)
            media = (estados * peso).sum(axis=1) / np.clip(peso.sum(axis=1), 1.0, None)
            saida[indices] = media / np.clip(np.linalg.norm(media, axis=1, keepdims=True), 1e-12, None)
        return saida

    def trechos(self, textos: Sequence[str]) -> np.ndarray:
        return self._vetores([PREFIXO_DO_TRECHO + t for t in textos])

    def pergunta(self, texto: str) -> np.ndarray:
        return self._vetores([PREFIXO_DA_PERGUNTA + texto])[0]


class Reclassificador(_ModeloONNX):
    def __init__(self, raiz: Optional[Path] = None, baixar: bool = False, modelo: Modelo = RECLASSIFICADOR):
        super().__init__(modelo, raiz, baixar)
        # o par é <pergunta, trecho>: se passar do limite, corta o trecho, nunca a pergunta
        self.tokenizador.enable_truncation(max_length=min(TOKENS_DO_PAR, modelo.max_tokens), strategy="only_second")

    def pontuar(self, pergunta: str, textos: Sequence[str]) -> List[float]:
        if not textos:
            return []
        notas: List[float] = []
        for inicio in range(0, len(textos), LOTE_DE_PARES):
            lote = textos[inicio:inicio + LOTE_DE_PARES]
            ids, mascara = _matrizes(self.tokenizador.encode_batch([(pergunta, t) for t in lote]))
            notas += [float(x) for x in self.sessao.run(["logits"], self._alimentar(ids, mascara))[0][:, 0]]
        return notas
