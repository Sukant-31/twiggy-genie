# Architecture

```mermaid
flowchart LR
  browser[Genie web app] -->|chat, SSE| agent[Genie agent]
  browser -->|REST| api[Commerce API]
  agent -->|HTTP + user's token| mcp["MCP server /mcp"]
  other[Claude, Cursor, Inspector] -->|HTTP + user's token| mcp
  agent --> llm[Gemini, then Groq, optional OpenRouter]
  mcp --> rules[commerce.py + guardrails.py]
  api --> rules
  rules --> db[(Postgres)]
```

One process serves everything. The API and the MCP tools are thin wrappers around `commerce.py`, so a rule can't exist in
one and be missing in the other. Genie has no private access: it is an ordinary MCP client.

## Data model

| Table | Notes |
| --- | --- |
| `users` | Diet, allergens, city, optional `lat`/`lng` delivery point, budget. Passwords are salted scrypt hashes |
| `restaurants`, `dishes` | Seeded once from `data/raw` with the dataset's own fields and ids (R001, D0001). `is_open` decides ordering; `open_hours` is shown only. Descriptions are stored but never returned |
| `cart_items` | Key is (user, dish). One restaurant per cart |
| `order_previews` | The confirmation id: user, cart fingerprint, expiry, used-at, asked-again-at |
| `orders`, `order_items` | Price copied at order time. `preview_id` is unique |
| `conversations` | Chat history and the preview waiting for an answer |

## Why the confirmation id lives in code

A prompt is a request; a database row is a rule. `preview_order` stores a random id tied to one user and a hash of the
cart, prices and address. `place_order` refuses an id that is unknown, someone else's, expired (10 minutes), used, or
whose cart has changed. One `UPDATE ... WHERE used_at IS NULL` claims it, so two simultaneous calls can't both order.

An id proves a preview happened, not that a person agreed. So Genie adds a second check: `TurnState.check` blocks
`place_order` unless the user's **latest message** is a plain yes to a preview from an **earlier turn**. "Yes but make it
two" is an edit. An outside assistant has to do this step itself; the tool description tells it to.

Above ₹2,000 or the user's budget, `place_order` refuses once and records that it asked. `confirm_again=true` counts only
after that refusal.

## How the agent decides to ask or act

It acts when the message holds at least one real preference and asks one question when there is nothing to choose by, or
when two readings give different orders. Most of this is a prompt, because it is a judgement about language. What
follows from it is code: a wrong guess costs one preview, never an order. If the model changes the cart and forgets the
preview, the code adds it.

One case moved into code after the live app turned "I'm hungry" into an order in 2 of 6 tries
(`agent.gives_nothing_to_choose_by`). With an empty cart, no preview waiting, and Genie's last message not a question,
a message with no dish, cuisine, meal, price, spice, diet, "usual" or "you pick" word gets a reply with **no tools
offered**, so the model can only ask. The word list errs towards asking: a missed word costs one extra question.

## Guardrails

1. **Diet and allergens:** `blocked_reason` runs on search, add, update, preview and place. It checks declared allergens
   (with synonyms) and also the dish name and description. Doubtful cases are blocked.
2. **Prompt injection:** restaurant descriptions never leave the server. Dish text loses any sentence that reads like an
   instruction. Pattern matching can miss things, so the real protection is that no tool can break rule 1 or skip the
   confirmation, whatever the model believes.
3. **Profile changes from chat** can only make the profile stricter.

## Trade-offs

| Choice | Why | Cost |
| --- | --- | --- |
| Status computed from elapsed time | No worker; survives restarts | Every order moves at the same speed |
| Stateless MCP | Any instance can answer | No server-initiated messages |
| Own agent loop, no framework | The consent rules sit where tools are called | We maintain the streaming code |
| Filtering in Python after a city query | Allergen logic exists once | Would need indexes for a large catalogue |
| Bearer token, no OAuth | Matches the test contract | Claude Desktop needs a bridge |
| In-memory rate limits | No Redis | Correct for one instance only |
