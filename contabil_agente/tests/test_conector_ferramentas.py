"""Catálogo do conector remoto: o que as lojas exigem (título, anotações, nomes, descrições), as entradas só de valores e
datas, a validação com mensagem que ensina a corrigir e os números iguais aos do motor de cálculo."""

import json
import re
from datetime import date

import pytest

from contabil_agente.calc import servico
from contabil_agente.conector.ferramentas import AVISO, SEM_DADO_PESSOAL, CatalogoDoConector, hoje_no_brasil

HOJE = date(2026, 12, 11)


@pytest.fixture(scope="module")
def catalogo():
    return CatalogoDoConector(hoje=lambda: HOJE)


def definicao(catalogo, nome):
    return next(d for d in catalogo.definicoes() if d["name"] == nome)


def test_lista_so_ferramentas_de_calculo_e_consulta_sem_dado_pessoal(catalogo):
    nomes = catalogo.nomes()
    assert nomes == ["calcular_rescisao", "calcular_ferias", "calcular_decimo_terceiro", "calcular_inss", "calcular_irrf",
                     "calcular_fgts", "calcular_folha", "calcular_prolabore", "calcular_gps", "calcular_das_mei",
                     "calcular_darf_em_atraso", "consultar_tabela_vigente"]  # sem o índice das leis, a busca fica de fora
    assert "validar_identificadores" not in nomes and "verificar_conformidade" not in nomes and "documentos_recentes" not in nomes
    for d in catalogo.definicoes():
        campos = " ".join(d["inputSchema"]["properties"]).lower()
        assert not re.search(r"cpf|cnpj|pis|nome|email|documento|arquivo", campos), d["name"]


def test_cada_ferramenta_tem_titulo_e_as_anotacoes_explicitas_das_lojas(catalogo):
    for d in catalogo.definicoes():
        assert re.fullmatch(r"[a-z0-9_]{1,64}", d["name"]), d["name"]  # Claude: até 64; MCP: letras, dígitos e _
        assert d["title"] and d["annotations"]["title"] == d["title"]
        assert d["annotations"]["readOnlyHint"] is True
        assert d["annotations"]["destructiveHint"] is False
        assert d["annotations"]["openWorldHint"] is False
        assert d["annotations"]["idempotentHint"] is True


def test_descricoes_dizem_o_que_fazem_sem_mandar_chamar_outra_ferramenta(catalogo):
    nomes = set(catalogo.nomes())
    for d in catalogo.definicoes():
        texto = d["description"]
        assert 120 <= len(texto) <= 900, d["name"]
        assert not any(n in texto for n in nomes - {d["name"]}), f"{d['name']} cita outra ferramenta"
        assert not re.search(r"\b(always|never|must|ignore|SEMPRE|NUNCA)\b", texto), d["name"]


def test_esquema_fechado_sem_chave_interna_e_com_obrigatorios_que_existem(catalogo):
    for d in catalogo.definicoes():
        esquema = d["inputSchema"]
        assert esquema["type"] == "object" and esquema["additionalProperties"] is False
        assert set(esquema["required"]) <= set(esquema["properties"])
        assert "x-rotulo" not in json.dumps(esquema)
        for nome, regra in esquema["properties"].items():
            assert regra.get("description"), f"{d['name']}.{nome} sem descrição"
            assert regra["type"] in ("number", "integer", "string")


@pytest.mark.parametrize("ferramenta, tipo, argumentos", [
    ("calcular_rescisao", "rescisao", {"salario": 3500, "tipo_rescisao": "sem_justa_causa", "data_admissao": "2024-03-01",
                                       "data_demissao": "2026-11-30", "aviso_previo": "indenizado", "saldo_fgts": 8000}),
    ("calcular_ferias", "ferias", {"salario": 4200, "dias_ferias": 20, "dias_vendidos": 10, "dependentes": 1}),
    ("calcular_decimo_terceiro", "decimo_terceiro", {"salario": 3100, "meses": 7, "competencia": "2026-12"}),
    ("calcular_inss", "inss", {"salario": 9000, "competencia": "2026-12"}),
    ("calcular_irrf", "irrf", {"salario": 6500, "dependentes": 2, "competencia": "2026-01"}),
    ("calcular_fgts", "fgts", {"salario": 2500, "categoria": "domestico"}),
    ("calcular_folha", "folha", {"salario": 5200, "horas_extras": 400, "dsr_horas_extras": 80, "custo_vale_transporte": 300}),
    ("calcular_prolabore", "prolabore", {"prolabore": 8000, "regime": "presumido"}),
    ("calcular_gps", "gps", {"tipo_gps": "contribuinte_individual", "base": 3000}),
    ("calcular_das_mei", "das_mei", {"atividade_mei": "comercio_e_servicos"}),
    ("calcular_darf_em_atraso", "darf", {"valor_principal": 1000, "vencimento": "2026-11-20", "pagamento": "2026-12-10"}),
])
def test_os_numeros_sao_os_do_motor_de_calculo(catalogo, ferramenta, tipo, argumentos):
    resultado = catalogo.executar(ferramenta, dict(argumentos))
    esperado = servico.calcular(tipo, dict(argumentos), hoje=HOJE)
    assert resultado["status"] == esperado["status"] == "ok", resultado
    assert json.dumps(resultado["resultado"], default=str, sort_keys=True) == json.dumps(esperado["resultado"], default=str, sort_keys=True)
    assert resultado["aviso"] == AVISO


def test_saldo_fgts_pede_o_saldo_para_fins_rescisorios_sem_mudar_nome_nem_anotacoes(catalogo):
    rescisao = definicao(catalogo, "calcular_rescisao")
    descricao = rescisao["inputSchema"]["properties"]["saldo_fgts"]["description"]
    for trecho in ("FGTS balance for termination purposes (saldo para fins rescisórios)", "including amounts already withdrawn",
                   "The current account balance is not the base, because withdrawals cannot be deducted",
                   "(Law 8,036/1990, art. 18, § 1; Decree 99,684/1990, art. 9, § 1)", "Optional"):
        assert trecho in descricao, trecho
    # só a descrição mudou: o nome da ferramenta, o do parâmetro, o título e as anotações são os de antes
    assert rescisao["name"] == "calcular_rescisao" and rescisao["title"] == "Calcular rescisão trabalhista"
    assert rescisao["annotations"] == {"title": "Calcular rescisão trabalhista", "readOnlyHint": True, "destructiveHint": False,
                                       "idempotentHint": True, "openWorldHint": False}
    assert "saldo_fgts" not in rescisao["inputSchema"]["required"]


def test_rescisao_renomeia_ferias_vencidas_para_o_motor(catalogo):
    argumentos = {"salario": 3000, "tipo_rescisao": "pedido_demissao", "data_admissao": "2020-01-10", "data_demissao": "2026-12-05",
                  "aviso_previo": "trabalhado", "ferias_vencidas": 1}
    resultado = catalogo.executar("calcular_rescisao", argumentos)
    motor = dict(argumentos, periodos_ferias_vencidas=1)
    motor.pop("ferias_vencidas")
    assert resultado["resultado"] == servico.calcular("rescisao", motor, hoje=HOJE)["resultado"]


def test_campo_pessoal_e_recusado_com_o_motivo(catalogo):
    for campo in ("cpf", "nome_funcionario", "cnpj_empresa", "email"):
        r = catalogo.executar("calcular_inss", {"salario": 3000, campo: "x"})
        assert r["status"] == "erro" and r["codigo"] == "entrada_invalida" and r["mensagem"] == SEM_DADO_PESSOAL


def test_campo_desconhecido_lista_os_campos_aceitos(catalogo):
    r = catalogo.executar("calcular_fgts", {"salario": 3000, "bonus": 10})
    assert r["status"] == "erro" and "bonus" in r["mensagem"] and "salario, categoria" in r["mensagem"]


@pytest.mark.parametrize("ferramenta, argumentos, trecho", [
    ("calcular_inss", {"salario": "três mil"}, "salario: informe um número"),
    ("calcular_inss", {"salario": 0}, "precisa ser maior que 0"),
    ("calcular_inss", {"salario": True}, "salario: informe um número"),
    ("calcular_inss", {"salario": 1e12}, "o máximo é 100000000"),
    ("calcular_ferias", {"salario": 3000, "dias_vendidos": 11}, "dias_vendidos: o máximo é 10"),
    ("calcular_ferias", {"salario": 3000, "dias_ferias": 2.5}, "dias_ferias: informe um número inteiro"),
    ("calcular_inss", {"salario": 3000, "competencia": "2026-13"}, "competencia: informe o mês no formato AAAA-MM"),
    ("calcular_darf_em_atraso", {"valor_principal": 10, "vencimento": "31/02/2026", "pagamento": "2026-03-10"}, "vencimento: informe uma data válida"),
    ("calcular_fgts", {"salario": 3000, "categoria": "estagiario"}, "use uma destas opções: empregado, aprendiz, domestico"),
    ("calcular_darf_em_atraso", {"valor_principal": 10, "vencimento": "2026-01-10", "pagamento": "2026-03-10", "codigo_receita": "56"},
     "codigo_receita: formato inválido"),
])
def test_entrada_invalida_vira_erro_que_ensina_a_corrigir(catalogo, ferramenta, argumentos, trecho):
    r = catalogo.executar(ferramenta, argumentos)
    assert r["status"] == "erro" and r["codigo"] == "entrada_invalida", r
    assert trecho in r["mensagem"]


def test_opcao_aceita_o_jeito_de_falar_e_numero_no_formato_brasileiro(catalogo):
    r = catalogo.executar("calcular_rescisao", {"salario": "3.500,00", "tipo_rescisao": "Pedido de demissão", "data_admissao": "01/02/2025",
                                                "data_demissao": "2026-12-01", "aviso_previo": "trabalhado"})
    assert r["status"] == "ok", r
    assert catalogo.executar("calcular_prolabore", {"prolabore": 5000, "regime": "Lucro Presumido"})["status"] == "ok"


def test_falta_de_dado_obrigatorio_pergunta_em_vez_de_errar(catalogo):
    r = catalogo.executar("calcular_decimo_terceiro", {"salario": 3000})
    assert r == {"status": "faltam_dados", "faltando": ["meses"], "pergunta": "Para calcular, preciso de quantos meses contam para o 13º."}
    r = catalogo.executar("calcular_rescisao", {"salario": 3000})
    assert r["status"] == "faltam_dados" and r["faltando"] == ["tipo_rescisao", "data_admissao", "data_demissao"]
    assert catalogo.executar("calcular_gps", {"tipo_gps": "facultativo"})["status"] == "faltam_dados"  # a base, pelo motor


def test_tabela_vigente_usa_o_mes_de_hoje_no_brasil(catalogo):
    r = catalogo.executar("consultar_tabela_vigente", {"tributo": "irrf"})
    assert r["status"] == "ok" and r["tributo"].startswith("IRRF") and r["aviso"] == AVISO
    assert catalogo.executar("consultar_tabela_vigente", {"tributo": "inss", "competencia": "2025-06"})["status"] == "ok"


def test_ferramenta_desconhecida_e_erro(catalogo):
    assert catalogo.executar("apagar_tudo", {})["codigo"] == "ferramenta_desconhecida"


def test_falha_inesperada_do_motor_nao_vaza_detalhe(catalogo, monkeypatch):
    monkeypatch.setattr(servico, "calcular", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("caminho/secreto.py linha 3")))
    r = catalogo.executar("calcular_inss", {"salario": 3000})
    assert r["status"] == "erro" and r["codigo"] == "falha_interna"
    assert "secreto" not in r["mensagem"] and "suporte" in r["mensagem"]


def test_hoje_no_brasil_e_uma_data():
    assert isinstance(hoje_no_brasil(), date)


def test_com_o_indice_a_busca_na_legislacao_entra_com_citacao(base_legislacao):
    catalogo = CatalogoDoConector(legislacao=base_legislacao, hoje=lambda: HOJE)
    d = definicao(catalogo, "consultar_legislacao")
    assert d["annotations"]["readOnlyHint"] is True and d["annotations"]["openWorldHint"] is False
    assert set(d["inputSchema"]["properties"]["fonte"]["enum"]) == set(base_legislacao.fontes)
    r = catalogo.executar("consultar_legislacao", {"pergunta": "qual o prazo para pagar as verbas da rescisão?", "quantidade": 3})
    assert r["status"] == "ok" and r["trechos"][0]["citacao"].startswith("CLT, art. 477")
    assert catalogo.executar("consultar_legislacao", {"pergunta": "oi"})["codigo"] == "entrada_invalida"  # menos de 3 letras
    assert "aviso" not in r  # a consulta devolve o texto da lei, não um cálculo


def test_periodo_sem_tabela_explica_o_que_o_conector_cobre_sem_falar_de_arquivo_interno():
    resultado = CatalogoDoConector(hoje=lambda: date(2026, 12, 11)).executar(
        "calcular_inss", {"salario": 3000, "competencia": "2019-05"})
    assert resultado["status"] == "erro" and resultado["codigo"] == "competencia_sem_tabela"
    assert "05/2019" in resultado["mensagem"] and "01/2025" in resultado["mensagem"]
    assert "tabelas.yaml" not in resultado["mensagem"] and "não estima valores" in resultado["mensagem"]
