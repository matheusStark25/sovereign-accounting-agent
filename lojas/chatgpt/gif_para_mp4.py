"""Junta as cenas gravadas em GIF num vídeo MP4 para a revisão da OpenAI.

As cenas saem do gravador de GIF da extensão do Claude no Chrome, uma por arquivo, com os nomes do roteiro
(``roteiro-do-video.md``): ``cena-1-ferramentas.gif`` a ``cena-6-sem-dados-pessoais.gif``. O script:

- abre e fecha o vídeo com dois cartões desenhados aqui, com o nome do conector e os endereços públicos;
- põe embaixo de cada cena uma faixa com a legenda do roteiro, sem cobrir a tela gravada;
- mantém a ordem e o tempo dos quadros do GIF, com um mínimo para dar tempo de ler e um máximo para cortar as esperas, e
  segura o último quadro de cada cena;
- grava em H.264 (MP4), que o YouTube e os navegadores tocam;
- com ``--quadros``, salva cada quadro em PNG e uma folha de contato, para conferir antes de publicar os números e que
  nenhum quadro mostra nome, e-mail, foto ou histórico de conversa.

Nenhuma tela é inventada: as cenas são as que foram gravadas, e só os cartões e as legendas são desenhados.

Uso, na raiz do repositório (o Pillow já vem com o projeto; o imageio-ffmpeg é grátis e traz o próprio ffmpeg):
    pip install imageio-ffmpeg
    python lojas/chatgpt/gif_para_mp4.py --pasta "%USERPROFILE%\\Downloads" --quadros lojas/chatgpt/dist/quadros
"""

from __future__ import annotations

import argparse
import re
import sys
import textwrap
from pathlib import Path
from typing import Iterable, Iterator, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont, ImageSequence

AQUI = Path(__file__).resolve().parent
SAIDA_PADRAO = AQUI / "dist" / "demo-chatgpt.mp4"
SITE = "https://sovereign-agent.duckdns.org"

# (prefixo do arquivo, legenda): a ordem é a do vídeo, e as legendas são as do roteiro
CENAS: Tuple[Tuple[str, str], ...] = (
    ("cena-1", "13 read-only tools. Every amount comes from the calculation engine, not from the model."),
    ("cena-2", "2026 income tax with the Law 15,270 reduction."),
    ("cena-3", "Termination pay itemized, with the legal basis of each item."),
    ("cena-4", "Payslip: the 2026 exemption brings income tax to zero."),
    ("cena-5", "No official table for the period: the app says so instead of estimating."),
    ("cena-6", "No personal data: the app only calculates from the values you give it."),
)
ABERTURA = (("titulo", "Sovereign Accounting Agent"),
            ("texto", "Brazilian payroll and tax calculations."),
            ("texto", "No sign-in. Read-only tools."),
            ("endereco", f"{SITE}/mcp"))
FECHAMENTO = (("titulo", "Privacy, terms and support"),
              ("endereco", f"{SITE}/en/privacy/"),
              ("endereco", f"{SITE}/en/terms/"),
              ("endereco", f"{SITE}/en/support/"),
              ("endereco", "https://github.com/matheusStark25/sovereign-accounting-agent"))

FPS = 10                       # as cenas são telas paradas: 10 quadros por segundo bastam
MINIMO_MS, MAXIMO_MS, FINAL_MS, CARTAO_MS = 800, 4000, 6000, 6000
FUNDO, TEXTO, SUAVE, VERDE = (17, 25, 23), (233, 238, 233), (168, 181, 175), (111, 191, 159)


class CenaFaltando(Exception):
    """Falta o GIF de alguma cena do roteiro na pasta."""


def achar_cenas(pasta: Path) -> List[Path]:
    """O GIF mais recente de cada cena, na ordem do roteiro.

    Regravar uma cena faz o Chrome salvar ``cena-2-irrf (1).gif``: vale o arquivo mais novo. ``cena-1`` não pega
    ``cena-10``."""
    achados, faltam = [], []
    for prefixo, _legenda in CENAS:
        padrao = re.compile(re.escape(prefixo) + r"(?!\d).*\.gif$", re.IGNORECASE)
        candidatos = [p for p in pasta.glob("*.gif") if p.is_file() and padrao.match(p.name)]
        if candidatos:
            achados.append(max(candidatos, key=lambda p: p.stat().st_mtime))
        else:
            faltam.append(prefixo)
    if faltam:
        raise CenaFaltando(f"Faltam cenas em {pasta}: {', '.join(faltam)}")
    return achados


def tempos(duracoes: Sequence[int], minimo: int = MINIMO_MS, maximo: int = MAXIMO_MS, final: int = FINAL_MS) -> List[int]:
    """Quanto cada quadro fica na tela, em ms: o tempo do GIF entre o mínimo e o máximo; o último fica pelo menos ``final``."""
    saida = [min(max(int(d or 0), minimo), maximo) for d in duracoes]
    if saida:
        saida[-1] = max(saida[-1], final)
    return saida


def quadros_do_video(itens: Iterable[Tuple[Image.Image, int]], fps: int = FPS) -> Iterator[Image.Image]:
    """Repete cada imagem pelo número de quadros do vídeo que cobre a sua duração. A conta é pelo tempo acumulado, então
    o arredondamento não se soma ao longo do vídeo."""
    decorrido_ms, emitidos = 0, 0
    for imagem, duracao_ms in itens:
        decorrido_ms += duracao_ms
        alvo = round(decorrido_ms * fps / 1000)
        for _ in range(alvo - emitidos):
            yield imagem
        emitidos = max(emitidos, alvo)


def _par(n: int) -> int:
    return n + (n % 2)


def fonte(tamanho: int, negrito: bool = False) -> ImageFont.ImageFont:
    nomes = ("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf") if negrito else ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf")
    for nome in nomes:
        try:
            return ImageFont.truetype(nome, tamanho)
        except OSError:
            continue
    return ImageFont.load_default(tamanho)


class Molde:
    """O tamanho do vídeo e o desenho dos cartões e das legendas.

    A largura e a altura da tela são as maiores entre as cenas; uma cena menor fica centralizada. A faixa da legenda fica
    embaixo da tela gravada, alta o bastante para a legenda mais longa, e o vídeo tem largura e altura pares, como o H.264
    pede. Nada é desenhado sobre a tela gravada."""

    def __init__(self, tamanhos: Sequence[Tuple[int, int]]):
        self.largura_tela = max(w for w, _ in tamanhos)
        self.altura_tela = max(h for _, h in tamanhos)
        self.margem = max(16, round(self.largura_tela * 0.03))
        self.letra = fonte(max(14, round(self.largura_tela * 0.02)))
        self.altura_linha = round(self.letra.size * 1.25)
        medidor = ImageDraw.Draw(Image.new("RGB", (1, 1)))
        largura_util = _par(self.largura_tela) - 2 * self.margem
        linhas = max(len(self._quebrar(medidor, legenda, self.letra, largura_util)) for _, legenda in CENAS)
        self.faixa = max(round(self.largura_tela * 0.055), (linhas + 1) * self.altura_linha)
        self.tamanho = (_par(self.largura_tela), _par(self.altura_tela + self.faixa))

    def _quebrar(self, desenho: ImageDraw.ImageDraw, texto: str, letra: ImageFont.ImageFont, largura: int) -> List[str]:
        for colunas in range(max(10, len(texto)), 9, -1):
            linhas = textwrap.wrap(texto, colunas)
            if all(desenho.textlength(linha, font=letra) <= largura for linha in linhas):
                return linhas
        return textwrap.wrap(texto, 10)

    def cena(self, imagem: Image.Image, legenda: str) -> Image.Image:
        tela = Image.new("RGB", self.tamanho, FUNDO)
        tela.paste(imagem.convert("RGB"), ((self.largura_tela - imagem.width) // 2, (self.altura_tela - imagem.height) // 2))
        desenho = ImageDraw.Draw(tela)
        desenho.rectangle([0, self.altura_tela, self.tamanho[0], self.altura_tela + 1], fill=VERDE)
        linhas = self._quebrar(desenho, legenda, self.letra, self.tamanho[0] - 2 * self.margem)
        sobra = self.tamanho[1] - self.altura_tela - self.altura_linha * len(linhas)
        y = self.altura_tela + max(4, sobra // 2)
        for linha in linhas:
            desenho.text((self.tamanho[0] // 2, y), linha, font=self.letra, fill=TEXTO, anchor="ma")
            y += self.altura_linha
        return tela

    def cartao(self, linhas: Sequence[Tuple[str, str]]) -> Image.Image:
        tela = Image.new("RGB", self.tamanho, FUNDO)
        desenho = ImageDraw.Draw(tela)
        base = max(16, round(self.tamanho[0] * 0.022))
        estilos = {"titulo": (fonte(round(base * 2.1), negrito=True), TEXTO),
                   "texto": (fonte(round(base * 1.2)), SUAVE),
                   "endereco": (fonte(round(base * 1.05)), VERDE)}
        blocos = []
        for estilo, texto in linhas:
            letra, cor = estilos[estilo]
            for linha in self._quebrar(desenho, texto, letra, self.tamanho[0] - 2 * self.margem):
                blocos.append((linha, letra, cor, round(letra.size * (1.6 if estilo == "titulo" else 1.45))))
        y = (self.tamanho[1] - sum(b[3] for b in blocos)) // 2
        for linha, letra, cor, altura in blocos:
            desenho.text((self.tamanho[0] // 2, y), linha, font=letra, fill=cor, anchor="ma")
            y += altura
        return tela


def ler_gif(caminho: Path) -> List[Tuple[Image.Image, int]]:
    """Os quadros do GIF, já compostos (cada um é a tela inteira), com a duração de cada um em ms."""
    with Image.open(caminho) as gif:
        return [(quadro.convert("RGB"), int(quadro.info.get("duration") or 0)) for quadro in ImageSequence.Iterator(gif)]


def roteiro(arquivos: Sequence[Path], minimo: int = MINIMO_MS, maximo: int = MAXIMO_MS,
            final: int = FINAL_MS) -> Tuple[Molde, Iterator[Tuple[str, Image.Image, int]]]:
    """O molde do vídeo e, cena por cena, cada imagem pronta com a duração dela. Lê um GIF de cada vez, para não guardar
    todas as cenas na memória."""
    tamanhos = []
    for caminho in arquivos:
        with Image.open(caminho) as gif:
            tamanhos.append(gif.size)
    molde = Molde(tamanhos)

    def imagens() -> Iterator[Tuple[str, Image.Image, int]]:
        yield "abertura", molde.cartao(ABERTURA), CARTAO_MS
        for caminho, (prefixo, legenda) in zip(arquivos, CENAS):
            quadros = ler_gif(caminho)
            for (quadro, _), duracao in zip(quadros, tempos([d for _, d in quadros], minimo, maximo, final)):
                yield prefixo, molde.cena(quadro, legenda), duracao
        yield "fechamento", molde.cartao(FECHAMENTO), CARTAO_MS

    return molde, imagens()


LARGURA_DA_MINIATURA = 352


def miniatura(imagem: Image.Image) -> Image.Image:
    copia = imagem.copy()
    copia.thumbnail((LARGURA_DA_MINIATURA, LARGURA_DA_MINIATURA))
    return copia


def folha_de_contato(miniaturas: Sequence[Tuple[str, Image.Image]], saida: Path, por_linha: int = 5) -> Path:
    """Todas as miniaturas numa imagem só, com o nome de cada quadro, para uma olhada geral antes de publicar."""
    largura = LARGURA_DA_MINIATURA + 8
    altura = max(m.height for _, m in miniaturas) + 30
    folha = Image.new("RGB", (por_linha * largura, -(-len(miniaturas) // por_linha) * altura), FUNDO)
    desenho, letra = ImageDraw.Draw(folha), fonte(15)
    for i, (rotulo, imagem) in enumerate(miniaturas):
        x, y = (i % por_linha) * largura, (i // por_linha) * altura
        folha.paste(imagem, (x + 4, y + 4))
        desenho.text((x + 6, y + altura - 22), rotulo, font=letra, fill=TEXTO)
    folha.save(saida)
    return saida


def gravar(arquivos: Sequence[Path], saida: Path, quadros: Optional[Path] = None, fps: int = FPS,
           minimo: int = MINIMO_MS, maximo: int = MAXIMO_MS, final: int = FINAL_MS) -> Tuple[float, Tuple[int, int]]:
    """Grava o MP4 e devolve (segundos, tamanho). Com ``quadros``, salva ali cada imagem em PNG e a folha de contato."""
    import imageio_ffmpeg  # só a gravação precisa do ffmpeg

    molde, imagens = roteiro(arquivos, minimo, maximo, final)
    saida.parent.mkdir(parents=True, exist_ok=True)
    if quadros is not None:
        quadros.mkdir(parents=True, exist_ok=True)
    miniaturas: List[Tuple[str, Image.Image]] = []
    contagem: dict = {}
    total_ms = [0]

    def anotadas() -> Iterator[Tuple[Image.Image, int]]:
        for rotulo, imagem, duracao in imagens:
            contagem[rotulo] = contagem.get(rotulo, 0) + 1
            if quadros is not None:
                nome = f"{rotulo}-{contagem[rotulo]:02d}"
                imagem.save(quadros / f"{nome}.png")
                miniaturas.append((nome, miniatura(imagem)))
            total_ms[0] += duracao
            yield imagem, duracao

    escritor = imageio_ffmpeg.write_frames(str(saida), molde.tamanho, fps=fps, quality=7, macro_block_size=2,
                                           output_params=["-movflags", "+faststart"])
    escritor.send(None)
    try:
        for quadro in quadros_do_video(anotadas(), fps):
            escritor.send(quadro.tobytes())
    finally:
        escritor.close()
    if miniaturas:
        folha_de_contato(miniaturas, quadros / "folha.png")
    return total_ms[0] / 1000, molde.tamanho


def main(argv: Optional[Sequence[str]] = None) -> int:
    opcoes = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    opcoes.add_argument("--pasta", type=Path, default=Path.home() / "Downloads", help="onde estão os GIFs das cenas")
    opcoes.add_argument("--saida", type=Path, default=SAIDA_PADRAO)
    opcoes.add_argument("--quadros", type=Path, help="pasta para salvar cada quadro em PNG e a folha de contato")
    opcoes.add_argument("--minimo", type=int, default=MINIMO_MS, help="tempo mínimo de cada quadro, em ms")
    opcoes.add_argument("--maximo", type=int, default=MAXIMO_MS, help="tempo máximo de cada quadro, em ms")
    opcoes.add_argument("--final", type=int, default=FINAL_MS, help="tempo do último quadro de cada cena, em ms")
    args = opcoes.parse_args(argv)
    try:
        arquivos = achar_cenas(args.pasta)
    except CenaFaltando as erro:
        print(erro, file=sys.stderr)
        return 2
    segundos, (largura, altura) = gravar(arquivos, args.saida, args.quadros, minimo=args.minimo, maximo=args.maximo,
                                         final=args.final)
    print(f"Vídeo pronto: {args.saida} ({segundos:.0f} s, {largura} x {altura})")
    for caminho in arquivos:
        print(f"  {caminho.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
