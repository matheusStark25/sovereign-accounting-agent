"""O índice da legislação: um arquivo SQLite com os trechos, o FTS5 (BM25) e o sqlite-vec (vetores), no mesmo arquivo.

Construção (``construir``):
- cada trecho passa pela triagem de prompt injection (``security/injecao.py``) antes de entrar; o suspeito fica de fora
  (quarentena), com o motivo registrado nos metadados do índice;
- o arquivo é montado ao lado e só troca o anterior no fim (``os.replace``): quem estiver lendo nunca vê um índice pela
  metade;
- o identificador do índice é o SHA-256 do que o define (corpus, modelo, divisão, termos do BM25 e formato): o mesmo
  corpus com o mesmo modelo dá o mesmo identificador, em qualquer máquina.

Leitura (``Indice``): o arquivo abre só para leitura (``mode=ro``, ``immutable=1``), uma conexão por thread, com o
sqlite-vec carregado e a carga de extensões desligada logo depois.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import quote

import numpy as np
import sqlite_vec

from contabil_agente.security.injecao import analisar

from . import texto as termos_bm25
from .divisao import Trecho

FORMATO = 1
DIMENSAO = 384

_ESQUEMA = f"""
CREATE TABLE meta (chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
CREATE TABLE trechos (
    id INTEGER PRIMARY KEY,
    chave TEXT NOT NULL UNIQUE,
    fonte TEXT NOT NULL,
    sigla TEXT NOT NULL,
    artigo TEXT NOT NULL,
    citacao TEXT NOT NULL,
    url TEXT NOT NULL,
    hierarquia TEXT NOT NULL,
    texto TEXT NOT NULL,
    contexto TEXT NOT NULL
);
CREATE INDEX trechos_por_fonte ON trechos(fonte);
CREATE VIRTUAL TABLE trechos_fts USING fts5(termos, tokenize = 'unicode61 remove_diacritics 2');
CREATE VIRTUAL TABLE trechos_vec USING vec0(embedding float[{DIMENSAO}] distance_metric=cosine, fonte text);
"""


class ErroDeIndice(RuntimeError):
    """Índice ausente, de outro formato ou que não abre."""


@dataclass(frozen=True)
class TrechoIndexado:
    id: int
    chave: str
    fonte: str
    sigla: str
    artigo: str
    citacao: str
    url: str
    hierarquia: str
    texto: str
    contexto: str


def carregar_sqlite_vec(con: sqlite3.Connection) -> None:
    if not hasattr(con, "enable_load_extension"):
        raise ErroDeIndice("Este Python foi compilado sem extensões do SQLite (--enable-loadable-sqlite-extensions).")
    con.enable_load_extension(True)
    try:
        sqlite_vec.load(con)
    finally:
        con.enable_load_extension(False)  # nenhuma consulta depois disso consegue carregar outra extensão


def identificador(metadados: Mapping[str, Any]) -> str:
    """SHA-256 do que define o índice: corpus, modelo, divisão, termos do BM25 e formato (não entra a data)."""
    essencial = {k: metadados[k] for k in ("formato", "corpus", "modelo", "divisao", "termos")}
    return hashlib.sha256(json.dumps(essencial, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def separar_quarentena(trechos: Sequence[Trecho]) -> Tuple[List[Trecho], List[Dict[str, Any]]]:
    """Os trechos sem sinal de prompt injection, e os suspeitos (chave e motivos), que não entram no índice."""
    aceitos, quarentena = [], []
    for t in trechos:
        analise = analisar(f"{t.contexto}\n{t.texto}")
        if analise.suspeito:
            quarentena.append({"chave": t.chave, "citacao": t.citacao, "motivos": list(analise.motivos)})
        else:
            aceitos.append(t)
    return aceitos, quarentena


def construir(caminho: Path, trechos: Sequence[Trecho], vetores: np.ndarray, metadados: Mapping[str, Any]) -> Dict[str, Any]:
    """Grava o índice em ``caminho`` (troca atômica) e devolve os metadados gravados."""
    if len(trechos) != len(vetores) or (len(vetores) and vetores.shape[1] != DIMENSAO):
        raise ErroDeIndice("Cada trecho precisa de um vetor de 384 dimensões.")
    meta = dict(metadados, formato=FORMATO, termos=termos_bm25.VERSAO_DOS_TERMOS, trechos=len(trechos),
                criado_em=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    meta["indice_id"] = identificador(meta)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_name(caminho.name + ".construindo")
    temporario.unlink(missing_ok=True)
    con = sqlite3.connect(temporario)
    try:
        carregar_sqlite_vec(con)
        con.executescript(_ESQUEMA)
        linhas = [(i, t.chave, t.fonte, t.sigla, t.artigo, t.citacao, t.url, " > ".join(t.hierarquia), t.texto, t.contexto)
                  for i, t in enumerate(trechos, 1)]
        con.executemany("INSERT INTO trechos VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", linhas)
        con.executemany("INSERT INTO trechos_fts(rowid, termos) VALUES (?, ?)",
                        [(i, " ".join(termos_bm25.termos(t.texto_para_busca))) for i, t in enumerate(trechos, 1)])
        con.executemany("INSERT INTO trechos_vec(rowid, embedding, fonte) VALUES (?, ?, ?)",
                        [(i, np.asarray(v, dtype=np.float32).tobytes(), t.fonte) for i, (t, v) in enumerate(zip(trechos, vetores), 1)])
        con.executemany("INSERT INTO meta VALUES (?, ?)", [(k, json.dumps(v, ensure_ascii=False)) for k, v in sorted(meta.items())])
        con.commit()
        con.execute("VACUUM")
    finally:
        con.close()
    os.replace(temporario, caminho)
    return meta


class Indice:
    """O índice aberto só para leitura. ``bm25`` e ``vetorial`` devolvem (id do trecho, nota) do melhor para o pior."""

    def __init__(self, caminho: Path):
        if not Path(caminho).is_file():
            raise ErroDeIndice(f"Índice da legislação não encontrado em {caminho}. Rode: python -m agente_v2.cli indexar-legislacao")
        self.caminho = Path(caminho)
        self._local = threading.local()
        try:
            self.meta: Dict[str, Any] = {k: json.loads(v) for k, v in self._con().execute("SELECT chave, valor FROM meta")}
        except sqlite3.Error as exc:
            raise ErroDeIndice(f"O índice em {caminho} não abre ({type(exc).__name__}).") from exc
        if self.meta.get("formato") != FORMATO:
            raise ErroDeIndice(f"Índice no formato {self.meta.get('formato')}, este código lê o {FORMATO}: reconstrua o índice.")

    def _con(self) -> sqlite3.Connection:
        con = getattr(self._local, "con", None)
        if con is None:
            uri = "file:" + quote(self.caminho.resolve().as_posix(), safe="/:") + "?mode=ro&immutable=1"
            con = sqlite3.connect(uri, uri=True)
            carregar_sqlite_vec(con)
            self._local.con = con
        return con

    @property
    def id(self) -> str:
        return str(self.meta["indice_id"])

    def bm25(self, pergunta: str, limite: int, fonte: Optional[str] = None) -> List[Tuple[int, float]]:
        consulta = termos_bm25.consulta_fts(pergunta)
        if not consulta:
            return []
        if fonte:
            sql = ("SELECT f.rowid, bm25(trechos_fts) AS nota FROM trechos_fts AS f JOIN trechos AS t ON t.id = f.rowid "
                   "WHERE trechos_fts MATCH ? AND t.fonte = ? ORDER BY nota LIMIT ?")
            linhas = self._con().execute(sql, (consulta, fonte, limite)).fetchall()
        else:
            sql = "SELECT rowid, bm25(trechos_fts) AS nota FROM trechos_fts WHERE trechos_fts MATCH ? ORDER BY nota LIMIT ?"
            linhas = self._con().execute(sql, (consulta, limite)).fetchall()
        return [(int(i), -float(n)) for i, n in linhas]  # o bm25() do FTS5 é negativo: quanto menor, melhor

    def vetorial(self, vetor: np.ndarray, limite: int, fonte: Optional[str] = None) -> List[Tuple[int, float]]:
        blob = np.asarray(vetor, dtype=np.float32).tobytes()
        if fonte:
            sql = "SELECT rowid, distance FROM trechos_vec WHERE embedding MATCH ? AND k = ? AND fonte = ? ORDER BY distance"
            linhas = self._con().execute(sql, (blob, limite, fonte)).fetchall()
        else:
            sql = "SELECT rowid, distance FROM trechos_vec WHERE embedding MATCH ? AND k = ? ORDER BY distance"
            linhas = self._con().execute(sql, (blob, limite)).fetchall()
        return [(int(i), 1.0 - float(d)) for i, d in linhas]  # semelhança de cosseno

    def trechos(self, ids: Sequence[int]) -> Dict[int, TrechoIndexado]:
        if not ids:
            return {}
        # a consulta é fixa: os ids vão num único parâmetro (lista JSON), nada é montado no texto do SQL
        sql = "SELECT * FROM trechos WHERE id IN (SELECT value FROM json_each(?))"
        linhas = self._con().execute(sql, (json.dumps([int(i) for i in ids]),)).fetchall()
        return {int(l[0]): TrechoIndexado(*l) for l in linhas}

    def vetores(self, ids: Sequence[int]) -> Dict[int, np.ndarray]:
        """Os vetores gravados (para conferir a reprodutibilidade do índice)."""
        sql = "SELECT rowid, embedding FROM trechos_vec WHERE rowid IN (SELECT value FROM json_each(?))"
        linhas = self._con().execute(sql, (json.dumps([int(i) for i in ids]),)).fetchall()
        return {int(i): np.frombuffer(b, dtype=np.float32) for i, b in linhas}

    def fechar(self) -> None:
        con = getattr(self._local, "con", None)
        if con is not None:
            con.close()
            self._local.con = None
