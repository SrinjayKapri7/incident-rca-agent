"""The secrets here are fake. No Docker needed: uv run pytest tests/test_redact.py"""
import json
import time

import pytest

from agent.redact import redact


@pytest.mark.parametrize("text, secret", [
    ("postgresql://shop:abc123@db:5432/shop", "abc123"),
    ("redis://:abc123@redis:6379/0", "abc123"),                  # no user name
    ("password=abc123 host=db", "abc123"),
    ("POSTGRES_PASSWORD: abc123", "abc123"),
    ("password='my secret words'", "words"),                     # spaces inside quotes
    ("GET /pay?token=abc123&order=5", "abc123"),
    ("Authorization: Bearer abc.def-12345", "def-12345"),
    ("sent header Bearer abc.def-12345", "def-12345"),
    ("API_KEY=abc123", "abc123"),
    ("AWS_SECRET_ACCESS_KEY=abc123", "abc123"),
    ("using sk-" + "a1b2" * 6, "a1b2"),                          # a key without a name in front
    ("using ghp_" + "a1b2" * 9, "a1b2"),
    ("using AKIA" + "A1B2" * 4, "A1B2"),
    ("got eyJhbGci.eyJzdWIi.c2lnbmF0", "c2lnbmF0"),
])
def test_secret_is_hidden(text, secret):
    assert secret not in redact(text)
    assert "[REDACTED]" in redact(text)


@pytest.mark.parametrize("text", [
    "trace_id=0d5f9971a8f47c66df93c9d511b11afd order_id=d3b0ab3a-d22c-4aaa-a32c-5b98fcb840d8",
    "psycopg_pool.PoolTimeout: couldn't get a connection after 1.00 sec",
    "Server error '500 Internal Server Error' for url 'http://payments:8000/charge'",
    'password authentication failed for user "shop"',
    "max_tokens=500",
])
def test_useful_text_is_kept(text):
    assert redact(text) == text


def test_json_line_stays_valid():
    line = json.dumps({
        "msg": "login failed",
        "password": "abc123",
        "error": 'bad settings: {"password": "abc123"} at postgresql://shop:abc123@db/shop',
        "trace_id": "0d5f9971a8f47c66df93c9d511b11afd",
    })
    clean = json.loads(redact(line))
    assert "abc123" not in str(clean)
    assert clean["trace_id"] == "0d5f9971a8f47c66df93c9d511b11afd"


@pytest.mark.parametrize("text", ["secret" * 20_000, "eyJ-" * 20_000, "password " * 20_000, "://a:" * 20_000])
def test_long_strange_line_is_fast(text):
    start = time.perf_counter()              # anyone can put such a line into a log
    redact(text)
    assert time.perf_counter() - start < 2