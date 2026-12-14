"""As páginas públicas do conector e o painel: geradas em dia, servidas nos endereços certos, sem nada de fora, sem JS
inline e com o texto que as lojas pedem (privacidade com o que é coletado, por quanto tempo e para quê)."""

import re
from datetime import date

import pytest
from fastapi.testclient import TestClient

from agente_v2.main import WEB_DIR, create_app
from contabil_agente.chat import ChatEngine, ChatStore
from contabil_agente.conector import paginas
from contabil_agente.conector.ferramentas import CatalogoDoConector

from .test_api import nova_auditoria, novo_auth, novo_dispatcher

HTMLS = sorted(p for p in WEB_DIR.rglob("*.html"))
PROIBIDAS = ("demo", "demonstração", "trial", "beta", "milhares", "clientes reais", "em produção", "assinatura", "R$/mês",
             "por mês, ", "plano pago", "premium")


class LegislacaoFalsa:
    fontes = {"clt": {"sigla": "CLT"}}


@pytest.fixture()
def client(tmp_path):
    app = create_app(auth=novo_auth(tmp_path), engine=ChatEngine(llm=None), store=ChatStore(str(tmp_path / "chat.db")),
                     audit=nova_auditoria(tmp_path), dispatcher=novo_dispatcher(tmp_path))
    return TestClient(app)


def test_paginas_gravadas_sao_as_que_o_gerador_faz():
    assert paginas.diferencas() == [], "rode: python -m contabil_agente.conector.paginas"


def test_documentacao_lista_exatamente_as_ferramentas_do_catalogo():
    catalogo = CatalogoDoConector(legislacao=LegislacaoFalsa(), hoje=lambda: date(2026, 12, 11))
    assert [f.nome for f in paginas.FERRAMENTAS] == catalogo.nomes()
    for caminho in ("documentacao/index.html", "en/docs/index.html"):
        texto = (WEB_DIR / caminho).read_text(encoding="utf-8")
        assert all(f"<code>{nome}</code>" in texto for nome in catalogo.nomes())


@pytest.mark.parametrize("arquivo", HTMLS, ids=lambda p: str(p.relative_to(WEB_DIR)))
def test_nenhuma_pagina_carrega_nada_de_fora_nem_tem_js_inline(arquivo):
    html = arquivo.read_text(encoding="utf-8")
    recursos = re.findall(r'<(?:script|img|iframe|source|video|audio)\b[^>]*\bsrc="([^"]+)"', html)
    recursos += [href for tag in re.findall(r"<link\b[^>]*>", html)
                 if re.search(r'rel="(?:stylesheet|icon|preload|modulepreload|manifest)"', tag)
                 for href in re.findall(r'href="([^"]+)"', tag)]
    assert recursos and all(not re.match(r"(?i)(https?:)?//", r) for r in recursos), recursos  # <a> para fora pode
    assert "<script>" not in html and not re.search(r"\son[a-z]+\s*=", html) and "javascript:" not in html


@pytest.mark.parametrize("nome", [n for n in paginas.gerar() if n.endswith(".html")])
def test_paginas_publicas_sem_promessa_que_nao_foi_medida(nome):
    texto = (WEB_DIR / nome).read_text(encoding="utf-8").lower()
    assert not [p for p in PROIBIDAS if p.lower() in texto]
    assert 'lang="' in texto and '<meta name="description"' in texto and 'rel="canonical"' in texto


@pytest.mark.parametrize("arquivo, trechos", [
    ("privacidade/index.html", ["HMAC-SHA256", "400 dias", "não são gravados", "não é gravado", "LGPD", "15 dias", "cookies",
                                "Oracle Cloud Infrastructure", "não grava registro de acesso",
                                "5 arquivos de 20 MB", "trilha de auditoria", "us-ashburn-1", "art. 33, IX", "guardadas por 3 dias",
                                "Os códigos de visitante nunca vêm do endereço IP", "dados anonimizados (LGPD, art. 12)",
                                "Não temos meio próprio de ligar um código a uma pessoa", "por até um minuto",
                                "(execução do serviço, LGPD art. 7º, V)", "o IP que chega é o desses servidores",
                                "aplicar os limites de uso que fazem parte do serviço (LGPD, art. 33, IX, com o art. 7º, V)",
                                "plataforma não verificada"]),
    ("en/privacy/index.html", ["HMAC-SHA256", "400 days", "are not stored", "is not stored", "LGPD", "15 days",
                               "cookies", "Oracle Cloud Infrastructure", "keeps no access log",
                               "5 files of 20 MB", "audit trail", "us-ashburn-1", "art. 33, IX", "kept for 3 days",
                               "Visitor codes never come from the IP address", "anonymized data (LGPD, art. 12)",
                               "We have no means of our own to link a code to a person", "for up to one minute",
                               "(performance of the service, LGPD art. 7, V)", "the IP address that arrives is the address of those servers",
                               "apply the usage limits that are part of the service (LGPD, art. 33, IX, with art. 7, V)",
                               "unverified platform"]),
    ("termos/index.html", ["O serviço tem limites de uso, que fazem parte dele", "por até um minuto e sem gravá-lo",
                           "saiu mesmo dos servidores dessas empresas"]),
    ("en/terms/index.html", ["The service has usage limits, which are part of it", "for up to one minute and without storing it",
                             "really left those companies' servers"]),
])
def test_politica_diz_o_que_coleta_por_quanto_tempo_e_para_que(arquivo, trechos):
    texto = " ".join((WEB_DIR / arquivo).read_text(encoding="utf-8").split())
    assert not [t for t in trechos if t not in texto]


@pytest.mark.parametrize("arquivo, proibidos", [
    ("privacidade/index.html", ["legítimo interesse", "art. 7º, IX", "o endereço IP junto com", "pseudônimo"]),
    ("en/privacy/index.html", ["legitimate interest", "art. 7, IX", "IP address together with", "pseudonymous"]),
    ("index.html", ["pseudônimo"]),
    ("en/index.html", ["pseudonymous"]),
])
def test_politica_sem_legitimo_interesse_e_sem_ip_no_codigo_de_visitante(arquivo, proibidos):
    texto = " ".join((WEB_DIR / arquivo).read_text(encoding="utf-8").split())
    assert not [t for t in proibidos if t in texto]


def test_numero_de_teste_aparece_como_teste():
    for idioma in ("pt", "en"):
        assert "teste" in paginas.MEDICAO["pt"] and "test" in paginas.MEDICAO["en"]
        texto = (WEB_DIR / ("index.html" if idioma == "pt" else "en/index.html")).read_text(encoding="utf-8")
        assert paginas.MEDICAO[idioma].split(",")[0] in texto


def test_rotas_do_site_e_do_sistema(client):
    raiz = client.get("/")
    assert raiz.status_code == 200 and paginas.ENDERECO in raiz.text and 'lang="pt-BR"' in raiz.text
    assert 'lang="en"' in client.get("/en/").text
    for caminho in ("/documentacao/", "/privacidade/", "/termos/", "/suporte/", "/en/docs/", "/en/privacy/", "/en/terms/",
                    "/en/support/", "/robots.txt", "/sitemap.xml", "/assets/site.css", "/assets/site.js"):
        assert client.get(caminho).status_code == 200, caminho
    icone = client.get("/assets/icone-512.png")
    assert icone.status_code == 200 and icone.headers["content-type"] == "image/png"
    sem_barra = client.get("/privacidade", follow_redirects=False)
    assert sem_barra.status_code in (301, 307, 308) and sem_barra.headers["location"].endswith("/privacidade/")
    app = client.get("/app/")
    assert app.status_code == 200 and 'id="usuario"' in app.text  # o sistema web, com o login, em /app/
    painel = client.get("/app/conector.html")
    assert painel.status_code == 200 and 'name="robots" content="noindex, nofollow"' in painel.text
    assert "Disallow: /app/" in client.get("/robots.txt").text


def test_painel_nao_usa_innerhtml_nem_guarda_token_novo():
    js = (WEB_DIR / "app" / "conector.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "eval(" not in js and "localStorage" not in js
    assert 'sessionStorage.getItem("mh_token")' in js
