# Registros e listas de servidores MCP

Conferido em 14/12/2026. Todos são gratuitos. Quem faz é o Claude, com o OK do Matheus para cada envio; o Matheus só
digita um código de login quando aparecer um. Os textos abaixo estão prontos.

## 1. Registro oficial do MCP (primeiro, porque a Glama e a PulseMCP leem dele)

A publicação é pelo workflow [`publicar-registro-mcp.yml`](../../.github/workflows/publicar-registro-mcp.yml), disparado
à mão. Ele não usa o login do Matheus: entra no registro pelo OIDC do próprio GitHub Actions, sem senha, token ou segredo
guardado.

- **Rodar:** o GitHub só mostra um workflow manual depois que ele está na branch padrão. Depois do merge no `main`, o
  Claude abre Actions, "Publicar no registro do MCP", e clica em Run workflow, pela sessão do GitHub do Matheus no Chrome e
  com o OK dele. Com o `gh` instalado, é `gh workflow run publicar-registro-mcp.yml`.
- **O que ele faz:** baixa o `mcp-publisher` na versão fixa (v1.8.1), confere a assinatura do binário com o cosign, entra
  com `login github-oidc` e publica o [`server.json`](server.json). Os passos seguem o guia oficial
  (<https://modelcontextprotocol.io/registry/github-actions>).
- **O `server.json`:** servidor remoto `streamable-http`, nome `io.github.matheusStark25/sovereign-accounting-agent` e
  versão 1.1.0. Uma versão publicada não muda: cada nova publicação precisa de um número de versão novo.
- **O nome:** com o login do GitHub, o registro só aceita nomes `io.github.<dono do repositório>/...`. Se ele recusar o nome
  por causa de maiúsculas, troque para o usuário exatamente como o GitHub mostra e rode de novo.
- **Plano B, sem o workflow:** `mcp-publisher login github` e, dentro de `lojas/registros`, `mcp-publisher publish`. O login
  pede um código no navegador, que o Matheus digita.
- O registro ainda está em prévia: as regras podem mudar. A fonte da verdade continua sendo o `server.json` do repositório.

## 2. PulseMCP: nada a fazer além do item 1

A página de envio da PulseMCP (atualizada em 3/9/2026) diz que os envios e as alterações estão pausados e pede para publicar
no registro oficial, que ela puxa sozinha quando voltar.

## 3. Glama (as duas listas awesome exigem)

- **Conector remoto:** a Glama diz que quem publica no registro oficial não precisa de envio separado. Ela sincroniza de
  hora em hora os servidores do registro com endereço Streamable HTTP, mas cada um passa por revisão, e só entram os
  conectores aprovados que respondem pela internet. Depois do item 1, o Claude confere se o conector apareceu em
  <https://glama.ai/mcp/connectors>. Se não aparecer em alguns dias, ele cadastra a URL `https://sovereign-agent.duckdns.org/mcp`
  lá, com a sessão do GitHub do Matheus e o OK dele.
- **Servidor (o repositório):** servidores de código aberto podem ser enviados a partir do GitHub. O Claude usa **Add
  Server** em <https://glama.ai/mcp/servers> com o repositório `https://github.com/matheusStark25/sovereign-accounting-agent`.
- **Reivindicar a listagem (claim):** para o repositório, é grátis e imediato para o dono, pelo GitHub. Para o conector, a
  Glama aceita a identidade do GitHub, um registro DNS TXT ou o arquivo `/.well-known/glama.json` no domínio. O GitHub é o
  caminho que não mexe no servidor.
- **Depois:** com os dois endereços da Glama, o Claude põe o selo no README e o link no rodapé do site do conector. A lista
  de servidores remotos exige esse link no site, e o README não serve. Essa mudança sobe com um novo OK de push.

## 4. awesome-mcp-servers (`punkpeye/awesome-mcp-servers`)

Lista de servidores com repositório público que a pessoa pode rodar. O projeto roda na máquina (o servidor MCP por stdio) e
também no ar. Exige o selo da Glama no README, conferido antes do merge.

- **Seção:** Finance & Fintech (💰), em ordem alfabética.
- **Linha (substitua o selo pelo endereço real da Glama):**

```
- [matheusStark25/sovereign-accounting-agent](https://github.com/matheusStark25/sovereign-accounting-agent) [![matheusStark25/sovereign-accounting-agent MCP server](https://glama.ai/mcp/servers/matheusStark25/sovereign-accounting-agent/badges/score.svg)](https://glama.ai/mcp/servers/matheusStark25/sovereign-accounting-agent) 🐍 ☁ 🏠 🍎 🪟 🐧 - Brazilian payroll and tax calculations (termination, vacation, 13th salary, INSS, IRRF 2026, FGTS) with exact decimal math and official tables, plus Brazilian law search with citations.
```

- **Pull request:** título "Add Sovereign Accounting Agent"; na descrição, uma frase sobre o que o servidor faz e o link da
  Glama.

## 5. awesome-remote-mcp-servers (`punkpeye/awesome-remote-mcp-servers`)

Lista de servidores remotos. Regras:

- quem abre o pull request precisa ter dado estrela no repositório da lista;
- o conector precisa estar na Glama como conector, com selo;
- o site precisa ter link para a página da Glama (o item 3 resolve isso).

O sistema da lista confere se a URL responde a `initialize`, e o conector responde.

```
- [Sovereign Accounting Agent](https://sovereign-agent.duckdns.org/en/) `https://sovereign-agent.duckdns.org/mcp`
[![Sovereign Accounting Agent MCP connector](https://glama.ai/mcp/connectors/ID/badges/score.svg)](https://glama.ai/mcp/connectors/ID)
🔓 - Brazilian payroll and tax calculations with official tables: termination, vacation, 13th salary, INSS and IRRF.
```

Troque `ID` pelo identificador que a Glama der. A frase tem menos de 120 caracteres, como a lista pede.

## 6. mcp.so

Em <https://mcp.so/submit>, o Claude escolhe o tipo **Remote Server** e informa o repositório e o nome, pela sessão do
GitHub do Matheus e com o OK dele. A listagem entra depois de uma revisão. **Não pague a taxa de US$ 69:** ela só pula a
revisão, e a regra do projeto é custo zero.

## Como o Claude faz os pull requests e o aviso de segurança

Tudo com o OK do Matheus, pelo `gh`, a linha de comando oficial do GitHub. Ele não está instalado nesta máquina: a
instalação é grátis (`winget install --id GitHub.cli`), e o `gh auth login` mostra um código que o Matheus digita no
navegador. Os comandos abaixo agem na conta dele.

- **Aviso privado de vulnerabilidade** (a página de suporte manda as falhas de segurança para esse canal):

```
gh api -X PUT repos/matheusStark25/sovereign-accounting-agent/private-vulnerability-reporting
gh api repos/matheusStark25/sovereign-accounting-agent/private-vulnerability-reporting
```

  A segunda linha confere: a resposta precisa ser `{"enabled":true}`.

- **A estrela que a lista remota exige:** `gh api -X PUT user/starred/punkpeye/awesome-remote-mcp-servers`.
- **Cada pull request:** `gh repo fork punkpeye/<lista> --clone`, a linha acima na seção certa, um commit e
  `gh pr create --title "Add Sovereign Accounting Agent"`, com a descrição do item 4 ou 5.

## Fora por enquanto

- **Smithery:** encerrou os serviços de conexão em 31/10/2026. Se ela reabrir o cadastro, o `server.json` serve de base.
