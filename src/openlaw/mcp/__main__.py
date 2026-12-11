"""Run the MCP server: `python -m openlaw.mcp`."""

from __future__ import annotations

import logging

import uvicorn

from openlaw.config import get_settings
from openlaw.mcp.server import build_app


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    settings = get_settings()
    uvicorn.run(
        build_app(settings),
        host=settings.mcp_host,
        port=settings.mcp_port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
