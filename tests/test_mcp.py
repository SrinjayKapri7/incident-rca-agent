"""Fake Loki, so no Docker: uv run pytest tests/test_mcp.py"""
import asyncio
import json

import httpx
from mcp import Client

from agent import mcp_server as m

WINDOW = {"service": "payments", "start": "2027-01-02T10:00:00Z", "end": "2027-01-02T10:40:00Z"}


def call(monkeypatch, lines=(), **arguments):
    """Calls query_logs like the agent does, through MCP. Returns the result and the queries that Loki got."""
    queries = []

    def fake_get(url, params, timeout):
        queries.append(params["query"])
        values = [[str(i), text] for i, text in enumerate(lines)]
        return httpx.Response(200, json={"data": {"result": [{"values": values[::-1]}]}},
                              request=httpx.Request("GET", url))

    monkeypatch.setattr(m.httpx, "get", fake_get)

    async def run():
        async with Client(m.server) as client:
            return await client.call_tool("query_logs", WINDOW | arguments)

    return asyncio.run(run()), queries


def test_lines_come_back_oldest_first(monkeypatch):
    result, _ = call(monkeypatch, ["first", "second"])
    assert result.content[0].text == "first\nsecond"


def test_filters_go_into_the_query(monkeypatch):
    _, queries = call(monkeypatch, errors_only=True, trace_id="a" * 32)
    assert queries == [f'{{service_name="payments"}} | severity_text="ERROR" | trace_id="{"a" * 32}"']


def test_secret_is_hidden(monkeypatch):
    line = json.dumps({"msg": "failed", "error": "x" * 2000 + " postgresql://shop:abc123@db/shop"})
    result, _ = call(monkeypatch, [line])
    text = result.content[0].text
    assert "abc123" not in text and "[REDACTED]" in text
    assert len(text) < 1100


def test_bad_arguments_never_reach_loki(monkeypatch):
    for bad in ({"trace_id": '" or 1=1'}, {"service": "db"}, {"limit": 5000}, {"start": "2027-01-02T10:00:00"}):
        result, queries = call(monkeypatch, **bad)
        assert result.is_error and queries == []


def test_broken_redaction_sends_nothing(monkeypatch):
    def broken(_text):
        raise RuntimeError("regex failed")

    monkeypatch.setattr(m, "redact", broken)
    result, _ = call(monkeypatch, ["password=abc123"])
    assert result.is_error and "abc123" not in str(result)


def test_loki_down_is_not_the_same_as_no_logs(monkeypatch):
    monkeypatch.setattr(m, "LOKI", "http://127.0.0.1:1")

    async def run():
        async with Client(m.server) as client:
            return await client.call_tool("query_logs", WINDOW)

    assert "query_logs failed" in asyncio.run(run()).content[0].text
