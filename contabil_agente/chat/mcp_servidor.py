"""Servidor MCP (Model Context Protocol) com as ferramentas da Maria Helena.

Um assistente de IA compatível com MCP (Claude Desktop, Claude Code, Cursor...) passa a usar as mesmas ferramentas do
chat: o modelo escolhe a ferramenta e preenche os argumentos; quem calcula, valida e confere é o código do sistema.

    python -m agente_v2.cli servidor-mcp

Transporte: stdio, uma mensagem JSON-RPC 2.0 por linha, em UTF-8 (o padrão do MCP para servidor local). O protocolo que
um servidor de ferramentas precisa é pequeno e está todo aqui, sem SDK: assim a imagem Docker e as dependências que o CI
audita não mudam. O servidor fala as duas eras do protocolo ("dual-era", na especificação 2026-07-28):
- a moderna (2026-07-28): sem handshake e sem estado. Cada pedido traz a versão e as capacidades do cliente no ``_meta``;
  há o ``server/discover``, todo resultado leva ``resultType`` e as listas dizem por quanto tempo valem (``ttlMs``);
- a legada (2025-11-25 e anteriores): ``initialize``, ``ping``, ``tools/list`` e ``tools/call``, para os clientes que ainda
  falam só ela. O cliente das duas eras sonda com o ``server/discover`` e fica na moderna.

As mesmas proteções do chat valem aqui:
- o resultado de cada ferramenta passa por ``blindar``: texto com cara de instrução escondida vira aviso;
- CPF, CNPJ, PIS e chave de acesso no resultado viram marcadores (``[CPF_1]``) e o resto passa pelo mascaramento da LGPD:
  o servidor não devolve identificador pessoal ao modelo;
- nada fica gravado: cada chamada é independente, sem banco e sem histórico.

``consultar_legislacao`` (busca na legislação, ``contabil_agente.rag``) entra na lista quando o índice existe
(``RAG_INDICE``); cada trecho volta com a citação exata e o link do planalto.gov.br, e passa pela mesma blindagem.

``documentos_recentes`` fica de fora: depende do histórico de documentos de uma empresa, que só existe na API com login.

O mesmo núcleo atende o conector remoto (``contabil_agente.conector``, em ``POST /mcp``): ele passa outro catálogo de
ferramentas e, a cada mensagem, a versão do protocolo que veio no cabeçalho HTTP (``tratar(..., versao=...)``). Assim o
servidor não guarda nada entre um pedido e outro, e um cliente nunca herda a versão combinada por outro.
"""

from __future__ import annotations

import json
import logging
import sys
import traceback
from datetime import date
from typing import Any, Callable, Dict, List, Optional, Protocol, TextIO

from contabil_agente.chat.ferramentas import Ferramentas, Pseudonimizador
from contabil_agente.security.injecao import AVISO_FERRAMENTA, blindar

logger = logging.getLogger(__name__)


def registrar_falha(log: logging.Logger, mensagem: str, *args: Any) -> None:
    """Registra a falha em andamento com o tipo do erro e onde ela aconteceu no código, sem a mensagem da exceção nem
    variáveis: a mensagem pode trazer valores do pedido, e a política de privacidade do conector diz que os argumentos
    das chamadas não são gravados."""
    tipo, _, rastro = sys.exc_info()
    onde = "".join(traceback.format_list(traceback.extract_tb(rastro))).rstrip() if rastro is not None else ""
    log.error(mensagem + " (%s)\n%s", *args, tipo.__name__ if tipo is not None else "?", onde)

VERSOES_DO_PROTOCOLO = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")  # legadas, com initialize; a primeira é a preferida
COM_SAIDA_ESTRUTURADA = ("2025-11-25", "2025-06-18")  # o structuredContent entrou na versão 2025-06-18
VERSOES_MODERNAS = ("2026-07-28",)  # sem handshake: a versão vem no _meta de cada pedido
META_VERSAO = "io.modelcontextprotocol/protocolVersion"
META_CAPACIDADES = "io.modelcontextprotocol/clientCapabilities"
META_SERVIDOR = "io.modelcontextprotocol/serverInfo"
VALIDADE_MS = 3_600_000  # a lista de ferramentas e a identidade não mudam enquanto o processo vive
SERVIDOR = {"name": "sovereign-accounting-agent", "title": "Sovereign Accounting Agent", "version": "1.0.0"}
FERRAMENTAS_EXPOSTAS = ("calcular", "tabela_vigente", "validar_identificadores", "conciliar_fechamento", "verificar_conformidade",
                         "consultar_legislacao")
INSTRUCOES = (
    "Ferramentas de Departamento Pessoal e contabilidade do Brasil. Todo valor em reais vem do motor de cálculo do sistema, "
    "com as tabelas oficiais da competência: use os números do resultado, sem refazer a conta. Se faltar dado, o resultado "
    "diz o que perguntar. Para o que a lei diz, use consultar_legislacao (quando estiver na lista) e cite cada trecho pela "
    "citação que vier, com o link."
)

# códigos de erro do JSON-RPC 2.0, e o do MCP para versão que o servidor não fala (2026-07-28)
ERRO_DE_LEITURA, PEDIDO_INVALIDO, METODO_INEXISTENTE, PARAMETROS_INVALIDOS, ERRO_INTERNO = -32700, -32600, -32601, -32602, -32603
VERSAO_NAO_SUPORTADA = -32022


def _resposta(ident: Any, resultado: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": ident, "result": resultado}


def _erro(ident: Any, codigo: int, mensagem: str, dados: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    erro: Dict[str, Any] = {"code": codigo, "message": mensagem}
    if dados is not None:
        erro["data"] = dados
    return {"jsonrpc": "2.0", "id": ident, "error": erro}


def _json_simples(valor: Any) -> Any:
    """Decimal, data e afins viram texto: o que volta ao cliente é JSON puro."""
    return json.loads(json.dumps(valor, ensure_ascii=False, default=str))


class Catalogo(Protocol):
    """O que o núcleo do protocolo precisa de um conjunto de ferramentas."""

    def definicoes(self) -> List[Dict[str, Any]]:
        """As ferramentas como o MCP as descreve (``name``, ``description``, ``inputSchema`` e o que mais houver)."""

    def executar(self, nome: str, argumentos: Dict[str, Any]) -> Any:
        """O resultado da ferramenta, de preferência um dicionário com ``status`` (``ok``, ``faltam_dados`` ou ``erro``)."""


class CatalogoDoChat:
    """As ferramentas do chat, para o servidor local (stdio): as mesmas descrições e o mesmo ``executar`` da conversa."""

    def __init__(self, ferramentas: Any):
        self._ferramentas = ferramentas
        esquemas = {e["function"]["name"]: e["function"] for e in ferramentas.esquemas}
        self._lista = [{"name": nome, "description": esquemas[nome]["description"], "inputSchema": esquemas[nome]["parameters"]}
                       for nome in FERRAMENTAS_EXPOSTAS if nome in esquemas]

    def definicoes(self) -> List[Dict[str, Any]]:
        return self._lista

    def executar(self, nome: str, argumentos: Dict[str, Any]) -> Any:
        return self._ferramentas.executar(nome, argumentos)


# Quem atende por HTTP fica sabendo o que aconteceu em cada tools/call, sem reler a resposta: o nome da ferramenta e o
# resultado já blindado (com "status": "ok", "faltam_dados" ou "erro"). É assim que o conector conta o uso.
AoChamar = Callable[[str, Dict[str, Any]], None]


def resposta_de_ferramenta(ident: Any, resultado: Dict[str, Any], estruturado: bool, moderno: bool = False) -> Dict[str, Any]:
    """O resultado de um tools/call no formato do MCP: o texto (JSON compacto) e, quando a versão tem, o structuredContent."""
    saida: Dict[str, Any] = {"content": [{"type": "text", "text": Ferramentas.resumo_json(resultado)}],
                             "isError": resultado.get("status") == "erro"}
    if estruturado:
        saida["structuredContent"] = resultado
    if moderno:
        saida["resultType"] = "complete"
    return _resposta(ident, saida)


class ServidorMCP:
    """Atende as mensagens JSON-RPC de um cliente MCP: ``tratar`` recebe uma mensagem e devolve a resposta (ou ``None``).

    ``catalogo``: as ferramentas oferecidas (padrão: as do chat). ``servidor`` e ``instrucoes``: a identidade e o texto
    que o cliente recebe no ``initialize`` e no ``server/discover``.
    """

    def __init__(self, ferramentas: Optional[Any] = None, hoje: Optional[date] = None, catalogo: Optional[Catalogo] = None,
                 servidor: Optional[Dict[str, str]] = None, instrucoes: str = INSTRUCOES):
        if catalogo is None:
            if ferramentas is None:
                from contabil_agente.rag.busca import legislacao_do_ambiente  # a busca só carrega se o servidor subir sem ferramentas prontas

                ferramentas = Ferramentas("mcp-local", hoje=hoje, legislacao=legislacao_do_ambiente())
            catalogo = CatalogoDoChat(ferramentas)
        self._catalogo = catalogo
        self._lista = list(catalogo.definicoes())
        self._nomes = frozenset(f["name"] for f in self._lista)
        self._servidor = dict(servidor or SERVIDOR)
        self._instrucoes = instrucoes
        self.versao: Optional[str] = None  # a versão do protocolo combinada no initialize (só no stdio, que tem um cliente só)

    @property
    def ferramentas(self) -> List[Dict[str, Any]]:
        return self._lista

    def tratar(self, mensagem: Any, versao: Optional[str] = None, ao_chamar: Optional[AoChamar] = None) -> Optional[Dict[str, Any]]:
        """Responde a uma mensagem.

        ``versao``: só para transporte sem estado (HTTP). É a versão legada que o cliente declarou no cabeçalho deste
        pedido. Com ela, o ``initialize`` não guarda nada no servidor e o ``tools/call`` usa essa versão, e não a de outro
        cliente. ``ao_chamar``: recebe o nome e o status de cada ferramenta executada.
        """
        if isinstance(mensagem, dict) and "method" not in mensagem and ("result" in mensagem or "error" in mensagem):
            return None  # resposta do cliente: este servidor não faz pedidos, não há o que responder
        if not isinstance(mensagem, dict) or mensagem.get("jsonrpc") != "2.0" or not isinstance(mensagem.get("method"), str):
            return _erro(mensagem.get("id") if isinstance(mensagem, dict) else None, PEDIDO_INVALIDO, "Invalid Request")
        if "id" not in mensagem:
            return None  # notificação (notifications/initialized, notifications/cancelled): não tem resposta
        ident, metodo, params = mensagem["id"], mensagem["method"], mensagem.get("params") or {}
        if not isinstance(params, dict):
            return _erro(ident, PARAMETROS_INVALIDOS, "params precisa ser um objeto")
        meta = params.get("_meta")
        if (isinstance(meta, dict) and META_VERSAO in meta) or metodo == "server/discover":
            return self._tratar_moderno(ident, metodo, params, meta if isinstance(meta, dict) else {}, ao_chamar)
        try:
            if metodo == "initialize":
                return _resposta(ident, self._iniciar(params, guardar=versao is None))
            if metodo == "ping":
                return _resposta(ident, {})
            if metodo == "tools/list":
                return _resposta(ident, {"tools": self._lista})
            if metodo == "tools/call":
                return self._chamar(ident, params, estruturado=(versao or self.versao) in COM_SAIDA_ESTRUTURADA, ao_chamar=ao_chamar)
        except Exception as exc:  # noqa: BLE001 - um erro numa mensagem não derruba o servidor
            registrar_falha(logger, "MCP: falha ao tratar %s", metodo)
            return _erro(ident, ERRO_INTERNO, f"Internal error ({type(exc).__name__})")
        return _erro(ident, METODO_INEXISTENTE, f"Method not found: {metodo}")

    def _tratar_moderno(self, ident: Any, metodo: str, params: Dict[str, Any], meta: Dict[str, Any],
                        ao_chamar: Optional[AoChamar] = None) -> Dict[str, Any]:
        """Pedido da era moderna (2026-07-28): sem handshake e sem estado. A versão e as capacidades vêm no ``_meta``; sem
        elas o pedido é malformado (-32602). Versão que o servidor não fala volta com as que ele fala (-32022)."""
        versao = meta.get(META_VERSAO)
        if not isinstance(versao, str) or not isinstance(meta.get(META_CAPACIDADES), dict):
            return _erro(ident, PARAMETROS_INVALIDOS, f"_meta precisa de {META_VERSAO} e {META_CAPACIDADES}")
        if versao not in VERSOES_MODERNAS:
            return _erro(ident, VERSAO_NAO_SUPORTADA, "Unsupported protocol version",
                         {"supported": list(VERSOES_MODERNAS), "requested": versao})
        try:
            if metodo == "server/discover":
                return _resposta(ident, {"resultType": "complete", "supportedVersions": list(VERSOES_MODERNAS),
                                         "capabilities": {"tools": {}}, "_meta": {META_SERVIDOR: dict(self._servidor)},
                                         "instructions": self._instrucoes, "ttlMs": VALIDADE_MS, "cacheScope": "public"})
            if metodo == "tools/list":  # sempre na mesma ordem, o que ajuda o cache do cliente
                return _resposta(ident, {"resultType": "complete", "tools": self._lista, "ttlMs": VALIDADE_MS,
                                         "cacheScope": "public"})
            if metodo == "tools/call":
                return self._chamar(ident, params, estruturado=True, moderno=True, ao_chamar=ao_chamar)
        except Exception as exc:  # noqa: BLE001 - um erro numa mensagem não derruba o servidor
            registrar_falha(logger, "MCP: falha ao tratar %s", metodo)
            return _erro(ident, ERRO_INTERNO, f"Internal error ({type(exc).__name__})")
        return _erro(ident, METODO_INEXISTENTE, f"Method not found: {metodo}")  # ping e initialize saíram da era moderna

    def _iniciar(self, params: Dict[str, Any], guardar: bool = True) -> Dict[str, Any]:
        pedida = params.get("protocolVersion")
        versao = pedida if pedida in VERSOES_DO_PROTOCOLO else VERSOES_DO_PROTOCOLO[0]
        if guardar:
            self.versao = versao
        return {"protocolVersion": versao, "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": dict(self._servidor), "instructions": self._instrucoes}

    def _chamar(self, ident: Any, params: Dict[str, Any], estruturado: bool, moderno: bool = False,
                ao_chamar: Optional[AoChamar] = None) -> Dict[str, Any]:
        nome, argumentos = params.get("name"), params.get("arguments")
        if nome not in self._nomes:
            return _erro(ident, PARAMETROS_INVALIDOS, f"Unknown tool: {nome}")
        if argumentos is None:
            argumentos = {}
        if not isinstance(argumentos, dict):
            return _erro(ident, PARAMETROS_INVALIDOS, "arguments precisa ser um objeto")
        resultado, motivos = blindar(self._catalogo.executar(nome, argumentos))
        if not isinstance(resultado, dict):
            resultado = {"status": "ok", "resultado": resultado}
        if motivos:
            logger.warning("MCP: resultado de %s blindado (%s)", nome, ", ".join(motivos))
            resultado["aviso_do_sistema"] = AVISO_FERRAMENTA
        resultado = _json_simples(Pseudonimizador().ocultar_valor(resultado))
        if ao_chamar is not None:
            ao_chamar(str(nome), resultado)
        return resposta_de_ferramenta(ident, resultado, estruturado, moderno)


def servir(entrada: Optional[TextIO] = None, saida: Optional[TextIO] = None, servidor: Optional[ServidorMCP] = None) -> int:
    """Lê uma mensagem por linha da entrada e escreve cada resposta numa linha da saída, até a entrada fechar."""
    if entrada is None:
        entrada = sys.stdin
        if hasattr(entrada, "reconfigure"):
            entrada.reconfigure(encoding="utf-8")
    if saida is None:
        saida = sys.stdout
        if hasattr(saida, "reconfigure"):
            saida.reconfigure(encoding="utf-8", newline="\n")
    servidor = servidor or ServidorMCP()
    for linha in entrada:
        if not linha.strip():
            continue
        try:
            mensagem = json.loads(linha)
        except json.JSONDecodeError:
            resposta: Any = _erro(None, ERRO_DE_LEITURA, "Parse error")
        else:
            if isinstance(mensagem, list):  # lote, da versão 2025-03-26 do protocolo
                respostas = [r for r in (servidor.tratar(m) for m in mensagem) if r is not None]
                resposta = respostas or (None if mensagem else _erro(None, PEDIDO_INVALIDO, "Invalid Request"))
            else:
                resposta = servidor.tratar(mensagem)
        if resposta is not None:
            saida.write(json.dumps(resposta, ensure_ascii=False, default=str) + "\n")
            saida.flush()
    return 0
