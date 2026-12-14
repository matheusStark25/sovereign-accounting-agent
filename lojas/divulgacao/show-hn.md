# Show HN (tue 5/1/2027, 8-10am New York time)

Post from Matheus's account, stay around for the first hours, and answer every comment. Do not ask anyone to upvote: HN
penalizes vote rings.

**Title (max. 80 characters):** Show HN: An MCP server for Brazilian payroll where the LLM never does the math

**URL:** https://sovereign-agent.duckdns.org/en/

**First comment (posted right after):**

> Hi HN, I'm Matheus. I built this alone, as part of a larger accounting assistant for Brazilian law.
>
> The core rule: money never comes from the language model. The model picks a tool and explains; a Decimal calculation
> engine with the official table for each month computes. When input is missing, the tool asks; when no official table
> covers a month, it refuses instead of estimating.
>
> It's a remote MCP server (Streamable HTTP, no auth) that works in Claude and ChatGPT. It speaks both the legacy
> handshake versions and the stateless 2026-07-28 version. It runs on a free 2-core VM, so the endpoint has per-user,
> per-network and global limits, a small worker pool with a short queue, and fails fast with "try again" when full.
>
> Privacy: no IPs stored, and visitor codes never come from the IP. They are HMAC codes of OpenAI's anonymized user id or
> of the connector's own session number, with a salt that rotates daily and monthly and is deleted at rollover. Clients
> that claim to be ChatGPT or Claude are checked against the IP ranges those companies publish.
>
> Accuracy, measured in a test environment against an independent reference built from the official tables: 82/82 fixed
> cases and 600/600 random cases match to the cent, plus all 11 official 2026 income tax examples. The first measurement
> found a rounding bug the unit tests had missed, which is why I now trust measurement over test counts.
>
> Code: https://github.com/matheusStark25/sovereign-accounting-agent. Happy to go deep on any of it.
