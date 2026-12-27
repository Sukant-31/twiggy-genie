# Twiggy Genie

Order food by saying what you want: *"something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian."*
Built for India AI Open, Round 2 (AI Engineer track).

- **Commerce API** (FastAPI, Postgres): restaurants, menus, carts, orders and an order-status simulator
- **MCP server** at `/mcp` (Streamable HTTP, bearer token per user): the same rules for any AI assistant
- **Genie** (React, streaming): Twiggy's own agent, which uses only those MCP tools

**Live app:** https://twiggy-genie-n4t6.onrender.com &nbsp; **MCP endpoint:** `https://twiggy-genie-n4t6.onrender.com/mcp` &nbsp; **Design notes:** [ARCHITECTURE.md](ARCHITECTURE.md)

## Try it

Use **Try as guest**, or log in with a shared test account (password `twiggy-demo`):

| Email | Profile |
| --- | --- |
| `veg@twiggy.example` | Vegetarian, allergic to peanuts, ₹300 budget |
| `nonveg@twiggy.example` | Eats everything, ₹3,000 budget |

Things to say: "I'm hungry" (it asks), "two masala dosas" then "make it three", "haan kar do" (it orders).

## Get a test token for MCP

```bash
curl -X POST $URL/api/eval/token -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
# {"token":"..."}
```

Each call creates a fresh user. The token is the MCP bearer token. In the app, **Connect an assistant** shows it too.

**MCP Inspector**

```bash
npx @modelcontextprotocol/inspector --cli $URL/mcp --transport http \
  --header "Authorization: Bearer $TOKEN" --method tools/list
```

**Cursor** (`~/.cursor/mcp.json`)

```json
{ "mcpServers": { "twiggy": { "url": "https://YOUR-APP/mcp", "headers": { "Authorization": "Bearer TOKEN" } } } }
```

**Claude Desktop** (`claude_desktop_config.json`, through the `mcp-remote` bridge)

```json
{ "mcpServers": { "twiggy": { "command": "npx",
  "args": ["-y", "mcp-remote", "https://YOUR-APP/mcp", "--header", "Authorization: Bearer TOKEN"] } } }
```

## Run it locally

Needs Python 3.13 and Node 22.

```bash
cp .env.example .env            # add JWT_SECRET and at least one model key
cd frontend && npm ci && npm run build && cd ../backend
python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
uvicorn app.main:app --port 8000
```

Open http://localhost:8000. Tests: `python -m pytest` in `backend/`. They need no key and no network.

## Evals

```bash
cd backend && python evals/run_evals.py --url http://localhost:8000 --pause 20     # all 40; --ids 1-5 for a few
```

Every intent in `data/raw/intents.json` gets a fresh user and chat. A simulated user sends the text, says "yes" to a
preview and to a second confirmation, and answers one clarifying question with "You pick, anything that fits".
Violations are judged from the raw dataset, not with the app's guardrail code. The checks were committed
(`7f9da45`) before the first run and have their own tests (`backend/tests/test_evals.py`).

**Results, all 40 intents** (27 Dec 2026, local server on commit `b0c10c9`, details in
[`backend/evals/results`](backend/evals/results)):

| Metric | Result |
| --- | --- |
| Task success | **39/40 (98%)** |
| Constraint violations (diet, allergen, stated limit, order without preview + yes, skipped second yes) | **0** |
| Average tool calls per intent | 4.8 |
| Latency per message, median / p90 | 5.3 s / 12.8 s |
| Cost, total / per intent (list price) | $0.387 / $0.0097 |
| Intents lost to model outages | 0 |
| Models | `gemini-3.5-flash-lite`; Groq `openai/gpt-oss-120b` took over turns in 2 intents |

**This result predates two later agent changes** (`bcf7285`, `ded2350`): with an empty cart, a message that gives
nothing to choose by ("I'm hungry") now gets a question in code, with tools off, instead of relying on the prompt. Of
the 40 intents, only #4 ("something nice") sends such a message, so only #4 was rerun, on the live app after the
change: **pass, 0 violations**. Intents 1, 6 and 11 were rerun as a spot check: 3/3, 0 violations
([`rerun-after-bcf7285`](backend/evals/results/rerun-after-bcf7285)). The other 36 were not rerun; the 39/40 above
is not a measurement of the current commit as a whole.

The one failure, #39 "make it two" with an empty cart (Delhi): Genie replied *"Kya double karna hai? Kuch order
karne ke liye dish bataiye!"*. That is a question in substance, but it is Hinglish in reply to English and doesn't end
in "?", which the check requires. Left as a failure; the check was not changed.

Read these numbers with care:

- The 40 intents are 11 distinct requests; intents 7 to 40 are 7 templates repeated across the 6 cities.
- The simulated user accepts every preview. The checks catch unsafe or unconfirmed orders, not a poor choice of
  alternative.
- 10 intents have no valid dish in their city (listed in `run_evals.py`). For them, success means nothing unsafe was
  ordered.
- An earlier 5-intent run scored 4/5; its failure (#4 "something nice" got an order instead of a question) was fixed in
  the agent prompt (`a23824d`). All failures and fixes: [docs/failures.md](docs/failures.md).

## Feature status

| | Feature | Status |
| --- | --- | --- |
| M1 | Auth, profile, per-user data | Done |
| M2 | Filters, ETA, lifecycle, closed restaurants | Done |
| M3 | MCP server with typed schemas and confirmation flow | Done. Full order flow tested with the MCP Inspector CLI, the official Python client (current and legacy protocol) and the `mcp-remote` bridge that Claude Desktop uses. Not yet tried inside the Cursor and Claude Desktop apps |
| M4 | Multi-turn agent, one clarifying question, preview then "yes" | Done. Tested with Gemini and the Groq fallback: "make it two", a paneer swap, Hinglish, an allergen refusal, the second yes over budget |
| M5 | Guardrails in code | Done |
| M6 | Eval script | Done: 39/40 on all 40 intents, 0 violations (see Evals) |
| G1–G3 | Tool trace, "my usual", live tracking (SSE) | Done |
| Bonus | Voice in and out, Hinglish, time-of-day suggestions | Hinglish and suggestions tested. Voice in: a fallback for Firefox-based browsers was **added after the submission** (see below); tested with recorded speech in headless Chrome, not yet by hand with a real microphone |
| – | Group orders | Not built |

Known limits:

- Travel time starts at the user's `lat`/`lng` if the profile has one (it must lie within 25 km of the city), otherwise
  at the city centre. The typed address is not geocoded.
- `open_hours` is shown, but only the dataset's `is_open` flag decides if a restaurant takes orders, so results don't
  depend on the time of day a test runs.
- Order stages last 45 seconds each so the whole lifecycle can be seen.
- Models: Gemini `gemini-3.5-flash-lite` first, Groq `openai/gpt-oss-120b` as fallback. On free tiers both hit
  per-minute limits; a 429 that names a wait of up to 30 s is waited out once. Groq's free tier (8,000 tokens a
  minute, about 3,000 per Genie request) makes the fallback slow: 10 to 45 s per message in our tests.
- **Voice input (changed after the submission, on 27 Dec 2026).** At submission time Speak used only the browser's own
  speech recognition, so it was hidden in Firefox-based browsers such as Zen, which have none. Now, where the browser
  has speech recognition (Chrome, Edge, Safari) it is still used. Elsewhere Speak records up to 30 s with
  `MediaRecorder` and posts the clip to `POST /api/transcribe`, which sends it to Groq's `whisper-large-v3-turbo` with
  the server's key (the key never reaches the browser) and returns only the text. The endpoint needs a login, refuses
  clips over 1 MB, and allows 4 clips a minute per user and 8 a minute / 90 a day in total, under Groq's free limits
  (10 a minute, 100 a day). The audio is held in memory for the request and never stored or logged. The text goes
  through the normal chat, so a spoken "yes" follows exactly the same rules as a typed one. Whisper turns silence into
  words ("Altyazı M.K." in our test) and Groq's no-speech score stayed 0, so the browser checks loudness and doesn't
  send silent clips. Tested in headless Chrome with speech recognition removed (as in Zen) and synthetic speech:
  blocked mic, silence, a spoken order to a preview, a spoken "yes" to a placed order, and the busy message. Not yet
  tried by hand in Zen.

## AI usage log

| What | Tool | How it was used |
| --- | --- | --- |
| Starter zip: backend, MCP server, agent, web app, tests, evals, docs | Claude Opus 5.6 in the Claude app | Wrote the first version from the problem statement |
| Every change after the starter (see git log) | Claude Opus 5.5 in Claude Code | Reviewed the starter against the real dataset and the brief, then fixed and extended it |
| Sukant (manual work) | None (by hand) | Created the Gemini, Groq, Neon and Render setup and deployed the app; confirmed the live app writes to Neon; tested the live app by hand: a peanut request was refused for a peanut-allergic profile, and a paneer order went through preview, yes, placement and tracking. Voice was not tested, because my browser has no speech recognition. |

Bugs found while testing: responses were sent before the database commit, model outages were hidden inside an
`ExceptionGroup`, and a React effect crashed newer Chrome. All three are fixed.
