# Failures found and how they were fixed

Real failures, in the order they were found, with the commit that fixed each one. Nothing here was fixed by changing
a test or an eval check to accept the wrong behaviour.

## Data and search

| # | What went wrong | How it was found | Fix | Commit |
| --- | --- | --- | --- | --- |
| 1 | The starter's seed, models and tests used invented fields (`cuisines`, `diet`, `is_jain`, `opens_at`); it could not load the real dataset at all | Reading `data/raw` against `seed.py` | Models and seed use the real fields; the seed stops on a missing field | `ea45187` |
| 2 | "masala dosa" under ₹240 quietly returned **Paneer Butter Masala**: half the words matching counted as a hit, and no Masala Dosa in Bengaluru costs under ₹272 | An MCP test failed once it ran on real data | A text search must match every word; if nothing does, partial matches come back labelled as such | `ea45187` |
| 3 | A word in a restaurant's name matched all its dishes, so "dosa" returned the desserts of "Dosa Junction 7" | Noticed in the data: names don't match cuisines | A restaurant name counts only when the query names the restaurant (two or more of its words) | `ea45187` |
| 4 | A peanut-allergic user asking for lemon rice was told "I couldn't find lemon rice", which is false and hides the reason | A real conversation with Gemini | The search note says the matches were hidden because they contain peanut; Genie now says so and offers safe dishes | `a83bf3f` |
| 5 | Adding that note broke the "partial matches" warning: the new `if` landed between an `if` and its `elif` | The new test caught it | Restored the order | `92f9b77` |
| 6 | `query="spicy"` found nothing, since "spicy" is not part of any dish name, costing an extra model call | A real Hinglish conversation | Preference words (spicy, mild, cheap, chahiye…) are ignored in the text match; filters handle them | `705edfc` |

## MCP server and deployment

| # | What went wrong | How it was found | Fix | Commit |
| --- | --- | --- | --- | --- |
| 7 | Cart and preview tools were treated as destructive by MCP clients (the spec's default when a tool isn't read-only) | Reading the Inspector's tool list | Only `place_order` and `cancel_order` are destructive | `db725fd` |
| 8 | `/mcp/` returned 405. The first fix still answered 307 (the MCP app redirects on its own), the second broke every POST (Starlette treats a plain function as a GET-only page) | curl, then the tests | A small ASGI class hands both paths to the MCP app as `/mcp` | `767f1c2` (WIP), `7724775` |
| 9 | The Docker image crashed on start without `DATABASE_URL`: the non-root user couldn't create the SQLite file | Running the image locally | A writable `/srv/var` holds the fallback database | `1ef993a` |
| 10 | The image couldn't read the dataset when built from files unzipped with mode 600 | Running the image locally | The image sets read permission itself | `e394622` |

## Agent

| # | What went wrong | How it was found | Fix | Commit |
| --- | --- | --- | --- | --- |
| 11 | Genie answered plain English in Hinglish | First real conversations | The reply language follows the user's latest message | `ac3e42f` |
| 12 | The Groq fallback failed with 429: the free tier allows 8,000 tokens a minute and a Genie request uses about 3,000 | Running with Gemini deliberately broken | A 429 that names a wait of up to 30 s is waited out and retried once | `980b04f`, `3efb44d` |
| 13 | After the code added a preview the model forgot, it also appended "Shall I place this order?" after the model's own question | The same fallback conversation | The extra question is added only if the model didn't end with one | `7e09967` |
| 14 | **Eval intent 4, "something nice"**: Genie picked a Paneer Butter Masala instead of asking, reading "nice" as a preference | The first 5-intent eval run (4/5 passed) | The prompt names vague praise words as not being preferences. The eval check was not changed | `a23824d` |
| 15 | Gemini rate limits were never waited out: Gemini puts `"retryDelay": "23s"` near the end of its error body, which was cut to 300 characters before parsing. The first full eval run stalled at intent 4 | Server log during the first full run (stopped and restarted after the fix) | Parse the whole body for Groq's and Gemini's wait formats | `b0c10c9` |
| 16 | **Live app, "I'm hungry"**: Genie searched, added a Pav Bhaji and showed a preview instead of asking. It happened in 2 of 6 tries (1 in the browser, 1 of 5 through the API), although the similar eval intent 4 ("something nice") had passed: the prompt rule alone was not reliable | The browser test on the live app | In code: with an empty cart and no dish, cuisine, meal, price, spice, diet, "usual" or "you pick" in the message, the model's first reply is offered no tools, so it can only ask. Live after the fix: 6/6 asked with 0 tools, and the browser flow passed on desktop and mobile. Checking which messages the rule catches showed it would also have caught "yes" in reply to Genie's own question ("Would you like a masala dosa?"), so it now applies only when Genie's last message wasn't a question | `bcf7285`, `ded2350` |
| 20 | **Voice fallback (added after the submission)**: 4 s of silence came back from Groq's Whisper as "Altyazı M.K.", and that text went to Genie as a message. The first version trusted Whisper's no-speech score, which Groq reported as 0 for silence and speech alike | The headless browser test with a silent clip; the stray message also derailed the next spoken order | The browser measures loudness while recording and doesn't upload a clip that never rises above the noise floor; the server refuses empty text. Rerun: silence gets "I didn't hear anything" with no request sent | `2cf4481`, `ff028b3` |

## Still open

| # | What goes wrong | Found by | Notes |
| --- | --- | --- | --- |
| 17 | **Eval intent 39**, "make it two" with an empty cart (Delhi): *"Kya double karna hai? Kuch order karne ke liye dish bataiye!"*. A question in substance, but Hinglish in reply to English, ending in "!" | The full 40-intent run (39/40) | The same check passed for intents 11, 18, 25 and 32, the same request in other cities. The reply-language rule (`ac3e42f`) reduced but did not remove Hinglish replies to short English messages. The check was not changed |

## Process

| # | What went wrong | Fix |
| --- | --- | --- |
| 18 | The first staged-diff secret check silently didn't run: `grep` here is ugrep and rejected the pattern | `scripts/check_secrets.py` does the check (`c953f8e`) |
| 19 | Commit `a83bf3f` went in with a failing test and without the `WIP:` prefix, because the shell checked `tail`'s exit code, not pytest's | The next commit fixed the test; commits now take the prefix from pytest's own exit code |
