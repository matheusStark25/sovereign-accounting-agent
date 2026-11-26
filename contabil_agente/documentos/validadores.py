"""Validadores de documentos brasileiros (com dígitos verificadores) e formatadores."""

from __future__ import annotations

import re
from typing import Callable, Optional, Pattern, Tuple


def so_digitos(valor: object) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def validar_cpf(valor: object) -> bool:
    cpf = so_digitos(valor)
    if len(cpf) != 11 or len(set(cpf)) == 1:
        return False
    for tamanho in (9, 10):
        soma = sum(int(cpf[i]) * (tamanho + 1 - i) for i in range(tamanho))
        digito = (soma * 10) % 11 % 10
        if digito != int(cpf[tamanho]):
            return False
    return True


def validar_cnpj(valor: object) -> bool:
    cnpj = so_digitos(valor)
    if len(cnpj) != 14 or len(set(cnpj)) == 1:
        return False
    for tamanho in (12, 13):
        pesos = list(range(tamanho - 7, 1, -1)) + list(range(9, 1, -1))
        soma = sum(int(cnpj[i]) * pesos[i] for i in range(tamanho))
        digito = 0 if soma % 11 < 2 else 11 - soma % 11
        if digito != int(cnpj[tamanho]):
            return False
    return True


def validar_pis(valor: object) -> bool:
    """PIS/PASEP/NIT (11 dígitos)."""
    pis = so_digitos(valor)
    if len(pis) != 11 or len(set(pis)) == 1:
        return False
    pesos = [3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    resto = sum(int(d) * p for d, p in zip(pis[:10], pesos)) % 11
    digito = 0 if resto < 2 else 11 - resto
    return digito == int(pis[10])


def validar_chave_acesso(valor: object) -> bool:
    """Chave de acesso de 44 dígitos (NF-e, NFC-e, CT-e): DV pelo módulo 11."""
    chave = so_digitos(valor)
    if len(chave) != 44:
        return False
    pesos = [2, 3, 4, 5, 6, 7, 8, 9]
    soma = sum(int(d) * pesos[i % 8] for i, d in enumerate(reversed(chave[:43])))
    resto = soma % 11
    digito = 0 if resto in (0, 1) else 11 - resto
    return digito == int(chave[43])


def formatar_cpf(valor: object) -> Optional[str]:
    cpf = so_digitos(valor)
    return f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}" if len(cpf) == 11 else None


def formatar_cnpj(valor: object) -> Optional[str]:
    c = so_digitos(valor)
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}" if len(c) == 14 else None


def mascarar_cpf(valor: object) -> str:
    """123.456.789-09 -> ***.456.789-** (para logs e auditoria)."""
    cpf = so_digitos(valor)
    return f"***.{cpf[3:6]}.{cpf[6:9]}-**" if len(cpf) == 11 else "***"


def mascarar_cnpj(valor: object) -> str:
    c = so_digitos(valor)
    return f"**.{c[2:5]}.{c[5:8]}/****-**" if len(c) == 14 else "***"


# Do mais longo para o mais curto: uma chave de acesso contém um CNPJ, que não pode ser trocado antes. Só casa o que passa no
# dígito verificador: número de lei, valor em reais ou data não são confundidos com identificador.
PADROES_DE_IDENTIFICADORES: Tuple[Tuple[str, "Pattern[str]", Callable[[object], bool]], ...] = (
    ("CHAVE", re.compile(r"(?<!\d)(?:\d{4}[ .]?){10}\d{4}(?!\d)"), validar_chave_acesso),
    ("CNPJ", re.compile(r"(?<!\d)\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?!\d)"), validar_cnpj),
    ("CPF", re.compile(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)"), validar_cpf),
    ("PIS", re.compile(r"(?<!\d)\d{3}\.?\d{5}\.?\d{2}-?\d(?!\d)"), validar_pis),
)


def mascarar_identificadores(texto: str) -> Tuple[str, int]:
    """Troca CPF, CNPJ, PIS e chave de acesso válidos por ``[CPF]``, ``[CNPJ]``, ``[PIS]`` e ``[CHAVE]``.

    Devolve o texto e quantos identificadores foram trocados. Diferente do ``Pseudonimizador`` do chat, a troca não tem
    volta: serve para o que é guardado (o índice da busca), não para o que vai e volta numa conversa.
    """
    total = 0
    for rotulo, padrao, valido in PADROES_DE_IDENTIFICADORES:
        def trocar(m: "re.Match[str]", rotulo: str = rotulo, valido: Callable[[object], bool] = valido) -> str:
            nonlocal total
            if not valido(so_digitos(m.group(0))):
                return m.group(0)
            total += 1
            return f"[{rotulo}]"

        texto = padrao.sub(trocar, texto)
    return texto, total
