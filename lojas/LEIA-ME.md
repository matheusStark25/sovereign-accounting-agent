# Kits de envio do conector

Tudo o que é preciso para pôr o conector MCP do Sovereign Accounting Agent nas lojas do Claude e do ChatGPT, nos registros
de servidores MCP e na divulgação. O conector responde em `https://sovereign-agent.duckdns.org/mcp`, e o site do produto
fica na raiz do mesmo domínio.

| Arquivo | Para quê |
|---|---|
| [passos-do-matheus.md](passos-do-matheus.md) | A lista curta, em ordem, do que só o Matheus pode fazer (login, documento, conta) |
| [descoberta.md](descoberta.md) | Nome, frase curta, descrição, categorias e palavras-chave em português, inglês e espanhol, e o motivo de cada escolha |
| [claude/campos-do-portal.md](claude/campos-do-portal.md) | Cada campo do portal de conectores do Claude, pronto para colar |
| [chatgpt/como-enviar.md](chatgpt/como-enviar.md) | O passo a passo do painel de plugins da OpenAI, os 5 testes positivos e os 3 negativos |
| [chatgpt/roteiro-do-video.md](chatgpt/roteiro-do-video.md) | O roteiro do vídeo de demonstração que a OpenAI exige (o mesmo vídeo vira o GIF da divulgação) |
| [registros/como-publicar.md](registros/como-publicar.md) | Registro oficial do MCP, Glama, mcp.so, listas awesome, e o que mudou na PulseMCP e na Smithery |
| [divulgacao/](divulgacao/) | Textos de divulgação e o calendário |

Os arquivos que as lojas leem são gerados e conferidos por teste (`agente_v2/tests/test_kits_das_lojas.py`):

- `chatgpt/plugin.json` e `chatgpt/mcp.json`: o pacote do ChatGPT. O ZIP sai de
  `python lojas/chatgpt/montar_pacote.py --video <link do vídeo>`, que confere os limites da OpenAI antes de montar.
- `claude/listagem.json`: os campos do portal do Claude.
- `registros/server.json`: o registro oficial do MCP.

O teste confere os limites de tamanho de cada campo e se cada endereço é servido pelo conector. Ele também roda no motor de
cálculo os 5 testes positivos e confirma que os números escritos no kit são os que o motor devolve.

## Regras que valem para todos os textos

- O conector é um produto completo e gratuito, sem cadastro. Na loja do ChatGPT não se fala de preço, nem para dizer que é
  gratuito: as diretrizes da OpenAI proíbem preço e promoção na listagem. O site pode dizer que é gratuito.
- Só números medidos, sempre ditos como medição em ambiente de teste. O conector ainda não teve usuário real.
- Nada de comparar com outro produto, nada de "o melhor" e nada que não dê para conferir.
