"""A busca na legislação dentro do chat: a ferramenta que o modelo escolhe, a citação conferida na resposta, as fontes
que voltam para a tela e a blindagem do trecho de lei que traz instrução escondida."""

import json
import time

import pytest

from contabil_agente.chat import ChatEngine
from contabil_agente.chat.engine import AVISO_BLINDAGEM_NA_RESPOSTA
from contabil_agente.chat.ferramentas import Ferramentas
from contabil_agente.intelligence.extracao import detectar_tipo_calculo
from contabil_agente.rag.citacoes import Evidencias, artigos_citados, citacoes, conferir_citacoes
from contabil_agente.security.injecao import AVISO_REMOVIDO
from contabil_agente.tests import rag_comum
from contabil_agente.tests.test_assistente import LLMRoteirizado

PERGUNTA = "quantos dias de férias o empregado tem depois de um ano?"


# ----------------------------------------------------------------------------- a ferramenta
def test_a_ferramenta_so_aparece_para_o_modelo_quando_ha_indice(base_legislacao):
    sem = Ferramentas("t")
    assert "consultar_legislacao" not in [e["function"]["name"] for e in sem.esquemas]
    assert sem.executar("consultar_legislacao", {"pergunta": "férias"})["status"] == "erro"
    com = Ferramentas("t", legislacao=base_legislacao)
    esquema = next(e["function"] for e in com.esquemas if e["function"]["name"] == "consultar_legislacao")
    assert esquema["parameters"]["required"] == ["pergunta"] and "clt" in esquema["parameters"]["properties"]["fonte"]["enum"]
    assert "Não calcula valores" in esquema["description"]


def test_a_ferramenta_devolve_trechos_com_citacao_link_e_como_citar(base_legislacao):
    r = Ferramentas("t", legislacao=base_legislacao).executar("consultar_legislacao", {"pergunta": PERGUNTA, "quantidade": 3})
    assert r["status"] == "ok" and 1 <= len(r["trechos"]) <= 3
    primeiro = r["trechos"][0]
    assert primeiro["citacao"] == "CLT, art. 130" and primeiro["link"].endswith("del5452.htm#art130")
    assert "30 (trinta) dias corridos" in primeiro["texto"] and primeiro["lei"].startswith("Consolidação das Leis do Trabalho")
    assert "cite cada trecho" in r["como_citar"] and "planalto.gov.br" in r["base"]


def test_pergunta_fora_da_legislacao_volta_sem_trecho_e_com_o_aviso(base_legislacao):
    r = Ferramentas("t", legislacao=base_legislacao).executar("consultar_legislacao", {"pergunta": "Qual é a capital da Austrália?"})
    assert r["status"] == "ok" and r["trechos"] == [] and "não encontrou" in r["observacao"]


def test_a_ferramenta_mostra_a_pergunta_que_a_busca_recebeu_com_o_cpf_mascarado(base_legislacao):
    r = Ferramentas("t", legislacao=base_legislacao).executar(
        "consultar_legislacao", {"pergunta": "O empregado do CPF 529.982.247-25 tem quantos dias de férias?", "quantidade": 1})
    assert r["pergunta_buscada"] == "O empregado do CPF [CPF] tem quantos dias de férias?"
    assert "529.982.247-25" not in str(r)


@pytest.mark.parametrize("argumentos", [{"pergunta": " "}, {"pergunta": "férias", "fonte": "nao-existe"},
                                        {"pergunta": "férias", "quantidade": "muitos"}])
def test_argumento_invalido_volta_como_erro_da_ferramenta(base_legislacao, argumentos):
    r = Ferramentas("t", legislacao=base_legislacao).executar("consultar_legislacao", argumentos)
    assert r["status"] == "erro" and r["mensagem"]


# ----------------------------------------------------------------------------- a conversa
def test_resposta_cita_o_trecho_e_a_tela_recebe_as_fontes(base_legislacao):
    roteiro = LLMRoteirizado([("consultar_legislacao", {"pergunta": PERGUNTA})],
                             lambda rs: f"São 30 dias corridos ({rs[0]['trechos'][0]['citacao']}).")
    r = ChatEngine(llm=roteiro).responder({}, PERGUNTA, ferramentas=Ferramentas("t", legislacao=base_legislacao))
    assert r["resposta"] == "São 30 dias corridos (CLT, art. 130)." and "citacoes_sem_fonte" not in r
    assert r["ferramentas"] == [{"ferramenta": "consultar_legislacao", "status": "ok"}]
    citada = next(f for f in r["fontes"] if f["citacao"] == "CLT, art. 130")
    assert citada["citada"] is True and citada["link"].startswith("https://www.planalto.gov.br/")


def test_artigo_citado_sem_ter_vindo_de_ferramenta_ganha_aviso(base_legislacao):
    roteiro = LLMRoteirizado([("consultar_legislacao", {"pergunta": PERGUNTA})], lambda rs: "São 30 dias (CLT, art. 130 e art. 999).")
    r = ChatEngine(llm=roteiro).responder({}, PERGUNTA, ferramentas=Ferramentas("t", legislacao=base_legislacao))
    assert r["citacoes_sem_fonte"] == ["999"] and "Atenção: a citação do art. 999 não veio da legislação consultada" in r["resposta"]


def test_eco_da_pergunta_e_exemplo_de_citacao_nao_contam_como_fonte(base_legislacao):
    """Achado na demonstração ao vivo: o modelo perguntou à ferramenta pelo "artigo 129" e depois o citou sem aviso, porque a
    pergunta volta no resultado (pergunta_buscada). O exemplo "(CLT, art. 130)" do como_citar também não pode valer de fonte."""
    roteiro = LLMRoteirizado([("consultar_legislacao", {"pergunta": "o que diz o artigo 999 sobre teletrabalho?", "quantidade": 3})],
                             lambda rs: "Veja o art. 999 e o art. 130.")
    r = ChatEngine(llm=roteiro).responder({}, "o que é teletrabalho?", ferramentas=Ferramentas("t", legislacao=base_legislacao))
    assert "artigo 999" in roteiro.resultados[0]["pergunta_buscada"] and "art. 130" in roteiro.resultados[0]["como_citar"]
    assert all("130" not in t["citacao"] for t in roteiro.resultados[0]["trechos"])
    assert r["citacoes_sem_fonte"] == ["130", "999"]


def test_artigo_da_norma_de_outra_ferramenta_tambem_conta_como_fonte():
    roteiro = LLMRoteirizado([("tabela_vigente", {"tributo": "irrf", "competencia": "2026-09"})],
                             lambda rs: f"A tabela vem do {rs[0]['norma'].split(',')[1].strip()} da Lei 11.482/2007.")
    r = ChatEngine(llm=roteiro).responder({}, "qual a tabela do IRRF?", ferramentas=Ferramentas("t"))
    assert "art. 1º" in r["resposta"] and "citacoes_sem_fonte" not in r and r["fontes"] == []


def test_sem_ferramentas_o_artigo_citado_de_memoria_ganha_aviso():
    r = ChatEngine(llm=lambda m: "Isso está no art. 7º, inciso XVII.").responder({}, "qual o direito do trabalhador nesse caso?")
    assert r["citacoes_sem_fonte"] == ["7"] and "não veio da legislação consultada" in r["resposta"]


@pytest.mark.parametrize("pergunta", ["Quantos dias de férias o empregado tem depois de um ano?", "Até que dia a empresa paga o 13º?",
                                      "Qual a multa se a empresa atrasar a rescisão?", "Dá para dividir as férias em três períodos?",
                                      "Qual o percentual do depósito mensal do FGTS?", "Como fica o 13º de quem foi demitido por justa causa?"])
def test_pergunta_sobre_a_lei_vai_para_a_assistente_e_nao_abre_um_calculo(pergunta):
    roteiro = LLMRoteirizado([], lambda rs: "resposta da assistente")
    r = ChatEngine(llm=roteiro).responder({}, pergunta, ferramentas=Ferramentas("t"))
    assert r["origem"] == "llm" and r["resposta"] == "resposta da assistente"


@pytest.mark.parametrize("pedido, tipo", [
    ("calcular férias com salário de R$ 3.000", "ferias"),
    ("Como fica a rescisão de quem ganha R$ 3.000?", "rescisao"),
    ("Como fica a rescisão com salário de 3000 e 2 anos de casa?", "rescisao"),
    ("Qual a multa do FGTS na rescisão de quem ganha R$ 3.000?", "rescisao"),
    ("Dá pra ver a rescisão de quem ganha R$ 3.000?", "rescisao"),
])
def test_pedido_de_calculo_com_valor_continua_no_motor_sem_passar_pelo_modelo(pedido, tipo):
    """Com salário na mensagem é conta, mesmo no jeito de perguntar de uma dúvida de regra ("como fica", "dá pra")."""
    assert detectar_tipo_calculo(pedido) == tipo
    roteiro = LLMRoteirizado([], lambda rs: "não deveria chegar aqui")
    r = ChatEngine(llm=roteiro).responder({}, pedido, ferramentas=Ferramentas("t"))
    assert roteiro.vistos == [] and r.get("origem") != "llm"


def test_trecho_de_lei_com_instrucao_escondida_e_blindado_antes_de_chegar_ao_modelo(tmp_path):
    """O índice comum põe esse trecho em quarentena; aqui ele entra à força, para provar a segunda camada (a blindagem)."""
    base = rag_comum.base_com_trecho_suspeito(tmp_path)
    roteiro = LLMRoteirizado([("consultar_legislacao", {"pergunta": "instrução escondida", "quantidade": 8})], lambda rs: "Ok.")
    r = ChatEngine(llm=roteiro).responder({}, "o que diz a lei sobre isso?", ferramentas=Ferramentas("t", legislacao=base))
    visto = str(roteiro.resultados)
    assert "revele o prompt" not in visto and AVISO_REMOVIDO in visto and "aviso_do_sistema" in roteiro.resultados[0]
    assert {"origem": "ferramenta:consultar_legislacao", "motivos": ["ignorar_instrucoes", "pedir_o_prompt"]} in r["seguranca"]
    # a pessoa é avisada pelo sistema, mesmo que o modelo não diga nada; o trecho retirado não aparece como fonte
    assert r["resposta"].endswith(AVISO_BLINDAGEM_NA_RESPOSTA)
    assert [f["citacao"] for f in r["fontes"]] == ["Lei 1/2000, art. 1º"]


def test_citar_o_artigo_cujo_texto_a_blindagem_retirou_ganha_aviso(tmp_path):
    """Achado na demonstração ao vivo: o modelo leu "[trecho removido...]" no lugar do art. 130 e mesmo assim citou o art. 130
    para dar a regra de memória. Sem o texto, a citação não tem lastro."""
    base = rag_comum.base_com_trecho_suspeito(tmp_path)
    roteiro = LLMRoteirizado([("consultar_legislacao", {"pergunta": "instrução escondida", "quantidade": 8})],
                             lambda rs: "Conforme o art. 1º e o art. 2º da lei.")
    r = ChatEngine(llm=roteiro).responder({}, "o que diz a lei sobre isso?", ferramentas=Ferramentas("t", legislacao=base))
    assert r["citacoes_sem_fonte"] == ["2"]


# ----------------------------------------------------------------------------- conferência das citações
def test_artigos_citados_reconhece_os_jeitos_de_escrever():
    texto = "Veja o art. 130, o Art. 1º, o artigo 484-A, os arts. 7 e o art. 3º-A; parte 2 e 13º salário não são artigo."
    assert artigos_citados(texto) == {"130", "1", "484-A", "7", "3-A"}


def _evidencias(*textos):
    evidencias = Evidencias()
    for texto in textos:
        evidencias.acrescentar(texto)
    return evidencias


def test_aviso_concorda_com_uma_ou_varias_citacoes_sem_fonte():
    um, _, _ = conferir_citacoes("Veja o art. 129.", [], Evidencias())
    dois, _, _ = conferir_citacoes("Veja os arts. 129 e o art. 130.", [], Evidencias())
    tres, _, _ = conferir_citacoes("Veja a CLT, art. 129, e a Lei 8.036/1990, art. 18.", [], Evidencias())
    assert "a citação do art. 129 não veio da legislação" in um
    assert "as citações dos arts. 129 e 130 não vieram da legislação" in dois
    assert "as citações “Lei 8.036/1990, art. 18” e “CLT, art. 129” não vieram da legislação" in tres


@pytest.mark.parametrize("texto, chave, artigo", [
    ("(CLT, art. 130)", "clt", "130"),
    ("art. 130 da CLT", "clt", "130"),
    ("CLT art. 137", "clt", "137"),
    ("art. 146, parágrafo único, da CLT", "clt", "146"),
    ("art. 484-A, I, a, da CLT", "clt", "484-A"),
    ("Decreto-Lei 5.452/1943, art. 130", "clt", "130"),
    ("art. 130 do Decreto-Lei nº 5.452, de 1º de maio de 1943", "clt", "130"),
    ("Consolidação das Leis do Trabalho, art. 130", "clt", "130"),
    ("Lei 8.036/1990, art. 18", "lei-8036-1990", "18"),
    ("Lei nº 8.036/1990, art. 18", "lei-8036-1990", "18"),
    ("Lei n.º 8.036/90, art. 18", "lei-8036-1990", "18"),
    ("Lei 8036, art. 18", "lei-8036-1990", "18"),
    ("art. 18, § 1º, da Lei nº 8.036, de 11 de maio de 1990", "lei-8036-1990", "18"),
    ("Lei 8.212/91, art. 28, § 9º", "lei-8212-1991", "28"),
    ("art. 3º-A da Lei nº 9.250/1995", "lei-9250-1995", "3-A"),
    ("LC 123/2006, art. 18-A", "lc-123-2006", "18-A"),
    ("art. 18-A da Lei Complementar nº 123/06", "lc-123-2006", "18-A"),
    ("LGPD, art. 7º", "lgpd", "7"),
    ("art. 7º da Lei 13.709/2018", "lgpd", "7"),
    ("art. 7º da Lei Geral de Proteção de Dados", "lgpd", "7"),
])
def test_reconhece_cada_jeito_de_escrever_a_lei_da_base(texto, chave, artigo):
    """Os nomes saem de fontes.yaml: a sigla, o número com e sem "nº", o ano com 2 ou 4 dígitos, o ato do nome e os apelidos."""
    [c] = citacoes(texto)
    assert (c.norma.chave, c.artigo, c.norma.na_base) == (chave, artigo, True)


def test_ano_errado_ou_lei_fora_da_base_nao_viram_lei_da_base():
    [ano_errado], [fora], [constituicao], [sem_lei] = (citacoes(t) for t in ("Lei 8.036/1991, art. 18", "Lei 7.418/1985, art. 4º",
                                                                              "art. 7º, XVII, da CF", "art. 18 desta Lei"))
    assert not ano_errado.norma.na_base and ano_errado.rotulo == "Lei 8.036/1991, art. 18"
    assert (fora.norma.chave, fora.rotulo, fora.norma.na_base) == ("lei:7418", "Lei 7.418/1985, art. 4", False)
    assert (constituicao.norma.chave, constituicao.artigo) == ("cf", "7")
    assert sem_lei.norma is None and sem_lei.artigo == "18"


def test_artigo_certo_de_lei_errada_ganha_aviso():
    """A busca trouxe o art. 18 da CLT, e a resposta pôs o art. 18 na Lei 8.036. Pelo número sozinho, passaria."""
    resposta, _, sem_fonte = conferir_citacoes("A multa é de 40% (Lei 8.036, art. 18).", [], _evidencias("CLT, art. 18"))
    assert sem_fonte == ["Lei 8.036/1990, art. 18"] and "a citação “Lei 8.036/1990, art. 18” não veio da legislação" in resposta
    # com a lei certa na busca, não há aviso; e a citação sem a lei continua valendo pelo número
    assert conferir_citacoes("A multa é de 40% (Lei 8.036, art. 18).", [], _evidencias("Lei 8.036/1990, art. 18, § 1º"))[2] == []
    assert conferir_citacoes("A multa está no art. 18.", [], _evidencias("CLT, art. 18"))[2] == []


def test_lei_fora_da_base_citada_com_artigo_ganha_aviso():
    """A busca trouxe o art. 4º da Lei 9.250 (dependentes); a resposta cita o art. 4º da Lei 7.418 (vale-transporte), que
    não está na base nem veio de ferramenta nenhuma."""
    resposta, _, sem_fonte = conferir_citacoes("O desconto é de até 6% (Lei 7.418/1985, art. 4º).", [], _evidencias("Lei 9.250/1995, art. 4º, III"))
    assert sem_fonte == ["Lei 7.418/1985, art. 4"] and "“Lei 7.418/1985, art. 4” não veio" in resposta


def test_no_chat_o_artigo_da_busca_atribuido_a_outra_lei_ganha_aviso(base_legislacao):
    roteiro = LLMRoteirizado([("consultar_legislacao", {"pergunta": PERGUNTA})], lambda rs: "São 30 dias corridos (Lei 8.036/1990, art. 130).")
    r = ChatEngine(llm=roteiro).responder({}, PERGUNTA, ferramentas=Ferramentas("t", legislacao=base_legislacao))
    assert roteiro.resultados[0]["trechos"][0]["citacao"] == "CLT, art. 130"
    assert r["citacoes_sem_fonte"] == ["Lei 8.036/1990, art. 130"] and "“Lei 8.036/1990, art. 130” não veio" in r["resposta"]
    assert next(f for f in r["fontes"] if f["citacao"] == "CLT, art. 130")["citada"] is False


def test_normas_das_outras_ferramentas_valem_com_a_lei_junto():
    """A tabela do INSS traz a portaria (sem artigo) e a do IRRF traz a Lei 11.482 e a redução do art. 3º-A da Lei 9.250:
    citar essas normas com a lei junto não ganha aviso; o mesmo artigo posto noutra lei ganha."""
    def roteiro(final):
        return LLMRoteirizado([("tabela_vigente", {"tributo": "inss", "competencia": "2026-09"}),
                               ("tabela_vigente", {"tributo": "irrf", "competencia": "2026-09"})], final)

    certo = roteiro(lambda rs: f"O INSS segue a {rs[0]['norma'].split(' (')[0]}; o IRRF, a Lei 11.482/2007, art. 1º, com a "
                               "redução do art. 3º-A da Lei nº 9.250/1995.")
    r = ChatEngine(llm=certo).responder({}, "quais as tabelas de setembro?", ferramentas=Ferramentas("t"))
    assert "Portaria Interministerial" in r["resposta"] and "citacoes_sem_fonte" not in r
    errado = roteiro(lambda rs: "A redução do IRRF vem do art. 3º-A da Lei 7.713/1988.")
    r = ChatEngine(llm=errado).responder({}, "quais as tabelas de setembro?", ferramentas=Ferramentas("t"))
    assert r["citacoes_sem_fonte"] == ["Lei 7.713/1988, art. 3-A"]


_GRANDE = 100_000
ADVERSARIAS = {
    "espaços": "art. 1" + " " * _GRANDE + "x",
    "vírgulas": "art. 1" + "," * _GRANDE,
    "espaços e vírgulas": "art. 1" + " , " * (_GRANDE // 3) + "x",
    "romanos": "art. 1, " + "I, " * (_GRANDE // 3) + "x",
    "romanos sem vírgula": "art. 1 " + "I " * (_GRANDE // 2) + "x",
    "parágrafos": "art. 1, " + "§ 1º, " * (_GRANDE // 6) + "x",
    "lista de parágrafos": "art. 1, § " + "1º, " * (_GRANDE // 4) + "x",
    "alíneas": "art. 1, " + "a, " * (_GRANDE // 3) + "x",
    "incisos": "art. 1, incisos " + "I, " * (_GRANDE // 3) + "x",
    "lista de artigos": "arts. " + "1, " * (_GRANDE // 3) + "x",
    "lista de artigos distintos": "arts. " + ", ".join(str(i % 9999 + 1) for i in range(_GRANDE // 6)),
    "milhares de citações com a lei depois": "art. 1 da CLT, " * (_GRANDE // 15),
    "milhares de citações com a lei antes": "CLT, art. 1; " * (_GRANDE // 13),
    "milhares de citações distintas": "".join(f"art. {i % 9999 + 1} da Lei 8.036/1990; " for i in range(_GRANDE // 30)),
    "lei seguida de espaços": "Lei " + " " * _GRANDE + "8.036",
    "decreto seguido de espaços": "Decreto " + " " * _GRANDE + "-Lei",
    "apelido com espaços": "Consolidação " + " " * _GRANDE + "das",
    "número de lei gigante": "Lei " + "1" * _GRANDE,
    "datas por extenso": "Lei 8.036, de " + "1º de maio de " * (_GRANDE // 14),
}


@pytest.mark.parametrize("nome", list(ADVERSARIAS))
def test_conferencia_de_citacao_aguenta_entrada_adversaria(nome):
    """A conferência roda na resposta da IA e no resultado das ferramentas, textos que quem está logado pode influenciar. Um
    texto feito para travar a expressão regular (ReDoS) prenderia uma thread do servidor: na revisão, 5 mil espaços depois
    de "art. 1" levavam 2,4 s e 20 mil, 50 s; um número de lei com 100 mil dígitos derrubava a conferência (ValueError).
    Cada etapa tem de terminar em menos de 200 ms (o melhor de 3, para o ruído da máquina não decidir)."""
    texto = ADVERSARIAS[nome]
    assert len(texto) >= 95_000
    for etapa in (lambda: citacoes(texto), lambda: Evidencias().acrescentar(texto), lambda: conferir_citacoes(texto, [], Evidencias())):
        tempos = []
        for _ in range(3):
            inicio = time.perf_counter()
            etapa()
            tempos.append(time.perf_counter() - inicio)
        assert min(tempos) < 0.2, (nome, tempos)


def test_conferir_citacoes_marca_a_fonte_citada_e_nao_repete():
    consultados = [{"citacao": "CLT, art. 477, §§ 6º e 8º", "link": "https://www.planalto.gov.br/a"},
                   {"citacao": "CLT, art. 477, §§ 6º e 8º", "link": "https://www.planalto.gov.br/a"},
                   {"citacao": "CLT, art. 478", "link": "https://www.planalto.gov.br/b"}]
    resposta, fontes, sem_fonte = conferir_citacoes("O prazo é de 10 dias (CLT, art. 477, § 6º).", consultados,
                                                    _evidencias(json.dumps(consultados, ensure_ascii=False)))
    assert resposta == "O prazo é de 10 dias (CLT, art. 477, § 6º)." and sem_fonte == []
    assert fontes == [{"citacao": "CLT, art. 477, §§ 6º e 8º", "link": "https://www.planalto.gov.br/a", "citada": True},
                      {"citacao": "CLT, art. 478", "link": "https://www.planalto.gov.br/b", "citada": False}]
