# r/mcp (wed 16/12)

Check the subreddit rules and the flair for projects (usually "showcase") before posting. Post once, from Matheus's own
account, and answer comments personally.

**Title:** I built a remote MCP server for Brazilian payroll math that refuses to guess (no auth, open source)

**Body:**

Brazilian payroll is full of traps: progressive social security brackets, a 2026 income tax reduction (Law 15,270) that
phases out between R$ 5,000 and R$ 7,350, notice periods that grow with tenure. LLMs get these "almost right", which is
the worst kind of wrong.

So I built an MCP server where the model never does the math. It picks a tool and explains the result; a calculation
engine with `Decimal` and the official table for each month produces every number.

Some design choices:

- **Refuse instead of guess.** Missing input returns a `faltam_dados` result with the question to ask. A month with no
  official table returns an error saying so, not an estimate.
- **Both protocol eras.** Legacy `initialize` (2024-11-05 through 2025-11-25, optional signed session ids) and the
  stateless 2026-07-28 version with `Mcp-Method`/`Mcp-Name` headers. Tested with the official Python SDK in legacy, auto
  and pinned modes.
- **Runs on a free 2-core VM with no auth**, so `/mcp` defends itself: per-user and per-network rate limits, a global
  cap, at most 2 calculations at a time with a short queue, per-call time limits, a 64 KB body limit, and a fast "try
  again" when it is full.
- **Usage analytics that never use the IP.** Visitor codes are HMAC-SHA256 of OpenAI's anonymized user id or of the
  connector's own random session number, with a salt that rotates daily (and another that rotates monthly); the old salt
  is deleted at rollover. Calls with neither are not counted as a visitor. IPs stay in the rate limiter's memory for up to
  a minute.
- **Platform claims are checked against the published IP ranges** of OpenAI and Anthropic, refreshed every 6 and 24 hours.
  A client that claims to be ChatGPT from outside those ranges gets a lower limit and is never counted as a person.
- **13 read-only tools** with `readOnlyHint`, `destructiveHint: false`, `idempotentHint` and `openWorldHint: false`.

Measured in a test environment against an independent reference: 82/82 fixed cases and 600/600 random cases match to the
cent, plus all 11 official 2026 income tax examples. The first measurement run caught a rounding bug that the unit tests
had missed.

- Server: `https://sovereign-agent.duckdns.org/mcp` (Streamable HTTP, no auth)
- Docs: https://sovereign-agent.duckdns.org/en/docs/
- Code: https://github.com/matheusStark25/sovereign-accounting-agent

It has no users yet. I'd love feedback on the transport, the rate limiting, or the privacy approach.
