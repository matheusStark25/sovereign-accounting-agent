"""Leitura das páginas do planalto.gov.br: só o texto em vigor, com a estrutura da lei e sem as notas de alteração.

Cada caso reproduz um jeito real de as páginas marcarem o texto (riscado com <strike>, <s>, estilo ou classe CSS; notas
entre parênteses; artigo revogado; sufixo "-A"; assinatura; anexo)."""

from contabil_agente.rag.planalto import decodificar, extrair_artigos, limpar_texto, rotulo_do_artigo


def pagina(corpo: str, estilo: str = "") -> str:
    return f"<html><head><title>L</title><style>{estilo}</style></head><body>{corpo}</body></html>"


def p(texto: str, centro: bool = False) -> str:
    return f'<p align="center">{texto}</p>' if centro else f"<p>{texto}</p>"


def por_numero(html: str, inicio=None):
    return {a.numero: a for a in extrair_artigos(html, inicio)}


def test_texto_riscado_sai_inteiro_em_todas_as_formas_que_a_pagina_usa():
    html = pagina("".join([
        p('<a name="art1"></a>Art. 1º <strike>Redação antiga revogada.</strike> Redação em vigor. (Redação dada pela Lei nº 9.999, de 2020)'),
        p("§ 1º <s>parágrafo antigo</s> parágrafo novo."),
        p('<span style="TEXT-DECORATION: line-through">Art. 2º Artigo inteiro revogado.</span>'),
        p("Art. 3º Texto bom. <span class=\"velho\">texto riscado por classe</span>"),
    ]), estilo=".velho { text-decoration: line-through }")
    artigos = por_numero(html)
    assert artigos["1"].dispositivos[0].texto == "Art. 1º. Redação em vigor."
    assert artigos["1"].dispositivos[1].texto == "§ 1º parágrafo novo."
    assert "2" not in artigos  # o artigo todo estava riscado
    assert artigos["3"].dispositivos[0].texto == "Art. 3º. Texto bom."
    assert artigos["1"].ancora == "art1"


def test_notas_de_alteracao_saem_e_parentese_de_texto_de_lei_fica():
    assert limpar_texto("30 (trinta) dias; (Incluído pela Lei nº 13.467, de 2017) (Vigência)") == "30 (trinta) dias;"
    assert limpar_texto("texto. (Parágrafo único renumerado pelo Decreto-lei nº 229, de 28.2.1967)") == "texto."
    assert limpar_texto("texto (Vide ADIN 3934-2) (Vide Lei nº 1.000, de 2000)") == "texto"
    assert limpar_texto("nos termos da Lei nº 9.307 (Lei de Arbitragem)") == "nos termos da Lei nº 9.307 (Lei de Arbitragem)"
    assert limpar_texto("desta Lei. Produção de efeitos") == "desta Lei."
    assert limpar_texto("dias corridos. (Redação dada pelo Decreto-lei nº 1.535, de 13.4.1977") == "dias corridos."  # sem o ")"
    assert limpar_texto("alguma restrição. Produção de efeito (Vide Lei nº 14.133, de 2021") == "alguma restrição."
    assert limpar_texto("Da Vigência") == "Da Vigência"  # nome de capítulo não é nota


def test_dispositivo_que_so_tinha_a_nota_some_e_artigo_revogado_nao_entra():
    html = pagina("".join([
        p("Art. 1º Texto em vigor:"),
        p("I - primeiro inciso;"),
        p("II - (revogado);"),
        p("§ 1º (VETADO)."),
        p("§ 2º Parágrafo em vigor."),
        p("Art. 2º (Revogado pela Lei nº 13.467, de 2017)"),
        p("Art. 3º (VETADO)."),
        p("Vigência encerrada"),
    ]))
    artigos = por_numero(html)
    assert list(artigos) == ["1"]
    assert [d.rotulo for d in artigos["1"].dispositivos] == ["caput", "I", "§ 2º"]


def test_numero_com_sufixo_e_ordinal_e_o_traco_que_separa_o_texto():
    html = pagina("".join([
        p("Art. 130-A. Artigo com sufixo."),
        p("Art. 3o-A. Outro com sufixo e ordinal antigo."),
        p("Art. 4º - A duração normal do trabalho não excederá oito horas."),  # "- A" aqui é o texto, não sufixo
        p("Art.. 6 - Erro de digitação da página."),
        p("Art. 1.028. Número com milhar."),
    ]))
    artigos = por_numero(html)
    assert set(artigos) == {"130-A", "3-A", "4", "6", "1028"}
    assert artigos["4"].dispositivos[0].texto == "Art. 4º. A duração normal do trabalho não excederá oito horas."
    assert rotulo_do_artigo("3-A") == "Art. 3º-A" and rotulo_do_artigo("130-A") == "Art. 130-A" and rotulo_do_artigo("10") == "Art. 10"


def test_hierarquia_com_o_nome_na_linha_de_baixo_ou_na_mesma():
    html = pagina("".join([
        p("TÍTULO II", True), p("DAS NORMAS GERAIS DE TUTELA DO TRABALHO", True),
        p("CAPÍTULO IV - DAS FÉRIAS ANUAIS", True),
        p("SEÇÃO I", True), p("Do Direito a Férias e da sua Duração", True),
        p("Art. 130. Após cada período de 12 (doze) meses..."),
        p("SEÇÃO II", True), p("Da Concessão", True),
        p("Art. 134. As férias serão concedidas..."),
        p("CAPÍTULO V", True), p("DA SEGURANÇA", True),
        p("Art. 154. Outro capítulo."),
    ]))
    artigos = por_numero(html)
    assert artigos["130"].hierarquia == ("Título II – Das normas gerais de tutela do trabalho", "Capítulo IV – Das férias anuais",
                                         "Seção I – Do Direito a Férias e da sua Duração")
    assert artigos["134"].hierarquia[-1] == "Seção II – Da Concessão"
    assert artigos["154"].hierarquia == ("Título II – Das normas gerais de tutela do trabalho", "Capítulo V – Da segurança")


def test_paragrafo_unico_incisos_alineas_e_tabela():
    html = pagina(p("Art. 1º O imposto será calculado pela tabela:") + "<table>"
                  "<tr><td><p>Base de Cálculo (R$)</p></td><td><p>Alíquota (%)</p></td></tr>"
                  "<tr><td><p>Até 2.428,80</p></td><td><p>-</p></td></tr></table>"
                  + p("Parágrafo único. Vale para o mês.") + p("a) alínea qualquer;"))
    disp = por_numero(html)["1"].dispositivos
    assert [(d.tipo, d.texto) for d in disp[1:3]] == [("tabela", "Base de Cálculo (R$) | Alíquota (%)"), ("tabela", "Até 2.428,80 | -")]
    assert disp[3].rotulo == "Parágrafo único" and disp[3].texto == "Parágrafo único. Vale para o mês."
    assert disp[4].tipo == "alinea"


def test_tabela_de_diagramacao_com_os_artigos_dentro_nao_vira_uma_linha_so():
    html = pagina("<table><tr><td>" + p("Art. 1º Primeiro.") + p("Art. 2º Segundo.") + "</td></tr></table>")
    assert list(por_numero(html)) == ["1", "2"]


def test_para_na_assinatura_no_aviso_do_dou_e_no_anexo_sem_levar_o_nome_de_quem_assinou():
    for fim in ("Brasília, 14 de dezembro de 2006; 185º da Independência e 118º da República.",
                "Este texto não substitui o publicado no DOU de 15.12.2006",
                "ANEXO I"):
        html = pagina(p("Art. 1º Único artigo.") + p(fim) + p("Art. 2º Artigo de outro ato, depois do fim."))
        assert list(por_numero(html)) == ["1"], fim
    html = pagina(p("Art. 89. Ficam revogadas as leis tais.") + p("LUIZ INÁCIO LULA DA SILVA Guido Mantega Luiz Marinho"))
    assert [d.texto for d in por_numero(html)["89"].dispositivos] == ["Art. 89. Ficam revogadas as leis tais."]


def test_inicio_pula_o_ato_que_vem_antes_da_lei():
    html = pagina("".join([
        p("DECRETO-LEI Nº 5.452, DE 1º DE MAIO DE 1943", True),
        p("Art. 1º Fica aprovada a Consolidação das Leis do Trabalho."),
        p("Rio de Janeiro, 1 de maio de 1943, 122º da Independência e 55º da República."),
        p("CONSOLIDAÇÃO DAS LEIS DO TRABALHO", True),
        p("Art. 1º Esta Consolidação estatui as normas que regulam as relações individuais e coletivas de trabalho."),
    ]))
    artigos = por_numero(html, inicio=r"^CONSOLIDA[ÇC][ÃA]O DAS LEIS DO TRABALHO$")
    assert artigos["1"].dispositivos[0].texto.startswith("Art. 1º. Esta Consolidação estatui")


def test_decodifica_windows_1252_sem_declaracao_utf8_com_bom_e_charset_declarado():
    html = pagina(p("Art. 1º As férias serão concedidas em um só período."))
    assert "férias" in decodificar(html.encode("cp1252"))
    assert "férias" in decodificar(b"\xef\xbb\xbf" + html.encode("utf-8"))
    declarado = html.replace("<head>", '<head><meta charset="utf-8">').encode("utf-8")
    assert "férias" in decodificar(declarado)
    assert "férias" in decodificar(html.encode("cp1252"), "text/html; charset=ISO-8859-1")  # rótulo latin-1 = windows-1252
