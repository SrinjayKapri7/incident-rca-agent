"""Break the shop on purpose, and write down the true cause (the answer key for the eval later).

uv run python scripts/fault.py list
uv run python scripts/fault.py start payments_down
uv run python scripts/fault.py stop
"""
import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ACTIVE = ROOT / ".fault.json"                 # the fault that is running now
HISTORY = ROOT / "eval" / "fault_log.jsonl"   # all finished faults with their true cause


def docker(*args: str) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True)
    if done.returncode != 0:
        sys.exit(f"docker {args[0]} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def psql(sql: str, background: bool = False) -> str:
    """Run SQL inside the db container; the login comes from the container's own settings."""
    command = 'exec psql -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$0"'
    flags = ["-d"] if background else []
    return docker("exec", *flags, "-e", "PGAPPNAME=stock-report", "rca-db", "sh", "-c", command, sql)


def lock_products() -> None:
    # one forgotten transaction holds the table for up to 10 minutes, everybody else waits
    psql("BEGIN; LOCK TABLE products IN ACCESS EXCLUSIVE MODE; SELECT pg_sleep(600); COMMIT;", background=True)


def unlock_products() -> None:
    psql("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
         "WHERE application_name = 'stock-report' AND pid <> pg_backend_pid()")


# name: (true cause, how to break it, how to repair it)
FAULTS = {
    "payments_down": (
        "the payments container is stopped",
        lambda: docker("stop", "rca-payments"),
        lambda: docker("start", "rca-payments"),
    ),
    "payments_frozen": (
        "the payments process hangs: it accepts connections but never answers",
        lambda: docker("pause", "rca-payments"),
        lambda: docker("unpause", "rca-payments"),
    ),
    "redis_down": (
        "the redis container is stopped, so inventory reads every product from the database",
        lambda: docker("stop", "rca-redis"),
        lambda: docker("start", "rca-redis"),
    ),
    "db_lock": (
        "a long transaction locks the products table, so inventory queries time out",
        lock_products,
        unlock_products,
    ),
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def start(name: str) -> None:
    if ACTIVE.exists():
        sys.exit(f"already running: {json.loads(ACTIVE.read_text())['fault']}. Run 'stop' first.")
    cause, break_it, _ = FAULTS[name]
    fault = {"fault": name, "true_cause": cause, "started": now()}
    break_it()
    ACTIVE.write_text(json.dumps(fault))
    print(f"started {name}: {cause}")


def stop() -> None:
    if not ACTIVE.exists():
        sys.exit("no fault is running")
    fault = json.loads(ACTIVE.read_text())
    _, _, repair = FAULTS[fault["fault"]]
    repair()
    fault["stopped"] = now()
    HISTORY.parent.mkdir(exist_ok=True)
    with HISTORY.open("a", encoding="utf-8") as f:
        f.write(json.dumps(fault) + "\n")
    ACTIVE.unlink()
    print(f"stopped {fault['fault']}, saved in {HISTORY.relative_to(ROOT).as_posix()}")


parser = argparse.ArgumentParser()
commands = parser.add_subparsers(dest="command", required=True)
commands.add_parser("list")
commands.add_parser("start").add_argument("name", choices=FAULTS)
commands.add_parser("stop")
args = parser.parse_args()

if args.command == "list":
    for name, (cause, _, _) in FAULTS.items():
        print(f"{name:16} {cause}")
elif args.command == "start":
    start(args.name)
else:
    stop()
