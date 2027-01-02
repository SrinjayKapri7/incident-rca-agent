"""Call query_logs over HTTP, like the agent will. Start the server first.

uv run python scripts/try_mcp.py payments            errors of the last 15 minutes
uv run python scripts/try_mcp.py payments --all      all lines
"""
import asyncio
import sys
from datetime import datetime, timedelta, timezone

from mcp import Client


async def main():
    now = datetime.now(timezone.utc)
    async with Client("http://127.0.0.1:8010/mcp") as client:
        tools = await client.list_tools()
        print("tools:", [tool.name for tool in tools.tools])
        result = await client.call_tool("query_logs", {
            "service": sys.argv[1] if len(sys.argv) > 1 else "payments",
            "start": (now - timedelta(minutes=15)).isoformat(),
            "end": now.isoformat(),
            "errors_only": "--all" not in sys.argv,
            "limit": 5,
        })
        print(result.content[0].text)


asyncio.run(main())
