"""Registro de uso do conector: conta sem guardar quem é quem (sem IP, sem argumento), troca e apaga o sal todo dia e todo
mês, estima quem voltou, apaga o que passou da retenção e exporta CSV sem código de visitante."""

import csv
import io
from datetime import datetime, timedelta, timezone

import pytest

from contabil_agente.conector.uso import RETENCAO_DIAS, Evento, RegistroDeUso

BRASILIA = timezone(timedelta(hours=-3))


class Relogio:
    def __init__(self, inicio):
        self.agora = inicio

    def __call__(self):
        return self.agora


@pytest.fixture
def relogio():
    return Relogio(datetime(2026, 12, 11, 10, 30, tzinfo=BRASILIA))


@pytest.fixture
def registro(tmp_path, relogio):
    r = RegistroDeUso(tmp_path / "conector.db", agora=relogio)
    yield r
    r.fechar()


def chamada(sinal="198.51.100.7|Mozilla/5.0", base="rede", cliente="claude", ferramenta="calcular_inss", resultado="ok", ms=12):
    return Evento("chamada", cliente, resultado, ferramenta, "claude-ai", "2025-06-18", ms, sinal, base)


def test_nao_grava_ip_navegador_nem_o_id_do_cliente(registro, tmp_path):
    registro.registrar(chamada(sinal="203.0.113.99|AgenteSecreto/1.0"))
    registro.registrar(chamada(sinal="openai-subject-abc123", base="usuario", cliente="chatgpt"))
    registro.fechar()
    bruto = b"".join(p.read_bytes() for p in tmp_path.iterdir() if p.name.startswith("conector.db"))
    for proibido in (b"203.0.113.99", b"AgenteSecreto", b"openai-subject-abc123"):
        assert proibido not in bruto


def test_mesmo_visitante_no_mesmo_dia_conta_uma_vez(registro):
    for _ in range(3):
        registro.registrar(chamada())
    registro.registrar(chamada(sinal="198.51.100.8|Mozilla/5.0"))
    totais = registro.resumo(1)["totais"]
    assert totais["chamadas"] == 4 and totais["usuarios_hoje"] == 2 and totais["usuarios_no_mes"] == 2


def test_o_sal_do_dia_muda_e_o_antigo_some(registro, relogio):
    registro.registrar(chamada())
    sal_de_ontem = registro._db.execute("SELECT sal FROM sais WHERE escopo = 'dia'").fetchone()[0]
    codigo_de_ontem = registro._db.execute("SELECT visitante_dia FROM eventos").fetchone()[0]
    relogio.agora += timedelta(days=1)
    registro.registrar(chamada())
    sais = [bytes(r[0]) for r in registro._db.execute("SELECT sal FROM sais WHERE escopo = 'dia'")]
    assert sais and bytes(sal_de_ontem) not in sais  # um sal por escopo: o de ontem foi regravado
    codigos = [r[0] for r in registro._db.execute("SELECT visitante_dia FROM eventos ORDER BY id")]
    assert codigos[0] == codigo_de_ontem and codigos[1] != codigo_de_ontem  # o mesmo visitante não se liga entre dias


def test_quem_volta_em_outro_dia_do_mes_e_contado(registro, relogio):
    registro.registrar(chamada(sinal="a"))
    registro.registrar(chamada(sinal="b"))
    relogio.agora += timedelta(days=2)
    registro.registrar(chamada(sinal="a"))
    totais = registro.resumo(30)["totais"]
    assert totais["usuarios_no_mes"] == 2 and totais["usuarios_que_voltaram_no_mes"] == 1


def test_quem_volta_por_mes_por_faixa_de_dias_e_por_ferramenta(registro, relogio):
    relogio.agora = datetime(2026, 11, 20, 9, tzinfo=BRASILIA)
    registro.registrar(chamada(sinal="velho"))  # novembro: uma pessoa, um dia
    relogio.agora = datetime(2026, 12, 1, 9, tzinfo=BRASILIA)
    for dia in range(9):  # "a" usa 9 dias de dezembro; "b", 2 dias; "c", 1 dia; "u", do ChatGPT, 3 dias
        registro.registrar(chamada(sinal="a", ferramenta="calcular_rescisao"))
        if dia in (0, 5):
            registro.registrar(chamada(sinal="b"))
        if dia == 3:
            registro.registrar(chamada(sinal="c"))
        if dia in (1, 2, 4):
            registro.registrar(chamada(sinal="u1", base="usuario", cliente="chatgpt", ferramenta="calcular_rescisao"))
        relogio.agora += timedelta(days=1)
    resumo = registro.resumo(30)
    volta = resumo["retencao"]
    assert (volta["mes"], volta["pessoas"], volta["voltaram"], volta["taxa"]) == ("2026-12", 4, 3, 75.0)
    assert volta["pessoas"] == resumo["totais"]["usuarios_no_mes"] and volta["voltaram"] == resumo["totais"]["usuarios_que_voltaram_no_mes"]
    assert [f["pessoas"] for f in volta["frequencia"]] == [1, 2, 0, 1]  # c | b, u1 | - | a
    assert volta["meses"] == [{"mes": "2026-11", "pessoas": 1, "voltaram": 0, "taxa": 0.0},
                              {"mes": "2026-12", "pessoas": 4, "voltaram": 3, "taxa": 75.0}]
    rescisao = next(f for f in resumo["por_ferramenta"] if f["ferramenta"] == "calcular_rescisao")
    assert (rescisao["chamadas"], rescisao["usuarios_no_mes"], rescisao["voltaram_no_mes"]) == (12, 2, 2)
    assert sum(f["fatia"] for f in resumo["por_ferramenta"]) == 100.0
    bases = {b["base"]: (b["usuarios_no_mes"], b["voltaram_no_mes"]) for b in resumo["por_base"]}
    assert bases == {"rede": (3, 2), "usuario": (1, 1)}
    assert registro.resumo(7)["retencao"]["meses"] == [volta["meses"][1]]  # 7 dias cabem em dezembro


def test_no_mes_seguinte_o_codigo_do_mes_muda(registro, relogio):
    registro.registrar(chamada(sinal="a"))
    relogio.agora = datetime(2027, 1, 2, 9, tzinfo=BRASILIA)
    registro.registrar(chamada(sinal="a"))
    codigos = [r[0] for r in registro._db.execute("SELECT visitante_mes FROM eventos ORDER BY id")]
    assert codigos[0] != codigos[1]
    assert registro.resumo(30)["totais"]["usuarios_que_voltaram_no_mes"] == 0


def test_resumo_por_dia_ferramenta_cliente_e_erros(registro, relogio):
    registro.registrar(chamada(ferramenta="calcular_ferias", ms=40))
    registro.registrar(chamada(ferramenta="calcular_ferias", resultado="entrada_invalida", ms=2))
    registro.registrar(chamada(ferramenta="calcular_inss", cliente="chatgpt", sinal="u1", base="usuario"))
    registro.registrar(Evento("conexao", "claude", "ok", None, "claude-ai", "2025-06-18", 3, "s1", "sessao"))
    registro.registrar(chamada(cliente="teste", sinal="t"))  # fica fora dos totais
    resumo = registro.resumo(7)
    assert resumo["periodo"] == {"de": "2026-12-05", "ate": "2026-12-11", "dias": 7, "mes": "2026-12"}
    assert [d["dia"] for d in resumo["por_dia"]][-1] == "2026-12-11" and len(resumo["por_dia"]) == 7
    hoje = resumo["por_dia"][-1]
    assert hoje["chamadas"] == 3 and hoje["erros"] == 1 and hoje["conexoes"] == 1
    ferias = next(f for f in resumo["por_ferramenta"] if f["ferramenta"] == "calcular_ferias")
    assert ferias["chamadas"] == 2 and ferias["erros"] == 1 and ferias["mediana_ms"] == 40
    assert {c["cliente"] for c in resumo["por_cliente"]} == {"claude", "chatgpt"}
    assert resumo["erros_recentes"][0]["resultado"] == "entrada_invalida"
    assert {b["base"] for b in resumo["por_base"]} == {"rede", "usuario", "sessao"}
    assert registro.resumo(7, incluir_testes=True)["totais"]["chamadas"] == 4


def test_csv_sem_codigo_de_visitante_e_sem_formula(registro):
    registro.registrar(Evento("chamada", "outro", "ok", "calcular_inss", "=cmd|' /c calc'!A1", "2025-06-18", 5, "x", "rede"))
    texto = registro.exportar_csv(30)
    linhas = list(csv.DictReader(io.StringIO(texto), delimiter=";"))
    assert list(linhas[0]) == ["dia", "tipo", "ferramenta", "cliente", "cliente_nome", "resultado", "quantidade", "duracao_media_ms"]
    assert linhas[0]["cliente_nome"].startswith("'=")
    assert "visitante" not in texto


def test_csv_traz_os_testes_so_quando_pedido(registro):
    registro.registrar(chamada())
    registro.registrar(chamada(cliente="teste"))
    com = [linha["cliente"] for linha in csv.DictReader(io.StringIO(registro.exportar_csv(30)), delimiter=";")]
    sem = [linha["cliente"] for linha in csv.DictReader(io.StringIO(registro.exportar_csv(30, incluir_testes=False)), delimiter=";")]
    assert "teste" in com and "teste" not in sem and len(sem) == len(com) - 1


def test_contador_publico_conta_so_o_que_deu_certo_sem_teste(registro):
    registro.registrar(chamada())
    registro.registrar(chamada(resultado="erro"))
    registro.registrar(chamada(cliente="teste"))
    contador = registro.contador_publico(validade_segundos=0)
    assert contador["chamadas_atendidas"] == 1 and contador["desde"] == "2026-12-11"


def test_apaga_o_que_passou_da_retencao(registro, relogio):
    registro.registrar(chamada())
    relogio.agora += timedelta(days=RETENCAO_DIAS + 1)
    registro.registrar(chamada())
    assert registro._db.execute("SELECT COUNT(*) FROM eventos").fetchone()[0] == 1


def test_falha_no_banco_nao_derruba_quem_chama(registro):
    registro._db.close()
    registro.registrar(chamada())  # não levanta
