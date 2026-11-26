"""Documentação interativa (/docs) e schema (/openapi.json): só no modo dev, e sem afrouxar o CSP de nenhuma outra resposta.

Antes, no modo dev o /docs abria em branco (o CSP bloqueava o Swagger), e em produção o /openapi.json ficava público."""

import base64
import json
import re

import pytest
from fastapi.testclient import TestClient

from agente_v2 import documentacao
from agente_v2.main import create_app
from contabil_agente.chat import ChatEngine, ChatStore
from contabil_agente.middleware.seguranca import CSP
from contabil_agente.security import pqc

from .test_api import nova_auditoria, novo_auth, novo_dispatcher


def cliente(tmp_path, monkeypatch, ambiente):
    monkeypatch.setenv("AGENTE_ENV", ambiente)
    if ambiente == "production":  # produção de verdade: exige a chave de assinatura da governança (como no servidor)
        par = pqc.DilithiumAssinatura.gerar_par()
        monkeypatch.setenv("GOVERNANCA_DSA_KEY", json.dumps({"pub": base64.b64encode(par.publica).decode(),
                                                             "priv": base64.b64encode(par.privada).decode()}))
    app = create_app(auth=novo_auth(tmp_path), engine=ChatEngine(llm=lambda m: "ok"), store=ChatStore(str(tmp_path / "chat.db")),
                     audit=nova_auditoria(tmp_path), dispatcher=novo_dispatcher(tmp_path))
    return TestClient(app)


def diretivas(csp):
    return {partes[0]: partes[1:] for partes in (d.split() for d in csp.split(";") if d.strip())}


def test_docs_no_dev_abre_com_nonce_por_requisicao_e_so_as_duas_urls_exatas_com_sri(tmp_path, monkeypatch):
    api = cliente(tmp_path, monkeypatch, "dev")
    r = api.get("/docs")
    assert r.status_code == 200 and "SwaggerUIBundle" in r.text
    politica = r.headers["content-security-policy"]
    [nonce] = re.findall(r"'nonce-([A-Za-z0-9_-]+)'", politica)
    assert f'<script nonce="{nonce}">' in r.text  # o mesmo nonce no cabeçalho e na tag
    d, rigido = diretivas(politica), diretivas(CSP)
    assert d["script-src"] == ["'self'", f"'nonce-{nonce}'", documentacao.URL_JS]  # sem unsafe-inline, sem unsafe-eval, sem o host
    assert d["style-src"] == rigido["style-src"] + [documentacao.URL_CSS]
    assert "https://cdn.jsdelivr.net" not in d["script-src"] + d["style-src"] + d["default-src"]
    # tudo o mais é exatamente o CSP rígido: só script-src e style-src mudam
    assert set(d) == set(rigido) | {"script-src"}
    assert {k: v for k, v in d.items() if k not in ("script-src", "style-src")} == {k: v for k, v in rigido.items() if k != "style-src"}
    assert f'src="{documentacao.URL_JS}" integrity="{documentacao.SRI_JS}" crossorigin="anonymous"' in r.text
    assert f'href="{documentacao.URL_CSS}" integrity="{documentacao.SRI_CSS}" crossorigin="anonymous"' in r.text
    assert '<link rel="icon" href="data:,">' in r.text and "tiangolo" not in r.text  # ícone sem terceiro host
    assert "@5/" not in r.text and re.fullmatch(r"\d+\.\d+\.\d+", documentacao.SWAGGER_UI)  # versão fixa, nunca a "última 5"
    outro = api.get("/docs").headers["content-security-policy"]
    assert re.findall(r"'nonce-([A-Za-z0-9_-]+)'", outro) != [nonce]  # um nonce novo a cada resposta


def test_aperto_no_csp_rigido_vale_para_o_docs_sem_mexer_na_documentacao(monkeypatch):
    from contabil_agente.middleware import seguranca

    monkeypatch.setattr(seguranca, "CSP", seguranca.CSP + "; object-src 'none'; upgrade-insecure-requests")
    d = diretivas(documentacao.csp("abc"))
    assert d["object-src"] == ["'none'"] and d["upgrade-insecure-requests"] == []
    assert d["script-src"] == ["'self'", "'nonce-abc'", documentacao.URL_JS]
    # se o CSP rígido ganhar um script-src próprio, o do /docs continua só com 'self', o nonce e a URL exata
    monkeypatch.setattr(seguranca, "CSP", seguranca.CSP + "; script-src 'self' https://exemplo.com")
    assert diretivas(documentacao.csp("abc"))["script-src"] == ["'self'", "'nonce-abc'", documentacao.URL_JS]


@pytest.mark.parametrize("caminho", ["/", "/api/v1/calculo/tipos", "/docs/x", "/docsx", "/docs/", "/docs/oauth2-redirect", "/openapi.json"])
def test_toda_outra_resposta_mantem_exatamente_o_csp_rigido(tmp_path, monkeypatch, caminho):
    r = cliente(tmp_path, monkeypatch, "dev").get(caminho, follow_redirects=False)
    assert r.headers["content-security-policy"] == CSP, caminho


def test_schema_so_existe_no_dev(tmp_path, monkeypatch):
    r = cliente(tmp_path, monkeypatch, "dev").get("/openapi.json")
    assert r.status_code == 200 and "/api/v1/legislacao/consultar" in r.json()["paths"]
    assert "/docs" not in r.json()["paths"]  # a página não aparece no schema


@pytest.mark.parametrize("caminho", ["/docs", "/openapi.json", "/redoc", "/docs/oauth2-redirect"])
def test_em_producao_documentacao_e_schema_dao_404_com_o_csp_rigido(tmp_path, monkeypatch, caminho):
    r = cliente(tmp_path, monkeypatch, "production").get(caminho)
    assert r.status_code == 404 and r.headers["content-security-policy"] == CSP, caminho
