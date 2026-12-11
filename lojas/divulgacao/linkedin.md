# LinkedIn

Publicar com o GIF ou com uma imagem do site. Até três hashtags por post. O link vai no corpo do post: é a escolha mais
simples, embora o LinkedIn possa mostrar menos posts com link.

## Post 1: lançamento (seg 14/12)

> A segunda parcela do 13º vence em 20 de dezembro. Se você precisa conferir uma conta dessas hoje, fiz uma ferramenta para
> isso.
>
> O Sovereign Accounting Agent é um conector que funciona dentro do Claude e do ChatGPT. Você pede em português, por
> exemplo "calcule a rescisão sem justa causa de quem ganha R$ 3.500, admitido em março de 2022", e a resposta vem
> discriminada, com a base legal de cada verba.
>
> O detalhe que mais importa: o modelo de linguagem não faz a conta. Os valores saem de um motor de cálculo com aritmética
> decimal exata e com as tabelas oficiais de cada competência. Se falta um dado, ele pergunta. Se não há tabela oficial
> para o período, ele avisa em vez de chutar.
>
> Calcula rescisão, férias, 13º, INSS, IRRF de 2026 (com a redução da Lei 15.270), FGTS, holerite, pró-labore, DAS do MEI e
> DARF em atraso. Também consulta a CLT e outras leis, citando o artigo.
>
> Não tem cadastro e não pede nome nem CPF. O código é aberto.
>
> Construí sozinho, e ele ainda não tem usuários: você seria uma das primeiras pessoas a usar. Se você trabalha com DP ou
> contabilidade, teste com um caso que você já conhece o resultado e me diga onde errou ou o que faltou.
>
> Como conectar: https://sovereign-agent.duckdns.org
>
> #contabilidade #departamentopessoal #inteligenciaartificial

## Post 2: IRRF de 2026 (sex 18/12)

> Quem ganha até R$ 5.000 por mês teve o IRRF zerado em 2026, pela Lei 15.270/2025. E pouca gente lembra que a redução
> vale também para o 13º salário (art. 3º-A, § 3º, da Lei 9.250/1995).
>
> Dois exemplos calculados pelo conector que eu construí, com as tabelas oficiais:
>
> • Holerite de dezembro, salário de R$ 5.000 com 1 dependente: INSS de R$ 501,51, IRRF zero e líquido de R$ 4.498,49.
> • Salário de R$ 6.000 com 1 dependente: o imposto pela tabela seria R$ 512,72; a redução da Lei 15.270 tira R$ 179,75, e
>   o IRRF fica em R$ 332,97.
>
> A redução diminui aos poucos entre R$ 5.000 e R$ 7.350 e some acima disso. É nessa faixa que mais aparece erro de conta
> feita à mão.
>
> Para conferir o seu caso, peça no Claude ou no ChatGPT com o conector ligado: https://sovereign-agent.duckdns.org
>
> #IRRF #contabilidade #departamentopessoal

## Post 3: por que o agente se recusa a chutar (qui 7/1)

> Uma decisão de projeto que defendo: o meu agente de contabilidade prefere recusar a chutar.
>
> Quando falta a data de admissão, ele pergunta. Quando pedem o INSS de 2019 e não há tabela oficial desse ano carregada, ele
> diz isso em vez de inventar um número que parece certo. Em cálculo trabalhista, um número plausível e errado é pior do que
> nenhum número.
>
> Para saber se ele acerta, montei um gabarito independente a partir das tabelas oficiais e medi. Num ambiente de teste,
> 82 de 82 casos de folha, férias e 13º, e mais 600 casos sorteados, bateram centavo por centavo. Os 11 exemplos oficiais
> de IRRF 2026 da Receita e do MGI também deram o mesmo valor.
>
> Mas a primeira rodada não deu 100%. A medição achou um erro de arredondamento no IRRF que os testes
> automatizados não pegavam. Corrigi, medi de novo, e só então publiquei. Testes mostram que o código faz o que eu pensei;
> a medição mostra se o que eu pensei está certo.
>
> O conector é aberto e gratuito: https://sovereign-agent.duckdns.org
>
> #engenhariadesoftware #inteligenciaartificial #python

### Versão em inglês do post 3 (para recrutadores de fora)

> A design decision I stand by: my accounting agent would rather refuse than guess.
>
> When the hire date is missing, it asks. When someone asks for 2019 social security and no official 2019 table is loaded,
> it says so instead of inventing a plausible number. In payroll, a plausible wrong number is worse than no number.
>
> To check it, I built an independent reference from the official Brazilian tables and measured. In a test environment, 82 of
> 82 payroll, vacation and 13th-salary cases, plus 600 randomly drawn cases, matched to the cent, and all 11 official 2026
> income tax examples matched.
>
> The first run did not hit 100%. The measurement found an income tax rounding error that the automated tests
> had missed. I fixed it, measured again, and only then shipped. Tests show the code does what I meant; measurement shows
> whether what I meant is right.
>
> It runs as an open-source remote MCP server that works in Claude and ChatGPT: https://sovereign-agent.duckdns.org/en/
>
> #softwareengineering #ai #python

## Post 4: aprovação na loja (quando sair)

> O Sovereign Accounting Agent agora está no diretório de [Claude | ChatGPT]: dá para ligar com um clique, sem configurar
> URL. Ele faz rescisão, férias, 13º, INSS, IRRF de 2026, FGTS e holerite com as tabelas oficiais, e o modelo não faz a
> conta.
>
> [link da listagem]
>
> Se você usar, me conte o que achou. Até aqui são [N, só o número do painel] pessoas usando.

No post 4, ponha o número de pessoas só se for o número medido no painel. Se for pequeno, ponha mesmo assim: é honesto, e
o painel mostra que é estimativa.
