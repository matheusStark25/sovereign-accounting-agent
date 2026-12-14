"""Contagem anônima do uso do conector, para o painel privado e o contador público.

O que é gravado em cada evento (e nada mais):
- o dia e a hora cheia, no horário de Brasília;
- o tipo: ``chamada`` (uma ferramenta executada) ou ``conexao`` (``initialize`` ou ``server/discover``);
- a ferramenta, o cliente (``claude``, ``chatgpt``, ``nao_verificada``, ``outro`` ou ``teste``) e o nome do programa
  cliente (``clientInfo``);
- a plataforma alegada, quando o cliente disse ser o Claude ou o ChatGPT e o IP de origem não confirmou (o cliente fica
  ``nao_verificada``, "plataforma não verificada");
- a versão do protocolo, o resultado (``ok``, ``faltam_dados``, ``erro``, ``entrada_invalida``, ``limite``, ``ocupado``,
  ``tempo_esgotado``, ``falha_interna``)
  e o tempo de resposta em milissegundos;
- dois códigos de visitante, quando há de onde tirá-los, para estimar pessoas diferentes sem guardar quem é quem.

O que nunca é gravado: os argumentos, os resultados, o texto das perguntas, o IP, o navegador e o código que o cliente manda.

Os códigos de visitante são um HMAC-SHA256 (cortado em 64 bits) de um sinal, com um segredo aleatório (sal):
- o sinal é o código anônimo que o ChatGPT manda por usuário (``openai/subject``), só quando o IP confirma que a chamada
  veio do ChatGPT (base ``usuario``), ou o número aleatório que o próprio conector põe na sessão MCP (base ``sessao``).
  Sem nenhum dos dois, a chamada conta sem visitante. O IP nunca entra no código;
- o sal do dia muda à meia-noite e o do mês muda no dia 1º. O sal antigo é apagado na troca: depois disso, ninguém (nem quem
  tem o banco) consegue ligar o código de um dia ao de outro;
- ``visitante_dia`` dá as pessoas diferentes por dia; ``visitante_mes`` dá as do mês e quem voltou em outro dia do mesmo mês.

Pessoas, no painel, são só os códigos da base ``usuario``. O Claude não manda código de pessoa, e uma sessão é uma conversa,
não uma pessoa: as sessões do Claude aparecem como conversas; as das plataformas não verificadas e as de quem chama
direto, como sessões, nunca como pessoas.

Os eventos com mais de 400 dias são apagados.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import logging
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

RETENCAO_DIAS = 400
CLIENTES = ("claude", "chatgpt", "nao_verificada", "outro", "teste")
RESULTADOS_DE_ERRO = ("erro", "entrada_invalida", "falha_interna", "limite", "ocupado", "tempo_esgotado")
PLATAFORMAS = ("claude", "chatgpt")
BASES = {
    "usuario": "o código anônimo que o ChatGPT manda por usuário, só com o IP de origem na lista oficial da OpenAI",
    "sessao": "o número aleatório que o conector põe em cada sessão MCP (uma sessão é uma conversa, não uma pessoa)",
}
OBSERVACOES = [
    "Pessoas são estimativas e só vêm do ChatGPT: o código anônimo que a OpenAI manda por usuário, contado só quando o IP "
    "de origem está na lista oficial da OpenAI.",
    "O Claude não manda código de pessoa: as chamadas dele aparecem como conversas (sessões MCP), não como pessoas.",
    "Plataforma não verificada é quem diz ser o Claude ou o ChatGPT e chama de fora das faixas de IP que a empresa publica: "
    "pode ser uso real por um IP que ainda não entrou na lista, ou alguém se passando por ela. Tem um limite de 300 "
    "chamadas por minuto por IP e nunca conta como pessoa.",
    "Conexões diretas são programas que chamam o /mcp sem dizer que são o ChatGPT ou o Claude (um script, um teste, o "
    "Claude Code). Elas contam chamadas e sessões, nunca pessoas.",
    "O conector não tem login e não guarda IP: o IP só confere a plataforma e o limite de uso, em memória.",
    "Chamadas de teste (cliente 'teste') ficam fora dos totais e do contador público.",
    "A volta é contada dentro de cada mês: o código de visitante muda na virada do mês, de propósito, então não dá para "
    "seguir uma pessoa de um mês para o outro.",
]
# quantos dias do mês cada pessoa usou o conector: a distribuição mostra se o uso vira hábito
FAIXAS = (("1 dia", 1, 1), ("2 a 3 dias", 2, 3), ("4 a 7 dias", 4, 7), ("8 dias ou mais", 8, None))


def _brasilia() -> datetime:
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("America/Sao_Paulo"))
    except Exception:  # noqa: BLE001 - sem a base de fusos (tzdata)
        from datetime import timezone

        return datetime.now(timezone(timedelta(hours=-3)))


@dataclass(frozen=True)
class Evento:
    tipo: str  # chamada | conexao
    cliente: str
    resultado: str
    ferramenta: Optional[str] = None
    cliente_nome: Optional[str] = None
    versao: Optional[str] = None
    duracao_ms: Optional[int] = None
    sinal: Optional[str] = None  # o que identifica o visitante; só entra no HMAC, nunca no banco
    base: Optional[str] = None  # usuario | sessao
    alegado: Optional[str] = None  # claude | chatgpt: o que o cliente disse ser, quando o IP de origem não confirmou


class RegistroDeUso:
    def __init__(self, caminho: Path | str, agora: Callable[[], datetime] = _brasilia):
        self._caminho = str(caminho)
        if self._caminho != ":memory:":
            Path(self._caminho).parent.mkdir(parents=True, exist_ok=True)
        self._agora = agora
        self._trava = threading.Lock()
        self._db = sqlite3.connect(self._caminho, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._ultimo_expurgo: Optional[str] = None
        self._contador_cache: Optional[tuple] = None
        with self._trava, self._db:
            if self._caminho != ":memory:":
                self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS eventos (
                    id INTEGER PRIMARY KEY,
                    dia TEXT NOT NULL,
                    hora INTEGER NOT NULL,
                    tipo TEXT NOT NULL,
                    ferramenta TEXT,
                    cliente TEXT NOT NULL,
                    cliente_nome TEXT,
                    versao TEXT,
                    resultado TEXT NOT NULL,
                    duracao_ms INTEGER,
                    visitante_dia TEXT,
                    visitante_mes TEXT,
                    base TEXT,
                    alegado TEXT
                );
                CREATE INDEX IF NOT EXISTS eventos_por_dia ON eventos (dia, tipo);
                CREATE TABLE IF NOT EXISTS sais (escopo TEXT PRIMARY KEY, periodo TEXT NOT NULL, sal BLOB NOT NULL);
            """)
            if "alegado" not in {r["name"] for r in self._db.execute("PRAGMA table_info(eventos)")}:  # banco de antes da conferência
                self._db.execute("ALTER TABLE eventos ADD COLUMN alegado TEXT")

    # ------------------------------------------------------------------ gravação
    def _sal(self, escopo: str, periodo: str) -> bytes:
        linha = self._db.execute("SELECT periodo, sal FROM sais WHERE escopo = ?", (escopo,)).fetchone()
        if linha is not None and linha["periodo"] == periodo:
            return bytes(linha["sal"])
        sal = secrets.token_bytes(32)  # o sal anterior some aqui: o REPLACE regrava a linha do escopo
        self._db.execute("INSERT OR REPLACE INTO sais (escopo, periodo, sal) VALUES (?, ?, ?)", (escopo, periodo, sal))
        return sal

    @staticmethod
    def _codigo(sal: bytes, base: str, sinal: str) -> str:
        return hmac.new(sal, f"{base}:{sinal}".encode("utf-8"), hashlib.sha256).hexdigest()[:16]

    def registrar(self, evento: Evento) -> None:
        """Grava o evento. Nunca levanta: a contagem não pode derrubar o cálculo de ninguém."""
        try:
            agora = self._agora()
            dia, mes = agora.strftime("%Y-%m-%d"), agora.strftime("%Y-%m")
            with self._trava, self._db:
                visitante_dia = visitante_mes = None
                if evento.sinal and evento.base in BASES:
                    visitante_dia = self._codigo(self._sal("dia", dia), evento.base, evento.sinal)
                    visitante_mes = self._codigo(self._sal("mes", mes), evento.base, evento.sinal)
                self._db.execute(
                    "INSERT INTO eventos (dia, hora, tipo, ferramenta, cliente, cliente_nome, versao, resultado, duracao_ms, "
                    "visitante_dia, visitante_mes, base, alegado) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (dia, agora.hour, evento.tipo, evento.ferramenta, evento.cliente if evento.cliente in CLIENTES else "outro",
                     (evento.cliente_nome or None), evento.versao, evento.resultado, evento.duracao_ms, visitante_dia,
                     visitante_mes, evento.base if visitante_dia else None,
                     evento.alegado if evento.alegado in PLATAFORMAS else None))
                if self._ultimo_expurgo != dia:  # uma vez por dia: apaga o que passou da retenção
                    limite = (agora.date() - timedelta(days=RETENCAO_DIAS)).isoformat()
                    self._db.execute("DELETE FROM eventos WHERE dia < ?", (limite,))
                    self._ultimo_expurgo = dia
        except Exception as exc:  # noqa: BLE001
            logger.warning("Conector: não consegui registrar o uso (%s)", type(exc).__name__)

    # ------------------------------------------------------------------ leitura
    def _dias(self, dias: int) -> List[str]:
        hoje = self._agora().date()
        return [(hoje - timedelta(days=n)).isoformat() for n in range(dias - 1, -1, -1)]

    def resumo(self, dias: int = 30, incluir_testes: bool = False) -> Dict[str, Any]:
        """Os números do painel para os últimos ``dias`` (o de hoje incluso). Pessoas, volta e retenção contam só os códigos
        da base ``usuario`` (o ChatGPT confirmado pelo IP); o Claude entra como conversas e o resto como conexões diretas."""
        dias = max(1, min(int(dias), RETENCAO_DIAS))
        lista = self._dias(dias)
        inicio, hoje = lista[0], lista[-1]
        mes = hoje[:7]
        # Toda consulta é texto fixo: o período, o filtro dos testes e a lista de erros entram como parâmetros.
        p = {"inicio": inicio, "hoje": hoje, "mes": mes + "-01", "desde_o_mes": inicio[:7] + "-01",
             "semana": lista[max(0, len(lista) - 7)], "testes": int(bool(incluir_testes)), "erros": json.dumps(RESULTADOS_DE_ERRO)}
        with self._trava:
            q = self._db.execute
            por_dia = {r["dia"]: dict(r) for r in q(
                "SELECT dia, SUM(tipo = 'chamada') AS chamadas, "
                "SUM(tipo = 'chamada' AND resultado IN (SELECT value FROM json_each(:erros))) AS erros, "
                "SUM(tipo = 'conexao') AS conexoes, COUNT(DISTINCT CASE WHEN base = 'usuario' THEN visitante_dia END) AS pessoas "
                "FROM eventos WHERE dia >= :inicio AND (:testes OR cliente != 'teste') GROUP BY dia", p)}
            por_ferramenta = [dict(r) for r in q(
                "SELECT ferramenta, COUNT(*) AS chamadas, SUM(resultado IN (SELECT value FROM json_each(:erros))) AS erros, "
                "SUM(resultado = 'faltam_dados') AS faltam_dados FROM eventos "
                "WHERE tipo = 'chamada' AND dia >= :inicio AND (:testes OR cliente != 'teste') "
                "GROUP BY ferramenta ORDER BY chamadas DESC", p)]
            duracoes: Dict[str, List[int]] = {}
            for r in q("SELECT ferramenta, duracao_ms FROM eventos WHERE tipo = 'chamada' AND duracao_ms IS NOT NULL "
                       "AND dia >= :inicio AND (:testes OR cliente != 'teste') ORDER BY id DESC LIMIT 200000", p):
                duracoes.setdefault(r["ferramenta"], []).append(int(r["duracao_ms"]))
            por_cliente = [dict(r) for r in q(
                "SELECT cliente, SUM(tipo = 'chamada') AS chamadas, SUM(tipo = 'conexao') AS conexoes, "
                "COUNT(DISTINCT CASE WHEN dia >= :mes AND base = 'usuario' THEN visitante_mes END) AS pessoas_no_mes, "
                "COUNT(DISTINCT CASE WHEN dia >= :mes AND base = 'sessao' THEN visitante_mes END) AS sessoes_no_mes "
                "FROM eventos WHERE dia >= :inicio AND (:testes OR cliente != 'teste') GROUP BY cliente ORDER BY chamadas DESC", p)]
            pessoas_hoje = q("SELECT COUNT(DISTINCT visitante_dia) FROM eventos WHERE dia = :hoje AND base = 'usuario' "
                             "AND (:testes OR cliente != 'teste')", p).fetchone()[0]
            dias_por_pessoa = q(
                "SELECT substr(dia, 1, 7) AS mes, visitante_mes, COUNT(DISTINCT dia) AS dias FROM eventos "
                "WHERE dia >= :desde_o_mes AND base = 'usuario' AND visitante_mes IS NOT NULL AND (:testes OR cliente != 'teste') "
                "GROUP BY mes, visitante_mes", p).fetchall()
            pessoas_por_ferramenta = {r["ferramenta"]: (int(r["pessoas"]), int(r["voltaram"] or 0)) for r in q(
                "SELECT ferramenta, COUNT(*) AS pessoas, SUM(dias >= 2) AS voltaram FROM (SELECT ferramenta, visitante_mes, "
                "COUNT(DISTINCT dia) AS dias FROM eventos WHERE tipo = 'chamada' AND dia >= :mes AND base = 'usuario' "
                "AND visitante_mes IS NOT NULL AND (:testes OR cliente != 'teste') GROUP BY ferramenta, visitante_mes) "
                "GROUP BY ferramenta", p)}
            conversas_no_claude = q("SELECT COUNT(DISTINCT visitante_mes) FROM eventos WHERE dia >= :mes AND cliente = 'claude' "
                                    "AND base = 'sessao'", p).fetchone()[0]
            diretas = q(
                "SELECT SUM(tipo = 'chamada') AS chamadas, SUM(tipo = 'conexao') AS conexoes, "
                "COUNT(DISTINCT CASE WHEN base = 'sessao' THEN visitante_mes END) AS sessoes, "
                "SUM(tipo = 'chamada' AND visitante_mes IS NULL) AS chamadas_sem_sessao "
                "FROM eventos WHERE dia >= :inicio AND cliente = 'outro'", p).fetchone()
            conferencia = [dict(r) for r in q(
                "SELECT COALESCE(alegado, cliente) AS plataforma, COUNT(*) AS alegaram, SUM(alegado IS NOT NULL) AS fora_das_faixas "
                "FROM eventos WHERE tipo = 'chamada' AND dia >= :inicio AND (cliente IN ('claude', 'chatgpt') OR alegado IS NOT NULL) "
                "GROUP BY COALESCE(alegado, cliente) ORDER BY COALESCE(alegado, cliente)", p)]
            erros_recentes = [dict(r) for r in q(
                "SELECT dia, ferramenta, cliente, resultado, COUNT(*) AS quantas FROM eventos "
                "WHERE tipo = 'chamada' AND resultado IN (SELECT value FROM json_each(:erros)) AND dia >= :semana "
                "AND (:testes OR cliente != 'teste') "
                "GROUP BY dia, ferramenta, cliente, resultado ORDER BY dia DESC, quantas DESC LIMIT 50", p)]
        total_de_chamadas = sum(linha["chamadas"] for linha in por_ferramenta)
        for linha in por_ferramenta:
            linha["fatia"] = round(100 * linha["chamadas"] / total_de_chamadas, 1) if total_de_chamadas else 0.0
            linha["pessoas_no_mes"], linha["voltaram_no_mes"] = pessoas_por_ferramenta.get(linha["ferramenta"], (0, 0))
            amostra = sorted(duracoes.get(linha["ferramenta"], []))
            linha["mediana_ms"] = amostra[len(amostra) // 2] if amostra else None
            linha["p95_ms"] = amostra[min(len(amostra) - 1, int(len(amostra) * 0.95))] if amostra else None
        retencao = self._retencao(dias_por_pessoa, sorted({d[:7] for d in lista}), mes)
        serie = [{"dia": d, "chamadas": int(por_dia.get(d, {}).get("chamadas") or 0), "erros": int(por_dia.get(d, {}).get("erros") or 0),
                  "conexoes": int(por_dia.get(d, {}).get("conexoes") or 0), "pessoas": int(por_dia.get(d, {}).get("pessoas") or 0)}
                 for d in lista]
        alegaram = sum(int(c["alegaram"]) for c in conferencia)
        fora = sum(int(c["fora_das_faixas"] or 0) for c in conferencia)
        return {
            "periodo": {"de": inicio, "ate": hoje, "dias": dias, "mes": mes},
            "totais": {
                "chamadas": sum(d["chamadas"] for d in serie), "erros": sum(d["erros"] for d in serie),
                "conexoes": sum(d["conexoes"] for d in serie), "pessoas_hoje": pessoas_hoje,
                "pessoas_no_mes": retencao["pessoas"], "pessoas_que_voltaram_no_mes": retencao["voltaram"],
            },
            "por_dia": serie,
            "por_ferramenta": por_ferramenta,
            "por_cliente": por_cliente,
            "estimativas": [
                {"o_que": ["pessoa", "pessoas"], "quantidade": retencao["pessoas"], "voltaram": retencao["voltaram"],
                 "explicacao": BASES["usuario"]},
                {"o_que": ["conversa no Claude", "conversas no Claude"], "quantidade": conversas_no_claude, "voltaram": None,
                 "explicacao": "sessões MCP com o IP de origem na lista oficial da Anthropic. O Claude não manda código de "
                               "pessoa, e uma pessoa pode abrir várias conversas"},
            ],
            "diretas": {chave: int(diretas[chave] or 0) for chave in ("chamadas", "conexoes", "sessoes", "chamadas_sem_sessao")},
            "conferencia": {
                "alegaram": alegaram, "fora_das_faixas": fora, "fatia_fora": round(100 * fora / alegaram, 1) if alegaram else None,
                "por_plataforma": [{"plataforma": c["plataforma"], "alegaram": int(c["alegaram"]),
                                    "fora_das_faixas": int(c["fora_das_faixas"] or 0)} for c in conferencia],
            },
            "retencao": retencao,
            "erros_recentes": erros_recentes,
            "observacoes": OBSERVACOES,
        }

    @staticmethod
    def _retencao(dias_por_pessoa: List[Any], meses: List[str], mes_atual: str) -> Dict[str, Any]:
        """Quem volta: por mês, quantas pessoas usaram e quantas usaram em 2 dias ou mais; no mês atual, também quantos
        dias cada pessoa usou (as faixas de ``FAIXAS``)."""
        por_mes = {m: [0, 0] for m in meses}
        faixas = {nome: 0 for nome, _, _ in FAIXAS}
        for r in dias_por_pessoa:
            contagem = por_mes.setdefault(r["mes"], [0, 0])
            contagem[0] += 1
            contagem[1] += 1 if r["dias"] >= 2 else 0
            if r["mes"] == mes_atual:
                faixas[next(nome for nome, de, ate in FAIXAS if r["dias"] >= de and (ate is None or r["dias"] <= ate))] += 1

        def taxa(pessoas: int, voltaram: int) -> Optional[float]:
            return round(100 * voltaram / pessoas, 1) if pessoas else None

        pessoas, voltaram = por_mes.get(mes_atual, [0, 0])
        return {
            "mes": mes_atual, "pessoas": pessoas, "voltaram": voltaram, "taxa": taxa(pessoas, voltaram),
            "frequencia": [{"faixa": nome, "pessoas": faixas[nome]} for nome, _, _ in FAIXAS],
            "meses": [{"mes": m, "pessoas": c[0], "voltaram": c[1], "taxa": taxa(c[0], c[1])} for m, c in sorted(por_mes.items())],
        }

    def exportar_csv(self, dias: int = 90, incluir_testes: bool = True) -> str:
        """Totais por dia, tipo, ferramenta, cliente, plataforma alegada e resultado (sem nenhum código de visitante)."""
        dias = max(1, min(int(dias), RETENCAO_DIAS))
        inicio = self._dias(dias)[0]
        with self._trava:
            linhas = self._db.execute(
                "SELECT dia, tipo, COALESCE(ferramenta, '') AS ferramenta, cliente, COALESCE(cliente_nome, '') AS cliente_nome, "
                "COALESCE(alegado, '') AS alegado, resultado, COUNT(*) AS quantidade, "
                "CAST(ROUND(AVG(duracao_ms)) AS INTEGER) AS duracao_media_ms "
                "FROM eventos WHERE dia >= :inicio AND (:testes OR cliente != 'teste') "
                "GROUP BY dia, tipo, ferramenta, cliente, cliente_nome, alegado, resultado ORDER BY dia, tipo, ferramenta, cliente",
                {"inicio": inicio, "testes": int(bool(incluir_testes))}).fetchall()
        saida = io.StringIO()
        escritor = csv.writer(saida, delimiter=";", lineterminator="\n")  # ";" abre direto no Excel em português
        escritor.writerow(["dia", "tipo", "ferramenta", "cliente", "cliente_nome", "plataforma_alegada", "resultado", "quantidade",
                           "duracao_media_ms"])
        for r in linhas:
            escritor.writerow([r["dia"], r["tipo"], r["ferramenta"], r["cliente"], _sem_formula(r["cliente_nome"]), r["alegado"],
                               r["resultado"], r["quantidade"], "" if r["duracao_media_ms"] is None else r["duracao_media_ms"]])
        return saida.getvalue()

    def contador_publico(self, validade_segundos: float = 60.0) -> Dict[str, Any]:
        """Quantos cálculos e consultas o conector já atendeu com sucesso (sem os testes). Guardado por um minuto."""
        agora = time.monotonic()
        if self._contador_cache and agora - self._contador_cache[0] < validade_segundos:
            return self._contador_cache[1]
        with self._trava:
            linha = self._db.execute("SELECT COUNT(*) AS n, MIN(dia) AS desde FROM eventos WHERE tipo = 'chamada' "
                                     "AND resultado = 'ok' AND cliente != 'teste'").fetchone()
        valor = {"chamadas_atendidas": int(linha["n"] or 0), "desde": linha["desde"],
                 "observacao": "Cálculos e consultas que terminaram com resultado, desde a data indicada (sem testes)."}
        self._contador_cache = (agora, valor)
        return valor

    def fechar(self) -> None:
        with self._trava:
            self._db.close()


def _sem_formula(texto: str) -> str:
    """Planilha não executa texto que começa com =, +, - ou @ (injeção de fórmula no CSV)."""
    return "'" + texto if texto[:1] in ("=", "+", "-", "@") else texto
