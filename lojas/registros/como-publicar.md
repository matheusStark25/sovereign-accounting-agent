# Registros e listas de servidores MCP

Conferido em 11/12/2026. Todos são gratuitos, a não ser onde está escrito o contrário. Todos pedem o login do Matheus no
GitHub, então o envio é dele. Os textos abaixo estão prontos.

## 1. Registro oficial do MCP (primeiro, porque outros leem dele)

O envio não é por pull request. É pelo programa `mcp-publisher`, com login do GitHub:

```
mcp-publisher login github
cd lojas/registros
mcp-publisher publish
```

- O arquivo `server.json` já está pronto: servidor remoto `streamable-http`, nome `io.github.matheusStark25/sovereign-accounting-agent`
  e versão 1.1.0.
- O registro só confere se o nome pertence à conta do GitHub. Se ele recusar o nome por causa de maiúsculas, troque para o
  usuário exatamente como o GitHub mostra e rode de novo.
- Para instalar o `mcp-publisher`, baixe o binário para Windows na página de releases do repositório
  `modelcontextprotocol/registry`, no GitHub.
- A PulseMCP pausou os envios diretos e puxa os servidores do registro oficial. Publicar aqui já cobre a PulseMCP.

## 2. Glama (as duas listas awesome exigem)

Entre em <https://glama.ai> com o GitHub.

- **Servidor:** use **Add Server** em <https://glama.ai/mcp/servers> e informe o repositório
  `https://github.com/matheusStark25/sovereign-accounting-agent`. Depois, reivindique a listagem (claim).
- **Conector remoto:** cadastre a URL `https://sovereign-agent.duckdns.org/mcp` em <https://glama.ai/mcp/connectors>.
- A Glama não publica instruções de cadastro. Se ela pedir um arquivo `glama.json` ou um Dockerfile, me mande o pedido que
  eu preparo.
- **Depois:** mande os dois endereços da Glama. Eu ponho o selo no README e o link no rodapé do site do conector. A lista de
  servidores remotos exige esse link no site, e o README não serve.

## 3. awesome-mcp-servers (`punkpeye/awesome-mcp-servers`)

Lista de servidores com repositório público que a pessoa pode rodar. O projeto roda na máquina (o servidor MCP por stdio) e
também no ar. Exige o selo da Glama no README, conferido antes do merge.

- **Seção:** Finance & Fintech (💰), em ordem alfabética.
- **Linha (substitua o selo pelo endereço real da Glama):**

```
- [matheusStark25/sovereign-accounting-agent](https://github.com/matheusStark25/sovereign-accounting-agent) [![matheusStark25/sovereign-accounting-agent MCP server](https://glama.ai/mcp/servers/matheusStark25/sovereign-accounting-agent/badges/score.svg)](https://glama.ai/mcp/servers/matheusStark25/sovereign-accounting-agent) 🐍 ☁ 🏠 🍎 🪟 🐧 - Brazilian payroll and tax calculations (termination, vacation, 13th salary, INSS, IRRF 2026, FGTS) with exact decimal math and official tables, plus Brazilian law search with citations.
```

- **Pull request:** título "Add Sovereign Accounting Agent"; na descrição, diga em uma frase o que o servidor faz e ponha
  o link da Glama.

## 4. awesome-remote-mcp-servers (`punkpeye/awesome-remote-mcp-servers`)

Lista de servidores remotos. Regras:

- quem abre o pull request precisa ter dado estrela no repositório da lista;
- o conector precisa estar na Glama como conector, com selo;
- o site precisa ter link para a página da Glama (o item 2 resolve isso).

O sistema da lista confere se a URL responde a `initialize`, e o conector responde.

```
- [Sovereign Accounting Agent](https://sovereign-agent.duckdns.org/en/) `https://sovereign-agent.duckdns.org/mcp`
[![Sovereign Accounting Agent MCP connector](https://glama.ai/mcp/connectors/ID/badges/score.svg)](https://glama.ai/mcp/connectors/ID)
🔓 - Brazilian payroll and tax calculations with official tables: termination, vacation, 13th salary, INSS and IRRF.
```

Troque `ID` pelo identificador que a Glama der. A frase tem menos de 120 caracteres, como a lista pede.

## 5. mcp.so

Em <https://mcp.so/submit>, escolha o tipo **Remote Server** e informe o repositório e o nome. A listagem entra depois de
uma revisão. **Não pague a taxa de US$ 69:** ela só pula a revisão, e a regra do projeto é custo zero.

## Fora por enquanto

- **Smithery:** encerrou os serviços de conexão em 31/10/2026. Se ela reabrir o cadastro, o `server.json` serve de base.
- **PulseMCP:** sem envio direto; puxa do registro oficial (item 1).
