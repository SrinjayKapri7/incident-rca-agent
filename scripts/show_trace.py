"""Print one trace as a tree: which service did what, and how long each step took.

uv run python scripts/show_trace.py              the newest order
uv run python scripts/show_trace.py --failed     the newest failed order
uv run python scripts/show_trace.py TRACE_ID     the trace_id from a log line
"""
import argparse
import sys

import httpx

parser = argparse.ArgumentParser()
parser.add_argument("trace_id", nargs="?")
parser.add_argument("--failed", action="store_true")
parser.add_argument("--url", default="http://127.0.0.1:3200")
args = parser.parse_args()
tempo = httpx.Client(base_url=args.url, timeout=10)


def newest_order() -> str:
    query = 'resource.service.name = "orders" && name = "POST /orders"'
    if args.failed:
        query += " && status = error"
    r = tempo.get("/api/search", params={"q": f"{{ {query} }} with (most_recent=true)", "limit": 20})
    r.raise_for_status()
    found = r.json().get("traces", [])
    if not found:
        sys.exit("no trace found: send some orders first, then wait about 40 s")
    return max(found, key=lambda t: int(t["startTimeUnixNano"]))["traceID"].zfill(32)


def read_spans(trace_id: str) -> list[dict]:
    r = tempo.get(f"/api/traces/{trace_id}")
    if r.status_code in (400, 404):
        sys.exit(f"trace {trace_id} not found")
    r.raise_for_status()
    spans = []
    for block in r.json()["batches"]:
        service = next(a["value"]["stringValue"] for a in block["resource"]["attributes"] if a["key"] == "service.name")
        for scope in block["scopeSpans"]:
            spans += [{**span, "service": service} for span in scope["spans"]]
    return sorted(spans, key=lambda s: int(s["startTimeUnixNano"]))


def show(span: dict, depth: int = 0) -> None:
    ms = (int(span["endTimeUnixNano"]) - int(span["startTimeUnixNano"])) / 1e6
    error = "  ERROR" if span.get("status", {}).get("code") in (2, "STATUS_CODE_ERROR") else ""
    values = {a["key"]: a["value"] for a in span.get("attributes", [])}
    detail = values.get("db.query.text") or values.get("url.full") or {}
    label = f"{'  ' * depth}{span['service']}: {span['name']}"
    print(f"{label:42} {ms:8.1f} ms{error}  {detail.get('stringValue', '')[:70]}")
    for child in spans:
        if child.get("parentSpanId") == span["spanId"]:
            show(child, depth + 1)


trace_id = args.trace_id or newest_order()
spans = read_spans(trace_id)
print("trace", trace_id)
known = {span["spanId"] for span in spans}
for span in spans:
    if span.get("parentSpanId") not in known:      # the first step has no parent
        show(span)
