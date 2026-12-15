"""Extrai dados de cálculo de mensagens em português (valores, datas, tipo de rescisão...).

Determinístico e testável: serve de base quando o LLM não está disponível e como
validação das respostas do LLM. Nunca inventa um dado: o que não aparece não é devolvido.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

_NUM = r"\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?"
_DATA = r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4}|\d{2})"
_MILHAR = r"\d+(?:[.,]\d+)? ?(?:mil|k)\b"  # "3 mil", "4,5 mil", "9k"


def _sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


def normalizar(texto: str) -> str:
    return re.sub(r"\s+", " ", _sem_acento(texto.lower())).strip()


def parse_valor_br(texto: str) -> Optional[Decimal]:
    """'3.000,50' -> 3000.50 ; '3000' -> 3000 ; '3.000' -> 3000 ; '3k' / '3 mil' -> 3000."""
    s = normalizar(texto).replace("r$", "").strip()
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(k|mil)", s)
    if m:
        try:
            return Decimal(m.group(1).replace(",", ".")) * 1000
        except InvalidOperation:
            return None
    s = s.replace(" ", "")
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d{1,2})?", s):
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _datas_no_texto(texto: str) -> List[Tuple[int, int, date]]:
    achados = []
    for m in re.finditer(_DATA, texto):
        dia, mes, ano = int(m.group(1)), int(m.group(2)), m.group(3)
        ano_i = int(ano) + 2000 if len(ano) == 2 else int(ano)
        try:
            achados.append((m.start(), m.end(), date(ano_i, mes, dia)))
        except ValueError:
            continue
    return achados


_CTX_ADMISSAO = re.compile(r"(admiti|admiss|contratad|contrata[cç]|entrou|comecou|iniciou|inicio)")
_CTX_DEMISSAO = re.compile(r"(demiti|demiss|desligad|desligament|dispensad|saiu|saida|rescis|mandad[oa] embora|foi embora|termino)")


def extrair_datas(mensagem: str) -> Dict[str, Any]:
    """Atribui datas a admissão/demissão pelo contexto; sem contexto, a mais antiga é a admissão."""
    norm = normalizar(mensagem)
    # as posições devem valer para o texto normalizado: normaliza e procura de novo
    datas = _datas_no_texto(norm)
    saida: Dict[str, Any] = {}
    sem_contexto: List[date] = []
    for ini, _fim, d in datas:
        janela = norm[max(0, ini - 32): ini]
        if _CTX_ADMISSAO.search(janela) and "data_admissao" not in saida:
            saida["data_admissao"] = d.isoformat()
        elif _CTX_DEMISSAO.search(janela) and "data_demissao" not in saida:
            saida["data_demissao"] = d.isoformat()
        else:
            sem_contexto.append(d)
    if sem_contexto:
        if "data_admissao" not in saida and "data_demissao" not in saida and len(sem_contexto) >= 2:
            ordenadas = sorted(sem_contexto)
            saida["data_admissao"], saida["data_demissao"] = ordenadas[0].isoformat(), ordenadas[-1].isoformat()
        else:
            saida["datas_sem_contexto"] = [d.isoformat() for d in sem_contexto]
    return saida


def extrair_tipo_rescisao(norm: str) -> Optional[str]:
    if re.search(r"\bsem justa causa\b|\bdemitid[oa] sem\b|\bdispensa sem\b", norm):
        return "sem_justa_causa"
    if re.search(r"pedido de demissao|pediu demissao|pedi demissao|pediu pra sair|pedir demissao|se demitiu", norm):
        return "pedido_demissao"
    if re.search(r"\bacordo\b|comum acordo|484", norm):
        return "acordo"
    if re.search(r"\bjusta causa\b", norm):
        return "justa_causa"
    return None


def extrair_aviso(norm: str) -> Optional[str]:
    if re.search(r"nao cumpr|nao cumpriu|sem cumprir|nao trabalhou o aviso|nao trabalhado", norm):
        return "nao_cumprido"
    if re.search(r"aviso( previo)? indenizad|indenizou o aviso|aviso pago", norm) or re.search(r"indenizad[oa]", norm):
        return "indenizado"
    if re.search(r"aviso( previo)? trabalhad|cumpriu o aviso|cumpriu aviso|trabalhou o aviso|trabalhado", norm):
        return "trabalhado"
    return None


def _valor_apos(norm: str, padrao: str) -> Optional[Decimal]:
    # "3 mil" e "3k" primeiro: se o número viesse antes, "3 mil" virava R$ 3
    m = re.search(padrao + r"[^\d]{0,25}(?:r\$ ?)?(" + _MILHAR + r"|" + _NUM + r")", norm)
    return parse_valor_br(m.group(m.lastindex)) if m else None


# a base da multa do FGTS como a pessoa diz: "saldo para fins rescisorios (do fgts)", "saldo (do) fgts para fins
# rescisorios", "saldo rescisorio do fgts" ou só "saldo do fgts" (o texto já vem em minúsculas e sem acento)
_SALDO_DA_MULTA = (r"(?:saldo (?:(?:do |de |no )?(?:fgts|fundo de garantia) )?(?:para fins rescisorios|rescisorio)"
                   r"(?: do (?:fgts|fundo de garantia))?|saldo (?:do |de |no )?(?:fgts|fundo de garantia))")

_MODO_DARF = re.compile(r"\bdarf\b|vencimento|venceu|vencid|\bvence\b|paguei|pagou|pago em|pagamento em")
_CTX_VENCIMENTO = re.compile(r"(vencimento|venceu|vencid|vence)")
_CTX_PAGAMENTO = re.compile(r"(pag|quit|recolh)")


def extrair_datas_darf(norm: str) -> Dict[str, Any]:
    """Vencimento e pagamento do DARF pelo contexto da frase; data solta só se for a única."""
    saida: Dict[str, Any] = {}
    soltas: List[date] = []
    for ini, _fim, d in _datas_no_texto(norm):
        janela = norm[max(0, ini - 24): ini]
        if _CTX_VENCIMENTO.search(janela) and "vencimento" not in saida:
            saida["vencimento"] = d.isoformat()
        elif _CTX_PAGAMENTO.search(janela) and "pagamento" not in saida:
            saida["pagamento"] = d.isoformat()
        else:
            soltas.append(d)
    if soltas:
        saida["datas_sem_contexto"] = [d.isoformat() for d in soltas]
    return saida


def extrair_atividade_mei(norm: str) -> Optional[str]:
    if re.search(r"caminhone", norm):
        return "caminhoneiro"
    tem_comercio = re.search(r"comerc|industria|\bvenda", norm)
    tem_servico = re.search(r"servic", norm)
    if tem_comercio and tem_servico:
        return "comercio_e_servicos"
    if tem_servico:
        return "servicos"
    if tem_comercio:
        return "comercio"
    return None


def extrair_tipo_gps(norm: str) -> Optional[str]:
    if re.search(r"plano simplificado|simplificado|11 ?%", norm):
        return "plano_simplificado"
    if re.search(r"baixa renda|5 ?%", norm):
        return "baixa_renda"
    if re.search(r"facultativ", norm):
        return "facultativo"
    if re.search(r"contribuinte individual|autonom|\bci\b|20 ?%", norm):
        return "contribuinte_individual"
    return None


def extrair_regime(norm: str) -> Optional[str]:
    if re.search(r"simples nacional.{0,20}anexo (iv|4)|anexo (iv|4)", norm):
        return "simples_anexo_iv"
    if re.search(r"lucro presumido|presumido", norm):
        return "presumido"
    if re.search(r"lucro real", norm):
        return "real"
    if re.search(r"simples", norm):
        return "simples"
    return None


_MESES = ("janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")
_MES_ANO = r"\b(?:(" + "|".join(_MESES) + r")(?: de| do)? (\d{4})|(?<![/\d])(\d{1,2})/(\d{4}))\b"


def extrair_competencia(norm: str) -> Optional[str]:
    """Mês e ano ditos na frase ("setembro de 2026" ou "09/2026") como competência DD/MM/AAAA (dia 1)."""
    for m in re.finditer(_MES_ANO, norm):
        mes = _MESES.index(m.group(1)) + 1 if m.group(1) else int(m.group(3))
        ano = int(m.group(2) or m.group(4))
        if 1 <= mes <= 12 and 2000 <= ano <= 2100:
            return f"01/{mes:02d}/{ano}"
    return None


def extrair_dados(mensagem: str) -> Dict[str, Any]:
    """Devolve apenas o que foi dito na mensagem. Chaves compatíveis com ``calc.servico``."""
    norm = normalizar(mensagem)
    dados: Dict[str, Any] = {}

    modo_darf = bool(_MODO_DARF.search(norm))
    dados.update(extrair_datas_darf(norm) if modo_darf else extrair_datas(mensagem))
    atividade = extrair_atividade_mei(norm) if re.search(r"\bmei\b|microempreendedor|das\b", norm) else None
    if atividade:
        dados["atividade_mei"] = atividade
    tipo_gps = extrair_tipo_gps(norm) if re.search(r"\bgps\b|guia da previdencia|contribuinte|facultativ|autonom|simplificado|baixa renda", norm) else None
    if tipo_gps:
        dados["tipo_gps"] = tipo_gps
    regime = extrair_regime(norm) if re.search(r"pro.?labore|socio|regime|simples|presumido|lucro", norm) else None
    if regime:
        dados["regime"] = regime
    m = re.search(r"selic[^\d]{0,30}(\d+(?:[.,]\d+)?) ?%?", norm)
    if m:
        dados["selic_acumulada"] = parse_valor_br(m.group(1))

    # saldo para fins rescisórios do FGTS, a base da multa (antes do salário para não confundir os valores)
    texto_sem_fgts = norm
    saldo = _valor_apos(norm, _SALDO_DA_MULTA + r"(?: (?:de|e|eh|esta em|:))?")
    if saldo is not None:
        dados["saldo_fgts"] = saldo
        texto_sem_fgts = re.sub(_SALDO_DA_MULTA + r"[^\d]{0,25}(?:r\$ ?)?[\d.,]+", " ", norm)
    elif re.search(r"(sem|nao sei o|nao tenho o|nao tenho) (o )?saldo|saldo (nao sei|desconhecido)", norm):
        dados["recusou_saldo_fgts"] = True

    # competência dita por mês e ano ("setembro de 2026", "09/2026"): vale para a tabela certa e não pode virar valor
    competencia = extrair_competencia(re.sub(_DATA, " ", norm))  # sem as datas completas: "10/03/2023" não é a competência 03/2023
    if competencia:
        dados["competencia"] = competencia

    # remove datas (e mês/ano) para não virarem valores: "INSS em setembro de 2026" não é salário de R$ 2.026
    texto_valores = re.sub(_MES_ANO, " ", re.sub(_DATA, " ", texto_sem_fgts))

    prolabore = _valor_apos(texto_valores, r"pro.?labore(?: mensal)?(?: (?:de|e|eh|:))?")  # "pró-labore de 8 mil"
    if prolabore is not None and prolabore > 0:
        dados["prolabore"] = prolabore
    salario = _valor_apos(texto_valores, r"(?:salario(?: base| bruto| mensal)?|ganha(?:va)?|recebe(?:u|ndo)?|remuneracao)(?: (?:de|e|eh|era|:))?")
    if salario is None:
        m = re.search(r"r\$ ?(" + _NUM + r")", texto_valores)
        if m:
            salario = parse_valor_br(m.group(1))
    if salario is None:
        # "INSS de 5000", "imposto de renda sobre 6.500" (sem R$ nem a palavra salário)
        m = re.search(
            r"(?:inss|irrf|imposto(?: de renda)?|previdencia|contribuicao)[^\d]{0,25}(" + _MILHAR + r"|" + _NUM + r")\b",
            texto_valores,
        )
        if m:
            salario = parse_valor_br(m.group(1))
    if salario is not None and salario > 0:
        dados["salario"] = salario

    tipo = extrair_tipo_rescisao(norm)
    if tipo:
        dados["tipo_rescisao"] = tipo
    aviso = extrair_aviso(norm)
    if aviso:
        dados["aviso_previo"] = aviso

    m = re.search(r"(\d{1,2}) ?dependentes?", norm)
    if m:
        dados["dependentes"] = int(m.group(1))
    elif re.search(r"sem dependentes?|nenhum dependente|nao tem dependentes?", norm):
        dados["dependentes"] = 0

    m = re.search(r"(\d{1,2}) ?(?:meses|mes)\b", norm)
    if m and 1 <= int(m.group(1)) <= 12:
        dados["meses"] = int(m.group(1))

    m = re.search(r"(?:vend(?:er|a|endo|eu)|abono)[^\d]{0,15}(\d{1,2}) ?dias?", norm)
    if m:
        dados["dias_vendidos"] = int(m.group(1))
    m = re.search(r"(\d{1,2}) ?dias? de ferias|ferias de (\d{1,2}) ?dias?", norm)
    if m:
        dados["dias_ferias"] = int(m.group(1) or m.group(2))

    # (?<!\d) e \d++: sem isso, numa sequência longa de dígitos o \d+ recomeçava em cada posição e a busca ficava quadrática
    m = re.search(r"(?<!\d)(\d++) ?periodos? (?:de )?ferias vencid", norm) or re.search(r"(?<!\d)(\d++) ?ferias vencidas", norm)
    if m:
        dados["periodos_ferias_vencidas"] = int(m.group(1))
    elif re.search(r"ferias vencidas?", norm) and not re.search(r"(sem|nao tem|nao tinha|nenhuma) ferias vencidas?", norm):
        dados["periodos_ferias_vencidas"] = 1
    elif re.search(r"(sem|nao tem|nao tinha|nenhuma) ferias vencidas?", norm):
        dados["periodos_ferias_vencidas"] = 0

    pensao = _valor_apos(norm, r"pensao(?: alimenticia)?(?: (?:de|e|:))?")
    if pensao is not None:
        dados["pensao_alimenticia"] = pensao
    adicional = _valor_apos(norm, r"(?:periculosidade|insalubridade|adicional)(?: (?:de|e|:))?")
    if adicional is not None:
        dados["adicionais_mensais"] = adicional
    return dados


_PEDE_CALCULO = re.compile(r"\b(calcul|quanto|quero|preciso|faz|fazer|simul|gerar|emitir|valor|paguei|pagou|pago em|venceu|vencimento|atras|multa|juros)")
_PEDE_EXPLICACAO = re.compile(r"\b(explic|o que e|oque e|como funciona|para que serve|significa|me ensin)")


# Perguntas sobre um documento já enviado ou sobre a regra (prazo, direito, lei) não são pedido de cálculo: vão para a
# assistente, que consulta os documentos e explica. Sem isso, "tem problema no holerite que eu mandei?" abria um cálculo de folha.
_ENVIADO = re.compile(r"\bque (?:eu )?(?:mandei|enviei|anexei|subi|carreguei)\b|\b(?:documento|arquivo|anexo|upload)s?\b")
_SOBRE_DOCUMENTO = re.compile(r"\b(?:esse|este|nesse|neste|desse|deste|no|do|o|ultimo|meu) (?:holerite|contracheque|extrato|recibo|guia|darf|das)\b(?! de \d)")
_PERGUNTA_DE_REGRA = re.compile(
    r"\b(?:prazo|ate quando|quanto tempo|quando (?:devo|tenho|preciso|posso|e|vence)|pode|posso|devo|obrigatori|lei|artigo|direito|regra"
    r"|diferenca entre|faixas?|aliquotas?|tabela|teto|norma|portaria)\b"
)
# "quantos dias de férias...", "até que dia...", "qual a multa...", "dá para dividir...", "como fica o 13º de quem...": o que a lei
# diz, não uma conta. Vai para a assistente, que consulta a legislação e cita o artigo. Só sem valor na mensagem: "como fica a
# rescisão de quem ganha R$ 3.000?" e "qual a multa do FGTS de quem ganha 3 mil?" são pedidos de conta e seguem para o cálculo.
_PERGUNTA_DE_REGRA_SEM_VALOR = re.compile(
    r"\b(?:quantos dias|(?:ate )?que dia|antecedencia|qual (?:e )?(?:a|o) (?:multa|percentual|porcentagem)|da (?:para|pra)|como fica)\b"
)
_VALORES_DA_CONTA = ("salario", "saldo_fgts", "prolabore")
_PEDE_CONTA = re.compile(r"\b(?:calcul|recalcul|simul|gera|gerar|emit|monta|montar|prepara)|\bquanto\b(?! tempo)|\bqual (?:o|a) valor\b")


def pergunta_fora_do_calculo(mensagem: str) -> bool:
    """A mensagem fala de um documento enviado, da regra ou de conceito, e não pede conta."""
    norm = normalizar(mensagem)
    if _ENVIADO.search(norm):  # "o holerite que eu mandei": é sobre o documento, mesmo com verbo de conta
        return True
    if _PEDE_CONTA.search(norm):
        return False
    if _SOBRE_DOCUMENTO.search(norm) or _PERGUNTA_DE_REGRA.search(norm) or _PEDE_EXPLICACAO.search(norm):
        return True
    if not _PERGUNTA_DE_REGRA_SEM_VALOR.search(norm):
        return False
    dados = extrair_dados(mensagem)  # o mesmo extrator do cálculo: se ele acha salário, saldo ou pró-labore, é conta
    return not any(dados.get(campo) for campo in _VALORES_DA_CONTA)


def detectar_tipo_calculo(mensagem: str) -> Optional[str]:
    """Qual cálculo o usuário pediu, ou None se a mensagem não pede cálculo."""
    norm = normalizar(mensagem)
    if pergunta_fora_do_calculo(mensagem):
        return None
    # os tipos de encargos só disparam quando a mensagem PEDE cálculo; "me explique o DARF" é conversa e vai para o LLM
    pede_calculo = bool(_PEDE_CALCULO.search(norm) or re.search(r"r\$ ?\d", norm)) and not _PEDE_EXPLICACAO.search(norm)
    if pede_calculo:
        if re.search(r"\bdarf\b", norm):
            return "darf"
        if re.search(r"\bmei\b|microempreendedor", norm):
            return "das_mei"
        if re.search(r"\bgps\b|guia da previdencia", norm):
            return "gps"
        if re.search(r"pro.?labore", norm):
            return "prolabore"
    if re.search(r"rescis|demiss|demitid|demitir|demiti\b|desligad|desligament|dispensad|mandar embora|mandei embora|acerto|verbas rescis", norm):
        return "rescisao"
    if re.search(r"13|decimo terceiro|13o", norm) and not re.search(r"\b13\d{2,}", norm):
        return "decimo_terceiro"
    if re.search(r"\bferias\b", norm):
        return "ferias"
    if re.search(r"\bfolha\b|holerite|contracheque|contra cheque|recibo de pagamento", norm):
        return "folha"
    if re.search(r"\bfgts\b", norm) and re.search(r"mensal|deposito|quanto|calcul", norm):
        return "fgts"
    if re.search(r"\birrf\b|imposto de renda|\birpf\b|\bimposto\b", norm):
        return "irrf"
    if re.search(r"\binss\b|previdencia|contribuicao previdenciaria", norm):
        return "inss"
    return None
