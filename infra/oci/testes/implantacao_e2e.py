#!/usr/bin/env python3
"""Ponta a ponta da implantação num runner do CI, chamado por implantacao_e2e.sh (como root), em amd64 e em arm64.

A pilha de produção (implantacao/compose.yml) sobe com a imagem do CI tirada de um registro local pelo digest, como no
servidor, atrás do Caddy com HTTPS, e o teste de fumaça do próprio agente roda contra ela, com as funções do agente
(infra/oci/servidor/agente.py) e o executor de verdade. Depois vem o que o servidor promete a quem está na internet. O que
só existe na Oracle (o Vault, o cosign com o certificado do CI e o Notifications) os testes do agente cobrem com o
executor falso (contabil_agente/tests/test_implantacao_agente.py).

Uso:
  implantacao_e2e.py firewall               imprime o firewall dos contêineres como o cloud-init o grava no servidor
  implantacao_e2e.py pilha <repositório>    sobe a pilha e confere (por exemplo localhost:5000/sovereign-accounting-agent)
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, List

RAIZ = Path(__file__).resolve().parents[3]
FIREWALL = "/usr/local/sbin/sovereign-firewall-conteineres"
HSTS = "max-age=63072000; includeSubDomains"  # o do Caddyfile
# O servidor visto da rede "internet" que o implantacao_e2e.sh monta (rede_a_parte internet net 10.251.0.1 10.251.0.2).
SERVIDOR_VISTO_DE_FORA = "10.251.0.1"
# Da internet só o Caddy; a API e o Redis não têm porta publicada, e a observabilidade só escuta em 127.0.0.1.
PORTAS_PUBLICAS = (80, 443)
PORTAS_FECHADAS = (8000, 6379, 9090, 9093, 3000)
# Segredos do arquivo do agente que a API não usa: não podem estar no contêiner que recebe a internet.
SEGREDOS_FORA_DA_API = {"GRAFANA_ADMIN_PASSWORD", "FUMACA_SENHA", "REDIS_PASSWORD"}


def firewall_do_cloud_init(modelo: str) -> str:
    """O script como o cloud-init grava no servidor. Ele não tem expressão do Terraform, então o texto do modelo já é o
    texto gerado: basta tirar o recuo do bloco literal do YAML, que termina com uma quebra de linha só."""
    achado = re.search(rf'^  - path: {re.escape(FIREWALL)}\n    permissions: "0750"\n    content: \|\n((?:      .*\n|\n)+)',
                       modelo, re.M)
    if not achado:
        raise SystemExit(f"{FIREWALL} não está no modelo do cloud-init")
    script = "\n".join(linha[6:] for linha in achado.group(1).split("\n")).rstrip("\n") + "\n"
    if "${" in script or "%{" in script:
        raise SystemExit("o firewall passou a ter expressão do Terraform: o e2e precisa do cloud-init gerado")
    return script


def carregar_agente():
    spec = importlib.util.spec_from_file_location("agente_implantacao", RAIZ / "infra" / "oci" / "servidor" / "agente.py")
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo  # o dataclass do agente procura o próprio módulo
    spec.loader.exec_module(modulo)
    return modulo


def digest_no_registro(repositorio: str) -> str:
    """O digest que o registro devolveu no push da imagem do CI: é assim, pelo digest, que o servidor recebe a imagem."""
    saida = subprocess.run(["docker", "image", "inspect", "--format", "{{json .RepoDigests}}", f"{repositorio}:teste"],
                           capture_output=True, text=True, check=True).stdout
    referencias = [r for r in json.loads(saida) or [] if r.startswith(f"{repositorio}@sha256:")]
    if len(referencias) != 1:
        raise SystemExit(f"{repositorio}:teste sem um digest do registro: {saida.strip()}")
    return referencias[0].split("@", 1)[1]


def esperar(condicao: Callable[[], bool], segundos: int = 90) -> bool:
    fim = time.monotonic() + segundos
    while True:
        if condicao():
            return True
        if time.monotonic() > fim:
            return False
        time.sleep(3)


def conferir(agente, executor, cfg, digest: str, segredos: dict, pasta: Path) -> List[str]:
    """As falhas (vazio = tudo certo): o teste de fumaça do agente e o que o servidor promete a quem está de fora."""
    # O Caddy emite o certificado de "localhost" com a autoridade interna dele; o curl confia nela pelo CURL_CA_BUNDLE.
    raiz = [""]

    def ler_raiz() -> bool:
        r = agente.compose(executor, digest, cfg, "exec", "-T", "caddy", "cat", "/data/caddy/pki/authorities/local/root.crt")
        raiz[0] = r.saida if r.ok else ""
        return "BEGIN CERTIFICATE" in raiz[0]

    if not esperar(ler_raiz, 60):
        return ["o Caddy não criou a autoridade interna dele (/data/caddy/pki/authorities/local/root.crt)"]
    ca = pasta / "caddy-raiz.crt"
    ca.write_text(raiz[0], encoding="utf-8")
    os.environ["CURL_CA_BUNDLE"] = str(ca)

    # 1. O teste de fumaça do agente, o mesmo que decide a volta para a versão anterior no servidor.
    falhas = agente.teste_de_fumaca(executor, cfg, digest, segredos["FUMACA_SENHA"])
    # O contêiner que recebe a internet só tem os segredos que usa (só os nomes são lidos aqui, nunca os valores).
    ambiente = agente.compose(executor, digest, cfg, "exec", "-T", "api", "python", "-c",
                              "import os; print(' '.join(sorted(os.environ)))")
    nomes = set(ambiente.saida.split())
    if not ambiente.ok or "JWT_SECRET" not in nomes:
        falhas.append(f"não consegui ler os nomes do ambiente da API: {ambiente.erro.strip()[:200]}")
    elif nomes & SEGREDOS_FORA_DA_API:
        falhas.append(f"segredos que a API não usa estão no ambiente dela: {sorted(nomes & SEGREDOS_FORA_DA_API)}")

    # 2. O Caddy: /metrics fechado, HSTS de dois anos num cabeçalho só, sem o cabeçalho Server e HTTP só redireciona.
    curl = ["curl", "-sS", "--max-time", "15", "--resolve", "localhost:443:127.0.0.1", "--resolve", "localhost:80:127.0.0.1"]
    metricas = executor.rodar([*curl, "-o", "/dev/null", "-w", "%{http_code}", "https://localhost/metrics"]).saida.strip()
    if metricas != "404":
        falhas.append(f"/metrics pelo Caddy respondeu {metricas!r} (esperado 404)")
    cabecalhos = executor.rodar([*curl, "-D", "-", "-o", "/dev/null", "https://localhost/health"]).saida.splitlines()
    hsts = [c.split(":", 1)[1].strip() for c in cabecalhos if c.lower().startswith("strict-transport-security:")]
    if hsts != [HSTS]:
        falhas.append(f"HSTS: {hsts} (esperado um cabeçalho só: {HSTS!r})")
    if any(c.lower().startswith("server:") for c in cabecalhos):
        falhas.append("a resposta diz qual servidor é (cabeçalho Server)")
    redirecionamento = executor.rodar([*curl, "-o", "/dev/null", "-w", "%{http_code} %{redirect_url}", "http://localhost/health"])
    if redirecionamento.saida.strip() != "308 https://localhost/health":
        falhas.append(f"HTTP não redirecionou para HTTPS: {redirecionamento.saida.strip()!r}")

    # 3. A observabilidade sobe, enxerga a API e fica só no próprio servidor (127.0.0.1).
    def api_no_prometheus() -> bool:
        r = executor.rodar(["curl", "-fsS", "--max-time", "5", "--get", "http://127.0.0.1:9090/api/v1/query",
                            "--data-urlencode", 'query=up{job="api"}'])
        try:
            return r.ok and json.loads(r.saida)["data"]["result"][0]["value"][1] == "1"
        except (ValueError, KeyError, IndexError):
            return False

    if not esperar(api_no_prometheus):
        falhas.append('o Prometheus não enxerga a API (up{job="api"} != 1)')
    for nome, url in (("Alertmanager", "http://127.0.0.1:9093/-/ready"), ("Grafana", "http://127.0.0.1:3000/api/health")):
        if not esperar(lambda u=url: executor.rodar(["curl", "-fsS", "--max-time", "5", u]).ok, 60):
            falhas.append(f"o {nome} não respondeu em 127.0.0.1")
    falhas.extend(conferir_repasse(agente, executor, cfg))

    # 4. Da internet (uma rede à parte, pelo caminho de verdade: DNAT e FORWARD com as regras da imagem da Oracle).
    def aberta_de_fora(porta: int) -> bool:
        teste = f"import socket; socket.create_connection(('{SERVIDOR_VISTO_DE_FORA}', {porta}), timeout=3).close()"
        return executor.rodar(["ip", "netns", "exec", "internet", "python3", "-c", teste], tempo=30).ok

    for porta in PORTAS_PUBLICAS:
        if not aberta_de_fora(porta):
            falhas.append(f"a porta {porta} não chega de fora")
    for porta in PORTAS_FECHADAS:
        if aberta_de_fora(porta):
            falhas.append(f"a porta {porta} chega de fora (da internet só o Caddy, em 80 e 443)")
    de_fora = executor.rodar(["ip", "netns", "exec", "internet", "curl", "-fsS", "--max-time", "15", "--cacert", str(ca),
                              "--resolve", f"localhost:443:{SERVIDOR_VISTO_DE_FORA}", "https://localhost/health"])
    try:
        saude_de_fora = json.loads(de_fora.saida).get("status") if de_fora.ok else None
    except ValueError:
        saude_de_fora = None
    if saude_de_fora != "ok":
        falhas.append(f"o /health de fora, pelo HTTPS do Caddy, falhou: {(de_fora.erro or de_fora.saida).strip()[:200]}")
    return falhas


def conferir_repasse(agente, executor, cfg) -> List[str]:
    """O repasse dos alertas contra o Alertmanager de verdade: um alerta posto nele sai para o Notifications (aqui, um
    executor que só grava o que publicaria) e, depois de resolvido, sai o "resolvido"."""

    class Gravador(agente.Executor):
        def __init__(self):
            self.titulos: List[str] = []

        def rodar(self, args, entrada=None, env=None, tempo=600):
            if "ons" in args and "publish" in args:
                self.titulos.append(args[args.index("--title") + 1])
                return agente.Resultado(0)
            return super().rodar(args, entrada, env, tempo)

    def postar(fim: str = "") -> bool:
        alerta = {"labels": {"alertname": "TesteDoRepasse", "severity": "warning"}, "annotations": {"summary": "teste"}}
        if fim:
            alerta["endsAt"] = fim
        return executor.rodar(["curl", "-fsS", "--max-time", "10", "-H", "Content-Type: application/json", "-d",
                               json.dumps([alerta]), f"{agente.ALERTMANAGER}/api/v2/alerts"]).ok

    gravador, estado = Gravador(), agente.Estado()
    avisos = agente.Avisos(gravador, cfg, estado, limite_por_dia=agente.EMAILS_DO_REPASSE_POR_DIA)
    if not postar():
        return ["não consegui pôr um alerta de teste no Alertmanager"]
    agente.repassar_alertas(estado, avisos)
    if "[Sovereign] alerta: TesteDoRepasse (warning)" not in gravador.titulos:
        return [f"o alerta de teste não foi repassado: {gravador.titulos} {estado.falhas_seguidas}"]
    postar((datetime.now(timezone.utc) - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    agente.repassar_alertas(estado, avisos)
    if "[Sovereign] Resolvido: alerta: TesteDoRepasse" not in gravador.titulos:
        return [f"o resolvido do alerta de teste não saiu: {gravador.titulos}"]
    return []


def pilha(repositorio: str) -> int:
    agente = carregar_agente()
    digest = digest_no_registro(repositorio)
    imagem = f"{repositorio}@{digest}"
    pasta = Path(tempfile.mkdtemp(prefix="sovereign-e2e-"))
    # o estado, as versões, a configuração e os segredos numa pasta temporária (no servidor: /var/lib, /etc e /run)
    agente.VERSOES, agente.ESTADO = pasta / "versoes", pasta / "estado.json"
    agente.CONFIGURACAO, agente.SEGREDOS = pasta / "implantacao.env", pasta / "segredos.env"
    cfg = agente.Configuracao(dominio="localhost", imagem=repositorio, identidade_do_ci="-", emissor_do_ci="-", regiao="-",
                              cofre="-", oci_cli="-", topico="-", segredo_gerado="-")
    agente.CONFIGURACAO.write_text(f"DOMINIO={cfg.dominio}\n", encoding="utf-8")
    executor, estado = agente.Executor(), agente.Estado()
    agente.extrair_pacote(executor, imagem, agente.pasta_da_versao(digest))  # o compose e o Caddyfile de dentro da imagem
    # os geradores da própria imagem, como na primeira subida do servidor; as senhas que uma pessoa digita no Vault, aqui
    # aleatórias
    segredos = agente.gerar_segredos(executor, imagem)
    segredos.update({"ADMIN_USERNAME": "admin", "ADMIN_TENANT": "sovereign", "ADMIN_PASSWORD": "Aa1-" + secrets.token_urlsafe(24),
                     "GRAFANA_ADMIN_PASSWORD": secrets.token_urlsafe(24)})
    agente.escrever_segredos(segredos)
    try:
        try:
            agente.subir(executor, cfg, digest)
            agente.garantir_usuario_de_fumaca(executor, cfg, estado, digest, segredos["FUMACA_SENHA"])
            falhas = conferir(agente, executor, cfg, digest, segredos, pasta)
        except agente.ErroDoAgente as exc:
            falhas = [str(exc)]
        if falhas:
            print("FALHOU:\n- " + "\n- ".join(falhas), file=sys.stderr)
            print(agente.compose(executor, digest, cfg, "ps", "-a").saida, file=sys.stderr)
            print(agente.compose(executor, digest, cfg, "logs", "--no-color", "--tail", "60").saida, file=sys.stderr)
            return 1
        print(json.dumps({"imagem": imagem, "teste_de_fumaca": "passou", "metrics_pelo_caddy": 404, "hsts": HSTS,
                          "http": "308 para https", "observabilidade": "só em 127.0.0.1", "repasse_dos_alertas": "ok",
                          "de_fora": {"abertas": PORTAS_PUBLICAS, "fechadas": PORTAS_FECHADAS}}, ensure_ascii=False))
        return 0
    finally:
        agente.compose(executor, digest, cfg, "down", "-v", "--remove-orphans")
        agente.SEGREDOS.unlink(missing_ok=True)


def main(argv: List[str]) -> int:
    if argv[1:] == ["firewall"]:
        sys.stdout.write(firewall_do_cloud_init((RAIZ / "infra" / "oci" / "cloud-init.yaml.tftpl").read_text(encoding="utf-8")))
        return 0
    if len(argv) == 3 and argv[1] == "pilha":
        return pilha(argv[2])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
