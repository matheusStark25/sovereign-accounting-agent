# dev.to (thu 17/12)

**Tags:** mcp, python, ai, opensource
**Cover:** the GIF from the demo video, or the product page

---

# Building a remote MCP server that refuses to guess: Brazilian payroll in Claude and ChatGPT

Ask a language model for a Brazilian termination payment and you will usually get something that looks right. The
social security brackets are progressive, the 2026 income tax reduction phases out between R$ 5,000 and R$ 7,350, and the
notice period grows by 3 days per year of service. "Looks right" is not good enough when someone signs a document based
on it.

I'm Matheus, and I built Sovereign Accounting Agent, a payroll and accounting assistant for Brazilian law. This post is
about one piece of it that anyone can use: a free remote MCP server that plugs the calculation engine into Claude and
ChatGPT.

## Rule one: the model never does the math

The model's job is to understand the request, pick a tool and explain the result. Every amount comes from a calculation
engine that uses `Decimal` arithmetic and the official table for the month in question. Each tool returns one of three
outcomes:

- a result, with the legal basis of each item and the tables used;
- `faltam_dados` ("missing data"), with the exact question to ask the user, for example the hire date or the SELIC rate;
- an error that says why, for example that no official table covers May 2019.

The third outcome matters most. A model with a calculator will happily use the 2026 table for 2019. This server refuses,
and the assistant passes the refusal on.

## One endpoint, two protocol eras

MCP changed a lot in two years. The server speaks:

- the **legacy handshake** (`initialize`, versions 2024-11-05 through 2025-11-25), with an optional HMAC-signed
  `Mcp-Session-Id` and `structuredContent` for the versions that support it;
- the **stateless 2026-07-28 version**, where the version travels in `_meta`, `Mcp-Method` and `Mcp-Name` headers must
  match the body, and `server/discover` replaces the handshake.

Notifications get `202` with no body, `GET` and `DELETE` get `405`, and a foreign `Origin` gets `403`. I tested all
three client modes (legacy, auto and pinned 2026-07-28) against a real uvicorn server with the official Python SDK, so the
tests exercise the same code path that Claude and ChatGPT use.

## No auth on a free 2-core VM

A public endpoint with no sign-in has to protect itself, so I layered the limits:

1. Per-user and per-network rate limits, counted all-or-nothing, so a blocked call does not consume quota elsewhere.
2. A global rate limit, with a separate one for the legal search, which is the expensive tool.
3. A bounded worker pool: at most 2 calculations at a time, a short queue, and a time limit per call. A full queue means
   an immediate "busy, try again in a few seconds", never a hanging request.
4. A thread limiter in front of the route, plus a 64 KB body limit that also covers chunked uploads.

A `/mcp/health` endpoint runs a real calculation through the same server and returns 503 when it fails. The deploy pipeline
uses it to roll back a bad release automatically.

## Counting users without tracking them

I want to know whether people come back, because that is the signal that the tool is useful. I don't want IP addresses
anywhere in that count. A visitor code comes from one of two identifiers only: the anonymized user id that OpenAI already
sends with ChatGPT calls, or a random number the connector creates for each session. Never from the IP. The code is an
HMAC-SHA256 of that identifier, with a salt that rotates daily and another that rotates monthly, and the old salt is
deleted at rollover. A call with neither identifier is counted with no visitor code at all. That is enough to count
distinct and returning ChatGPT users within a month (Claude sessions are counted as conversations, next to them), but not
enough to link a code back to a person, even for me. IPs live only in the rate limiter's memory, and a timer deletes each
one a minute after its last request.

## Trust the platform, but check the source IP

Any client can send an `openai/subject` or say it is `claude-ai`. OpenAI and Anthropic both publish the IP ranges their
connector traffic comes from, so the server refreshes those lists (OpenAI's every 6 hours, Anthropic's every 24), checks
each list before using it, and keeps the last good copy when a download fails. A client that claims to be a platform but
calls from outside its ranges gets a middle rate limit, is never counted as a person, and shows up in the dashboard as an
"unverified platform", so I can see how much real traffic the published lists miss. An IP range proves the
infrastructure, not the person: it keeps the numbers honest, it does not authenticate anyone.

## Measurement beats test counts

A large automated test suite (more than 1,400 tests today) still missed a bug.

I built an independent reference implementation from the official tables and measured the engine against it in a test
environment. The first run found an income tax rounding error that no test had caught. After the fix: 82 of 82 fixed cases and 600 of 600 randomly
drawn cases match to the cent, and all 11 official 2026 examples published by the Brazilian Federal Revenue and the
Ministry of Management match.

Tests tell you the code does what you meant. Measurement tells you whether what you meant is right.

## Try it

- Product page and setup: https://sovereign-agent.duckdns.org/en/
- MCP endpoint: `https://sovereign-agent.duckdns.org/mcp` (Streamable HTTP, no auth)
- Code: https://github.com/matheusStark25/sovereign-accounting-agent

It has no users yet, so every bug report and critique helps. I'd especially like feedback from anyone running public MCP
servers on small machines.
