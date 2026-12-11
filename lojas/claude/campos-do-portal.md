# Claude: campos do portal de conectores

Portal: <https://claude.ai/directory/manage>, **Submit new**, **MCP connector**. Precisa de plano pago do Claude (o Pro
serve). O portal salva o progresso no navegador. Os valores abaixo também estão em `listagem.json`, que o teste confere.

**Antes de enviar:** o servidor precisa estar no ar, e cada ferramenta precisa ter sido usada ao menos uma vez. A Anthropic
pede que quem envia confirme que rodou todas as ferramentas, pelo MCP Inspector ou como conector personalizado no Claude.
Depois que o servidor subir, eu rodo as 13 ferramentas pelo cliente oficial do MCP no endereço público e mando o resultado.
O Matheus adiciona o conector personalizado no Claude e faz 2 ou 3 pedidos dos exemplos.

## 1. Connection

- **Server URL:** `https://sovereign-agent.duckdns.org/mcp`

## 2. Tools

As ferramentas são sincronizadas do servidor. As 13 têm `title`, `readOnlyHint: true`, `destructiveHint: false`,
`idempotentHint: true` e `openWorldHint: false`. Nada para preencher; se o portal acusar alguma falta, me avise.

## 3. Listing

- **Server name (até 100):** Sovereign Accounting Agent
- **One-liner (até 200):**

  Brazilian payroll and tax calculations with official tables: termination (rescisão), vacation (férias), 13th salary, INSS, IRRF 2026 (Lei 15.270), FGTS, payslip and pró-labore.

- **Description (até 2.000):**

  Cálculos trabalhistas e fiscais do Brasil com as tabelas oficiais: rescisão (sem justa causa, justa causa, pedido de demissão e acordo), férias com 1/3, 13º salário, INSS e IRRF 2026 com a redução da Lei 15.270/2025, FGTS, holerite, pró-labore, GPS, DAS do MEI e DARF em atraso. Também consulta 12 leis, entre elas a CLT, citando o artigo com o link oficial. Cada número sai de um motor de cálculo com aritmética decimal exata, não do modelo. Se falta um dado, a ferramenta pergunta; se não há tabela oficial para o período, ela avisa em vez de estimar. Não pede conta, não aceita nome, CPF ou CNPJ e não grava os valores calculados. O resultado é informativo: confirme com um profissional de contabilidade antes de pagar ou assinar.

  Brazilian payroll and tax calculations with the official tables: termination pay, vacation, 13th salary, INSS and IRRF 2026 with the Law 15,270/2025 reduction, FGTS, payslip, owner's pay (pró-labore), GPS, MEI DAS and late DARF, plus a search of 12 Brazilian laws, including the CLT, that cites the article. Numbers come from an exact decimal calculation engine, not from the model; missing data is asked for, and periods without an official table are refused instead of estimated. No account and no personal data; the values you send are not stored. Results are informative and should be confirmed by an accounting professional.

- **Categories (de 1 a 5):** Finance, Productivity, Legal, nessa ordem de preferência, se o portal tiver essas
  categorias. Se não tiver, escolha as mais próximas.
- **Documentation URL:** https://sovereign-agent.duckdns.org/en/docs/
- **Privacy policy URL:** https://sovereign-agent.duckdns.org/en/privacy/
- **Support contact:** https://sovereign-agent.duckdns.org/en/support/ (o suporte é pelas Issues do GitHub, sem e-mail pessoal)
- **Icon:** `agente_v2/web/assets/icone-512.png` (PNG quadrado de 512 px)
- **URL slug (não muda depois de publicado):** `sovereign-accounting-agent`

## 4. Use cases

1. Primary use cases:
   - Calculate a Brazilian termination (rescisão) for any dismissal type, with notice, vacation, 13th salary and the FGTS fine.
   - Check a monthly payslip: INSS, IRRF with the 2026 rules (Lei 15.270), FGTS and net pay.
   - Calculate vacation, 13th salary, pró-labore, the self-employed GPS, the MEI DAS or a late DARF.
   - Look up what the CLT and other Brazilian laws say, with the article cited and linked.
2. What users need before connecting: Nothing: no account, no plan and no setup.
3. Reads, writes or both: Read only. The tools calculate and return results; nothing is written, changed or sent anywhere.

## 5. Company

- **Company name:** Matheus (independent developer)
- **Website:** https://sovereign-agent.duckdns.org/en/
- **Primary contact:** o e-mail da conta do Matheus. Só a Anthropic vê esse contato; ele não aparece na listagem.

## 6. Authentication

- **Authentication requirement:** none. None. The tools are public, read-only calculations and take no personal data.

## 7. Data handling

- **API:** First-party: the MCP server and the calculation engine are the developer's own; no third-party API is called.
- **Personal health data:** no.
- **Sponsored content:** no.

## 8. Test & launch

Marque só depois do teste do servidor no ar, descrito no início desta página. Não ponha senha nem token no portal: o conector
não tem nenhum.

## 9. Compliance

As sete declarações são do Matheus: diretrizes do diretório, uso de API própria, transações financeiras, mídia gerada por IA,
prompt injection, coleta de dados da conversa e documentação pública. O conector cumpre todas:

- usa só o próprio servidor;
- não move dinheiro e não gera mídia;
- não tem instrução escondida nas descrições;
- não lê a conversa além dos argumentos de cada ferramenta;
- tem documentação pública em https://sovereign-agent.duckdns.org/en/docs/.

## 10. Review and submit

Envie. O padrão é entrar como conector **Community** depois da verificação automática. Se uma pessoa revisar, o prazo
depende da fila. Dúvidas sobre o envio: `mcp-review@anthropic.com`.
