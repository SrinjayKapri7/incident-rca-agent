"""Orders: the public service. It calls inventory and payments for every order."""
import os
import uuid
from contextlib import asynccontextmanager
from uuid import UUID

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field

from services.common import log, make_app, make_pool, request_id

pool = make_pool()
inventory = httpx.Client(base_url=os.environ["INVENTORY_URL"], timeout=3)
payments = httpx.Client(base_url=os.environ["PAYMENTS_URL"], timeout=3)


@asynccontextmanager
async def lifespan(_app):
    pool.open()
    yield
    pool.close()
    inventory.close()
    payments.close()


app = make_app("orders", lifespan, pool)


class NewOrder(BaseModel):
    product_id: int
    qty: int = Field(default=1, gt=0, le=100)


def call(client: httpx.Client, method: str, path: str, **kwargs) -> httpx.Response:
    """Pass the request id on, so one order can be followed through all 3 services."""
    return client.request(method, path, headers={"x-request-id": request_id.get()}, **kwargs)


def set_status(order_id: UUID, status: str) -> None:
    with pool.connection() as conn:
        conn.execute("UPDATE orders SET status = %s WHERE id = %s", (status, order_id))


def give_back_stock(stock: dict) -> None:
    try:
        call(inventory, "POST", "/release", json=stock).raise_for_status()
    except httpx.HTTPError as e:
        log.error("stock was not released", extra={"data": {**stock, "error": repr(e)}})


@app.post("/orders", status_code=201)
def create_order(body: NewOrder):
    stock = {"product_id": body.product_id, "qty": body.qty}

    # 1. price
    try:
        r = call(inventory, "GET", f"/products/{body.product_id}")
        if r.status_code == 404:
            raise HTTPException(404, "product not found")
        r.raise_for_status()
    except httpx.HTTPError as e:
        log.error("inventory call failed", extra={"data": {"error": repr(e)}})
        raise HTTPException(503, "inventory unavailable") from e
    total = r.json()["price_cents"] * body.qty

    # 2. save the order first, so a crash later still leaves a record
    order_id = uuid.uuid4()
    with pool.connection() as conn:
        conn.execute(
            "INSERT INTO orders (id, product_id, qty, total_cents, status) VALUES (%s, %s, %s, %s, 'pending')",
            (order_id, body.product_id, body.qty, total),
        )
    log.info("order created", extra={"data": {"order_id": order_id}})

    # 3. take the stock
    try:
        r = call(inventory, "POST", "/reserve", json=stock)
        if r.status_code == 409:
            set_status(order_id, "failed")
            raise HTTPException(409, "out of stock")
        r.raise_for_status()
    except httpx.HTTPError as e:
        set_status(order_id, "failed")
        log.error("inventory call failed", extra={"data": {"order_id": order_id, "error": repr(e)}})
        raise HTTPException(503, "inventory unavailable") from e

    # 4. take the money
    try:
        call(payments, "POST", "/charge", json={"order_id": str(order_id), "amount_cents": total}).raise_for_status()
    except (httpx.ConnectError, httpx.ConnectTimeout) as e:   # never reached payments: safe to undo
        give_back_stock(stock)
        set_status(order_id, "failed")
        log.error("payments unreachable", extra={"data": {"order_id": order_id, "error": repr(e)}})
        raise HTTPException(503, "payments unavailable") from e
    except httpx.HTTPError as e:         # timeout or 5xx: maybe charged, so do NOT undo blindly
        set_status(order_id, "payment_unknown")
        log.error("payment result unknown", extra={"data": {"order_id": order_id, "error": repr(e)}})
        raise HTTPException(503, "payment result unknown") from e

    set_status(order_id, "paid")
    log.info("order paid", extra={"data": {"order_id": order_id, "total_cents": total}})
    return {"id": order_id, "status": "paid", "total_cents": total}


@app.get("/orders/{order_id}")
def get_order(order_id: UUID):
    with pool.connection() as conn:
        row = conn.execute("SELECT * FROM orders WHERE id = %s", (order_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "order not found")
    return row
