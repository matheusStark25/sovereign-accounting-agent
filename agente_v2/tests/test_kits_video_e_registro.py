"""O vídeo da revisão da OpenAI e a publicação no registro oficial do MCP.

- ``lojas/chatgpt/gif_para_mp4.py`` junta as cenas gravadas em GIF num MP4: acha a cena certa, respeita o tempo dos quadros
  sem erro que se acumula, faz um vídeo de tamanho par e não cobre a tela gravada com a legenda.
- ``.github/workflows/publicar-registro-mcp.yml`` só roda à mão, entra pelo OIDC do GitHub e confere a assinatura do
  ``mcp-publisher`` antes de rodar.
"""

import os
import re
import sys
import time
from pathlib import Path

import pytest
import yaml
from PIL import Image, ImageDraw

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "lojas" / "chatgpt"))
import gif_para_mp4 as video  # noqa: E402

WORKFLOW = RAIZ / ".github" / "workflows" / "publicar-registro-mcp.yml"
NOMES = ["cena-1-ferramentas", "cena-2-irrf", "cena-3-rescisao", "cena-4-holerite", "cena-5-recusa-2019",
         "cena-6-sem-dados-pessoais"]


def gif(caminho: Path, tamanho=(161, 101), duracoes=(300, 1234, 2000), cor=(250, 250, 250)) -> Path:
    quadros = []
    for i, _ in enumerate(duracoes):
        img = Image.new("RGB", tamanho, cor)
        ImageDraw.Draw(img).rectangle([4, 4, 20 + 10 * i, 20], fill=(20, 20, 20))
        quadros.append(img)
    quadros[0].save(caminho, save_all=True, append_images=quadros[1:], duration=list(duracoes), loop=0)
    return caminho


def todas_as_cenas(pasta: Path, **opcoes) -> list:
    return [gif(pasta / f"{nome}.gif", **opcoes) for nome in NOMES]


# ------------------------------------------------------------------------------------------------------------- vídeo
def test_acha_cada_cena_na_ordem_do_roteiro_com_o_arquivo_mais_novo(tmp_path):
    todas_as_cenas(tmp_path)
    regravada = gif(tmp_path / "cena-2-irrf (1).gif")
    os.utime(regravada, (time.time() + 60, time.time() + 60))
    gif(tmp_path / "cena-10-outra.gif")  # cena-1 não pode pegar cena-10
    achadas = video.achar_cenas(tmp_path)
    assert [p.name for p in achadas] == ["cena-1-ferramentas.gif", "cena-2-irrf (1).gif", "cena-3-rescisao.gif",
                                         "cena-4-holerite.gif", "cena-5-recusa-2019.gif", "cena-6-sem-dados-pessoais.gif"]
    assert len(video.CENAS) == len(NOMES)


def test_cena_faltando_diz_quais_e_o_script_sai_com_erro(tmp_path, capsys):
    gif(tmp_path / "cena-1-ferramentas.gif")
    gif(tmp_path / "cena-3-rescisao.gif")
    with pytest.raises(video.CenaFaltando, match="cena-2, cena-4, cena-5, cena-6"):
        video.achar_cenas(tmp_path)
    assert video.main(["--pasta", str(tmp_path), "--saida", str(tmp_path / "x.mp4")]) == 2
    assert "cena-2" in capsys.readouterr().err and not (tmp_path / "x.mp4").exists()


def test_tempo_de_cada_quadro_fica_entre_o_minimo_e_o_maximo_e_o_ultimo_e_segurado():
    assert video.tempos([0, 300, 1234, 9000, 2000]) == [800, 800, 1234, 4000, 6000]
    assert video.tempos([7000], final=6000) == [6000] and video.tempos([]) == []
    assert video.tempos([100, 100], minimo=500, maximo=900, final=700) == [500, 700]


def test_quadros_do_video_sem_erro_de_arredondamento_acumulado():
    imagem = Image.new("RGB", (2, 2))
    quadros = list(video.quadros_do_video([(imagem, 1234)] * 10, fps=10))
    assert len(quadros) == 123  # 12,34 s; arredondar quadro a quadro daria 120
    assert len(list(video.quadros_do_video([(imagem, 6000), (imagem, 800)], fps=10))) == 68


def test_video_tem_tamanho_par_e_a_legenda_fica_embaixo_sem_cobrir_a_tela(tmp_path):
    molde = video.Molde([(161, 101), (150, 99)])
    largura, altura = molde.tamanho
    assert largura % 2 == 0 and altura % 2 == 0 and largura >= 161 and altura >= 101 + molde.faixa
    tela = Image.new("RGB", (161, 101), (250, 250, 250))
    quadro = molde.cena(tela, video.CENAS[1][1])
    assert quadro.size == molde.tamanho
    assert quadro.crop((0, 0, 161, 101)).getcolors() == [(161 * 101, (250, 250, 250))]  # a tela gravada, intacta
    faixa = quadro.crop((0, molde.altura_tela + 3, largura, altura))
    assert video.TEXTO in [cor for _, cor in faixa.getcolors(maxcolors=100_000)]
    for _, legenda in video.CENAS:  # a legenda mais longa cabe na faixa e não sobe para a tela
        com_legenda = molde.cena(tela, legenda)
        assert com_legenda.crop((0, 0, 161, 101)).getcolors() == [(161 * 101, (250, 250, 250))]
    menor = molde.cena(Image.new("RGB", (150, 99), (250, 250, 250)), "x")
    assert menor.size == molde.tamanho  # cena menor fica centralizada no mesmo vídeo
    for cartao in (video.ABERTURA, video.FECHAMENTO):
        assert molde.cartao(cartao).size == molde.tamanho


def test_cartoes_tem_os_enderecos_publicos():
    textos = " ".join(texto for _, texto in video.ABERTURA + video.FECHAMENTO)
    for endereco in ("https://sovereign-agent.duckdns.org/mcp", "/en/privacy/", "/en/terms/", "/en/support/",
                     "github.com/matheusStark25/sovereign-accounting-agent"):
        assert endereco in textos


def test_video_completo_com_ffmpeg(tmp_path):
    imageio_ffmpeg = pytest.importorskip("imageio_ffmpeg")
    cenas = tmp_path / "cenas"
    cenas.mkdir()
    todas_as_cenas(cenas)
    saida, quadros = tmp_path / "demo.mp4", tmp_path / "quadros"
    assert video.main(["--pasta", str(cenas), "--saida", str(saida), "--quadros", str(quadros)]) == 0
    esperado_ms = 2 * video.CARTAO_MS + 6 * (800 + 1234 + 6000)
    contados, segundos = imageio_ffmpeg.count_frames_and_secs(str(saida))
    assert contados == round(esperado_ms * video.FPS / 1000) and abs(segundos - esperado_ms / 1000) < 0.2
    assert saida.read_bytes()[4:8] == b"ftyp"
    assert (quadros / "folha.png").exists() and len(list(quadros.glob("cena-*.png"))) == 18


# ---------------------------------------------------------------------------------------------------------- registro
def test_workflow_do_registro_so_roda_a_mao_entra_pelo_oidc_e_confere_o_binario():
    texto = WORKFLOW.read_text(encoding="utf-8")
    dados = yaml.safe_load(texto)
    assert dados[True] == {"workflow_dispatch": None}  # o YAML lê "on" como True; nenhum push publica sozinho
    assert dados["permissions"] == {"contents": "read", "id-token": "write"}
    trabalho = dados["jobs"]["publicar"]
    assert re.fullmatch(r"v\d+\.\d+\.\d+", trabalho["env"]["MCP_PUBLISHER_VERSION"])
    assert "releases/latest" not in texto and "secrets." not in texto
    assert re.search(r"sigstore/cosign-installer@[0-9a-f]{40}\b", texto)
    assert "cosign verify-blob" in texto and "refs/tags/${MCP_PUBLISHER_VERSION}" in texto
    assert "--certificate-oidc-issuer \"https://token.actions.githubusercontent.com\"" in texto
    passos = trabalho["steps"]
    login = next(p for p in passos if "login github-oidc" in p.get("run", ""))
    publicar = next(p for p in passos if p.get("run", "").strip().endswith(" publish"))
    assert login["run"].strip() == "./mcp-publisher login github-oidc"
    assert publicar["working-directory"] == "lojas/registros"
    assert (RAIZ / publicar["working-directory"] / "server.json").exists()
    assert passos.index(login) < passos.index(publicar)
