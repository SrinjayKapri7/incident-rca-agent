"""Inventory: product data (Redis cache, then Postgres) and stock."""
import json
import os
from contextlib import asynccontextmanager

import redis
from fastapi import HTTPException
from pydantic import BaseModel, Field

from services.common import log, make_app, make_pool

CACHE_SECONDS = 30
pool = make_pool()
cache = redis.Redis.from_url(
    os.environ["REDIS_URL"], decode_responses=True, socket_timeout=0.5, socket_connect_timeout=0.5
)


@asynccontextmanager
async def lifespan(_app):
    pool.open()
    yield
    pool.close()
    cache.close()


app = make_app("inventory", lifespan)


class StockChange(BaseModel):
    product_id: int
    qty: int = Field(gt=0, le=100)


@app.get("/products/{product_id}")
def get_product(product_id: int):
    key = f"product:{product_id}"
    try:
        if hit := cache.get(key):
            return json.loads(hit)
    except redis.RedisError as e:        # cache down: slower, but still works
        log.warning("cache read failed, using the database", extra={"data": {"error": str(e)}})

    with pool.connection() as conn:
        row = conn.execute(
            "SELECT id, name, price_cents FROM products WHERE id = %s", (product_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "product not found")

    try:
        cache.set(key, json.dumps(row), ex=CACHE_SECONDS)
    except redis.RedisError as e:
        log.warning("cache write failed", extra={"data": {"error": str(e)}})
    return row


@app.post("/reserve")
def reserve(body: StockChange):
    # check and update in ONE statement, so two buyers cannot take the same last item
    with pool.connection() as conn:
        row = conn.execute(
            "UPDATE products SET stock = stock - %s WHERE id = %s AND stock >= %s RETURNING stock",
            (body.qty, body.product_id, body.qty),
        ).fetchone()
    if row is None:
        raise HTTPException(409, "out of stock")
    return {"reserved": body.qty, "stock_left": row["stock"]}


@app.post("/release")
def release(body: StockChange):
    with pool.connection() as conn:
        conn.execute("UPDATE products SET stock = stock + %s WHERE id = %s", (body.qty, body.product_id))
    return {"released": body.qty}
