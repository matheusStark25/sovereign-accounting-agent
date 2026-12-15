"""As páginas públicas do conector, em português e inglês, geradas daqui para ``agente_v2/web``.

    python -m contabil_agente.conector.paginas             # grava as páginas
    python -m contabil_agente.conector.paginas --conferir  # só confere: sai com 1 se algum arquivo estiver diferente

A raiz do domínio é a página do produto (o conector); o sistema web com login fica em ``/app/``. A lista das ferramentas
da documentação é conferida contra o catálogo por um teste, e outro teste confere que os arquivos gravados são exatamente
os que este módulo gera: a documentação não fica para trás quando uma ferramenta muda.

Regras do texto: o conector é um produto completo e gratuito; número de teste aparece sempre como teste; nenhuma frase
fala em clientes ou usuários que não foram medidos; nada de preço, plano pago ou anúncio.
"""

from __future__ import annotations

import html
import sys
from pathlib import Path
from typing import Dict, List, NamedTuple, Tuple

DOMINIO = "sovereign-agent.duckdns.org"
SITE = f"https://{DOMINIO}"
ENDERECO = f"{SITE}/mcp"
REPOSITORIO = "https://github.com/matheusStark25/sovereign-accounting-agent"
NOME = "Sovereign Accounting Agent"
ATUALIZADO = {"pt": "14 de dezembro de 2026", "en": "December 14, 2026"}
WEB = Path(__file__).resolve().parents[2] / "agente_v2" / "web"

# A medição em ambiente de teste (pasta medicao-ganho, scripts/medir_folha.py). Sempre apresentada como teste.
MEDICAO = {
    "pt": "Na medição de 11/12/2026, feita em ambiente de teste com um gabarito independente montado a partir das tabelas "
          "oficiais, 82 de 82 casos de folha, férias e 13º e outros 600 de 600 casos sorteados bateram centavo por centavo, "
          "e 11 de 11 exemplos oficiais de IRRF 2026 publicados pela Receita Federal e pelo MGI deram o mesmo valor.",
    "en": "In the December 11, 2026 measurement, run in a test environment against an independent reference built from the "
          "official tables, 82 of 82 payroll, vacation and 13th-salary cases and another 600 of 600 randomly drawn cases "
          "matched to the cent, and 11 of 11 official 2026 income tax examples published by the Brazilian Federal Revenue "
          "and the Ministry of Management matched.",
}


class Ferramenta(NamedTuple):
    nome: str
    titulo_pt: str
    resumo_pt: str
    dados_pt: str
    titulo_en: str
    resumo_en: str
    dados_en: str


FERRAMENTAS: Tuple[Ferramenta, ...] = (
    Ferramenta("calcular_rescisao", "Rescisão trabalhista",
               "Saldo de salário, aviso prévio proporcional, férias vencidas e proporcionais com 1/3, 13º proporcional, "
               "multa do FGTS, INSS e IRRF, com a base legal de cada verba. Todos os tipos de desligamento.",
               "salário, tipo de rescisão, datas de admissão e de demissão; opcionais: aviso prévio, saldo para fins "
               "rescisórios do FGTS (inclui os saques), "
               "períodos de férias vencidas, dependentes, adicionais, médias de variáveis, pensão",
               "Employment termination (CLT)",
               "Salary balance, proportional notice, overdue and proportional vacation with the 1/3 bonus, proportional "
               "13th salary, FGTS fine, INSS and IRRF, each item with its legal basis. Every termination type.",
               "salary, termination type, hiring and termination dates; optional: notice, FGTS balance for termination "
               "purposes (withdrawals included), overdue vacation "
               "periods, dependents, fixed additions, variable averages, alimony"),
    Ferramenta("calcular_ferias", "Férias",
               "Salário de férias, 1/3 constitucional, abono pecuniário (até 10 dias vendidos), INSS e IRRF.",
               "salário; opcionais: dias de férias, dias vendidos, dependentes, adicionais, médias, competência",
               "Vacation pay", "Vacation salary, the constitutional 1/3 bonus, sale of up to 10 days, INSS and IRRF.",
               "salary; optional: vacation days, days sold, dependents, additions, averages, reference month"),
    Ferramenta("calcular_decimo_terceiro", "13º salário",
               "Valor pelos meses trabalhados no ano, INSS, IRRF e o desconto do adiantamento já pago.",
               "salário e meses trabalhados; opcionais: adiantamento, dependentes, adicionais, médias, competência",
               "13th salary", "Amount for the months worked in the year, INSS, IRRF and the advance already paid.",
               "salary and months worked; optional: advance, dependents, additions, averages, reference month"),
    Ferramenta("calcular_inss", "INSS do empregado",
               "Contribuição pelas faixas progressivas, com o valor de cada faixa e o teto.",
               "salário; opcional: competência",
               "Employee INSS", "Contribution by the progressive brackets, with each bracket and the ceiling.",
               "salary; optional: reference month"),
    Ferramenta("calcular_irrf", "IRRF mensal",
               "Deduções legais ou desconto simplificado (o melhor dos dois), dependentes, pensão e a redução da Lei "
               "15.270/2025.",
               "salário; opcionais: dependentes, INSS, pensão, competência",
               "Monthly income tax (IRRF)",
               "Legal deductions or the simplified discount (whichever is better), dependents, alimony and the reduction "
               "of Law 15,270/2025.",
               "salary; optional: dependents, INSS, alimony, reference month"),
    Ferramenta("calcular_fgts", "FGTS mensal",
               "Depósito do empregador: 8% (empregado), 2% (aprendiz) ou 11,2% (doméstico, com a indenização "
               "compensatória).",
               "salário; opcional: categoria",
               "Monthly FGTS", "Employer deposit: 8% (employee), 2% (apprentice) or 11.2% (domestic worker).",
               "salary; optional: category"),
    Ferramenta("calcular_folha", "Holerite (folha mensal)",
               "Proventos, horas extras e DSR (em reais), INSS, IRRF, pensão, vale-transporte (até 6%), outros "
               "descontos, líquido e o FGTS do empregador.",
               "salário; opcionais: horas extras, DSR, outros proventos, adicionais, dependentes, pensão, "
               "vale-transporte, descontos, categoria, competência",
               "Monthly payslip",
               "Earnings, overtime and paid weekly rest (in BRL), INSS, IRRF, alimony, transportation voucher (up to 6%), "
               "other deductions, net pay and the employer's FGTS.",
               "salary; optional: overtime, weekly rest, other earnings, additions, dependents, alimony, transportation "
               "voucher, deductions, category, reference month"),
    Ferramenta("calcular_prolabore", "Pró-labore",
               "INSS do sócio (11% até o teto), IRRF e a contribuição patronal de 20% quando o regime exige.",
               "pró-labore; opcionais: regime tributário, dependentes, competência",
               "Partner's pro-labore",
               "Partner INSS (11% up to the ceiling), IRRF and the company's 20% contribution when the regime requires it.",
               "pro-labore; optional: tax regime, dependents, reference month"),
    Ferramenta("calcular_gps", "GPS de autônomo ou facultativo",
               "Contribuinte individual ou facultativo (20%), plano simplificado (11% do mínimo) ou baixa renda (5%).",
               "tipo de GPS; opcionais: base, competência",
               "INSS slip (GPS)",
               "Self-employed or optional contributor (20%), simplified plan (11% of the minimum wage) or low income (5%).",
               "GPS type; optional: base, reference month"),
    Ferramenta("calcular_das_mei", "DAS do MEI",
               "INSS (5% do salário mínimo, 12% para caminhoneiro) mais o ICMS e o ISS fixos da atividade.",
               "atividade; opcional: competência",
               "MEI monthly DAS",
               "INSS (5% of the minimum wage, 12% for truck drivers) plus the fixed ICMS and ISS of the activity.",
               "activity; optional: reference month"),
    Ferramenta("calcular_darf_em_atraso", "DARF em atraso",
               "Multa de 0,33% ao dia, até 20%, e juros pela SELIC mais 1% no mês do pagamento (Lei 9.430/1996). Pede a "
               "SELIC acumulada quando ela é necessária, em vez de estimar.",
               "valor principal, vencimento e pagamento; opcionais: SELIC acumulada, código da receita",
               "Late federal tax (DARF)",
               "Late fee of 0.33% per day up to 20% and SELIC interest plus 1% in the payment month (Law 9,430/1996). It "
               "asks for the accumulated SELIC when needed instead of estimating it.",
               "principal, due date and payment date; optional: accumulated SELIC, revenue code"),
    Ferramenta("consultar_tabela_vigente", "Tabela do INSS ou do IRRF",
               "A tabela oficial de um mês: faixas, alíquotas, deduções, teto e o ato legal que a publicou.",
               "tributo; opcional: competência",
               "INSS or IRRF table",
               "The official table of a month: brackets, rates, deductions, ceiling and the legal act that published it.",
               "tax; optional: reference month"),
    Ferramenta("consultar_legislacao", "Consulta à legislação",
               "Busca no texto oficial da CLT e de 11 leis federais do trabalho, de tributos e de proteção de dados, com "
               "o artigo citado e o link da fonte.",
               "pergunta; opcionais: lei, quantidade de trechos",
               "Law search",
               "Searches the official text of the CLT and 11 federal labor, tax and data protection laws, with the cited "
               "article and the link to the source.",
               "question; optional: law, number of excerpts"),
)

EXEMPLOS = {
    "pt": (
        "Calcule a rescisão de um empregado com salário de R$ 3.500, admitido em 10/03/2022 e demitido sem justa causa "
        "em 05/12/2026, com aviso prévio indenizado.",
        "Quanto de IRRF incide sobre um salário de R$ 6.000 com 1 dependente em dezembro de 2026?",
        "Um DARF de R$ 1.200 venceu em 01/12/2026 e vou pagar em 11/12/2026. Quanto fica com multa e juros?",
        "Quanto um MEI do comércio paga de DAS em dezembro de 2026?",
        "Qual é a tabela do IRRF vigente em dezembro de 2026?",
        "O que a CLT diz sobre o prazo para pagar as verbas rescisórias? Cite o artigo.",
    ),
    "en": (
        "Calculate the CLT termination pay for an employee earning R$ 3,500, hired on 2022-03-10 and dismissed without "
        "cause on 2026-12-05, with notice paid in lieu.",
        "How much income tax (IRRF) is withheld from a R$ 6,000 salary with 1 dependent in December 2026?",
        "A DARF of R$ 1,200 was due on 2026-12-01 and will be paid on 2026-12-11. What is the total with the late fee "
        "and interest?",
        "How much DAS does a retail MEI pay in December 2026?",
        "Show the IRRF table in force in December 2026.",
        "What does the CLT say about the deadline to pay termination amounts? Cite the article.",
    ),
}

# caminho em português -> caminho em inglês
PARES = {"/": "/en/", "/documentacao/": "/en/docs/", "/privacidade/": "/en/privacy/", "/termos/": "/en/terms/",
         "/suporte/": "/en/support/"}

MENU = {
    "pt": (("/documentacao/", "Documentação"), ("/privacidade/", "Privacidade"), ("/termos/", "Termos"), ("/suporte/", "Suporte")),
    "en": (("/en/docs/", "Docs"), ("/en/privacy/", "Privacy"), ("/en/terms/", "Terms"), ("/en/support/", "Support")),
}


def _e(texto: str) -> str:
    return html.escape(texto, quote=True)


def _outro_idioma(caminho: str, idioma: str) -> str:
    if idioma == "pt":
        return PARES[caminho]
    return next(pt for pt, en in PARES.items() if en == caminho)


def _layout(idioma: str, caminho: str, titulo: str, descricao: str, corpo: str) -> str:
    pt, en = (caminho, PARES[caminho]) if idioma == "pt" else (_outro_idioma(caminho, "en"), caminho)
    inicio = "/" if idioma == "pt" else "/en/"
    atual = ' aria-current="page"'
    menu = "\n".join(f'      <a href="{href}"{atual if href == caminho else ""}>{_e(rotulo)}</a>' for href, rotulo in MENU[idioma])
    trocar = ('<a class="idioma" href="{0}" hreflang="en" lang="en">English</a>'.format(en) if idioma == "pt"
              else '<a class="idioma" href="{0}" hreflang="pt-BR" lang="pt-BR">Português</a>'.format(pt))
    rodape = ({"pt": "Código aberto, licença MIT. Feito por Matheus", "en": "Open source, MIT license. Made by Matheus"}[idioma])
    titulo_completo = titulo if titulo.startswith(NOME) else f"{titulo} · {NOME}"
    return f"""<!doctype html>
<html lang="{"pt-BR" if idioma == "pt" else "en"}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{_e(titulo_completo)}</title>
  <meta name="description" content="{_e(descricao)}">
  <link rel="canonical" href="{SITE}{caminho}">
  <link rel="alternate" hreflang="pt-BR" href="{SITE}{pt}">
  <link rel="alternate" hreflang="en" href="{SITE}{en}">
  <link rel="alternate" hreflang="x-default" href="{SITE}{pt}">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="{NOME}">
  <meta property="og:title" content="{_e(titulo_completo)}">
  <meta property="og:description" content="{_e(descricao)}">
  <meta property="og:url" content="{SITE}{caminho}">
  <meta property="og:image" content="{SITE}/assets/icone-512.png">
  <meta name="theme-color" content="#1d5a4a">
  <link rel="icon" href="/assets/logo.svg" type="image/svg+xml">
  <link rel="stylesheet" href="/assets/site.css">
  <script src="/assets/site.js" defer></script>
</head>
<body>
  <header class="topo">
    <a class="marca" href="{inicio}"><img src="/assets/logo.svg" alt="" width="32" height="32"><span>{NOME}</span></a>
    <nav aria-label="{"Páginas" if idioma == "pt" else "Pages"}">
{menu}
      {trocar}
    </nav>
  </header>
  <main>
{corpo}
  </main>
  <footer class="rodape">
    <p>{NOME} · {rodape} (<a href="https://github.com/matheusStark25">@matheusStark25</a>) ·
      <a href="{REPOSITORIO}">GitHub</a> · <a href="{MENU[idioma][1][0]}">{_e(MENU[idioma][1][1])}</a> ·
      <a href="{MENU[idioma][2][0]}">{_e(MENU[idioma][2][1])}</a></p>
  </footer>
</body>
</html>
"""


def _bloco_endereco(idioma: str) -> str:
    rotulo, botao = ("Endereço do conector", "Copiar") if idioma == "pt" else ("Connector URL", "Copy")
    return f"""    <div class="endereco">
      <span class="rotulo">{rotulo}</span>
      <code id="endereco">{ENDERECO}</code>
      <button type="button" class="copiar" data-copiar="endereco" data-copiado="{"Copiado" if idioma == "pt" else "Copied"}">{botao}</button>
    </div>"""


def _inicio(idioma: str) -> str:
    if idioma == "pt":
        cartoes = (
            ("Rescisão", "Todos os tipos de desligamento: saldo de salário, aviso prévio proporcional, férias com 1/3, "
                         "13º proporcional, multa do FGTS, INSS e IRRF."),
            ("Férias e 13º salário", "Férias com 1/3 e abono pecuniário; 13º pelos meses trabalhados, com o adiantamento."),
            ("Holerite", "Do bruto ao líquido: horas extras e DSR, INSS, IRRF, pensão, vale-transporte e o FGTS."),
            ("INSS, IRRF e FGTS", "Faixas progressivas do INSS, IRRF com a redução da Lei 15.270/2025 e FGTS de empregado, "
                                  "aprendiz e doméstico."),
            ("Pró-labore, GPS e MEI", "INSS e IRRF do sócio, a contribuição patronal quando o regime exige, a GPS do "
                                      "autônomo e o DAS do MEI."),
            ("DARF em atraso", "Multa de 0,33% ao dia até 20% e juros pela SELIC, como manda a Lei 9.430/1996."),
            ("Tabelas oficiais", "A tabela do INSS ou do IRRF de cada mês, com o ato legal que a publicou."),
            ("Legislação com citação", "Busca no texto oficial da CLT e de outras 11 leis federais, com o artigo e o link "
                                       "da fonte."),
        )
        grade = "\n".join(f"      <article><h3>{_e(t)}</h3><p>{_e(d)}</p></article>" for t, d in cartoes)
        return f"""    <section class="abertura">
      <p class="selo">Conector gratuito para Claude, ChatGPT e qualquer cliente MCP</p>
      <h1>Cálculos trabalhistas e fiscais do Brasil, exatos, dentro do seu assistente de IA</h1>
      <p class="chamada">O assistente entende a pergunta. Quem faz a conta é um motor de cálculo próprio, com as tabelas
        oficiais do mês e a memória de cálculo de cada valor. Sem conta, sem login e sem dado pessoal.</p>
{_bloco_endereco("pt")}
      <p class="acoes"><a class="botao" href="/documentacao/#conectar">Como conectar</a>
        <a class="botao secundario" href="{REPOSITORIO}">Código no GitHub</a></p>
      <p class="contador" data-contador data-texto="cálculos atendidos desde o lançamento" hidden></p>
    </section>

    <section>
      <h2>O que ele calcula</h2>
      <div class="grade">
{grade}
      </div>
    </section>

    <section>
      <h2>Por que a conta é confiável</h2>
      <ol class="pontos">
        <li><strong>O modelo não faz conta.</strong> Ele chama a ferramenta; o motor calcula com aritmética decimal e
          arredonda como os exemplos oficiais.</li>
        <li><strong>Cada valor mostra de onde veio.</strong> O resultado traz a memória de cálculo e a base legal de cada
          linha, com as tabelas da competência pedida.</li>
        <li><strong>Pergunta pelo que falta.</strong> Sem um dado necessário, o resultado diz o que falta, em vez de supor.</li>
        <li><strong>Conferido em teste.</strong> {_e(MEDICAO["pt"])}</li>
      </ol>
    </section>

    <section class="duas">
      <div>
        <h2>Privacidade por padrão</h2>
        <p>As ferramentas recebem só valores, datas e opções; campos de nome, CPF ou documento são recusados. O uso é
          contado com códigos anônimos que mudam todo dia e todo mês e nunca vêm do endereço IP, que não é gravado.
          <a href="/privacidade/">Política de privacidade</a>.</p>
      </div>
      <div>
        <h2>Gratuito, com uso justo</h2>
        <p>Não tem cadastro. Há limites por usuário para o serviço continuar rápido para todos. Os
          resultados são informativos e não substituem a análise de um profissional de contabilidade.
          <a href="/termos/">Termos de uso</a>.</p>
      </div>
    </section>"""
    cartoes = (
        ("Termination pay", "Every termination type: salary balance, proportional notice, vacation with the 1/3 bonus, "
                            "proportional 13th salary, FGTS fine, INSS and IRRF."),
        ("Vacation and 13th salary", "Vacation with the 1/3 bonus and sold days; 13th salary by months worked, with the "
                                     "advance."),
        ("Payslip", "Gross to net: overtime and paid weekly rest, INSS, IRRF, alimony, transportation voucher and FGTS."),
        ("INSS, IRRF and FGTS", "Progressive INSS brackets, income tax with the Law 15,270/2025 reduction, and FGTS for "
                                "employees, apprentices and domestic workers."),
        ("Pro-labore, GPS and MEI", "Partner INSS and income tax, the employer contribution when the regime requires "
                                    "it, the self-employed GPS and the MEI DAS."),
        ("Late DARF", "Late fee of 0.33% per day up to 20% and SELIC interest, as Law 9,430/1996 sets."),
        ("Official tables", "The INSS or IRRF table of any month, with the legal act that published it."),
        ("Laws with citations", "Search over the official text of the CLT and 11 other federal laws, with the article "
                                "and the source link."),
    )
    grade = "\n".join(f"      <article><h3>{_e(t)}</h3><p>{_e(d)}</p></article>" for t, d in cartoes)
    return f"""    <section class="abertura">
      <p class="selo">Free connector for Claude, ChatGPT and any MCP client</p>
      <h1>Exact Brazilian payroll and tax calculations, inside your AI assistant</h1>
      <p class="chamada">The assistant understands the question. A dedicated calculation engine does the math, with the
        official tables of the month and an itemized breakdown of every amount. No account, no login, no personal data.</p>
{_bloco_endereco("en")}
      <p class="acoes"><a class="botao" href="/en/docs/#connect">How to connect</a>
        <a class="botao secundario" href="{REPOSITORIO}">Source on GitHub</a></p>
      <p class="contador" data-contador data-texto="calculations served since launch" hidden></p>
    </section>

    <section>
      <h2>What it calculates</h2>
      <div class="grade">
{grade}
      </div>
    </section>

    <section>
      <h2>Why you can trust the numbers</h2>
      <ol class="pontos">
        <li><strong>The language model does not do the math.</strong> It calls the tool; the engine uses decimal
          arithmetic and rounds like the official examples.</li>
        <li><strong>Every amount shows where it came from.</strong> Results include the calculation breakdown and the
          legal basis of each line, with the tables of the requested month.</li>
        <li><strong>It asks for what is missing.</strong> When required information is missing, the result says what it
          needs instead of guessing.</li>
        <li><strong>Checked in tests.</strong> {_e(MEDICAO["en"])}</li>
      </ol>
    </section>

    <section class="duas">
      <div>
        <h2>Private by default</h2>
        <p>Tools take only amounts, dates and options; fields for names, tax IDs or documents are rejected. Usage is
          counted with anonymous codes that change every day and every month and never come from the IP address, which
          is not stored.
          <a href="/en/privacy/">Privacy policy</a>.</p>
      </div>
      <div>
        <h2>Free, with fair use</h2>
        <p>No sign-up. Per-user limits keep the service fast for everyone. Results are informative and
          do not replace review by an accounting professional. <a href="/en/terms/">Terms of use</a>.</p>
      </div>
    </section>"""


def _pre(codigo: str) -> str:
    return f"<pre><code>{_e(codigo)}</code></pre>"


def _docs(idioma: str) -> str:
    pt = idioma == "pt"
    linhas = "\n".join(
        f"          <tr><td><code>{f.nome}</code></td><td><strong>{_e(f.titulo_pt if pt else f.titulo_en)}</strong>. "
        f"{_e(f.resumo_pt if pt else f.resumo_en)}</td><td>{_e(f.dados_pt if pt else f.dados_en)}</td></tr>"
        for f in FERRAMENTAS)
    exemplos = "\n".join(f"        <li>{_e(x)}</li>" for x in EXEMPLOS[idioma])
    json_cliente = ('{\n  "mcpServers": {\n    "sovereign-accounting-agent": {\n      "type": "http",\n'
                    f'      "url": "{ENDERECO}"\n    }}\n  }}\n}}')
    resposta = ('{\n  "status": "ok",\n  "tipo": "inss",\n  "resultado": { "inss": 501.51, "faixas": [ ... ], '
                '"tabela": "Portaria Interministerial MPS/MF nº 13/2026 ..." },\n  "aviso": "Resultado informativo, '
                'calculado com as tabelas oficiais da competência. ..."\n}')
    if pt:
        return f"""    <section class="texto">
      <h1>Documentação</h1>
      <p>O conector é um servidor MCP (Model Context Protocol) remoto, aberto e sem autenticação. Todas as ferramentas
        são só de leitura e cálculo: não gravam, não enviam e não mudam nada fora do próprio cálculo.</p>
{_bloco_endereco("pt")}

      <h2 id="conectar">Como conectar</h2>
      <h3>Claude (claude.ai, app de computador e celular)</h3>
      <p>Em <em>Configurações → Conectores</em>, procure por <strong>{NOME}</strong> no diretório. Também dá para
        adicionar como conector personalizado: <em>Adicionar conector personalizado</em>, com o nome {NOME} e o endereço
        acima, sem autenticação.</p>
      <h3>ChatGPT</h3>
      <p>Procure por <strong>{NOME}</strong> no diretório de apps do ChatGPT. Com o modo de desenvolvedor ativo, também
        dá para criar o app com o endereço acima e sem autenticação.</p>
      <h3>Claude Code</h3>
      {_pre("claude mcp add --transport http sovereign-accounting-agent " + ENDERECO)}
      <h3>Outros clientes MCP (Cursor, VS Code, Windsurf e outros)</h3>
      <p>O transporte é o Streamable HTTP. O formato exato do arquivo muda de um cliente para outro; o comum é:</p>
      {_pre(json_cliente)}
      <h3>Para testar sem assistente</h3>
      {_pre("npx @modelcontextprotocol/inspector")}
      <p>No Inspector, escolha o transporte <em>Streamable HTTP</em> e cole o endereço.</p>

      <h2 id="ferramentas">Ferramentas</h2>
      <p>As datas vão no formato AAAA-MM-DD, a competência em AAAA-MM e os valores em reais (aceita 3500, 3500.00 ou
        3.500,00). Sem a competência, vale o mês atual no horário de Brasília.</p>
      <div class="tabela">
        <table>
          <thead><tr><th>Ferramenta</th><th>O que faz</th><th>Dados</th></tr></thead>
          <tbody>
{linhas}
          </tbody>
        </table>
      </div>

      <h2 id="exemplos">Exemplos de pedidos</h2>
      <ol class="exemplos">
{exemplos}
      </ol>

      <h2 id="respostas">Como vêm as respostas</h2>
      <p>Cada resultado vem em JSON (como texto e como <code>structuredContent</code>), com um destes estados:</p>
      <ul>
        <li><code>ok</code>: o cálculo, com a memória de cálculo, a tabela usada e um <code>aviso</code> de que o resultado
          é informativo;</li>
        <li><code>faltam_dados</code>: a lista do que falta e uma pergunta pronta para o assistente fazer;</li>
        <li>erro da ferramenta (<code>isError</code>): o que está errado na entrada, em uma frase.</li>
      </ul>
      {_pre(resposta)}

      <h2 id="limites">Limites</h2>
      <ul>
        <li>30 chamadas por minuto por usuário ou sessão, e 12 consultas à legislação por minuto;</li>
        <li>por endereço IP: 30 chamadas por minuto para quem conecta direto (Claude Code, Cursor e outros); o ChatGPT e o
          Claude chamam de servidores compartilhados por muita gente e têm um limite maior, conferido pelas listas de IP que
          a OpenAI e a Anthropic publicam;</li>
        <li>pedido de até 64 KB; até 10 segundos por cálculo e 25 segundos por consulta à legislação;</li>
        <li>com o serviço cheio, a resposta chega na hora pedindo para tentar de novo em alguns segundos.</li>
      </ul>

      <h2 id="tecnico">Detalhes técnicos</h2>
      <ul>
        <li>Protocolo MCP nas versões 2024-11-05, 2025-03-26, 2025-06-18, 2025-11-25 e 2026-07-28 (sem estado), no mesmo
          endereço;</li>
        <li>só POST, com resposta em JSON (sem fluxo SSE); o cabeçalho <code>Origin</code> é conferido;</li>
        <li>saúde do serviço: <a href="/mcp/health"><code>GET /mcp/health</code></a>;</li>
        <li>código aberto: <a href="{REPOSITORIO}">{REPOSITORIO.removeprefix("https://")}</a>.</li>
      </ul>
      <p>Dados e privacidade: <a href="/privacidade/">política de privacidade</a>. Dúvidas e erros: <a href="/suporte/">suporte</a>.</p>
    </section>"""
    return f"""    <section class="texto">
      <h1>Documentation</h1>
      <p>The connector is a remote MCP (Model Context Protocol) server, open and without authentication. Every tool is
        read-only: tools calculate and look things up, and never store, send or change anything.</p>
{_bloco_endereco("en")}

      <h2 id="connect">How to connect</h2>
      <h3>Claude (claude.ai, desktop and mobile apps)</h3>
      <p>In <em>Settings → Connectors</em>, look for <strong>{NOME}</strong> in the directory. You can also add it as a
        custom connector: <em>Add custom connector</em>, with the name {NOME} and the URL above, with no authentication.</p>
      <h3>ChatGPT</h3>
      <p>Look for <strong>{NOME}</strong> in the ChatGPT app directory. With developer mode on, you can also create the
        app with the URL above and no authentication.</p>
      <h3>Claude Code</h3>
      {_pre("claude mcp add --transport http sovereign-accounting-agent " + ENDERECO)}
      <h3>Other MCP clients (Cursor, VS Code, Windsurf and others)</h3>
      <p>The transport is Streamable HTTP. The exact file format varies by client; the usual one is:</p>
      {_pre(json_cliente)}
      <h3>To test without an assistant</h3>
      {_pre("npx @modelcontextprotocol/inspector")}
      <p>In the Inspector, choose the <em>Streamable HTTP</em> transport and paste the URL.</p>

      <h2 id="tools">Tools</h2>
      <p>Dates use YYYY-MM-DD, the reference month YYYY-MM, and amounts are in BRL (3500, 3500.00 or 3.500,00 are all
        accepted). Without a reference month, the current month in Brasília time is used.</p>
      <div class="tabela">
        <table>
          <thead><tr><th>Tool</th><th>What it does</th><th>Inputs</th></tr></thead>
          <tbody>
{linhas}
          </tbody>
        </table>
      </div>

      <h2 id="examples">Example prompts</h2>
      <ol class="exemplos">
{exemplos}
      </ol>

      <h2 id="responses">What responses look like</h2>
      <p>Each result is JSON (as text and as <code>structuredContent</code>), in one of these states:</p>
      <ul>
        <li><code>ok</code>: the calculation, with its breakdown, the table used and a <code>aviso</code> (notice) saying
          the result is informative;</li>
        <li><code>faltam_dados</code> (missing information): what is missing and a ready-made question for the assistant
          to ask;</li>
        <li>tool error (<code>isError</code>): what is wrong with the input, in one sentence.</li>
      </ul>
      <p>Field names and messages are in Portuguese, the language of the Brazilian rules; assistants translate them.</p>
      {_pre(resposta)}

      <h2 id="limits">Limits</h2>
      <ul>
        <li>30 calls per minute per user or session, and 12 law searches per minute;</li>
        <li>per IP address: 30 calls per minute for direct connections (Claude Code, Cursor and others); ChatGPT and Claude
          call from servers shared by many people and get a higher limit, checked against the IP lists that OpenAI and
          Anthropic publish;</li>
        <li>requests up to 64 KB; up to 10 seconds per calculation and 25 seconds per law search;</li>
        <li>when the service is full, the answer comes right away asking to try again in a few seconds.</li>
      </ul>

      <h2 id="technical">Technical details</h2>
      <ul>
        <li>MCP protocol versions 2024-11-05, 2025-03-26, 2025-06-18, 2025-11-25 and 2026-07-28 (stateless), on the same
          URL;</li>
        <li>POST only, JSON responses (no SSE stream); the <code>Origin</code> header is checked;</li>
        <li>service health: <a href="/mcp/health"><code>GET /mcp/health</code></a>;</li>
        <li>open source: <a href="{REPOSITORIO}">{REPOSITORIO.removeprefix("https://")}</a>.</li>
      </ul>
      <p>Data and privacy: <a href="/en/privacy/">privacy policy</a>. Questions and bugs: <a href="/en/support/">support</a>.</p>
    </section>"""


def _privacidade(idioma: str) -> str:
    if idioma == "pt":
        return f"""    <section class="texto">
      <h1>Política de privacidade</h1>
      <p class="data">Última atualização: {ATUALIZADO["pt"]}. Vale para o conector (<code>{ENDERECO}</code>) e para as
        páginas deste site.</p>

      <h2>Quem cuida dos dados</h2>
      <p>O {NOME} é mantido por Matheus, desenvolvedor independente (<a href="https://github.com/matheusStark25">@matheusStark25</a>
        no GitHub), que é o controlador dos dados tratados aqui, nos termos da Lei Geral de Proteção de Dados (LGPD,
        Lei 13.709/2018). O contato é pelo <a href="/suporte/">canal de suporte</a>.</p>

      <h2>O que o conector recebe</h2>
      <p>Os argumentos de cada chamada de ferramenta: valores em reais, datas, quantidades e opções fixas (por exemplo, o
        tipo de rescisão) ou, na consulta à legislação, a pergunta. O conector não pede nome, CPF, CNPJ, endereço nem
        documento, e recusa campos com esse tipo de dado. Os argumentos e os resultados são usados em memória para fazer
        a conta e não são gravados.</p>
      <p>O que você escreve na conversa fica com a Anthropic (Claude) ou com a OpenAI (ChatGPT), segundo as políticas
        delas. O conector só recebe o que o assistente manda para a ferramenta.</p>

      <h2>O que fica registrado</h2>
      <p>Para contar o uso e melhorar o serviço, cada chamada gera um registro com:</p>
      <ul>
        <li>data e hora (horário de Brasília);</li>
        <li>a ferramenta usada e o resultado (sucesso, dado faltando ou o tipo de erro);</li>
        <li>o tempo de resposta, em milissegundos;</li>
        <li>o tipo de cliente (Claude, ChatGPT, plataforma não verificada ou outro), o nome que o programa cliente declara
          (por exemplo, <code>claude-ai</code>) e a versão do protocolo; quando o programa diz ser o ChatGPT ou o Claude e o
          endereço de origem não confirma, também a plataforma que ele disse ser;</li>
        <li>até dois códigos de visitante, um do dia e um do mês, para estimar quantas pessoas diferentes usam o conector e
          quantas voltam.</li>
      </ul>
      <p>Os códigos de visitante nunca vêm do endereço IP. Cada um é um resumo criptográfico (HMAC-SHA256), feito com um
        segredo aleatório trocado a cada dia (código do dia) e a cada mês (código do mês), de um destes identificadores: o
        código anônimo de usuário que a OpenAI já manda nas chamadas do ChatGPT, usado só quando o endereço de origem
        confirma que a chamada saiu dos servidores da OpenAI; ou o número aleatório que o próprio conector cria para cada
        sessão. Sem nenhum dos dois, a chamada é contada sem código de visitante. O identificador em si não é gravado, e no
        primeiro uso depois que o dia (ou o mês) vira, o segredo antigo é apagado. Não temos meio próprio de ligar um
        código a uma pessoa: para nós, os códigos de visitante são dados anonimizados (LGPD, art. 12).</p>

      <h2>O endereço IP</h2>
      <p>O endereço IP de cada pedido é usado só em memória, e nunca gravado em disco, para duas coisas que fazem parte do
        serviço: aplicar os limites de uso descritos nos <a href="/termos/">termos de uso</a> e conferir se um pedido que diz
        vir do ChatGPT ou do Claude saiu mesmo dos servidores dessas empresas, pelas listas de endereços que a OpenAI e a
        Anthropic publicam. O limite de uso guarda o IP por até um minuto depois do último pedido vindo dele; depois disso,
        ele é apagado.</p>
      <p>Quem usa o conector pelo ChatGPT ou pelo Claude não fala direto com o servidor: o pedido sai dos servidores da
        OpenAI ou da Anthropic, e o IP que chega é o desses servidores, não o da pessoa. No conector, o IP da própria pessoa
        só chega quando ela liga um programa direto a ele, como o Claude Code.</p>

      <h2>Registros técnicos do servidor</h2>
      <p>O servidor não grava registro de acesso: nem o servidor web que recebe as conexões nem a aplicação anotam o
        endereço IP de quem usa o conector ou abre estas páginas. Os registros de funcionamento da aplicação (erros e
        avisos) não têm IP nem os valores das chamadas: uma falha inesperada fica registrada só com o tipo do erro e o
        ponto do código onde aconteceu. Esses registros giram por tamanho, até 5 arquivos de 20 MB por serviço, e os mais
        antigos são apagados automaticamente. As métricas de desempenho, como quantidade de pedidos e tempo de resposta,
        ficam 15 dias e também não têm IP.</p>
      <p>O sistema web com login que roda no mesmo servidor é outro serviço, para quem tem conta nele: por segurança, ele
        grava o endereço IP na trilha de auditoria das ações auditadas, como a entrada no sistema. O conector não usa essa
        trilha.</p>

      <h2>Cookies e rastreamento</h2>
      <p>As páginas deste site não usam cookies nem ferramentas de análise, de anúncios ou de terceiros.</p>

      <h2>Para que usamos e com que base</h2>
      <ul>
        <li>fazer o cálculo pedido (execução do serviço que a própria pessoa pede, LGPD art. 7º, V);</li>
        <li>proteger o serviço contra abuso e mantê-lo no ar: os limites de uso fazem parte do serviço, como dizem os
          <a href="/termos/">termos de uso</a>, e aplicá-los exige usar o IP de cada pedido, em memória, por até um minuto
          (execução do serviço, LGPD art. 7º, V);</li>
        <li>medir o uso de forma agregada (número de chamadas, ferramentas mais usadas, erros e pessoas diferentes por dia
          e por mês) só com os códigos de visitante, que para nós são dados anonimizados (LGPD, art. 12).</li>
      </ul>
      <p>Não há venda de dados, anúncio nem perfil de pessoas. Números agregados de uso podem ser divulgados, por exemplo
        quantos cálculos foram feitos; dados de uma pessoa, nunca.</p>

      <h2>Com quem os dados passam</h2>
      <p>Só com quem mantém a infraestrutura: a Oracle Cloud Infrastructure, que hospeda o servidor; o DuckDNS, que
        fornece o nome do domínio; e o Let's Encrypt, que emite o certificado HTTPS. Nenhum deles recebe cópia do registro
        de uso: ele fica no disco do servidor e nas cópias de segurança desse disco.</p>

      <h2>Transferência internacional</h2>
      <p>O servidor fica na região us-ashburn-1 da Oracle, em Ashburn, na Virgínia (Estados Unidos). Os pedidos ao conector
        são tratados lá, e o registro de uso e as cópias de segurança do disco ficam na mesma região. Por isso há
        transferência internacional de dados, nos termos do art. 33 da LGPD.</p>
      <p>A transferência é necessária para fazer o cálculo que a própria pessoa pede e para aplicar os limites de uso que
        fazem parte do serviço (LGPD, art. 33, IX, com o art. 7º, V). Só o mínimo chega ao servidor: os números e as datas
        do cálculo, que não são gravados; o endereço IP, que fica só na memória por até um minuto; e os códigos de
        visitante, que são dados anonimizados e não vêm do IP. Quem usa o conector pelo ChatGPT ou pelo Claude já tem a
        conversa tratada nos Estados Unidos por essas plataformas, conforme as políticas delas, e o IP que chega ao servidor
        é o dos servidores delas.</p>

      <h2>Por quanto tempo</h2>
      <ul>
        <li>registro de uso: 400 dias, depois apagado automaticamente;</li>
        <li>cópias de segurança do disco: uma por dia, guardadas por 3 dias; nelas o registro de uso e os segredos dos
          códigos de visitante podem durar até 3 dias a mais;</li>
        <li>segredos dos códigos de visitante: trocados a cada dia e a cada mês, como descrito acima;</li>
        <li>endereço IP: só em memória, por até um minuto depois do último pedido;</li>
        <li>registros de funcionamento: até o limite de tamanho descrito acima;</li>
        <li>métricas de desempenho: 15 dias.</li>
      </ul>

      <h2>Seus direitos</h2>
      <p>A LGPD garante, entre outros, o direito de confirmar se há tratamento, de acessar, corrigir e pedir a exclusão
        de dados (art. 18). Como o conector não guarda dado que identifique você, em geral não há registro que possa ser
        ligado a uma pessoa. Mesmo assim, escreva pelo <a href="/suporte/">canal de suporte</a>: a resposta sai em até 15
        dias.</p>

      <h2>Segurança</h2>
      <p>Conexão sempre por HTTPS, ferramentas só de leitura e cálculo, limites de uso e código aberto, que qualquer um
        pode auditar.</p>

      <h2>Público</h2>
      <p>O serviço é feito para adultos, em especial para quem trabalha com contabilidade, departamento pessoal e
        recursos humanos. Não é dirigido a menores de 18 anos.</p>

      <h2>Mudanças</h2>
      <p>Mudanças nesta política aparecem nesta página, com a data no topo, e ficam no histórico público do
        <a href="{REPOSITORIO}">repositório</a>.</p>
    </section>"""
    return f"""    <section class="texto">
      <h1>Privacy policy</h1>
      <p class="data">Last updated: {ATUALIZADO["en"]}. It covers the connector (<code>{ENDERECO}</code>) and the pages of
        this site.</p>

      <h2>Who is responsible</h2>
      <p>{NOME} is maintained by Matheus, an independent developer (<a href="https://github.com/matheusStark25">@matheusStark25</a>
        on GitHub), who is the controller of the data processed here under the Brazilian General Data Protection Law
        (LGPD, Law 13,709/2018). Contact goes through the <a href="/en/support/">support channel</a>.</p>

      <h2>What the connector receives</h2>
      <p>The arguments of each tool call: amounts in BRL, dates, quantities and fixed options (for example, the
        termination type) or, for the law search, the question. The connector does not ask for names, tax IDs, addresses
        or documents, and it rejects fields with that kind of data. Arguments and results are used in memory to calculate
        and are not stored.</p>
      <p>What you write in the conversation stays with Anthropic (Claude) or OpenAI (ChatGPT), under their policies. The
        connector receives only what the assistant sends to the tool.</p>

      <h2>What is recorded</h2>
      <p>To count usage and improve the service, each call creates a record with:</p>
      <ul>
        <li>date and time (Brasília time);</li>
        <li>the tool used and the result (success, missing information or the type of error);</li>
        <li>the response time, in milliseconds;</li>
        <li>the client type (Claude, ChatGPT, unverified platform or other), the name the client program declares (for
          example, <code>claude-ai</code>) and the protocol version; when the program says it is ChatGPT or Claude and the
          source address does not confirm it, also the platform it claimed to be;</li>
        <li>up to two visitor codes, one per day and one per month, to estimate how many different people use the
          connector and how many come back.</li>
      </ul>
      <p>Visitor codes never come from the IP address. Each one is a cryptographic digest (HMAC-SHA256), made with a random
        secret that is replaced every day (daily code) and every month (monthly code), of one of these identifiers: the
        anonymous user code that OpenAI already sends in ChatGPT calls, used only when the source address confirms that the
        call left OpenAI's servers; or the random number the connector itself creates for each session. When neither
        exists, the call is counted without a visitor code. The identifier itself is not stored, and on the first use after
        the day (or month) turns, the old secret is deleted. We have no means of our own to link a code to a person: for
        us, visitor codes are anonymized data (LGPD, art. 12).</p>

      <h2>The IP address</h2>
      <p>The IP address of each request is used in memory only, and never written to disk, for two things that are part of
        the service: applying the usage limits described in the <a href="/en/terms/">terms of use</a>, and checking whether a
        request that claims to come from ChatGPT or Claude really left those companies' servers, using the address lists
        that OpenAI and Anthropic publish. The rate limiter keeps an IP address for up to one minute after the last request
        from it; then it is deleted.</p>
      <p>People who use the connector through ChatGPT or Claude do not talk to the server directly: the request leaves
        OpenAI's or Anthropic's servers, and the IP address that arrives is the address of those servers, not the person's.
        On the connector, a person's own IP address only arrives when they connect a program to it directly, such as
        Claude Code.</p>

      <h2>Server technical logs</h2>
      <p>The server keeps no access log: neither the web server that receives connections nor the application records the
        IP address of people who use the connector or open these pages. The application's operational logs (errors and
        warnings) contain no IP addresses and no call values: an unexpected failure is logged only with the error type
        and the place in the code where it happened. These logs rotate by size, up to 5 files of 20 MB per service, and
        the oldest are deleted automatically. Performance metrics, such as request counts and response times, are kept
        for 15 days and contain no IP addresses either.</p>
      <p>The web system with login that runs on the same server is a separate service for people who have an account in
        it: for security, it records the IP address in the audit trail of audited actions, such as signing in. The
        connector does not use that trail.</p>

      <h2>Cookies and tracking</h2>
      <p>The pages of this site use no cookies and no analytics, advertising or third-party tools.</p>

      <h2>Purposes and legal basis</h2>
      <ul>
        <li>to perform the requested calculation (performance of the service the person requests, LGPD art. 7, V);</li>
        <li>to protect the service against abuse and keep it running: the usage limits are part of the service, as the
          <a href="/en/terms/">terms of use</a> say, and applying them requires using each request's IP address, in memory,
          for up to one minute (performance of the service, LGPD art. 7, V);</li>
        <li>to measure usage in aggregate (number of calls, most used tools, errors and distinct people per day and per
          month) only with visitor codes, which are anonymized data for us (LGPD, art. 12).</li>
      </ul>
      <p>No data is sold, there are no ads and no profiles of people. Aggregate usage numbers may be published, such as how
        many calculations were made; data about a person, never.</p>

      <h2>Who else handles data</h2>
      <p>Only infrastructure providers: Oracle Cloud Infrastructure, which hosts the server; DuckDNS, which provides the
        domain name; and Let's Encrypt, which issues the HTTPS certificate. None of them is sent a copy of the usage
        records: they stay on the server's disk and in that disk's backups.</p>

      <h2>International transfer</h2>
      <p>The server runs in Oracle's us-ashburn-1 region, in Ashburn, Virginia (United States). Requests to the connector
        are processed there, and the usage records and the disk backups stay in the same region. This is an international
        transfer of data under art. 33 of the LGPD.</p>
      <p>The transfer is necessary to perform the calculation the person requests and to apply the usage limits that are
        part of the service (LGPD, art. 33, IX, with art. 7, V). Only the minimum reaches the server: the amounts and dates
        of the calculation, which are not stored; the IP address, kept only in memory for up to one minute; and visitor
        codes, which are anonymized data and do not come from the IP address. People who use the connector through ChatGPT
        or Claude already have their conversation processed in the United States by those platforms, under their own
        policies, and the IP address that reaches the server is the address of those platforms' servers.</p>

      <h2>Retention</h2>
      <ul>
        <li>usage records: 400 days, then deleted automatically;</li>
        <li>disk backups: one per day, kept for 3 days; usage records and visitor code secrets may last up to 3 more days
          in them;</li>
        <li>visitor code secrets: replaced every day and every month, as described above;</li>
        <li>IP address: in memory only, for up to one minute after the last request;</li>
        <li>operational logs: up to the size limit described above;</li>
        <li>performance metrics: 15 days.</li>
      </ul>

      <h2>Your rights</h2>
      <p>The LGPD grants, among others, the rights to confirm whether data is processed and to access, correct and request
        deletion of data (art. 18). Since the connector keeps no data that identifies you, there is usually no record that
        can be linked to a person. Still, write through the <a href="/en/support/">support channel</a>: you will get an
        answer within 15 days.</p>

      <h2>Security</h2>
      <p>Always HTTPS, read-only tools, rate limits and open source code that anyone can audit.</p>

      <h2>Audience</h2>
      <p>The service is made for adults, especially people who work in accounting, payroll and human resources. It is not
        directed to anyone under 18.</p>

      <h2>Changes</h2>
      <p>Changes to this policy appear on this page, with the date at the top, and stay in the public history of the
        <a href="{REPOSITORIO}">repository</a>.</p>
    </section>"""


def _termos(idioma: str) -> str:
    if idioma == "pt":
        return f"""    <section class="texto">
      <h1>Termos de uso</h1>
      <p class="data">Última atualização: {ATUALIZADO["pt"]}.</p>
      <h2>1. O serviço</h2>
      <p>O {NOME} é um conector gratuito que faz cálculos trabalhistas e fiscais brasileiros e consulta a legislação, para
        uso em assistentes de IA compatíveis com o MCP. Não há cadastro, cobrança, venda ou anúncio dentro do conector.</p>
      <h2>2. Resultado informativo</h2>
      <p>Os resultados seguem as tabelas e as leis oficiais, mas são informativos: não são consultoria contábil, jurídica
        nem tributária. Confira com um profissional de contabilidade antes de pagar, recolher, descontar, demitir ou
        assinar. Na medida permitida pela lei, o mantenedor não responde por decisões tomadas só com base nos
        resultados.</p>
      <h2>3. Uso permitido</h2>
      <ul>
        <li>não envie dados pessoais (nome, CPF, documentos): use só valores, datas e opções;</li>
        <li>não tente burlar os limites, sobrecarregar o serviço ou usá-lo para algo ilegal;</li>
        <li>encontrou uma falha de segurança? Avise pelo canal privado descrito no <a href="/suporte/">suporte</a>.</li>
      </ul>
      <h2>4. Limites e disponibilidade</h2>
      <p>O serviço tem limites de uso, que fazem parte dele: por usuário ou sessão, por endereço IP e para o serviço todo,
        descritos na <a href="/documentacao/#limites">documentação</a>. Para aplicá-los, o conector usa o endereço IP de
        cada pedido só em memória, por até um minuto e sem gravá-lo, e confere pelo IP se um pedido que diz vir do ChatGPT
        ou do Claude saiu mesmo dos servidores dessas empresas. Os limites podem mudar. O serviço é oferecido como está,
        sem garantia de disponibilidade; pode ser alterado ou encerrado, com aviso nesta página sempre que possível.</p>
      <h2>5. Código e fontes</h2>
      <p>O código é aberto, sob a licença MIT, no <a href="{REPOSITORIO}">GitHub</a>. As tabelas e as leis vêm de fontes
        oficiais públicas, citadas em cada resultado.</p>
      <h2>6. Privacidade</h2>
      <p>O que é registrado, para quê e por quanto tempo está na <a href="/privacidade/">política de privacidade</a>.</p>
      <h2>7. Lei aplicável</h2>
      <p>Estes termos seguem as leis do Brasil. Nada aqui limita direitos que a lei garante a quem usa o serviço, como os
        do Código de Defesa do Consumidor.</p>
      <h2>8. Contato</h2>
      <p>Pelo <a href="/suporte/">canal de suporte</a>.</p>
    </section>"""
    return f"""    <section class="texto">
      <h1>Terms of use</h1>
      <p class="data">Last updated: {ATUALIZADO["en"]}.</p>
      <h2>1. The service</h2>
      <p>{NOME} is a free connector that performs Brazilian payroll and tax calculations and searches the law, for use in
        MCP-compatible AI assistants. There is no sign-up, charge, sale or advertising inside the connector.</p>
      <h2>2. Informative results</h2>
      <p>Results follow the official tables and laws, but they are informative: they are not accounting, legal or tax
        advice. Check with an accounting professional before paying, withholding, dismissing or signing. To the extent
        permitted by law, the maintainer is not liable for decisions based only on the results.</p>
      <h2>3. Acceptable use</h2>
      <ul>
        <li>do not send personal data (names, tax IDs, documents): use only amounts, dates and options;</li>
        <li>do not try to bypass the limits, overload the service or use it for anything illegal;</li>
        <li>found a security issue? Report it through the private channel described in <a href="/en/support/">support</a>.</li>
      </ul>
      <h2>4. Limits and availability</h2>
      <p>The service has usage limits, which are part of it: per user or session, per IP address and service-wide,
        described in the <a href="/en/docs/#limits">documentation</a>. To apply them, the connector uses each request's IP
        address in memory only, for up to one minute and without storing it, and checks by IP whether a request that claims
        to come from ChatGPT or Claude really left those companies' servers. The limits may change. The service is provided
        as is, with no availability guarantee; it may change or end, with notice on this page whenever possible.</p>
      <h2>5. Code and sources</h2>
      <p>The code is open source, under the MIT license, on <a href="{REPOSITORIO}">GitHub</a>. Tables and laws come from
        public official sources, cited in each result.</p>
      <h2>6. Privacy</h2>
      <p>What is recorded, why and for how long is in the <a href="/en/privacy/">privacy policy</a>.</p>
      <h2>7. Governing law</h2>
      <p>These terms follow the laws of Brazil. Nothing here limits rights the law grants to users, such as those of the
        Brazilian Consumer Protection Code.</p>
      <h2>8. Contact</h2>
      <p>Through the <a href="/en/support/">support channel</a>.</p>
    </section>"""


def _suporte(idioma: str) -> str:
    nova_issue, aviso_privado = f"{REPOSITORIO}/issues/new", f"{REPOSITORIO}/security/advisories/new"
    if idioma == "pt":
        return f"""    <section class="texto">
      <h1>Suporte</h1>
      <p>Dúvida, sugestão ou um resultado que parece errado? Abra uma issue no GitHub:</p>
      <p><a class="botao" href="{nova_issue}">Abrir uma issue</a> <a class="botao secundario" href="{REPOSITORIO}/issues">Ver as issues</a></p>
      <h2>O que mandar</h2>
      <ul>
        <li>a ferramenta e os valores usados (valores fictícios servem; nunca mande dados pessoais);</li>
        <li>o resultado que veio e o que você esperava, com a fonte, se tiver (uma tabela oficial, um exemplo da Receita);</li>
        <li>o assistente usado (Claude, ChatGPT ou outro).</li>
      </ul>
      <h2>Falha de segurança ou assunto de privacidade</h2>
      <p>Não abra issue pública. Use o aviso privado do GitHub: <a href="{aviso_privado}">reportar de forma privada</a>.</p>
      <h2>Prazo</h2>
      <p>O projeto é mantido por uma pessoa. As respostas saem assim que possível; pedidos sobre dados pessoais são
        respondidos em até 15 dias, como pede a LGPD.</p>
      <h2>O serviço está no ar?</h2>
      <p><a href="/mcp/health"><code>/mcp/health</code></a> responde <code>"status": "ok"</code> quando o conector está
        calculando normalmente.</p>
    </section>"""
    return f"""    <section class="texto">
      <h1>Support</h1>
      <p>A question, a suggestion or a result that looks wrong? Open an issue on GitHub:</p>
      <p><a class="botao" href="{nova_issue}">Open an issue</a> <a class="botao secundario" href="{REPOSITORIO}/issues">See issues</a></p>
      <h2>What to include</h2>
      <ul>
        <li>the tool and the values used (made-up values are fine; never send personal data);</li>
        <li>the result you got and what you expected, with a source if you have one (an official table, a Federal Revenue
          example);</li>
        <li>the assistant used (Claude, ChatGPT or other).</li>
      </ul>
      <h2>Security or privacy matters</h2>
      <p>Do not open a public issue. Use GitHub's private advisory: <a href="{aviso_privado}">report privately</a>.</p>
      <h2>Response time</h2>
      <p>The project is maintained by one person. Answers come as soon as possible; requests about personal data are
        answered within 15 days, as the LGPD requires.</p>
      <h2>Is the service up?</h2>
      <p><a href="/mcp/health"><code>/mcp/health</code></a> returns <code>"status": "ok"</code> when the connector is
        calculating normally.</p>
    </section>"""


PAGINAS = (
    # caminho, idioma, título, descrição, conteúdo
    ("/", "pt", f"{NOME}: cálculos trabalhistas e fiscais exatos no Claude e no ChatGPT",
     "Conector gratuito para o Claude e o ChatGPT: rescisão, férias, 13º, holerite, INSS, IRRF, FGTS, pró-labore, GPS, "
     "DAS do MEI e DARF em atraso, com as tabelas oficiais e a lei citada. Sem conta e sem dado pessoal.", _inicio),
    ("/en/", "en", f"{NOME}: exact Brazilian payroll and tax calculations in Claude and ChatGPT",
     "Free connector for Claude and ChatGPT: Brazilian termination pay, vacation, 13th salary, payslip, INSS, income "
     "tax, FGTS, pro-labore, GPS, MEI DAS and late DARF, with official tables and cited laws. No account, no personal "
     "data.", _inicio),
    ("/documentacao/", "pt", "Documentação", "Como conectar o Sovereign Accounting Agent ao Claude, ao ChatGPT e a outros clientes "
     "MCP, as ferramentas, exemplos de pedidos e os limites de uso.", _docs),
    ("/en/docs/", "en", "Documentation", "How to connect Sovereign Accounting Agent to Claude, ChatGPT and other MCP "
     "clients, the tools, example prompts and usage limits.", _docs),
    ("/privacidade/", "pt", "Política de privacidade", "O que o conector recebe, o que fica registrado, por quanto tempo "
     "e para quê.", _privacidade),
    ("/en/privacy/", "en", "Privacy policy", "What the connector receives, what is recorded, for how long and why.",
     _privacidade),
    ("/termos/", "pt", "Termos de uso", "As regras de uso do conector gratuito Sovereign Accounting Agent.", _termos),
    ("/en/terms/", "en", "Terms of use", "The rules for using the free Sovereign Accounting Agent connector.", _termos),
    ("/suporte/", "pt", "Suporte", "Como pedir ajuda, relatar um erro de cálculo ou uma falha de segurança.", _suporte),
    ("/en/support/", "en", "Support", "How to get help, report a calculation error or a security issue.", _suporte),
)


def _robots() -> str:
    return f"User-agent: *\nDisallow: /app/\nDisallow: /api/\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n"


def _sitemap() -> str:
    urls = "\n".join(f"  <url><loc>{SITE}{caminho}</loc></url>" for caminho, *_ in PAGINAS)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}\n</urlset>\n'


def gerar() -> Dict[str, str]:
    """``{caminho do arquivo dentro de agente_v2/web: conteúdo}``."""
    arquivos: Dict[str, str] = {}
    for caminho, idioma, titulo, descricao, conteudo in PAGINAS:
        arquivos[caminho.strip("/") + ("/" if caminho != "/" else "") + "index.html"] = _layout(
            idioma, caminho, titulo, descricao, conteudo(idioma))
    arquivos["robots.txt"] = _robots()
    arquivos["sitemap.xml"] = _sitemap()
    return arquivos


def diferencas(pasta: Path = WEB) -> List[str]:
    """Os arquivos que faltam ou estão diferentes do que este módulo gera."""
    return [nome for nome, conteudo in gerar().items()
            if not (pasta / nome).is_file() or (pasta / nome).read_text(encoding="utf-8") != conteudo]


def gravar(pasta: Path = WEB) -> List[str]:
    gravados = []
    for nome, conteudo in gerar().items():
        destino = pasta / nome
        destino.parent.mkdir(parents=True, exist_ok=True)
        if not destino.is_file() or destino.read_text(encoding="utf-8") != conteudo:
            destino.write_text(conteudo, encoding="utf-8", newline="\n")
            gravados.append(nome)
    return gravados


if __name__ == "__main__":
    if "--conferir" in sys.argv:
        faltando = diferencas()
        print("\n".join(faltando) or "As páginas estão em dia.")
        sys.exit(1 if faltando else 0)
    print("\n".join(gravar()) or "Nada mudou.")
