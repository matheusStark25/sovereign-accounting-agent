"""O conector remoto na API: ``POST /mcp`` (o servidor MCP por HTTP), o painel privado do uso e o contador público.

- ``/mcp``: aberto, sem login, só ferramentas de leitura e cálculo (``contabil_agente.conector``);
- ``/mcp/health``: a saúde do conector, para a volta automática de versão e o vigia externo. Faz um cálculo de verdade pelo
  núcleo do MCP (sem limite de taxa e sem contar como uso) e responde 200 ou 503; o resultado vale por 10 segundos;
- ``/.well-known/openai-apps-challenge``: o código da verificação do domínio na OpenAI (variável ``OPENAI_APPS_CHALLENGE``
  ou o arquivo ``agente_v2/web/.well-known/openai-apps-challenge``);
- ``/api/v1/conector/uso`` e ``/api/v1/conector/uso.csv``: o painel, só para quem administra o sistema e com a verificação em
  duas etapas ativa;
- ``/api/v1/conector/contador``: o número público de cálculos atendidos (sem testes).

O log de acesso do uvicorn não registra as chamadas ao ``/mcp``: quem usa o conector não deixa IP em log da aplicação.

As faixas de IP do Claude e do ChatGPT (``contabil_agente.conector.faixas``) começam pela cópia da imagem. Fora do modo dev,
uma thread baixa as listas oficiais enquanto o servidor está no ar: a da OpenAI a cada 6 horas e a da Anthropic a cada 24.
Ela começa quando o app sobe e para quando ele desce (o ciclo de vida do ASGI, que o uvicorn roda); só criar o app, como
fazem os testes, não baixa nada nem deixa thread para trás.

Os pedidos ao ``/mcp`` rodam num grupo de threads só deles (``linhas``), e não no grupo do resto da API: uma enxurrada no
conector não trava o sistema web. Com ``fila`` pedidos já esperando thread, o próximo recebe 503 na hora, com Retry-After.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Optional

from anyio import CapacityLimiter, to_thread
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from prometheus_client import Counter, Histogram

from contabil_agente.chat.mcp_servidor import VERSOES_DO_PROTOCOLO, VERSOES_MODERNAS, ServidorMCP
from contabil_agente.conector.faixas import FaixasDasPlataformas
from contabil_agente.conector.ferramentas import INSTRUCOES, SERVIDOR, CatalogoDoConector
from contabil_agente.conector.transporte import ORIGENS_PADRAO, TAMANHO_MAXIMO, Pedido, TransporteHTTP
from contabil_agente.conector.uso import Evento, RegistroDeUso
from contabil_agente.security.auth import AuthService, Principal
from contabil_agente.security.rbac_manager import Permission

from .auth import exigir, get_auth
from .config import settings

logger = logging.getLogger("agente_v2.conector")

CHAMADAS = Counter("agente_conector_chamadas_total", "Chamadas às ferramentas do conector MCP", ["ferramenta", "cliente", "resultado"])
CONEXOES = Counter("agente_conector_conexoes_total", "Conexões ao conector MCP (initialize ou server/discover)", ["cliente"])
DURACAO = Histogram("agente_conector_duracao_segundos", "Tempo de cada chamada do conector MCP", ["ferramenta"],
                    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10))
ARQUIVO_DO_DESAFIO = Path(__file__).resolve().parent / "web" / ".well-known" / "openai-apps-challenge"


class _CorpoGrande(Exception):
    pass


async def _ler_corpo(request: Request, limite: int) -> bytes:
    """Lê o corpo até ``limite`` bytes, mesmo sem Content-Length (corpo em pedaços), e para no primeiro byte a mais."""
    declarado = request.headers.get("content-length")
    if declarado and declarado.isdigit() and int(declarado) > limite:
        raise _CorpoGrande
    partes, total = [], 0
    async for pedaco in request.stream():
        total += len(pedaco)
        if total > limite:
            raise _CorpoGrande
        partes.append(pedaco)
    return b"".join(partes)


class _SemMcpNoLogDeAcesso(logging.Filter):
    """Tira do log de acesso do uvicorn as linhas do ``/mcp`` (elas teriam o IP de quem usa o conector)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        return not (isinstance(args, tuple) and len(args) >= 3 and str(args[2]).split("?")[0].rstrip("/") == "/mcp")


def _metricas(evento: Evento) -> None:
    if evento.tipo == "conexao":
        CONEXOES.labels(evento.cliente).inc()
        return
    ferramenta = evento.ferramenta or "desconhecida"
    CHAMADAS.labels(ferramenta, evento.cliente, evento.resultado).inc()
    if evento.duracao_ms is not None:
        DURACAO.labels(ferramenta).observe(evento.duracao_ms / 1000)


def _origens() -> list[str]:
    extras = [o.strip() for o in os.environ.get("MCP_ORIGENS_PERMITIDAS", "").split(",") if o.strip()]
    return list(ORIGENS_PADRAO) + list(settings.ALLOWED_ORIGINS) + extras


class _Saude:
    """O teste de saúde do conector: um cálculo do FGTS (8% por lei, não depende de tabela) pelo núcleo do MCP, conferido.
    O resultado fica guardado por ``validade`` segundos, para uma enxurrada no ``/mcp/health`` não virar carga."""

    PEDIDO = {"jsonrpc": "2.0", "id": "saude", "method": "tools/call",
              "params": {"name": "calcular_fgts", "arguments": {"salario": 1000}}}

    def __init__(self, servidor: ServidorMCP, validade: float = 10.0):
        self._servidor, self._validade = servidor, validade
        self._trava = threading.Lock()
        self._guardado: Optional[tuple[float, bool]] = None

    def conferir(self) -> bool:
        with self._trava:
            agora = time.monotonic()
            if self._guardado and agora - self._guardado[0] < self._validade:
                return self._guardado[1]
            try:
                resultado = self._servidor.tratar(dict(self.PEDIDO), versao="2025-06-18")["result"]
                ok = resultado["isError"] is False and resultado["structuredContent"]["resultado"]["fgts"] == 80.0
            except Exception:  # noqa: BLE001 - qualquer falha aqui é "fora do ar"
                logger.exception("Conector MCP: o teste de saúde falhou")
                ok = False
            self._guardado = (agora, ok)
            return ok


def _atualizar_enquanto_no_ar(app: FastAPI, faixas: FaixasDasPlataformas) -> None:
    """Liga a atualização das listas de IP ao ciclo de vida do app, por fora do que ele já tiver: fora do modo dev, a thread
    começa quando o app sobe; em qualquer modo, para quando ele desce."""
    anterior = app.router.lifespan_context

    @asynccontextmanager
    async def ciclo(aplicacao: Any) -> AsyncIterator[Any]:
        if settings.ENV != "dev":
            faixas.iniciar()
        try:
            async with anterior(aplicacao) as estado:
                yield estado
        finally:
            await to_thread.run_sync(faixas.parar)

    app.router.lifespan_context = ciclo


def instalar_conector(app: FastAPI, auditar: Callable[..., Optional[str]], registro: Optional[RegistroDeUso] = None,
                      linhas: int = 16, fila: int = 32, faixas: Optional[FaixasDasPlataformas] = None) -> TransporteHTTP:
    """Registra as rotas do conector. Chamar depois de ``app.state.legislacao`` e ``app.state.auth`` existirem e antes do
    ``StaticFiles`` na raiz."""
    auth: AuthService = app.state.auth
    catalogo = CatalogoDoConector(legislacao=app.state.legislacao)
    servidor = ServidorMCP(catalogo=catalogo, servidor=SERVIDOR, instrucoes=INSTRUCOES)
    registro = registro or RegistroDeUso(settings.DATA_DIR / "conector.db")
    # a chave das sessões sai do segredo do JWT (como a chave do hash da LGPD): estável entre reinícios, sem segredo novo
    chave = hmac.new(auth.settings.secret.encode(), b"conector-mcp-sessao-v1", hashlib.sha256).digest()
    if faixas is None:
        faixas = FaixasDasPlataformas.da_imagem()
        _atualizar_enquanto_no_ar(app, faixas)
    transporte = TransporteHTTP(servidor, chave, registro=registro, origens=_origens(), ao_registrar=_metricas, faixas=faixas)
    app.state.conector = transporte
    app.state.registro_de_uso = registro
    limitador = CapacityLimiter(linhas)
    saude = _Saude(servidor)
    acesso = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, _SemMcpNoLogDeAcesso) for f in acesso.filters):
        acesso.addFilter(_SemMcpNoLogDeAcesso())

    @app.api_route("/mcp", methods=["GET", "POST", "DELETE"], include_in_schema=False)
    async def mcp(request: Request):
        if request.method == "POST":
            try:
                corpo = await _ler_corpo(request, TAMANHO_MAXIMO)
            except _CorpoGrande:
                return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Request body too large"}},
                                    status_code=413)
        else:
            corpo = b""
        pedido = Pedido(request.method, {k.lower(): v for k, v in request.headers.items()}, corpo,
                        request.client.host if request.client else "desconhecido")
        if limitador.statistics().tasks_waiting >= fila:
            return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": "Server busy, try again shortly"}},
                                status_code=503, headers={"Retry-After": "2"})
        resposta = await to_thread.run_sync(transporte.atender, pedido, limiter=limitador)
        if resposta.corpo is None:
            return Response(status_code=resposta.status, headers=resposta.cabecalhos)
        return Response(json.dumps(resposta.corpo, ensure_ascii=False, default=str).encode("utf-8"), status_code=resposta.status,
                        headers=resposta.cabecalhos, media_type="application/json")

    @app.get("/mcp/health", include_in_schema=False)
    async def saude_do_conector():
        ok = await to_thread.run_sync(saude.conferir, limiter=limitador)
        corpo = {"status": "ok" if ok else "falha", "servidor": SERVIDOR["name"], "versao": SERVIDOR["version"],
                 "ferramentas": len(servidor.ferramentas), "protocolos": list(VERSOES_MODERNAS) + list(VERSOES_DO_PROTOCOLO)}
        return JSONResponse(corpo, status_code=200 if ok else 503, headers={"Cache-Control": "no-store"})

    @app.get("/.well-known/openai-apps-challenge", include_in_schema=False)
    def desafio_da_openai():
        codigo = os.environ.get("OPENAI_APPS_CHALLENGE", "").strip()
        if not codigo and ARQUIVO_DO_DESAFIO.is_file():
            codigo = ARQUIVO_DO_DESAFIO.read_text(encoding="utf-8").strip()
        if not codigo:
            raise HTTPException(status_code=404, detail="Not found")
        return PlainTextResponse(codigo)

    def administrador_com_duas_etapas(usuario: Principal = Depends(exigir(Permission.CONFIGURE_SYSTEM)),
                                      servico: AuthService = Depends(get_auth)) -> Principal:
        if not servico.estado_mfa(usuario.user_id).get("ativo"):
            raise HTTPException(status_code=403, detail="Ative a verificação em duas etapas para ver o painel do conector.")
        return usuario

    @app.get("/api/v1/conector/uso")
    def uso_do_conector(request: Request, dias: int = Query(30, ge=1, le=400), testes: bool = False,
                        usuario: Principal = Depends(administrador_com_duas_etapas)) -> Any:
        auditar(request, "read", usuario, "Painel de uso do conector", dias=dias)
        return {**registro.resumo(dias, incluir_testes=testes), "listas_de_ip": faixas.estado()}

    @app.get("/api/v1/conector/uso.csv")
    def uso_do_conector_csv(request: Request, dias: int = Query(90, ge=1, le=400),
                            usuario: Principal = Depends(administrador_com_duas_etapas)):
        auditar(request, "read", usuario, "Exportação do uso do conector (CSV)", dias=dias)
        return Response(registro.exportar_csv(dias), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="uso-do-conector.csv"'})

    @app.get("/api/v1/conector/contador")
    def contador_publico() -> Any:
        return registro.contador_publico()

    return transporte
