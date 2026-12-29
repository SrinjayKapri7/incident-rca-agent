"""Inventory: product data (Redis cache, then Postgres) and stock."""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

import redis
from fastapi import HTTPException
from pydantic import BaseModel, Field

from services.common import log, make_app, make_pool

CACHE_SECONDS = 30       # how long a product stays in the cache
CACHE_WAIT = 0.5         # wait at most this long for the cache
CACHE_PAUSE = 10         # after a cache error, don't use the cache for this long
pool = make_pool()
cache = redis.Redis.from_url(
    os.environ["REDIS_URL"], decode_responses=True, socket_timeout=0.5, socket_connect_timeout=0.5
)
cache_workers = ThreadPoolExecutor(5)
cache_off_until = 0.0


def try_cache(action, *args, **kwargs):
    """The cache is only a bonus: if it is slow or down, return None and let the database answer.

    Runs in a worker thread, because Redis' own timeouts do not cover a slow name lookup.
    """
    global cache_off_until
    if time.monotonic() < cache_off_until:
        return None
    try:
        return cache_workers.submit(action, *args, **kwargs).result(timeout=CACHE_WAIT)
    except (redis.RedisError, TimeoutError) as e:
        cache_off_until = time.monotonic() + CACHE_PAUSE
        log.warning(f"cache failed, using only the database for {CACHE_PAUSE} s", extra={"data": {"error": repr(e)}})
        return None


@asynccontextmanager
async def lifespan(_app):
    pool.open()
    yield
    pool.close()
    cache.close()


app = make_app("inventory", lifespan, pool)


class StockChange(BaseModel):
    product_id: int
    qty: int = Field(gt=0, le=100)


@app.get("/products/{product_id}")
def get_product(product_id: int):
    key = f"product:{product_id}"
    if hit := try_cache(cache.get, key):
        return json.loads(hit)

    with pool.connection() as conn:
        row = conn.execute(
            "SELECT id, name, price_cents FROM products WHERE id = %s", (product_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "product not found")

    try_cache(cache.set, key, json.dumps(row), ex=CACHE_SECONDS)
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
