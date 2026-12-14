"""Streamable HTTP do conector: as regras das duas eras do MCP (2026-07-28 e 2025-06-18), as respostas de erro com o
status certo, a sessão assinada, a plataforma conferida pelo IP de origem, o limite de taxa por cliente e o registro de uso
de cada chamada."""

import base64
import json
from datetime import date

import pytest

from contabil_agente.chat.mcp_servidor import ServidorMCP
from contabil_agente.conector.faixas import FaixasDasPlataformas
from contabil_agente.conector.ferramentas import INSTRUCOES, SERVIDOR, CatalogoDoConector
from contabil_agente.conector.limites import LimiteDeTaxa
from contabil_agente.conector.transporte import (
    TAMANHO_MAXIMO, Limites, Pedido, Sessoes, TransporteHTTP, classificar_cliente, nome_do_cliente,
)

HOJE = date(2026, 12, 11)
CHAVE = b"k" * 32
JSON = {"content-type": "application/json", "accept": "application/json, text/event-stream"}
MODERNA = "2026-07-28"
IP_DO_CLAUDE = "160.79.104.10"  # dentro da faixa de saída que a Anthropic publica
IP_DO_CHATGPT = "104.208.184.200"  # dentro de uma faixa da lista da OpenAI
IP_DE_FORA = "198.51.100.10"
FAIXAS = FaixasDasPlataformas.de_listas({"claude": ["160.79.104.0/21"], "chatgpt": ["104.208.184.192/28"]})


class RegistroFalso:
    def __init__(self):
        self.eventos = []

    def registrar(self, evento):
        self.eventos.append(evento)


@pytest.fixture
def registro():
    return RegistroFalso()


@pytest.fixture
def transporte(registro):
    servidor = ServidorMCP(catalogo=CatalogoDoConector(hoje=lambda: HOJE), servidor=SERVIDOR, instrucoes=INSTRUCOES)
    return TransporteHTTP(servidor, CHAVE, registro=registro, faixas=FAIXAS)


def post(transporte, corpo, ip=IP_DE_FORA, **cabecalhos):
    cab = {**JSON, **{k.lower().replace("_", "-"): v for k, v in cabecalhos.items()}}
    bruto = corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode()
    return transporte.atender(Pedido("POST", cab, bruto, ip))


def legado(ident, metodo, params=None):
    m = {"jsonrpc": "2.0", "id": ident, "method": metodo}
    if params is not None:
        m["params"] = params
    return m


def moderno(ident, metodo, params=None, cliente="claude-ai", **meta_extra):
    meta = {"io.modelcontextprotocol/protocolVersion": MODERNA, "io.modelcontextprotocol/clientCapabilities": {},
            "io.modelcontextprotocol/clientInfo": {"name": cliente, "version": "1"}, **meta_extra}
    return {"jsonrpc": "2.0", "id": ident, "method": metodo, "params": {**(params or {}), "_meta": meta}}


def cab_moderno(metodo, nome=None):
    cab = {"mcp_protocol_version": MODERNA, "mcp_method": metodo}
    if nome is not None:
        cab["mcp_name"] = nome
    return cab


def iniciar(transporte, cliente="claude-ai", versao="2025-06-18", ip=IP_DE_FORA):
    r = post(transporte, legado(1, "initialize", {"protocolVersion": versao, "capabilities": {}, "clientInfo": {"name": cliente, "version": "1"}}),
             ip=ip)
    assert r.status == 200, r.corpo
    return r


# ---------------------------------------------------------------------------------------------------- era legada
def test_era_legada_initialize_notificacao_lista_e_chamada(transporte, registro):
    r = iniciar(transporte, ip=IP_DO_CLAUDE)
    assert r.corpo["result"]["protocolVersion"] == "2025-06-18"
    assert r.corpo["result"]["serverInfo"]["name"] == "sovereign-accounting-agent"
    sessao = r.cabecalhos["Mcp-Session-Id"]
    assert sessao.startswith("s1.") and all(33 <= ord(c) <= 126 for c in sessao)
    cab = {"mcp_protocol_version": "2025-06-18", "mcp_session_id": sessao}
    assert post(transporte, {"jsonrpc": "2.0", "method": "notifications/initialized"}, ip=IP_DO_CLAUDE, **cab).status == 202
    lista = post(transporte, legado(2, "tools/list"), ip=IP_DO_CLAUDE, **cab).corpo["result"]["tools"]
    assert len(lista) == 12 and all(f["annotations"]["readOnlyHint"] for f in lista)
    chamada = post(transporte, legado(3, "tools/call", {"name": "calcular_inss", "arguments": {"salario": 5000}}), ip=IP_DO_CLAUDE, **cab)
    assert chamada.status == 200
    resultado = chamada.corpo["result"]
    assert resultado["isError"] is False and resultado["structuredContent"]["resultado"]["inss"] == 501.51
    assert json.loads(resultado["content"][0]["text"]) == resultado["structuredContent"]
    conexao, uso = registro.eventos
    assert (conexao.tipo, conexao.cliente, conexao.base) == ("conexao", "claude", "sessao")
    assert (uso.tipo, uso.cliente, uso.ferramenta, uso.resultado, uso.base) == ("chamada", "claude", "calcular_inss", "ok", "sessao")
    assert uso.sinal == conexao.sinal  # a mesma sessão: o mesmo visitante


def test_sem_cabecalho_de_versao_vale_2025_03_26_sem_structured_content(transporte):
    r = post(transporte, legado(3, "tools/call", {"name": "calcular_fgts", "arguments": {"salario": 1000}}))
    assert r.status == 200 and "structuredContent" not in r.corpo["result"]
    assert json.loads(r.corpo["result"]["content"][0]["text"])["resultado"]["fgts"] == 80.0


def test_o_servidor_nao_guarda_a_versao_de_um_cliente_para_outro(transporte):
    iniciar(transporte, versao="2025-06-18")
    r = post(transporte, legado(3, "tools/call", {"name": "calcular_fgts", "arguments": {"salario": 1000}}), mcp_protocol_version="2025-03-26")
    assert "structuredContent" not in r.corpo["result"]


def test_versao_desconhecida_no_cabecalho_da_400_com_as_versoes_aceitas(transporte):
    r = post(transporte, legado(2, "tools/list"), mcp_protocol_version="1999-01-01")
    assert r.status == 400 and r.corpo["error"]["code"] == -32022
    assert r.corpo["error"]["data"] == {"supported": [MODERNA, "2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"], "requested": "1999-01-01"}


def test_sessao_adulterada_e_ignorada_sem_derrubar_o_pedido(transporte, registro):
    sessao = iniciar(transporte, cliente="claude-ai").cabecalhos["Mcp-Session-Id"]
    prefixo, dados, assinatura = sessao.split(".")
    falsa = json.loads(base64.urlsafe_b64decode(dados + "==="))
    falsa["c"] = "teste"
    forjada = f"{prefixo}.{base64.urlsafe_b64encode(json.dumps(falsa).encode()).decode().rstrip('=')}.{assinatura}"
    r = post(transporte, legado(2, "tools/call", {"name": "calcular_fgts", "arguments": {"salario": 1000}}),
             mcp_protocol_version="2025-06-18", mcp_session_id=forjada)
    assert r.status == 200 and r.corpo["result"]["isError"] is False
    assert registro.eventos[-1].cliente == "outro" and registro.eventos[-1].base is None and registro.eventos[-1].sinal is None


def test_sessoes_assinadas():
    s = Sessoes(CHAVE)
    token = s.emitir("claude", "claude-ai", "2025-06-18")
    assert s.ler(token)["c"] == "claude" and len(s.ler(token)["r"]) == 16
    assert Sessoes(b"x" * 32).ler(token) is None
    assert s.ler("s1.nada") is None and s.ler(None) is None and s.ler("x" * 600) is None
    with pytest.raises(ValueError):
        Sessoes(b"curta")


# ---------------------------------------------------------------------------------------------------- era moderna
def test_era_moderna_descobre_lista_e_chama_sem_estado(transporte, registro):
    d = post(transporte, moderno(1, "server/discover"), ip=IP_DO_CLAUDE, **cab_moderno("server/discover"))
    assert d.status == 200 and d.corpo["result"]["supportedVersions"] == [MODERNA]
    assert d.corpo["result"]["instructions"] == INSTRUCOES and "Mcp-Session-Id" not in d.cabecalhos
    lista = post(transporte, moderno(2, "tools/list"), **cab_moderno("tools/list")).corpo["result"]
    assert lista["resultType"] == "complete" and lista["ttlMs"] > 0
    r = post(transporte, moderno(3, "tools/call", {"name": "calcular_fgts", "arguments": {"salario": 2000}}, cliente="openai-mcp",
                                 **{"openai/subject": "anon-1"}), ip=IP_DO_CHATGPT, **cab_moderno("tools/call", "calcular_fgts"))
    assert r.status == 200 and r.corpo["result"]["resultType"] == "complete"
    assert r.corpo["result"]["structuredContent"]["resultado"]["fgts"] == 160.0
    uso = registro.eventos[-1]
    assert (uso.cliente, uso.base, uso.sinal, uso.versao) == ("chatgpt", "usuario", "anon-1", MODERNA)
    assert registro.eventos[0].tipo == "conexao" and registro.eventos[0].cliente == "claude"


@pytest.mark.parametrize("cabecalhos, mensagem", [
    ({"mcp_method": "tools/list"}, "Missing MCP-Protocol-Version"),
    ({"mcp_protocol_version": MODERNA}, "Missing Mcp-Method"),
    ({"mcp_protocol_version": MODERNA, "mcp_method": "tools/call"}, "Mcp-Method header value 'tools/call' does not match body value 'tools/list'"),
])
def test_cabecalho_moderno_ausente_ou_diferente_do_corpo_da_400_header_mismatch(transporte, cabecalhos, mensagem):
    r = post(transporte, moderno(5, "tools/list"), **cabecalhos)
    assert r.status == 400 and r.corpo["error"]["code"] == -32020 and mensagem in r.corpo["error"]["message"]


def test_versao_do_cabecalho_diferente_da_do_meta_e_mcp_name(transporte):
    corpo = moderno(5, "tools/call", {"name": "calcular_inss", "arguments": {"salario": 3000}})
    r = post(transporte, corpo, mcp_protocol_version="2025-06-18", mcp_method="tools/call", mcp_name="calcular_inss")
    assert r.status == 400 and r.corpo["error"]["code"] == -32020
    r = post(transporte, corpo, **cab_moderno("tools/call"))
    assert r.corpo["error"]["code"] == -32020 and "Missing Mcp-Name" in r.corpo["error"]["message"]
    r = post(transporte, corpo, **cab_moderno("tools/call", "calcular_ferias"))
    assert r.corpo["error"]["code"] == -32020 and "'calcular_ferias' does not match body value 'calcular_inss'" in r.corpo["error"]["message"]
    codificado = "=?base64?" + base64.b64encode(b"calcular_inss").decode() + "?="
    assert post(transporte, corpo, **cab_moderno("tools/call", codificado)).status == 200


def test_moderno_sem_meta_e_metodo_inexistente(transporte):
    sem_meta = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    r = post(transporte, sem_meta, **cab_moderno("tools/list"))
    assert r.status == 400 and r.corpo["error"]["code"] == -32602
    r = post(transporte, moderno(2, "resources/list"), **cab_moderno("resources/list"))
    assert r.status == 404 and r.corpo["error"]["code"] == -32601
    r = post(transporte, moderno(3, "ping"), **cab_moderno("ping"))  # o ping saiu da era moderna
    assert r.status == 404


def test_versao_moderna_futura_no_meta_volta_com_a_lista(transporte):
    corpo = moderno(1, "server/discover")
    corpo["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"] = "2099-01-01"
    r = post(transporte, corpo, mcp_protocol_version="2099-01-01", mcp_method="server/discover")
    assert r.status == 400 and r.corpo["error"]["code"] == -32022 and MODERNA in r.corpo["error"]["data"]["supported"]


# ---------------------------------------------------------------------------------------------------- HTTP
def test_get_e_delete_dao_405_com_allow(transporte):
    for metodo in ("GET", "DELETE"):
        r = transporte.atender(Pedido(metodo, {"accept": "text/event-stream"}, b"", "198.51.100.1"))
        assert r.status == 405 and r.cabecalhos["Allow"] == "POST"


def test_origin_fora_da_lista_da_403_e_a_da_lista_passa(transporte):
    assert post(transporte, legado(1, "ping"), origin="https://evil.example").status == 403
    assert post(transporte, legado(1, "ping"), origin="https://claude.ai").status == 200
    assert post(transporte, legado(1, "ping")).status == 200  # servidor a servidor não manda Origin


@pytest.mark.parametrize("corpo, cabecalhos, status, codigo", [
    (b"{nao json", {}, 400, -32700),
    (json.dumps([{"jsonrpc": "2.0", "id": 1, "method": "ping"}]).encode(), {}, 400, -32600),
    (b'"texto"', {}, 400, -32600),
    (json.dumps({"id": 1, "method": "ping"}).encode(), {}, 400, -32600),
    (json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode(), {"content_type": "text/plain"}, 415, -32600),
    (json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode(), {"accept": "text/html"}, 406, -32600),
    (b"x" * (TAMANHO_MAXIMO + 1), {}, 413, -32600),
])
def test_pedido_malformado_recebe_o_status_certo(transporte, corpo, cabecalhos, status, codigo):
    r = post(transporte, corpo, **cabecalhos)
    assert r.status == status and r.corpo["error"]["code"] == codigo


def test_resposta_do_cliente_e_notificacao_recebem_202_sem_corpo(transporte):
    assert post(transporte, {"jsonrpc": "2.0", "id": 9, "result": {}}).corpo is None
    r = post(transporte, {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}})
    assert r.status == 202 and r.corpo is None


def test_ferramenta_desconhecida_e_argumento_invalido(transporte, registro):
    r = post(transporte, legado(1, "tools/call", {"name": "apagar_banco", "arguments": {}}), mcp_protocol_version="2025-06-18")
    assert r.status == 200 and r.corpo["error"]["code"] == -32602
    r = post(transporte, legado(2, "tools/call", {"name": "calcular_inss", "arguments": {"salario": "abc"}}), mcp_protocol_version="2025-06-18")
    assert r.corpo["result"]["isError"] is True and "salario: informe um número" in r.corpo["result"]["content"][0]["text"]
    assert registro.eventos[-1].resultado == "entrada_invalida"
    assert all(e.ferramenta != "apagar_banco" for e in registro.eventos)


# ---------------------------------------------------------------------------------------------------- limites
def limites_pequenos(**troca):
    base = dict(por_usuario=LimiteDeTaxa(2, 60), legislacao_por_usuario=LimiteDeTaxa(1, 60), por_ip_direto=LimiteDeTaxa(2, 60),
                por_ip_plataforma=LimiteDeTaxa(5, 60), por_ip_nao_verificada=LimiteDeTaxa(4, 60), pedidos_por_ip=LimiteDeTaxa(100, 60),
                global_de_chamadas=LimiteDeTaxa(100, 60), global_de_legislacao=LimiteDeTaxa(100, 60))
    base.update(troca)
    return Limites(**base)


def transporte_com(limites, registro=None):
    servidor = ServidorMCP(catalogo=CatalogoDoConector(hoje=lambda: HOJE), servidor=SERVIDOR, instrucoes=INSTRUCOES)
    return TransporteHTTP(servidor, CHAVE, registro=registro, limites=limites, faixas=FAIXAS)


def chamar_fgts(t, ip="198.51.100.20", **cab):
    return post(t, legado(1, "tools/call", {"name": "calcular_fgts", "arguments": {"salario": 1000}}), ip=ip,
                mcp_protocol_version="2025-06-18", **cab)


def test_limite_por_ip_para_cliente_direto_vira_erro_da_ferramenta_com_o_tempo(registro):
    t = transporte_com(limites_pequenos(), registro)
    assert chamar_fgts(t).corpo["result"]["isError"] is False
    assert chamar_fgts(t).corpo["result"]["isError"] is False
    bloqueado = chamar_fgts(t)
    assert bloqueado.status == 200 and bloqueado.corpo["result"]["isError"] is True
    assert "Limite de uso atingido" in bloqueado.corpo["result"]["content"][0]["text"]
    assert registro.eventos[-1].resultado == "limite"
    assert chamar_fgts(t, ip="198.51.100.21").corpo["result"]["isError"] is False  # outro IP, outra conta


def test_limite_por_sessao_e_o_teto_do_ip_vale_mesmo_trocando_de_sessao():
    t = transporte_com(limites_pequenos(por_ip_direto=LimiteDeTaxa(3, 60)))
    s1 = iniciar(t, cliente="cursor").cabecalhos["Mcp-Session-Id"]
    assert chamar_fgts(t, mcp_session_id=s1).corpo["result"]["isError"] is False
    assert chamar_fgts(t, mcp_session_id=s1).corpo["result"]["isError"] is False
    assert chamar_fgts(t, mcp_session_id=s1).corpo["result"]["isError"] is True  # 2 por sessão
    s2 = iniciar(t, cliente="cursor").cabecalhos["Mcp-Session-Id"]
    assert chamar_fgts(t, mcp_session_id=s2).corpo["result"]["isError"] is False  # 3º do IP
    assert chamar_fgts(t, mcp_session_id=s2).corpo["result"]["isError"] is True  # o IP chegou ao teto


def test_plataforma_sem_id_usa_o_limite_maior_do_ip_compartilhado():
    t = transporte_com(limites_pequenos())
    meta = {"openai/userAgent": "ChatGPT"}
    resultados = [post(t, moderno(i, "tools/call", {"name": "calcular_fgts", "arguments": {"salario": 1000}}, cliente="openai-mcp", **meta),
                       ip=IP_DO_CHATGPT, **cab_moderno("tools/call", "calcular_fgts")).corpo["result"]["isError"] for i in range(6)]
    assert resultados == [False] * 5 + [True]  # 5 do IP da plataforma, e não 2 do cliente direto


def test_pedidos_demais_do_mesmo_ip_recebem_429():
    t = transporte_com(limites_pequenos(pedidos_por_ip=LimiteDeTaxa(2, 60)))
    assert post(t, legado(1, "ping")).status == 200
    assert post(t, legado(2, "ping")).status == 200
    r = post(t, legado(3, "ping"))
    assert r.status == 429 and int(r.cabecalhos["Retry-After"]) >= 1


def test_limite_de_taxa_tem_teto_de_chaves_e_libera_depois_da_janela():
    agora = [0.0]
    limite = LimiteDeTaxa(1, 10, max_chaves=3, relogio=lambda: agora[0])
    for chave in "abcde":
        assert limite.permitir(chave) == (True, 0)
    assert len(limite) == 3
    assert limite.permitir("e")[0] is False and limite.permitir("e")[1] == 10
    agora[0] = 10.0
    assert limite.permitir("e") == (True, 0)
    with pytest.raises(ValueError):
        LimiteDeTaxa(0, 1)


def test_a_chave_sai_da_memoria_depois_da_janela_mesmo_sem_pedido_novo():
    import threading
    import time

    limite = LimiteDeTaxa(5, 0.2)
    assert limite.permitir("203.0.113.7") == (True, 0) and len(limite) == 1
    limite.permitir("203.0.113.8")
    prazo = time.monotonic() + 5
    while len(limite) and time.monotonic() < prazo:  # nenhum pedido novo: quem apaga é o temporizador
        time.sleep(0.02)
    assert len(limite) == 0
    time.sleep(0.3)  # sem chave guardada, o temporizador não se arma de novo
    assert limite._faxina is None and not any(isinstance(t, threading.Timer) and t.is_alive() and t.function == limite._faxinar
                                              for t in threading.enumerate())


# ---------------------------------------------------------------------------------------------------- cliente
@pytest.mark.parametrize("nome, meta, agente, esperado", [
    ("anthropic", {}, "", "claude"),
    ("claude-code", {}, "", "outro"),  # roda no computador da pessoa e chama direto
    ("", {}, "claude-code/2.1.0 (cli)", "outro"),
    ("openai-mcp", {}, "", "chatgpt"),
    ("x", {"openai/locale": "pt-BR"}, "", "chatgpt"),
    ("", {}, "Claude-User/1.0", "claude"),
    ("cursor", {}, "node", "outro"),
    ("sovereign-teste-ci", {}, "", "teste"),
])
def test_classificacao_do_cliente(nome, meta, agente, esperado):
    assert classificar_cliente(nome, meta, agente) == esperado


# ---------------------------------------------------------------------------------------------------- conferência pelo IP
def chamada_do_chatgpt(t, ident, ip, sujeito=None):
    meta = {"openai/subject": sujeito} if sujeito else {}
    return post(t, moderno(ident, "tools/call", {"name": "calcular_fgts", "arguments": {"salario": 1000}}, cliente="openai-mcp", **meta),
                ip=ip, **cab_moderno("tools/call", "calcular_fgts"))


def test_quem_diz_ser_o_chatgpt_de_fora_das_faixas_tem_300_por_minuto_e_nao_vira_pessoa(registro):
    t = transporte_com(Limites(), registro)  # os limites de verdade
    erros = [chamada_do_chatgpt(t, i, IP_DE_FORA, sujeito=f"inventado-{i}").corpo["result"]["isError"] for i in range(301)]
    assert erros == [False] * 300 + [True]  # o código trocado a cada chamada não escapa do limite do IP
    barrada = chamada_do_chatgpt(t, 999, IP_DE_FORA, sujeito="mais-um").corpo["result"]["content"][0]["text"]
    assert "no máximo 300 chamadas por minuto para esta rede" in barrada
    assert {(e.cliente, e.alegado, e.cliente_nome, e.sinal, e.base) for e in registro.eventos} == {
        ("nao_verificada", "chatgpt", "openai-mcp", None, None)}


def test_cada_tipo_de_cliente_tem_o_seu_limite_por_ip(registro):
    padrao = Limites()
    assert (padrao.por_ip_direto.maximo, padrao.por_ip_nao_verificada.maximo, padrao.por_ip_plataforma.maximo) == (30, 300, 1200)
    t = transporte_com(limites_pequenos(), registro)  # direto 2, não verificada 4, plataforma 5
    direto = [chamar_fgts(t, ip="198.51.100.40").corpo["result"]["isError"] for _ in range(3)]
    nao_verificada = [chamada_do_chatgpt(t, i, "198.51.100.41").corpo["result"]["isError"] for i in range(5)]
    plataforma = [chamada_do_chatgpt(t, i, IP_DO_CHATGPT).corpo["result"]["isError"] for i in range(6)]
    assert direto == [False] * 2 + [True] and nao_verificada == [False] * 4 + [True] and plataforma == [False] * 5 + [True]


def test_de_dentro_das_faixas_vale_o_limite_da_plataforma_e_o_codigo_da_pessoa(registro):
    t = transporte_com(Limites(), registro)
    erros = [chamada_do_chatgpt(t, i, IP_DO_CHATGPT, sujeito=f"pessoa-{i}").corpo["result"]["isError"] for i in range(31)]
    assert erros == [False] * 31  # 1.200 por minuto no IP compartilhado da plataforma, e não 30
    assert {(e.cliente, e.alegado, e.base) for e in registro.eventos} == {("chatgpt", None, "usuario")}
    assert len({e.sinal for e in registro.eventos}) == 31


def test_quem_diz_ser_o_claude_de_fora_continua_nao_verificado_com_a_sessao(transporte, registro):
    sessao = iniciar(transporte, cliente="claude-ai").cabecalhos["Mcp-Session-Id"]
    post(transporte, legado(2, "tools/call", {"name": "calcular_fgts", "arguments": {"salario": 1000}}),
         mcp_protocol_version="2025-06-18", mcp_session_id=sessao)
    conexao, chamada = registro.eventos
    assert (conexao.cliente, conexao.alegado, conexao.base) == ("nao_verificada", "claude", "sessao")
    assert (chamada.cliente, chamada.alegado, chamada.base) == ("nao_verificada", "claude", "sessao")  # a sessão é conferida de novo pelo IP


def test_o_ip_de_uma_plataforma_nao_vale_para_a_outra(transporte, registro):
    chamada_do_chatgpt(transporte, 1, IP_DO_CLAUDE, sujeito="anon-9")
    uso = registro.eventos[-1]
    assert (uso.cliente, uso.alegado, uso.sinal, uso.base) == ("nao_verificada", "chatgpt", None, None)


def test_plataforma_sem_lista_publicada_segue_pela_declaracao(registro):
    servidor = ServidorMCP(catalogo=CatalogoDoConector(hoje=lambda: HOJE), servidor=SERVIDOR, instrucoes=INSTRUCOES)
    t = TransporteHTTP(servidor, CHAVE, registro=registro, faixas=FaixasDasPlataformas.de_listas({"claude": ["160.79.104.0/21"]}))
    chamada_do_chatgpt(t, 1, IP_DE_FORA, sujeito="anon-1")
    assert (registro.eventos[-1].cliente, registro.eventos[-1].alegado, registro.eventos[-1].base) == ("chatgpt", None, "usuario")
    iniciar(t, cliente="claude-ai")
    assert (registro.eventos[-1].cliente, registro.eventos[-1].alegado) == ("nao_verificada", "claude")


def test_nome_do_cliente_limpo_e_curto():
    assert nome_do_cliente("Claude <script>alert(1)</script>" + "x" * 80) == "claude scriptalert1/script" + "x" * 14


# ---------------------------------------------------------------------------------------------------- capacidade
def test_execucao_recusa_na_hora_quando_lota_e_devolve_a_vaga_no_fim():
    import threading

    from contabil_agente.conector.limites import Execucao

    liberar = threading.Event()
    e = Execucao(vagas=1, fila=1, tempo_maximo=5)
    resultados = []
    threads = [threading.Thread(target=lambda: resultados.append(e.executar(liberar.wait))) for _ in range(2)]
    for t in threads:
        t.start()
    for _ in range(200):
        if e.ocupadas == 2:
            break
        threading.Event().wait(0.01)
    assert e.ocupadas == 2
    assert e.executar(lambda: 1) == (Execucao.OCUPADO, None)  # vaga e fila tomadas: resposta imediata
    liberar.set()
    for t in threads:
        t.join(5)
    assert sorted(r[0] for r in resultados) == ["ok", "ok"] and e.ocupadas == 0
    assert e.executar(lambda: 7) == (Execucao.OK, 7)
    e.encerrar()


def test_execucao_com_tempo_esgotado_nao_passa_do_teto_de_vagas():
    import threading

    from contabil_agente.conector.limites import Execucao

    liberar = threading.Event()
    e = Execucao(vagas=1, fila=0, tempo_maximo=0.05)
    assert e.executar(liberar.wait) == (Execucao.TEMPO_ESGOTADO, None)
    assert e.ocupadas == 1  # quem pediu desistiu, mas a execução segue e continua ocupando a vaga
    assert e.executar(lambda: 1) == (Execucao.OCUPADO, None)
    liberar.set()
    for _ in range(200):
        if e.ocupadas == 0:
            break
        threading.Event().wait(0.01)
    assert e.ocupadas == 0 and e.executar(lambda: 2) == (Execucao.OK, 2)
    with pytest.raises(ValueError):
        Execucao(vagas=0, fila=0, tempo_maximo=1)
    e.encerrar()


class ExecucaoFixa:
    """Responde sempre a mesma situação, para testar o que o transporte faz com ela."""

    def __init__(self, situacao, tempo_maximo=10):
        self.situacao, self.tempo_maximo = situacao, tempo_maximo

    def executar(self, funcao):
        return self.situacao, None


@pytest.mark.parametrize("situacao, trecho", [("ocupado", "ocupado agora. Tente de novo"), ("tempo_esgotado", "tempo máximo de 10 segundos")])
def test_transporte_lotado_responde_tente_de_novo_como_erro_da_ferramenta(registro, situacao, trecho):
    from contabil_agente.conector.transporte import Capacidade

    servidor = ServidorMCP(catalogo=CatalogoDoConector(hoje=lambda: HOJE), servidor=SERVIDOR, instrucoes=INSTRUCOES)
    t = TransporteHTTP(servidor, CHAVE, registro=registro, capacidade=Capacidade(calculos=ExecucaoFixa(situacao)))
    r = chamar_fgts(t)
    assert r.status == 200 and r.corpo["result"]["isError"] is True
    assert trecho in r.corpo["result"]["content"][0]["text"]
    assert (registro.eventos[-1].resultado, registro.eventos[-1].ferramenta) == (situacao, "calcular_fgts")


def test_a_legislacao_usa_a_sua_propria_vaga(registro):
    from contabil_agente.conector.transporte import Capacidade

    servidor = ServidorMCP(catalogo=CatalogoDoConector(hoje=lambda: HOJE), servidor=SERVIDOR, instrucoes=INSTRUCOES)
    capacidade = Capacidade(legislacao=ExecucaoFixa("ocupado"))
    t = TransporteHTTP(servidor, CHAVE, registro=registro, capacidade=capacidade)
    assert chamar_fgts(t).corpo["result"]["isError"] is False  # o cálculo não espera a legislação
    capacidade.calculos.encerrar()


def test_limite_de_taxa_esquece_a_chave_parada_depois_da_janela():
    agora = [0.0]
    limite = LimiteDeTaxa(5, 60, relogio=lambda: agora[0])
    limite.permitir("198.51.100.7")
    agora[0] = 30.0
    limite.permitir("198.51.100.8")
    assert len(limite) == 2
    agora[0] = 61.0
    limite.permitir("198.51.100.9")
    assert len(limite) == 2  # o primeiro IP saiu da memória: passou um minuto sem pedido dele
    agora[0] = 200.0
    limite.permitir("198.51.100.9")
    assert len(limite) == 1


def test_falha_inesperada_vai_para_o_log_sem_a_mensagem_nem_os_valores(transporte, monkeypatch, caplog):
    # a política de privacidade diz que os argumentos não são gravados: nem num erro interno eles chegam ao log
    def quebrar(*_a, **_k):
        valor = 98765.43  # o rastro mostra as linhas do código, não os valores em tempo de execução
        raise ValueError(f"salario {valor}")

    monkeypatch.setattr(ServidorMCP, "_chamar", quebrar)
    with caplog.at_level("ERROR"):
        r = post(transporte, legado(1, "tools/call", {"name": "calcular_inss", "arguments": {"salario": 98765.43}}))
    assert r.status == 500 and r.corpo["error"]["message"] == "Internal error (ValueError)"
    monkeypatch.setattr(TransporteHTTP, "_pedido", quebrar)
    with caplog.at_level("ERROR"):
        r = post(transporte, legado(2, "tools/list"))
    assert r.status == 500 and r.corpo["error"]["message"] == "Internal error"
    textos = [registro.getMessage() + (registro.exc_text or "") for registro in caplog.records]
    assert len(textos) == 2 and all("ValueError" in t and "quebrar" in t for t in textos)
    assert not [t for t in textos if "98765" in t.replace("valor = 98765.43", "")]
    assert all(r.exc_info is None for r in caplog.records)
