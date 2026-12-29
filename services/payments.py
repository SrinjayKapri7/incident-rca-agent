"""Payments: a fake payment provider that records one charge per order."""
from contextlib import asynccontextmanager
from uuid import UUID

from pydantic import BaseModel, Field

from services.common import log, make_app, make_pool

pool = make_pool()


@asynccontextmanager
async def lifespan(_app):
    pool.open()
    yield
    pool.close()


app = make_app("payments", lifespan, pool)


class Charge(BaseModel):
    order_id: UUID
    amount_cents: int = Field(gt=0)


@app.post("/charge")
def charge(body: Charge):
    with pool.connection() as conn:
        done = conn.execute(
            "INSERT INTO payments (order_id, amount_cents) VALUES (%s, %s) ON CONFLICT (order_id) DO NOTHING",
            (body.order_id, body.amount_cents),
        ).rowcount
    if not done:
        log.warning("order was already charged", extra={"data": {"order_id": body.order_id}})
    return {"order_id": body.order_id, "charged": True}
