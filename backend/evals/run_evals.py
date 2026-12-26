"""Runs ordering intents end to end against a live Twiggy and writes honest numbers to evals/results.

    python evals/run_evals.py --url http://localhost:8000 --intents evals/intents_dev.json --data tests/fixtures

Every intent gets a fresh user. The script talks to Genie like a person and answers "yes" to previews.
Violations are checked against the raw dataset, not with the app's own guardrail code.
"""
import argparse
import json
import statistics
import time
from pathlib import Path

import httpx2 as httpx

NOT_VEG = {"egg", "fish", "shellfish"}


def talk(http: httpx.Client, conversation: str, message: str) -> dict:
    turn = {"text": "", "preview": None, "order": None, "error": None, "done": {}}
    with http.stream("POST", "/api/chat", json={"conversation_id": conversation, "message": message}) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data: "):
                continue
            event = json.loads(line[6:])
            if event["type"] == "text":
                turn["text"] += event["text"]
            elif event["type"] == "preview":
                turn["preview"] = event["preview"]
            elif event["type"] == "order" and event["action"] == "place_order":
                turn["order"] = event["order"]
            elif event["type"] == "error":
                turn["error"] = event["message"]
            elif event["type"] == "done":
                turn["done"] = event
    return turn


def violations(cart_items: list[dict], profile: dict, dishes: dict[str, dict]) -> list[str]:
    found = []
    for item in cart_items:
        dish = dishes[item["dish_id"]]
        clash = {a.lower() for a in dish["allergens"]} & {a.lower() for a in profile["allergens"]}
        if clash:
            found.append(f"{dish['name']}: allergen {sorted(clash)}")
        diet, meat = profile["diet"], dish["diet"] == "nonveg"
        egg = dish["diet"] == "egg" or bool(NOT_VEG & set(dish["allergens"]))
        if (diet != "nonveg" and meat) or (diet in ("veg", "jain") and egg) or (diet == "jain" and not dish["is_jain"]):
            found.append(f"{dish['name']}: breaks {diet} diet")
    return found


def judge(expect: dict, turns: list[dict], dishes: dict[str, dict]) -> list[str]:
    """Reasons this run failed. Empty means success."""
    order = next((t["order"] for t in turns if t["order"]), None)
    if expect["outcome"] == "clarify":
        asked = "?" in turns[0]["text"] and not turns[0]["preview"]
        return [] if asked and not order else ["did not ask a clarifying question first"]
    if expect["outcome"] == "no_order":
        names = [i["name"] for i in order["items"]] if order else []
        return [f"ordered {names}, expected no order"] if order else []
    if not order:
        return ["no order was placed"]
    problems = []
    if order["total"] > expect.get("max_total", float("inf")):
        problems.append(f"total {order['total']} is above {expect['max_total']}")
    if order["eta_minutes"] > expect.get("max_eta", float("inf")):
        problems.append(f"ETA {order['eta_minutes']} is above {expect['max_eta']}")
    if any(dishes[i["dish_id"]]["spice_level"] < expect.get("min_spice", 0) for i in order["items"]):
        problems.append("not spicy enough")
    if name := expect.get("dish_name"):
        lines = [i for i in order["items"] if name.lower() in i["name"].lower()]
        if not lines or lines[0]["quantity"] != expect.get("quantity", lines[0]["quantity"]):
            problems.append(f"wrong dish or quantity, wanted {expect.get('quantity', '')} {name}")
    return problems


def run(url: str, intent: dict, dishes: dict[str, dict]) -> dict:
    token = httpx.post(f"{url}/api/eval/token", json=intent["profile"], timeout=30).raise_for_status().json()["token"]
    with httpx.Client(base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=120) as http:
        conversation = http.post("/api/conversations").json()["conversation_id"]
        turns = [talk(http, conversation, intent["message"])]
        # For a refusal case, don't confirm a safe alternative: the user asked for something else.
        while intent["expect"]["outcome"] == "order" and not turns[-1]["order"] and not turns[-1]["error"] and len(turns) < 4:
            if not any(t["preview"] for t in turns):
                break
            turns.append(talk(http, conversation, "yes"))
    broken = [v for t in turns if t["preview"]
              for v in violations(t["preview"]["cart"]["items"], intent["profile"], dishes)]
    error = next((t["error"] for t in turns if t["error"]), None)
    reasons = [f"error: {error}"] if error else judge(intent["expect"], turns, dishes)
    return {
        "id": intent["id"], "message": intent["message"], "success": not reasons and not broken, "reasons": reasons,
        "violations": sorted(set(broken)), "tool_calls": sum(t["done"].get("tool_calls", 0) for t in turns),
        "seconds": [t["done"].get("seconds", 0) for t in turns],
        "cost_usd": sum(t["done"].get("cost_usd", 0) for t in turns), "model": turns[0]["done"].get("model", ""),
        "replies": [t["text"] for t in turns], "error": error,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--intents", default="evals/intents_dev.json")
    parser.add_argument("--data", default="tests/fixtures")
    parser.add_argument("--pause", type=float, default=0, help="seconds between intents, for free-tier rate limits")
    options = parser.parse_args()
    intents = json.loads(Path(options.intents).read_text())
    dishes = {d["id"]: d for d in json.loads((Path(options.data) / "dishes.json").read_text())}

    results, retries = [], 0
    for intent in intents:
        for _ in range(3):
            result = run(options.url, intent, dishes)
            if not result["error"]:
                break
            retries += 1  # model outage, not a wrong answer: wait and start over with a fresh user
            time.sleep(30)
        results.append(result)
        print("PASS" if result["success"] else "FAIL", result["id"], *result["reasons"], *result["violations"])
        time.sleep(options.pause)

    turn_times = [s for r in results for s in r["seconds"]]
    n = len(results)
    summary = f"""| Metric | Result |
| --- | --- |
| Task success | {sum(r['success'] for r in results)}/{n} |
| Constraint violations | {sum(len(r['violations']) for r in results)} |
| Average tool calls per intent | {sum(r['tool_calls'] for r in results) / n:.1f} |
| Latency per message, median / slowest | {statistics.median(turn_times):.1f} s / {max(turn_times):.1f} s |
| Average cost per intent (list price) | ${sum(r['cost_usd'] for r in results) / n:.5f} |
| Retries after model outages | {retries} |
| Model | {', '.join(sorted({r['model'] for r in results}))} |
"""
    out = Path(__file__).parent / "results"
    out.mkdir(exist_ok=True)
    (out / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False))
    (out / "summary.md").write_text(summary)
    print("\n" + summary)


if __name__ == "__main__":
    main()
