"""Agente de implantação do servidor da demonstração (infra/oci/servidor/agente.py), com um executor falso no lugar do
Docker, do cosign, da OCI CLI, do iptables e do curl: cada caminho da rodada é conferido sem servidor nenhum."""

import base64
import importlib.util
import json
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("agente_implantacao", RAIZ / "infra" / "oci" / "servidor" / "agente.py")
agente = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = agente
_spec.loader.exec_module(agente)

D1 = "sha256:" + "1" * 64
D2 = "sha256:" + "2" * 64
SENHA_ADMIN = "Senha-do-Admin-2026!"
GROQ = "gsk_chave_de_teste_da_demonstracao"


@pytest.fixture
def pastas(tmp_path, monkeypatch):
    monkeypatch.setattr(agente, "SEGREDOS", tmp_path / "run" / "segredos.env")
    monkeypatch.setattr(agente, "ESTADO", tmp_path / "estado.json")
    monkeypatch.setattr(agente, "VERSOES", tmp_path / "versoes")
    monkeypatch.setattr(agente, "CONFIGURACAO", tmp_path / "implantacao.env")
    monkeypatch.setattr(agente, "ALERTAS", tmp_path / "alertas.json")
    return tmp_path


CFG = agente.Configuracao(
    dominio="demo.example.com", imagem="ghcr.io/example/sovereign-accounting-agent",
    identidade_do_ci="https://github.com/example/sovereign-accounting-agent/.github/workflows/ci.yml@refs/heads/main",
    emissor_do_ci="https://token.actions.githubusercontent.com", regiao="us-ashburn-1", cofre="ocid1.vault.oc1..cofre",
    oci_cli="ghcr.io/oracle/oci-cli:20261111@sha256:" + "a" * 64, topico="ocid1.onstopic.oc1..topico",
    segredo_gerado="ocid1.vaultsecret.oc1..gerados",
)


class Falso:
    """Executor falso: responde como o servidor responderia e guarda cada chamada (comando, entrada e ambiente)."""

    def __init__(self, segredos=None):
        self.chamadas = []
        self.segredos = {"app-segredos-gerados": "PENDENTE", "admin-senha": SENHA_ADMIN, "groq-api-key": "PENDENTE"}
        self.segredos.update(segredos or {})
        self.disco = True
        self.regra_dos_metadados = True
        self.salto_do_forward = True
        self.assinatura = True
        self.no_ar = None
        self.quebradas = set()  # versões que sobem mas falham no teste de fumaça
        self.metadados_alcancaveis = False
        self.dns = True
        self.avisos = []
        self.gerados = 0
        self.pacote = {}  # arquivos a mais no pacote da imagem (/opt/implantacao)
        self.respostas = {}  # caminho -> resposta JSON de verificações a mais

    # quantos comandos de um tipo foram chamados
    def contar(self, *prefixo):
        return sum(1 for args, _, _ in self.chamadas if args[:len(prefixo)] == list(prefixo))

    def ups(self):
        return [env.get("IMAGEM_DA_APLICACAO") for args, _, env in self.chamadas if args[:2] == ["docker", "compose"] and "up" in args]

    def rodar(self, args, entrada=None, env=None, tempo=600):
        args = list(args)
        self.chamadas.append((args, entrada, dict(env or {})))
        R = agente.Resultado
        if args[:2] == ["mountpoint", "-q"]:
            return R(0 if self.disco else 1)
        if args[0] == agente.FIREWALL:
            if args[1:] == ["--aplicar"]:
                self.regra_dos_metadados = True
            return R(0 if self.regra_dos_metadados else 1)
        if args[:3] == ["iptables", "-C", "FORWARD"]:
            return R(0 if self.salto_do_forward else 1)
        if args[:3] == ["systemctl", "restart", "docker"]:
            self.salto_do_forward = True
            return R(0)
        if args[:2] == ["cosign", "verify"]:
            return R(0 if self.assinatura else 1, "", "" if self.assinatura else "no matching signatures")
        if args[:2] == ["docker", "run"] and CFG.oci_cli in args:
            return self._oci(args[args.index(CFG.oci_cli) + 1:], args)
        if args[:2] == ["docker", "run"] and "agente_v2.cli" in args:
            self.gerados += 1
            if "gerar-chave-governanca" in args:
                return R(0, 'Guarde no Vault:\nGOVERNANCA_DSA_KEY={"pub": "AAA", "priv": "BBB"}\n')
            return R(0, f"segredo-aleatorio-{self.gerados}\n")
        if args[:2] == ["docker", "pull"]:
            return R(0)
        if args[:2] == ["docker", "create"]:
            return R(0, "conteiner123\n")
        if args[:2] == ["docker", "cp"]:
            destino = Path(args[-1])
            (destino / "compose.yml").write_text("services: {}\n", encoding="utf-8")
            for nome, conteudo in self.pacote.items():
                (destino / nome).write_text(conteudo, encoding="utf-8")
            return R(0)
        if args[:2] == ["docker", "rm"]:
            return R(0)
        if args[:2] == ["docker", "compose"]:
            digest = (env or {}).get("IMAGEM_DA_APLICACAO", "").split("@")[-1]
            if "up" in args:
                self.no_ar = digest
                return R(0)
            codigo = args[-1] if args[-2] == "-c" else ""
            if "getaddrinfo" in codigo:
                return R(0 if self.dns else 1)
            if "169.254.169.254" in codigo:
                return R(0 if self.metadados_alcancaveis else 1)
            return R(0)  # criar-usuario
        if args[0] == "curl":
            return self._curl(args)
        return R(0)

    def _oci(self, args, completo):
        R = agente.Resultado
        if args[:3] == ["secrets", "secret-bundle", "get-secret-bundle-by-name"]:
            nome = args[args.index("--secret-name") + 1]
            conteudo = base64.b64encode(self.segredos[nome].encode("utf-8")).decode("ascii")
            return R(0, json.dumps({"data": {"secret-bundle-content": {"content": conteudo, "content-type": "BASE64"}}}))
        if args[:3] == ["vault", "secret", "update-base64"]:
            montagem = completo[completo.index("-v") + 1].split(":/tmp/entrada.json")[0]
            pedido = json.loads(Path(montagem).read_text(encoding="utf-8"))
            assert pedido["secretId"] == CFG.segredo_gerado
            self.segredos["app-segredos-gerados"] = base64.b64decode(pedido["secretContentContent"]).decode("utf-8")
            return R(0)
        if args[:3] == ["ons", "message", "publish"]:
            self.avisos.append(args[args.index("--title") + 1])
            return R(0)
        return R(1, "", "comando oci inesperado")

    def _curl(self, args):
        R = agente.Resultado
        url = args[-1]
        if self.no_ar in self.quebradas:
            return R(22, "", "The requested URL returned error: 502")
        for caminho, resposta in self.respostas.items():
            if url.endswith(caminho):
                return R(0, json.dumps(resposta))
        if url.endswith("/health"):
            return R(0, '{"status": "ok"}')
        if url.endswith("/token"):
            return R(0, '{"access_token": "token-de-teste"}')
        if url.endswith("/api/v1/calculo/inss"):
            return R(0, json.dumps({"status": "ok", "resultado": {"inss": 248.6}}))
        if url.endswith("/api/v1/legislacao/consultar"):
            return R(0, json.dumps({"trechos": [{"citacao": "CLT, art. 130"}]}))
        return R(22)


def rodar(falso, estado, digest, relogio=None):
    avisos = agente.Avisos(falso, CFG, estado, relogio or (lambda: 1_000_000.0))
    agente.rodada(falso, CFG, estado, avisos, consultar_digest=lambda imagem: digest)


def argumentos(falso):
    return [" ".join(args) for args, _, _ in falso.chamadas]


# ------------------------------------------------------------------------------------------------------ implantação
def test_imagem_nova_assinada_sobe_passa_na_fumaca_e_vira_a_atual(pastas):
    falso, estado = Falso(), agente.Estado()
    rodar(falso, estado, D1)
    assert estado.atual == D1 and estado.fumaca_ok and estado.anterior is None
    assert falso.ups() == [f"{CFG.imagem}@{D1}"]  # sempre pelo digest conferido
    assert falso.contar("cosign", "verify") == 1 and falso.contar("docker", "pull") == 1
    verificacao = next(args for args, _, _ in falso.chamadas if args[:2] == ["cosign", "verify"])
    assert verificacao[-1] == f"{CFG.imagem}@{D1}" and CFG.identidade_do_ci in verificacao and CFG.emissor_do_ci in verificacao
    assert falso.avisos == []


def test_primeira_subida_gera_os_segredos_grava_no_vault_e_nenhum_aparece_na_linha_de_comando(pastas):
    falso, estado = Falso(), agente.Estado()
    rodar(falso, estado, D1)
    gerados = json.loads(falso.segredos["app-segredos-gerados"])
    assert sorted(gerados) == sorted(agente.CAMPOS_GERADOS) and gerados["FUMACA_SENHA"].startswith("Aa1-")
    assert gerados["GOVERNANCA_DSA_KEY"] == '{"pub": "AAA", "priv": "BBB"}'
    # os geradores rodam na imagem conferida e sem rede
    geradores = [args for args, _, _ in falso.chamadas if "agente_v2.cli" in args and args[:2] == ["docker", "run"]]
    assert geradores and all(f"{CFG.imagem}@{D1}" in a and "none" == a[a.index("--network") + 1] for a in geradores)
    linha_de_comando = " ".join(argumentos(falso))
    for segredo in [*gerados.values(), SENHA_ADMIN]:
        assert segredo not in linha_de_comando  # nem a senha do login do curl, nem o conteúdo gravado no Vault
    assert not (pastas / "run" / "segredos-gerados.json").exists()  # o arquivo de entrada da OCI CLI some depois
    ambiente = agente.ler_env(agente.SEGREDOS.read_text(encoding="utf-8"))
    assert ambiente["ADMIN_PASSWORD"] == SENHA_ADMIN and ambiente["JWT_SECRET"] == gerados["JWT_SECRET"]
    # a senha do Grafana não é digitada: o servidor gera, e o Grafana recebe a gerada
    assert ambiente["GRAFANA_ADMIN_PASSWORD"] == gerados["GRAFANA_ADMIN_PASSWORD"] and "grafana-senha" not in falso.segredos
    assert "GROQ_API_KEY" not in ambiente  # ainda PENDENTE: o sistema sobe sem IA
    assert estado.usuario_de_fumaca


def test_campo_gerado_novo_nasce_num_servidor_no_ar_sem_trocar_os_que_ja_existem(pastas):
    antigos = {c: f"valor-{c.lower()}" for c in agente.CAMPOS_GERADOS if c != "GRAFANA_ADMIN_PASSWORD"}
    falso = Falso({"app-segredos-gerados": json.dumps(antigos)})
    rodar(falso, agente.Estado(), D1)
    gravados = json.loads(falso.segredos["app-segredos-gerados"])
    assert falso.gerados == 1  # só o que faltava
    assert {c: gravados[c] for c in antigos} == antigos  # o JWT e o HMAC da auditoria não mudam
    assert gravados["GRAFANA_ADMIN_PASSWORD"] == "segredo-aleatorio-1"
    assert agente.ler_env(agente.SEGREDOS.read_text(encoding="utf-8"))["GRAFANA_ADMIN_PASSWORD"] == "segredo-aleatorio-1"


def test_segredo_gerado_ilegivel_para_a_subida_sem_mostrar_o_conteudo(pastas):
    falso = Falso({"app-segredos-gerados": "conteudo-secreto-quebrado"})
    with pytest.raises(agente.ErroDoAgente, match="não é um objeto JSON") as erro:
        rodar(falso, agente.Estado(), D1)
    assert "conteudo-secreto-quebrado" not in str(erro.value)
    assert falso.ups() == [] and falso.gerados == 0  # nada é gerado por cima de um segredo que não se conseguiu ler


def test_segredo_ja_gerado_nao_e_gerado_de_novo_e_a_chave_da_groq_entra_quando_existe(pastas):
    gerados = {c: f"valor-{c.lower()}" for c in agente.CAMPOS_GERADOS}
    falso = Falso({"app-segredos-gerados": json.dumps(gerados), "groq-api-key": GROQ})
    rodar(falso, agente.Estado(), D1)
    assert falso.gerados == 0 and falso.contar("docker", "run") > 0
    assert agente.ler_env(agente.SEGREDOS.read_text(encoding="utf-8"))["GROQ_API_KEY"] == GROQ


def test_mesma_imagem_no_ar_nao_faz_nada(pastas):
    falso = Falso()
    estado = agente.Estado(atual=D1, fumaca_ok=True)
    agente.SEGREDOS.parent.mkdir(parents=True)
    agente.SEGREDOS.write_text("JWT_SECRET='x'\n", encoding="utf-8")
    rodar(falso, estado, D1)
    assert falso.ups() == [] and falso.contar("docker", "pull") == 0 and falso.contar("cosign", "verify") == 0


def test_sem_assinatura_valida_nada_muda_e_o_aviso_sai_na_terceira_rodada(pastas):
    falso = Falso()
    falso.assinatura = False
    estado = agente.Estado()
    for _ in range(3):
        rodar(falso, estado, D1)
    assert falso.ups() == [] and falso.contar("docker", "pull") == 0 and estado.atual is None
    assert falso.avisos == ["[Sovereign] a imagem da main não tem assinatura válida do CI"]


def test_versao_nova_que_falha_na_fumaca_volta_para_a_anterior_e_nao_e_tentada_de_novo(pastas):
    falso = Falso()
    estado = agente.Estado()
    rodar(falso, estado, D1)
    falso.quebradas.add(D2)
    rodar(falso, estado, D2)
    assert falso.ups() == [f"{CFG.imagem}@{D1}", f"{CFG.imagem}@{D2}", f"{CFG.imagem}@{D1}"]  # subiu, falhou e voltou
    assert estado.atual == D1 and D2 in estado.recusados and falso.no_ar == D1
    assert falso.avisos == ["[Sovereign] versão nova recusada pelo teste de fumaça; voltou para a anterior"]
    antes = len(falso.chamadas)
    rodar(falso, estado, D2)  # a mesma versão recusada não é tentada a cada 5 minutos
    assert falso.ups() == [f"{CFG.imagem}@{D1}", f"{CFG.imagem}@{D2}", f"{CFG.imagem}@{D1}"]
    assert not [a for a, _, _ in falso.chamadas[antes:] if a[:2] in (["docker", "pull"], ["cosign", "verify"])]


def test_versao_nova_boa_guarda_a_anterior_para_voltar(pastas):
    falso, estado = Falso(), agente.Estado()
    rodar(falso, estado, D1)
    rodar(falso, estado, D2)
    assert (estado.atual, estado.anterior, estado.fumaca_ok) == (D2, D1, True)


def test_primeira_versao_com_fumaca_falhando_fica_no_ar_e_o_teste_e_refeito_ate_passar(pastas):
    falso, estado = Falso(), agente.Estado()
    falso.quebradas.add(D1)  # por exemplo, o DNS do domínio ainda não aponta e o certificado não saiu
    rodar(falso, estado, D1)
    assert estado.atual == D1 and not estado.fumaca_ok
    assert falso.avisos == ["[Sovereign] primeira versão no ar, mas o teste de fumaça falhou"]
    falso.quebradas.clear()
    rodar(falso, estado, D1, relogio=lambda: 1_000_000.0 + 600)
    assert estado.fumaca_ok and falso.ups() == [f"{CFG.imagem}@{D1}"]  # não subiu de novo, só refez o teste
    assert falso.avisos[-1] == "[Sovereign] Resolvido: implantação"


def test_segredo_digitado_ainda_pendente_impede_a_primeira_subida(pastas):
    falso = Falso({"admin-senha": "PENDENTE"})
    with pytest.raises(agente.ErroDoAgente, match="admin-senha"):
        rodar(falso, agente.Estado(), D1)
    assert falso.ups() == []  # o administrador só nasce quando ainda não há usuário: não pode subir sem a senha dele


def test_depois_de_reiniciar_o_arquivo_de_segredos_e_refeito_antes_de_qualquer_comando_do_compose(pastas):
    gerados = {c: f"valor-{c.lower()}" for c in agente.CAMPOS_GERADOS}
    falso = Falso({"app-segredos-gerados": json.dumps(gerados)})
    estado = agente.Estado(atual=D1, fumaca_ok=True)  # o /run veio vazio
    rodar(falso, estado, D1)
    assert agente.SEGREDOS.is_file() and agente.ler_env(agente.SEGREDOS.read_text(encoding="utf-8"))["REDIS_PASSWORD"] == "valor-redis_password"


# ---------------------------------------------------------------------------------------------------- teste de fumaça
def test_conteiner_que_alcanca_os_metadados_reprova_o_teste_de_fumaca(pastas):
    falso = Falso()
    falso.metadados_alcancaveis = True
    falhas = agente.teste_de_fumaca(falso, CFG, D1, "senha")
    assert falhas == ["um contêiner da pilha alcançou o serviço de metadados (169.254.169.254:80)"]


def test_conteiner_sem_dns_reprova_o_teste_de_fumaca(pastas):
    falso = Falso()
    falso.dns = False
    assert falhas_tem(agente.teste_de_fumaca(falso, CFG, D1, "senha"), "não resolve nomes")


def falhas_tem(falhas, trecho):
    return any(trecho in f for f in falhas)


def test_fumaca_confere_o_valor_exato_do_calculo_e_a_citacao(pastas, monkeypatch):
    falso = Falso()
    original = falso._curl

    def errado(args):
        if args[-1].endswith("/api/v1/calculo/inss"):
            return agente.Resultado(0, json.dumps({"resultado": {"inss": 240.0}}))
        if args[-1].endswith("/api/v1/legislacao/consultar"):
            return agente.Resultado(0, json.dumps({"trechos": [{"citacao": "CLT, art. 129"}]}))
        return original(args)

    monkeypatch.setattr(falso, "_curl", errado)
    falhas = agente.teste_de_fumaca(falso, CFG, D1, "senha")
    assert falhas_tem(falhas, "esperado 248.6") and falhas_tem(falhas, "não citou CLT, art. 130")


def test_fumaca_vai_pelo_endereco_publico_com_certificado_e_a_senha_e_o_token_pela_entrada(pastas):
    falso = Falso()
    assert agente.teste_de_fumaca(falso, CFG, D1, "senha-secreta") == []
    curls = [(args, entrada) for args, entrada, _ in falso.chamadas if args[0] == "curl"]
    assert all("--resolve" in a and a[-1].startswith("https://demo.example.com/") and "-k" not in a and "--insecure" not in a
               for a, _ in curls)
    login = next((a, e) for a, e in curls if a[-1].endswith("/token"))
    assert "password@-" in login[0] and login[1] == "senha-secreta"
    autorizados = [(a, e) for a, e in curls if "/api/" in a[-1]]
    assert autorizados and all("--config" in a and "token-de-teste" in e and "token-de-teste" not in " ".join(a) for a, e in autorizados)


# ----------------------------------------------------------------------------------------------------------- firewall
def test_regra_dos_metadados_some_e_volta_e_o_aviso_diz_o_que_aconteceu(pastas):
    falso = Falso()
    falso.regra_dos_metadados = False
    rodar(falso, agente.Estado(atual=D1, fumaca_ok=True), D1)
    assert falso.contar(agente.FIREWALL, "--aplicar") == 1
    assert falso.avisos == ["[Sovereign] firewall do servidor corrigido"]


def test_netfilter_reaplicado_apaga_as_regras_do_docker_e_o_agente_reinicia_o_docker(pastas):
    falso = Falso()
    falso.salto_do_forward = False
    rodar(falso, agente.Estado(atual=D1, fumaca_ok=True), D1)
    assert falso.contar("systemctl", "restart", "docker") == 1
    assert falso.avisos == ["[Sovereign] firewall do servidor corrigido"]


def test_disco_de_dados_nao_montado_nao_implanta_nada_e_avisa(pastas):
    falso = Falso()
    falso.disco = False
    rodar(falso, agente.Estado(), D1)
    assert falso.ups() == [] and falso.contar("cosign", "verify") == 0
    assert falso.avisos == ["[Sovereign] disco de dados não montado"]


# -------------------------------------------------------------------------------------------------------------- avisos
def test_o_mesmo_aviso_nao_se_repete_em_4_horas_e_o_resolvido_sai_uma_vez(pastas):
    falso, estado = Falso(), agente.Estado()
    agora = [0.0]
    avisos = agente.Avisos(falso, CFG, estado, relogio=lambda: agora[0])
    avisos.avisar("x", "problema", "detalhe")
    agora[0] += 3 * 3600
    avisos.avisar("x", "problema", "detalhe")
    assert falso.avisos == ["[Sovereign] problema"]
    agora[0] += 3600 + 1
    avisos.avisar("x", "problema", "detalhe")
    avisos.resolver("x", "problema")
    avisos.resolver("x", "problema")
    assert falso.avisos == ["[Sovereign] problema", "[Sovereign] problema", "[Sovereign] Resolvido: problema"]


def test_resolvido_que_nao_saiu_e_tentado_de_novo(pastas):
    falso, estado = Falso(), agente.Estado(avisos={"x": 0.0})
    avisos = agente.Avisos(falso, CFG, estado, relogio=lambda: 60.0)
    falso.rodar = lambda args, entrada=None, env=None, tempo=600: agente.Resultado(1, "", "Notifications fora")
    avisos.resolver("x", "problema")
    assert "x" in estado.avisos  # o Notifications falhou: o "resolvido" fica para a próxima rodada


# --------------------------------------------------------------------------------------------- repasse dos alertas
def alerta(nome="ApiForaDoAr", impressao="a1b2c3d4e5f60718", gravidade="critical"):
    return {"fingerprint": impressao, "labels": {"alertname": nome, "severity": gravidade},
            "annotations": {"summary": "A API não responde.", "description": "Veja os logs."}, "startsAt": "2026-12-03T10:00:00Z"}


def repassar(falso, estado, ativos, agora):
    avisos = agente.Avisos(falso, CFG, estado, relogio=lambda: agora, limite_por_dia=agente.EMAILS_DO_REPASSE_POR_DIA)
    agente.repassar_alertas(estado, avisos, buscar=lambda: ativos)


def test_alerta_do_alertmanager_sai_uma_vez_repete_a_cada_4_horas_e_sai_o_resolvido(pastas):
    falso, estado = Falso(), agente.Estado()
    repassar(falso, estado, [alerta(), {"labels": {"alertname": "SemImpressao"}}], 0.0)  # sem fingerprint: ignorado
    repassar(falso, estado, [alerta()], 60.0)
    assert falso.avisos == ["[Sovereign] alerta: ApiForaDoAr (critical)"]
    corpo = next(args[args.index("--body") + 1] for args, _, _ in falso.chamadas if "--body" in args)
    assert "A API não responde." in corpo and "Gravidade: critical" in corpo and "127.0.0.1:9093" in corpo
    repassar(falso, estado, [alerta()], 4 * 3600 + 1.0)
    repassar(falso, estado, [], 4 * 3600 + 61.0)
    repassar(falso, estado, [], 4 * 3600 + 121.0)
    assert falso.avisos == ["[Sovereign] alerta: ApiForaDoAr (critical)"] * 2 + ["[Sovereign] Resolvido: alerta: ApiForaDoAr"]
    assert all(args[:5] == ["docker", "run", "--rm", "--network", "host"] for args, _, _ in falso.chamadas)  # do servidor


def test_repasse_para_em_30_emails_por_dia_e_o_que_nunca_saiu_vem_antes_dos_lembretes(pastas):
    falso, estado = Falso(), agente.Estado()
    muitos = [alerta(f"Alerta{i}", f"{i + 1:016x}") for i in range(40)]
    repassar(falso, estado, muitos, 0.0)
    repassar(falso, estado, muitos, 3600.0)
    assert falso.avisos == [f"[Sovereign] alerta: Alerta{i} (critical)" for i in range(30)]  # a cota do mês fica protegida
    repassar(falso, estado, muitos, 24 * 3600 + 1.0)
    assert falso.avisos[30:40] == [f"[Sovereign] alerta: Alerta{i} (critical)" for i in range(30, 40)] and len(falso.avisos) == 60


def test_alertmanager_fora_so_vira_aviso_na_quinta_rodada_e_o_resolvido_sai_quando_volta(pastas):
    falso, estado = Falso(), agente.Estado()

    def fora():
        raise OSError("Connection refused")

    for rodada in range(5):
        avisos = agente.Avisos(falso, CFG, estado, relogio=lambda: 60.0 * rodada, limite_por_dia=30)
        agente.repassar_alertas(estado, avisos, buscar=fora)
        assert len(falso.avisos) == (1 if rodada == 4 else 0)
    repassar(falso, estado, [], 600.0)
    assert falso.avisos == ["[Sovereign] o repasse dos alertas não alcança o Alertmanager",
                            "[Sovereign] Resolvido: repasse dos alertas"]


def test_repasse_espera_a_primeira_implantacao_e_guarda_o_proprio_estado(pastas):
    falso, perguntas = Falso(), []
    agente.rodada_dos_alertas(falso, CFG, buscar=lambda: perguntas.append(1) or [alerta()], relogio=lambda: 0.0)
    assert perguntas == [] and falso.avisos == []  # antes da primeira implantação não há Alertmanager
    agente.Estado(atual=D1).gravar()
    agente.rodada_dos_alertas(falso, CFG, buscar=lambda: [alerta()], relogio=lambda: 0.0)
    assert falso.avisos == ["[Sovereign] alerta: ApiForaDoAr (critical)"]
    assert list(agente.Estado.ler(agente.ALERTAS).avisos) == ["alerta:a1b2c3d4e5f60718:ApiForaDoAr"]
    assert agente.Estado.ler().avisos == {}  # o estado da implantação, de outro processo, não é tocado


def test_alertas_ativos_pede_so_os_que_disparam_sem_silenciados_nem_inibidos():
    import contextlib
    import io

    pedidos = []

    def abrir(url, timeout):
        pedidos.append(url)
        return contextlib.nullcontext(io.BytesIO(b'[{"fingerprint": "ab"}]'))

    assert agente.alertas_ativos(abrir) == [{"fingerprint": "ab"}]
    assert pedidos == ["http://127.0.0.1:9093/api/v2/alerts?active=true&silenced=false&inhibited=false&unprocessed=false"]
    with pytest.raises(ValueError):
        agente.alertas_ativos(lambda url, timeout: contextlib.nullcontext(io.BytesIO(b'{"erro": 1}')))


def test_main_escolhe_o_repasse_com_o_argumento_alertas(monkeypatch):
    monkeypatch.setattr(agente, "main_dos_alertas", lambda: 7)
    assert agente.main(["alertas"]) == 7 and agente.main(["outra-coisa"]) == 2


# ------------------------------------------------------------------------------------------------- partes avulsas
def test_arquivo_de_segredos_tem_aspas_e_recusa_valor_que_quebraria_o_formato(pastas):
    agente.escrever_segredos({"JWT_SECRET": "abc", "GOVERNANCA_DSA_KEY": '{"pub": "A"}'})
    texto = agente.SEGREDOS.read_text(encoding="utf-8")
    assert texto == "GOVERNANCA_DSA_KEY='{\"pub\": \"A\"}'\nJWT_SECRET='abc'\n"
    assert agente.ler_env(texto)["GOVERNANCA_DSA_KEY"] == '{"pub": "A"}'
    for ruim in ("com'aspas", "com\nquebra"):
        with pytest.raises(agente.ErroDoAgente):
            agente.escrever_segredos({"X": ruim})


def test_digest_da_main_le_o_cabecalho_do_registro_e_recusa_resposta_invalida():
    pedidos = []

    class Resposta:
        def __init__(self, corpo=b"", cabecalhos=None):
            self.corpo, self.headers = corpo, cabecalhos or {}

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self, *_):
            return self.corpo

    def abrir(digest):
        def _abrir(pedido, timeout=None):
            pedidos.append(pedido if isinstance(pedido, str) else (pedido.get_method(), pedido.full_url, dict(pedido.headers)))
            if isinstance(pedido, str):
                return Resposta(json.dumps({"token": "anonimo"}).encode())
            return Resposta(cabecalhos={"Docker-Content-Digest": digest})
        return _abrir

    assert agente.digest_da_main("ghcr.io/example/sovereign-accounting-agent", abrir(D1)) == D1
    assert pedidos[0] == "https://ghcr.io/token?scope=repository%3Aexample/sovereign-accounting-agent%3Apull"
    metodo, url, cabecalhos = pedidos[1]
    assert metodo == "HEAD" and url.endswith("/v2/example/sovereign-accounting-agent/manifests/main")
    assert cabecalhos["Authorization"] == "Bearer anonimo" and "image.index" in cabecalhos["Accept"]
    with pytest.raises(agente.ErroDoAgente):
        agente.digest_da_main("ghcr.io/example/sovereign-accounting-agent", abrir("latest"))


def test_configuracao_exige_todos_os_campos(pastas):
    agente.CONFIGURACAO.write_text("DOMINIO=demo.example.com\nIMAGEM=ghcr.io/x/y\n", encoding="utf-8")
    with pytest.raises(agente.ErroDoAgente, match="IDENTIDADE_DO_CI"):
        agente.Configuracao.ler()


def test_estado_sobrevive_a_gravacao_e_a_leitura(pastas):
    estado = agente.Estado(atual=D1, anterior=D2, fumaca_ok=True, recusados=[D2])
    estado.gravar()
    assert agente.Estado.ler() == estado


# ----------------------------------------------------------------------------- verificações que a versão traz no pacote
def test_verificacao_do_pacote_entra_no_teste_de_fumaca_e_a_versao_que_falha_volta(pastas):
    falso, estado = Falso(), agente.Estado()
    rodar(falso, estado, D1)
    falso.pacote = {"fumaca.json": json.dumps({"get_com_status_ok": ["/mcp/health"]})}
    falso.respostas = {"/mcp/health": {"status": "falhou"}}
    rodar(falso, estado, D2)
    assert estado.atual == D1 and D2 in estado.recusados and falso.no_ar == D1  # o conector quebrado não fica no ar
    chamados = [args[-1] for args, _, _ in falso.chamadas if args[0] == "curl"]
    assert f"https://{CFG.dominio}/mcp/health" in chamados


def test_verificacao_do_pacote_que_responde_ok_deixa_a_versao_no_ar(pastas):
    falso, estado = Falso(), agente.Estado()
    falso.pacote = {"fumaca.json": json.dumps({"get_com_status_ok": ["/mcp/health"]})}
    falso.respostas = {"/mcp/health": {"status": "ok", "ferramentas": 5}}
    rodar(falso, estado, D1)
    assert estado.atual == D1 and estado.fumaca_ok


@pytest.mark.parametrize("conteudo", [
    "{nao e json",
    json.dumps(["/mcp/health"]),
    json.dumps({"get_com_status_ok": ["/../segredos"]}),
    json.dumps({"get_com_status_ok": ["/mcp/health?x=1"]}),
    json.dumps({"get_com_status_ok": ["https://outro.exemplo/health"]}),
    json.dumps({"get_com_status_ok": ["/a"] * 11}),
])
def test_fumaca_json_invalido_reprova_a_versao(pastas, conteudo):
    pasta = pastas / "pacote"
    pasta.mkdir()
    (pasta / "fumaca.json").write_text(conteudo, encoding="utf-8")
    with pytest.raises(agente.ErroDoAgente, match="fumaca.json"):
        agente.verificacoes_do_pacote(pasta)


def test_sem_fumaca_json_nada_muda(pastas):
    assert agente.verificacoes_do_pacote(pastas) == []
