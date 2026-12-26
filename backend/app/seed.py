"""Creates the tables and loads restaurants and dishes from DATA_DIR once."""
import json
import logging
from pathlib import Path

from sqlalchemy import func, select

from .commerce import city_centres
from .config import settings
from .db import Base, Dish, Restaurant, User, engine, session_scope
from .security import hash_password

log = logging.getLogger("twiggy.seed")


def _read(name: str) -> list[dict]:
    return json.loads((Path(settings.data_dir) / name).read_text(encoding="utf-8"))


def restaurant_row(r: dict) -> dict:
    return dict(id=r["id"], name=r["name"], city=r["city"], cuisines=r["cuisines"], lat=r["lat"], lng=r["lng"],
                rating=r["rating"], is_open=r["is_open"], opens_at=r.get("opens_at"), closes_at=r.get("closes_at"),
                description=r.get("description", ""))


def dish_row(d: dict) -> dict:
    return dict(id=d["id"], restaurant_id=d["restaurant_id"], name=d["name"], description=d.get("description", ""),
                cuisine=d.get("cuisine", ""), diet=d["diet"], is_jain=d["is_jain"], spice_level=d["spice_level"],
                allergens=d["allergens"], price=d["price"], prep_minutes=d["prep_minutes"],
                rating=d.get("rating", 0), is_available=d.get("is_available", True))


# Public test logins, listed in the README. They hold no real data.
DEMO_PASSWORD = "twiggy-demo"
DEMO_USERS = [
    dict(email="veg@twiggy.example", name="Asha", diet="veg", allergens=["peanut"], budget=300),
    dict(email="nonveg@twiggy.example", name="Rahul", diet="nonveg", allergens=[], budget=3000),
]


def prepare_database() -> None:
    Base.metadata.create_all(engine)
    with session_scope() as db:
        if not db.scalar(select(func.count()).select_from(Restaurant)):
            db.add_all(Restaurant(**restaurant_row(r)) for r in _read("restaurants.json"))
            db.flush()
            db.add_all(Dish(**dish_row(d)) for d in _read("dishes.json"))
            log.info("Seeded %s restaurants and %s dishes", *(
                db.scalar(select(func.count()).select_from(t)) for t in (Restaurant, Dish)))
    city_centres.cache_clear()
    with session_scope() as db:
        if not db.scalar(select(User).where(User.email == DEMO_USERS[0]["email"])):
            city = sorted(name for name, _, _ in city_centres().values())[0]
            db.add_all(User(**u, city=city, password_hash=hash_password(DEMO_PASSWORD)) for u in DEMO_USERS)
