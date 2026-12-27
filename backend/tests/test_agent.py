"""The agent loop with a scripted model. These prove what code guarantees even when the model misbehaves."""
import json

import httpx2 as httpx
import pytest

from app import llm

from .conftest import BASE, Web, token_for


def call(name, **args):
    return llm.Reply(tool_calls=[{"id": f"c_{name}", "type": "function",
                                  "function": {"name": name, "arguments": json.dumps(args)}}])


class Chat:
    def __init__(self, monkeypatch, **profile):
        self.web = Web(token_for(**profile))
        self.id = self.web("POST", "/conversations").json()["conversation_id"]
        self.script: list = []
        self.prompts: list = []
        self.offered: list = []  # the tools the model was offered, per call

        async def fake_model(messages, tools):
            self.prompts.append(messages)
            self.offered.append(tools)
            step = self.script.pop(0)
            reply = step(messages) if callable(step) else step
            if isinstance(reply, str):
                yield reply
                reply = llm.Reply(text=reply)
            yield reply

        monkeypatch.setattr(llm, "stream_chat", fake_model)

    def say(self, message, *script) -> list[dict]:
        self.script = list(script)
        response = httpx.post(f"{BASE}/api/chat", json={"conversation_id": self.id, "message": message},
                              headers={"Authorization": f"Bearer {self.web.token}"}, timeout=20)
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert events[-1]["type"] == "done" and not [e for e in events if e["type"] == "error"], events
        assert not self.script, "the model was called fewer times than expected"
        return events

    def orders(self):
        return self.web("GET", "/orders").json()["orders"]


def of(events, kind):
    return [e for e in events if e["type"] == kind]


def place_pending(messages):
    """What a good model does after a yes: use the id from the situation note."""
    note = messages[0]["content"]
    return call("place_order", confirmation_id=note.split("confirmation_id ")[-1].split(" ")[0])


@pytest.fixture
def chat(monkeypatch):
    return lambda **profile: Chat(monkeypatch, **profile)


def test_order_needs_a_yes_in_a_later_message(chat):
    c = chat()

    def place_right_away(messages):
        return call("place_order", confirmation_id=json.loads(messages[-1]["content"])["confirmation_id"])

    events = c.say("masala dosa, order it", call("add_to_cart", dish_id="D0001"), call("preview_order"),
                   place_right_away, "Shall I place it?")
    assert "NOT_CONFIRMED" in of(events, "tool_result")[-1]["result"] and c.orders() == []
    events = c.say("yes", place_pending, "Done!")
    assert of(events, "order")[0]["order"]["status"] == "PLACED" and len(c.orders()) == 1


def test_yes_with_a_change_is_not_consent(chat):
    c = chat()
    c.say("dosa", call("add_to_cart", dish_id="D0001"), call("preview_order"), "Place it?")
    events = c.say("yes but make it two", call("update_cart_item", dish_id="D0001", quantity=2), call("preview_order"), "Now?")
    assert of(events, "preview")[0]["preview"]["cart"]["items"][0]["quantity"] == 2 and c.orders() == []


def test_forgotten_preview_is_added_by_code(chat):
    events = chat().say("dosa", call("add_to_cart", dish_id="D0001"), "Added!")
    assert of(events, "preview") and of(events, "text")[-1]["text"].endswith("Shall I place this order?")


def test_second_yes_above_the_limit(chat):
    c = chat(budget=5000)
    c.say("six mysore masala dosas", call("add_to_cart", dish_id="D0001", quantity=6), call("preview_order"), "Place it?")
    c.say("yes", place_pending, "That is over ₹2,000. Sure?")
    assert c.orders() == []
    c.say("yes", place_pending, "Placed")
    assert len(c.orders()) == 1


def test_model_cannot_claim_the_second_yes(chat):
    c = chat(budget=5000)
    c.say("six mysore masala dosas", call("add_to_cart", dish_id="D0001", quantity=6), call("preview_order"), "Place it?")

    def twice(messages):
        reply = place_pending(messages)
        reply.tool_calls.append({**reply.tool_calls[0], "id": "again"})
        return reply

    c.say("yes", twice, "Sure?")
    assert c.orders() == []


def test_blocked_dish_never_reaches_the_cart(chat):
    c = chat(diet="veg", allergens=["peanut"])
    events = c.say("lemon rice", call("add_to_cart", dish_id="D0010"), "Lemon rice has peanuts, how about idli?")
    assert not of(events, "cart") and "peanut" in of(events, "tool_result")[0]["result"]


def test_conversations_are_private(chat):
    c = chat()
    other = httpx.post(f"{BASE}/api/chat", json={"conversation_id": c.id, "message": "hi"},
                       headers={"Authorization": f"Bearer {token_for()}"})
    assert "does not exist" in other.text


def test_streamed_tool_call_fragments_are_joined():
    calls: list[dict] = []
    llm._merge_tool_call(calls, {"index": 0, "id": "a", "function": {"name": "get_menu", "arguments": '{"restau'}})
    llm._merge_tool_call(calls, {"index": 0, "function": {"arguments": 'rant_id": "R001"}'}})
    assert calls[0]["id"] == "a" and json.loads(calls[0]["function"]["arguments"]) == {"restaurant_id": "R001"}


def test_model_outage_is_reported_and_keeps_the_cart(chat, monkeypatch):
    c = chat()
    c.web.add("D0001")

    async def down(messages, tools):
        raise llm.LLMUnavailable("busy")
        yield

    monkeypatch.setattr(llm, "stream_chat", down)
    response = httpx.post(f"{BASE}/api/chat", json={"conversation_id": c.id, "message": "hi"},
                          headers={"Authorization": f"Bearer {c.web.token}"})
    assert "LLM_UNAVAILABLE" in response.text and len(c.web("GET", "/cart").json()["items"]) == 1


def test_a_short_rate_limit_is_waited_out(monkeypatch):
    import asyncio

    attempts = []

    async def fake_stream(provider, messages, tools):
        attempts.append(provider.name)
        if len(attempts) == 1:
            raise llm.RateLimited("429", wait_seconds=0.01)
        yield llm.Reply(text="hi")

    monkeypatch.setattr(llm, "providers", lambda: [llm.Provider("groq", "", "k", "m", 0, 0)])
    monkeypatch.setattr(llm, "_stream_one", fake_stream)

    async def run():
        return [piece async for piece in llm.stream_chat([], [])]

    assert asyncio.run(run())[-1].text == "hi" and attempts == ["groq", "groq"]


def test_no_second_question_when_the_model_already_asked(chat):
    events = chat().say("dosa", call("add_to_cart", dish_id="D0001"), "Added a dosa. Want a drink with it?")
    texts = "".join(e["text"] for e in of(events, "text"))
    assert of(events, "preview") and "Shall I place" not in texts


def test_rate_limit_waits_are_read_from_both_providers():
    class Response:
        headers: dict = {}

    gemini = '[{"error": {"code": 429, "details": [{"@type": "x.RetryInfo", "retryDelay": "23s"}]}}]'
    groq = '{"error": {"message": "Rate limit reached ... Please try again in 9.32s. Need more tokens?"}}'
    assert llm._wait_from(Response(), gemini) == 23 and llm._wait_from(Response(), groq) == 9.32


@pytest.mark.parametrize("message", ["I'm hungry", "something nice", "kuch accha khilao", "hi", "order food"])
def test_nothing_to_choose_by_gets_a_question_not_tools(chat, message):
    c = chat()
    events = c.say(message, lambda messages: "What do you feel like?")
    assert c.offered == [[]] and not of(events, "tool") and c.web("GET", "/cart").json()["items"] == []


@pytest.mark.parametrize("message", ["something spicy under 300", "make it two", "my usual", "surprise me",
                                     "masala dosa", "You pick, anything that fits.", "kuch teekha chahiye"])
def test_a_real_preference_keeps_the_tools(message):
    from app.agent import gives_nothing_to_choose_by
    assert not gives_nothing_to_choose_by(message)


def test_a_short_answer_to_genies_question_keeps_the_tools(chat):
    c = chat()
    c.say("I'm hungry", lambda messages: "Would you like a masala dosa?")
    c.say("yes", call("search_restaurants", query="masala dosa"), "Here are some.")
    assert c.offered[-2] != []  # the reply to Genie's question was offered the tools
