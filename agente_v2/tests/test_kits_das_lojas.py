"""Os kits de envio às lojas (lojas/) batem com o que o conector faz: limites documentados pela OpenAI e pela Anthropic,
endereços que o servidor realmente serve, os números dos testes de revisão iguais aos do motor e nenhuma promessa que não
foi medida nos textos de divulgação."""

import json
import re
import sys
import zipfile
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agente_v2.main import create_app
from contabil_agente.chat import ChatEngine, ChatStore
from contabil_agente.conector import paginas
from contabil_agente.conector.ferramentas import SERVIDOR, CatalogoDoConector

from .test_api import nova_auditoria, novo_auth, novo_dispatcher

RAIZ = Path(__file__).resolve().parents[2]
LOJAS = RAIZ / "lojas"
sys.path.insert(0, str(LOJAS / "chatgpt"))
import montar_pacote  # noqa: E402

PLUGIN = json.loads((LOJAS / "chatgpt" / "plugin.json").read_text(encoding="utf-8"))
MCP = json.loads((LOJAS / "chatgpt" / "mcp.json").read_text(encoding="utf-8"))
CLAUDE = json.loads((LOJAS / "claude" / "listagem.json").read_text(encoding="utf-8"))
SERVIDOR_JSON = json.loads((LOJAS / "registros" / "server.json").read_text(encoding="utf-8"))
OPENAI = PLUGIN["extensions"]["com.openai"]
CATALOGO = CatalogoDoConector(hoje=lambda: date(2026, 12, 11))


class LegislacaoFalsa:
    fontes = {"clt": {"sigla": "CLT"}}


def brl(valor):
    return "R$ " + f"{valor:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


# os argumentos que cada teste positivo pede ao motor e os campos cujo valor o texto esperado precisa citar
POSITIVOS = [
    ("calcular_irrf", {"salario": 6000, "dependentes": 1, "competencia": "2026-01"},
     ["inss_considerado", "base_calculo", "imposto_tabela", "reducao", "irrf"]),
    ("calcular_rescisao", {"salario": 3500, "tipo_rescisao": "sem_justa_causa", "data_admissao": "2022-03-10",
                           "data_demissao": "2026-10-15", "aviso_previo": "indenizado", "saldo_fgts": 9800},
     ["total_proventos", "total_descontos", "total_liquido", "fgts.multa"]),
    ("calcular_ferias", {"salario": 4200, "dias_ferias": 30, "competencia": "2026-07"},
     ["valor_dias", "terco_constitucional", "total_bruto", "inss", "irrf", "total_liquido"]),
    ("calcular_decimo_terceiro", {"salario": 2800, "meses": 12, "competencia": "2026-12"},
     ["total_bruto", "primeira_parcela", "inss", "irrf", "segunda_parcela", "total_liquido"]),
    ("calcular_folha", {"salario": 5000, "dependentes": 1, "competencia": "2026-12"},
     ["total_proventos", "total_descontos", "total_liquido", "fgts_empregador"]),
]


@pytest.fixture()
def client(tmp_path):
    app = create_app(auth=novo_auth(tmp_path), engine=ChatEngine(llm=None), store=ChatStore(str(tmp_path / "chat.db")),
                     audit=nova_auditoria(tmp_path), dispatcher=novo_dispatcher(tmp_path))
    return TestClient(app)


def test_pacote_do_chatgpt_dentro_dos_limites_da_openai():
    assert montar_pacote.conferir(PLUGIN, MCP, para_revisao=False) == []
    assert OPENAI["review"]["demo_recording_url"] == ""  # o link entra na hora de montar, com --video


def test_montar_o_zip_com_o_video_e_o_icone(tmp_path):
    caminho = montar_pacote.montar("https://www.youtube.com/watch?v=exemplo", tmp_path / "pacote.zip")
    with zipfile.ZipFile(caminho) as zip_:
        assert sorted(zip_.namelist()) == ["assets/icon.png", "assets/logo.png", "mcp.json", "plugin.json"]
        plugin = json.loads(zip_.read("plugin.json"))
        assert zip_.read("assets/logo.png")[:8] == b"\x89PNG\r\n\x1a\n"
    assert plugin["extensions"]["com.openai"]["review"]["demo_recording_url"].startswith("https://")
    with pytest.raises(SystemExit):
        montar_pacote.montar("http://sem-https.example", tmp_path / "outro.zip")


def test_enderecos_dos_kits_sao_os_do_conector_e_o_servidor_os_serve(client):
    assert list(MCP["mcpServers"].values())[0]["url"] == paginas.ENDERECO == CLAUDE["url_do_servidor"]
    assert SERVIDOR_JSON["remotes"] == [{"type": "streamable-http", "url": paginas.ENDERECO}]
    assert PLUGIN["version"] == SERVIDOR_JSON["version"] == SERVIDOR["version"] and PLUGIN["repository"] == paginas.REPOSITORIO
    enderecos = [v for k, v in OPENAI["interface"].items() if k.endswith("URL")] + [PLUGIN["homepage"]]
    enderecos += [CLAUDE[k] for k in ("documentacao", "privacidade", "suporte", "site")]
    for endereco in enderecos:
        assert endereco.startswith(paginas.SITE + "/"), endereco
        assert client.get(endereco[len(paginas.SITE):]).status_code == 200, endereco


@pytest.mark.parametrize("indice", range(5))
def test_testes_positivos_citam_os_numeros_que_o_motor_devolve(indice):
    ferramenta, argumentos, campos = POSITIVOS[indice]
    caso = OPENAI["review"]["test_cases"]["positive"][indice]
    assert caso["tools_triggered"] == ferramenta
    resposta = CATALOGO.executar(ferramenta, argumentos)
    resultado = resposta.get("resultado", resposta)
    assert resultado["status"] == "success", resposta
    for campo in campos:
        valor = resultado
        for parte in campo.split("."):
            valor = valor[parte]
        assert brl(valor) in caso["expected_behavior"], (campo, brl(valor))


def test_testes_negativos_descrevem_o_que_o_conector_faz():
    sem_tabela = CATALOGO.executar("calcular_inss", {"salario": 3000, "competencia": "2019-05"})
    sem_tabela = sem_tabela.get("resultado", sem_tabela)
    assert sem_tabela["codigo"] == "competencia_sem_tabela" and "01/2025" in sem_tabela["mensagem"]
    assert "05/2019" in OPENAI["review"]["test_cases"]["negative"][1]["expected_behavior"]
    com_cpf = CATALOGO.executar("calcular_folha", {"salario": 3000, "cpf": "123.456.789-09"})
    assert com_cpf["status"] == "erro" and "dados pessoais" in com_cpf["mensagem"]


def test_ferramentas_citadas_existem_no_catalogo():
    nomes = set(CatalogoDoConector(legislacao=LegislacaoFalsa(), hoje=lambda: date(2026, 12, 11)).nomes())
    citadas = {c["tools_triggered"] for c in OPENAI["review"]["test_cases"]["positive"]}
    assert citadas <= nomes and len(nomes) == 13


def test_listagem_do_claude_dentro_dos_limites():
    assert len(CLAUDE["nome"]) <= 100 and len(CLAUDE["frase_curta"]) <= 200 and len(CLAUDE["descricao"]) <= 2000
    assert 1 <= len(CLAUDE["categorias_preferidas"]) <= 5 and re.fullmatch(r"[a-z0-9-]+", CLAUDE["slug"])
    assert (RAIZ / CLAUDE["icone"]).is_file() and CLAUDE["dados_de_saude"] is False


def test_server_json_do_registro_oficial():
    assert SERVIDOR_JSON["name"] == "io.github.matheusStark25/sovereign-accounting-agent"
    assert len(SERVIDOR_JSON["description"]) <= 100 and SERVIDOR_JSON["repository"]["source"] == "github"


PROMESSAS_NAO_MEDIDAS = re.compile(
    r"milhares de (usuários|pessoas|clientes)|thousands of (users|people|customers)|em produção com|clientes reais usam|"
    r"used by \d|trusted by|usado por \d|\d+ (usuários|users) (ativos|active)|melhor (app|ferramenta) do|best .{0,20} in the "
    r"world|nunca erra|never wrong|100% (exato|accurate|preciso)", re.IGNORECASE)


@pytest.mark.parametrize("arquivo", sorted(LOJAS.rglob("*.md")), ids=lambda p: str(p.relative_to(LOJAS)))
def test_textos_dos_kits_sem_promessa_que_nao_foi_medida(arquivo):
    texto = arquivo.read_text(encoding="utf-8")
    assert not PROMESSAS_NAO_MEDIDAS.findall(texto)
