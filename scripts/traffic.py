"""Send steady orders to the shop, so there is something to watch when we break it.

uv run python scripts/traffic.py --seconds 30 --rps 5
"""
import argparse
import random
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import httpx

parser = argparse.ArgumentParser()
parser.add_argument("--seconds", type=int, default=30)
parser.add_argument("--rps", type=int, default=5, help="orders per second")
parser.add_argument("--url", default="http://127.0.0.1:8001")
args = parser.parse_args()


def one_order(client: httpx.Client) -> tuple[str, float]:
    start = time.perf_counter()
    try:
        r = client.post("/orders", json={"product_id": random.randint(1, 4), "qty": random.randint(1, 3)})
        result = str(r.status_code)
    except httpx.HTTPError as e:
        result = type(e).__name__
    return result, (time.perf_counter() - start) * 1000


with httpx.Client(base_url=args.url, timeout=15) as client, ThreadPoolExecutor(20) as workers:
    jobs = []
    for _ in range(args.seconds * args.rps):
        jobs.append(workers.submit(one_order, client))
        time.sleep(1 / args.rps)
    results = [job.result() for job in jobs]

times = sorted(ms for _, ms in results)
print("orders:", len(results), "| results:", dict(Counter(code for code, _ in results)))
print(f"p50 {times[len(times) // 2]:.0f} ms | p95 {times[int(len(times) * 0.95)]:.0f} ms")
