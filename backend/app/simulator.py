"""Order-status simulator.

Status is a function of the time since the order was placed, so there is no background
worker to crash and orders keep moving even if the host sleeps and wakes up.
"""
from datetime import datetime

from .config import settings
from .db import Order, now

STAGES = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
CANCELLABLE = {"PLACED", "ACCEPTED"}  # once the kitchen starts, it is too late
FINAL = {"DELIVERED", "CANCELLED"}


def status_of(order: Order, at: datetime | None = None) -> str:
    if order.cancelled_at:
        return "CANCELLED"
    elapsed = ((at or now()) - order.placed_at).total_seconds()
    stage = int(max(elapsed, 0) // settings.sim_stage_seconds)
    return STAGES[min(stage, len(STAGES) - 1)]
