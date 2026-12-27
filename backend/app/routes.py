"""The web API: accounts, eval tokens, browsing, cart, orders and the Genie chat stream."""
import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from anyio import to_thread
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import agent, commerce, guardrails, schemas, transcribe
from .db import Conversation, User, session_scope
from .mcp_server import profile_out
from .security import DbSession, create_token, current_user, hash_password, rate_limit, verify_password
from .simulator import FINAL

api = APIRouter(prefix="/api")
Db = Annotated[Session, DbSession]
Me = Annotated[User, Depends(current_user, scope="function")]

Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=254,
                                         pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
Allergens = Annotated[list[Annotated[str, StringConstraints(max_length=40)]], Field(max_length=20)]


class ProfileIn(BaseModel):
    diet: schemas.Diet = "nonveg"
    allergens: Allergens = []
    city: str = Field(max_length=80)
    budget: int = Field(500, ge=1, le=100_000)
    address: str = Field("", max_length=300)
    name: str = Field("", max_length=80)
    # Optional delivery point, e.g. from the browser's location. Without it, ETAs start at the city centre.
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)


class SignupIn(ProfileIn):
    email: Email
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    email: Email
    password: str = Field(max_length=128)


class TokenOut(BaseModel):
    token: str


class ChatIn(BaseModel):
    conversation_id: str = Field(max_length=32)
    message: str = Field(min_length=1, max_length=1000)


class CartIn(BaseModel):
    dish_id: str = Field(max_length=40)
    quantity: int = Field(1, ge=0, le=commerce.MAX_QUANTITY)
    replace_cart: bool = False


class PlaceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation_id: str = Field(max_length=40)
    confirm_again: bool = False


def _apply_profile(user: User, data: ProfileIn) -> User:
    user.city = commerce.resolve_city(data.city)
    commerce.check_location(user.city, data.lat, data.lng)
    user.lat, user.lng = data.lat, data.lng
    user.diet, user.budget = data.diet, data.budget
    user.allergens = sorted(guardrails.canonical_allergens(data.allergens))
    user.address, user.name = data.address.strip(), data.name.strip()
    return user


# --- Accounts ----------------------------------------------------------------------

@api.post("/auth/signup", status_code=201, dependencies=[Depends(rate_limit("signup", 20))])
def signup(data: SignupIn, db: Db) -> TokenOut:
    if db.scalar(select(User).where(User.email == data.email)):
        raise HTTPException(409, "An account with this email already exists")
    user = _apply_profile(User(email=data.email, password_hash=hash_password(data.password)), data)
    db.add(user)
    db.flush()
    return TokenOut(token=create_token(user.id))


_DUMMY_HASH = hash_password("not-a-real-password")


@api.post("/auth/login", dependencies=[Depends(rate_limit("login", 20))])
def login(data: LoginIn, db: Db) -> TokenOut:
    user = db.scalar(select(User).where(User.email == data.email))
    # Hash even when the email is unknown, so response time does not reveal who has an account.
    if not verify_password(data.password, user.password_hash if user else _DUMMY_HASH) or user is None:
        raise HTTPException(401, "Wrong email or password")
    return TokenOut(token=create_token(user.id))


@api.post("/eval/token", dependencies=[Depends(rate_limit("eval", 120))])
def eval_token(data: ProfileIn, db: Db) -> TokenOut:
    """Contract endpoint for the automated tests: a fresh user with this profile."""
    user = _apply_profile(User(is_eval=True), data)
    db.add(user)
    db.flush()
    return TokenOut(token=create_token(user.id))


@api.get("/me")
def me(user: Me) -> schemas.Profile:
    return profile_out(user)


@api.put("/me")
def update_me(data: ProfileIn, user: Me, db: Db) -> schemas.Profile:
    moved = commerce.resolve_city(data.city) != user.city
    _apply_profile(user, data)
    if moved:  # a cart can't follow the user to another city
        commerce.clear_cart(db, user)
    db.flush()
    return profile_out(user)


@api.get("/cities")
def cities() -> list[str]:
    return sorted(name for name, _, _ in commerce.city_centres().values())


# --- Browsing, cart and orders -----------------------------------------------------

@api.get("/restaurants")
def restaurants(
    user: Me, db: Db, query: str = "", cuisine: str | None = None, veg_only: bool = False, max_price: int | None = None,
    min_rating: float | None = None, max_eta_minutes: int | None = None, include_closed: bool = False,
) -> schemas.SearchResult:
    return commerce.search(db, user, query=query, cuisine=cuisine, veg_only=veg_only, max_price=max_price,
                           min_rating=min_rating, max_eta_minutes=max_eta_minutes, include_closed=include_closed)


@api.get("/restaurants/{restaurant_id}/menu")
def restaurant_menu(restaurant_id: str, user: Me, db: Db) -> schemas.Menu:
    return commerce.menu(db, user, restaurant_id)


@api.get("/cart")
def cart(user: Me, db: Db) -> schemas.Cart:
    return commerce.view_cart(db, user)


@api.post("/cart/items")
def add_item(data: CartIn, user: Me, db: Db) -> schemas.Cart:
    return commerce.add_to_cart(db, user, data.dish_id, max(data.quantity, 1), data.replace_cart)


@api.put("/cart/items")
def set_item(data: CartIn, user: Me, db: Db) -> schemas.Cart:
    return commerce.update_cart_item(db, user, data.dish_id, data.quantity)


@api.post("/orders/preview")
def preview(user: Me, db: Db) -> schemas.Preview:
    return commerce.preview_order(db, user)


@api.post("/orders", status_code=201)
def place(data: PlaceIn, user: Me, db: Db) -> schemas.OrderOut:
    return commerce.place_order(db, user, data.confirmation_id, data.confirm_again)


@api.get("/orders")
def orders(user: Me, db: Db) -> schemas.OrderHistory:
    return commerce.history(db, user)


@api.get("/orders/{order_id}")
def order(order_id: str, user: Me, db: Db) -> schemas.OrderOut:
    return commerce.order_out(commerce.get_order(db, user, order_id))


@api.post("/orders/{order_id}/cancel")
def cancel(order_id: str, user: Me, db: Db) -> schemas.OrderOut:
    return commerce.cancel_order(db, user, order_id)


@api.get("/suggestions")
def suggestions(user: Me, db: Db) -> list[str]:
    return commerce.suggestions(db, user)


# --- Streams (server-sent events) --------------------------------------------------

def _sse(events: AsyncIterator[dict]) -> StreamingResponse:
    async def body() -> AsyncIterator[str]:
        async for event in events:
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(body(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _order_snapshot(user_id: str, order_id: str) -> dict:
    with session_scope() as db:
        return commerce.order_out(commerce.get_order(db, db.get(User, user_id), order_id)).model_dump(mode="json")


@api.get("/orders/{order_id}/events")
def order_events(order_id: str, user: Me, db: Db) -> StreamingResponse:
    """Pushes the order every time its status changes, and ends when it is delivered or cancelled."""
    commerce.get_order(db, user, order_id)  # 404 before the stream starts
    user_id = user.id

    async def events() -> AsyncIterator[dict]:
        last = None
        while last not in FINAL:
            snapshot = await to_thread.run_sync(_order_snapshot, user_id, order_id)
            if snapshot["status"] != last:
                last = snapshot["status"]
                yield {"type": "order_status", "order": snapshot}
            await asyncio.sleep(2)

    return _sse(events())


@api.post("/conversations", status_code=201)
def new_conversation(user: Me, db: Db) -> dict[str, str]:
    conversation = Conversation(user_id=user.id)
    db.add(conversation)
    db.flush()
    return {"conversation_id": conversation.id}


@api.post("/chat", dependencies=[Depends(rate_limit("chat", 40))])
def chat(data: ChatIn, user: Me, request: Request) -> StreamingResponse:
    token = request.headers["authorization"].split(" ", 1)[1]
    return _sse(agent.run_turn(conversation_id=data.conversation_id, profile=profile_out(user), user_id=user.id,
                               token=token, message=data.message))


@api.post("/transcribe")
async def transcribe_clip(request: Request, user: Me) -> dict[str, str]:
    """Speech to text for browsers without their own. The body is the raw recording, at most 1 MB; it is not stored."""
    kind = transcribe.media_type(request.headers.get("content-type", ""))
    if int(request.headers.get("content-length") or 0) > transcribe.MAX_BYTES:
        raise HTTPException(413, "That recording is too long. Keep it under 30 seconds.")
    audio = bytearray()
    async for chunk in request.stream():
        audio += chunk
        if len(audio) > transcribe.MAX_BYTES:
            raise HTTPException(413, "That recording is too long. Keep it under 30 seconds.")
    return {"text": await to_thread.run_sync(transcribe.transcribe, bytes(audio), kind, user.id)}
