"""Streamable HTTP do MCP para o conector remoto, sem estado e sem SSE (cada POST volta com um JSON).

Fala as duas eras do protocolo no mesmo endereço:
- moderna (2026-07-28): todo POST traz ``MCP-Protocol-Version`` e ``Mcp-Method`` (e ``Mcp-Name`` no ``tools/call``), e os
  valores têm de bater com o corpo; senão 400 com ``HeaderMismatch`` (-32020). Versão que o servidor não fala: 400 com
  ``UnsupportedProtocolVersionError`` (-32022) e a lista das que ele fala. Método que não existe: 404 com -32601;
- legada (2025-11-25 e anteriores): ``initialize`` e depois o cabeçalho ``MCP-Protocol-Version`` (sem ele, vale 2025-03-26).
  A sessão é opcional nessa era; o servidor manda um ``Mcp-Session-Id`` assinado que guarda só o nome do programa cliente,
  a versão combinada e um número aleatório, e assim continua sem estado. Sessão ilegível não derruba nada: o pedido é
  atendido do mesmo jeito.

Em qualquer era: notificação e resposta do cliente recebem 202 sem corpo; GET e DELETE, 405 (não há fluxo SSE nem
encerramento de sessão); lote JSON-RPC é recusado (saiu do protocolo em 2025-06-18); ``Origin`` presente e fora da lista
recebe 403 (proteção contra DNS rebinding, exigida pela especificação).

Plataforma é o que o pedido diz ser (nome, campos ``openai/*``, User-Agent) e o IP de origem confirma (``faixas.py``):
o Claude e o ChatGPT só contam como tais de dentro das faixas que a Anthropic e a OpenAI publicam. Quem diz ser uma delas
e chama de fora vira ``nao_verificada`` (plataforma não verificada): tem um limite por IP intermediário (300 por minuto,
para não barrar quem usa o ChatGPT de verdade por um IP que ainda não entrou na lista), o ``openai/subject`` é ignorado e
nada vira pessoa. O nome declarado e a plataforma alegada ficam no registro. Plataforma sem lista publicada segue pela
declaração.

Proteções do conector: limite de taxa por cliente, por IP e global; capacidade (poucas execuções ao mesmo tempo, fila curta
e tempo máximo, com a busca na legislação à parte); limite de tamanho (na rota); validação dos argumentos (no catálogo); a
blindagem de saída do núcleo; e o registro de uso anônimo (``uso.py``). O IP só existe em memória, no limite de taxa (por
até um minuto) e na conferência da plataforma; não vira código de visitante e não vai para log nem para o banco.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, Mapping, Optional, Tuple

from contabil_agente.chat.mcp_servidor import (
    ERRO_DE_LEITURA, ERRO_INTERNO, META_VERSAO, METODO_INEXISTENTE, PARAMETROS_INVALIDOS, PEDIDO_INVALIDO,
    COM_SAIDA_ESTRUTURADA, VERSAO_NAO_SUPORTADA, VERSOES_DO_PROTOCOLO, VERSOES_MODERNAS, ServidorMCP, registrar_falha,
    resposta_de_ferramenta,
)

from .faixas import FaixasDasPlataformas
from .limites import Execucao, LimiteDeTaxa, permitir_todos
from .uso import Evento, RegistroDeUso

logger = logging.getLogger(__name__)

CABECALHO_INCOMPATIVEL = -32020
VERSAO_LEGADA_PADRAO = "2025-03-26"  # a especificação manda assumir esta quando o cabeçalho não vem
META_CLIENTE = "io.modelcontextprotocol/clientInfo"
TAMANHO_MAXIMO = 64 * 1024  # um pedido MCP de cálculo cabe com folga em poucos KB
ORIGENS_PADRAO = ("https://claude.ai", "https://claude.com", "https://chatgpt.com", "https://chat.openai.com",
                  "http://localhost:6274", "http://127.0.0.1:6274")  # as duas últimas: o MCP Inspector, no modo direto
PLATAFORMAS = ("claude", "chatgpt")
NAO_VERIFICADA = "nao_verificada"  # disse ser o Claude ou o ChatGPT e chamou de fora das faixas publicadas
_NOME_DO_CLIENTE = re.compile(r"[^a-z0-9 ._/-]")
_BASE64_NO_CABECALHO = re.compile(r"^=\?base64\?(.*)\?=$")


@dataclass(frozen=True)
class Pedido:
    metodo: str
    cabecalhos: Mapping[str, str]  # nomes em minúsculas
    corpo: bytes
    ip: str


@dataclass
class Resposta:
    status: int
    corpo: Any = None
    cabecalhos: Dict[str, str] = field(default_factory=dict)


@dataclass
class Limites:
    """Os limites de taxa. ``por_usuario`` vale para quem tem código de pessoa (ChatGPT) ou sessão; ``por_ip_direto``
    para quem chama direto; ``por_ip_plataforma`` para o Claude e o ChatGPT confirmados pelo IP, que saem por poucos IPs
    compartilhados por muita gente; ``por_ip_nao_verificada`` para quem diz ser uma delas de fora das faixas: um meio-termo
    entre barrar um usuário de verdade e dar a um falsário a cota inteira da plataforma."""

    por_usuario: LimiteDeTaxa = field(default_factory=lambda: LimiteDeTaxa(30, 60))
    legislacao_por_usuario: LimiteDeTaxa = field(default_factory=lambda: LimiteDeTaxa(12, 60))
    por_ip_direto: LimiteDeTaxa = field(default_factory=lambda: LimiteDeTaxa(30, 60))
    por_ip_plataforma: LimiteDeTaxa = field(default_factory=lambda: LimiteDeTaxa(1200, 60))
    por_ip_nao_verificada: LimiteDeTaxa = field(default_factory=lambda: LimiteDeTaxa(300, 60))
    pedidos_por_ip: LimiteDeTaxa = field(default_factory=lambda: LimiteDeTaxa(1500, 60))
    global_de_chamadas: LimiteDeTaxa = field(default_factory=lambda: LimiteDeTaxa(3000, 60, max_chaves=4))
    global_de_legislacao: LimiteDeTaxa = field(default_factory=lambda: LimiteDeTaxa(300, 60, max_chaves=4))


@dataclass
class Capacidade:
    """Quantas execuções ao mesmo tempo, quantas na fila e por quanto tempo, no máximo. A busca na legislação usa o índice e
    o reordenador, mais pesados que um cálculo, e tem a sua própria vaga."""

    calculos: Execucao = field(default_factory=lambda: Execucao(vagas=2, fila=8, tempo_maximo=10, nome="conector-calculo"))
    legislacao: Execucao = field(default_factory=lambda: Execucao(vagas=1, fila=3, tempo_maximo=25, nome="conector-legislacao"))

    def encerrar(self) -> None:
        self.calculos.encerrar()
        self.legislacao.encerrar()


def _erro(ident: Any, codigo: int, mensagem: str, dados: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    erro: Dict[str, Any] = {"code": codigo, "message": mensagem}
    if dados is not None:
        erro["data"] = dados
    return {"jsonrpc": "2.0", "id": ident, "error": erro}


def nome_do_cliente(nome: Any) -> str:
    """O nome do programa cliente (``clientInfo.name``) limpo e curto: só serve para o painel."""
    return _NOME_DO_CLIENTE.sub("", str(nome or "").lower())[:40].strip()


def classificar_cliente(nome: str, meta: Mapping[str, Any], agente: str) -> str:
    """O cliente que o pedido diz ser: ``claude``, ``chatgpt``, ``teste`` ou ``outro``, pelo ``clientInfo``, pelos campos
    ``openai/*`` e pelo User-Agent. É só a declaração, que qualquer um escreve: quem confirma é o IP (``TransporteHTTP``).
    O Claude Code roda no computador da pessoa e chama direto, sem passar pela Anthropic: conta como ``outro``."""
    agente = agente.lower()
    if nome.startswith("sovereign-teste"):
        return "teste"
    if nome.startswith("claude-code") or (not nome and "claude-code" in agente):
        return "outro"
    if any(str(k).startswith("openai/") for k in meta) or "openai" in nome or "chatgpt" in nome:
        return "chatgpt"
    if "anthropic" in nome or "claude" in nome:
        return "claude"
    if "openai" in agente or "chatgpt" in agente:
        return "chatgpt"
    if "anthropic" in agente or "claude" in agente:
        return "claude"
    return "outro"


def _texto_do_cabecalho(valor: Optional[str]) -> Optional[str]:
    """Valor de ``Mcp-Name``: ASCII puro ou ``=?base64?...?=`` (para nomes fora do ASCII)."""
    if valor is None:
        return None
    m = _BASE64_NO_CABECALHO.match(valor.strip())
    if not m:
        return valor.strip()
    try:
        return base64.b64decode(m.group(1), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return None


class Sessoes:
    """Sessão legada assinada: ``s1.<dados>.<assinatura>``. Não há tabela de sessões; a assinatura basta."""

    def __init__(self, chave: bytes):
        if len(chave) < 32:
            raise ValueError("A chave das sessões precisa de pelo menos 32 bytes.")
        self._chave = chave

    def _assinar(self, dados: bytes) -> str:
        return base64.urlsafe_b64encode(hmac.new(self._chave, dados, hashlib.sha256).digest()[:18]).decode().rstrip("=")

    def emitir(self, cliente: str, nome: str, versao: str) -> str:
        dados = json.dumps({"c": cliente, "n": nome, "v": versao, "r": secrets.token_hex(8)}, separators=(",", ":")).encode()
        corpo = base64.urlsafe_b64encode(dados).decode().rstrip("=")
        return f"s1.{corpo}.{self._assinar(dados)}"

    def ler(self, token: Optional[str]) -> Optional[Dict[str, str]]:
        if not token or len(token) > 512 or not token.startswith("s1."):
            return None
        try:
            _, corpo, assinatura = token.split(".")
            dados = base64.urlsafe_b64decode(corpo + "=" * (-len(corpo) % 4))
        except (ValueError, binascii.Error):
            return None
        if not hmac.compare_digest(self._assinar(dados), assinatura):
            return None
        try:
            lido = json.loads(dados)
        except ValueError:
            return None
        return lido if isinstance(lido, dict) else None


class TransporteHTTP:
    def __init__(self, servidor: ServidorMCP, chave_de_sessao: bytes, registro: Optional[RegistroDeUso] = None,
                 origens: Iterable[str] = ORIGENS_PADRAO, limites: Optional[Limites] = None,
                 ao_registrar: Optional[Callable[[Evento], None]] = None, relogio: Callable[[], float] = time.perf_counter,
                 capacidade: Optional[Capacidade] = None, faixas: Optional[FaixasDasPlataformas] = None):
        self._servidor = servidor
        self.faixas = faixas if faixas is not None else FaixasDasPlataformas.da_imagem()
        self.capacidade = capacidade or Capacidade()
        self._sessoes = Sessoes(chave_de_sessao)
        self._registro = registro
        self._origens = frozenset(o.rstrip("/").lower() for o in origens if o)
        self._limites = limites or Limites()
        self._ao_registrar = ao_registrar
        self._relogio = relogio
        self._legislacao = "consultar_legislacao"
        self._nomes = frozenset(f["name"] for f in servidor.ferramentas)

    # -------------------------------------------------------------------------------------------- entrada
    def atender(self, pedido: Pedido) -> Resposta:
        cab = pedido.cabecalhos
        origem = cab.get("origin")
        if origem is not None and origem.rstrip("/").lower() not in self._origens:
            return Resposta(403, _erro(None, PEDIDO_INVALIDO, "Origin not allowed"))
        if pedido.metodo != "POST":
            return Resposta(405, _erro(None, PEDIDO_INVALIDO, "Method not allowed: this endpoint accepts POST only "
                                                              "(no SSE stream, no session termination)"), {"Allow": "POST"})
        tipo = cab.get("content-type", "").split(";")[0].strip().lower()
        if tipo != "application/json":
            return Resposta(415, _erro(None, PEDIDO_INVALIDO, "Content-Type must be application/json"))
        aceita = cab.get("accept")
        if aceita and not any(t in aceita for t in ("application/json", "*/*", "application/*")):
            return Resposta(406, _erro(None, PEDIDO_INVALIDO, "Accept must include application/json"))
        cabe, espera = self._limites.pedidos_por_ip.permitir(pedido.ip)
        if not cabe:
            return Resposta(429, _erro(None, PEDIDO_INVALIDO, f"Too many requests. Try again in {espera} s."),
                            {"Retry-After": str(espera)})
        if len(pedido.corpo) > TAMANHO_MAXIMO:  # a rota já corta antes; aqui é a segunda trava
            return Resposta(413, _erro(None, PEDIDO_INVALIDO, "Request body too large"))
        try:
            mensagem = json.loads(pedido.corpo.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return Resposta(400, _erro(None, ERRO_DE_LEITURA, "Parse error"))
        if isinstance(mensagem, list):
            return Resposta(400, _erro(None, PEDIDO_INVALIDO, "Batch requests are not supported"))
        if not isinstance(mensagem, dict):
            return Resposta(400, _erro(None, PEDIDO_INVALIDO, "Invalid Request"))
        if "method" not in mensagem and ("result" in mensagem or "error" in mensagem):
            return Resposta(202)  # resposta do cliente: este servidor não faz pedidos
        if mensagem.get("jsonrpc") != "2.0" or not isinstance(mensagem.get("method"), str):
            return Resposta(400, _erro(mensagem.get("id"), PEDIDO_INVALIDO, "Invalid Request"))
        if "id" not in mensagem:
            return Resposta(202)  # notificação: aceita, sem corpo
        try:
            return self._pedido(pedido, mensagem)
        except Exception:  # noqa: BLE001 - nada de rastro para fora
            registrar_falha(logger, "Conector: falha inesperada no transporte")
            return Resposta(500, _erro(mensagem.get("id"), ERRO_INTERNO, "Internal error"))

    # -------------------------------------------------------------------------------------------- pedido
    def _pedido(self, pedido: Pedido, mensagem: Dict[str, Any]) -> Resposta:
        cab = pedido.cabecalhos
        ident, metodo = mensagem["id"], mensagem["method"]
        params = mensagem.get("params") if isinstance(mensagem.get("params"), dict) else {}
        meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
        versao_cab = cab.get("mcp-protocol-version")
        moderno = META_VERSAO in meta or metodo == "server/discover" or versao_cab in VERSOES_MODERNAS
        todas = list(VERSOES_MODERNAS) + list(VERSOES_DO_PROTOCOLO)
        if versao_cab is not None and versao_cab not in todas:
            return Resposta(400, _erro(ident, VERSAO_NAO_SUPORTADA, "Unsupported protocol version",
                                       {"supported": todas, "requested": versao_cab}))
        if moderno:
            problema = self._conferir_cabecalhos_modernos(cab, metodo, params, meta)
            if problema:
                return Resposta(400, _erro(ident, CABECALHO_INCOMPATIVEL, problema))
            if META_VERSAO not in meta:  # pedido moderno sem o _meta: malformado (a versão e as capacidades vêm nele)
                return Resposta(400, _erro(ident, PARAMETROS_INVALIDOS, f"_meta must include {META_VERSAO} and "
                                                                        "io.modelcontextprotocol/clientCapabilities"))
            versao = versao_cab
        else:
            versao = versao_cab or (None if metodo == "initialize" else VERSAO_LEGADA_PADRAO)
        sessao = None if moderno else self._sessoes.ler(cab.get("mcp-session-id"))
        info = meta.get(META_CLIENTE) if isinstance(meta.get(META_CLIENTE), dict) else {}
        if metodo == "initialize" and isinstance(params.get("clientInfo"), dict):
            info = params["clientInfo"]
        nome = nome_do_cliente(info.get("name") or (sessao or {}).get("n"))
        declarado = classificar_cliente(nome, meta, cab.get("user-agent", ""))
        if declarado == "outro" and sessao and sessao.get("c") in ("claude", "chatgpt", "teste"):
            declarado = sessao["c"]  # a sessão guarda o que o cliente disse no initialize; o IP é conferido de novo aqui
        cliente, alegado = self._conferir_plataforma(declarado, pedido.ip)
        sinal, base = self._sinal(meta, sessao, cliente)
        if metodo == "tools/call":
            return self._chamada(pedido, mensagem, versao, moderno, cliente, nome, sinal, base, alegado)
        inicio = self._relogio()
        resposta = self._servidor.tratar(mensagem, versao=None if moderno else (versao or VERSAO_LEGADA_PADRAO))
        cabecalhos: Dict[str, str] = {}
        if metodo in ("initialize", "server/discover") and resposta and "result" in resposta:
            negociada = resposta["result"].get("protocolVersion") or versao
            if metodo == "initialize":
                cabecalhos["Mcp-Session-Id"] = self._sessoes.emitir(declarado, nome, str(negociada))
                if base != "usuario":  # a sessão acabou de nascer: é ela que as chamadas seguintes vão trazer
                    sinal, base = self._sinal(meta, self._sessoes.ler(cabecalhos["Mcp-Session-Id"]), cliente)
            self._registrar(Evento("conexao", cliente, "ok", None, nome or None, str(negociada),
                                   int((self._relogio() - inicio) * 1000), sinal, base, alegado))
        return Resposta(self._status(resposta, moderno), resposta, cabecalhos)

    def _conferir_cabecalhos_modernos(self, cab: Mapping[str, str], metodo: str, params: Dict[str, Any],
                                      meta: Mapping[str, Any]) -> Optional[str]:
        versao_cab, versao_meta = cab.get("mcp-protocol-version"), meta.get(META_VERSAO)
        if versao_cab is None:
            return "Missing MCP-Protocol-Version header"
        if versao_meta is not None and versao_meta != versao_cab:
            return f"Header mismatch: MCP-Protocol-Version header value '{versao_cab}' does not match body value '{versao_meta}'"
        metodo_cab = cab.get("mcp-method")
        if metodo_cab is None:
            return "Missing Mcp-Method header"
        if metodo_cab != metodo:
            return f"Header mismatch: Mcp-Method header value '{metodo_cab}' does not match body value '{metodo}'"
        if metodo == "tools/call":
            nome_cab = _texto_do_cabecalho(cab.get("mcp-name"))
            if nome_cab is None:
                return "Missing Mcp-Name header"
            if nome_cab != params.get("name"):
                return f"Header mismatch: Mcp-Name header value '{nome_cab}' does not match body value '{params.get('name')}'"
        return None

    def _conferir_plataforma(self, declarado: str, ip: str) -> Tuple[str, Optional[str]]:
        """``(cliente, plataforma alegada sem confirmação)``. Quem diz ser o Claude ou o ChatGPT e chama de fora das faixas
        publicadas vira ``nao_verificada``, e a plataforma alegada vai para o registro (a fatia dessas chamadas mostra
        quanto do uso real chega por IP fora da lista, ou uma lista velha). Plataforma sem lista publicada fica como declarou."""
        if declarado not in PLATAFORMAS or self.faixas.confere(declarado, ip) is not False:
            return declarado, None
        return NAO_VERIFICADA, declarado

    @staticmethod
    def _sinal(meta: Mapping[str, Any], sessao: Optional[Dict[str, str]], cliente: str) -> Tuple[Optional[str], Optional[str]]:
        """O que identifica o visitante (só entra no HMAC do registro e no limite, nunca no banco como está): o código anônimo
        que o ChatGPT manda, se a chamada veio mesmo do ChatGPT, ou o número aleatório da sessão que este servidor criou.
        Sem nenhum dos dois, a chamada conta sem visitante: o IP nunca vira código."""
        if cliente == "chatgpt":
            usuario = meta.get("openai/subject")
            if isinstance(usuario, str) and 0 < len(usuario) <= 256:
                return usuario, "usuario"
        if sessao and sessao.get("r"):
            return str(sessao["r"]), "sessao"
        return None, None

    # -------------------------------------------------------------------------------------------- tools/call
    def _chamada(self, pedido: Pedido, mensagem: Dict[str, Any], versao: Optional[str], moderno: bool, cliente: str,
                 nome: str, sinal: Optional[str], base: Optional[str], alegado: Optional[str] = None) -> Resposta:
        ident = mensagem["id"]
        params = mensagem.get("params") if isinstance(mensagem.get("params"), dict) else {}
        ferramenta = str(params.get("name") or "")
        if ferramenta not in self._nomes:  # nome inventado não vira linha no banco nem rótulo de métrica
            ferramenta = "desconhecida"
        estruturado = moderno or versao in COM_SAIDA_ESTRUTURADA
        bloqueio = self._conferir_limites(pedido, cliente, ferramenta, sinal, base)
        if bloqueio:
            self._registrar(Evento("chamada", cliente, "limite", ferramenta or None, nome or None, versao, 0, sinal, base, alegado))
            resultado = {"status": "erro", "codigo": "limite", "mensagem": bloqueio}
            return Resposta(200, resposta_de_ferramenta(ident, resultado, estruturado, moderno))
        visto: Dict[str, Any] = {}

        def rodar() -> Optional[Dict[str, Any]]:
            inicio = self._relogio()
            saida = self._servidor.tratar(mensagem, versao=None if moderno else versao,
                                          ao_chamar=lambda n, r: visto.update(nome=n, resultado=r))
            visto["duracao"] = int((self._relogio() - inicio) * 1000)
            return saida

        execucao = self.capacidade.legislacao if ferramenta == self._legislacao else self.capacidade.calculos
        comeco = self._relogio()
        situacao, resposta = execucao.executar(rodar)
        if situacao != Execucao.OK:
            if situacao == Execucao.OCUPADO:
                mensagem_de_erro = "O serviço está ocupado agora. Tente de novo em alguns segundos."
            else:
                mensagem_de_erro = (f"A chamada passou do tempo máximo de {execucao.tempo_maximo:g} segundos. "
                                    f"Tente de novo em instantes.")
            esperou = int((self._relogio() - comeco) * 1000)
            self._registrar(Evento("chamada", cliente, situacao, ferramenta, nome or None, versao, esperou, sinal, base, alegado))
            resultado = {"status": "erro", "codigo": situacao, "mensagem": mensagem_de_erro}
            return Resposta(200, resposta_de_ferramenta(ident, resultado, estruturado, moderno))
        if "resultado" in visto:
            r = visto["resultado"]
            status = str(r.get("status") or "ok")
            codigo = str(r.get("codigo") or "")
            final = codigo if status == "erro" and codigo in ("entrada_invalida", "falha_interna") else status
            self._registrar(Evento("chamada", cliente, final, visto["nome"], nome or None, versao, visto.get("duracao", 0),
                                   sinal, base, alegado))
        return Resposta(self._status(resposta, moderno), resposta)

    def _conferir_limites(self, pedido: Pedido, cliente: str, ferramenta: str, sinal: Optional[str],
                          base: Optional[str]) -> Optional[str]:
        """Do limite mais pessoal ao global. O pedido conta em todos ou em nenhum (``permitir_todos``)."""
        lim = self._limites
        legislacao = ferramenta == self._legislacao
        plataforma = cliente in PLATAFORMAS  # já confirmadas pelo IP: saem por poucos IPs, compartilhados por muita gente
        nao_verificada = cliente == NAO_VERIFICADA
        if base in ("usuario", "sessao") and sinal:
            pessoa: Optional[str] = f"{base}:{sinal}"
        else:
            pessoa = None if plataforma or nao_verificada else f"ip:{pedido.ip}"
        verificacoes = []
        if pessoa and pessoa != f"ip:{pedido.ip}":
            verificacoes.append((lim.por_usuario, pessoa, "pessoa"))
        if legislacao and pessoa:
            verificacoes.append((lim.legislacao_por_usuario, pessoa, "pessoa"))
        por_ip = lim.por_ip_plataforma if plataforma else lim.por_ip_nao_verificada if nao_verificada else lim.por_ip_direto
        verificacoes.append((por_ip, pedido.ip, "rede"))
        verificacoes.append((lim.global_de_chamadas, "global", "servico"))
        if legislacao:
            verificacoes.append((lim.global_de_legislacao, "global", "servico"))
        barrado = permitir_todos([(limite, chave) for limite, chave, _ in verificacoes])
        if barrado is None:
            return None
        posicao, limite, espera = barrado
        alcance = verificacoes[posicao][2]
        if alcance == "servico":
            return f"O serviço está recebendo muitos pedidos agora. Tente de novo em {espera} segundos."
        quem = "cada usuário" if alcance == "pessoa" else "esta rede"
        return f"Limite de uso atingido: no máximo {limite.maximo} chamadas por minuto para {quem}. Tente de novo em {espera} segundos."

    # -------------------------------------------------------------------------------------------- saída
    @staticmethod
    def _status(resposta: Optional[Dict[str, Any]], moderno: bool) -> int:
        if resposta is None:
            return 202
        erro = resposta.get("error")
        if not isinstance(erro, dict):
            return 200
        codigo = erro.get("code")
        if codigo in (ERRO_DE_LEITURA, PEDIDO_INVALIDO):
            return 400
        if moderno:
            if codigo == METODO_INEXISTENTE:
                return 404
            if codigo in (PARAMETROS_INVALIDOS, VERSAO_NAO_SUPORTADA, CABECALHO_INCOMPATIVEL, -32021):
                return 400
        if codigo == ERRO_INTERNO:
            return 500
        return 200

    def _registrar(self, evento: Evento) -> None:
        if self._registro is not None:
            self._registro.registrar(evento)
        if self._ao_registrar is not None:
            try:
                self._ao_registrar(evento)
            except Exception:  # noqa: BLE001 - métrica não derruba o cálculo
                logger.warning("Conector: falha ao atualizar as métricas")
