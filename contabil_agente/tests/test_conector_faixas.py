"""Faixas de IP do Claude e do ChatGPT: a leitura das fontes oficiais, a conferência de cada lista, a cópia que vai na
imagem, a atualização que fica com a última lista boa e a consulta de um IP."""

import json
import threading

import httpx
import pytest

from contabil_agente.conector import faixas as modulo
from contabil_agente.conector.faixas import (
    FONTES, MAXIMO_DE_FAIXAS, FaixasDasPlataformas, baixar, conferir_faixas, ler_anthropic, ler_openai,
)

PAGINA_DA_ANTHROPIC = """---
title: IP addresses
---

* **[Outbound IP addresses](https://platform.claude.com/docs/en/api/ip-addresses#outbound-ip-addresses):** Anthropic connects
to your systems, such as an MCP server, from these addresses.

## Outbound IP addresses

Anthropic sends requests to your systems from these fixed IP addresses (for example, tool calls to your MCP server).

### IPv4

```text wrap
160.79.104.0/21
153.61.208.0/20
```

### IPv6

```text wrap
2607:6bc0:1::/48
```

## Inbound IP addresses

### IPv4

```text wrap
160.79.104.0/23
153.61.224.0/22
```

## Phased-out IP addresses

```text wrap
34.162.46.92/32
```
"""


def lista_da_openai(*prefixos, criada="2026-12-10T23:20:01.620165"):
    itens = [{"ipv6Prefix": p} if ":" in p else {"ipv4Prefix": p} for p in prefixos]
    return json.dumps({"creationTime": criada, "prefixes": itens})


# ---------------------------------------------------------------------------------------------------- leitura
def test_anthropic_so_a_secao_de_saida():
    redes, criada = ler_anthropic(PAGINA_DA_ANTHROPIC)
    assert sorted(map(str, redes)) == ["153.61.208.0/20", "160.79.104.0/21", "2607:6bc0:1::/48"] and criada is None


def test_anthropic_sem_a_secao_de_saida_falha():
    with pytest.raises(ValueError, match="Outbound"):
        ler_anthropic("## Inbound IP addresses\n\n160.79.104.0/23\n")


def test_openai_le_ipv4_ipv6_e_a_data():
    redes, criada = ler_openai(lista_da_openai("104.208.184.192/28", "2603:1030::/40"))
    assert list(map(str, redes)) == ["104.208.184.192/28", "2603:1030::/40"] and criada.startswith("2026-12-10")


@pytest.mark.parametrize("texto", [
    "[]", json.dumps({"creationTime": "x"}), json.dumps({"prefixes": ["1.2.3.0/24"]}),
    json.dumps({"prefixes": [{"ipv4Prefix": "104.208.184.192/28", "ipv6Prefix": "2603:1030::/40"}]}),
    json.dumps({"prefixes": [{"ipv4Prefix": 5}]}),
])
def test_openai_com_formato_estranho_falha(texto):
    with pytest.raises(ValueError):
        ler_openai(texto)


# ---------------------------------------------------------------------------------------------------- conferência
@pytest.mark.parametrize("faixas, trecho", [
    ([], "vazia"),
    (["10.0.0.0/16"], "fora da internet pública"),
    (["0.0.0.0/0"], "fora da internet pública"),
    (["192.168.0.0/24"], "fora da internet pública"),
    (["8.0.0.0/8"], "larga demais"),
    (["2600::/16"], "larga demais"),
])
def test_lista_estranha_e_recusada_inteira(faixas, trecho):
    import ipaddress

    with pytest.raises(ValueError, match=trecho):
        conferir_faixas([ipaddress.ip_network(f) for f in faixas])


def test_lista_grande_demais_e_recusada():
    import ipaddress

    redes = [ipaddress.ip_network(f"20.{i // 256}.{i % 256}.0/24") for i in range(MAXIMO_DE_FAIXAS + 1)]
    with pytest.raises(ValueError, match="máximo"):
        conferir_faixas(redes)


def test_uma_faixa_ruim_derruba_a_lista_toda():
    import ipaddress

    with pytest.raises(ValueError):
        conferir_faixas([ipaddress.ip_network("104.208.184.192/28"), ipaddress.ip_network("10.1.0.0/16")])


# ---------------------------------------------------------------------------------------------------- a cópia da imagem
def test_a_copia_da_imagem_tem_as_duas_listas_com_fonte_e_data():
    dados = json.loads(modulo.ARQUIVO.read_text(encoding="utf-8"))
    assert set(dados["plataformas"]) == {"claude", "chatgpt"}
    for plataforma, item in dados["plataformas"].items():
        assert item["fonte"] == FONTES[plataforma].url and item["pagina"] == FONTES[plataforma].pagina
        assert item["conferida_em"][:4] >= "2026" and item["faixas"]
    assert {"160.79.104.0/21", "153.61.208.0/20"} == set(dados["plataformas"]["claude"]["faixas"])
    assert len(dados["plataformas"]["chatgpt"]["faixas"]) >= 100
    faixas = FaixasDasPlataformas.da_imagem()  # passa pela mesma conferência das listas baixadas
    assert faixas.confere("claude", "160.79.104.10") is True and faixas.confere("claude", "34.162.46.92") is False


# ---------------------------------------------------------------------------------------------------- consulta
def test_consulta_de_ip():
    f = FaixasDasPlataformas.de_listas({"claude": ["160.79.104.0/21", "2607:6bc0::/48"], "chatgpt": ["104.208.184.192/28"]})
    assert f.confere("claude", "160.79.104.0") is True and f.confere("claude", "160.79.111.255") is True
    assert f.confere("claude", "160.79.112.0") is False
    assert f.confere("claude", "::ffff:160.79.104.9") is True  # IPv4 escrito como IPv6
    assert f.confere("claude", "2607:6bc0::1") is True and f.confere("claude", "2607:6bc1::1") is False
    assert f.confere("chatgpt", "160.79.104.9") is False  # o IP de uma plataforma não vale para a outra
    assert f.confere("chatgpt", "testclient") is False and f.confere("chatgpt", "") is False
    assert f.confere("gemini", "160.79.104.9") is None  # sem lista


# ---------------------------------------------------------------------------------------------------- atualização
class Fontes:
    def __init__(self, respostas):
        self.respostas, self.pedidos = respostas, []

    def __call__(self, url):
        self.pedidos.append(url)
        resposta = self.respostas[url]
        if isinstance(resposta, Exception):
            raise resposta
        return resposta


URL_CLAUDE, URL_CHATGPT = FONTES["claude"].url, FONTES["chatgpt"].url


def test_atualizar_troca_a_lista_boa_e_guarda_a_anterior_quando_falha():
    buscar = Fontes({URL_CLAUDE: PAGINA_DA_ANTHROPIC, URL_CHATGPT: lista_da_openai("104.208.184.192/28")})
    f = FaixasDasPlataformas.de_listas({"claude": ["153.61.208.0/20"], "chatgpt": ["20.0.0.0/16"]}, buscar=buscar)
    assert f.atualizar() == {"claude": True, "chatgpt": True}
    assert f.confere("chatgpt", "104.208.184.200") is True and f.confere("chatgpt", "20.0.0.1") is False
    estado = {e["plataforma"]: e for e in f.estado()}
    assert estado["chatgpt"]["origem"] == "baixada" and estado["chatgpt"]["faixas"] == 1 and estado["chatgpt"]["ultima_falha"] is None
    assert estado["chatgpt"]["criada_em"].startswith("2026-12-10") and estado["claude"]["faixas"] == 3

    buscar.respostas = {URL_CLAUDE: httpx.ConnectError("sem rede"), URL_CHATGPT: lista_da_openai("0.0.0.0/0")}
    assert f.atualizar() == {"claude": False, "chatgpt": False}
    assert f.confere("chatgpt", "104.208.184.200") is True and f.confere("claude", "160.79.104.9") is True  # a última boa
    estado = {e["plataforma"]: e for e in f.estado()}
    assert "ConnectError" in estado["claude"]["ultima_falha"]["motivo"]
    assert "fora da internet pública" in estado["chatgpt"]["ultima_falha"]["motivo"]

    buscar.respostas = {URL_CLAUDE: PAGINA_DA_ANTHROPIC, URL_CHATGPT: lista_da_openai("104.208.184.192/28")}
    f.atualizar()
    assert all(e["ultima_falha"] is None for e in f.estado())  # a falha some quando a lista volta a baixar


def test_a_da_openai_a_cada_6_horas_e_a_da_anthropic_a_cada_24():
    assert (FONTES["chatgpt"].intervalo, FONTES["claude"].intervalo) == (6 * 3600, 24 * 3600)
    assert modulo.REPETIR_APOS_FALHA == 30 * 60


def esperar(condicao, segundos=5.0):
    import time

    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicao():
            return True
        time.sleep(0.005)
    return False


def test_iniciar_baixa_na_hora_e_cada_lista_no_seu_intervalo():
    buscar = Fontes({URL_CLAUDE: PAGINA_DA_ANTHROPIC, URL_CHATGPT: lista_da_openai("104.208.184.192/28")})
    f = FaixasDasPlataformas.de_listas({"claude": ["160.79.104.0/21"]}, buscar=buscar)
    f.iniciar(intervalos={"claude": 3600, "chatgpt": 0.01})
    assert esperar(lambda: buscar.pedidos.count(URL_CHATGPT) >= 3)
    f.parar()
    assert buscar.pedidos.count(URL_CLAUDE) == 1  # a da Anthropic só na partida; a da OpenAI de novo a cada intervalo
    assert f._linha is not None and not f._linha.is_alive()  # a linha desta instância parou (a de outro objeto não conta)


def test_lista_que_falha_e_buscada_de_novo_antes_do_intervalo():
    buscar = Fontes({URL_CLAUDE: httpx.ConnectError("sem rede"), URL_CHATGPT: lista_da_openai("104.208.184.192/28")})
    f = FaixasDasPlataformas.de_listas({"claude": ["160.79.104.0/21"]}, buscar=buscar)
    f.iniciar(intervalos={"claude": 3600, "chatgpt": 3600}, apos_falha=0.01)
    assert esperar(lambda: buscar.pedidos.count(URL_CLAUDE) >= 3)
    f.parar()
    assert buscar.pedidos.count(URL_CHATGPT) == 1 and f.confere("claude", "160.79.104.9") is True  # fica a última boa


# ---------------------------------------------------------------------------------------------------- download
def test_baixar_aceita_so_https_de_dominio_oficial_e_tamanho_limitado(monkeypatch):
    def responder(pedido):
        if pedido.url.path == "/desvio":
            return httpx.Response(302, headers={"location": "https://exemplo.invalid/lista.json"})
        if pedido.url.path == "/grande":
            return httpx.Response(200, content=b"x" * (modulo.TAMANHO_MAXIMO + 1))
        if pedido.url.host == "exemplo.invalid":
            return httpx.Response(200, text="[]")
        assert pedido.headers["user-agent"] == modulo.AGENTE
        return httpx.Response(200, text="ok")

    transporte = httpx.MockTransport(responder)
    assert baixar("https://openai.com/chatgpt-connectors.json", transporte=transporte) == "ok"
    with pytest.raises(ValueError, match="endereço inesperado"):
        baixar("https://openai.com/desvio", transporte=transporte)
    with pytest.raises(ValueError, match="tamanho máximo"):
        baixar("https://platform.claude.com/grande", transporte=transporte)
    with pytest.raises(ValueError, match="endereço inesperado"):
        baixar("http://openai.com/chatgpt-connectors.json", transporte=transporte)
    with pytest.raises(ValueError, match="endereço inesperado"):
        baixar("https://openai.com.exemplo.invalid/x", transporte=transporte)


def test_gravar_regrava_a_copia_so_com_as_duas_listas_boas(tmp_path):
    arquivo = tmp_path / "faixas.json"
    gravado = modulo.gravar(arquivo, buscar=Fontes({URL_CLAUDE: PAGINA_DA_ANTHROPIC, URL_CHATGPT: lista_da_openai("104.208.184.192/28")}))
    assert json.loads(arquivo.read_text(encoding="utf-8")) == gravado
    assert FaixasDasPlataformas.da_imagem(arquivo).confere("chatgpt", "104.208.184.200") is True
    with pytest.raises(ValueError):
        modulo.gravar(arquivo, buscar=Fontes({URL_CLAUDE: PAGINA_DA_ANTHROPIC, URL_CHATGPT: lista_da_openai("10.0.0.0/16")}))
    assert json.loads(arquivo.read_text(encoding="utf-8")) == gravado  # a falha não estraga o arquivo
