# TabNews (ter 15/12)

**Título:** Construí um servidor MCP que faz cálculo trabalhista no Claude e no ChatGPT, e o modelo não faz a conta

**Texto:**

Nos últimos meses construí sozinho o Sovereign Accounting Agent, um assistente de folha de pagamento e contabilidade para
a lei brasileira. Agora uma parte dele está aberta para qualquer pessoa: um servidor MCP remoto, sem cadastro, que funciona
dentro do Claude e do ChatGPT.

## A regra que guiou tudo

Valor em dinheiro sai do código, nunca do modelo de linguagem. O modelo entende o pedido, escolhe a ferramenta e explica
o resultado. Quem calcula é um motor com `Decimal`, que usa a tabela oficial da competência. Se falta um dado, a ferramenta
devolve `faltam_dados` com a pergunta certa. Se não há tabela para o período, ela recusa. Isso parece óbvio, mas muda o
comportamento: o assistente para de "completar" uma conta que não tem como saber.

## O que deu trabalho

- **Duas eras do protocolo.** O servidor fala o MCP clássico, com `initialize` (versões de 2024-11-05 a 2025-11-25), e a
  versão de 2026-07-28, sem estado e com cabeçalhos `Mcp-Method` e `Mcp-Name`. Testei as três formas com o cliente oficial
  em Python (`mcp` 2.3.0).
- **Servidor grátis com 2 processadores.** Sem login, o `/mcp` precisa se defender sozinho: limite por pessoa e por rede,
  limite global, no máximo 2 cálculos ao mesmo tempo com fila curta e tempo máximo por chamada. Quando lota, a resposta é
  rápida: "tente de novo em alguns segundos".
- **Contar uso sem vigiar ninguém.** O código de visitante nunca vem do IP: só do código anônimo de usuário que a OpenAI já
  manda nas chamadas do ChatGPT ou do número aleatório que o conector cria para cada sessão. Cada código é um HMAC com um
  sal que muda todo dia (e outro que muda todo mês); o sal antigo é apagado na virada. Dá para contar quem volta no mês
  sem conseguir ligar o código a ninguém. O IP fica só na memória do limite de uso, por até um minuto.
- **Confiar, mas conferir.** Qualquer programa pode dizer que é o ChatGPT. A OpenAI e a Anthropic publicam as faixas de IP
  de onde saem os conectores; o servidor baixa essas listas (a da OpenAI a cada 6 horas, a da Anthropic a cada 24) e
  guarda a última boa se o download falhar. Quem diz ser plataforma e chama de fora das faixas ganha um limite menor e
  nunca conta como pessoa.

## Como sei que a conta está certa

Montei um gabarito independente a partir das tabelas oficiais e medi o motor contra ele, em ambiente de teste. Na primeira
rodada, a medição achou um erro de arredondamento no IRRF que os testes automatizados não pegavam. Depois da correção:
82 de 82 casos fixos e 600 de 600 casos sorteados batem centavo por centavo, e os 11 exemplos oficiais de IRRF 2026 da
Receita e do MGI dão o mesmo valor. O projeto tem mais de 1.400 testes automatizados.

## Para testar

- Site, com o passo a passo para conectar: https://sovereign-agent.duckdns.org
- Endereço do servidor MCP: `https://sovereign-agent.duckdns.org/mcp`
- Código: https://github.com/matheusStark25/sovereign-accounting-agent

Ainda não tem usuários. Críticas de quem trabalha com DP, contabilidade ou MCP são o que eu mais quero agora.
