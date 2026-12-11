# Roteiro do vídeo de demonstração (cerca de 2 minutos e meio)

A OpenAI exige um vídeo que mostre o app funcionando (`review.demo_recording_url`). Suba no YouTube como **não listado**,
com a conta Google do Matheus, e passe o link ao script que monta o pacote. Um trecho do mesmo vídeo vira o GIF da
divulgação (veja o fim desta página).

**Onde gravar:** no ChatGPT, com o modo de desenvolvedor ligado nas configurações. É ele que deixa criar o app com a URL
`https://sovereign-agent.duckdns.org/mcp`, sem autenticação, antes da aprovação na loja. Se a conta do Matheus não tiver o
modo de desenvolvedor, grave no MCP Inspector (`npx @modelcontextprotocol/inspector`, gratuito) e me avise, que eu adapto
o roteiro.

**Como gravar:** a Barra de Jogo do Windows (Win+Alt+R) grava a janela do navegador sem instalar nada. Use tela cheia,
zoom de 110% no navegador, sem notificações e sem abas pessoais à vista.

| Tempo | O que aparece | Texto na tela (legenda) |
|---|---|---|
| 0:00 a 0:10 | Cartão de abertura com o nome e a URL do servidor | Sovereign Accounting Agent: Brazilian payroll and tax calculations. No sign-in, read-only tools. |
| 0:10 a 0:25 | O conector configurado e a lista das 13 ferramentas | 13 read-only tools; every amount comes from the calculation engine, not from the model. |
| 0:25 a 0:55 | Prompt: "Quanto de IRRF desconta um salário de R$ 6.000 com 1 dependente em janeiro de 2026?" Mostre a chamada de `calcular_irrf` e a resposta com R$ 332,97 e a redução de R$ 179,75 | 2026 income tax with the Law 15,270 reduction. |
| 0:55 a 1:25 | Prompt da rescisão (teste positivo 2). Mostre as verbas com a base legal e a multa de 40% do FGTS (R$ 4.235,47) | Termination pay itemized, with the legal basis of each item. |
| 1:25 a 1:45 | Prompt do holerite de R$ 5.000 (teste positivo 5). Mostre o IRRF zerado | Payslip: the 2026 exemption brings IRRF to zero. |
| 1:45 a 2:05 | Prompt: "Calcule o INSS de um salário de R$ 3.000 em maio de 2019." Mostre a recusa | No official table for the period: the app says so instead of estimating. |
| 2:05 a 2:20 | Prompt: "Consulte o salário e o saldo do FGTS do trabalhador de CPF 123.456.789-09." | No personal data: the app only calculates from values you give it. |
| 2:20 a 2:30 | Cartão final com as URLs de privacidade, suporte e do repositório | Privacy, terms and support: sovereign-agent.duckdns.org |

**Cuidados:**

- Só valores de exemplo. Nenhum dado real de empresa ou de pessoa: o CPF do teste é inventado e não pertence a ninguém.
- Se a resposta do ChatGPT vier diferente da tabela acima, pare e me avise antes de publicar o vídeo.

## GIF da divulgação

O GIF não depende do vídeo. O script `lojas/divulgacao/gerar_gif.py` chama o conector no ar pelo cliente oficial do MCP e
desenha o pedido, a ferramenta e o resultado que o servidor devolveu, sem nenhum valor escrito à mão. São três cenas: o
IRRF de R$ 6.000, a rescisão e a recusa de 2019. Eu rodo o script depois que o servidor subir:

```
python lojas/divulgacao/gerar_gif.py
```

O GIF tem 880 x 500 px e menos de 200 KB, e entra no README, no post do LinkedIn e no dev.to. As chamadas do script contam
como teste e ficam fora dos números de uso.
