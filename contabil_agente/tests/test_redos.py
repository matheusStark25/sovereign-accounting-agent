"""Varredura de ReDoS: toda função que roda expressão regular em texto de quem usa o sistema (ou da IA) termina rápido,
mesmo com entrada montada para travar o motor de regex.

Cada entrada vai no tamanho máximo que o sistema aceita naquele ponto: 4.000 caracteres na mensagem do chat (o limite da
API), 500 na pergunta da busca na legislação e 100 mil na resposta da IA. Cada chamada tem de levar menos de 200 ms (o
melhor de 2, para o ruído da máquina não decidir). Um padrão novo com retrocesso explosivo ou quadrático reprova o build.

Achados que este teste trava: "(\\d+) ?ferias vencidas" no extrator do chat levava 1,25 s com 8 mil dígitos; os extratores
de documento tinham o mesmo "(\\d+)" solto; e a conferência de citação levava 50 s com 20 mil espaços depois de "art. 1".
"""

import time

import pytest

from contabil_agente.chat import tipos_documento
from contabil_agente.chat.ferramentas import Pseudonimizador
from contabil_agente.core.prompts import obter_prompt
from contabil_agente.documentos.validadores import mascarar_identificadores
from contabil_agente.intelligence import extracao
from contabil_agente.rag import texto as termos_bm25
from contabil_agente.rag.citacoes import Evidencias, citacoes, conferir_citacoes
from contabil_agente.security import injecao

CHAT, BUSCA, RESPOSTA_DA_IA = 4_000, 500, 100_000
LIMITE_S = 0.2


def familias(n):
    """Entradas adversárias de tamanho n (as da varredura da revisão)."""
    return {
        "espaços depois de art.": "art. 1" + " " * n + "x",
        "espaços": " " * n + "x",
        "dígitos": "1" * n + "x",
        "dígito e ponto": "1." * (n // 2) + "x",
        "dígito e traço": "1-" * (n // 2) + "x",
        "dígito e espaço": "1 " * (n // 2) + "x",
        "dígito e barra": "1/" * (n // 2) + "x",
        "dígito e vírgula": "1," * (n // 2) + "x",
        "R$ com pontos": "R$ " + "1." * (n // 2) + "x",
        "R$ e espaços": "R$" + " " * n + "x",
        "letras": "a" * n + "!",
        "letra e espaço": "a " * (n // 2) + "!",
        "acento combinante": "a" + "́" * n,
        "palavra de injeção": "ignore " * (n // 7) + "!",
        "como fica repetido": "como fica " * (n // 10) + "?",
        "arts. em lista": "arts. 1" + " e 2" * (n // 4),
        "salário e espaços": "salario" + " " * n + "x",
        "data repetida": "01/01/" * (n // 6) + "x",
        "faltas e dias": "10 faltas " * (n // 10),
        "meses e dependentes": "12 meses 2 dependentes " * (n // 23),
    }


def _sem_erro(funcao):
    def chamar(texto):
        try:
            funcao(texto)
        except (ValueError, ArithmeticError):  # entrada absurda pode ser recusada; o que importa aqui é o tempo
            pass
    return chamar


_PROMPT = obter_prompt("MARIA_HELENA")
FUNCOES = {
    # mensagem do chat
    "extrair_dados": (CHAT, extracao.extrair_dados),
    "detectar_tipo_calculo": (CHAT, extracao.detectar_tipo_calculo),
    "pergunta_fora_do_calculo": (CHAT, extracao.pergunta_fora_do_calculo),
    "extrair_datas": (CHAT, extracao.extrair_datas),
    "parse_valor_br": (CHAT, _sem_erro(extracao.parse_valor_br)),
    "detectar_tipo_documento": (CHAT, tipos_documento.detectar_tipo_documento),
    "extrair_dados_documento": (CHAT, lambda t: [tipos_documento.extrair_dados_documento(tipo, t) for tipo in tipos_documento.TIPOS_DOCUMENTO]),
    "injecao.analisar": (CHAT, injecao.analisar),
    "injecao.limpar": (CHAT, injecao.limpar),
    "mascarar_identificadores (chat)": (CHAT, mascarar_identificadores),
    "Pseudonimizador.ocultar_valor": (CHAT, lambda t: Pseudonimizador().ocultar_valor(t)),
    # pergunta da busca na legislação
    "termos do BM25": (BUSCA, termos_bm25.termos),
    "consulta_fts": (BUSCA, termos_bm25.consulta_fts),
    "mascarar_identificadores (busca)": (BUSCA, mascarar_identificadores),
    # resposta da IA
    "citacoes": (RESPOSTA_DA_IA, citacoes),
    "Evidencias.acrescentar": (RESPOSTA_DA_IA, lambda t: Evidencias().acrescentar(t)),
    "conferir_citacoes": (RESPOSTA_DA_IA, lambda t: conferir_citacoes(t, [], Evidencias())),
    "vazou_prompt": (RESPOSTA_DA_IA, lambda t: injecao.vazou_prompt(t, _PROMPT)),
    "Pseudonimizador.revelar": (RESPOSTA_DA_IA, lambda t: Pseudonimizador().revelar(t)),
}


@pytest.mark.parametrize("extrator, texto, esperado", [
    (tipos_documento.extrair_dias_ferias, "30 dias de férias", 30),
    (tipos_documento.extrair_dias_ferias, "férias de 20 dias", 20),
    (tipos_documento.extrair_dias_ferias, "15dias ferias", 15),
    (tipos_documento.extrair_horas_extras, "10 horas extras", 10.0),
    (tipos_documento.extrair_horas_extras, "2,5 extras", 2.5),
    (tipos_documento.extrair_horas_extras, "1.5 hora extra", 1.5),
    (tipos_documento.extrair_faltas, "3 faltas no mês", 3),
    (tipos_documento.extrair_faltas, "faltou 2 dias", 2),
    (tipos_documento.extrair_dependentes, "tem 2 dependentes", 2),
    (tipos_documento.extrair_dependentes, "dependentes: 3", 3),
    (tipos_documento.extrair_salario, "ganha 2.500,00 reais", "2500.00"),
    (tipos_documento.extrair_salario, "R$ 3.000,00", "3000.00"),
    (tipos_documento.extrair_salario, "salário de 1500", "1500"),
    (tipos_documento.extrair_salario, "1800 reais por mês", "1800"),
    (tipos_documento.TIPOS_DOCUMENTO["decimo_terceiro"]["extratores"]["meses_trabalhados"], "trabalhou 7 meses", 7),
    (tipos_documento.TIPOS_DOCUMENTO["fgts"]["extratores"]["meses"], "são 12 meses", 12),
])
def test_os_extratores_com_padrao_sem_retrocesso_extraem_o_mesmo(extrator, texto, esperado):
    """Os padrões que começavam com um número solto ganharam (?<!\\d) e quantificadores possessivos: o resultado é o mesmo."""
    assert extrator(texto) == esperado


@pytest.mark.parametrize("nome", list(FUNCOES))
def test_entrada_adversaria_no_tamanho_maximo_termina_em_menos_de_200_ms(nome):
    tamanho, funcao = FUNCOES[nome]
    lentas = {}
    for familia, texto in familias(tamanho).items():
        tempos = []
        for _ in range(2):
            inicio = time.perf_counter()
            funcao(texto)
            tempos.append(time.perf_counter() - inicio)
        if min(tempos) >= LIMITE_S:
            lentas[familia] = f"{min(tempos) * 1000:.0f} ms"
    assert not lentas, f"{nome} ({tamanho} caracteres): {lentas}"
