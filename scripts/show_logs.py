"""Print logs of the 3 services from Loki, oldest first.

uv run python scripts/show_logs.py                      the newest 30 lines
uv run python scripts/show_logs.py --errors             only errors
uv run python scripts/show_logs.py --service payments   only one service
uv run python scripts/show_logs.py TRACE_ID             everything about one order
"""
import argparse
import json
import re
import time

import httpx

FIXED = ("ts", "level", "service", "msg", "request_id", "trace_id")    # the rest is printed as key=value


def trace_id(text: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{32}", text):      # it goes into the query, so accept only a real id
        raise argparse.ArgumentTypeError("a trace_id has 32 characters, 0-9 and a-f")
    return text


parser = argparse.ArgumentParser()
parser.add_argument("trace_id", nargs="?", type=trace_id)
parser.add_argument("--errors", action="store_true")
parser.add_argument("--service", choices=["orders", "inventory", "payments"])
parser.add_argument("--minutes", type=int, default=60)
parser.add_argument("--limit", type=int, default=30)
parser.add_argument("--url", default="http://127.0.0.1:3100")
args = parser.parse_args()

query = f'{{service_name=~"{args.service or "orders|inventory|payments"}"}}'
if args.errors:
    query += ' | severity_text="ERROR"'
if args.trace_id:
    query += f' | trace_id="{args.trace_id}"'

now = time.time_ns()
r = httpx.get(f"{args.url}/loki/api/v1/query_range", timeout=10, params={
    "query": query, "start": now - args.minutes * 60 * 10**9, "end": now, "limit": args.limit,
})
r.raise_for_status()
lines = sorted(value for stream in r.json()["data"]["result"] for value in stream["values"])   # [time, text]

print("query", query)
if not lines:
    print("no logs found: send some orders first, then wait a few seconds")
for _, text in lines:
    line = json.loads(text)
    # an error can be a long traceback; its last line says what happened (`docker logs` shows all of it)
    extra = " ".join(f"{k}={str(v).strip().splitlines()[-1] if k == 'error' else v}"
                     for k, v in line.items() if k not in FIXED)
    print(f"{line['ts'][11:23]} {line['service']:9} {line['level']:7} {line['msg']}  {extra}")
    if not args.trace_id and line["level"] == "ERROR":
        print(f"{'':13}trace_id={line['trace_id']}")
