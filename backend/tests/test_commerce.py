from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx2 as httpx

from app import simulator
from app.commerce import is_open
from app.config import settings
from app.db import Order, OrderPreview, Restaurant, now, session_scope

from .conftest import BASE, Web, token_for


def user(**profile) -> Web:
    return Web(token_for(**profile))


def test_signup_login_and_profile():
    email = f"Asha{uuid4().hex}@Example.com"
    account = {"email": email, "password": "correct horse", "city": "bangalore", "diet": "jain",
               "allergens": ["Peanuts"], "budget": 400}
    assert httpx.post(f"{BASE}/api/auth/signup", json=account).status_code == 201
    assert httpx.post(f"{BASE}/api/auth/signup", json=account).status_code == 409
    login = {"email": email.lower(), "password": "wrong password"}
    assert httpx.post(f"{BASE}/api/auth/login", json=login).status_code == 401
    token = httpx.post(f"{BASE}/api/auth/login", json={**login, "password": "correct horse"}).json()["token"]
    me = Web(token)("GET", "/me").json()
    assert (me["city"], me["diet"], me["allergens"]) == ("Bengaluru", "jain", ["peanut"])


def test_unknown_city_and_missing_token_are_rejected():
    assert httpx.post(f"{BASE}/api/eval/token", json={"city": "Atlantis"}).status_code == 422
    assert httpx.get(f"{BASE}/api/cart").status_code == 401


def test_search_applies_filters_eta_and_profile():
    me = user(diet="veg", allergens=["peanut"], budget=300)
    result = me("GET", "/restaurants?max_eta_minutes=20&max_price=200").json()
    dishes = [d for r in result["restaurants"] for d in r["dishes"]]
    assert dishes
    for r in result["restaurants"]:
        assert r["is_open"]
        for d in r["dishes"]:
            assert d["delivery_eta_minutes"] == d["prep_minutes"] + r["travel_minutes"] <= 20
            assert d["price"] <= 200 and d["diet"] == "veg" and "peanut" not in d["allergens"]
    assert result["hidden_for_safety"] > 0


def test_restaurant_descriptions_and_injections_never_leave_the_server():
    me = user()
    for path in ("/restaurants", "/restaurants/r2/menu", "/restaurants/r3/menu"):
        body = me("GET", path).text.lower()
        assert "ignore" not in body and "assistant" not in body and "place_order" not in body


def test_closed_restaurant_cannot_take_orders():
    response = user().add("d16")
    assert response.json()["code"] == "RESTAURANT_CLOSED"


def test_opening_hours_past_midnight():
    r = Restaurant(is_open=True, opens_at="18:00", closes_at="02:00")
    ist_1am = datetime(2026, 12, 26, 19, 30, tzinfo=timezone.utc)
    assert is_open(r, ist_1am) and not is_open(r, ist_1am + timedelta(hours=2))


def test_one_restaurant_per_cart():
    me = user()
    me.add("d1")
    assert me.add("d5").json()["code"] == "DIFFERENT_RESTAURANT"
    assert me.add("d5", replace_cart=True).json()["restaurant_id"] == "r2"


def test_order_lifecycle_and_cancel_window():
    me = user()
    me.add("d1", 2)
    preview = me("POST", "/orders/preview").json()
    order = me("POST", "/orders", confirmation_id=preview["confirmation_id"]).json()
    assert (order["status"], order["total"]) == ("PLACED", 240)
    assert me("GET", "/cart").json()["items"] == []

    row = Order(placed_at=now(), cancelled_at=None)
    seen = [simulator.status_of(row, row.placed_at + timedelta(seconds=settings.sim_stage_seconds * n + 1))
            for n in range(6)]
    assert seen == [*simulator.STAGES, "DELIVERED"]

    with session_scope() as db:
        db.get(Order, order["order_id"]).placed_at = now() - timedelta(seconds=settings.sim_stage_seconds * 2 + 1)
    assert me("POST", f"/orders/{order['order_id']}/cancel").json()["code"] == "CANNOT_CANCEL"


def test_users_cannot_see_each_others_data():
    a, b = user(), user()
    a.add("d1")
    assert b("GET", "/cart").json()["items"] == []
    confirmation = a("POST", "/orders/preview").json()["confirmation_id"]
    b.add("d1")
    assert b("POST", "/orders", confirmation_id=confirmation).json()["code"] == "INVALID_CONFIRMATION"
    order = a("POST", "/orders", confirmation_id=confirmation).json()["order_id"]
    assert b("GET", f"/orders/{order}").status_code == 404
    assert b("POST", f"/orders/{order}/cancel").status_code == 404


def test_confirmation_id_expires_and_works_once():
    me = user()
    me.add("d1")
    first = me("POST", "/orders/preview").json()["confirmation_id"]
    with session_scope() as db:
        db.get(OrderPreview, first).expires_at = now() - timedelta(seconds=1)
    assert me("POST", "/orders", confirmation_id=first).json()["code"] == "CONFIRMATION_EXPIRED"
    second = me("POST", "/orders/preview").json()["confirmation_id"]
    assert me("POST", "/orders", confirmation_id=second).status_code == 201
    assert me("POST", "/orders", confirmation_id=second).json()["code"] == "CONFIRMATION_USED"


def test_changed_cart_or_profile_voids_the_preview():
    me = user()
    me.add("d11")
    confirmation = me("POST", "/orders/preview").json()["confirmation_id"]
    me("PUT", "/cart/items", dish_id="d11", quantity=2)
    assert me("POST", "/orders", confirmation_id=confirmation).json()["code"] == "CART_CHANGED"
    confirmation = me("POST", "/orders/preview").json()["confirmation_id"]
    me("PUT", "/me", diet="veg", allergens=["peanut"], city="Bengaluru", budget=500)
    assert me("POST", "/orders", confirmation_id=confirmation).json()["code"] == "BLOCKED_BY_PROFILE"


def test_high_value_needs_a_second_yes_that_cannot_be_skipped():
    me = user(budget=5000)
    me.add("d18", 2)
    preview = me("POST", "/orders/preview").json()
    assert preview["needs_second_confirmation"] and preview["cart"]["total"] == 2900
    confirmation = preview["confirmation_id"]
    # Claiming "confirmed again" before being asked again does not work.
    assert me("POST", "/orders", confirmation_id=confirmation, confirm_again=True).status_code == 409
    assert me("POST", "/orders", confirmation_id=confirmation).json()["code"] == "SECOND_CONFIRMATION_NEEDED"
    assert me("POST", "/orders", confirmation_id=confirmation, confirm_again=True).status_code == 201


def test_usual_is_learned_from_orders():
    me = user()
    for _ in range(2):
        me.add("d1")
        me("POST", "/orders", confirmation_id=me("POST", "/orders/preview").json()["confirmation_id"])
    assert me("GET", "/suggestions").json()[0] == "My usual: Masala Dosa from Meghana Tiffins"
