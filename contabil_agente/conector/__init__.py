"""Conector remoto: o servidor MCP por HTTP (Streamable HTTP) para o Claude, o ChatGPT e outros clientes.

- ``ferramentas``: o catálogo público, só de leitura e cálculo, uma ferramenta por cálculo, com esquema rígido;
- ``transporte``: as regras do Streamable HTTP (as duas eras do protocolo), sem depender do FastAPI;
- ``uso``: a contagem anônima de cada chamada, para o painel privado e o contador público;
- ``limites``: o limite de taxa por cliente, com memória limitada;
- ``faixas``: as faixas de IP que a Anthropic e a OpenAI publicam, para confirmar que a chamada veio mesmo do Claude
  ou do ChatGPT;
- ``paginas``: o gerador das páginas públicas do conector em ``agente_v2/web/`` (produto, documentação, privacidade,
  termos e suporte, em português e em inglês).

As rotas ficam em ``agente_v2.rotas_conector``.
"""
