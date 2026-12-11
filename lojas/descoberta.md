# Descoberta: como as pessoas vão achar o conector

O ChatGPT pode sugerir um app no meio da conversa, e o Claude pode sugerir um conector do diretório. Os dois decidem pelo
que está escrito na listagem e nas descrições das ferramentas. Por isso os textos usam as palavras que as pessoas digitam.

## O que as pessoas perguntam e onde essas palavras estão

| Pergunta típica | Onde a palavra aparece |
|---|---|
| "calcular rescisão", "rescisão sem justa causa" | subtítulo pt-BR, descrições, capability 1, keywords, prompt de exemplo 1 |
| "IRRF 2026", "Lei 15.270", "isenção até 5 mil" | descrições, capability 4, keywords, prompt de exemplo 2 |
| "férias", "1/3 de férias", "vender férias" | subtítulo pt-BR, descrições, capability 2, keywords |
| "13º salário", "décimo terceiro" | descrições, capability 3, keywords |
| "INSS", "tabela do INSS 2026" | subtítulo pt-BR, descrições, capabilities 4 e 8, keywords |
| "FGTS", "multa de 40%" | descrições, capabilities 1 e 5, keywords |
| "holerite", "folha de pagamento" | descrições, capability 5, keywords, prompt de exemplo 3 |
| "pró-labore", "DAS MEI", "DARF atrasado", "GPS" | descrições, capabilities 6 e 7, keywords |
| "o que a CLT diz sobre..." | descrições, capability 9, keywords |

As 13 ferramentas do servidor também têm título e descrição com esses termos, e o modelo lê essas descrições para decidir
quando chamar cada uma.

## Nome

**Sovereign Accounting Agent**, igual em todas as lojas. A OpenAI recusa nome genérico como "Cálculo Trabalhista" e pede
que não se acrescente "MCP" ou "Plugin" ao nome. As palavras de busca ficam no subtítulo, na descrição e nas palavras-chave.

## ChatGPT: textos por idioma

O pacote da OpenAI aceita traduções por idioma (`publication.translations`), com subtítulo e descrição. O texto-base fica em
inglês, que é a língua da revisão, e as traduções são em português do Brasil e em espanhol:

| Idioma | Subtítulo (até 30) | Descrição |
|---|---|---|
| base (inglês) | Brazilian payroll calculator | `interface.longDescription` em `chatgpt/plugin.json` |
| pt-BR | Rescisão, férias, INSS e IRRF | `publication.translations.pt-BR` |
| es-ES | Cálculos laborales de Brasil | `publication.translations.es-ES` |

- **Categoria:** Finance. Se o painel não oferecer essa categoria, use a mais próxima (Business, depois Productivity).
- **Capabilities (9) e keywords (25):** em inglês, com o termo em português entre parênteses, porque esses campos não têm
  tradução por idioma.
- **Prompts de exemplo (3):** em português, porque quem vai usar é o público brasileiro.

## Claude: um texto só

O portal do Claude não tem campo por idioma. A frase curta está em inglês, com os termos em português entre parênteses, e a
descrição tem um parágrafo em português e outro em inglês. Os textos estão em `claude/listagem.json` e em
`claude/campos-do-portal.md`.

- **Categorias (de 1 a 5):** Finance, Productivity e Legal, na ordem de preferência, se o portal tiver essas três. Se não
  tiver, escolha as mais próximas: o portal não publica a lista antes do envio.

## Registros e listas

Os registros e as listas são em inglês (`registros/server.json` e `registros/como-publicar.md`). O registro oficial aceita
até 100 caracteres de descrição, e a lista de servidores remotos aceita até 120.
