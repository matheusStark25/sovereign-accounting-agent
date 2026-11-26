"""Divisão das leis em trechos (citação exata, limite de tamanho, contexto, CPF mascarado) e os termos do BM25."""

from contabil_agente.rag import divisao, texto
from contabil_agente.rag.corpus import Fonte, LeiExtraida
from contabil_agente.rag.planalto import Artigo, Dispositivo

FONTE = Fonte("clt", "CLT", "Consolidação das Leis do Trabalho", "https://www.planalto.gov.br/ccivil_03/decreto-lei/del5452.htm")


def lei(*artigos):
    return LeiExtraida(FONTE, "2026-11-25", "", "0" * 64, 1, tuple(artigos))


def artigo(numero, *dispositivos, ancora=None, hierarquia=("Capítulo V – Da rescisão",)):
    return Artigo(numero, f"art{numero}" if ancora is None else ancora, hierarquia, tuple(dispositivos))


def caput(numero, texto_):
    return Dispositivo("caput", "caput", f"Art. {numero}. {texto_}")


def par(rotulo, texto_):
    return Dispositivo("paragrafo", rotulo, f"{rotulo} {texto_}")


def test_artigo_curto_vira_um_trecho_com_a_citacao_do_artigo_e_o_link_com_ancora():
    [t] = divisao.dividir([lei(artigo("130", caput("130", "Após cada período de 12 meses, o empregado terá direito a férias:"),
                                      Dispositivo("inciso", "I", "I – 30 (trinta) dias corridos;")))])
    assert t.citacao == "CLT, art. 130" and t.chave == "clt:130:1" and t.artigo == "130"
    assert t.url == FONTE.url + "#art130"
    assert t.texto == "Art. 130. Após cada período de 12 meses, o empregado terá direito a férias:\nI – 30 (trinta) dias corridos;"
    assert t.texto_para_busca.startswith("Consolidação das Leis do Trabalho. Capítulo V – Da rescisão. CLT, art. 130.")


def test_artigo_longo_se_divide_entre_paragrafos_com_a_citacao_de_cada_parte():
    grande = "x" * 500
    a = artigo("477", caput("477", grande), par("§ 2º", grande), par("§ 4º", grande), par("§ 5º", grande), par("§ 6º", grande),
               par("§ 8º", grande), par("§ 10", grande))
    trechos = divisao.dividir([lei(a)])
    assert [t.citacao for t in trechos] == ["CLT, art. 477, caput e § 2º", "CLT, art. 477, §§ 4º e 5º", "CLT, art. 477, §§ 6º e 8º",
                                            "CLT, art. 477, § 10"]
    assert all(len(t.texto) <= divisao.LIMITE_DE_CARACTERES for t in trechos)
    assert [t.chave for t in trechos] == ["clt:477:1", "clt:477:2", "clt:477:3", "clt:477:4"]
    # o trecho que só tem parágrafos leva o começo do caput no contexto (o assunto do artigo), não no texto
    assert "Art. 477. xxx" in trechos[1].contexto and not trechos[1].texto.startswith("Art. 477")


def test_tres_ou_mais_paragrafos_viram_intervalo_e_o_paragrafo_unico_aparece_pelo_nome():
    a = artigo("10", caput("10", "y" * 1185), par("§ 1º", "um."), par("§ 2º", "dois."), par("§ 3º", "três."))
    assert [t.citacao for t in divisao.dividir([lei(a)])] == ["CLT, art. 10, caput", "CLT, art. 10, §§ 1º a 3º"]
    b = artigo("11", caput("11", "z" * 1000), par("Parágrafo único", "w" * 400))
    assert [t.citacao for t in divisao.dividir([lei(b)])] == ["CLT, art. 11, caput", "CLT, art. 11, parágrafo único"]


def test_dispositivo_maior_que_o_limite_se_divide_entre_frases():
    frases = " ".join(f"Frase número {i} do dispositivo enorme." for i in range(120))
    trechos = divisao.dividir([lei(artigo("20", caput("20", frases)))])
    assert len(trechos) > 1 and all(len(t.texto) <= divisao.LIMITE_DE_CARACTERES for t in trechos)
    assert " ".join(t.texto for t in trechos).split() == f"Art. 20. {frases}".split()  # nada se perde nem se repete


def test_cpf_e_cnpj_validos_sao_mascarados_antes_de_indexar_e_numero_qualquer_nao():
    a = artigo("1", caput("1", "O CPF 529.982.247-25 e o CNPJ 11.222.333/0001-81 do exemplo; a Lei nº 8.036 e R$ 1.313,69 ficam."))
    [t] = divisao.dividir([lei(a)])
    assert "529.982.247-25" not in t.texto_para_busca and "11.222.333/0001-81" not in t.texto_para_busca
    assert "[CPF]" in t.texto and "[CNPJ]" in t.texto and "Lei nº 8.036" in t.texto and "R$ 1.313,69" in t.texto
    assert t.identificadores_mascarados == 2


def test_artigo_sem_ancora_usa_o_endereco_da_pagina_e_a_divisao_e_deterministica():
    a = artigo("2", caput("2", "Texto."), ancora="")
    assert divisao.dividir([lei(a)])[0].url == FONTE.url
    leis = [lei(artigo("3", caput("3", "a " * 800), par("§ 1º", "b " * 300)))]
    assert divisao.dividir(leis) == divisao.dividir(leis)


# ----------------------------------------------------------------------------- termos do BM25
def test_termos_juntam_acento_plural_e_tiram_palavras_vazias():
    assert texto.termos("Férias vencidas") == texto.termos("ferias vencida") == ["fer", "venc"]
    assert texto.termos("o prazo de pagamento das verbas") == texto.termos("prazo pagamento verbas")
    assert "40" in texto.termos("multa de 40% do FGTS") and "130" in texto.termos("art. 130")


def test_consulta_do_fts_nao_deixa_passar_operador_nem_aspas():
    consulta = texto.consulta_fts('férias" OR 1=1; NEAR(a b) col:x * -- ')
    termos = consulta.split(" OR ")
    assert all(t.startswith('"') and t.endswith('"') and t[1:-1].isalnum() for t in termos)
    assert texto.consulta_fts("o de da do que") == ""  # só palavras vazias: nada para buscar
