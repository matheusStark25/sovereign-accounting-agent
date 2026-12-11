"""Monta o ZIP do app do ChatGPT (formato Agent Plugins da OpenAI) a partir de plugin.json e mcp.json.

Uso, na raiz do repositório:
    python lojas/chatgpt/montar_pacote.py --video https://...   # pacote para enviar à revisão
    python lojas/chatgpt/montar_pacote.py --rascunho            # sem o vídeo: só para conferir no painel

O ZIP sai em lojas/chatgpt/dist/ com plugin.json e mcp.json na raiz e o ícone do site em assets/. Antes de montar, o script
confere os limites que a OpenAI documenta (tamanho dos textos, quantidade de prompts, testes, palavras-chave e endereços);
se algo passar do limite, ele para e diz o quê.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

PASTA = Path(__file__).resolve().parent
RAIZ = PASTA.parents[1]
ICONE = RAIZ / "agente_v2" / "web" / "assets" / "icone-512.png"
NOME_DO_ZIP = "sovereign-accounting-agent.zip"

RAIZ_PERMITIDA = {"$schema", "name", "version", "description", "author", "homepage", "repository", "license", "keywords",
                  "extensions"}
LIMITES_DA_INTERFACE = {"displayName": 30, "shortDescription": 30, "longDescription": 4000, "developerName": 80,
                        "websiteURL": 1024, "supportURL": 1024, "privacyPolicyURL": 1024, "termsOfServiceURL": 1024}
OBRIGATORIOS_DA_INTERFACE = ("displayName", "shortDescription", "longDescription", "developerName", "category",
                             "websiteURL", "supportURL", "privacyPolicyURL", "termsOfServiceURL", "logo", "composerIcon")
# as diretrizes da OpenAI proíbem preço, assinatura, teste grátis e promoção no texto, e app de "demo" ou "trial"
PROIBIDAS = re.compile(r"\b(free|grátis|gratuit[oa]|gratis|price|pricing|preço|precio|subscription|assinatura|suscripci"
                       r"ón|trial|demo|discount|desconto|promo\w*)\b", re.IGNORECASE)


def ler() -> Dict[str, Any]:
    return {"plugin": json.loads((PASTA / "plugin.json").read_text(encoding="utf-8")),
            "mcp": json.loads((PASTA / "mcp.json").read_text(encoding="utf-8"))}


def conferir(plugin: Dict[str, Any], mcp: Dict[str, Any], para_revisao: bool = True) -> List[str]:
    """Lista o que impede o envio (vazia quando está tudo certo)."""
    problemas: List[str] = []
    if set(plugin) - RAIZ_PERMITIDA:
        problemas.append(f"chaves que a raiz do plugin.json não aceita: {sorted(set(plugin) - RAIZ_PERMITIDA)}")
    if plugin.get("$schema") != "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json":
        problemas.append("$schema do plugin.json diferente do oficial")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", plugin.get("name", "")) or len(plugin.get("name", "")) > 64:
        problemas.append("name: só letras minúsculas, números e hífen simples, até 64 caracteres")
    if not re.fullmatch(r"\d+\.\d+\.\d+", plugin.get("version", "")):
        problemas.append("version precisa ser uma versão semântica (1.2.3)")
    if len(plugin.get("description", "")) > 4000 or len(plugin.get("keywords", [])) > 25:
        problemas.append("description até 4000 caracteres e no máximo 25 keywords")
    openai = plugin.get("extensions", {}).get("com.openai", {})
    interface = openai.get("interface", {})
    problemas += [f"interface.{c} faltando" for c in OBRIGATORIOS_DA_INTERFACE if not interface.get(c)]
    problemas += [f"interface.{c} passa de {n} caracteres" for c, n in LIMITES_DA_INTERFACE.items() if len(interface.get(c, "")) > n]
    problemas += [f"interface.{c} precisa ser https" for c in LIMITES_DA_INTERFACE if c.endswith("URL")
                  and not str(interface.get(c, "")).startswith("https://")]
    capacidades, prompts = interface.get("capabilities", []), interface.get("defaultPrompt", [])
    if len(capacidades) > 20 or any(len(c) > 120 for c in capacidades):
        problemas.append("capabilities: no máximo 20, com até 120 caracteres cada")
    if len(prompts) > 3 or any(len(p) > 128 for p in prompts) or len(set(prompts)) != len(prompts):
        problemas.append("defaultPrompt: no máximo 3, diferentes, com até 128 caracteres cada")
    for chave in ("brandColor", "brandColorDark"):
        if chave in interface and not re.fullmatch(r"#[0-9A-Fa-f]{6}", interface[chave]):
            problemas.append(f"interface.{chave} precisa ser #RRGGBB")
    for chave in ("logo", "composerIcon"):
        if not str(interface.get(chave, "")).startswith("./"):
            problemas.append(f"interface.{chave} precisa começar com ./")
    traducoes = openai.get("publication", {}).get("translations", {})
    for idioma, texto in traducoes.items():
        if len(texto.get("subtitle", "")) > 30 or "\n" in texto.get("subtitle", "") or len(texto.get("description", "")) > 4000:
            problemas.append(f"translations.{idioma}: subtitle até 30 caracteres numa linha e description até 4000")
    textos = [interface.get("displayName", ""), interface.get("shortDescription", ""), interface.get("longDescription", ""),
              plugin.get("description", "")] + capacidades + [t.get(k, "") for t in traducoes.values() for k in ("subtitle", "description")]
    achadas = sorted({m.group(0).lower() for t in textos for m in PROIBIDAS.finditer(t)})
    if achadas:
        problemas.append(f"palavras que as diretrizes da OpenAI não aceitam na listagem: {achadas}")
    casos = openai.get("review", {}).get("test_cases", {})
    positivos, negativos = casos.get("positive", []), casos.get("negative", [])
    if len(positivos) != 5 or len(negativos) != 3:
        problemas.append("são exigidos exatamente 5 testes positivos e 3 negativos")
    for caso in positivos:
        if not all(caso.get(k) for k in ("description", "prompt", "tools_triggered", "expected_behavior")):
            problemas.append(f"teste positivo incompleto: {caso.get('description', '?')[:40]}")
    for caso in negativos:
        if not all(caso.get(k) for k in ("description", "prompt")):
            problemas.append(f"teste negativo incompleto: {caso.get('description', '?')[:40]}")
    if para_revisao and not str(openai.get("review", {}).get("demo_recording_url", "")).startswith("https://"):
        problemas.append("review.demo_recording_url: o link do vídeo (https) é obrigatório para a revisão")
    servidores = mcp.get("mcpServers", {})
    if mcp.get("$schema") != "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json" or len(servidores) != 1:
        problemas.append("mcp.json precisa do $schema oficial e de um único servidor")
    for servidor in servidores.values():
        if servidor.get("type") != "streamable-http" or not str(servidor.get("url", "")).startswith("https://"):
            problemas.append("o servidor do mcp.json precisa ser streamable-http com URL https")
        if servidor.get("headers"):
            problemas.append("a OpenAI não aceita headers fixos num servidor público")
        if servidor.get("extensions", {}).get("com.openai", {}).get("auth", {}).get("type") != "none":
            problemas.append("o conector não tem login: auth.type precisa ser \"none\"")
    return problemas


def montar(video: Optional[str], saida: Optional[Path] = None) -> Path:
    arquivos = ler()
    plugin, mcp = arquivos["plugin"], arquivos["mcp"]
    if video:
        plugin["extensions"]["com.openai"]["review"]["demo_recording_url"] = video
    problemas = conferir(plugin, mcp, para_revisao=bool(video))
    if problemas:
        raise SystemExit("O pacote não foi montado:\n- " + "\n- ".join(problemas))
    saida = saida or PASTA / "dist" / NOME_DO_ZIP
    saida.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as zip_:
        zip_.writestr("plugin.json", json.dumps(plugin, ensure_ascii=False, indent=2) + "\n")
        zip_.writestr("mcp.json", json.dumps(mcp, ensure_ascii=False, indent=2) + "\n")
        interface = plugin["extensions"]["com.openai"]["interface"]
        for chave in ("logo", "composerIcon"):
            zip_.write(ICONE, interface[chave][2:])
    return saida


def main(argv: Optional[List[str]] = None) -> int:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    grupo = args.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--video", help="link https do vídeo de demonstração, acessível aos revisores")
    grupo.add_argument("--rascunho", action="store_true", help="monta sem o vídeo (não serve para enviar à revisão)")
    opcoes = args.parse_args(argv)
    caminho = montar(None if opcoes.rascunho else opcoes.video)
    print(f"Pacote pronto: {caminho}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
