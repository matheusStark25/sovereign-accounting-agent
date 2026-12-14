"""As faixas de IP de onde o Claude e o ChatGPT chamam servidores MCP, publicadas pela Anthropic e pela OpenAI.

Um cliente só conta como plataforma (limite maior por IP e, no ChatGPT, o código anônimo de pessoa) se disser que é uma
e chamar de dentro das faixas que a empresa publica. O nome do cliente, os campos ``openai/*`` e o User-Agent qualquer um
escreve; o IP de origem, não: o Caddy ignora o X-Forwarded-For que vem de fora e repassa o IP da conexão.

Fontes (conferidas em 11/12/2026):
- Anthropic: https://platform.claude.com/docs/en/api/ip-addresses, seção "Outbound IP addresses" (o servidor lê a versão
  em Markdown da mesma página). As faixas desativadas, listadas mais abaixo na página, ficam de fora;
- OpenAI: https://openai.com/chatgpt-connectors.json, a lista que https://developers.openai.com/api/docs/guides/ip-addresses
  indica para "Plugins, connectors, GPT Actions".

A lista vai na imagem (``faixas_das_plataformas.json``, com a fonte e a data). Com o servidor no ar, ``iniciar`` baixa as
listas na hora e depois a da OpenAI a cada 6 horas (ela avisa que muda com frequência) e a da Anthropic a cada 24 horas.
Uma lista que não baixa, não se lê ou parece errada é descartada, fica a última boa e a busca se repete em 30 minutos.
Parece errada a lista vazia, grande demais, com faixa fora da internet pública ou com faixa larga demais.
``python -m contabil_agente.conector.faixas`` baixa as duas e regrava o arquivo (para atualizar a cópia da imagem).

As duas empresas avisam que o IP prova só que o pedido passou pela infraestrutura delas, não quem é a pessoa. Por isso o
IP só decide o limite e se o código de pessoa do ChatGPT vale. Ele nunca é gravado.
"""

from __future__ import annotations

import bisect
import ipaddress
import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

logger = logging.getLogger(__name__)

Rede = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]
Endereco = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]

ARQUIVO = Path(__file__).with_name("faixas_das_plataformas.json")
HORA = 60 * 60
REPETIR_APOS_FALHA = 30 * 60  # lista que falhou: nova tentativa em meia hora, sem esperar o intervalo normal
TAMANHO_MAXIMO = 1_000_000  # bytes de cada lista baixada (a da OpenAI tem uns 15 KB)
MAXIMO_DE_FAIXAS = 5_000
MENOR_PREFIXO = {4: 12, 6: 32}  # a faixa mais larga aceita: /12 no IPv4 e /32 no IPv6
DOMINIOS_OFICIAIS = ("openai.com", "claude.com", "anthropic.com")  # a lista só vale se vier (mesmo depois de redirecionar) daqui
AGENTE = "sovereign-accounting-agent (atualiza as faixas de IP do conector MCP)"

# Nenhuma faixa pode encostar nestes blocos: redes privadas (como a do Docker, por onde o Caddy fala com a API), a própria
# máquina, link-local, CGNAT, multicast e reservados. O ``is_global`` do Python sozinho não basta: para ele, 0.0.0.0/0 é global.
_NUNCA = tuple(ipaddress.ip_network(b) for b in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24",
    "192.168.0.0/16", "198.18.0.0/15", "224.0.0.0/3", "::/8", "fc00::/7", "fe80::/10", "ff00::/8"))
_IPV4 = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3}/\d{1,2})(?![\d.])")
_IPV6 = re.compile(r"(?<![0-9A-Fa-f:])((?:[0-9A-Fa-f]{1,4})?(?::[0-9A-Fa-f]{0,4}){2,7}/\d{1,3})(?!\d)")
_SAIDA_DA_ANTHROPIC = re.compile(r"^##[ \t]*Outbound IP addresses[ \t]*$(.*?)(?=^##[ \t]|\Z)", re.M | re.S | re.I)


def _agora() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _motivo(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {str(exc)[:160]}".rstrip(": ")


# ---------------------------------------------------------------------------------------------------- leitura das fontes
def ler_anthropic(texto: str) -> Tuple[List[Rede], Optional[str]]:
    """As faixas da seção "Outbound IP addresses" da página da Anthropic (em Markdown). Só essa seção: as de entrada
    (o tráfego que vai para a API) e as desativadas ficam de fora."""
    secao = _SAIDA_DA_ANTHROPIC.search(texto)
    if not secao:
        raise ValueError("a seção 'Outbound IP addresses' não está na página")
    trecho = secao.group(1)
    return [ipaddress.ip_network(c, strict=False) for c in _IPV4.findall(trecho) + _IPV6.findall(trecho)], None


def ler_openai(texto: str) -> Tuple[List[Rede], Optional[str]]:
    """O ``chatgpt-connectors.json``: ``{"creationTime": ..., "prefixes": [{"ipv4Prefix": ...} ou {"ipv6Prefix": ...}]}``."""
    dados = json.loads(texto)
    if not isinstance(dados, dict) or not isinstance(dados.get("prefixes"), list):
        raise ValueError("formato inesperado: falta a lista 'prefixes'")
    redes: List[Rede] = []
    for item in dados["prefixes"]:
        valores = [item[k] for k in ("ipv4Prefix", "ipv6Prefix") if k in item] if isinstance(item, dict) else []
        if len(valores) != 1 or not isinstance(valores[0], str):
            raise ValueError("formato inesperado: cada item precisa de um 'ipv4Prefix' ou um 'ipv6Prefix'")
        redes.append(ipaddress.ip_network(valores[0], strict=False))
    criada = dados.get("creationTime")
    return redes, str(criada)[:40] if criada else None


def conferir_faixas(redes: Sequence[Rede]) -> Tuple[Rede, ...]:
    """A lista só passa inteira: qualquer faixa estranha descarta tudo (e fica a última lista boa)."""
    if not redes:
        raise ValueError("a lista veio vazia")
    if len(redes) > MAXIMO_DE_FAIXAS:
        raise ValueError(f"a lista tem {len(redes)} faixas, mais que o máximo de {MAXIMO_DE_FAIXAS}")
    for rede in redes:
        if not rede.is_global or any(rede.version == b.version and rede.overlaps(b) for b in _NUNCA):
            raise ValueError(f"faixa fora da internet pública: {rede}")
        if rede.prefixlen < MENOR_PREFIXO[rede.version]:
            raise ValueError(f"faixa larga demais: {rede}")
    return tuple(sorted(set(redes), key=lambda r: (r.version, int(r.network_address), r.prefixlen)))


@dataclass(frozen=True)
class Fonte:
    plataforma: str
    empresa: str
    url: str  # o que o servidor baixa
    pagina: str  # a página oficial que aponta a lista
    ler: Callable[[str], Tuple[List[Rede], Optional[str]]]
    intervalo: float  # de quanto em quanto tempo baixar de novo, em segundos


FONTES: Dict[str, Fonte] = {
    "claude": Fonte("claude", "Anthropic", "https://platform.claude.com/docs/en/api/ip-addresses.md",
                    "https://platform.claude.com/docs/en/api/ip-addresses", ler_anthropic, 24 * HORA),
    "chatgpt": Fonte("chatgpt", "OpenAI", "https://openai.com/chatgpt-connectors.json",
                     "https://developers.openai.com/api/docs/guides/ip-addresses", ler_openai, 6 * HORA),
}


def _dominio_oficial(host: str) -> bool:
    host = (host or "").lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in DOMINIOS_OFICIAIS)


def baixar(url: str, tempo: float = 15.0, transporte: Any = None) -> str:
    """Baixa a lista por HTTPS, com tempo e tamanho máximos, e confere que ela veio de um domínio oficial (``transporte``
    só existe para os testes)."""
    import httpx

    corpo = bytearray()
    with httpx.Client(timeout=tempo, follow_redirects=True, max_redirects=3, headers={"User-Agent": AGENTE},
                      transport=transporte) as cliente:
        with cliente.stream("GET", url) as resposta:
            if resposta.url.scheme != "https" or not _dominio_oficial(resposta.url.host):
                raise ValueError(f"a lista veio de um endereço inesperado: {resposta.url.host}")
            resposta.raise_for_status()
            for pedaco in resposta.iter_bytes():
                corpo += pedaco
                if len(corpo) > TAMANHO_MAXIMO:
                    raise ValueError("a lista passou do tamanho máximo")
    return corpo.decode("utf-8")


# ---------------------------------------------------------------------------------------------------- consulta
class _Indice:
    """As faixas como intervalos de inteiros, juntos e em ordem: a consulta é uma busca binária."""

    def __init__(self, redes: Iterable[Rede]):
        self._por_versao: Dict[int, Tuple[List[int], List[int]]] = {}
        for versao in (4, 6):
            juntos: List[List[int]] = []
            for inicio, fim in sorted((int(r.network_address), int(r.broadcast_address)) for r in redes if r.version == versao):
                if juntos and inicio <= juntos[-1][1] + 1:
                    juntos[-1][1] = max(juntos[-1][1], fim)
                else:
                    juntos.append([inicio, fim])
            self._por_versao[versao] = ([a for a, _ in juntos], [b for _, b in juntos])

    def contem(self, endereco: Endereco) -> bool:
        inicios, fins = self._por_versao[endereco.version]
        posicao = bisect.bisect_right(inicios, int(endereco)) - 1
        return posicao >= 0 and int(endereco) <= fins[posicao]


def _endereco(texto: str) -> Optional[Endereco]:
    try:
        endereco = ipaddress.ip_address((texto or "").strip())
    except ValueError:
        return None
    if isinstance(endereco, ipaddress.IPv6Address) and endereco.ipv4_mapped:  # ::ffff:1.2.3.4 é o IPv4 1.2.3.4
        return endereco.ipv4_mapped
    return endereco


@dataclass(frozen=True)
class Lista:
    faixas: Tuple[Rede, ...]
    conferida_em: str  # quando foi baixada e conferida (UTC)
    origem: str  # "imagem" (a cópia que vai no contêiner) ou "baixada" (da fonte oficial, com o servidor no ar)
    criada_em: Optional[str] = None  # a data que a própria lista traz (só a da OpenAI traz)


class FaixasDasPlataformas:
    def __init__(self, listas: Mapping[str, Lista], fontes: Mapping[str, Fonte] = FONTES,
                 buscar: Callable[[str], str] = baixar, agora: Callable[[], str] = _agora):
        self._fontes = dict(fontes)
        self._listas: Dict[str, Lista] = dict(listas)
        self._indices: Dict[str, _Indice] = {p: _Indice(lista.faixas) for p, lista in self._listas.items()}
        self._falhas: Dict[str, Tuple[str, str]] = {}
        self._buscar, self._agora = buscar, agora
        self._trava = threading.Lock()
        self._parar = threading.Event()
        self._linha: Optional[threading.Thread] = None

    @classmethod
    def da_imagem(cls, arquivo: Path = ARQUIVO, **opcoes: Any) -> "FaixasDasPlataformas":
        """A cópia que vai na imagem. Ela passa pela mesma conferência das listas baixadas."""
        dados = json.loads(Path(arquivo).read_text(encoding="utf-8"))
        listas = {}
        for plataforma, item in dados["plataformas"].items():
            redes = conferir_faixas([ipaddress.ip_network(f, strict=True) for f in item["faixas"]])
            listas[plataforma] = Lista(redes, str(item["conferida_em"]), "imagem", item.get("criada_em"))
        return cls(listas, **opcoes)

    @classmethod
    def de_listas(cls, faixas: Mapping[str, Iterable[str]], **opcoes: Any) -> "FaixasDasPlataformas":
        listas = {p: Lista(conferir_faixas([ipaddress.ip_network(f) for f in fs]), _agora(), "informada") for p, fs in faixas.items()}
        return cls(listas, **opcoes)

    def confere(self, plataforma: str, ip: str) -> Optional[bool]:
        """``True``: o IP está nas faixas da plataforma; ``False``: não está; ``None``: a plataforma não tem lista."""
        indice = self._indices.get(plataforma)
        if indice is None:
            return None
        endereco = _endereco(ip)
        return endereco is not None and indice.contem(endereco)

    def atualizar(self, plataformas: Optional[Iterable[str]] = None) -> Dict[str, bool]:
        """Baixa cada lista (ou só as de ``plataformas``). A que vem boa substitui a anterior; a que falha deixa a anterior
        e fica anotada."""
        resultado: Dict[str, bool] = {}
        escolhidas = set(self._fontes) if plataformas is None else set(plataformas)
        for plataforma, fonte in self._fontes.items():
            if plataforma not in escolhidas:
                continue
            try:
                redes, criada = fonte.ler(self._buscar(fonte.url))
                lista = Lista(conferir_faixas(redes), self._agora(), "baixada", criada)
            except Exception as exc:  # noqa: BLE001 - qualquer falha deixa a lista anterior
                with self._trava:
                    self._falhas[plataforma] = (self._agora(), _motivo(exc))
                logger.warning("Faixas de IP: a lista de %s não foi atualizada (%s); continua a anterior", fonte.empresa, _motivo(exc))
                resultado[plataforma] = False
                continue
            with self._trava:
                self._listas[plataforma] = lista
                self._indices[plataforma] = _Indice(lista.faixas)
                self._falhas.pop(plataforma, None)
            resultado[plataforma] = True
        return resultado

    def iniciar(self, intervalos: Optional[Mapping[str, float]] = None, apos_falha: float = REPETIR_APOS_FALHA) -> None:
        """Atualiza agora e depois cada lista no intervalo da sua fonte (ou o de ``intervalos``), numa thread própria, até
        ``parar``. A lista que falha é buscada de novo em ``apos_falha`` segundos, se isso vier antes."""
        if self._linha is not None and self._linha.is_alive():
            return
        self._parar.clear()
        intervalo = {p: float((intervalos or {}).get(p, fonte.intervalo)) for p, fonte in self._fontes.items()}

        def rodar() -> None:
            proxima = {p: 0.0 for p in self._fontes}  # relógio monotônico: quando cada lista vence
            while not self._parar.is_set():
                vencidas = [p for p, quando in proxima.items() if quando <= time.monotonic()]
                if vencidas:
                    deu_certo = self.atualizar(vencidas)
                    agora = time.monotonic()
                    for p in vencidas:
                        proxima[p] = agora + (intervalo[p] if deu_certo.get(p) else min(intervalo[p], apos_falha))
                self._parar.wait(max(0.0, min(proxima.values()) - time.monotonic()))

        self._linha = threading.Thread(target=rodar, name="faixas-de-ip", daemon=True)
        self._linha.start()

    def parar(self, espera: float = 5.0) -> None:
        self._parar.set()
        if self._linha is not None:
            self._linha.join(espera)

    @property
    def ativa(self) -> bool:
        """Se a thread que atualiza as listas está rodando."""
        return self._linha is not None and self._linha.is_alive()

    def estado(self) -> List[Dict[str, Any]]:
        """Para o painel: de onde vem cada lista, de quando é e se a última atualização falhou."""
        with self._trava:
            saida = []
            for plataforma, fonte in self._fontes.items():
                lista, falha = self._listas.get(plataforma), self._falhas.get(plataforma)
                saida.append({
                    "plataforma": plataforma, "empresa": fonte.empresa, "pagina": fonte.pagina, "fonte": fonte.url,
                    "tem_lista": lista is not None, "faixas": len(lista.faixas) if lista else 0,
                    "conferida_em": lista.conferida_em if lista else None, "origem": lista.origem if lista else None,
                    "criada_em": lista.criada_em if lista else None,
                    "ultima_falha": {"quando": falha[0], "motivo": falha[1]} if falha else None,
                })
            return saida


def gravar(arquivo: Path = ARQUIVO, buscar: Callable[[str], str] = baixar) -> Dict[str, Any]:
    """Baixa as listas oficiais e regrava a cópia da imagem. Se uma falhar, nada é gravado."""
    dados: Dict[str, Any] = {
        "observacao": "Faixas de IP de onde o Claude e o ChatGPT chamam servidores MCP, copiadas das fontes oficiais. "
                      "O servidor atualiza a cada 24 horas; este arquivo é o ponto de partida. "
                      "Para regravar: python -m contabil_agente.conector.faixas",
        "plataformas": {},
    }
    for plataforma, fonte in FONTES.items():
        redes, criada = fonte.ler(buscar(fonte.url))
        dados["plataformas"][plataforma] = {
            "empresa": fonte.empresa, "pagina": fonte.pagina, "fonte": fonte.url, "conferida_em": _agora(),
            "criada_em": criada, "faixas": [str(r) for r in conferir_faixas(redes)],
        }
    Path(arquivo).write_text(json.dumps(dados, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return dados


if __name__ == "__main__":
    gravado = gravar()
    for nome, item in gravado["plataformas"].items():
        print(f"{nome}: {len(item['faixas'])} faixas de {item['fonte']}")
