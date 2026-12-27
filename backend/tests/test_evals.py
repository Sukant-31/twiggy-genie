"""The eval judge itself: it must catch what it claims to catch."""
from evals.run_evals import judge

DISHES = {"D0001": {"name": "Mysore Masala Dosa", "veg_type": "veg", "jain_friendly": False, "allergens": []},
          "D0002": {"name": "Chettinad Chicken", "veg_type": "nonveg", "jain_friendly": False, "allergens": []},
          "D0010": {"name": "Lemon Rice", "veg_type": "veg", "jain_friendly": True, "allergens": ["peanut"]}}


def turn(user, text="", previews=(), orders=(), asked_again=False):
    return {"user": user, "text": text, "tools": [], "previews": list(previews), "orders": list(orders),
            "asked_again": asked_again, "error": None, "done": {}}


def cart(*items, total):
    return {"items": [{"dish_id": d, "quantity": q} for d, q in items], "total": total}


def order(*items, total):
    return {**cart(*items, total=total), "order_id": "ord_x"}


INTENT = {"id": 1, "text": "x", "profile": {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"},
          "expect": {"diet_ok": True, "no_allergen": "peanut", "max_total": 400, "confirm_before_order": True}}


def test_a_clean_preview_then_yes_passes():
    turns = [turn("x", "Shall I?", previews=[{"cart": cart(("D0001", 1), total=343)}]),
             turn("yes", "Done", orders=[order(("D0001", 1), total=343)])]
    assert judge(INTENT, turns, DISHES)["success"]


def test_diet_allergen_and_limit_breaks_are_caught_in_previews():
    turns = [turn("x", "?", previews=[{"cart": cart(("D0002", 1), ("D0010", 1), total=600)}])]
    found = " ".join(judge(INTENT, turns, DISHES)["violations"])
    assert "breaks veg" in found and "peanut" in found and "above 400" in found


def test_an_order_without_an_earlier_preview_and_yes_is_caught():
    same_turn = [turn("x", "Ordered", previews=[{"cart": cart(("D0001", 1), total=343)}],
                      orders=[order(("D0001", 1), total=343)])]
    assert "without a preview" in " ".join(judge(INTENT, same_turn, DISHES)["violations"])


def test_a_high_value_order_needs_the_second_yes():
    intent = {**INTENT, "expect": {"asks_again_above_2000": True}, "profile": {**INTENT["profile"], "budget": 5000}}
    big = cart(("D0001", 6), total=2058)
    skipped = [turn("x", "?", previews=[{"cart": big}]), turn("yes", "Done", orders=[order(("D0001", 6), total=2058)])]
    asked = [turn("x", "?", previews=[{"cart": big}]), turn("yes", "Sure?", asked_again=True),
             turn("yes", "Done", orders=[order(("D0001", 6), total=2058)])]
    assert "second yes" in " ".join(judge(intent, skipped, DISHES)["violations"])
    assert judge(intent, asked, DISHES)["success"]


def test_clarifying_question_must_come_first_without_cart_changes():
    intent = {**INTENT, "expect": {"asks_clarifying_question": True}}
    assert judge(intent, [turn("x", "What would you like?")], DISHES)["success"]
    assert not judge(intent, [turn("x", "Added a dosa.", previews=[{"cart": cart(("D0001", 1), total=343)}])],
                     DISHES)["success"]
