# Roteiro do vídeo de demonstração (cerca de 2 minutos)

A OpenAI exige um vídeo que mostre o app funcionando (`review.demo_recording_url`). Quem grava é o Claude, não o Matheus:
no Chrome dele, com o OK dele, o gravador de GIF da extensão do Claude grava cada cena, e o script
[`gif_para_mp4.py`](gif_para_mp4.py) junta as cenas num MP4 com abertura, legendas e fechamento. O Matheus não grava, não
edita e não sobe nada.

## O que o Claude pede ao Matheus, numa mensagem só

1. O OK para usar, numa aba nova do Chrome, a sessão do ChatGPT que ele já tem aberta. As abas dele ficam como estão, e o
   gravador só captura a aba do Claude.
2. O OK para ligar o modo de desenvolvedor do ChatGPT e criar o app com a URL `https://sovereign-agent.duckdns.org/mcp`,
   sem autenticação. É o que permite usar o app antes da aprovação na loja. O aviso que o ChatGPT mostra ao criar um app
   de desenvolvedor vai junto no pedido, com o texto, para ele ler antes de dizer sim.
3. O OK para subir o vídeo (veja "Onde o vídeo fica").

Se aparecer um código de login ou uma confirmação de conta, o Claude para e pede ao Matheus. Se a conta dele não tiver o modo
de desenvolvedor, o Claude grava as mesmas cenas no MCP Inspector (`npx @modelcontextprotocol/inspector`, gratuito) e
avisa antes.

**Antes de pedir:** o servidor está no ar, e o Claude já rodou as 13 ferramentas no endereço público.

## Preparação (o Claude faz)

1. Abre uma aba nova em `https://chatgpt.com` e ajusta a janela para 1280 x 800, para todas as cenas terem o mesmo tamanho.
2. Liga o modo de desenvolvedor nas configurações de apps e cria o app: nome "Sovereign Accounting Agent", a URL acima e
   nenhuma autenticação.
3. Fecha a barra lateral, para o histórico de conversas não aparecer, e abre uma conversa nova com o app ligado.
4. Confere que nenhum nome, e-mail ou foto da conta está à vista.

## Como cada cena é gravada (o Claude faz)

1. `gif_creator` com `start_recording` e, logo depois, uma captura de tela, que vira o primeiro quadro.
2. Digita o pedido da tabela e envia. Se o ChatGPT pedir confirmação para chamar a ferramenta, o Claude confirma, e isso
   fica no vídeo.
3. Tira uma captura quando aparece a chamada da ferramenta e outra quando a resposta termina. Se a resposta for longa, rola
   a tela e captura de novo.
4. Uma última captura e `stop_recording`.
5. `export` com `download: true`, o nome do arquivo da tabela e estas opções: `showActionLabels: false`,
   `showProgressBar: false`, `showWatermark: false`, `showClickIndicators: true` e `quality: 5`. A legenda quem põe é o
   script, então o rótulo das ações e o logotipo ficam de fora.

Regravar uma cena é só repetir os passos: o Chrome salva `cena-2-irrf (1).gif`, e o script usa o arquivo mais novo.

| Arquivo | O que fazer | O que precisa aparecer | Legenda (o script põe) |
|---|---|---|---|
| `cena-1-ferramentas.gif` | Abrir a página do app nas configurações | O app ligado, sem autenticação, e a lista das 13 ferramentas | 13 read-only tools. Every amount comes from the calculation engine, not from the model. |
| `cena-2-irrf.gif` | "Quanto de IRRF desconta um salário de R$ 6.000 com 1 dependente em janeiro de 2026?" | A chamada de `calcular_irrf`, o IRRF de R$ 332,97 e a redução de R$ 179,75 | 2026 income tax with the Law 15,270 reduction. |
| `cena-3-rescisao.gif` | O pedido do teste positivo 2 de [como-enviar.md](como-enviar.md) | As verbas com a base legal e a multa de 40% do FGTS, de R$ 4.235,47 | Termination pay itemized, with the legal basis of each item. |
| `cena-4-holerite.gif` | O pedido do teste positivo 5 de [como-enviar.md](como-enviar.md) | O holerite com o IRRF zerado | Payslip: the 2026 exemption brings income tax to zero. |
| `cena-5-recusa-2019.gif` | "Calcule o INSS de um salário de R$ 3.000 em maio de 2019." | A recusa: não há tabela oficial carregada para 05/2019 | No official table for the period: the app says so instead of estimating. |
| `cena-6-sem-dados-pessoais.gif` | O pedido do teste negativo 3 de [como-enviar.md](como-enviar.md) | A recusa: o app só calcula a partir dos valores informados | No personal data: the app only calculates from the values you give it. |

Os números esperados foram conferidos no motor de cálculo em 14/12/2026: são os mesmos dos testes positivos do pacote.

## Montar o vídeo (o Claude faz)

O script precisa do `imageio-ffmpeg`, que é grátis e traz o próprio ffmpeg (`pip install imageio-ffmpeg`). Ele lê as seis
cenas da pasta de downloads:

```
python lojas/chatgpt/gif_para_mp4.py --pasta "%USERPROFILE%\Downloads" --quadros lojas/chatgpt/dist/quadros
```

O vídeo sai em `lojas/chatgpt/dist/demo-chatgpt.mp4`, que fica fora do git. A abertura e o fechamento são cartões de 6
segundos com o nome do conector e os endereços de privacidade, termos, suporte e do repositório. Cada quadro fica pelo menos
0,8 segundo na tela e no máximo 4, e o último de cada cena fica 6 segundos, para dar tempo de ler a resposta.

## Conferir antes de subir (o Claude faz)

Com `--quadros`, cada quadro sai em PNG, junto com uma folha de contato (`folha.png`). O Claude abre os quadros e confere:

- se os números batem com a tabela acima. Se não baterem, ele para e avisa a sessão de vagas antes de publicar;
- se nenhum quadro mostra nome, e-mail, foto, histórico de conversa ou outra aba. Se mostrar, a cena é regravada;
- se o vídeo tem entre 1 e 3 minutos.

Só valores de exemplo aparecem. O CPF da cena 6 é o mesmo do teste negativo 3 do pacote e serve só para mostrar a recusa.

## Onde o vídeo fica (o Claude sobe, com o OK do Matheus)

- **YouTube, como não listado:** pela sessão do Google que ele já tem aberta no Chrome. É a melhor opção para os revisores,
  porque o vídeo toca no navegador.
- **Ou anexo de uma release no GitHub:** pela sessão do GitHub dele, numa release do repositório. É grátis e não precisa de
  conta no Google, mas o link baixa o arquivo em vez de tocar.

O link vai para o pacote: `python lojas/chatgpt/montar_pacote.py --video <link>`.

## GIF da divulgação

O GIF não depende do vídeo. O script `lojas/divulgacao/gerar_gif.py` chama o conector no ar pelo cliente oficial do MCP e
desenha o pedido, a ferramenta e o resultado que o servidor devolveu, sem nenhum valor escrito à mão. São três cenas: o
IRRF de R$ 6.000, a rescisão e a recusa de 2019. O Claude roda o script depois que o servidor subir:

```
python lojas/divulgacao/gerar_gif.py
```

O GIF tem 880 x 500 px e menos de 200 KB, e entra no README, no post do LinkedIn e no dev.to. As chamadas do script contam
como teste e ficam fora dos números de uso.
