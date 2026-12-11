# O que só o Matheus pode fazer, em ordem

Cada passo pede login, documento ou conta dele. O resto está pronto nos arquivos desta pasta.

**Hoje, antes do servidor subir:**

1. **OpenAI, verificação de identidade** (pessoa física, com documento):
   <https://platform.openai.com/settings/organization/general>. Pode levar dias, e sem ela o envio fica travado.
2. **GitHub, aviso privado de segurança:** no repositório, abra Settings, Code security, e ative "Private vulnerability
   reporting", se ainda não estiver ativo. A página de suporte manda as falhas de segurança para esse canal.

**Amanhã, com o servidor no ar:**

3. **Claude, conector personalizado:** em Configurações, Conectores, adicione `https://sovereign-agent.duckdns.org/mcp` e
   faça dois ou três pedidos dos exemplos do site. Eu rodo as 13 ferramentas no endereço público e mando o resultado antes.
4. **Claude, envio ao diretório:** em <https://claude.ai/directory/manage>, cole os campos de `claude/campos-do-portal.md`,
   envie o ícone e marque as declarações.
5. **Vídeo de demonstração:** grave seguindo `chatgpt/roteiro-do-video.md`, suba no YouTube como não listado e mande o link.
6. **ChatGPT, envio:**
   - monte o ZIP com `python lojas/chatgpt/montar_pacote.py --video <link>`, ou me peça;
   - envie o ZIP em <https://platform.openai.com/plugins>;
   - mande o código de verificação do domínio que o painel mostrar e espere a nova versão subir;
   - clique em verificar, confira os testes e envie com as declarações.
7. **Registros:** o registro oficial do MCP (`mcp-publisher login github` e `mcp-publisher publish`), a Glama (login com o
   GitHub e Add Server) e o mcp.so (sem pagar). O passo a passo está em `registros/como-publicar.md`.
8. **Listas awesome:**
   - antes, mande os endereços da Glama, que eu ponho o selo e o link no site;
   - depois, abra os dois pull requests com as linhas prontas e dê a estrela que a lista remota exige.
9. **Divulgação:** publique os textos de `divulgacao/` nas datas do calendário. Responda os comentários pessoalmente. Nada
   de conta falsa, robô ou avaliação combinada.
