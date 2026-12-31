"""The data that moves through the graph. Each node reads it and adds its own part."""
from datetime import datetime
from typing import Literal, TypedDict

from pydantic import AwareDatetime, BaseModel, Field

Service = Literal["orders", "inventory", "payments"]
Symptom = Literal["errors", "slow", "down", "unknown"]


class Alert(BaseModel):
    text: str = Field(max_length=2000)
    started_at: AwareDatetime          # must have a time zone, or we would search the wrong hour


class State(TypedDict, total=False):
    alert: Alert
    service: Service                   # where the problem was seen
    symptom: Symptom
    check: list[Service]               # which services to investigate
    start: datetime                    # time window for logs, metrics and traces
    end: datetime