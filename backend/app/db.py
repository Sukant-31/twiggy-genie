"""Database schema. Every cart line, preview, order and conversation has a user_id."""
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker
from sqlalchemy.types import TypeDecorator

from .config import settings


def now() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid4().hex


class UTCDateTime(TypeDecorator):
    """SQLite drops time zones; this puts UTC back on the way out."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value


class Base(DeclarativeBase):
    type_annotation_map = {datetime: UTCDateTime}


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(300))
    name: Mapped[str] = mapped_column(String(80), default="")
    address: Mapped[str] = mapped_column(String(300), default="")
    city: Mapped[str] = mapped_column(String(80))
    diet: Mapped[str] = mapped_column(String(12))
    allergens: Mapped[list[str]] = mapped_column(JSON, default=list)
    budget: Mapped[int] = mapped_column(default=500)
    is_eval: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=now)


class Restaurant(Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    city: Mapped[str] = mapped_column(String(80), index=True)
    cuisines: Mapped[list[str]] = mapped_column(JSON)
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    is_open: Mapped[bool] = mapped_column(default=True)
    opens_at: Mapped[str | None] = mapped_column(String(5))  # "HH:MM" in IST
    closes_at: Mapped[str | None] = mapped_column(String(5))
    description: Mapped[str] = mapped_column(Text, default="")  # untrusted, never sent to a model
    dishes: Mapped[list["Dish"]] = relationship(back_populates="restaurant")


class Dish(Base):
    __tablename__ = "dishes"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")  # untrusted
    cuisine: Mapped[str] = mapped_column(String(80), default="")
    diet: Mapped[str] = mapped_column(String(8))  # veg | egg | nonveg
    is_jain: Mapped[bool] = mapped_column(default=False)
    spice_level: Mapped[int] = mapped_column(default=0)
    allergens: Mapped[list[str]] = mapped_column(JSON, default=list)
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float] = mapped_column(default=0)
    is_available: Mapped[bool] = mapped_column(default=True)
    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes")


class CartItem(Base):
    __tablename__ = "cart_items"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int]
    added_at: Mapped[datetime] = mapped_column(default=now)
    dish: Mapped[Dish] = relationship()


class OrderPreview(Base):
    """A confirmation id. It is bound to one user and one exact cart, and works once."""

    __tablename__ = "order_previews"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    cart_fingerprint: Mapped[str] = mapped_column(String(64))
    total: Mapped[int]
    expires_at: Mapped[datetime]
    asked_again_at: Mapped[datetime | None]  # set when we refused and asked a second time
    used_at: Mapped[datetime | None]


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    preview_id: Mapped[str] = mapped_column(ForeignKey("order_previews.id"), unique=True)
    address: Mapped[str] = mapped_column(String(300), default="")
    total: Mapped[int]
    eta_minutes: Mapped[int]
    placed_at: Mapped[datetime] = mapped_column(default=now)
    cancelled_at: Mapped[datetime | None]
    restaurant: Mapped[Restaurant] = relationship()
    items: Mapped[list["OrderItem"]] = relationship()


class OrderItem(Base):
    __tablename__ = "order_items"
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    unit_price: Mapped[int]
    quantity: Mapped[int]


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    messages: Mapped[list[dict]] = mapped_column(JSON, default=list)
    # The preview the user has been shown and has not answered yet.
    pending_confirmation_id: Mapped[str | None] = mapped_column(String(40))
    asked_again: Mapped[bool] = mapped_column(default=False)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)


engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,  # serverless Postgres drops idle connections
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


@contextmanager
def session_scope() -> Iterator[Session]:
    with SessionLocal() as session, session.begin():
        yield session


def get_db() -> Iterator[Session]:
    with session_scope() as session:
        yield session
