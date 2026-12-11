"""Consistência da infraestrutura (Docker, compose, nginx, CI, dependências, segredos), sem precisar do Docker."""

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[2]


def ler(rel):
    return (RAIZ / rel).read_text(encoding="utf-8")


def versionados():
    saida = subprocess.run(["git", "ls-files"], cwd=RAIZ, capture_output=True, text=True)
    if saida.returncode != 0:
        pytest.skip("fora de um repositório git")
    return [RAIZ / p for p in saida.stdout.splitlines() if (RAIZ / p).is_file()]


# ----------------------------------------------------------------------------- compose
def test_compose_so_referencia_arquivos_que_existem():
    compose = yaml.safe_load(ler("docker-compose.yml"))
    for nome, srv in compose["services"].items():
        if "build" in srv and isinstance(srv["build"], str):
            assert (RAIZ / srv["build"] / "Dockerfile").is_file(), nome
        for vol in srv.get("volumes", []):
            origem = vol.split(":")[0]
            if origem.startswith("./"):
                assert (RAIZ / origem).exists() or origem == "./certs", f"{nome}: volume {origem} não existe"
    assert (RAIZ / "Dockerfile").is_file()


def test_compose_nao_tem_segredo_fixo_e_exige_os_obrigatorios():
    texto = ler("docker-compose.yml")
    for obrigatorio in ("JWT_SECRET", "AUDIT_HMAC_KEY", "GOVERNANCA_DSA_KEY", "REDIS_PASSWORD"):
        assert re.search(rf"\$\{{{obrigatorio}:\?", texto), f"{obrigatorio} precisa ser obrigatório (sem valor padrão)"
    assert not re.search(r"(?i)password\s*[:=]\s*[\"']?(admin|changeme|secret|password|contabil_pwd|123)", texto)
    assert "latest" not in texto  # nada de imagem sem versão
    compose = yaml.safe_load(texto)
    assert compose["services"]["vault"]["profiles"] == ["dev"]  # Vault em modo dev nunca sobe por padrão


def test_compose_endurece_os_containers_da_aplicacao():
    api = yaml.safe_load(ler("docker-compose.yml"))["services"]["api"]
    assert "no-new-privileges:true" in api["security_opt"] and api["cap_drop"] == ["ALL"]


def test_compose_filas_do_worker_batem_com_o_roteamento_do_celery():
    from contabil_agente.tarefas import celery_app

    worker = yaml.safe_load(ler("docker-compose.yml"))["services"]["worker-documentos"]["command"]
    assert "-Q" in worker and worker[worker.index("-Q") + 1] == "documentos"
    assert celery_app.conf.task_routes["documentos.*"]["queue"] == "documentos" and celery_app.conf.task_routes["rpa.*"]["queue"] == "rpa"


# ----------------------------------------------------------------------------- Dockerfile
def test_dockerfile_copia_so_o_que_existe_roda_como_nao_root_e_sobe_a_api_certa():
    d = ler("Dockerfile")
    for origem in re.findall(r"^COPY\s+(\S+)\s+\S+", d, re.M):
        assert (RAIZ / origem).exists(), origem
    assert d.startswith("# API") or "FROM python:3.12" in d
    assert re.search(r"^USER app", d, re.M) and "HEALTHCHECK" in d
    assert 'CMD ["uvicorn", "agente_v2.main:app"' in d
    import agente_v2.main as m

    assert hasattr(m, "create_app")  # o alvo do CMD existe (``app`` é criado sob demanda)


def test_dockerignore_deixa_de_fora_segredos_e_dados():
    ign = ler(".dockerignore")
    for item in (".env", "*.db", "certs/", "chaves/", ".git"):
        assert item in ign


# ----------------------------------------------------------------------------- nginx
def test_nginx_exige_certificado_de_cliente_na_porta_mtls_e_nao_repassa_identidade():
    conf = ler("nginx/nginx.conf")
    bloco = conf[conf.index("listen 8443"):]
    assert "ssl_verify_client       on" in bloco and "ssl_client_certificate" in bloco
    assert "TLSv1.2 TLSv1.3" in conf and "SSLv3" not in conf
    publico = conf[:conf.index("listen 8443")]
    assert re.search(r"location = /metrics\s*\{\s*return 404;", publico), "/metrics não pode ficar aberto na porta pública"
    assert (RAIZ / "nginx" / "proxy.inc").is_file()
    proxy = ler("nginx/proxy.inc")
    for cab in ("X-User-ID", "X-Tenant-ID", "X-User-Roles"):
        assert f'proxy_set_header {cab} ""' in proxy


# ----------------------------------------------------------------------------- CI
def test_ci_roda_o_que_existe_e_nao_aponta_para_arquivos_inexistentes():
    ci = yaml.safe_load(ler(".github/workflows/ci.yml"))
    passos = " ".join(str(p.get("run", "")) for j in ci["jobs"].values() for p in j["steps"])
    assert "pytest" in passos and "flake8 agente_v2 contabil_agente" in passos and "docker build" in passos
    for arq in re.findall(r"-r (\S+\.txt)", passos) + ["requirements-dev.txt"]:
        assert (RAIZ / arq).is_file(), arq
    assert not list((RAIZ / ".github" / "workflows").glob("ci-*.yml"))  # os workflows antigos foram embora
    assert "testpaths = agente_v2 contabil_agente" in ler("pytest.ini")


# ----------------------------------------------------------------------------- dependências
MODULO_PARA_PACOTE = {
    "jwt": "PyJWT", "yaml": "PyYAML", "kyber_py": "kyber-py", "dilithium_py": "dilithium-py", "prometheus_client": "prometheus-client",
}


def test_requirements_cobre_tudo_que_o_codigo_importa():
    req = {re.split(r"[<>=\[ ]", linha.strip())[0].lower().replace("_", "-") for linha in ler("requirements.txt").splitlines()
           if linha.strip() and not linha.startswith("#")}
    padrao = set(sys.stdlib_module_names) | {"agente_v2", "contabil_agente"}
    faltando = set()
    for arq in list((RAIZ / "agente_v2").rglob("*.py")) + list((RAIZ / "contabil_agente").rglob("*.py")):
        if "tests" in arq.parts:
            continue
        for n in ast.walk(ast.parse(arq.read_text(encoding="utf-8"))):
            nomes = [a.name.split(".")[0] for a in n.names] if isinstance(n, ast.Import) else (
                [n.module.split(".")[0]] if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module else [])
            for nome in nomes:
                if nome not in padrao and MODULO_PARA_PACOTE.get(nome, nome).lower().replace("_", "-") not in req:
                    faltando.add(nome)
    assert not faltando, f"faltam no requirements.txt: {sorted(faltando)}"


def test_requirements_nao_traz_o_que_foi_removido():
    req = ler("requirements.txt").lower()
    for removido in ("flask", "passlib", "python-jose", "gunicorn", "selenium", "pyautogui", "pywinauto"):
        assert removido not in req


# ----------------------------------------------------------------------------- .env.example
def test_env_example_lista_os_segredos_obrigatorios_e_nao_traz_valores():
    linhas = {l.split("=")[0]: l.split("=", 1)[1] for l in ler(".env.example").splitlines() if "=" in l and not l.startswith("#")}
    for chave in ("JWT_SECRET", "AUDIT_HMAC_KEY", "GOVERNANCA_DSA_KEY", "REDIS_PASSWORD", "ADMIN_USERNAME", "ADMIN_PASSWORD"):
        assert chave in linhas and linhas[chave] == ""
    # toda variável de segredo que o compose exige está no .env.example
    for var in re.findall(r"\$\{([A-Z_]+):\?", ler("docker-compose.yml")):
        assert var in linhas, var


# ----------------------------------------------------------------------------- segredos
PADROES_PROIBIDOS = [
    (r"gsk_[A-Za-z0-9]{20,}", "chave da Groq"),
    (r"sk-[A-Za-z0-9]{30,}", "chave de API estilo OpenAI/DeepSeek"),
    (r"AKIA[0-9A-Z]{16}", "chave da AWS"),
    (r"-----BEGIN (RSA |EC |OPENSSH |)PRIVATE KEY-----", "chave privada"),
    (r"AIza[0-9A-Za-z_\-]{35}", "chave do Google"),
    (r"(?i)(api[_-]?key|secret|password|token)\s*=\s*[\"'][A-Za-z0-9_\-/+]{24,}[\"']", "segredo no código"),
]


def test_nenhum_segredo_versionado():
    achados = []
    for arq in versionados():
        if arq.suffix in (".pdf", ".png", ".jpg", ".db", ".zip", ".ico") or arq.name == "test_infra.py":
            continue
        try:
            texto = arq.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for padrao, nome in PADROES_PROIBIDOS:
            for m in re.finditer(padrao, texto):
                if arq.suffix == ".py" and "tests" in arq.parts:
                    continue  # chaves falsas de teste ("k" * 40 etc.) não casam; cabeçalhos PEM de teste são gerados em tempo de execução
                achados.append(f"{arq.relative_to(RAIZ)}: {nome}")
    assert not achados, achados


def test_nenhum_dado_de_execucao_versionado():
    ruins = [p.relative_to(RAIZ).as_posix() for p in versionados() if p.suffix in (".db", ".sqlite", ".sqlite3", ".jsonl", ".log", ".pem", ".key") or ".db-" in p.name]
    assert not ruins, ruins


def test_licenca_mit_presente():
    assert ler("LICENSE").startswith("MIT License")


def test_lock_cobre_todas_as_dependencias_diretas():
    lock = {re.split(r"==", l.strip())[0].lower().replace("_", "-") for l in ler("requirements.lock").splitlines() if "==" in l}
    diretas = {re.split(r"[<>=\[ ]", l.strip())[0].lower().replace("_", "-") for l in ler("requirements.txt").splitlines()
               if l.strip() and not l.startswith("#")}
    assert diretas <= lock, sorted(diretas - lock)


# ----------------------------------------------------------------------------- observabilidade (Prometheus, Alertmanager, Grafana)
def _metricas_do_codigo():
    """Nomes de métricas definidas em Counter/Histogram/Gauge no código da aplicação (os testes ficam de fora)."""
    nomes = set()
    for arq in list((RAIZ / "agente_v2").rglob("*.py")) + list((RAIZ / "contabil_agente").rglob("*.py")):
        if "tests" in arq.parts:
            continue
        nomes |= set(re.findall(r'(?:Counter|Histogram|Gauge)\(\s*"([a-z_]+)"', arq.read_text(encoding="utf-8")))
    return nomes


def _metricas_usadas(texto):
    return {re.sub(r"_(bucket|sum|count)$", "", m) for m in re.findall(r"\b(agente_[a-z_]+)", texto)}


def test_observabilidade_so_em_perfil_so_na_propria_maquina_e_com_arquivos_que_existem():
    servicos = yaml.safe_load(ler("docker-compose.yml"))["services"]
    for nome in ("prometheus", "alertmanager", "grafana"):
        s = servicos[nome]
        assert s["profiles"] == ["observabilidade"], nome  # não sobe sem pedir
        assert all(p.startswith("127.0.0.1:") for p in s["ports"]), f"{nome}: precisa escutar só em 127.0.0.1"
        assert not s["image"].endswith(":latest") and ":" in s["image"], f"{nome}: imagem sem versão fixa"
        for vol in s.get("volumes", []):
            origem = vol.split(":")[0]
            if origem.startswith("./"):
                assert (RAIZ / origem).exists(), f"{nome}: volume {origem} não existe"
    assert "GF_SECURITY_ADMIN_PASSWORD" in servicos["grafana"]["entrypoint"][2] and "exit 1" in servicos["grafana"]["entrypoint"][2]  # sem senha, não sobe
    assert servicos["grafana"]["environment"]["GF_AUTH_ANONYMOUS_ENABLED"] == "false"


def test_alertas_e_painel_so_usam_metricas_que_o_codigo_expoe():
    expostas = _metricas_do_codigo()
    assert {"agente_http_requisicoes_total", "agente_http_latencia_segundos", "agente_logins_total", "agente_audit_falhas_total"} <= expostas
    import json

    exprs_alertas = " ".join(r["expr"] for g in yaml.safe_load(ler("observabilidade/alertas.yml"))["groups"] for r in g["rules"])
    exprs_painel = " ".join(tg["expr"] for pn in json.loads(ler("observabilidade/grafana/dashboards/sovereign.json"))["panels"] for tg in pn["targets"])
    for origem, texto in (("alertas.yml", exprs_alertas), ("sovereign.json", exprs_painel)):  # só as consultas, não os textos de aviso
        usadas = _metricas_usadas(texto)
        assert usadas, origem
        assert usadas <= expostas, f"{origem} usa métricas que o código não expõe: {sorted(usadas - expostas)}"


def test_cada_alerta_tem_resumo_gravidade_e_nome_unico():
    regras = [r for g in yaml.safe_load(ler("observabilidade/alertas.yml"))["groups"] for r in g["rules"]]
    nomes = [r["alert"] for r in regras]
    assert len(nomes) == len(set(nomes)) >= 6 and {"ApiForaDoAr", "FalhaNaTrilhaDeAuditoria"} <= set(nomes)
    for r in regras:
        assert r["expr"].strip() and r["labels"]["severity"] in ("warning", "critical") and len(r["annotations"]["summary"]) > 10, r["alert"]


def test_prometheus_aponta_para_arquivos_e_servicos_que_existem():
    prom = yaml.safe_load(ler("observabilidade/prometheus.yml"))
    for caminho in prom["rule_files"]:
        assert (RAIZ / "observabilidade" / Path(caminho).name).is_file(), caminho
    servicos = yaml.safe_load(ler("docker-compose.yml"))["services"]
    alvos = {t.split(":")[0] for j in prom["scrape_configs"] for c in j["static_configs"] for t in c["targets"]}
    assert {"api", "alertmanager"} <= alvos and (alvos - {"localhost"}) <= set(servicos)  # todo alvo é um serviço do compose
    assert any("alertmanager:9093" in t for a in prom["alerting"]["alertmanagers"] for c in a["static_configs"] for t in c["targets"])
    assert 'CMD ["uvicorn", "agente_v2.main:app", "--host", "0.0.0.0", "--port", "8000"' in ler("Dockerfile")  # a porta do alvo "api:8000"


def test_painel_do_grafana_e_valido_e_usa_a_fonte_de_dados_provisionada():
    import json

    painel = json.loads(ler("observabilidade/grafana/dashboards/sovereign.json"))
    fonte = yaml.safe_load(ler("observabilidade/grafana/provisioning/datasources/prometheus.yml"))["datasources"][0]
    assert painel["uid"] and painel["title"] and len(painel["panels"]) >= 8 and fonte["uid"] == "prometheus"
    for p in painel["panels"]:
        assert p["targets"] and all(t["expr"].strip() and t["datasource"]["uid"] == fonte["uid"] for t in p["targets"]), p["title"]
    assert len({p["id"] for p in painel["panels"]}) == len(painel["panels"])  # ids únicos


def test_entrada_do_alertmanager_e_sh_com_quebra_de_linha_unix_e_recusa_webhook_inseguro():
    bruto = (RAIZ / "observabilidade" / "entrada.sh").read_bytes()
    assert b"\r" not in bruto and bruto.startswith(b"#!/bin/sh")
    texto = bruto.decode("utf-8")
    assert "https://*" in texto and "exit 1" in texto and "exec /bin/alertmanager" in texto
    assert "webhook_configs" not in ler("observabilidade/alertmanager.yml.modelo").replace("# ", "").split("receivers:")[1]  # só entra se a variável existir


# ----------------------------------------------------------------------------- busca na legislação (RAG)
def test_imagem_leva_os_modelos_e_o_indice_da_legislacao_fora_do_volume_de_dados():
    d = ler("Dockerfile")
    assert "RAG_INDICE=/opt/rag/legislacao.sqlite" in d and "RAG_MODELOS_DIR=/opt/rag/modelos" in d
    # os dois modelos entram na imagem: a indexação só baixa o de embeddings, e sem o cross-encoder a busca padrão fica
    # desligada (foi o que o CI pegou na execução 45913692385)
    assert (d.index("COPY contabil_agente") < d.index("RUN python -m agente_v2.cli baixar-modelos")
            < d.index("python -m agente_v2.cli indexar-legislacao") < d.index("USER app"))
    assert "/opt/rag" not in d.split("chown", 1)[1]  # o usuário da aplicação só lê os modelos e o índice
    assert "contabil_agente/rag" not in ler(".dockerignore")  # o corpus versionado vai para a imagem


def test_ci_constroi_a_imagem_nativa_em_amd64_e_arm64_e_busca_dentro_de_cada_uma():
    texto = ler(".github/workflows/ci.yml")
    imagem = yaml.safe_load(texto)["jobs"]["imagem"]
    pernas = {(m["arquitetura"], m["maquina"]) for m in imagem["strategy"]["matrix"]["include"]}
    # o arm64 é o processador do servidor da demonstração (Ampere A1); cada perna roda numa máquina da própria arquitetura
    assert pernas == {("amd64", "ubuntu-latest"), ("arm64", "ubuntu-24.04-arm")}
    assert imagem["runs-on"] == "${{ matrix.maquina }}" and imagem["strategy"]["fail-fast"] is False
    passos = [str(p.get("run", "")) for p in imagem["steps"]]
    construir = next(p for p in passos if "buildx build" in p)
    assert '--platform "linux/${{ matrix.arquitetura }}"' in construir and "--load" in construir
    juntos = " ".join(passos)
    from contabil_agente.rag import modelos

    # as duas arquiteturas carregam os mesmos arquivos medidos (conferidos pelo SHA-256 dentro da imagem); nenhuma variante
    assert "{{.Architecture}}" in juntos and modelos.EMBEDDINGS.onnx.sha256 in juntos and modelos.RECLASSIFICADOR.onnx.sha256 in juntos
    assert "qint8" not in texto and modelos.RECLASSIFICADOR.onnx.caminho == "onnx/model_quint8_avx2.onnx"
    assert "consultar-legislacao" in juntos and "CLT, art\\. 130" in juntos  # a busca roda dentro da imagem de cada arquitetura
    assert "trivy image" in juntos and "/health" in juntos
    assert "qemu" not in texto.lower()  # nada emulado: a medida e o índice da imagem são do processador de verdade


def test_ci_roda_a_suite_e_o_portao_da_busca_nas_duas_arquiteturas_com_cache_separado():
    testes = yaml.safe_load(ler(".github/workflows/ci.yml"))["jobs"]["testes"]
    pernas = {(m["arquitetura"], m["maquina"]) for m in testes["strategy"]["matrix"]["include"]}
    assert pernas == {("amd64", "ubuntu-latest"), ("arm64", "ubuntu-24.04-arm")} and testes["runs-on"] == "${{ matrix.maquina }}"
    assert testes["strategy"]["fail-fast"] is False
    cache = next(p for p in testes["steps"] if "actions/cache" in str(p.get("uses", "")))
    # o índice de teste é feito com os embeddings de cada processador: o ARM não pode restaurar o índice do x86
    assert cache["with"]["key"].startswith("rag-${{ runner.arch }}-") and cache["with"]["restore-keys"] == "rag-${{ runner.arch }}-"
    assert any("pytest" in str(p.get("run", "")) for p in testes["steps"])  # a suíte inteira, com o test_rag_avaliacao.py
    portao = ler("contabil_agente/tests/test_rag_avaliacao.py")
    assert "{platform.machine()}" in portao.split("GITHUB_STEP_SUMMARY", 1)[1]  # a tabela e a anotação dizem o processador


def test_ci_guarda_os_modelos_em_cache_e_confere_a_busca_dentro_da_imagem():
    ci = ler(".github/workflows/ci.yml")
    assert "~/.cache/sovereign-accounting-agent" in ci and "hashFiles('contabil_agente/rag/**')" in ci
    assert "/api/v1/legislacao/consultar" in ci and "agente_rag_buscas_total" in ci


def test_corpus_da_legislacao_versionado_tem_todas_as_fontes_do_manifesto():
    fontes = yaml.safe_load(ler("contabil_agente/rag/corpus/fontes.yaml"))["fontes"]
    for fonte in fontes:
        assert (RAIZ / "contabil_agente" / "rag" / "corpus" / f"{fonte['id']}.json").is_file(), fonte["id"]


# ----------------------------------------------------------------------------- nuvem (infra/oci, Oracle Always Free)
def _chaves_do_templatefile(texto):
    """Os nomes passados ao templatefile do cloud-init (o bloco entre ``templatefile(`` e ``}))``)."""
    inicio = texto.index("cloud-init.yaml.tftpl")
    return set(re.findall(r"^\s+([a-z_]+)\s+=", texto[inicio:texto.index("})", inicio)], re.M))


_EXPRESSAO_DO_MODELO = r"\$\{(?:indent\((\d+), ([a-z_]+)\)|([a-z_]+))\}"


def _cloud_init_gerado():
    modelo = ler("infra/oci/cloud-init.yaml.tftpl")
    # só ${nome} e ${indent(N, nome)}, sem diretiva nem escape: assim esta leitura dá o mesmo que o templatefile
    assert "%{" not in modelo and "$${" not in modelo
    assert len(re.findall(r"\$\{", modelo)) == len(re.findall(_EXPRESSAO_DO_MODELO, modelo))
    nomes = {m.group(2) or m.group(3) for m in re.finditer(_EXPRESSAO_DO_MODELO, modelo)}
    valores = {n: f"exemplo-{n}" for n in nomes}
    valores["agente"] = ler("infra/oci/servidor/agente.py")  # o arquivo de verdade, como o servidor.tf passa

    def trocar(m):
        if m.group(1):  # indent() do Terraform: espaços no começo de toda linha menos a primeira
            return ("\n" + " " * int(m.group(1))).join(valores[m.group(2)].split("\n"))
        return valores[m.group(3)]

    return nomes, re.sub(_EXPRESSAO_DO_MODELO, trocar, modelo)


def test_cloud_init_usa_exatamente_as_variaveis_que_o_terraform_passa():
    nomes, _ = _cloud_init_gerado()
    assert nomes == _chaves_do_templatefile(ler("infra/oci/servidor.tf"))
    assert nomes == _chaves_do_templatefile(ler("infra/oci/testes/cloud-init/main.tf"))  # o exemplo que o CI confere


def test_cloud_init_endurece_o_ssh_e_instala_ferramentas_conferidas():
    _, gerado = _cloud_init_gerado()
    assert gerado.startswith("#cloud-config\n")
    config = yaml.safe_load(gerado)
    arquivos = {a["path"]: a for a in config["write_files"]}
    ssh = arquivos["/etc/ssh/sshd_config.d/90-sovereign.conf"]["content"]
    for linha in ("PasswordAuthentication no", "KbdInteractiveAuthentication no", "PermitRootLogin no"):
        assert linha in ssh.splitlines()
    docker = json.loads(arquivos["/etc/docker/daemon.json"]["content"])
    assert docker["data-root"].startswith("/var/lib/sovereign/") and docker["no-new-privileges"] is True
    # o Docker não sobe sem o disco de dados: sem a linha do fstab, o RequiresMountsFor sozinho deixaria passar
    unidade = arquivos["/etc/systemd/system/docker.service.d/10-disco-de-dados.conf"]["content"].splitlines()
    assert "RequiresMountsFor=/var/lib/sovereign" in unidade and "AssertPathIsMountPoint=/var/lib/sovereign" in unidade
    ferramentas = arquivos["/usr/local/sbin/sovereign-instalar-ferramentas"]["content"]
    assert "fpr:::::::::9DC858229FC7DD38854AE2D88D81803C0EBFCD88:" in ferramentas  # a chave do repositório do Docker
    assert re.search(r'echo "[0-9a-f]{64}  /tmp/cosign" \| sha256sum -c', ferramentas)  # cosign de versão fixa
    assert ferramentas.index("mountpoint -q /var/lib/sovereign") < ferramentas.index("apt-get install")  # sem disco, não instala
    disco = arquivos["/usr/local/sbin/sovereign-preparar-disco"]["content"]
    assert "if ! blkid" in disco and disco.index("if ! blkid") < disco.index("mkfs.ext4")  # só formata disco vazio
    config_da_implantacao = arquivos["/etc/sovereign/implantacao.env"]["content"]
    assert not re.search(r"(?i)(senha|password|secret|token|chave)\s*=", config_da_implantacao)  # sem segredo
    assert re.search(r"^OCI_CLI=ghcr\.io/oracle/oci-cli:\d{8}@sha256:[0-9a-f]{64}$", config_da_implantacao, re.M)
    # um script só, que para no primeiro erro: disco montado, firewall dos contêineres gravado e só então o Docker
    assert [p if isinstance(p, str) else " ".join(p) for p in config["runcmd"]] == ["/usr/local/sbin/sovereign-preparar"]
    preparar = arquivos["/usr/local/sbin/sovereign-preparar"]["content"]
    ordem = ["set -euo pipefail", "sovereign-preparar-disco", "sovereign-firewall-conteineres\n", "sovereign-instalar-ferramentas",
             "systemctl enable --now docker", "sovereign-firewall-conteineres --conferir"]
    posicoes = [preparar.index(passo) for passo in ordem]
    assert posicoes == sorted(posicoes), ordem


def test_cloud_init_instala_o_agente_de_implantacao_e_o_roda_a_cada_5_minutos():
    _, gerado = _cloud_init_gerado()
    config = yaml.safe_load(gerado)
    arquivos = {a["path"]: a for a in config["write_files"]}
    # o agente que o servidor roda é, byte a byte, o arquivo testado em test_implantacao_agente.py
    assert arquivos["/usr/local/lib/sovereign/agente.py"]["content"] == ler("infra/oci/servidor/agente.py")
    servico = arquivos["/etc/systemd/system/sovereign-implantar.service"]["content"].splitlines()
    assert "ExecStart=/usr/bin/python3 /usr/local/lib/sovereign/agente.py" in servico and "Requires=docker.service" in servico
    temporizador = arquivos["/etc/systemd/system/sovereign-implantar.timer"]["content"].splitlines()
    assert "OnUnitInactiveSec=5min" in temporizador and "WantedBy=timers.target" in temporizador
    preparar = arquivos["/usr/local/sbin/sovereign-preparar"]["content"]
    assert preparar.index("systemctl enable --now docker") < preparar.index("systemctl enable --now sovereign-implantar.timer")
    # o repasse dos alertas do Alertmanager para o Notifications: o mesmo agente, com "alertas", a cada minuto
    repasse = arquivos["/etc/systemd/system/sovereign-alertas.service"]["content"].splitlines()
    assert "ExecStart=/usr/bin/python3 /usr/local/lib/sovereign/agente.py alertas" in repasse
    assert "OnUnitInactiveSec=1min" in arquivos["/etc/systemd/system/sovereign-alertas.timer"]["content"].splitlines()
    assert "systemctl enable --now sovereign-implantar.timer sovereign-alertas.timer" in preparar
    # o netfilter-persistent reaplicado apaga as regras do Docker: o Docker reinicia junto e depois dele
    depois = arquivos["/etc/systemd/system/docker.service.d/20-depois-do-firewall.conf"]["content"].splitlines()
    assert "PartOf=netfilter-persistent.service" in depois and "After=netfilter-persistent.service" in depois
    configuracao = arquivos["/etc/sovereign/implantacao.env"]["content"]
    for chave in ("DOMINIO", "IMAGEM", "IDENTIDADE_DO_CI", "EMISSOR_DO_CI", "REGIAO", "COFRE", "SEGREDO_GERADO", "TOPICO", "OCI_CLI"):
        assert re.search(rf"^{chave}=\S+$", configuracao, re.M), chave  # tudo o que Configuracao.ler() exige


def test_alertas_so_pelo_notifications_sem_email_delivery_nem_registros_que_o_duckdns_nao_tem():
    textos = "\n".join(p.read_text(encoding="utf-8") for p in (RAIZ / "infra" / "oci").rglob("*.tf"))
    textos += ler("infra/oci/testes/infra.tftest.hcl")
    # o DuckDNS só tem A, AAAA e TXT: nada de remetente próprio (DKIM, SPF, DMARC), CAA nem SMTP
    for proibido in ("oci_email_", "smtp", "dkim", "dmarc", "v=spf1", "caa", "registros_de_dns", "alertas-email"):
        assert proibido not in textos.lower(), proibido
    # quem repassa é o agente do servidor: o Alertmanager não manda e-mail nem webhook sozinho
    modelo = ler("observabilidade/alertmanager.yml.modelo")
    assert "email_configs" not in modelo and "webhook_configs" not in modelo
    assert "ALERTA_WEBHOOK_URL" not in ler("implantacao/compose.yml")


def test_cloud_init_cabe_no_limite_de_metadados_da_oracle():
    import base64
    import gzip

    _, gerado = _cloud_init_gerado()
    # o servidor.tf manda base64gzip(...): os metadados da instância somam no máximo 32 mil bytes, com a chave SSH junto
    assert len(base64.b64encode(gzip.compress(gerado.encode("utf-8")))) < 28_000


def test_cloud_init_impede_os_conteineres_de_chegar_aos_metadados_sem_mexer_no_firewall_da_imagem():
    _, gerado = _cloud_init_gerado()
    config = yaml.safe_load(gerado)
    assert "iptables-persistent" in config["packages"]
    firewall = {a["path"]: a for a in config["write_files"]}["/usr/local/sbin/sovereign-firewall-conteineres"]["content"]
    regras = [linha.strip() for linha in firewall.splitlines() if linha.strip().startswith("iptables -A DOCKER-USER")]
    # o DNS do 169.254.169.254 passa; todo o resto de 169.254.0.0/16 (os metadados, a identidade da instância) é recusado
    assert regras == [
        "iptables -A DOCKER-USER -d 169.254.169.254/32 -p udp -m udp --dport 53 -j RETURN",
        "iptables -A DOCKER-USER -d 169.254.169.254/32 -p tcp -m tcp --dport 53 -j RETURN",
        "iptables -A DOCKER-USER -d 169.254.0.0/16 -j REJECT --reject-with icmp-port-unreachable",
        "iptables -A DOCKER-USER -j RETURN",
    ]
    # só a cadeia dos contêineres: nada de INPUT, OUTPUT ou FORWARD da imagem, nem flush geral
    assert not re.search(r"iptables (-[AIDF]|--flush) (INPUT|OUTPUT|FORWARD)\b", firewall) and "iptables -F\n" not in firewall
    # grava no rules.v4 só com o Docker parado (senão salvaria as regras dele), e o --conferir falha se a regra sumir
    gravar = firewall[firewall.index("--gravar)"):]
    assert gravar.index("systemctl is-active --quiet docker") < gravar.index("netfilter-persistent save")
    assert "iptables -C DOCKER-USER -d 169.254.0.0/16 -j REJECT" in firewall


def test_scripts_do_cloud_init_passam_no_bash_n(tmp_path):
    import shutil

    bash = shutil.which("bash")
    if not bash:
        pytest.skip("sem bash nesta máquina (o CI roda o shellcheck)")
    _, gerado = _cloud_init_gerado()
    scripts = [a for a in yaml.safe_load(gerado)["write_files"] if a["content"].startswith("#!/bin/bash")]
    assert scripts
    for a in scripts:
        arquivo = tmp_path / Path(a["path"]).name
        arquivo.write_bytes(a["content"].encode("utf-8"))
        r = subprocess.run([bash, "-n", str(arquivo)], capture_output=True, text=True)
        assert r.returncode == 0, (a["path"], r.stderr)
        assert a["content"].splitlines()[1:2] and "set -euo pipefail" in a["content"], a["path"]
    testes = sorted((RAIZ / "infra" / "oci" / "testes").glob("*.sh"))  # os testes de rede que o CI roda como root
    assert {t.name for t in testes} >= {"firewall.sh", "implantacao_e2e.sh", "rede-de-teste.sh"}
    for teste in testes:
        r = subprocess.run([bash, "-n", str(teste)], capture_output=True, text=True)
        assert r.returncode == 0 and b"\r" not in teste.read_bytes(), (teste.name, r.stderr)


def test_terraform_sem_estado_sem_credencial_e_com_o_provedor_fixado():
    assert not [p for p in versionados() if p.suffix in (".tfstate", ".tfplan") or ".terraform" in p.parts]
    lock = ler("infra/oci/.terraform.lock.hcl")
    fixados = re.findall(r'source\s*=\s*"([^"]+)"\s*\n\s*version\s*=\s*"= ([0-9.]+)"', ler("infra/oci/versions.tf"))
    assert {fonte for fonte, _ in fixados} == {"oracle/oci", "hashicorp/time"}
    for fonte, versao in fixados:  # cada provedor numa versão exata, com o SHA-256 de todas as plataformas no lock
        bloco = lock[lock.index(f'provider "registry.terraform.io/{fonte}"'):]
        bloco = bloco[:bloco.index("\n}\n")]
        assert f'version     = "{versao}"' in bloco and bloco.count("zh:") >= 5, fonte
        # o h1 (o pacote instalado) de cada plataforma que roda o Terraform: sem o do Linux, o validate do CI recusava o
        # provedor ("does not match any of the checksums recorded in the dependency lock file", run 46936039340)
        assert bloco.count('"h1:') >= 5, f"{fonte}: rode terraform providers lock com linux_amd64, linux_arm64, windows_amd64, darwin_amd64 e darwin_arm64"
    textos = " ".join(p.read_text(encoding="utf-8") for p in (RAIZ / "infra" / "oci").rglob("*.tf"))
    for proibido in ("private_key", "fingerprint", "user_ocid", "auth = \"ApiKey\"", "config_file_profile"):
        assert proibido not in textos, proibido  # o Resource Manager autentica; nenhuma chave da nuvem na configuração
    ci = ler(".github/workflows/ci.yml")
    assert "OCI_" not in ci and "secrets.OCI" not in ci  # o GitHub não tem credencial da Oracle


def test_ci_confere_a_infra_sem_falar_com_a_oracle():
    ci = yaml.safe_load(ler(".github/workflows/ci.yml"))
    infra = ci["jobs"]["infra"]
    passos = " ".join(str(p.get("run", "")) for p in infra["steps"])
    for esperado in ("terraform-1.5.7 validate", "terraform-1.5.7 fmt -check", "terraform-1.17.2 test -test-directory=testes",
                     "tflint --format compact", "checkov -d . --framework terraform", "cloud-init schema", "shellcheck"):
        assert esperado in passos, esperado
    assert "sha256sum -c" in passos  # as ferramentas baixadas são conferidas
    # o SHA256SUMS do Terraform vale só com a assinatura da chave da HashiCorp (impressão digital de hashicorp.com/security)
    assert "C874011F0AB405110D02105534365D9472D7468F" in passos and "VALIDSIG" in passos and "SHA256SUMS.72D7468F.sig" in passos
    assert "plan" not in re.findall(r"terraform-[0-9.]+ (\w+)", passos)  # plano só no Resource Manager, revisado antes do apply
    # o firewall do cloud-init é testado no runner contra regras equivalentes às da imagem, e é o último passo do job
    ultimo = infra["steps"][-1]["run"]
    assert ultimo.startswith("sudo bash testes/firewall.sh") and "sovereign-firewall-conteineres" in ultimo
    assert '"$GITHUB_WORKSPACE"/infra/oci/testes/*.sh' in passos.split("shellcheck", 1)[1]  # os testes de rede também


# ----------------------------------------------------------------------------- pacote de execução (implantacao/)
def test_pilha_de_producao_so_o_caddy_recebe_da_internet_e_as_imagens_sao_fixadas():
    servicos = yaml.safe_load(ler("implantacao/compose.yml"))["services"]
    assert set(servicos) == {"caddy", "api", "worker-documentos", "redis", "prometheus", "alertmanager", "grafana"}
    for nome, s in servicos.items():  # da internet só o Caddy, em 80 e 443; o resto, no máximo em 127.0.0.1
        portas = s.get("ports", [])
        assert portas == ["80:80", "443:443"] if nome == "caddy" else all(p.startswith("127.0.0.1:") for p in portas), nome
    assert servicos["api"]["image"].startswith("${IMAGEM_DA_APLICACAO:?")  # a da aplicação vem do agente, por digest
    for nome in ("caddy", "redis", "prometheus", "alertmanager", "grafana"):
        assert re.fullmatch(r"[a-z/]+:[\w.-]+@sha256:[0-9a-f]{64}", servicos[nome]["image"]), nome
    dev = yaml.safe_load(ler("docker-compose.yml"))["services"]
    for nome in ("prometheus", "alertmanager", "grafana"):  # as mesmas versões que o job de observabilidade testa
        assert servicos[nome]["image"].split("@")[0] == dev[nome]["image"], nome


def test_pilha_de_producao_endurecida_e_sem_segredo_na_linha_de_comando():
    servicos = yaml.safe_load(ler("implantacao/compose.yml"))["services"]
    for nome, s in servicos.items():
        assert "no-new-privileges:true" in s["security_opt"] and s["cap_drop"] == ["ALL"], nome
    assert servicos["caddy"]["cap_add"] == ["NET_BIND_SERVICE"]
    # o IP do cliente que o Caddy repassa só é aceito vindo do próprio Caddy (o limite de login é por IP)
    assert servicos["caddy"]["networks"]["interna"]["ipv4_address"] == servicos["api"]["environment"]["FORWARDED_ALLOW_IPS"]
    assert servicos["api"]["environment"]["HTTPS_ONLY"] == "1"
    # a aplicação recebe só os segredos que usa, um por um; nenhum serviço recebe o arquivo inteiro
    assert all("env_file" not in s for s in servicos.values())
    segredos_da_app = {n for n, v in servicos["api"]["environment"].items() if str(v).startswith("${")}
    assert segredos_da_app == {"JWT_SECRET", "AUDIT_HMAC_KEY", "GOVERNANCA_DSA_KEY", "ADMIN_USERNAME", "ADMIN_PASSWORD",
                               "ADMIN_TENANT", "GROQ_API_KEY"}
    assert servicos["worker-documentos"]["environment"] == servicos["api"]["environment"]
    redis = json.dumps(servicos["redis"])
    assert "--requirepass" not in redis and "REDISCLI_AUTH" in redis and servicos["redis"]["user"] == "redis"
    assert servicos["grafana"]["environment"]["GF_AUTH_ANONYMOUS_ENABLED"] == "false"
    for nome, s in servicos.items():  # o que o compose monta existe no pacote (implantacao/ e observabilidade/ na imagem)
        for volume in s.get("volumes", []):
            origem = volume.split(":")[0]
            if origem.startswith("./"):
                assert (RAIZ / "implantacao" / origem[2:]).exists() or (RAIZ / origem[2:]).exists(), (nome, origem)


def test_caddy_so_https_com_hsts_sem_admin_e_sem_metrics_nem_identidade_do_cliente():
    caddy = ler("implantacao/Caddyfile")
    assert "{$DOMINIO} {" in caddy and "protocols h1 h2" in caddy and "admin off" in caddy
    assert int(re.search(r'Strict-Transport-Security "max-age=(\d+)', caddy).group(1)) >= 31536000
    assert "respond /metrics 404" in caddy and "reverse_proxy api:8000" in caddy
    for cabecalho in ("X-User-ID", "X-Tenant-ID", "X-User-Roles"):
        assert f"header_up -{cabecalho}" in caddy


def test_imagem_leva_o_pacote_de_execucao_assinado_junto_com_o_codigo():
    d = ler("Dockerfile")
    assert "COPY implantacao /opt/implantacao" in d and "COPY observabilidade /opt/implantacao/observabilidade" in d
    assert d.index("COPY implantacao") < d.index("USER app") and "/opt/implantacao" not in d.split("chown", 1)[1]
    assert 'LABEL org.opencontainers.image.source="https://github.com/matheusStark25/sovereign-accounting-agent"' in d
    assert "implantacao" not in ler(".dockerignore")


def test_pilha_de_producao_so_usa_variaveis_que_o_agente_entrega():
    import importlib.util

    # nome próprio: o test_implantacao_agente.py registra o dele como "agente_implantacao"
    spec = importlib.util.spec_from_file_location("agente_implantacao_variaveis", RAIZ / "infra" / "oci" / "servidor" / "agente.py")
    agente = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = agente  # o dataclass do agente procura o próprio módulo
    spec.loader.exec_module(agente)
    compose = ler("implantacao/compose.yml")
    usadas = re.findall(r"(?<!\$)\$\{([A-Z_]+)(:?[?-])?", compose)
    # o que o agente grava no arquivo de segredos (montar_segredos), o DOMINIO da configuração e a imagem pelo digest
    entregues = (set(agente.DIGITADOS_OBRIGATORIOS.values()) | set(agente.DIGITADOS_OPCIONAIS.values())
                 | set(agente.CAMPOS_GERADOS) | {"ADMIN_USERNAME", "ADMIN_TENANT", "DOMINIO", "IMAGEM_DA_APLICACAO"})
    assert {nome for nome, _ in usadas} <= entregues
    for nome, modo in usadas:  # obrigatória falha na subida em vez de virar vazio; só a opcional do agente tem padrão
        assert modo == (":-" if nome in agente.DIGITADOS_OPCIONAIS.values() else ":?"), nome


# ----------------------------------------------------------------------------- implantação de ponta a ponta no CI
def _e2e():
    import importlib.util

    spec = importlib.util.spec_from_file_location("implantacao_e2e", RAIZ / "infra" / "oci" / "testes" / "implantacao_e2e.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_ci_implanta_de_ponta_a_ponta_a_mesma_imagem_testada_nas_duas_arquiteturas():
    imagem = yaml.safe_load(ler(".github/workflows/ci.yml"))["jobs"]["imagem"]
    passos = [str(p.get("run", "")) for p in imagem["steps"]]

    def indice(trecho):
        return next(i for i, p in enumerate(passos) if trecho in p)

    e2e = indice("sudo bash infra/oci/testes/implantacao_e2e.sh localhost:5000/sovereign-accounting-agent")
    # a imagem que passou pela busca, pelo /health e pelo trivy, em cada perna da matriz (a arm64 é a do servidor), em
    # pull request também; nada de construir outra
    assert indice("buildx build") < indice("consultar-legislacao") < indice("/health") < indice("trivy image") < e2e
    assert "if" not in imagem["steps"][e2e] and imagem["steps"][e2e]["timeout-minutes"] <= 30
    roteiro = passos[e2e]
    assert "docker tag sovereign-accounting-agent:ci localhost:5000/sovereign-accounting-agent:teste" in roteiro
    assert "build" not in re.findall(r"docker (\w+)", roteiro)
    assert re.search(r"registry:[\d.]+@sha256:[0-9a-f]{64}", roteiro) and "-p 127.0.0.1:5000:5000" in roteiro
    # o contêiner do passo do /health sai antes: a pilha de produção não pode ter nada na porta 8000
    assert "docker rm -f api" in passos[indice("/health")]
    anotacao = next(p for p in imagem["steps"] if "implantacao.log" in str(p.get("run", "")) and p.get("if") == "failure()")
    assert "::error title=implantação de ponta a ponta falhou" in anotacao["run"]


def test_e2e_monta_o_servidor_em_volta_da_pilha_e_o_controle_vem_antes_do_firewall():
    linhas = [linha.strip() for linha in ler("infra/oci/testes/implantacao_e2e.sh").splitlines()
              if linha.strip() and not linha.strip().startswith("#")]

    def posicao(trecho):
        return next(i for i, linha in enumerate(linhas) if trecho in linha)

    # sem o controle (o contêiner chega aos metadados antes do firewall), o "não alcança" do teste de fumaça poderia passar
    # por acaso; as regras da imagem da Oracle e o firewall do cloud-init valem antes de a pilha subir
    ordem = ["set -euo pipefail", '"$pasta/rede-de-teste.sh"', 'implantacao_e2e.py" firewall', "metadados_falsos",
             "rede_a_parte internet net", "wget -q -T 5 -O - http://169.254.169.254/", "regras_da_imagem_da_oracle",
             '"$firewall" --aplicar', 'implantacao_e2e.py" pilha']
    posicoes = [posicao(trecho) for trecho in ordem]
    assert posicoes == sorted(posicoes), ordem
    e2e = _e2e()
    assert f"rede_a_parte internet net {e2e.SERVIDOR_VISTO_DE_FORA} " in linhas[posicao("rede_a_parte internet net")]


def test_e2e_usa_o_firewall_que_o_cloud_init_grava_e_confere_o_que_a_pilha_promete():
    e2e = _e2e()
    _, gerado = _cloud_init_gerado()
    gravado = {a["path"]: a for a in yaml.safe_load(gerado)["write_files"]}[e2e.FIREWALL]["content"]
    assert e2e.firewall_do_cloud_init(ler("infra/oci/cloud-init.yaml.tftpl")) == gravado
    servicos = yaml.safe_load(ler("implantacao/compose.yml"))["services"]
    # de fora: abertas só as do Caddy; fechadas a API, o Redis e todas as que a observabilidade publica em 127.0.0.1
    assert [int(p.split(":")[0]) for p in servicos["caddy"]["ports"]] == list(e2e.PORTAS_PUBLICAS)
    locais = {int(p.split(":")[1]) for s in servicos.values() for p in s.get("ports", []) if p.startswith("127.0.0.1:")}
    assert locais | {8000, 6379} == set(e2e.PORTAS_FECHADAS)
    assert f'Strict-Transport-Security "{e2e.HSTS}"' in ler("implantacao/Caddyfile")
    # o teste de fumaça que decide a volta para a versão anterior no servidor é o mesmo que roda aqui, e o repasse dos
    # alertas roda contra o Alertmanager de verdade (alerta posto e resolvido)
    harness = ler("infra/oci/testes/implantacao_e2e.py")
    assert "agente.teste_de_fumaca(" in harness and harness.count("agente.repassar_alertas(estado, avisos)") == 2



# ----------------------------------------------------------------------------- vigia externo da demonstração
def test_vigia_externo_confere_o_health_e_o_certificado_sem_segredo_nem_permissao():
    texto = ler(".github/workflows/vigia.yml")
    vigia = yaml.safe_load(texto)
    gatilhos = vigia.get("on", vigia.get(True))  # o YAML 1.1 lê a chave "on" como True
    assert [g["cron"] for g in gatilhos["schedule"]] == ["7,22,37,52 * * * *"] and "workflow_dispatch" in gatilhos
    assert vigia["permissions"] == {} and "secrets." not in texto and "actions/checkout" not in texto
    job = vigia["jobs"]["health"]
    assert job["if"] == "vars.URL_DA_DEMO != ''"  # sem o endereço configurado, nem roda
    passo = job["steps"][0]
    assert passo["env"]["URL"] == "${{ vars.URL_DA_DEMO }}" and "${{" not in passo["run"]  # a variável entra pelo ambiente
    assert '"$URL/health"' in passo["run"] and "-checkend $((14 * 24 * 3600))" in passo["run"]
    for leia_me in ("README.md", "README.pt-BR.md"):  # o aviso dos 60 dias sem atividade
        assert "`vigia.yml`" in ler(leia_me) and "60" in ler(leia_me).split("`vigia.yml`", 1)[1][:600], leia_me


# ----------------------------------------------------------------------------- publicação no GHCR (imagem assinada)
def test_publicacao_so_em_push_na_main_depois_de_tudo_verde_com_permissao_so_no_job_que_publica():
    ci = yaml.safe_load(ler(".github/workflows/ci.yml"))
    assert ci["permissions"] == {"contents": "read"}  # o workflow inteiro só lê
    publicar = ci["jobs"]["publicar"]
    na_main = "github.event_name == 'push' && github.ref == 'refs/heads/main'"
    assert publicar["if"] == na_main  # pull request nunca publica
    assert set(publicar["needs"]) == set(ci["jobs"]) - {"publicar"}  # só depois de todos os outros jobs verdes
    assert publicar["permissions"] == {"contents": "read", "packages": "write", "id-token": "write"}
    assert [nome for nome, job in ci["jobs"].items() if "permissions" in job] == ["publicar"]  # escrita só aqui


def test_publicacao_sobe_a_imagem_testada_assina_o_indice_e_so_depois_move_a_tag_main():
    ci = yaml.safe_load(ler(".github/workflows/ci.yml"))
    na_main = "github.event_name == 'push' && github.ref == 'refs/heads/main'"
    # a imagem que passou pelo trivy e pela implantação de ponta a ponta é guardada como artefato, só em push na main; o
    # publicar não constrói nada
    passos = ci["jobs"]["imagem"]["steps"]
    trivy = max(i for i, p in enumerate(passos) if "trivy image" in str(p.get("run", "")))
    e2e = next(i for i, p in enumerate(passos) if "implantacao_e2e.sh" in str(p.get("run", "")))
    salvar = next(i for i, p in enumerate(passos) if "docker save sovereign-accounting-agent:ci" in str(p.get("run", "")))
    enviar = next(i for i, p in enumerate(passos) if str(p.get("uses", "")).startswith("actions/upload-artifact"))
    assert trivy < e2e < salvar < enviar and passos[salvar]["if"] == passos[enviar]["if"] == na_main
    roteiro = " ".join(str(p.get("run", "")) for p in ci["jobs"]["publicar"]["steps"])
    assert "build" not in re.findall(r"docker (\w+)", roteiro)
    assert re.search(r'echo "[0-9a-f]{64}  cosign" \| sha256sum -c', roteiro)  # cosign de versão fixa
    assinar = roteiro.index('cosign sign --yes "${repo}@${digest}"')  # assina o índice pelo digest, nunca pela tag
    conferir = roteiro.index('cosign verify --certificate-identity "$identidade" --certificate-oidc-issuer "$emissor"')
    mover = roteiro.index('"docker://${repo}:main"')
    assert assinar < conferir < mover  # a tag main só aponta para um índice já assinado e conferido
    assert "--preserve-digests" in roteiro and 'imagetools inspect "${repo}:main"' in roteiro  # e é o mesmo digest
    assert 'identidade="https://github.com/${GITHUB_REPOSITORY}/.github/workflows/ci.yml@refs/heads/main"' in roteiro
    assert 'emissor="https://token.actions.githubusercontent.com"' in roteiro
    # o servidor exige a mesma identidade (variável do Terraform) e a mesma imagem
    variaveis = ler("infra/oci/variables.tf")
    assert re.search(r'default\s+=\s+"https://github\.com/matheusStark25/sovereign-accounting-agent/\.github/workflows/ci\.yml@refs/heads/main"', variaveis)
    assert re.search(r'default\s+=\s+"ghcr\.io/matheusstark25/sovereign-accounting-agent"', variaveis)


def test_nenhum_log_de_acesso_guarda_o_ip_de_quem_chama():
    # a política de privacidade do conector diz que o IP não fica guardado: nem o Caddy nem a API gravam log de acesso
    caddy = [linha.split("#")[0].strip() for linha in (RAIZ / "implantacao" / "Caddyfile").read_text(encoding="utf-8").splitlines()]
    assert not any(linha == "log" or linha.startswith("log ") or linha.startswith("log{") for linha in caddy)
    comando = next(linha for linha in (RAIZ / "Dockerfile").read_text(encoding="utf-8").splitlines() if linha.startswith("CMD"))
    assert "uvicorn" in comando and '"--no-access-log"' in comando
