"""FGTS: depósito mensal e multa rescisória.

* Empregado: 8% da remuneração (Lei 8.036/1990, art. 15).
* Aprendiz: 2% (art. 15, §7º).
* Empregado doméstico: 8% + 3,2% de indenização compensatória (LC 150/2015, art. 34, IV e V, e art. 22); os 3,2%
  substituem a multa de 40%, que não se aplica ao doméstico (art. 22, caput).
* Multa: 40% na dispensa sem justa causa (Lei 8.036/1990, art. 18, § 1º) e 20% no acordo, que é a metade dela
  (CLT, art. 484-A, I, b). A base é o saldo para fins rescisórios: todos os depósitos do contrato, com correção e
  juros, sem descontar os saques (Decreto 99.684/1990, art. 9º, § 1º), mais os depósitos da rescisão (art. 9º, § 3º).
  O saldo atual da conta não serve: depois de um saque-aniversário ou de um saque para moradia ele é menor.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Dict

from .errors import DadosInvalidos
from .money import ZERO, D, nao_negativo, q2

ALIQUOTA_FGTS = Decimal("0.08")
ALIQUOTAS_MENSAIS = {
    "empregado": ALIQUOTA_FGTS,
    "aprendiz": Decimal("0.02"),
    "domestico": Decimal("0.112"),
}
ALIQUOTA_MULTA = {"sem_justa_causa": Decimal("0.40"), "acordo": Decimal("0.20")}

# a base da multa como a lei manda (Lei 8.036/1990 e Decreto 99.684/1990 lidos no Planalto em 14/12/2026)
BASE_LEGAL_DA_MULTA = "Lei 8.036/1990, art. 18, § 1º; Decreto 99.684/1990, art. 9º, § 1º"
BASE_LEGAL_DA_MULTA_NO_ACORDO = "CLT, art. 484-A, I, b"
ROTULO_SALDO_DA_MULTA = "saldo para fins rescisórios do FGTS"
PEDIDO_DO_SALDO_DA_MULTA = (
    "Informe o saldo para fins rescisórios do FGTS, que está no extrato para fins rescisórios, para calcular a multa. "
    "Ele soma todos os depósitos do contrato com correção e juros, inclusive o que já foi sacado (saque-aniversário, "
    "moradia): o saldo atual da conta não serve, porque os saques não podem ser descontados "
    f"({BASE_LEGAL_DA_MULTA}). O motor não estima esse valor."
)


@dataclass(frozen=True)
class ResultadoFgts:
    categoria: str
    base: Decimal
    aliquota: Decimal
    valor: Decimal

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": "success",
            "categoria": self.categoria,
            "base": float(q2(self.base)),
            "aliquota": float(self.aliquota),
            "fgts": float(self.valor),
        }


def calcular_fgts_mensal(remuneracao, categoria: str = "empregado") -> ResultadoFgts:
    """Depósito mensal do FGTS sobre a remuneração do mês (já com adicionais e horas extras)."""
    nome = str(categoria).strip().lower()
    aliquota = ALIQUOTAS_MENSAIS.get(nome)
    if aliquota is None:
        raise DadosInvalidos(
            f"Categoria de FGTS desconhecida: {categoria!r}. Use: {', '.join(ALIQUOTAS_MENSAIS)}."
        )
    base = nao_negativo(D(remuneracao, "remuneração"), "remuneração")
    return ResultadoFgts(nome, base, aliquota, q2(base * aliquota))


def calcular_multa_fgts(saldo, tipo_rescisao: str, deposito_rescisorio=ZERO) -> Decimal:
    """Multa rescisória sobre (saldo para fins rescisórios + depósito da rescisão). Zero fora de dispensa sem justa causa
    e acordo.

    ``saldo`` é o saldo para fins rescisórios, que inclui o que já foi sacado; não é o saldo atual da conta.
    """
    aliquota = ALIQUOTA_MULTA.get(tipo_rescisao, ZERO)
    base = nao_negativo(D(saldo, ROTULO_SALDO_DA_MULTA), ROTULO_SALDO_DA_MULTA) + nao_negativo(
        D(deposito_rescisorio, "depósito rescisório"), "depósito rescisório"
    )
    return q2(base * aliquota)
