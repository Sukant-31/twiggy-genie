"""Typed inputs and outputs shared by the web API and the MCP tools."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
OrderStatus = Literal["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"]


class Profile(BaseModel):
    name: str
    email: str | None
    address: str
    city: str
    lat: float | None = Field(None, description="Delivery location; empty means the city centre")
    lng: float | None = None
    diet: Diet
    allergens: list[str]
    budget: int


class DishOut(BaseModel):
    dish_id: str
    name: str
    description: str
    price: int = Field(description="Price in rupees")
    diet: Literal["veg", "egg", "nonveg"] = Field(description="The dataset's veg_type")
    jain_friendly: bool
    spice_level: int = Field(description="0 (not spicy) to 5")
    allergens: list[str]
    rating: float
    prep_minutes: int
    delivery_eta_minutes: int | None = Field(description="Prep time plus travel time. Empty if it doesn't deliver to the user")


class RestaurantOut(BaseModel):
    restaurant_id: str
    name: str
    cuisine: str
    rating: float
    is_open: bool = Field(description="Whether it takes orders now")
    open_hours: str = Field(description="Usual hours in IST, e.g. 10:00-23:00")
    price_band: int = Field(description="1 (cheap) to 4 (expensive)")
    city: str
    delivers_to_you: bool = Field(description="False for a restaurant in another city: it can be viewed, not ordered")
    distance_km: float | None
    travel_minutes: int | None


class RestaurantHit(RestaurantOut):
    dishes: list[DishOut] = Field(description="Best matching dishes that are safe for this user")


class SearchResult(BaseModel):
    restaurants: list[RestaurantHit]
    total_matching_dishes: int
    filters_applied: list[str]
    hidden_for_safety: int = Field(description="Matching dishes left out because of this user's diet or allergens")
    note: str = ""


class BlockedDish(BaseModel):
    dish_id: str
    name: str
    reason: str


class Menu(BaseModel):
    restaurant: RestaurantOut
    dishes: list[DishOut] = Field(description="Dishes this user can order")
    blocked: list[BlockedDish] = Field(description="Dishes this user must not be served, and why")


class CartLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int
    diet: Literal["veg", "egg", "nonveg"]
    spice_level: int


class Cart(BaseModel):
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    items: list[CartLine] = []
    total: int = Field(0, description="Total in rupees. There are no extra fees.")
    eta_minutes: int | None = None
    budget: int
    over_budget: bool = False


class Preview(BaseModel):
    confirmation_id: str = Field(description="Pass this to place_order after the user says yes")
    expires_at: datetime
    cart: Cart
    deliver_to: str
    needs_second_confirmation: bool = Field(
        description="True above the budget or the high-value limit: place_order will ask once more"
    )
    warnings: list[str]


class OrderLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int


class OrderOut(BaseModel):
    order_id: str
    restaurant_id: str
    restaurant_name: str
    items: list[OrderLine]
    total: int
    status: OrderStatus
    placed_at: datetime
    eta_minutes: int
    can_cancel: bool


class OrderHistory(BaseModel):
    orders: list[OrderOut]
    usual: str | None = Field(description="The dish and restaurant this user orders most, if there is a pattern")
