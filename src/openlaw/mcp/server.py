"""The MCP server: three read-only tools over Streamable HTTP.

**Why every tool is annotated read-only.** The consuming workspace treats a
tool missing `readOnlyHint`, or carrying `destructiveHint`, as a write and
asks the user to approve it on every single turn. Nothing here writes
anything -- these are three reads against a vector database -- so the
annotations are not a formality, they are the difference between a usable
research tool and a consent prompt between every question.

**Why the embedder is built once.** `voyage-4-nano` takes a couple of
seconds to load and must be the same model that embedded the corpus: a
mismatched query embedder raises no error and returns confidently ranked
wrong law, measured at 15% top-1. It is loaded at startup, before the first
request, and shared.

**Why the auth middleware is raw ASGI.** Streamable HTTP is a streaming
transport. Starlette's `BaseHTTPMiddleware` buffers, which would break the
session stream, so the Bearer check is a plain ASGI wrapper that inspects
headers and otherwise gets out of the way.
"""

from __future__ import annotations

import hmac
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from openlaw.config import Settings
from openlaw.mcp.schemas import DocumentPayload, JurisdictionList, SearchHit
from openlaw.mcp.service import (
    DocumentNotFoundError,
    UnknownStateError,
    get_document,
    list_indian_jurisdictions,
    search_indian_law,
)
from openlaw.retrieval.factory import build_query_embedder

logger = logging.getLogger(__name__)

#: Every tool here reads. None of them writes, and asking twice for the same
#: thing returns the same thing.
READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True
)

#: Hosts the transport will answer to. DNS-rebinding protection is on by
#: default with an empty allowlist, which would reject the consumer's
#: `Host: openlaw-mcp:8001` outright -- a failure that looks like the server
#: being down rather than a policy refusing it.
DEFAULT_ALLOWED_HOSTS: tuple[str, ...] = (
    "openlaw-mcp:8001",
    "openlaw-mcp",
    "127.0.0.1:8001",
    "localhost:8001",
)


class BearerAuthMiddleware:
    """Require `Authorization: Bearer <token>` on the MCP path.

    Fails closed: when a token is configured, a request without a matching
    one is refused before it reaches a tool. Compared with
    `hmac.compare_digest` so a wrong token takes the same time as a right
    one. `/health` is deliberately exempt so a container healthcheck does not
    need the secret.
    """

    def __init__(self, app: Any, token: str | None, protected_path: str) -> None:
        self.app = app
        self.token = token
        self.protected_path = protected_path

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or not self.token:
            await self.app(scope, receive, send)
            return
        if not scope.get("path", "").startswith(self.protected_path):
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v for k, v in scope.get("headers", [])}
        provided = headers.get("authorization", b"").decode("latin-1")
        expected = f"Bearer {self.token}"
        if not hmac.compare_digest(provided, expected):
            logger.warning("mcp request refused: bad or missing bearer token")
            response = JSONResponse({"error": "unauthorized"}, status_code=401)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def build_server(settings: Settings, client: httpx.Client, embedder: Any) -> MCPServer:
    """Wire the three tools onto an `MCPServer`.

    `client` and `embedder` are passed in rather than built here so tests can
    drive the tools without loading a model or opening a socket.
    """
    server = MCPServer(
        name="openlaw-in",
        instructions=(
            "Indian primary law: central and state statutes, Supreme Court "
            "judgments, and the judgments of 25 High Courts. Search first, "
            "then call get_document with a hit's source and source_id to read "
            "a whole judgment or provision before relying on it. Scope a "
            "question to a state when the answer depends on state law or on "
            "a High Court's authority."
        ),
    )

    @server.tool(
        name="search_indian_law",
        description=(
            "Search Indian statutes and judgments. Returns ranked hits, each "
            "with the source and source_id needed to read it in full via "
            "get_document. Pass `state` (e.g. 'tamil-nadu') to include the "
            "High Courts whose writ runs there; without it the search covers "
            "central statutes and the Supreme Court only."
        ),
        annotations=READ_ONLY,
    )
    def search_indian_law_tool(
        query: str,
        state: str | None = None,
        limit: int | None = None,
        statute_floor: int | None = None,
    ) -> list[SearchHit]:
        try:
            return list(
                search_indian_law(
                    client, embedder, settings, query, state, limit, statute_floor
                )
            )
        except UnknownStateError as error:
            raise ValueError(str(error)) from error

    @server.tool(
        name="get_document",
        description=(
            "Read a whole statutory provision or judgment. For case law this "
            "assembles every chunk of the judgment in order, so the facts, "
            "reasoning and holding can be read and quoted verbatim rather "
            "than inferred from a search snippet."
        ),
        annotations=READ_ONLY,
    )
    def get_document_tool(source: str, source_id: str) -> DocumentPayload:
        try:
            return get_document(client, settings, source, source_id)
        except DocumentNotFoundError as error:
            raise ValueError(str(error)) from error

    @server.tool(
        name="list_indian_jurisdictions",
        description=(
            "List the state values search_indian_law accepts, and the High "
            "Courts in the corpus. Call this before guessing a state name: "
            "an unrecognised one is refused rather than silently searched "
            "nationwide."
        ),
        annotations=READ_ONLY,
    )
    def list_indian_jurisdictions_tool() -> JurisdictionList:
        return list_indian_jurisdictions()

    return server


async def _health(_request: Request) -> Response:
    return JSONResponse({"status": "ok"})


def build_app(settings: Settings) -> Starlette:
    """Build the ASGI app: MCP at `/mcp`, liveness at `/health`.

    The embedder and HTTP client are created here, once, and the client is
    closed on shutdown.
    """
    client = httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0))
    embedder = build_query_embedder(settings)
    logger.info("query embedder loaded. backend=%s", settings.query_embedder_backend)

    server = build_server(settings, client, embedder)
    app = server.streamable_http_app(
        streamable_http_path="/mcp",
        transport_security=TransportSecuritySettings(
            allowed_hosts=list(DEFAULT_ALLOWED_HOSTS),
            allowed_origins=[f"http://{host}" for host in DEFAULT_ALLOWED_HOSTS],
        ),
    )
    app.router.routes.append(Route("/health", _health, methods=["GET"]))

    # Starlette 1.x removed startup/shutdown events, so the client is closed
    # by wrapping the lifespan the MCP SDK already installed rather than
    # replacing it -- that inner context runs the session manager, and
    # dropping it would leave the transport without one.
    inner_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(scoped_app: Any) -> AsyncIterator[None]:
        async with inner_lifespan(scoped_app):
            yield
        client.close()

    app.router.lifespan_context = lifespan
    app.add_middleware(BearerAuthMiddleware, token=settings.mcp_auth_token, protected_path="/mcp")
    if settings.mcp_auth_token:
        logger.info("mcp bearer auth enabled")
    else:
        logger.warning(
            "mcp bearer auth DISABLED -- only safe on a private network. "
            "Set OPENLAW_MCP_AUTH_TOKEN to require one."
        )
    return app
