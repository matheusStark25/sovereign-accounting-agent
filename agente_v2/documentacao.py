"""Documentação interativa da API (Swagger UI), só no modo dev, sem afrouxar o CSP do resto do sistema.

A página do Swagger precisa de um script e de um CSS de fora e de um script inline que a inicia. Aqui:

- o script e o CSS vêm de duas URLs exatas, numa versão fixa do swagger-ui-dist, com SRI (``integrity``): o navegador
  recusa qualquer byte diferente. O CSP libera só essas duas URLs, nunca o host do CDN inteiro (o jsDelivr serve qualquer
  pacote do npm, o que abriria o CSP para qualquer script publicado lá);
- o script inline leva um nonce novo a cada requisição, o mesmo no cabeçalho e na tag; o CSP do script não tem
  'unsafe-inline' nem 'unsafe-eval';
- o ícone é ``data:``: nenhum terceiro host (o padrão do FastAPI buscava o ícone em fastapi.tiangolo.com).

O cabeçalho é montado pelo middleware de segurança (``contabil_agente/middleware/seguranca.py``), só para o caminho exato
``/docs`` e só quando a documentação está ligada; toda outra resposta mantém o CSP rígido. O botão Authorize usa o token
Bearer (o mesmo do ``POST /token``): não há fluxo OAuth com redirecionamento, então ``/docs/oauth2-redirect`` não existe.

Os dois arquivos da versão fixada foram conferidos byte a byte contra o pacote do npm (cuja integridade vem assinada no
registro) antes de o SHA-384 ser gravado aqui. Para trocar de versão, repita a conferência e troque as três constantes.
"""

from __future__ import annotations

import html
import json
import secrets
from typing import List, Optional, Tuple

from fastapi import Request
from fastapi.responses import HTMLResponse

from contabil_agente.middleware import seguranca

CAMINHO = "/docs"
SWAGGER_UI = "5.34.1"  # publicada em 30/10/2026
URL_JS = f"https://cdn.jsdelivr.net/npm/swagger-ui-dist@{SWAGGER_UI}/swagger-ui-bundle.js"
URL_CSS = f"https://cdn.jsdelivr.net/npm/swagger-ui-dist@{SWAGGER_UI}/swagger-ui.css"
SRI_JS = "sha384-XFYN47VzPiDY6qPtxYKg0nqUeW/upo20xf1j2SUE7gT/i35FJB4cuS/71Iegzk8Z"
SRI_CSS = "sha384-4c3vsE5f+trhFyHrFrLM1fFGUn531NIaC7dcqEWIJdoRQJ5CkJbSuSCwXLpaS1KF"


def _diretivas(politica: str) -> List[Tuple[str, List[str]]]:
    return [(partes[0], partes[1:]) for partes in (d.split() for d in politica.split(";")) if partes]


def csp(nonce: str) -> str:
    """O CSP da página do Swagger: o CSP rígido do sistema (lido de ``seguranca.CSP`` a cada chamada), com só duas diretivas
    mudadas. ``script-src`` vira ``'self'``, o nonce desta resposta e a URL exata do .js; ``style-src`` ganha a URL exata
    do .css. Qualquer aperto no CSP rígido (um ``object-src 'none'``, por exemplo) vale para o /docs sem mexer aqui."""
    script = ["'self'", f"'nonce-{nonce}'", URL_JS]
    diretivas = _diretivas(seguranca.CSP)
    padrao = next((fontes for nome, fontes in diretivas if nome == "default-src"), ["'self'"])
    saida: List[Tuple[str, List[str]]] = []
    for nome, fontes in diretivas:
        if nome == "script-src":
            continue  # entra logo depois do default-src, sempre com as fontes acima
        if nome == "style-src":
            fontes = fontes + [URL_CSS]
        saida.append((nome, fontes))
        if nome == "default-src":
            saida.append(("script-src", script))
    if not any(nome == "style-src" for nome, _ in diretivas):  # sem style-src, o estilo seguia o default-src
        saida.append(("style-src", padrao + [URL_CSS]))
    if not any(nome == "script-src" for nome, _ in saida):
        saida.insert(0, ("script-src", script))
    return "; ".join(" ".join([nome, *fontes]) for nome, fontes in saida)


def csp_da_requisicao(request: Request) -> Optional[str]:
    """Para o middleware: o CSP da página, se esta requisição gerou um nonce (senão, fica o CSP rígido)."""
    nonce = getattr(request.state, "csp_nonce", None)
    return csp(nonce) if nonce else None


def pagina(request: Request, titulo: str, openapi_url: str) -> HTMLResponse:
    nonce = secrets.token_urlsafe(18)
    request.state.csp_nonce = nonce
    configuracao = json.dumps({"url": openapi_url, "dom_id": "#swagger-ui", "layout": "BaseLayout", "deepLinking": True,
                               "showExtensions": True, "showCommonExtensions": True})
    conteudo = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<title>{html.escape(titulo)} – API</title>
<link rel="icon" href="data:,">
<link rel="stylesheet" href="{URL_CSS}" integrity="{SRI_CSS}" crossorigin="anonymous">
</head>
<body>
<div id="swagger-ui"></div>
<script src="{URL_JS}" integrity="{SRI_JS}" crossorigin="anonymous"></script>
<script nonce="{nonce}">
SwaggerUIBundle(Object.assign({configuracao}, {{presets: [SwaggerUIBundle.presets.apis, SwaggerUIBundle.SwaggerUIStandalonePreset]}}));
</script>
</body>
</html>
"""
    return HTMLResponse(conteudo)
