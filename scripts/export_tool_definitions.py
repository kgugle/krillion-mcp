"""Regenerate reviewable SDK tool definitions; does not start lifespan or sync."""

import asyncio
import json
from pathlib import Path

from krillion_mcp.config import Config
from krillion_mcp.server import create_server


async def main() -> None:
    tools = await create_server(Config.default()).list_tools()
    Path("examples/tool-definitions.json").write_text(
        json.dumps(
            [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in tools], indent=2
        )
        + "\n"
    )


if __name__ == "__main__":
    asyncio.run(main())
