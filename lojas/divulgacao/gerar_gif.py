"""Gera o GIF de demonstração com chamadas reais ao conector, feitas pelo cliente oficial do MCP em Python.

Uso, na raiz do repositório (precisa do pacote ``mcp``, que está em requirements-dev.txt):
    python lojas/divulgacao/gerar_gif.py                                  # servidor público
    python lojas/divulgacao/gerar_gif.py --url http://127.0.0.1:8000/mcp  # prévia num servidor local

O GIF mostra o endereço chamado, o pedido, a ferramenta e o resultado que o servidor devolveu, sem nenhum valor escrito à
mão. O cliente se identifica como "sovereign-teste-gif", e o conector conta essas chamadas como teste: elas ficam fora dos
números de uso e do contador público.
"""

from __future__ import annotations

import argparse
import asyncio
import textwrap
from pathlib import Path
from typing import List, Tuple

from mcp import Client
from mcp.types import Implementation
from PIL import Image, ImageDraw, ImageFont

LARGURA, ALTURA, MARGEM = 880, 500, 28
FUNDO, TEXTO, SUAVE, VERDE, OURO = "#111917", "#e9eee9", "#a8b5af", "#6fbf9f", "#d9b86c"
PEDIDOS = [
    ("Quanto de IRRF desconta um salário de R$ 6.000 com 1 dependente em janeiro de 2026?", "calcular_irrf",
     {"salario": 6000, "dependentes": 1, "competencia": "2026-01"},
     [("INSS considerado", "inss_considerado"), ("Base de cálculo", "base_calculo"), ("Imposto pela tabela", "imposto_tabela"),
      ("Redução da Lei 15.270", "reducao"), ("IRRF", "irrf")]),
    ("Rescisão sem justa causa: salário R$ 3.500, de 10/03/2022 a 15/10/2026, aviso indenizado, saldo para fins "
     "rescisórios do FGTS R$ 9.800",
     "calcular_rescisao",
     {"salario": 3500, "tipo_rescisao": "sem_justa_causa", "data_admissao": "2022-03-10", "data_demissao": "2026-10-15",
      "aviso_previo": "indenizado", "saldo_fgts": 9800},
     [("Total de proventos", "total_proventos"), ("Descontos", "total_descontos"), ("Líquido", "total_liquido"),
      ("Multa de 40% do FGTS", "fgts.multa")]),
    ("Calcule o INSS de um salário de R$ 3.000 em maio de 2019.", "calcular_inss",
     {"salario": 3000, "competencia": "2019-05"}, []),
]


def brl(valor: float) -> str:
    return "R$ " + f"{valor:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def fonte(tamanho: int, negrito: bool = False) -> ImageFont.ImageFont:
    for nome in (("consolab.ttf", "DejaVuSansMono-Bold.ttf") if negrito else ("consola.ttf", "DejaVuSansMono.ttf")):
        try:
            return ImageFont.truetype(nome, tamanho)
        except OSError:
            continue
    return ImageFont.load_default()


async def chamar(url: str) -> List[Tuple[str, str, dict, List[Tuple[str, str]]]]:
    cenas = []
    async with Client(url, mode="auto", client_info=Implementation(name="sovereign-teste-gif", version="1")) as cliente:
        for pedido, ferramenta, argumentos, campos in PEDIDOS:
            resposta = await cliente.call_tool(ferramenta, argumentos)
            conteudo = resposta.structured_content or {}
            resultado = conteudo.get("resultado", conteudo)
            if resposta.is_error or resultado.get("status") == "erro":
                linhas = [("recusa", resultado.get("mensagem", "erro"))]
            else:
                linhas = []
                for rotulo, caminho in campos:
                    valor = resultado
                    for parte in caminho.split("."):
                        valor = valor[parte]
                    linhas.append((rotulo, brl(valor)))
            cenas.append((pedido, ferramenta, argumentos, linhas))
    return cenas


def quadro(url: str, pedido: str, ferramenta: str, linhas: List[Tuple[str, str]], mostrar: int) -> Image.Image:
    img = Image.new("RGB", (LARGURA, ALTURA), FUNDO)
    d = ImageDraw.Draw(img)
    pequena, normal, forte = fonte(15), fonte(19), fonte(21, negrito=True)
    d.text((MARGEM, 18), f"Sovereign Accounting Agent · MCP · {url}", fill=SUAVE, font=pequena)
    y = 62
    d.text((MARGEM, y), "Pedido", fill=SUAVE, font=pequena)
    for linha in textwrap.wrap(pedido, 66):
        y += 26
        d.text((MARGEM, y), linha, fill=TEXTO, font=normal)
    y += 44
    d.text((MARGEM, y), f"Ferramenta: {ferramenta}", fill=OURO, font=normal)
    y += 44
    for rotulo, valor in linhas[:mostrar]:
        if rotulo == "recusa":
            for parte in textwrap.wrap(valor, 70):
                d.text((MARGEM, y), parte, fill=TEXTO, font=normal)
                y += 28
            continue
        d.text((MARGEM, y), rotulo, fill=SUAVE, font=normal)
        largura = d.textlength(valor, font=forte)
        d.text((LARGURA - MARGEM - largura, y - 1), valor, fill=VERDE if rotulo in ("IRRF", "Líquido") else TEXTO, font=forte)
        y += 34
    d.text((MARGEM, ALTURA - 34), "Valores do motor de cálculo com as tabelas oficiais · sovereign-agent.duckdns.org",
           fill=SUAVE, font=pequena)
    return img


def gerar(url: str, saida: Path) -> Path:
    quadros, duracoes = [], []
    for pedido, ferramenta, _argumentos, linhas in asyncio.run(chamar(url)):
        for mostrar in range(0, len(linhas) + 1):
            quadros.append(quadro(url, pedido, ferramenta, linhas, mostrar))
            duracoes.append(1400 if mostrar == 0 else (3200 if mostrar == len(linhas) else 450))
    saida.parent.mkdir(parents=True, exist_ok=True)
    quadros[0].save(saida, save_all=True, append_images=quadros[1:], duration=duracoes, loop=0, optimize=True)
    return saida


if __name__ == "__main__":
    opcoes = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    opcoes.add_argument("--url", default="https://sovereign-agent.duckdns.org/mcp")
    opcoes.add_argument("--saida", default=str(Path(__file__).resolve().parent / "dist" / "demo.gif"))
    args = opcoes.parse_args()
    print(f"GIF pronto: {gerar(args.url, Path(args.saida))}")
