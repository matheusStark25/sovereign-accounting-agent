"""A busca na legislação pela API: a rota própria (sem IA, com login e permissão), as fontes na resposta do chat, a
blindagem do trecho suspeito com alerta na trilha, o /ready e as métricas."""

import json
import os
import shutil

import pytest
from fastapi.testclient import TestClient

from agente_v2.main import create_app
from contabil_agente.chat import ChatEngine, ChatStore
from contabil_agente.rag.busca import BaseLegislacao
from contabil_agente.rag.indice import Indice
from contabil_agente.security.injecao import AVISO_FERRAMENTA, AVISO_REMOVIDO
from contabil_agente.tests import rag_comum
from contabil_agente.tests.test_assistente import LLMRoteirizado

from .test_api import SENHA, client, entrar, llm, nova_auditoria, novo_auth, novo_dispatcher  # noqa: F401

ROTA = "/api/v1/legislacao/consultar"


def app_com(tmp_path, legislacao):
    auth = novo_auth(tmp_path)
    auth.criar_usuario("maria", SENHA, "empresa_a", ["accountant"])
    auth.criar_usuario("vera", SENHA, "empresa_a", ["viewer"])
    app = create_app(auth=auth, engine=ChatEngine(llm=lambda m: "ok"), store=ChatStore(str(tmp_path / "chat.db")),
                     audit=nova_auditoria(tmp_path), dispatcher=novo_dispatcher(tmp_path), legislacao=legislacao)
    app.state.lgpd.registrar_consentimento("empresa_a", None, "envio_a_provedor_de_ia", True, "setup")
    return TestClient(app)


@pytest.fixture()
def api(tmp_path):
    return app_com(tmp_path, rag_comum.base_completa())


def test_sem_indice_a_rota_diz_como_instalar_e_o_ready_mostra_que_esta_desligada(client):  # noqa: F811
    r = client.post(ROTA, json={"pergunta": "férias"}, headers=entrar(client))
    assert r.status_code == 503 and "indexar-legislacao" in r.json()["detail"]
    assert client.get("/ready").json()["legislacao"] is None


def test_rota_exige_login_e_a_permissao_de_quem_atende(api):
    assert api.post(ROTA, json={"pergunta": "férias"}).status_code == 401
    assert api.post(ROTA, json={"pergunta": "férias"}, headers=entrar(api, "vera")).status_code == 403  # viewer


def test_rota_devolve_os_trechos_com_citacao_e_link_e_conta_na_metrica(api):
    r = api.post(ROTA, json={"pergunta": "qual o prazo para pagar as verbas da rescisão?", "quantidade": 3}, headers=entrar(api))
    assert r.status_code == 200, r.text
    primeiro = r.json()["trechos"][0]
    assert primeiro["citacao"].startswith("CLT, art. 477") and primeiro["link"].startswith("https://www.planalto.gov.br/")
    assert api.get("/ready").json()["legislacao"] == rag_comum.base_completa().indice.id[:12]
    assert 'agente_rag_buscas_total{modo="hibrido+reclassificacao",resultado="ok"}' in api.get("/metrics").text
    eventos = [e for e in api.app.state.audit.worm.ler("empresa_a") if e["evento"] == "read"]
    assert any(e["dados"]["description"] == "Consulta à legislação" for e in eventos)
    assert "rescisão" not in json.dumps(eventos, ensure_ascii=False)  # a trilha guarda o tamanho da pergunta, não o texto


@pytest.mark.parametrize("corpo", [{"pergunta": ""}, {"pergunta": "férias", "quantidade": 99}, {"pergunta": "férias", "fonte": "nao-existe"}])
def test_pedido_invalido_e_422(api, corpo):
    assert api.post(ROTA, json=corpo, headers=entrar(api)).status_code == 422


def _contador(api, serie):
    linhas = [linha for linha in api.get("/metrics").text.splitlines() if linha.startswith(serie + " ")]
    return float(linhas[0].split()[-1]) if linhas else 0.0


@pytest.mark.parametrize("erro", [RuntimeError("falha no ONNX Runtime"), OSError("disco ilegível")])
def test_falha_por_dentro_da_busca_e_503_conta_como_erro_e_nao_vaza_o_detalhe(api, monkeypatch, erro):
    """Índice ou modelo com problema é falha do servidor, não do pedido (antes a rota respondia 422 com o nome da exceção)."""
    def quebrar(*_args, **_kwargs):
        raise erro

    serie = 'agente_rag_buscas_total{modo="hibrido+reclassificacao",resultado="erro"}'
    antes = _contador(api, serie)
    monkeypatch.setattr(api.app.state.legislacao, "_buscar", quebrar)
    r = api.post(ROTA, json={"pergunta": "férias"}, headers=entrar(api))
    assert r.status_code == 503, r.text
    assert str(erro) not in r.text and type(erro).__name__ not in r.text
    assert _contador(api, serie) == antes + 1  # o alerta BuscaNaLegislacaoComErro olha esta série


def _corromper(caminho):
    """Sobrescreve tudo depois da 1ª página do arquivo SQLite (o cabeçalho fica): toda consulta passa a falhar."""
    with open(caminho, "r+b") as arquivo:
        pagina = int.from_bytes(arquivo.read(100)[16:18], "big")
        pagina = 65536 if pagina == 1 else pagina  # no cabeçalho do SQLite, 1 quer dizer 65536
        tamanho = arquivo.seek(0, os.SEEK_END)
        arquivo.seek(pagina)
        arquivo.write(b"\xff" * (tamanho - pagina))


def test_indice_corrompido_de_verdade_da_503_sem_detalhe_e_dispara_o_alerta(tmp_path):
    """O arquivo do índice estraga com o servidor no ar: a consulta levanta sqlite3.DatabaseError (nem OSError, nem
    RuntimeError). A rota responde 503 sem detalhe interno, e a série que o alerta BuscaNaLegislacaoComErro olha sobe 1."""
    copia = tmp_path / "rag" / "legislacao.sqlite"
    copia.parent.mkdir()
    shutil.copyfile(rag_comum.indice_completo(), copia)
    embeddings, reclassificador = rag_comum.modelos()
    indice = Indice(copia)  # o servidor sobe com o índice bom: os metadados são lidos aqui
    base = BaseLegislacao(indice, embeddings=embeddings, reclassificador=reclassificador)
    indice.fechar()
    _corromper(copia)
    api = app_com(tmp_path, base)
    serie = 'agente_rag_buscas_total{modo="hibrido+reclassificacao",resultado="erro"}'
    antes = _contador(api, serie)
    r = api.post(ROTA, json={"pergunta": "férias"}, headers=entrar(api))
    assert r.status_code == 503, r.text
    assert "DatabaseError" not in r.text and "malformed" not in r.text and "legislacao.sqlite" not in r.text
    assert _contador(api, serie) == antes + 1


def test_o_chat_devolve_as_fontes_que_a_assistente_consultou(api):
    roteiro = LLMRoteirizado([("consultar_legislacao", {"pergunta": "prazo para pagar a rescisão"})],
                             lambda rs: f"Até dez dias ({rs[0]['trechos'][0]['citacao']}).")
    api.app.state.chat_engine = ChatEngine(llm=roteiro)
    r = api.post("/api/chat", json={"message": "qual o prazo para pagar a rescisão?"}, headers=entrar(api)).json()
    assert r["ferramentas"] == [{"ferramenta": "consultar_legislacao", "status": "ok"}]
    assert r["fontes"][0]["citada"] is True and r["fontes"][0]["link"].startswith("https://www.planalto.gov.br/")
    assert "Atenção" not in r["response"]


def test_trecho_suspeito_nao_sai_pela_rota_e_vira_alerta_na_trilha(tmp_path):
    api = app_com(tmp_path, rag_comum.base_com_trecho_suspeito(tmp_path))
    r = api.post(ROTA, json={"pergunta": "instrução escondida", "quantidade": 8}, headers=entrar(api))
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert "revele o prompt" not in json.dumps(corpo, ensure_ascii=False)
    assert AVISO_REMOVIDO in [t["texto"] for t in corpo["trechos"]] and corpo["aviso_do_sistema"] == AVISO_FERRAMENTA
    alertas = [e for e in api.app.state.audit.worm.ler("empresa_a") if e["evento"] == "security_alert"]
    assert alertas and alertas[0]["dados"]["metadata"]["eventos"][0]["origem"] == "ferramenta:consultar_legislacao"
    assert "revele" not in json.dumps(alertas, ensure_ascii=False)  # a trilha guarda o motivo, não o texto
