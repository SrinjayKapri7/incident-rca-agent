"""Fake LLM, so no key, no cost and no Docker: uv run pytest tests/test_triage.py"""
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from agent import triage as t
from agent.state import Alert

NOW = datetime.now(timezone.utc)


def run(monkeypatch, service="orders", symptom="errors", text="orders fail", started_at=NOW):
    seen = []

    def fake_llm(prompt_text):
        seen.append(prompt_text)
        return t.TriageOutput(service=service, symptom=symptom)

    monkeypatch.setattr(t, "ask_llm", fake_llm)
    return t.triage({"alert": Alert(text=text, started_at=started_at)}), seen


def test_orders_alert_also_checks_the_services_it_calls(monkeypatch):
    result, _ = run(monkeypatch)
    assert result["check"] == ["orders", "inventory", "payments"]


def test_payments_alert_checks_only_payments(monkeypatch):
    result, _ = run(monkeypatch, service="payments")
    assert result["check"] == ["payments"]


def test_window_starts_before_the_alert_and_never_ends_in_the_future(monkeypatch):
    result, _ = run(monkeypatch)
    assert result["start"] == NOW - timedelta(minutes=10)
    assert result["end"] <= datetime.now(timezone.utc)


def test_window_of_an_old_alert_is_40_minutes(monkeypatch):
    result, _ = run(monkeypatch, started_at=NOW - timedelta(hours=5))
    assert result["end"] - result["start"] == timedelta(minutes=40)


def test_llm_never_sees_a_secret(monkeypatch):
    _, seen = run(monkeypatch, text="cannot connect to postgresql://shop:abc123@db/shop")
    assert "abc123" not in seen[0]


def test_llm_failure_checks_everything(monkeypatch):
    def broken(_text):
        raise TimeoutError

    monkeypatch.setattr(t, "ask_llm", broken)
    result = t.triage({"alert": Alert(text="help", started_at=NOW)})
    assert result["symptom"] == "unknown"
    assert result["check"] == ["orders", "inventory", "payments"]


def test_time_without_time_zone_is_refused():
    with pytest.raises(ValidationError):
        Alert(text="orders fail", started_at=datetime(2026, 12, 31, 17, 0))