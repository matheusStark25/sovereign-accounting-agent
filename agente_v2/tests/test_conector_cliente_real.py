"""O conector com um cliente MCP de verdade: o SDK oficial (pacote ``mcp``) contra a API real num servidor uvicorn.

Cobre as três formas de conectar do SDK: a legada (``initialize``), a automática (sonda o ``server/discover`` e fica na
2026-07-28) e a versão fixa. Os números têm de ser os mesmos do motor de cálculo. O cliente se apresenta como
``sovereign-teste-...``: o uso entra no registro como teste e não aparece no contador público."""

import asyncio
import socket
import threading
import time
from datetime import date

import pytest
import uvicorn

from agente_v2.main import create_app
from contabil_agente.calc import servico
from contabil_agente.chat import ChatEngine, ChatStore

from .test_api import nova_auditoria, novo_auth, novo_dispatcher

mcp = pytest.importorskip("mcp")
from mcp import Client  # noqa: E402
from mcp.types import Implementation  # noqa: E402

ESTADO = {}  # o app do servidor de teste, para conferir o registro de uso


@pytest.fixture(scope="module")
def url(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("cliente-real")
    import os

    antes = {k: os.environ.get(k) for k in ("DATA_DIR", "AGENTE_ENV", "RAG_INDICE")}
    os.environ.update({"DATA_DIR": str(tmp / "dados"), "AGENTE_ENV": "dev", "RAG_INDICE": str(tmp / "sem-indice.sqlite")})
    app = create_app(auth=novo_auth(tmp), engine=ChatEngine(llm=None), store=ChatStore(str(tmp / "chat.db")),
                     audit=nova_auditoria(tmp), dispatcher=novo_dispatcher(tmp))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        porta = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=porta, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.1)
    ESTADO["app"] = app
    yield f"http://127.0.0.1:{porta}/mcp"
    srv.should_exit = True
    t.join(5)
    for k, v in antes.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def conversar(url, modo):
    async def rodar():
        async with Client(url, mode=modo, client_info=Implementation(name="sovereign-teste-sdk", version="1")) as c:
            ferramentas = (await c.list_tools()).tools
            inss = await c.call_tool("calcular_inss", {"salario": 5000, "competencia": "2026-12"})
            falta = await c.call_tool("calcular_decimo_terceiro", {"salario": 4000})
            invalido = await c.call_tool("calcular_fgts", {"salario": -10})
            return c.protocol_version, ferramentas, inss, falta, invalido

    return asyncio.run(rodar())


@pytest.mark.parametrize("modo, versao", [("legacy", "2025-11-25"), ("auto", "2026-07-28"), ("2026-07-28", "2026-07-28")])
def test_cliente_oficial_conecta_lista_e_calcula_igual_ao_motor(url, modo, versao):
    combinada, ferramentas, inss, falta, invalido = conversar(url, modo)
    assert combinada == versao
    nomes = {f.name for f in ferramentas}
    assert {"calcular_rescisao", "calcular_inss", "calcular_irrf", "calcular_darf_em_atraso"} <= nomes
    assert all(f.annotations.read_only_hint is True and f.annotations.destructive_hint is False for f in ferramentas)
    esperado = servico.calcular("inss", {"salario": 5000, "competencia": "2026-12"}, hoje=date(2026, 12, 11))
    assert inss.is_error is False
    assert inss.structured_content["resultado"]["inss"] == esperado["resultado"]["inss"] == 501.51
    assert falta.is_error is False and falta.structured_content["status"] == "faltam_dados"
    assert "meses" in falta.structured_content["faltando"]
    assert invalido.is_error is True and "salario" in invalido.content[0].text


def test_uso_do_cliente_de_teste_fica_fora_do_contador_publico(url):
    conversar(url, "legacy")
    registro = ESTADO["app"].state.registro_de_uso
    assert registro.contador_publico(validade_segundos=0)["chamadas_atendidas"] == 0
    resumo = registro.resumo(30, incluir_testes=True)
    assert resumo["por_cliente"] and all(c["cliente"] == "teste" for c in resumo["por_cliente"])
