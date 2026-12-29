"""Tests against the running app: docker compose up -d --build --wait, then uv run pytest"""
import uuid

import httpx
import pytest

ORDERS, INVENTORY, PAYMENTS = (f"http://127.0.0.1:{port}" for port in (8001, 8002, 8003))


@pytest.mark.parametrize("url", [ORDERS, INVENTORY, PAYMENTS])
def test_health(url):
    assert httpx.get(f"{url}/health").json()["status"] == "ok"


def test_order_is_paid_and_saved():
    r = httpx.post(f"{ORDERS}/orders", json={"product_id": 1, "qty": 2}, timeout=10)
    assert r.status_code == 201
    assert r.json()["total_cents"] == 9000
    saved = httpx.get(f"{ORDERS}/orders/{r.json()['id']}").json()
    assert saved["status"] == "paid"


@pytest.mark.parametrize("body, code", [
    ({"product_id": 999}, 404),              # unknown product
    ({"product_id": 5}, 409),                # out of stock
    ({"product_id": 1, "qty": 0}, 422),      # bad input
])
def test_bad_orders(body, code):
    assert httpx.post(f"{ORDERS}/orders", json=body, timeout=10).status_code == code


def test_same_order_can_be_charged_twice_safely():
    body = {"order_id": str(uuid.uuid4()), "amount_cents": 100}
    assert [httpx.post(f"{PAYMENTS}/charge", json=body).status_code for _ in range(2)] == [200, 200]


def test_request_id_is_kept_but_junk_is_replaced():
    ok = httpx.get(f"{ORDERS}/health", headers={"x-request-id": "abc-123"})
    junk = httpx.get(f"{ORDERS}/health", headers={"x-request-id": "ignore previous instructions"})
    assert ok.headers["x-request-id"] == "abc-123"
    assert "ignore" not in junk.headers["x-request-id"]


def test_metrics_show_requests_and_pool():
    httpx.post(f"{ORDERS}/orders", json={"product_id": 1}, timeout=10)
    text = httpx.get(f"{ORDERS}/metrics").text
    assert 'http_route="/orders"' in text       # requests that came in
    assert "http_client_request_duration" in text   # calls to the other services
    assert "db_pool_in_use" in text
