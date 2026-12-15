"""O catálogo do conector remoto: só leitura e cálculo, uma ferramenta por cálculo.

Regras (as das lojas do Claude e do ChatGPT e as do próprio projeto):
- cada ferramenta tem ``title`` e as anotações explícitas: ``readOnlyHint`` verdadeiro, ``destructiveHint`` falso,
  ``idempotentHint`` verdadeiro e ``openWorldHint`` falso. Nenhuma grava, altera ou chama serviço externo: calculam com o
  motor do sistema e as tabelas oficiais, ou buscam no índice local das leis;
- as entradas são só valores, datas e opções fechadas. Nada de CPF, CNPJ, nome ou documento: campo que não está no esquema
  é recusado, com uma mensagem que diz por quê;
- a descrição diz o que a ferramenta faz e quando usar, sem mandar o modelo chamar outra ferramenta;
- erro de entrada volta como resultado com ``isError`` e uma mensagem que diz como corrigir (a era 2026-07-28 do MCP trata
  validação como erro da ferramenta, e as lojas recusam mensagem genérica);
- falta de dado não é erro: ``status: faltam_dados`` com a pergunta a fazer, como no chat;
- todo resultado leva um aviso curto de que é informativo (uso de alto risco, em finanças, pede aviso direto ao usuário).
"""

from __future__ import annotations

import logging
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Tuple

from contabil_agente.calc import servico
from contabil_agente.calc.errors import DadosInvalidos
from contabil_agente.calc.money import D

logger = logging.getLogger(__name__)

AVISO = ("Resultado informativo, calculado com as tabelas oficiais da competência. Confirme com um profissional de "
         "contabilidade antes de pagar, descontar ou assinar.")
SEM_DADO_PESSOAL = ("Este conector não recebe dados pessoais (CPF, CNPJ, PIS, nome, e-mail ou documentos). Envie só valores, "
                    "datas e as opções da ferramenta.")
_CAMPOS_PESSOAIS = re.compile(r"cpf|cnpj|pis|nis|rg\b|nome|name|email|e_mail|telefone|phone|endereco|address|documento|"
                              r"document|arquivo|file|chave_nfe|matricula|nascimento|birth", re.IGNORECASE)

SERVIDOR = {"name": "sovereign-accounting-agent", "title": "Sovereign Accounting Agent", "version": "1.1.0"}
INSTRUCOES = (
    "Brazilian payroll and tax calculations (CLT terminations, vacation, 13th salary, payslip, INSS, IRRF, FGTS, pro-labore, "
    "GPS, MEI DAS, late DARF), official INSS/IRRF tables, and a search over the official text of Brazilian laws. Every amount "
    "comes from the server's decimal calculation engine with the official tables of the reference month, so the numbers in "
    "a result are final. A result with status 'faltam_dados' lists the information still needed from the user. Results are "
    "informative and carry a short notice ('aviso') recommending review by an accounting professional. Inputs are amounts, "
    "dates and fixed options only: no names, tax IDs or documents."
)

ANOTACOES = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}

# ---------------------------------------------------------------------------------------------------- tipos de campo
_DATA = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$|^(\d{2})/(\d{2})/(\d{4})$")
_COMPETENCIA = re.compile(r"^(\d{4})-(\d{1,2})$|^(\d{1,2})/(\d{4})$")
MAXIMO_EM_REAIS = Decimal("100000000")  # cem milhões: acima disso é engano de digitação, não um salário


def _dinheiro(descricao: str, rotulo: str, positivo: bool = False) -> Dict[str, Any]:
    regra: Dict[str, Any] = {"type": "number", "maximum": float(MAXIMO_EM_REAIS), "description": descricao, "x-rotulo": rotulo}
    regra["exclusiveMinimum" if positivo else "minimum"] = 0
    return regra


def _inteiro(descricao: str, rotulo: str, minimo: int, maximo: int) -> Dict[str, Any]:
    return {"type": "integer", "minimum": minimo, "maximum": maximo, "description": descricao, "x-rotulo": rotulo}


def _opcao(descricao: str, rotulo: str, valores: List[str]) -> Dict[str, Any]:
    return {"type": "string", "enum": list(valores), "description": descricao, "x-rotulo": rotulo}


def _data(descricao: str, rotulo: str) -> Dict[str, Any]:
    return {"type": "string", "format": "date", "pattern": _DATA.pattern, "description": descricao + " Format YYYY-MM-DD.",
            "x-rotulo": rotulo}


COMPETENCIA = {"type": "string", "pattern": _COMPETENCIA.pattern, "x-rotulo": "o mês de referência (AAAA-MM)",
               "description": "Reference month (competência) in the format YYYY-MM, e.g. 2026-12. Defaults to the current month "
                              "in Brazil. It selects the official tables in force."}
SALARIO = _dinheiro("Gross monthly base salary in BRL, e.g. 3500.00.", "o salário bruto mensal", positivo=True)
DEPENDENTES = _inteiro("Number of dependents for income tax (IRRF). Default 0.", "o número de dependentes para o IRRF", 0, 30)
ADICIONAIS = _dinheiro("Fixed monthly additions in BRL that are part of the pay (e.g. hazard or night premium). Default 0.",
                       "os adicionais fixos mensais")
MEDIA_VARIAVEIS = _dinheiro("Monthly average of variable pay in BRL (overtime, commissions) to include. Default 0.",
                            "a média mensal das verbas variáveis")
PENSAO = _dinheiro("Court-ordered alimony deducted from pay, in BRL. Default 0.", "a pensão alimentícia descontada")


def _ferramenta(nome: str, titulo: str, descricao: str, propriedades: Dict[str, Dict[str, Any]], obrigatorios: List[str],
                **extras: Any) -> Dict[str, Any]:
    return {"name": nome, "title": titulo, "description": descricao,
            "inputSchema": {"type": "object", "properties": propriedades, "required": obrigatorios, "additionalProperties": False},
            "annotations": {"title": titulo, **ANOTACOES}, **extras}


def _publico(definicao: Dict[str, Any]) -> Dict[str, Any]:
    """A definição como sai no tools/list: sem as chaves internas ``x-rotulo`` (o rótulo da pergunta em português)."""
    esquema = definicao["inputSchema"]
    propriedades = {n: {k: v for k, v in r.items() if not k.startswith("x-")} for n, r in esquema["properties"].items()}
    return {**definicao, "inputSchema": {**esquema, "properties": propriedades}}


def _definicoes_de_calculo() -> List[Dict[str, Any]]:
    return [
        _ferramenta(
            "calcular_rescisao", "Calcular rescisão trabalhista",
            "Calculates a Brazilian employment termination settlement (rescisão, CLT) from the salary, the termination type and "
            "the hiring and termination dates: salary balance, notice period (aviso prévio, including the extra days per year "
            "worked), proportional and overdue vacation with the 1/3 bonus, proportional 13th salary, the FGTS fine and the INSS "
            "and IRRF withholdings, each line with its legal basis. Use it when someone asks how much an employee receives when "
            "leaving a job (dismissal without cause, for cause, resignation or mutual agreement).",
            {
                "salario": SALARIO,
                "tipo_rescisao": _opcao("Termination type: sem_justa_causa (dismissal without cause), justa_causa (for cause), "
                                        "pedido_demissao (resignation) or acordo (mutual agreement, CLT art. 484-A).",
                                        "o tipo da rescisão", ["sem_justa_causa", "justa_causa", "pedido_demissao", "acordo"]),
                "data_admissao": _data("Hiring date.", "a data de admissão"),
                "data_demissao": _data("Termination date (last day of the contract).", "a data de demissão"),
                "aviso_previo": _opcao("Notice period: trabalhado (worked) or indenizado (paid in lieu) for dismissal without "
                                       "cause or agreement; trabalhado or nao_cumprido (not served) for resignation. Not used "
                                       "for justa_causa.", "como foi o aviso prévio", ["trabalhado", "indenizado", "nao_cumprido"]),
                "saldo_fgts": _dinheiro("FGTS balance for termination purposes (saldo para fins rescisórios) in BRL, from "
                                        "the FGTS statement: every deposit of the employment contract with correction and "
                                        "interest, including amounts already withdrawn (saque-aniversário, housing). The "
                                        "current account balance is not the base, because withdrawals cannot be deducted "
                                        "(Law 8,036/1990, art. 18, § 1; Decree 99,684/1990, art. 9, § 1). The tool adds the "
                                        "FGTS on the termination pay; if the previous month's deposit is still unpaid, add it "
                                        "here. Optional: without it the fine is not calculated and the result says so.",
                                        "o saldo para fins rescisórios do FGTS (inclui os saques)"),
                "ferias_vencidas": _inteiro("Number of full vacation periods already earned and not taken (0 to 2). Default 0.",
                                            "os períodos de férias vencidas", 0, 2),
                "dependentes": DEPENDENTES,
                "adicionais_mensais": ADICIONAIS,
                "media_variaveis": MEDIA_VARIAVEIS,
                "pensao_alimenticia": PENSAO,
            },
            ["salario", "tipo_rescisao", "data_admissao", "data_demissao"],
        ),
        _ferramenta(
            "calcular_ferias", "Calcular férias",
            "Calculates Brazilian vacation pay (férias, CLT): the vacation salary, the constitutional 1/3 bonus, the optional "
            "sale of up to 10 days (abono pecuniário) and the INSS and IRRF withholdings, with the official tables of the "
            "reference month. Use it for questions about how much an employee receives for vacation.",
            {
                "salario": SALARIO,
                "dias_ferias": _inteiro("Vacation days taken (1 to 30). Default 30.", "quantos dias de férias", 1, 30),
                "dias_vendidos": _inteiro("Days sold back to the employer (abono pecuniário, 0 to 10). Default 0.",
                                          "quantos dias foram vendidos", 0, 10),
                "dependentes": DEPENDENTES,
                "adicionais_mensais": ADICIONAIS,
                "media_variaveis": MEDIA_VARIAVEIS,
                "competencia": COMPETENCIA,
            },
            ["salario"],
        ),
        _ferramenta(
            "calcular_decimo_terceiro", "Calcular 13º salário",
            "Calculates the Brazilian 13th salary (décimo terceiro) for the months worked in the year (1 to 12): the gross "
            "amount, the INSS and IRRF withheld on it and the deduction of an advance already paid, with the official tables of "
            "the reference month. Use it for questions about the 13th salary or its installments.",
            {
                "salario": SALARIO,
                "meses": _inteiro("Months worked in the year that count for the 13th salary (1 to 12).",
                                  "quantos meses contam para o 13º", 1, 12),
                "adiantamento_13": _dinheiro("Advance (first installment) already paid, in BRL. Default 0.",
                                             "o adiantamento do 13º já pago"),
                "dependentes": DEPENDENTES,
                "adicionais_mensais": ADICIONAIS,
                "media_variaveis": MEDIA_VARIAVEIS,
                "competencia": COMPETENCIA,
            },
            ["salario", "meses"],
        ),
        _ferramenta(
            "calcular_inss", "Calcular INSS do empregado",
            "Calculates the employee's monthly INSS social security contribution on a salary with the progressive brackets of "
            "the reference month, showing the amount in each bracket and the contribution ceiling (teto). Use it when only the "
            "INSS of a salary is asked.",
            {"salario": SALARIO, "competencia": COMPETENCIA},
            ["salario"],
        ),
        _ferramenta(
            "calcular_irrf", "Calcular IRRF mensal",
            "Calculates the monthly Brazilian income tax withheld on a salary (IRRF): legal deductions or the simplified "
            "discount, whichever is better, dependents, alimony and the reduction of Law 15,270/2025 for the 2026 tables. When "
            "the INSS amount is not given, it is calculated from the salary. Use it when the income tax on a salary is asked.",
            {
                "salario": SALARIO,
                "dependentes": DEPENDENTES,
                "inss": _dinheiro("INSS already withheld in the month, in BRL. Optional.", "o INSS descontado no mês"),
                "pensao_alimenticia": PENSAO,
                "competencia": COMPETENCIA,
            },
            ["salario"],
        ),
        _ferramenta(
            "calcular_fgts", "Calcular FGTS mensal",
            "Calculates the monthly FGTS deposit owed by the employer on a salary: 8% for employees, 2% for apprentices and "
            "11.2% for domestic workers (8% plus the 3.2% indemnity reserve). Use it when the monthly FGTS amount is asked.",
            {
                "salario": SALARIO,
                "categoria": _opcao("Worker category: empregado (default), aprendiz or domestico.", "a categoria do trabalhador",
                                    ["empregado", "aprendiz", "domestico"]),
            },
            ["salario"],
        ),
        _ferramenta(
            "calcular_folha", "Calcular holerite (folha mensal)",
            "Calculates a monthly payslip (holerite): gross earnings (salary, fixed additions, overtime amount and its paid "
            "weekly rest, other earnings), INSS, IRRF, alimony, transportation voucher discount (up to 6% of the salary) and "
            "other deductions, the net pay and the employer's FGTS deposit, with the official tables of the reference month. "
            "Overtime is an amount in BRL, not a number of hours. Use it to build or check a monthly payslip.",
            {
                "salario": SALARIO,
                "horas_extras": _dinheiro("Overtime amount for the month in BRL (already calculated). Default 0.",
                                          "o valor das horas extras do mês"),
                "dsr_horas_extras": _dinheiro("Paid weekly rest (DSR) on overtime, in BRL. Default 0.", "o DSR das horas extras"),
                "outros_proventos": _dinheiro("Other taxable earnings in BRL. Default 0.", "outros proventos"),
                "adicionais_mensais": ADICIONAIS,
                "dependentes": DEPENDENTES,
                "pensao_alimenticia": PENSAO,
                "custo_vale_transporte": _dinheiro("Monthly cost of the transportation voucher in BRL; the employee pays up to "
                                                   "6% of the salary. Default 0.", "o custo do vale-transporte"),
                "outros_descontos": _dinheiro("Other deductions in BRL. Default 0.", "outros descontos"),
                "categoria": _opcao("Worker category for FGTS: empregado (default), aprendiz or domestico.",
                                    "a categoria do trabalhador", ["empregado", "aprendiz", "domestico"]),
                "competencia": COMPETENCIA,
            },
            ["salario"],
        ),
        _ferramenta(
            "calcular_prolabore", "Calcular pró-labore",
            "Calculates a business partner's monthly pro-labore: the partner's 11% INSS (up to the ceiling), the IRRF and, when "
            "the tax regime requires it (Lucro Presumido, Lucro Real or Simples Nacional Annex IV), the company's 20% employer "
            "contribution, with the official tables of the reference month. Use it for questions about a partner's pro-labore.",
            {
                "prolabore": _dinheiro("Monthly pro-labore amount in BRL.", "o valor do pró-labore mensal", positivo=True),
                "regime": _opcao("Company tax regime: simples (Simples Nacional annexes I, II, III and V, default), "
                                 "simples_anexo_iv, presumido or real.", "o regime tributário da empresa",
                                 ["simples", "simples_anexo_iv", "presumido", "real"]),
                "dependentes": DEPENDENTES,
                "competencia": COMPETENCIA,
            },
            ["prolabore"],
        ),
        _ferramenta(
            "calcular_gps", "Calcular GPS de autônomo ou facultativo",
            "Calculates the monthly INSS payment slip (GPS) of an individual contributor: self-employed (contribuinte_individual, "
            "20% of the contribution base), optional contributor (facultativo, 20%), simplified plan (11% of the minimum wage) "
            "or low-income optional contributor (5% of the minimum wage), with the official values of the reference month.",
            {
                "tipo_gps": _opcao("Contributor type: contribuinte_individual, facultativo, plano_simplificado or baixa_renda.",
                                   "o tipo de contribuinte da GPS",
                                   ["contribuinte_individual", "facultativo", "plano_simplificado", "baixa_renda"]),
                "base": _dinheiro("Monthly contribution base in BRL; required for contribuinte_individual and facultativo.",
                                  "a base de contribuição mensal", positivo=True),
                "competencia": COMPETENCIA,
            },
            ["tipo_gps"],
        ),
        _ferramenta(
            "calcular_das_mei", "Calcular DAS do MEI",
            "Calculates the monthly DAS of a Brazilian micro-entrepreneur (MEI): INSS (5% of the minimum wage, 12% for truck "
            "drivers) plus the fixed ICMS and/or ISS of the activity, for the reference month.",
            {
                "atividade_mei": _opcao("MEI activity: comercio (trade or industry), servicos (services), comercio_e_servicos "
                                        "or caminhoneiro (truck driver).", "a atividade do MEI",
                                        ["comercio", "servicos", "comercio_e_servicos", "caminhoneiro"]),
                "competencia": COMPETENCIA,
            },
            ["atividade_mei"],
        ),
        _ferramenta(
            "calcular_darf_em_atraso", "Calcular DARF em atraso",
            "Calculates a late Brazilian federal tax payment (DARF, Law 9,430/1996): late fee of 0.33% per day capped at 20% "
            "and SELIC interest plus 1% in the payment month, from the principal, the due date and the payment date. When full "
            "months passed between the two dates, the accumulated SELIC rate published by the Federal Revenue is required and "
            "the result asks for it instead of estimating.",
            {
                "valor_principal": _dinheiro("Principal tax amount in BRL.", "o valor principal do DARF", positivo=True),
                "vencimento": _data("Due date.", "a data de vencimento"),
                "pagamento": _data("Payment date.", "a data do pagamento"),
                "selic_acumulada": {"type": "number", "minimum": 0, "maximum": 1000, "x-rotulo": "a SELIC acumulada (%)",
                                    "description": "Accumulated SELIC rate in percent, from the month after the due date "
                                                   "until the month before the payment (e.g. 10.5). Required only when the "
                                                   "result asks for it."},
                "codigo_receita": {"type": "string", "pattern": r"^\d{4}$", "x-rotulo": "o código da receita",
                                   "description": "Optional 4-digit revenue code of the DARF (e.g. 0561)."},
            },
            ["valor_principal", "vencimento", "pagamento"],
        ),
        _ferramenta(
            "consultar_tabela_vigente", "Consultar tabela do INSS ou do IRRF",
            "Returns the official monthly INSS or IRRF table in force in a reference month: brackets, rates, deductions, the "
            "ceiling and the legal act that published it. Use it when someone asks for the table itself, not for a calculation.",
            {
                "tributo": _opcao("Which table: inss or irrf.", "qual tabela (inss ou irrf)", ["inss", "irrf"]),
                "competencia": COMPETENCIA,
            },
            ["tributo"],
        ),
    ]


_DEFINICAO_LEGISLACAO = (
    "consultar_legislacao", "Consultar a legislação",
    "Searches the official text of Brazilian labor and tax laws in force (compiled text from planalto.gov.br) and returns the "
    "excerpts that answer a question, each with its exact citation (law, article, paragraph) and a link to the official source. "
    "It does not calculate amounts. Use it for questions about what the law says: deadlines, number of days, percentages, "
    "rights, obligations and fines. Laws in the base: {leis}.",
)

# a ferramenta do catálogo -> o tipo do motor de cálculo e os campos que mudam de nome
_CALCULOS: Dict[str, Tuple[str, Dict[str, str]]] = {
    "calcular_rescisao": ("rescisao", {"ferias_vencidas": "periodos_ferias_vencidas"}),
    "calcular_ferias": ("ferias", {}),
    "calcular_decimo_terceiro": ("decimo_terceiro", {}),
    "calcular_inss": ("inss", {}),
    "calcular_irrf": ("irrf", {}),
    "calcular_fgts": ("fgts", {}),
    "calcular_folha": ("folha", {}),
    "calcular_prolabore": ("prolabore", {}),
    "calcular_gps": ("gps", {}),
    "calcular_das_mei": ("das_mei", {}),
    "calcular_darf_em_atraso": ("darf", {}),
}
_SINONIMOS = {"pedido_de_demissao": "pedido_demissao", "demissao_sem_justa_causa": "sem_justa_causa",
              "dispensa_sem_justa_causa": "sem_justa_causa", "por_justa_causa": "justa_causa", "comum_acordo": "acordo",
              "acordo_mutuo": "acordo", "nao_trabalhado": "nao_cumprido", "domestica": "domestico", "lucro_presumido": "presumido",
              "lucro_real": "real", "simples_nacional": "simples", "comercio_e_servico": "comercio_e_servicos"}


def _normalizar_opcao(valor: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", valor).encode("ascii", "ignore").decode()
    chave = re.sub(r"[\s\-]+", "_", sem_acento.strip().lower())
    return _SINONIMOS.get(chave, chave)


def _numero(valor: Any) -> Optional[Decimal]:
    if isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float, Decimal, str)):
        try:
            return D(valor)
        except DadosInvalidos:
            return None
    return None


def _data_valida(texto: str) -> bool:
    m = _DATA.match(texto)
    if not m:
        return False
    ano, mes, dia = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(6), m.group(5), m.group(4))
    try:
        quando = date(int(ano), int(mes), int(dia))
    except ValueError:
        return False
    return 1940 <= quando.year <= 2100


def _conferir(nome: str, regra: Dict[str, Any], valor: Any) -> Tuple[Any, Optional[str]]:
    """O valor como o motor recebe, ou a mensagem que diz como corrigir."""
    tipo = regra["type"]
    if tipo in ("number", "integer"):
        numero = _numero(valor)
        exemplo = "um número inteiro" if tipo == "integer" else "um número (use ponto para os centavos, ex.: 3500.50)"
        if numero is None or (tipo == "integer" and numero != numero.to_integral_value()):
            return None, f"{nome}: informe {exemplo}; recebi {valor!r}."
        if "minimum" in regra and numero < Decimal(str(regra["minimum"])):
            return None, f"{nome}: o mínimo é {regra['minimum']}; recebi {valor!r}."
        if "exclusiveMinimum" in regra and numero <= Decimal(str(regra["exclusiveMinimum"])):
            return None, f"{nome}: precisa ser maior que {regra['exclusiveMinimum']}; recebi {valor!r}."
        if "maximum" in regra and numero > Decimal(str(regra["maximum"])):
            return None, f"{nome}: o máximo é {Decimal(str(regra['maximum'])).normalize():f}; recebi {valor!r}."
        return (int(numero) if tipo == "integer" else numero), None
    if not isinstance(valor, str):
        return None, f"{nome}: informe um texto; recebi {valor!r}."
    texto = valor.strip()
    if "enum" in regra:
        if texto in regra["enum"]:
            return texto, None
        opcoes = {_normalizar_opcao(o): o for o in regra["enum"]}
        opcao = opcoes.get(_normalizar_opcao(texto))
        if opcao is None:
            return None, f"{nome}: use uma destas opções: {', '.join(regra['enum'])}; recebi {valor!r}."
        return opcao, None
    if regra.get("format") == "date":
        if not _data_valida(texto):
            return None, f"{nome}: informe uma data válida no formato AAAA-MM-DD (ex.: 2026-03-31); recebi {valor!r}."
        return texto, None
    if regra is COMPETENCIA or nome == "competencia":
        m = _COMPETENCIA.match(texto)
        mes = int((m.group(2) or m.group(3))) if m else 0
        if not m or not 1 <= mes <= 12:
            return None, f"{nome}: informe o mês no formato AAAA-MM (ex.: 2026-12); recebi {valor!r}."
        return texto, None
    if "pattern" in regra and not re.match(regra["pattern"], texto):
        return None, f"{nome}: formato inválido ({regra['description']}); recebi {valor!r}."
    minimo, maximo = regra.get("minLength", 0), regra.get("maxLength", 10_000)
    if not minimo <= len(texto) <= maximo:
        return None, f"{nome}: o texto precisa ter de {minimo} a {maximo} caracteres."
    return texto, None


def validar(definicao: Dict[str, Any], argumentos: Dict[str, Any]) -> Dict[str, Any]:
    """Confere os argumentos contra o esquema. Devolve ``{"status": "ok", "dados": ...}``, ``faltam_dados`` (com a pergunta)
    ou ``erro`` (com o que corrigir)."""
    esquema = definicao["inputSchema"]
    propriedades, obrigatorios = esquema["properties"], esquema.get("required", [])
    desconhecidos = sorted(k for k in argumentos if k not in propriedades)
    if desconhecidos:
        pessoais = [k for k in desconhecidos if _CAMPOS_PESSOAIS.search(k)]
        mensagem = SEM_DADO_PESSOAL if pessoais else (
            f"Campos não aceitos: {', '.join(desconhecidos)}. Os campos desta ferramenta são: {', '.join(propriedades)}.")
        return {"status": "erro", "codigo": "entrada_invalida", "mensagem": mensagem}
    dados: Dict[str, Any] = {}
    problemas: List[str] = []
    faltando: List[str] = []
    for nome, regra in propriedades.items():
        valor = argumentos.get(nome)
        if valor is None or (isinstance(valor, str) and not valor.strip()):
            if nome in obrigatorios:
                faltando.append(nome)
            continue
        convertido, problema = _conferir(nome, regra, valor)
        if problema:
            problemas.append(problema)
        else:
            dados[nome] = convertido
    if problemas:
        return {"status": "erro", "codigo": "entrada_invalida", "mensagem": " ".join(problemas)}
    if faltando:
        rotulos = [propriedades[n].get("x-rotulo", n) for n in faltando]
        pergunta = (f"Para calcular, preciso de {rotulos[0]}." if len(rotulos) == 1
                    else "Para calcular, preciso de: " + "; ".join(rotulos) + ".")
        return {"status": "faltam_dados", "faltando": faltando, "pergunta": pergunta}
    return {"status": "ok", "dados": dados}


class CatalogoDoConector:
    """As ferramentas do conector remoto, com o esquema, o título e as anotações que as lojas pedem.

    ``legislacao``: a busca na legislação (``contabil_agente.rag``); sem ela, ``consultar_legislacao`` fica de fora.
    ``hoje``: a data de hoje no Brasil (para a competência padrão); os testes passam uma data fixa.
    """

    def __init__(self, legislacao: Any = None, hoje: Optional[Callable[[], date]] = None):
        from contabil_agente.chat.ferramentas import Ferramentas  # importado aqui: o chat importa os agentes

        self._hoje = hoje or hoje_no_brasil
        self._chat = Ferramentas("conector", legislacao=legislacao)
        self._legislacao = legislacao
        definicoes = _definicoes_de_calculo()
        if legislacao is not None:
            nome, titulo, descricao = _DEFINICAO_LEGISLACAO
            leis = ", ".join(str(f.get("sigla") or f.get("id")) for f in legislacao.fontes.values())
            fontes = list(legislacao.fontes)
            definicoes.append(_ferramenta(nome, titulo, descricao.format(leis=leis), {
                "pergunta": {"type": "string", "minLength": 3, "maxLength": 500, "x-rotulo": "a pergunta",
                             "description": "The question in plain words, in Portuguese or English (3 to 500 characters). "
                                            "Do not include names or tax IDs."},
                "fonte": {"type": "string", "enum": fontes, "x-rotulo": "a lei",
                          "description": "Optional: restrict the search to one law."},
                "quantidade": _inteiro("How many excerpts to return (1 to 8). Default 5.", "quantos trechos", 1, 8),
            }, ["pergunta"]))
        self._definicoes = {d["name"]: d for d in definicoes}
        self._publicas = [_publico(d) for d in definicoes]

    def definicoes(self) -> List[Dict[str, Any]]:
        return self._publicas

    def nomes(self) -> List[str]:
        return [d["name"] for d in self._publicas]

    def executar(self, nome: str, argumentos: Dict[str, Any]) -> Dict[str, Any]:
        definicao = self._definicoes.get(nome)
        if definicao is None:
            return {"status": "erro", "codigo": "ferramenta_desconhecida", "mensagem": f"Ferramenta desconhecida: {nome}."}
        conferido = validar(definicao, argumentos)
        if conferido["status"] != "ok":
            return conferido
        dados = conferido["dados"]
        try:
            if nome in _CALCULOS:
                tipo, renomear = _CALCULOS[nome]
                motor = {renomear.get(k, k): v for k, v in dados.items()}
                resultado = servico.calcular(tipo, motor, hoje=self._hoje())
            elif nome == "consultar_tabela_vigente":
                competencia = dados.get("competencia") or f"{self._hoje():%Y-%m}"
                resultado = self._chat.executar("tabela_vigente", {"tributo": dados["tributo"], "competencia": competencia})
            else:  # consultar_legislacao
                resultado = self._chat.executar("consultar_legislacao", dados)
        except Exception as exc:  # noqa: BLE001 - o motor já devolve status; isto é falha inesperada
            logger.error("Conector: %s falhou (%s)", nome, type(exc).__name__)
            return {"status": "erro", "codigo": "falha_interna",
                    "mensagem": "O cálculo falhou por um erro interno do servidor. Tente de novo em instantes; se continuar, "
                                "abra um chamado no suporte do conector."}
        if isinstance(resultado, dict) and resultado.get("codigo") == "competencia_sem_tabela":
            # a mensagem do motor fala com quem mantém o sistema ("atualize o arquivo de tabelas"); quem usa o conector
            # precisa saber o que o conector cobre
            mensagem = re.sub(r"\s*Atualize contabil_agente/\S+", "", str(resultado.get("mensagem", ""))).strip()
            resultado["mensagem"] = (f"{mensagem} O conector só calcula competências que têm a tabela oficial carregada e não "
                                     "estima valores de outros períodos.").strip()
        if nome != "consultar_legislacao":
            resultado["aviso"] = AVISO
        return resultado


def hoje_no_brasil() -> date:
    """A data de hoje em Brasília (o servidor roda em UTC; perto da meia-noite a competência mudaria antes da hora)."""
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    except Exception:  # noqa: BLE001 - sem a base de fusos (tzdata), fica o UTC menos 3 horas
        from datetime import timedelta, timezone

        return datetime.now(timezone(timedelta(hours=-3))).date()
