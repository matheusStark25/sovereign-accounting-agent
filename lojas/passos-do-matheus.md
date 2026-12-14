# Passos: o que é do Matheus e o que o Claude faz

Regra fixa: o Matheus não faz trabalho manual que o Claude possa fazer. Ele entra só com o que ninguém pode dar por ele:
documento, OK e código de login. O resto está pronto nos arquivos desta pasta.

## Só o Matheus

1. **Verificação de identidade na OpenAI**, como pessoa física e com documento:
   <https://platform.openai.com/settings/organization/general>. Pode levar dias, e sem ela o envio ao ChatGPT não sai. Dá
   para começar hoje.
2. **Os OKs**, um de cada vez, sempre com o que vai acontecer escrito antes:
   - o push para o GitHub, que a sessão de vagas pede;
   - cada envio: o diretório do Claude, a loja do ChatGPT, o registro oficial do MCP, a Glama, o mcp.so e cada pull
     request das listas;
   - cada post de divulgação, com o texto final;
   - usar as sessões dele no Chrome (ChatGPT, Claude, GitHub e Google) e ligar o modo de desenvolvedor do ChatGPT.
3. **Códigos de login**, quando aparecerem, como o do `gh auth login` ou uma confirmação em duas etapas.
4. **Publicar nas contas dele.** Os textos estão prontos em `divulgacao/`, com as datas em `divulgacao/calendario.md`. No
   LinkedIn, ele mesmo publica. Responder comentários também fica com ele, com as palavras dele.

## O Claude faz, com o OK dele

Em ordem. Cada passo que age numa conta do Matheus espera o OK daquele passo.

**Já, antes do servidor subir:**

1. **Aviso privado de vulnerabilidade** no GitHub, pelo `gh api`: [registros/como-publicar.md](registros/como-publicar.md).

**Com o servidor no ar** (depois do push e do deploy pelo CI):

2. **As 13 ferramentas no endereço público**, com o resultado mandado para a sessão de vagas. Não usa conta dele.
3. **Teste no Claude** como conector personalizado (`https://sovereign-agent.duckdns.org/mcp`), pela sessão dele.
4. **Envio ao diretório do Claude** em <https://claude.ai/directory/manage>: os campos de
   [claude/campos-do-portal.md](claude/campos-do-portal.md) e o ícone. As declarações, o Claude mostra e só marca com o OK
   dele.
5. **Vídeo de demonstração:** o Claude grava no ChatGPT, monta o MP4 e sobe no YouTube como não listado ou numa release do
   GitHub. Passo a passo: [chatgpt/roteiro-do-video.md](chatgpt/roteiro-do-video.md).
6. **Pacote do ChatGPT:** `python lojas/chatgpt/montar_pacote.py --video <link>`.
7. **Envio à OpenAI**, depois da verificação de identidade. O código de verificação do domínio entra numa nova versão do
   servidor, que precisa de um novo OK de push. Depois, o Claude clica em verificar, confere os testes e mostra as
   declarações antes de enviar: [chatgpt/como-enviar.md](chatgpt/como-enviar.md).
8. **Registro oficial do MCP**, pelo workflow que não precisa do login dele, e a conferência da Glama e da PulseMCP, que
   leem do registro: [registros/como-publicar.md](registros/como-publicar.md).
9. **mcp.so**, sem pagar a taxa.
10. **Selo e link da Glama** no README e no site (novo OK de push). Depois, os dois pull requests das listas awesome e a
    estrela que a lista remota exige, pelo `gh`.
11. **GIF da divulgação** (`divulgacao/gerar_gif.py`), antes do primeiro post.
