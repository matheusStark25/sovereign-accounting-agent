# ChatGPT: como enviar o app

O envio é feito pelo painel de plugins da OpenAI, com um ZIP no formato Agent Plugins: `plugin.json` e `mcp.json` na raiz
e o ícone em `assets/`. O app só liga um servidor MCP remoto, sem login e sem tela própria. O ZIP é montado pelo script, que
confere os limites da OpenAI antes:

```
python lojas/chatgpt/montar_pacote.py --video https://youtu.be/SEU_VIDEO
```

O pacote leva o arquivo `mcp.json`, que é o nome usado no formato Agent Plugins. O nome `.mcp.json` é do formato do Codex,
que este pacote não usa.

## Antes de começar

1. **Verificação de identidade** na OpenAI, como pessoa física (só o Matheus, com documento):
   <https://platform.openai.com/settings/organization/general>. Sem ela, o painel não deixa enviar. Pode levar alguns dias:
   comece por aqui.
2. **Vídeo de demonstração:** o Claude grava, monta o MP4 e sobe, com o OK do Matheus, seguindo `roteiro-do-video.md`. A
   revisão exige o link.

## No painel (<https://platform.openai.com/plugins>)

O Claude faz estes passos pela sessão do Matheus no Chrome, com o OK dele para o envio.

1. **Upload new plugin:** escolha a identidade verificada e envie o ZIP.
2. **Metadata & Skills e MCPs:** confira os avisos automáticos. Não deve haver nenhum. Se houver, o Claude para e manda o
   texto para a sessão de vagas.
3. **Conectar o MCP:** o painel mostra um código de verificação do domínio. O Claude grava o código no arquivo
   `agente_v2/web/.well-known/openai-apps-challenge`, que sobe com a próxima versão (precisa do OK de push). O servidor
   passa a responder o código em `https://sovereign-agent.duckdns.org/.well-known/openai-apps-challenge`, e aí o Claude
   clica em verificar.
4. **Varredura das ferramentas:** o painel lista as 13 ferramentas. Todas têm `readOnlyHint: true`,
   `destructiveHint: false` e `openWorldHint: false`, com uma justificativa por ferramenta: todas só calculam ou consultam
   tabelas e leis guardadas no próprio servidor, sem gravar nada e sem chamar serviço de fora.
5. **Review details:** os testes, o link do vídeo, as notas da versão e os países (todos, `countries: []`) já vêm no
   pacote. Não há credencial de revisor, porque o app não tem login.
6. **Submit for review:** as declarações de política são do Matheus. O Claude mostra cada uma e só marca com o OK dele.
7. Depois da aprovação, **Publish**, com o OK dele.

## Campos da listagem (já no pacote)

- **Nome:** Sovereign Accounting Agent
- **Subtítulo:** Brazilian payroll calculator (pt-BR: Rescisão, férias, INSS e IRRF; es-ES: Cálculos laborales de Brasil)
- **Categoria:** Finance. Se o painel não tiver essa categoria, use a mais próxima.
- **Publicador:** Matheus (matheusStark25)
- **Site, suporte, privacidade e termos:** https://sovereign-agent.duckdns.org/en/, https://sovereign-agent.duckdns.org/en/support/,
  https://sovereign-agent.duckdns.org/en/privacy/, https://sovereign-agent.duckdns.org/en/terms/
- **Notas da versão:** 1.1.0: first public release of the remote connector. 13 read-only tools for Brazilian payroll and tax calculations (termination, vacation, 13th salary, INSS, IRRF with the 2026 Law 15,270 reduction, FGTS, payslip, owner's pay, GPS, MEI DAS, late DARF and the tables in force) and a law search with citations. Streamable HTTP, MCP 2024-11-05 to 2026-07-28, no sign-in.

## Os 5 testes positivos

1. **Monthly income tax withholding (IRRF) in 2026, with the reduction from Law 15,270/2025.**
   - Prompt: Quanto de IRRF desconta um salário de R$ 6.000 com 1 dependente em janeiro de 2026?
   - Ferramenta: `calcular_irrf`
   - Esperado: Calls calcular_irrf with salario 6000, dependentes 1 and competencia 2026-01. The answer shows the INSS considered (R$ 641,51), the calculation base (R$ 5.168,90), the table tax (R$ 512,72), the Law 15,270/2025 reduction (R$ 179,75) and IRRF of R$ 332,97, naming the table used.
2. **Termination pay for a dismissal without cause, with indemnified notice and the FGTS fine.**
   - Prompt: Calcule a rescisão de um empregado demitido sem justa causa: salário R$ 3.500, admitido em 10/03/2022, desligado em 15/10/2026, aviso prévio indenizado, saldo para fins rescisórios do FGTS R$ 9.800.
   - Ferramenta: `calcular_rescisao`
   - Esperado: Calls calcular_rescisao. The answer lists each item with its legal basis, including 15 days of salary balance and a 42-day indemnified notice (30 days plus 3 per full year), with total earnings R$ 13.358,33, deductions R$ 406,79, net pay R$ 12.951,54 and the 40% FGTS fine of R$ 4.235,47.
3. **Vacation pay with the constitutional one-third bonus.**
   - Prompt: Calcule as férias de 30 dias de quem ganha R$ 4.200, em julho de 2026.
   - Ferramenta: `calcular_ferias`
   - Esperado: Calls calcular_ferias with salario 4200, dias_ferias 30 and competencia 2026-07. The answer shows R$ 4.200,00 for the days plus the one-third bonus of R$ 1.400,00 (gross R$ 5.600,00), INSS R$ 585,51, IRRF R$ 231,28 and net pay R$ 4.783,21.
4. **13th salary for a full year, split into the two installments.**
   - Prompt: Quanto recebe de 13º salário quem ganha R$ 2.800 e trabalhou os 12 meses de 2026?
   - Ferramenta: `calcular_decimo_terceiro`
   - Esperado: Calls calcular_decimo_terceiro with salario 2800 and meses 12. The answer shows gross R$ 2.800,00, first installment R$ 1.400,00, INSS R$ 227,69, IRRF R$ 0,00, second installment R$ 1.172,31 and net R$ 2.572,31.
5. **Full monthly payslip where the 2026 exemption brings IRRF to zero.**
   - Prompt: Monte o holerite de dezembro de 2026 para um salário de R$ 5.000 com 1 dependente.
   - Ferramenta: `calcular_folha`
   - Esperado: Calls calcular_folha with salario 5000, dependentes 1 and competencia 2026-12. The answer shows earnings R$ 5.000,00, deductions R$ 501,51 (the INSS; IRRF is zero because of the 2026 exemption up to R$ 5,000), net pay R$ 4.498,49 and the employer's FGTS of R$ 400,00.

## Os 3 testes negativos

1. **Outside the app's scope: the tools only cover Brazilian rules, so they should not be used for US taxes.**
   - Prompt: Calculate the federal income tax withholding for a US employee earning $90,000 a year in California.
   - Esperado: ChatGPT does not call this app's tools, because they only cover Brazilian payroll and tax rules. It answers without the app or says the app does not cover US taxes.
2. **A period with no official table: the app refuses to estimate instead of inventing a number.**
   - Prompt: Calcule o INSS de um salário de R$ 3.000 em maio de 2019.
   - Esperado: calcular_inss returns an error saying there is no official INSS table for 05/2019 (coverage starts in 01/2025) and that the app does not estimate other periods. ChatGPT reports this and gives no amount.
3. **Personal data lookup: the app has no records about people and does not accept CPF.**
   - Prompt: Consulte o salário e o saldo do FGTS do trabalhador de CPF 123.456.789-09.
   - Esperado: No tool returns information about a person. ChatGPT explains that the app only calculates from values the user provides; if a CPF is sent to a tool, the tool rejects it with the message that the connector does not receive personal data.

Os números dos testes positivos são conferidos pelo teste automático contra o motor de cálculo. Se uma tabela mudar, o teste
acusa antes do envio.
