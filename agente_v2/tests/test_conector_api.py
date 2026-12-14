"""O conector pela API: o /mcp de ponta a ponta, o tamanho do pedido, a saúde, a fila cheia, a verificação de domínio da
OpenAI, o painel (só administrador com duas etapas), o CSV, o contador público e o log de acesso sem o /mcp."""

import json
import logging
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from agente_v2 import rotas_conector
from agente_v2.main import create_app
from contabil_agente.chat import ChatEngine, ChatStore
from contabil_agente.chat.mcp_servidor import ServidorMCP
from contabil_agente.conector.ferramentas import INSTRUCOES, SERVIDOR, CatalogoDoConector
from contabil_agente.conector.uso import RegistroDeUso
from contabil_agente.security import mfa

from .test_api import SENHA, nova_auditoria, novo_auth, novo_dispatcher

JSON = {"content-type": "application/json", "accept": "application/json, text/event-stream"}
LEGADO = {**JSON, "mcp-protocol-version": "2025-06-18"}


@pytest.fixture()
def client(tmp_path):
    auth = novo_auth(tmp_path)
    auth.criar_usuario("root", SENHA, "empresa_a", ["super_admin"])
    auth.criar_usuario("maria", SENHA, "empresa_a", ["accountant"])
    app = create_app(auth=auth, engine=ChatEngine(llm=None), store=ChatStore(str(tmp_path / "chat.db")),
                     audit=nova_auditoria(tmp_path), dispatcher=novo_dispatcher(tmp_path))
    return TestClient(app)


def entrar(client, usuario):
    r = client.post("/token", data={"username": usuario, "password": SENHA})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def ativar_duas_etapas(client, h):
    dados = client.post("/users/me/2fa/iniciar", headers=h).json()
    r = client.post("/users/me/2fa/ativar", json={"senha": SENHA, "codigo": mfa.totp(dados["segredo"])}, headers=h)
    assert r.status_code == 200, r.text


def rpc(ident, metodo, params=None):
    return {"jsonrpc": "2.0", "id": ident, "method": metodo, **({"params": params} if params is not None else {})}


def test_mcp_de_ponta_a_ponta_registra_o_uso_e_o_contador(client):
    inicio = client.post("/mcp", headers=JSON, json=rpc(1, "initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "claude-ai", "version": "1"}}))
    assert inicio.status_code == 200 and inicio.headers["content-type"].startswith("application/json")
    sessao = inicio.headers["mcp-session-id"]
    r = client.post("/mcp", headers={**LEGADO, "mcp-session-id": sessao},
                    json=rpc(2, "tools/call", {"name": "calcular_inss", "arguments": {"salario": 5000}}))
    assert r.status_code == 200 and r.json()["result"]["structuredContent"]["resultado"]["inss"] == 501.51
    assert client.get("/api/v1/conector/contador").json()["chamadas_atendidas"] == 1  # público, sem login
    resumo = client.app.state.registro_de_uso.resumo(30)
    assert (resumo["totais"]["chamadas"], resumo["totais"]["conexoes"], resumo["totais"]["erros"]) == (1, 1, 0)
    # o cliente de teste não chama de uma faixa da Anthropic: quem diz ser o Claude daqui não é confirmado
    assert {c["cliente"] for c in resumo["por_cliente"]} == {"nao_verificada"} and resumo["conferencia"]["fora_das_faixas"] == 1
    assert resumo["totais"]["pessoas_no_mes"] == 0


def test_get_origin_estranho_e_corpo_grande(client):
    assert client.get("/mcp").status_code == 405
    assert client.post("/mcp", headers={**JSON, "origin": "https://evil.example"}, json=rpc(1, "ping")).status_code == 403
    grande = client.post("/mcp", headers=JSON, content=b"x" * (64 * 1024 + 1))
    assert grande.status_code == 413 and grande.json()["error"]["code"] == -32600
    em_pedacos = client.post("/mcp", headers=JSON, content=iter([b"x" * 40_000, b"y" * 40_000]))  # sem Content-Length
    assert em_pedacos.status_code == 413


def test_saude_do_conector(client):
    r = client.get("/mcp/health")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    corpo = r.json()
    assert corpo["status"] == "ok" and corpo["ferramentas"] >= 12 and "2026-07-28" in corpo["protocolos"]
    assert client.app.state.registro_de_uso.resumo(30)["totais"]["chamadas"] == 0  # o teste de saúde não conta como uso


def test_verificacoes_extras_da_implantacao_respondem_ok(client):
    # o agente do servidor lê implantacao/fumaca.json da versão assinada: cada caminho precisa dar 2xx com "status": "ok",
    # senão a versão é reprovada e o servidor volta para a anterior
    fumaca = json.loads((Path(__file__).resolve().parents[2] / "implantacao" / "fumaca.json").read_text(encoding="utf-8"))
    assert set(fumaca) == {"get_com_status_ok"} and fumaca["get_com_status_ok"] == ["/mcp/health"]
    for caminho in fumaca["get_com_status_ok"]:
        r = client.get(caminho)
        assert 200 <= r.status_code < 300 and r.json()["status"] == "ok", caminho


def test_saude_falha_quando_o_calculo_falha_e_guarda_o_resultado_por_um_tempo():
    class Quebrado:
        chamadas = 0

        def tratar(self, mensagem, versao=None, ao_chamar=None):
            Quebrado.chamadas += 1
            raise RuntimeError("motor fora")

    assert rotas_conector._Saude(Quebrado(), validade=0).conferir() is False
    saude = rotas_conector._Saude(Quebrado(), validade=60)
    assert saude.conferir() is False and saude.conferir() is False
    assert Quebrado.chamadas == 2  # uma do primeiro objeto, uma do segundo: a segunda consulta veio guardada


@pytest.mark.parametrize("ambiente, atualiza", [("dev", False), ("production", True)])
def test_as_listas_de_ip_so_se_atualizam_com_o_app_no_ar_e_fora_do_modo_dev(tmp_path, monkeypatch, ambiente, atualiza):
    iniciadas, paradas = [], []
    monkeypatch.setattr(rotas_conector.FaixasDasPlataformas, "iniciar", lambda self, *a, **k: iniciadas.append(self))
    monkeypatch.setattr(rotas_conector.FaixasDasPlataformas, "parar", lambda self, *a, **k: paradas.append(self))
    monkeypatch.setenv("AGENTE_ENV", ambiente)
    app = FastAPI()
    app.state.auth = novo_auth(tmp_path)
    app.state.legislacao = None
    transporte = rotas_conector.instalar_conector(app, lambda *a, **k: None, registro=RegistroDeUso(tmp_path / "uso.db"))
    assert not iniciadas  # só criar o app não baixa nada nem deixa thread
    with TestClient(app):
        assert bool(iniciadas) is atualiza and (not iniciadas or iniciadas[0] is transporte.faixas)
        assert not paradas
    assert paradas == [transporte.faixas]  # e a thread para quando o app desce


def test_o_ciclo_de_vida_que_o_app_ja_tinha_continua_rodando(tmp_path, monkeypatch):
    from contextlib import asynccontextmanager

    eventos = []

    @asynccontextmanager
    async def vida(_app):
        eventos.append("subiu")
        yield {"marca": "do app"}
        eventos.append("desceu")

    monkeypatch.setattr(rotas_conector.FaixasDasPlataformas, "iniciar", lambda self, *a, **k: eventos.append("listas"))
    monkeypatch.setenv("AGENTE_ENV", "production")
    app = FastAPI(lifespan=vida)
    app.state.auth = novo_auth(tmp_path)
    app.state.legislacao = None
    rotas_conector.instalar_conector(app, lambda *a, **k: None, registro=RegistroDeUso(tmp_path / "uso.db"))

    @app.get("/marca")
    def marca(request: Request):
        return {"marca": request.state.marca}

    with TestClient(app) as cliente:
        assert cliente.get("/marca").json() == {"marca": "do app"}
        assert eventos == ["listas", "subiu"]
    assert eventos == ["listas", "subiu", "desceu"]


def test_fila_cheia_recebe_503_na_hora(tmp_path):
    app = FastAPI()
    app.state.auth = novo_auth(tmp_path)
    app.state.legislacao = None
    rotas_conector.instalar_conector(app, lambda *a, **k: None, registro=RegistroDeUso(tmp_path / "uso.db"), fila=0)
    r = TestClient(app).post("/mcp", headers=JSON, json=rpc(1, "ping"))
    assert r.status_code == 503 and r.headers["retry-after"] == "2" and r.json()["error"]["code"] == -32000


def test_codigo_de_verificacao_da_openai(client, tmp_path, monkeypatch):
    monkeypatch.setattr(rotas_conector, "ARQUIVO_DO_DESAFIO", tmp_path / "nao-existe")
    monkeypatch.delenv("OPENAI_APPS_CHALLENGE", raising=False)
    assert client.get("/.well-known/openai-apps-challenge").status_code == 404
    monkeypatch.setenv("OPENAI_APPS_CHALLENGE", "codigo-da-variavel")
    r = client.get("/.well-known/openai-apps-challenge")
    assert r.status_code == 200 and r.text == "codigo-da-variavel" and r.headers["content-type"].startswith("text/plain")
    monkeypatch.delenv("OPENAI_APPS_CHALLENGE")
    arquivo = tmp_path / "openai-apps-challenge"
    arquivo.write_text("codigo-do-arquivo\n", encoding="utf-8")
    monkeypatch.setattr(rotas_conector, "ARQUIVO_DO_DESAFIO", arquivo)
    assert client.get("/.well-known/openai-apps-challenge").text == "codigo-do-arquivo"


def test_painel_so_para_administrador_com_duas_etapas_e_fica_na_trilha(client):
    assert client.get("/api/v1/conector/uso").status_code == 401
    assert client.get("/api/v1/conector/uso", headers=entrar(client, "maria")).status_code == 403
    h = entrar(client, "root")
    sem_duas_etapas = client.get("/api/v1/conector/uso", headers=h)
    assert sem_duas_etapas.status_code == 403 and "duas etapas" in sem_duas_etapas.json()["detail"]
    ativar_duas_etapas(client, h)
    painel = client.get("/api/v1/conector/uso?dias=7", headers=h)
    assert painel.status_code == 200
    assert {"totais", "por_dia", "por_ferramenta", "por_cliente", "estimativas", "diretas", "conferencia", "observacoes",
            "listas_de_ip"} <= set(painel.json())
    assert len(painel.json()["por_dia"]) == 7
    listas = {lista["plataforma"]: lista for lista in painel.json()["listas_de_ip"]}
    assert set(listas) == {"claude", "chatgpt"} and all(lista["tem_lista"] and lista["origem"] == "imagem" for lista in listas.values())
    assert listas["chatgpt"]["fonte"] == "https://openai.com/chatgpt-connectors.json"
    csv = client.get("/api/v1/conector/uso.csv", headers=h)
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    assert "attachment" in csv.headers["content-disposition"] and csv.text.splitlines()[0].startswith("dia;")
    trilha = " ".join(str(e) for e in client.app.state.audit.worm.ler("empresa_a"))
    assert "Painel de uso do conector" in trilha and "Exportação do uso do conector (CSV)" in trilha
    assert client.get("/api/v1/conector/uso?dias=0", headers=h).status_code == 422


def test_log_de_acesso_do_uvicorn_nao_registra_o_mcp():
    filtro = rotas_conector._SemMcpNoLogDeAcesso()

    def linha(caminho):
        return logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                                 ("203.0.113.9:5000", "POST", caminho, "1.1", 200), None)

    assert filtro.filter(linha("/mcp")) is False and filtro.filter(linha("/mcp/")) is False
    assert filtro.filter(linha("/mcp?x=1")) is False
    assert filtro.filter(linha("/health")) is True and filtro.filter(linha("/mcpx")) is True
    assert any(isinstance(f, rotas_conector._SemMcpNoLogDeAcesso) for f in logging.getLogger("uvicorn.access").filters)


def test_o_servidor_do_conector_so_expoe_ferramentas_de_leitura():
    servidor = ServidorMCP(catalogo=CatalogoDoConector(), servidor=SERVIDOR, instrucoes=INSTRUCOES)
    for f in servidor.ferramentas:
        assert f["annotations"]["readOnlyHint"] is True and f["annotations"]["destructiveHint"] is False
