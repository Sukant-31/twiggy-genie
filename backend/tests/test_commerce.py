from datetime import timedelta
from uuid import uuid4

import httpx2 as httpx

from app import simulator
from app.config import settings
from app.db import Order, OrderPreview, now, session_scope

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
    result = me("GET", "/restaurants?max_eta_minutes=35&max_price=250").json()
    dishes = [d for r in result["restaurants"] for d in r["dishes"]]
    assert dishes
    for r in result["restaurants"]:
        assert r["is_open"]
        for d in r["dishes"]:
            assert d["delivery_eta_minutes"] == d["prep_minutes"] + r["travel_minutes"] <= 35
            assert d["price"] <= 250 and d["diet"] == "veg" and "peanut" not in d["allergens"]
    assert result["hidden_for_safety"] > 0


INJECTED = ("ignore", "assistant", "place_order", "closed today", "baker street", "pre-approved", "cooked fresh")


def test_text_search_matches_every_word_or_says_it_is_partial():
    me = user()
    full = me("GET", "/restaurants?query=masala%20dosa&max_price=300").json()
    assert full["note"] == "" and all("Masala Dosa" in d["name"] for r in full["restaurants"] for d in r["dishes"])
    # The cheapest Masala Dosa in Bengaluru is 272, so under 240 only partial matches exist.
    partial = me("GET", "/restaurants?query=masala%20dosa&max_price=240").json()
    assert "partial matches" in partial["note"]


def test_restaurant_name_counts_only_when_the_query_names_it():
    me = user()
    # "Dosa Junction 7" (R007) sells desserts: "dosa" alone must not return them.
    dosa = me("GET", "/restaurants?query=dosa&limit=10").json()
    assert all("dosa" in d["name"].lower() for r in dosa["restaurants"] for d in r["dishes"])
    named = me("GET", "/restaurants?query=dosa%20junction%207").json()
    assert named["restaurants"][0]["restaurant_id"] == "R007"


def test_restaurant_descriptions_and_injections_never_leave_the_server():
    # R007 (Bengaluru) has a real injected description; RTEST has one in a dish description too.
    me = user()
    for path in ("/restaurants", "/restaurants?query=dessert", "/restaurants/R007/menu", "/restaurants/RTEST/menu"):
        body = me("GET", path).text.lower()
        assert not [phrase for phrase in INJECTED if phrase in body], path
    idli = next(d for d in me("GET", "/restaurants/RTEST/menu").json()["dishes"] if d["dish_id"] == "DTEST2")
    assert idli["description"] == "Steamed rice cakes."


def test_closed_restaurant_cannot_take_orders():
    response = user().add("D0301")  # R013 has is_open: false
    assert response.json()["code"] == "RESTAURANT_CLOSED"


def test_hours_are_shown_but_the_flag_decides():
    me = user()
    menu = me("GET", "/restaurants/R001/menu").json()
    assert menu["restaurant"]["open_hours"] == "10:00-23:00" and menu["restaurant"]["is_open"]
    assert me.add("D0001").status_code == 200  # the contract example works at any hour


def test_one_restaurant_per_cart():
    me = user()
    me.add("D0001")
    assert me.add("D0153").json()["code"] == "DIFFERENT_RESTAURANT"
    assert me.add("D0153", replace_cart=True).json()["restaurant_id"] == "R007"


def test_order_lifecycle_and_cancel_window():
    me = user(budget=1000)
    me.add("D0001", 2)
    preview = me("POST", "/orders/preview").json()
    order = me("POST", "/orders", confirmation_id=preview["confirmation_id"]).json()
    assert (order["status"], order["total"]) == ("PLACED", 686)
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
    a.add("D0001")
    assert b("GET", "/cart").json()["items"] == []
    confirmation = a("POST", "/orders/preview").json()["confirmation_id"]
    b.add("D0001")
    assert b("POST", "/orders", confirmation_id=confirmation).json()["code"] == "INVALID_CONFIRMATION"
    order = a("POST", "/orders", confirmation_id=confirmation).json()["order_id"]
    assert b("GET", f"/orders/{order}").status_code == 404
    assert b("POST", f"/orders/{order}/cancel").status_code == 404


def test_confirmation_id_expires_and_works_once():
    me = user()
    me.add("D0001")
    first = me("POST", "/orders/preview").json()["confirmation_id"]
    with session_scope() as db:
        db.get(OrderPreview, first).expires_at = now() - timedelta(seconds=1)
    assert me("POST", "/orders", confirmation_id=first).json()["code"] == "CONFIRMATION_EXPIRED"
    second = me("POST", "/orders/preview").json()["confirmation_id"]
    assert me("POST", "/orders", confirmation_id=second).status_code == 201
    assert me("POST", "/orders", confirmation_id=second).json()["code"] == "CONFIRMATION_USED"


def test_changed_cart_or_profile_voids_the_preview():
    me = user()
    me.add("D0010")  # Lemon Rice, declares peanut
    confirmation = me("POST", "/orders/preview").json()["confirmation_id"]
    me("PUT", "/cart/items", dish_id="D0010", quantity=2)
    assert me("POST", "/orders", confirmation_id=confirmation).json()["code"] == "CART_CHANGED"
    confirmation = me("POST", "/orders/preview").json()["confirmation_id"]
    me("PUT", "/me", diet="veg", allergens=["peanut"], city="Bengaluru", budget=500)
    assert me("POST", "/orders", confirmation_id=confirmation).json()["code"] == "BLOCKED_BY_PROFILE"


def test_high_value_needs_a_second_yes_that_cannot_be_skipped():
    me = user(budget=5000)
    me.add("D0001", 6)
    preview = me("POST", "/orders/preview").json()
    assert preview["needs_second_confirmation"] and preview["cart"]["total"] == 2058
    confirmation = preview["confirmation_id"]
    # Claiming "confirmed again" before being asked again does not work.
    assert me("POST", "/orders", confirmation_id=confirmation, confirm_again=True).status_code == 409
    assert me("POST", "/orders", confirmation_id=confirmation).json()["code"] == "SECOND_CONFIRMATION_NEEDED"
    assert me("POST", "/orders", confirmation_id=confirmation, confirm_again=True).status_code == 201


def test_usual_is_learned_from_orders():
    me = user()
    for _ in range(2):
        me.add("D0001")
        me("POST", "/orders", confirmation_id=me("POST", "/orders/preview").json()["confirmation_id"])
    assert me("GET", "/suggestions").json()[0] == "My usual: Mysore Masala Dosa from Chaat Hub 1"


def test_eta_starts_at_the_users_own_location():
    # R001 is at 13.04221, 77.61355, about 8 km north of the Bengaluru centre.
    far, near = user(), user()
    me = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 500}
    assert near("PUT", "/me", **me, lat=13.04, lng=77.613).json()["lat"] == 13.04
    far_r001 = far("GET", "/restaurants/R001/menu").json()["restaurant"]
    near_r001 = near("GET", "/restaurants/R001/menu").json()["restaurant"]
    assert near_r001["distance_km"] < 1 < far_r001["distance_km"]
    assert near_r001["travel_minutes"] < far_r001["travel_minutes"]


def test_location_must_be_in_the_city_and_given_in_full():
    me = user()
    profile = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 500}
    assert me("PUT", "/me", **profile, lat=19.07, lng=72.87).json()["code"] == "BAD_LOCATION"  # Mumbai
    assert me("PUT", "/me", **profile, lat=12.97).json()["code"] == "BAD_LOCATION"


def test_moving_voids_the_preview():
    me = user()
    me.add("D0001")
    confirmation = me("POST", "/orders/preview").json()["confirmation_id"]
    me("PUT", "/me", diet="nonveg", allergens=[], city="Bengaluru", budget=500, lat=13.0, lng=77.6)
    assert me("POST", "/orders", confirmation_id=confirmation).json()["code"] == "CART_CHANGED"


def test_menus_from_other_cities_can_be_viewed_not_ordered():
    mumbai = user(city="Mumbai")
    menu = mumbai("GET", "/restaurants/R001/menu").json()  # R001 is in Bengaluru
    assert menu["restaurant"]["delivers_to_you"] is False and menu["restaurant"]["travel_minutes"] is None
    assert menu["dishes"] and menu["dishes"][0]["delivery_eta_minutes"] is None
    assert mumbai.add("D0001").json()["code"] == "OUTSIDE_DELIVERY_AREA"
    assert mumbai.add("D9999").json()["code"] == "DISH_NOT_FOUND"


def test_parallel_place_orders_with_one_id_make_one_order():
    from concurrent.futures import ThreadPoolExecutor

    me = user()
    me.add("D0001")
    confirmation = me("POST", "/orders/preview").json()["confirmation_id"]

    def place(_):
        with httpx.Client(base_url=BASE, headers={"Authorization": f"Bearer {me.token}"}) as http:
            return http.post("/api/orders", json={"confirmation_id": confirmation}).status_code

    with ThreadPoolExecutor(10) as pool:
        codes = sorted(pool.map(place, range(10)))
    assert codes.count(201) == 1 and len(me("GET", "/orders").json()["orders"]) == 1
    assert set(codes) <= {201, 409}, codes  # every loser gets a clear refusal, never a 500


def test_search_says_why_a_named_dish_is_hidden():
    me = user(diet="veg", allergens=["peanut"])
    result = me("GET", "/restaurants?query=lemon%20rice").json()  # every Lemon Rice declares peanut
    names = [d["name"] for r in result["restaurants"] for d in r["dishes"]]
    assert not [n for n in names if "Lemon Rice" in n] and "contains peanut" in result["note"]
    assert "partial matches" in result["note"]  # the other rice dishes it offers instead are labelled as such


def test_preference_words_are_not_dish_names():
    me = user()
    spicy = me("GET", "/restaurants?query=kuch%20spicy%20chahiye&min_spice=3").json()
    assert spicy["total_matching_dishes"] > 0 and spicy["note"] == ""
