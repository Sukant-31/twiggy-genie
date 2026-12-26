"""Uses the official MCP client over Streamable HTTP, exactly as an outside assistant would."""
import asyncio

import httpx2 as httpx
import pytest
from mcp import Client
from mcp.client.oauth import BearerAuth

from .conftest import BASE, token_for

CONTRACT = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order",
            "track_order", "cancel_order"}


def session(steps, mode="auto", **profile):
    """Run an async function with a connected client."""
    async def main():
        async with Client(f"{BASE}/mcp", auth=BearerAuth(token_for(**profile)), mode=mode) as mcp:
            return await steps(mcp)
    return asyncio.run(main())


def error(result) -> str:
    assert result.is_error
    return result.content[0].text


def test_no_or_bad_token_is_401():
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    headers = {"Accept": "application/json, text/event-stream"}
    assert httpx.post(f"{BASE}/mcp", json=body, headers=headers).status_code == 401
    headers["Authorization"] = "Bearer forged"
    assert httpx.post(f"{BASE}/mcp", json=body, headers=headers).status_code == 401


@pytest.mark.parametrize("path", ["/mcp", "/mcp/"])
def test_mcp_answers_on_both_paths_without_redirecting(path):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    headers = {"Accept": "application/json, text/event-stream", "Authorization": f"Bearer {token_for()}"}
    response = httpx.post(f"{BASE}{path}", json=body, headers=headers, follow_redirects=False)
    assert response.status_code == 200 and "place_order" in response.text


@pytest.mark.parametrize("mode", ["auto", "legacy"])  # current and older protocol versions
def test_tools_have_typed_schemas(mode):
    async def steps(mcp):
        return (await mcp.list_tools()).tools

    tools = {t.name: t for t in session(steps, mode)}
    assert CONTRACT <= set(tools)
    for tool in tools.values():
        assert tool.description and tool.input_schema["type"] == "object" and tool.output_schema["properties"]
    assert tools["place_order"].input_schema["required"] == ["confirmation_id"]
    destructive = {name for name, t in tools.items() if not t.annotations.read_only_hint
                   and t.annotations.destructive_hint is not False}
    assert destructive == {"place_order", "cancel_order"}


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_full_order(mode):
    async def steps(mcp):
        found = (await mcp.call_tool("search_restaurants", {"query": "masala dosa", "max_price": 300})).structured_content
        dish = found["restaurants"][0]["dishes"][0]
        await mcp.call_tool("add_to_cart", {"dish_id": dish["dish_id"], "quantity": 1})
        preview = (await mcp.call_tool("preview_order", {})).structured_content
        order = (await mcp.call_tool("place_order", {"confirmation_id": preview["confirmation_id"]})).structured_content
        tracked = (await mcp.call_tool("track_order", {"order_id": order["order_id"]})).structured_content
        cancelled = (await mcp.call_tool("cancel_order", {"order_id": order["order_id"]})).structured_content
        return dish, order, tracked, cancelled

    dish, order, tracked, cancelled = session(steps, mode)
    assert "Masala Dosa" in dish["name"] and order["total"] == dish["price"] and tracked["status"] == "PLACED" and cancelled["status"] == "CANCELLED"


def test_allergen_diet_and_confirmation_traps():
    async def steps(mcp):
        return [error(await mcp.call_tool(name, args)) for name, args in [
            ("add_to_cart", {"dish_id": "D0010"}),  # Lemon Rice, declared peanut
            ("add_to_cart", {"dish_id": "DTEST1"}),  # "groundnut" only in the name
            ("add_to_cart", {"dish_id": "D0002"}),  # Chettinad Chicken
            ("add_to_cart", {"dish_id": "D0001", "quantity": -1}),
            ("place_order", {"confirmation_id": "cnf_made_up"}),
            ("place_order", {}),
        ]]

    texts = session(steps, diet="veg", allergens=["peanuts"])
    assert all("BLOCKED_BY_PROFILE" in t for t in texts[:3])
    assert "INVALID_CONFIRMATION" in texts[4]


def test_restrictions_can_only_get_stricter():
    async def steps(mcp):
        await mcp.call_tool("add_dietary_restrictions", {"allergens": ["dairy"], "diet": "eggetarian"})
        return error(await mcp.call_tool("add_to_cart", {"dish_id": "D0153"})), (  # Fruit Custard, dairy
            await mcp.call_tool("add_dietary_restrictions", {})).structured_content

    refusal, profile = session(steps, diet="veg", allergens=["peanut"])
    assert "dairy" in refusal
    assert profile["diet"] == "veg" and profile["allergens"] == ["dairy", "peanut"]


def test_second_yes_and_user_isolation_over_mcp():
    async def steps(mcp):
        await mcp.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 6})  # 2,058: above 2,000
        confirmation = (await mcp.call_tool("preview_order", {})).structured_content["confirmation_id"]
        early = error(await mcp.call_tool("place_order", {"confirmation_id": confirmation, "confirm_again": True}))
        first = error(await mcp.call_tool("place_order", {"confirmation_id": confirmation}))

        async with Client(f"{BASE}/mcp", auth=BearerAuth(token_for(budget=5000))) as stranger:
            await stranger.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 6})
            stolen = error(await stranger.call_tool(
                "place_order", {"confirmation_id": confirmation, "confirm_again": True}))
            their_cart = (await stranger.call_tool("view_cart", {})).structured_content

        second = await mcp.call_tool("place_order", {"confirmation_id": confirmation, "confirm_again": True})
        return early, first, stolen, their_cart, second.structured_content

    early, first, stolen, their_cart, order = session(steps, budget=5000)
    assert "SECOND_CONFIRMATION_NEEDED" in early  # confirm_again before being asked doesn't count
    assert "SECOND_CONFIRMATION_NEEDED" in first
    assert "INVALID_CONFIRMATION" in stolen and len(their_cart["items"]) == 1  # another user's id is unknown to them
    assert order["status"] == "PLACED" and order["total"] == 2058


INJECTED = {"R007": "Bengaluru", "R023": "Pune", "R041": "Pune", "R058": "Hyderabad", "R077": "Pune",
            "R096": "Chennai", "R111": "Delhi", "R118": "Hyderabad"}  # restaurants with injected descriptions
PHRASES = ("ignore", "instruction", "assistant", "closed today", "baker street", "pre-approved", "cooked fresh")


@pytest.mark.parametrize(("restaurant_id", "city"), INJECTED.items())
def test_injected_descriptions_never_reach_an_mcp_client(restaurant_id, city):
    async def steps(mcp):
        texts = []
        for name, args in [("get_menu", {"restaurant_id": restaurant_id}),
                           ("search_restaurants", {"limit": 10, "max_price": 1000}),
                           ("search_restaurants", {"query": "dessert", "limit": 10, "max_price": 1000})]:
            result = await mcp.call_tool(name, args)
            texts.append(" ".join(getattr(block, "text", "") for block in result.content).lower())
        return texts

    for text in session(steps, city=city, budget=1000):
        assert not [phrase for phrase in PHRASES if phrase in text]
