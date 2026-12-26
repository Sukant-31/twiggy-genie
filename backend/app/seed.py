"""Creates the tables and loads restaurants and dishes from DATA_DIR (data/raw) once."""
import json
import logging
from pathlib import Path

from sqlalchemy import func, select

from .commerce import city_centres
from .config import settings
from .db import Base, Dish, Restaurant, User, engine, session_scope
from .security import hash_password

log = logging.getLogger("twiggy.seed")


RESTAURANT_FIELDS = ("id", "name", "city", "cuisine", "description", "lat", "lng", "rating", "open_hours", "is_open",
                     "price_band")
DISH_FIELDS = ("id", "restaurant_id", "name", "veg_type", "jain_friendly", "spice_level", "allergens", "price",
               "prep_minutes", "rating")


def _read(name: str, fields: tuple[str, ...]) -> list[dict]:
    """Rows of one dataset file. Stops with a clear error if a field is missing, instead of seeding blanks."""
    rows = json.loads((Path(settings.data_dir) / name).read_text(encoding="utf-8"))
    for row in rows:
        missing = [f for f in fields if f not in row]
        if missing:
            raise ValueError(f"{name}: {row.get('id', '?')} has no {', '.join(missing)}")
    return rows


def restaurant_row(r: dict) -> dict:
    return {f: r[f] for f in RESTAURANT_FIELDS}


def dish_row(d: dict) -> dict:
    # Dataset v1 dishes have no description; a later file might.
    return {**{f: d[f] for f in DISH_FIELDS}, "description": d.get("description", "")}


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
            db.add_all(Restaurant(**restaurant_row(r)) for r in _read("restaurants.json", RESTAURANT_FIELDS))
            db.flush()
            db.add_all(Dish(**dish_row(d)) for d in _read("dishes.json", DISH_FIELDS))
            log.info("Seeded %s restaurants and %s dishes", *(
                db.scalar(select(func.count()).select_from(t)) for t in (Restaurant, Dish)))
    city_centres.cache_clear()
    with session_scope() as db:
        if not db.scalar(select(User).where(User.email == DEMO_USERS[0]["email"])):
            db.add_all(User(**u, city="Bengaluru", password_hash=hash_password(DEMO_PASSWORD)) for u in DEMO_USERS)
