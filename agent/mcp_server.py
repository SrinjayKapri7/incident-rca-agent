"""MCP server: the read-only tools that the agent uses to look at the shop.

uv run python -m agent.mcp_server        http://127.0.0.1:8010/mcp
"""
import os
from typing import Annotated

import httpx
from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import AwareDatetime, Field

from agent.redact import redact
from agent.state import Service

LOKI = os.getenv("LOKI_URL", "http://127.0.0.1:3100")
MAX_LINE = 1000                              # a traceback can be very long
READ_ONLY = ToolAnnotations(read_only_hint=True)

server = MCPServer("shop-telemetry")


def shorten(line: str) -> str:
    """Keeps the start (time, service, message) and the end (last line of the traceback = the real error)."""
    if len(line) <= MAX_LINE:
        return line
    return line[:400] + " ...[cut]... " + line[-600:]


@server.tool(annotations=READ_ONLY)
def query_logs(
    service: Service,
    start: AwareDatetime,
    end: AwareDatetime,
    errors_only: bool = False,
    trace_id: Annotated[str | None, Field(pattern=r"^[0-9a-f]{32}$")] = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 30,
) -> str:
    """Log lines of one service between start and end, oldest first. If there are more than limit, only the newest are returned."""
    # 1. code builds the query, the LLM never writes LogQL
    query = f'{{service_name="{service}"}}'
    if errors_only:
        query += ' | severity_text="ERROR"'
    if trace_id:
        query += f' | trace_id="{trace_id}"'

    # 2. ask Loki
    try:
        r = httpx.get(f"{LOKI}/loki/api/v1/query_range", timeout=10, params={
            "query": query, "start": start.isoformat(), "end": end.isoformat(), "limit": limit,
        })
        r.raise_for_status()
        streams = r.json()["data"]["result"]
    except Exception as e:
        return f"query_logs failed: {type(e).__name__}. This does not mean that there are no logs."

    # 3. hide secrets first, shorten after: a secret cut in half would not be recognised
    lines = sorted((int(ts), text) for stream in streams for ts, text in stream["values"])
    if not lines:
        return "no logs found"
    return "\n".join(shorten(redact(text)) for _, text in lines)


if __name__ == "__main__":
    server.run(transport="streamable-http", host="127.0.0.1", port=8010)
