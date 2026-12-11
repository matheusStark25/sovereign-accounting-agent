#!/usr/bin/env python3
"""Agente de implantação do servidor da demonstração. Roda no próprio servidor a cada 5 minutos (systemd), só com a
biblioteca padrão do Python do Ubuntu 24.04: nada para instalar além do Docker e do cosign, que o cloud-init já instala.

A cada rodada:
1. Firewall: confere a regra que impede os contêineres de alcançar o serviço de metadados e o salto do FORWARD para a
   cadeia DOCKER-USER. O netfilter-persistent, quando é reaplicado (numa atualização do pacote, por exemplo), apaga as
   regras do Docker: aí o agente reinicia o Docker (o live-restore segura os contêineres) e avisa.
2. Imagem: pergunta ao GitHub Container Registry o digest da tag main e confere a assinatura dele com o cosign. Só vale o
   certificado do workflow do CI na main, emitido pelo GitHub Actions; sem isso, nada muda no servidor.
3. Segredos: lê do Vault pela identidade da instância (oci-cli num contêiner na rede do próprio servidor, nunca de dentro
   da pilha) e grava um arquivo em /run, que fica na memória, com permissão 0400. Na primeira subida, gera os segredos
   aleatórios da aplicação com os geradores dela e os grava no Vault.
4. Implantação: puxa a imagem pelo digest conferido, tira dela o pacote de execução (compose e Caddyfile, que vêm
   assinados junto com o código) e sobe a pilha.
5. Teste de fumaça pelo endereço público: saúde, login, um cálculo com o valor exato e uma busca com a citação. De dentro
   da pilha, o DNS precisa resolver e os metadados não podem responder. Se falhar, volta sozinho para a versão anterior.
Os avisos vão para o tópico do Notifications (e-mail). O mesmo aviso não se repete em menos de 4 horas, e quando o
problema some sai um aviso de resolvido.

Com o argumento "alertas" (outro temporizador, a cada minuto), o agente repassa ao mesmo tópico os alertas do
Alertmanager da pilha. O repasse fica no servidor porque a pilha não alcança o serviço de metadados (e, sem ele, a
identidade da instância), e pergunta ao Alertmanager em vez de receber um webhook: nada novo escuta porta no servidor.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Mapping, Optional, Sequence

CONFIGURACAO = Path("/etc/sovereign/implantacao.env")
ESTADO = Path("/var/lib/sovereign/implantacao/estado.json")
VERSOES = Path("/var/lib/sovereign/implantacao/versoes")
SEGREDOS = Path("/run/sovereign/segredos.env")
TRAVA = Path("/run/sovereign/agente.lock")
ALERTAS = Path("/var/lib/sovereign/implantacao/alertas.json")  # o repasse tem o próprio estado (roda em outro processo)
TRAVA_DOS_ALERTAS = Path("/run/sovereign/alertas.lock")
ALERTMANAGER = "http://127.0.0.1:9093"  # publicado só em 127.0.0.1 do servidor (implantacao/compose.yml)
# O Notifications grátis manda 1.000 e-mails por mês: o repasse nunca passa de 30 por dia, nem com um alerta oscilando.
EMAILS_DO_REPASSE_POR_DIA = 30
FIREWALL = "/usr/local/sbin/sovereign-firewall-conteineres"
PROJETO = "sovereign"

DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
# Segredos que uma pessoa digita no Vault: só o que ninguém além dela pode escolher ou receber. A senha do administrador
# precisa existir antes da primeira subida: o administrador só nasce se ainda não houver nenhum usuário. A chave da Groq é
# opcional (sem ela, o sistema roda só com cálculo e regras).
DIGITADOS_OBRIGATORIOS = {"admin-senha": "ADMIN_PASSWORD"}
DIGITADOS_OPCIONAIS = {"groq-api-key": "GROQ_API_KEY"}
# O resto o próprio servidor gera, uma vez só, e grava no Vault. A senha do Grafana está aqui: o Grafana só abre pelo túnel
# do Bastion, e quem precisar dela lê no Vault. Um campo novo nesta lista é gerado também num servidor que já está no ar,
# sem mexer nos que já existem.
GERADOS = "app-segredos-gerados"
CAMPOS_GERADOS = ("JWT_SECRET", "AUDIT_HMAC_KEY", "REDIS_PASSWORD", "GOVERNANCA_DSA_KEY", "FUMACA_SENHA",
                  "GRAFANA_ADMIN_PASSWORD")
PENDENTE = "PENDENTE"
INTERVALO_DOS_AVISOS = 4 * 3600
VERSOES_GUARDADAS = 3

# Teste de fumaça: o INSS de R$ 3.000 em 09/2026 pelo motor da aplicação (tabela progressiva de 2026) e a busca que o CI
# também confere dentro da imagem.
CALCULO = {"salario": 3000, "competencia": "2026-09"}
INSS_ESPERADO = 248.6
PERGUNTA = "quantos dias de férias o empregado tem depois de um ano de trabalho?"
CITACAO_ESPERADA = "CLT, art. 130"


class ErroDoAgente(RuntimeError):
    """Algo que impede a rodada de seguir (e vira aviso)."""


@dataclass(frozen=True)
class Resultado:
    codigo: int
    saida: str = ""
    erro: str = ""

    @property
    def ok(self) -> bool:
        return self.codigo == 0


class Executor:
    """Roda comandos. Nos testes, um executor falso responde no lugar do sistema."""

    def rodar(self, args: Sequence[str], entrada: Optional[str] = None, env: Optional[Mapping[str, str]] = None,
              tempo: int = 600) -> Resultado:
        ambiente = dict(os.environ)
        ambiente.update(env or {})
        try:
            p = subprocess.run(list(args), input=entrada, capture_output=True, text=True, env=ambiente, timeout=tempo)
        except subprocess.TimeoutExpired:
            return Resultado(124, "", f"passou de {tempo} s: {args[0]}")
        except OSError as exc:
            return Resultado(127, "", f"{args[0]}: {exc}")
        return Resultado(p.returncode, p.stdout, p.stderr)


@dataclass(frozen=True)
class Configuracao:
    dominio: str
    imagem: str
    identidade_do_ci: str
    emissor_do_ci: str
    regiao: str
    cofre: str
    oci_cli: str
    topico: str
    segredo_gerado: str

    @classmethod
    def ler(cls, caminho: Optional[Path] = None) -> "Configuracao":
        caminho = caminho or CONFIGURACAO
        valores = ler_env(caminho.read_text(encoding="utf-8"))
        faltando = [c for c in ("DOMINIO", "IMAGEM", "IDENTIDADE_DO_CI", "EMISSOR_DO_CI", "REGIAO", "COFRE", "OCI_CLI",
                                "TOPICO", "SEGREDO_GERADO") if not valores.get(c)]
        if faltando:
            raise ErroDoAgente(f"faltam na configuração ({caminho}): {', '.join(faltando)}")
        return cls(valores["DOMINIO"], valores["IMAGEM"], valores["IDENTIDADE_DO_CI"], valores["EMISSOR_DO_CI"],
                   valores["REGIAO"], valores["COFRE"], valores["OCI_CLI"], valores["TOPICO"], valores["SEGREDO_GERADO"])


def ler_env(texto: str) -> Dict[str, str]:
    """``CHAVE=valor`` por linha, aspas simples ou duplas opcionais em volta do valor; comentários com #."""
    valores = {}
    for linha in texto.splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        valor = valor.strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "'\"":
            valor = valor[1:-1]
        valores[chave.strip()] = valor
    return valores


# ------------------------------------------------------------------------------------------------------------- estado
@dataclass
class Estado:
    atual: Optional[str] = None  # digest no ar
    anterior: Optional[str] = None  # para onde voltar se o próximo falhar
    fumaca_ok: bool = False  # o teste de fumaça já passou com a versão atual
    recusados: List[str] = field(default_factory=list)  # digests que falharam no teste e não são tentados de novo
    usuario_de_fumaca: bool = False
    falhas_seguidas: Dict[str, int] = field(default_factory=dict)
    avisos: Dict[str, float] = field(default_factory=dict)  # chave do aviso -> quando foi mandado
    envios: List[float] = field(default_factory=list)  # quando saiu cada e-mail (só o repasse dos alertas usa)

    @classmethod
    def ler(cls, caminho: Optional[Path] = None) -> "Estado":
        caminho = caminho or ESTADO
        if not caminho.is_file():
            return cls()
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        return cls(**{k: v for k, v in dados.items() if k in cls.__dataclass_fields__})

    def gravar(self, caminho: Optional[Path] = None) -> None:
        caminho = caminho or ESTADO
        caminho.parent.mkdir(parents=True, exist_ok=True)
        gravar_atomico(caminho, json.dumps(self.__dict__, indent=2, sort_keys=True), 0o600)


def gravar_atomico(caminho: Path, conteudo: str, modo: int) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    fd, temporario = tempfile.mkstemp(dir=str(caminho.parent), prefix=f".{caminho.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(conteudo)
        os.chmod(temporario, modo)
        if caminho.exists():
            os.chmod(caminho, 0o600)  # trocar um arquivo só de leitura (no Linux não precisa; no Windows, sim)
        os.replace(temporario, caminho)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporario)


# ------------------------------------------------------------------------------------------------------------- avisos
class Avisos:
    """Avisos pelo Notifications, sem repetir o mesmo em menos de 4 horas; um aviso de resolvido quando o problema some."""

    def __init__(self, executor: Executor, cfg: Configuracao, estado: Estado, relogio: Callable[[], float] = time.time,
                 limite_por_dia: Optional[int] = None):
        self.executor, self.cfg, self.estado, self.relogio = executor, cfg, estado, relogio
        self.limite_por_dia = limite_por_dia

    def avisar(self, chave: str, titulo: str, corpo: str) -> None:
        print(f"AVISO [{chave}] {titulo}: {corpo}", flush=True)
        agora = self.relogio()
        ultimo = self.estado.avisos.get(chave)  # nunca mandado = None (não um envio no instante zero)
        if ultimo is not None and agora - ultimo < INTERVALO_DOS_AVISOS:
            return
        if self._publicar(f"[Sovereign] {titulo}", corpo):
            self.estado.avisos[chave] = agora

    def resolver(self, chave: str, titulo: str) -> None:
        # só esquece o aviso depois de o "resolvido" sair; se não sair, a próxima rodada tenta de novo
        if chave in self.estado.avisos and self._publicar(f"[Sovereign] Resolvido: {titulo}",
                                                          f"O problema '{chave}' não aparece mais."):
            del self.estado.avisos[chave]

    def _publicar(self, titulo: str, corpo: str) -> bool:
        if self.limite_por_dia is not None:
            agora = self.relogio()
            self.estado.envios = [t for t in self.estado.envios if agora - t < 24 * 3600]
            if len(self.estado.envios) >= self.limite_por_dia:
                print(f"limite de {self.limite_por_dia} e-mails em 24 horas: '{titulo}' espera", file=sys.stderr, flush=True)
                return False
        r = oci(self.executor, self.cfg, ["ons", "message", "publish", "--topic-id", self.cfg.topico,
                                          "--title", titulo[:120], "--body", corpo[:8000]])
        if not r.ok:
            print(f"não consegui mandar o aviso pelo Notifications: {r.erro.strip()[:300]}", file=sys.stderr, flush=True)
        elif self.limite_por_dia is not None:
            self.estado.envios.append(self.relogio())
        return r.ok


# ------------------------------------------------------------------------------------------------------- oci e Vault
def oci(executor: Executor, cfg: Configuracao, args: Sequence[str], tempo: int = 120, montar: Sequence[str] = ()) -> Resultado:
    """OCI CLI num contêiner de versão fixa, na rede do próprio servidor (fora da DOCKER-USER), como root e pela
    identidade da instância: nenhuma chave fica guardada no servidor."""
    volumes = [item for m in montar for item in ("-v", m)]
    return executor.rodar(["docker", "run", "--rm", "--network", "host", "--user", "0:0", "-e", "OCI_CLI_AUTH=instance_principal",
                           *volumes, cfg.oci_cli, *args, "--region", cfg.regiao], tempo=tempo)


def ler_segredo(executor: Executor, cfg: Configuracao, nome: str) -> str:
    r = oci(executor, cfg, ["secrets", "secret-bundle", "get-secret-bundle-by-name", "--secret-name", nome, "--vault-id", cfg.cofre])
    if not r.ok:
        raise ErroDoAgente(f"não consegui ler o segredo {nome} do Vault: {r.erro.strip()[:300]}")
    dados = json.loads(r.saida)["data"]
    conteudo = dados.get("secret-bundle-content") or dados.get("secretBundleContent") or {}
    return base64.b64decode(conteudo["content"]).decode("utf-8")


def gerar_segredos(executor: Executor, imagem: str, campos: Sequence[str] = CAMPOS_GERADOS) -> Dict[str, str]:
    """Os aleatórios da aplicação, com os geradores dela, rodando na própria imagem conferida (nada sai do servidor). Gera
    só os campos pedidos."""

    def gerar(*args: str) -> str:
        r = executor.rodar(["docker", "run", "--rm", "--network", "none", imagem, "python", "-m", "agente_v2.cli", *args])
        if not r.ok:
            raise ErroDoAgente(f"o gerador {args[0]} falhou: {r.erro.strip()[:300]}")
        return r.saida.strip().splitlines()[-1].strip()

    novos = {}
    for campo in campos:
        if campo == "GOVERNANCA_DSA_KEY":
            governanca = gerar("gerar-chave-governanca")
            if not governanca.startswith("GOVERNANCA_DSA_KEY="):
                raise ErroDoAgente("o gerador da chave de governança não devolveu GOVERNANCA_DSA_KEY=")
            novos[campo] = governanca.split("=", 1)[1]
        elif campo == "FUMACA_SENHA":
            # a política de senha da aplicação pede maiúscula, minúscula, número e símbolo
            novos[campo] = "Aa1-" + gerar("gerar-segredo")
        else:
            novos[campo] = gerar("gerar-segredo")
    return novos


def _ler_gerados(bruto: str) -> Dict[str, str]:
    if bruto.strip() == PENDENTE:
        return {}
    try:
        gerados = json.loads(bruto)
    except ValueError:
        gerados = None
    if not isinstance(gerados, dict):
        raise ErroDoAgente(f"o segredo {GERADOS} não é um objeto JSON")  # sem mostrar o conteúdo, que é segredo
    return gerados


def garantir_gerados(executor: Executor, cfg: Configuracao, imagem: str) -> Dict[str, str]:
    bruto = ler_segredo(executor, cfg, GERADOS)
    gerados = _ler_gerados(bruto)
    faltando = [c for c in CAMPOS_GERADOS if not gerados.get(c)]
    if faltando:
        # só os que faltam: um segredo que já existe nunca muda (trocar o JWT_SECRET derrubaria as sessões, e o
        # AUDIT_HMAC_KEY assina a trilha de auditoria)
        novos = {**gerados, **gerar_segredos(executor, imagem, faltando)}
        conteudo = base64.b64encode(json.dumps(novos, sort_keys=True).encode("utf-8")).decode("ascii")
        # o conteúdo vai num arquivo em /run (memória, só o root lê), montado só para leitura no contêiner da OCI CLI, e
        # nunca na linha de comando, que outros processos do servidor conseguem ler
        entrada = SEGREDOS.parent / "segredos-gerados.json"
        gravar_atomico(entrada, json.dumps({"secretId": cfg.segredo_gerado, "secretContentContent": conteudo,
                                            "secretContentStage": "CURRENT"}), 0o600)
        try:
            r = oci(executor, cfg, ["vault", "secret", "update-base64", "--from-json", "file:///tmp/entrada.json"],
                    montar=[f"{entrada}:/tmp/entrada.json:ro"])
        finally:
            with contextlib.suppress(FileNotFoundError):
                entrada.unlink()
        if not r.ok:
            raise ErroDoAgente(f"não consegui gravar os segredos gerados no Vault: {r.erro.strip()[:300]}")
        gerados = _ler_gerados(ler_segredo(executor, cfg, GERADOS))  # confere o que ficou gravado
    faltando = [c for c in CAMPOS_GERADOS if not gerados.get(c)]
    if faltando:
        raise ErroDoAgente(f"o segredo {GERADOS} não tem: {', '.join(faltando)}")
    return {c: gerados[c] for c in CAMPOS_GERADOS}


def montar_segredos(executor: Executor, cfg: Configuracao, imagem: str) -> Dict[str, str]:
    segredos = garantir_gerados(executor, cfg, imagem)
    pendentes = []
    for nome, variavel in DIGITADOS_OBRIGATORIOS.items():
        valor = ler_segredo(executor, cfg, nome).strip()
        if valor == PENDENTE:
            pendentes.append(nome)
        segredos[variavel] = valor
    if pendentes:
        raise ErroDoAgente(f"segredos ainda PENDENTE no Vault (digite uma versão nova pelo console): {', '.join(pendentes)}")
    for nome, variavel in DIGITADOS_OPCIONAIS.items():
        valor = ler_segredo(executor, cfg, nome).strip()
        if valor != PENDENTE:
            segredos[variavel] = valor
    segredos.update({"ADMIN_USERNAME": "admin", "ADMIN_TENANT": "sovereign"})
    return segredos


def escrever_segredos(segredos: Mapping[str, str], caminho: Optional[Path] = None) -> None:
    """Arquivo de ambiente para o compose, em /run (memória), só o root lê. Cada valor entre aspas simples, sem quebra
    de linha nem aspas simples dentro (o JSON da chave de governança tem aspas duplas)."""
    linhas = []
    for chave in sorted(segredos):
        valor = segredos[chave]
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", chave) or "'" in valor or "\n" in valor or "\r" in valor:
            raise ErroDoAgente(f"segredo {chave} com formato que o arquivo de ambiente não comporta")
        linhas.append(f"{chave}='{valor}'")
    gravar_atomico(caminho or SEGREDOS, "\n".join(linhas) + "\n", 0o400)


# ---------------------------------------------------------------------------------------------------------- firewall
def conferir_firewall(executor: Executor, avisos: Avisos) -> None:
    problemas = []
    if not executor.rodar([FIREWALL, "--conferir"]).ok:
        problemas.append("a regra que impede os contêineres de alcançar os metadados sumiu da DOCKER-USER")
        executor.rodar([FIREWALL, "--aplicar"])
    if not executor.rodar(["iptables", "-C", "FORWARD", "-j", "DOCKER-USER"]).ok:
        # o netfilter-persistent foi reaplicado e apagou as regras do Docker: os contêineres ficam sem rede
        problemas.append("o FORWARD perdeu o salto para a DOCKER-USER (regras do Docker apagadas); o Docker foi reiniciado")
        executor.rodar(["systemctl", "restart", "docker"])
    if problemas:
        ok = executor.rodar([FIREWALL, "--conferir"]).ok and executor.rodar(["iptables", "-C", "FORWARD", "-j", "DOCKER-USER"]).ok
        avisos.avisar("firewall", "firewall do servidor corrigido" if ok else "firewall do servidor com problema",
                      "; ".join(problemas) + ("" if ok else ". Depois da correção, a conferência ainda falha."))
    else:
        avisos.resolver("firewall", "firewall do servidor")


# ------------------------------------------------------------------------------------------------- imagem assinada
def digest_da_main(imagem: str, abrir: Callable = urllib.request.urlopen) -> str:
    """O digest que a tag main aponta agora no GHCR (pacote público: o token é anônimo, só de leitura)."""
    registro, repositorio = imagem.split("/", 1)
    escopo = urllib.parse.quote(f"repository:{repositorio}:pull")
    with abrir(f"https://{registro}/token?scope={escopo}", timeout=30) as r:
        token = json.load(r)["token"]
    pedido = urllib.request.Request(f"https://{registro}/v2/{repositorio}/manifests/main", method="HEAD", headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json",
    })
    with abrir(pedido, timeout=30) as r:
        digest = r.headers.get("Docker-Content-Digest", "")
    if not DIGEST.fullmatch(digest):
        raise ErroDoAgente(f"o registro não devolveu um digest válido para {imagem}:main")
    return digest


def assinatura_valida(executor: Executor, cfg: Configuracao, digest: str) -> bool:
    """Confere pelo digest (não pela tag): só o certificado do workflow do CI na main, emitido pelo GitHub Actions."""
    return executor.rodar(["cosign", "verify", "--certificate-identity", cfg.identidade_do_ci,
                           "--certificate-oidc-issuer", cfg.emissor_do_ci, f"{cfg.imagem}@{digest}"], tempo=300).ok


# -------------------------------------------------------------------------------------------------------- implantação
def pasta_da_versao(digest: str) -> Path:
    return VERSOES / digest.split(":", 1)[1]


def extrair_pacote(executor: Executor, imagem: str, destino: Path) -> None:
    """O pacote de execução (/opt/implantacao) que veio assinado dentro da própria imagem."""
    if (destino / "compose.yml").is_file():
        return
    temporario = destino.with_name(destino.name + ".parcial")
    shutil.rmtree(temporario, ignore_errors=True)
    temporario.mkdir(parents=True)
    criado = executor.rodar(["docker", "create", imagem])
    if not criado.ok:
        raise ErroDoAgente(f"não consegui abrir a imagem: {criado.erro.strip()[:300]}")
    conteiner = criado.saida.strip()
    try:
        r = executor.rodar(["docker", "cp", f"{conteiner}:/opt/implantacao/.", str(temporario)])
        if not r.ok:
            raise ErroDoAgente(f"a imagem não tem o pacote de execução: {r.erro.strip()[:300]}")
    finally:
        executor.rodar(["docker", "rm", conteiner])
    if not (temporario / "compose.yml").is_file():
        raise ErroDoAgente("o pacote de execução da imagem não tem compose.yml")
    shutil.rmtree(destino, ignore_errors=True)  # uma pasta da versão sem compose.yml (extração interrompida) é refeita
    os.replace(temporario, destino)


def compose(executor: Executor, digest: str, cfg: Configuracao, *args: str, tempo: int = 900) -> Resultado:
    pasta = pasta_da_versao(digest)
    return executor.rodar(["docker", "compose", "-p", PROJETO, "-f", str(pasta / "compose.yml"),
                           "--env-file", str(SEGREDOS), "--env-file", str(CONFIGURACAO), *args],
                          env={"IMAGEM_DA_APLICACAO": f"{cfg.imagem}@{digest}"}, tempo=tempo)


def subir(executor: Executor, cfg: Configuracao, digest: str) -> None:
    r = compose(executor, digest, cfg, "up", "-d", "--remove-orphans", "--wait", "--wait-timeout", "600")
    if not r.ok:
        raise ErroDoAgente(f"a pilha não subiu saudável: {(r.erro or r.saida).strip()[-600:]}")


def garantir_usuario_de_fumaca(executor: Executor, cfg: Configuracao, estado: Estado, digest: str, senha: str) -> None:
    """Um usuário só para o teste de fumaça, num tenant isolado e com o menor papel que calcula e busca. É criado depois
    do primeiro "up" (o administrador nasce antes, porque ele só é criado quando ainda não há usuário nenhum)."""
    if estado.usuario_de_fumaca:
        return
    r = executor.rodar(["docker", "compose", "-p", PROJETO, "-f", str(pasta_da_versao(digest) / "compose.yml"),
                        "--env-file", str(SEGREDOS), "--env-file", str(CONFIGURACAO), "exec", "-T", "-e", "NOVA_SENHA",
                        "api", "python", "-m", "agente_v2.cli", "criar-usuario", "--usuario", "fumaca", "--tenant", "fumaca",
                        "--papeis", "accountant"],
                       # a senha passa pelo ambiente (o "-e NOVA_SENHA" sem valor herda dele) e, se não passar, pela
                       # entrada padrão, que é de onde o getpass lê sem terminal; nunca pela linha de comando
                       entrada=senha + "\n", env={"IMAGEM_DA_APLICACAO": f"{cfg.imagem}@{digest}", "NOVA_SENHA": senha})
    if not r.ok and "existe" not in (r.erro + r.saida).lower():
        raise ErroDoAgente(f"não consegui criar o usuário do teste de fumaça: {r.erro.strip()[:300]}")
    estado.usuario_de_fumaca = True


def limpar_versoes(estado: Estado) -> None:
    manter = {d.split(":", 1)[1] for d in (estado.atual, estado.anterior) if d}
    if not VERSOES.is_dir():
        return
    antigas = sorted((p for p in VERSOES.iterdir() if p.is_dir() and p.name not in manter), key=lambda p: p.stat().st_mtime)
    for p in antigas[:max(0, len(antigas) - (VERSOES_GUARDADAS - len(manter)))]:
        shutil.rmtree(p, ignore_errors=True)


# ------------------------------------------------------------------------------------------------- teste de fumaça
# Verificações a mais que a própria versão traz no pacote assinado (implantacao/fumaca.json), por exemplo
# {"get_com_status_ok": ["/mcp/health"]}: cada caminho, pedido por GET no endereço público, precisa responder um JSON com
# "status": "ok". O agente fica gravado no servidor desde a primeira subida; assim, um serviço novo entra no teste de
# fumaça (e na volta automática de versão) só com um commit, sem mexer no servidor.
FUMACA_DO_PACOTE = "fumaca.json"
CAMINHO_SEGURO = re.compile(r"(/[A-Za-z0-9_~-][A-Za-z0-9._~-]{0,63}){1,8}")
MAXIMO_DE_VERIFICACOES = 10


def verificacoes_do_pacote(pasta: Path) -> List[str]:
    arquivo = pasta / FUMACA_DO_PACOTE
    if not arquivo.is_file():
        return []
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ErroDoAgente(f"{FUMACA_DO_PACOTE} ilegível: {exc}") from exc
    caminhos = dados.get("get_com_status_ok") if isinstance(dados, dict) else None
    if (not isinstance(caminhos, list) or len(caminhos) > MAXIMO_DE_VERIFICACOES
            or not all(isinstance(c, str) and CAMINHO_SEGURO.fullmatch(c) for c in caminhos)):
        raise ErroDoAgente(f"{FUMACA_DO_PACOTE} inválido: espere {{\"get_com_status_ok\": [\"/caminho\", ...]}}, com até "
                           f"{MAXIMO_DE_VERIFICACOES} caminhos simples (sem consulta, sem '..')")
    return caminhos


def teste_de_fumaca(executor: Executor, cfg: Configuracao, digest: str, senha: str) -> List[str]:
    """As falhas encontradas (vazio = passou). Vai pelo endereço público com o certificado de verdade (o --resolve só
    evita depender do DNS de fora e de o servidor alcançar o próprio IP público)."""
    base = f"https://{cfg.dominio}"
    curl = ["curl", "-fsS", "--max-time", "60", "--resolve", f"{cfg.dominio}:443:127.0.0.1"]
    falhas: List[str] = []

    def chamar(caminho: str, *extra: str, entrada: Optional[str] = None) -> Optional[dict]:
        r = executor.rodar([*curl, *extra, f"{base}{caminho}"], entrada=entrada, tempo=90)
        if not r.ok:
            falhas.append(f"{caminho}: {r.erro.strip()[:200] or f'código {r.codigo}'}")
            return None
        try:
            return json.loads(r.saida)
        except ValueError:
            falhas.append(f"{caminho}: resposta que não é JSON")
            return None

    saude = chamar("/health")
    if saude is not None and saude.get("status") != "ok":
        falhas.append(f"/health: {saude}")
    try:
        extras = verificacoes_do_pacote(pasta_da_versao(digest))
    except ErroDoAgente as exc:
        falhas.append(str(exc))
        extras = []
    for caminho in extras:
        resposta = chamar(caminho)
        if resposta is not None and resposta.get("status") != "ok":
            falhas.append(f"{caminho}: status {resposta.get('status')!r}, esperado 'ok'")
    # a senha e o token vão pela entrada padrão do curl, nunca na linha de comando (outros processos conseguem ler)
    login = chamar("/token", "--data-urlencode", "username=fumaca", "--data-urlencode", "password@-", entrada=senha)
    token = (login or {}).get("access_token")
    if token:
        autorizado = ["--config", "-", "-H", "Content-Type: application/json"]
        cabecalho = f'header = "Authorization: Bearer {token}"\n'
        calculo = chamar("/api/v1/calculo/inss", *autorizado, "-d", json.dumps(CALCULO), entrada=cabecalho)
        valor = ((calculo or {}).get("resultado") or {}).get("inss")
        if calculo is not None and valor != INSS_ESPERADO:
            falhas.append(f"cálculo do INSS deu {valor!r}, esperado {INSS_ESPERADO}")
        busca = chamar("/api/v1/legislacao/consultar", *autorizado, "-d", json.dumps({"pergunta": PERGUNTA, "quantidade": 3}),
                       entrada=cabecalho)
        trechos = (busca or {}).get("trechos") or []
        if busca is not None and (not trechos or trechos[0].get("citacao") != CITACAO_ESPERADA):
            falhas.append(f"a busca não citou {CITACAO_ESPERADA} em primeiro ({trechos[0].get('citacao') if trechos else 'nada'})")
    elif login is not None:
        falhas.append("/token: sem access_token")
    # De dentro da pilha: o DNS precisa resolver, e o serviço de metadados não pode responder (a identidade da instância
    # lê os segredos do Vault).
    dentro = ["docker", "compose", "-p", PROJETO, "-f", str(pasta_da_versao(digest) / "compose.yml"), "--env-file", str(SEGREDOS),
              "--env-file", str(CONFIGURACAO), "exec", "-T", "api", "python", "-c"]
    ambiente = {"IMAGEM_DA_APLICACAO": f"{cfg.imagem}@{digest}"}
    if not executor.rodar([*dentro, "import socket; socket.getaddrinfo('ghcr.io', 443)"], env=ambiente, tempo=60).ok:
        falhas.append("um contêiner da pilha não resolve nomes (o DNS do 169.254.169.254 precisa passar)")
    # Conexão TCP, e não um pedido HTTP: o serviço responde 401 sem o cabeçalho dele, e uma resposta de erro também quer
    # dizer que o contêiner chegou lá. Bloqueado é a conexão recusada pela regra (ou sem resposta).
    imds = "import socket; socket.create_connection(('169.254.169.254', 80), timeout=3).close()"
    if executor.rodar([*dentro, imds], env=ambiente, tempo=60).ok:
        falhas.append("um contêiner da pilha alcançou o serviço de metadados (169.254.169.254:80)")
    return falhas


# ------------------------------------------------------------------------------------------------------------ rodada
def implantar(executor: Executor, cfg: Configuracao, estado: Estado, avisos: Avisos, digest: str) -> None:
    imagem = f"{cfg.imagem}@{digest}"
    if not executor.rodar(["docker", "pull", imagem], tempo=1800).ok:
        raise ErroDoAgente(f"não consegui puxar {imagem}")
    extrair_pacote(executor, imagem, pasta_da_versao(digest))
    segredos = montar_segredos(executor, cfg, imagem)
    escrever_segredos(segredos)
    anterior = estado.atual
    falhas: List[str]
    try:
        subir(executor, cfg, digest)
        garantir_usuario_de_fumaca(executor, cfg, estado, digest, segredos["FUMACA_SENHA"])
        falhas = teste_de_fumaca(executor, cfg, digest, segredos["FUMACA_SENHA"])
    except ErroDoAgente as exc:
        falhas = [str(exc)]
    if not falhas:
        estado.anterior, estado.atual, estado.fumaca_ok = anterior if anterior != digest else estado.anterior, digest, True
        avisos.resolver("implantacao", "implantação")
        print(f"no ar: {imagem}", flush=True)
        return
    if anterior and anterior != digest:
        estado.recusados = (estado.recusados + [digest])[-20:]
        voltou = True
        try:
            subir(executor, cfg, anterior)
            depois = teste_de_fumaca(executor, cfg, anterior, segredos["FUMACA_SENHA"])
        except ErroDoAgente as exc:
            voltou, depois = False, [str(exc)]
        avisos.avisar("implantacao", "versão nova recusada pelo teste de fumaça; voltou para a anterior",
                      f"{digest} falhou: {'; '.join(falhas)}. Voltou para {anterior}: "
                      + ("teste de fumaça ok." if voltou and not depois else f"a anterior também falha: {'; '.join(depois)}"))
        return
    # primeira versão: não há para onde voltar. Fica no ar e o teste é refeito a cada rodada (por exemplo, enquanto o
    # DNS do domínio ainda não aponta para o servidor e o certificado não sai).
    estado.atual, estado.fumaca_ok = digest, False
    avisos.avisar("implantacao", "primeira versão no ar, mas o teste de fumaça falhou", "; ".join(falhas))


def rodada(executor: Executor, cfg: Configuracao, estado: Estado, avisos: Avisos,
           consultar_digest: Callable[[str], str] = digest_da_main) -> None:
    if not executor.rodar(["mountpoint", "-q", "/var/lib/sovereign"]).ok:
        avisos.avisar("disco", "disco de dados não montado", "/var/lib/sovereign não é ponto de montagem: nada é implantado.")
        return
    avisos.resolver("disco", "disco de dados")
    conferir_firewall(executor, avisos)
    if estado.atual and not SEGREDOS.is_file():
        # depois de reiniciar, o /run vem vazio: o compose precisa do arquivo de segredos para qualquer comando
        escrever_segredos(montar_segredos(executor, cfg, f"{cfg.imagem}@{estado.atual}"))
    try:
        digest = consultar_digest(cfg.imagem)
    except (OSError, ValueError, KeyError, ErroDoAgente) as exc:
        contar(estado, avisos, "registro", "não consegui perguntar ao GHCR qual é a imagem da main", str(exc))
        return
    estado.falhas_seguidas.pop("registro", None)
    if digest in estado.recusados:
        return
    if digest == estado.atual:
        if not estado.fumaca_ok:
            segredos = ler_env(SEGREDOS.read_text(encoding="utf-8")) if SEGREDOS.is_file() else {}
            falhas = teste_de_fumaca(executor, cfg, digest, segredos.get("FUMACA_SENHA", ""))
            if falhas:
                avisos.avisar("implantacao", "o teste de fumaça da versão no ar ainda falha", "; ".join(falhas))
            else:
                estado.fumaca_ok = True
                avisos.resolver("implantacao", "implantação")
        return
    if not assinatura_valida(executor, cfg, digest):
        contar(estado, avisos, "assinatura", "a imagem da main não tem assinatura válida do CI",
               f"{cfg.imagem}@{digest} não passou no cosign verify: nada foi implantado.")
        return
    estado.falhas_seguidas.pop("assinatura", None)
    implantar(executor, cfg, estado, avisos, digest)
    limpar_versoes(estado)


def contar(estado: Estado, avisos: Avisos, chave: str, titulo: str, corpo: str, limite: int = 3) -> None:
    """Falha que pode ser passageira (o registro fora por um minuto, a tag main entre a publicação e a assinatura) só
    vira aviso depois de algumas rodadas seguidas."""
    estado.falhas_seguidas[chave] = estado.falhas_seguidas.get(chave, 0) + 1
    print(f"{titulo}: {corpo} ({estado.falhas_seguidas[chave]}ª vez seguida)", flush=True)
    if estado.falhas_seguidas[chave] >= limite:
        avisos.avisar(chave, titulo, corpo)


# --------------------------------------------------------------------------------------- repasse dos alertas da pilha
def alertas_ativos(abrir: Callable = urllib.request.urlopen) -> List[dict]:
    """Os alertas disparando agora no Alertmanager, sem os silenciados e os inibidos: um silêncio criado nele (pelo
    túnel do Bastion) vale também para o e-mail."""
    consulta = urllib.parse.urlencode({"active": "true", "silenced": "false", "inhibited": "false", "unprocessed": "false"})
    with abrir(f"{ALERTMANAGER}/api/v2/alerts?{consulta}", timeout=15) as r:
        alertas = json.load(r)
    if not isinstance(alertas, list):
        raise ValueError("o Alertmanager não devolveu uma lista de alertas")
    return alertas


def repassar_alertas(estado: Estado, avisos: Avisos, buscar: Callable[[], List[dict]] = alertas_ativos) -> None:
    """Cada alerta sai uma vez, de novo a cada 4 horas enquanto dispara, e sai um "resolvido" quando ele some."""
    try:
        ativos = buscar()
    except (OSError, ValueError) as exc:
        # numa implantação o Alertmanager pode sair do ar por um minuto: só cinco rodadas seguidas viram aviso
        contar(estado, avisos, "alertmanager", "o repasse dos alertas não alcança o Alertmanager", str(exc), limite=5)
        return
    estado.falhas_seguidas.pop("alertmanager", None)
    avisos.resolver("alertmanager", "repasse dos alertas")
    mensagens = []
    for alerta in ativos:
        rotulos, anotacoes = alerta.get("labels") or {}, alerta.get("annotations") or {}
        nome, impressao = str(rotulos.get("alertname", "sem nome")), str(alerta.get("fingerprint", ""))
        if not re.fullmatch(r"[0-9a-f]{1,64}", impressao):
            continue
        corpo = "\n".join(linha for linha in (
            anotacoes.get("summary", nome), anotacoes.get("description", ""),
            f"Gravidade: {rotulos.get('severity', '?')}. Desde: {alerta.get('startsAt', '?')}.",
            "Rótulos: " + ", ".join(f"{k}={v}" for k, v in sorted(rotulos.items())),
            "Para silenciar: Alertmanager pelo túnel do Bastion (http://127.0.0.1:9093).") if linha)
        # a impressão digital não tem ":", então o nome volta inteiro no split do "resolvido"
        mensagens.append((f"alerta:{impressao}:{nome}", f"alerta: {nome} ({rotulos.get('severity', '?')})", corpo))
    disparando = {chave for chave, _, _ in mensagens}
    novos = [m for m in mensagens if m[0] not in estado.avisos]
    lembretes = [m for m in mensagens if m[0] in estado.avisos]
    # Com o limite do dia, o que nunca saiu vem primeiro, depois os resolvidos e por último os lembretes de 4 em 4 horas.
    for chave, titulo, corpo in novos:
        avisos.avisar(chave, titulo, corpo)
    for chave in [c for c in estado.avisos if c.startswith("alerta:") and c not in disparando]:
        avisos.resolver(chave, f"alerta: {chave.split(':', 2)[2]}")
    for chave, titulo, corpo in lembretes:
        avisos.avisar(chave, titulo, corpo)


def rodada_dos_alertas(executor: Executor, cfg: Configuracao, buscar: Callable[[], List[dict]] = alertas_ativos,
                       relogio: Callable[[], float] = time.time) -> None:
    if Estado.ler().atual is None:  # antes da primeira implantação não há Alertmanager (e não é problema)
        print("a pilha ainda não subiu: nada a repassar", flush=True)
        return
    estado = Estado.ler(ALERTAS)
    try:
        repassar_alertas(estado, Avisos(executor, cfg, estado, relogio, limite_por_dia=EMAILS_DO_REPASSE_POR_DIA), buscar)
    finally:
        estado.gravar(ALERTAS)


@contextlib.contextmanager
def trava(caminho: Optional[Path] = None) -> Iterator[bool]:
    import fcntl  # só existe no Linux, onde o agente roda (assim o módulo importa nos testes em qualquer sistema)

    caminho = caminho or TRAVA
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def main(argv: Optional[Sequence[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["alertas"]:
        return main_dos_alertas()
    if argv:
        print("uso: agente.py [alertas]", file=sys.stderr)
        return 2
    with trava() as minha:
        if not minha:
            print("outra rodada ainda está em andamento", flush=True)
            return 0
        executor, cfg, estado = Executor(), Configuracao.ler(), Estado.ler()
        avisos = Avisos(executor, cfg, estado)
        try:
            rodada(executor, cfg, estado, avisos)
            return 0
        except ErroDoAgente as exc:
            avisos.avisar("rodada", "o agente de implantação falhou", str(exc))
            print(f"ERRO: {exc}", file=sys.stderr, flush=True)
            return 1
        finally:
            estado.gravar()


def main_dos_alertas() -> int:
    with trava(TRAVA_DOS_ALERTAS) as minha:
        if minha:
            rodada_dos_alertas(Executor(), Configuracao.ler())
        return 0


if __name__ == "__main__":
    sys.exit(main())
