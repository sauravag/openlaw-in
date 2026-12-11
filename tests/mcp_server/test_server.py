"""The server's two contracts: read-only annotations, and fail-closed auth.

**Annotations.** The consuming workspace treats a tool missing
`readOnlyHint`, or carrying `destructiveHint`, as a write and asks the user
to approve it every single turn. These are three reads against a vector
database, so losing an annotation turns a research tool into a consent
prompt between every question -- a failure nobody would call a bug, and
everybody would stop using.

**Auth.** When a token is configured, a request without a matching one must
be refused before it reaches a tool, and `/health` must still answer so a
container healthcheck does not need the secret.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from openlaw.config import Settings
from openlaw.mcp.server import DEFAULT_ALLOWED_HOSTS, BearerAuthMiddleware, build_server

EXPECTED_TOOLS = {"search_indian_law", "get_document", "list_indian_jurisdictions"}


def _settings(**overrides: Any) -> Settings:
    return Settings(
        vaquill_root="/tmp/v",
        kanoongpt_root="/tmp/k",
        qdrant_url="http://qdrant:6333",
        **overrides,
    )


def _tools() -> list[Any]:
    server = build_server(_settings(), client=object(), embedder=object())
    return asyncio.run(server.list_tools())


class TestToolRegistration:
    def test_all_three_tools_are_registered(self) -> None:
        assert {tool.name for tool in _tools()} == EXPECTED_TOOLS

    def test_every_tool_is_annotated_read_only_and_non_destructive(self) -> None:
        for tool in _tools():
            assert tool.annotations is not None, f"{tool.name} has no annotations"
            assert tool.annotations.read_only_hint is True, tool.name
            assert tool.annotations.destructive_hint is False, tool.name

    def test_every_tool_describes_itself(self) -> None:
        # The model chooses between these from the description alone.
        for tool in _tools():
            assert tool.description and len(tool.description) > 40, tool.name


class _Recorder:
    """A minimal ASGI app that records whether it was reached."""

    def __init__(self) -> None:
        self.reached = False

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        self.reached = True
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


def _call(middleware: BearerAuthMiddleware, path: str, auth: str | None) -> int:
    headers = [(b"authorization", auth.encode())] if auth else []
    scope = {"type": "http", "path": path, "headers": headers}
    sent: list[dict[str, Any]] = []

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b""}

    asyncio.run(middleware(scope, receive, send))
    return next(m["status"] for m in sent if m["type"] == "http.response.start")


class TestBearerAuth:
    def test_a_correct_token_is_let_through(self) -> None:
        app = _Recorder()
        middleware = BearerAuthMiddleware(app, token="s3cret", protected_path="/mcp")

        assert _call(middleware, "/mcp", "Bearer s3cret") == 200
        assert app.reached is True

    def test_a_wrong_token_never_reaches_a_tool(self) -> None:
        app = _Recorder()
        middleware = BearerAuthMiddleware(app, token="s3cret", protected_path="/mcp")

        assert _call(middleware, "/mcp", "Bearer wrong") == 401
        assert app.reached is False, "the request was refused before the tool"

    def test_a_missing_header_is_refused(self) -> None:
        app = _Recorder()
        middleware = BearerAuthMiddleware(app, token="s3cret", protected_path="/mcp")

        assert _call(middleware, "/mcp", None) == 401
        assert app.reached is False

    @pytest.mark.parametrize("auth", ["s3cret", "bearer s3cret", "Bearer  s3cret"])
    def test_a_malformed_authorization_header_is_refused(self, auth: str) -> None:
        # Exact match only: the scheme is part of the credential.
        middleware = BearerAuthMiddleware(_Recorder(), token="s3cret", protected_path="/mcp")

        assert _call(middleware, "/mcp", auth) == 401

    def test_health_answers_without_a_token(self) -> None:
        """A container healthcheck must not need the secret."""
        app = _Recorder()
        middleware = BearerAuthMiddleware(app, token="s3cret", protected_path="/mcp")

        assert _call(middleware, "/health", None) == 200
        assert app.reached is True

    def test_with_no_token_configured_everything_passes(self) -> None:
        # Mode for a private Docker network; `build_app` logs a warning.
        app = _Recorder()
        middleware = BearerAuthMiddleware(app, token=None, protected_path="/mcp")

        assert _call(middleware, "/mcp", None) == 200
        assert app.reached is True


class TestTransportHosts:
    def test_the_docker_service_name_is_allowed(self) -> None:
        """DNS-rebinding protection defaults to an empty allowlist, which
        would reject the consumer's `Host: openlaw-mcp:8001` outright -- a
        refusal that looks exactly like the server being down."""
        assert "openlaw-mcp:8001" in DEFAULT_ALLOWED_HOSTS

    def test_loopback_is_allowed_for_host_side_testing(self) -> None:
        assert "127.0.0.1:8001" in DEFAULT_ALLOWED_HOSTS
