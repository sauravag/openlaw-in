"""The polite fetcher: the crawler rules of the tribunal plan, enforced in code.

docs/superpowers/plans/2026-12-13-tribunals.md, section 3: one request at a
time per host, at least two seconds apart, an honest user agent, and on a
block -- 403, 429, or a challenge page -- stop. Never retry past a block.
"""

from __future__ import annotations

import httpx
import pytest

from openlaw.tribunals.crawl import (
    MIN_INTERVAL_SECONDS,
    USER_AGENT,
    HostBlocked,
    PoliteClient,
)


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def _client(handler, clock: _Clock | None = None) -> tuple[PoliteClient, _Clock]:
    clock = clock or _Clock()
    transport = httpx.MockTransport(handler)
    return PoliteClient(transport=transport, clock=clock.time, sleep=clock.sleep), clock


def test_it_says_who_it_is() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["user-agent"])
        return httpx.Response(200, json=[])

    client, _ = _client(handler)
    client.post_form("https://drt.gov.in/drtapi/x", {})

    assert seen == [USER_AGENT]
    assert "OpenLaw" in USER_AGENT and "Mozilla" not in USER_AGENT, "never pretend to be a browser"


def test_requests_to_one_host_are_spaced_out() -> None:
    client, clock = _client(lambda r: httpx.Response(200, json=[]))

    for _ in range(3):
        client.post_form("https://drt.gov.in/drtapi/x", {})

    assert clock.slept == [MIN_INTERVAL_SECONDS, MIN_INTERVAL_SECONDS]
    assert MIN_INTERVAL_SECONDS >= 2.0


def test_different_hosts_do_not_wait_on_each_other() -> None:
    client, clock = _client(lambda r: httpx.Response(200, content=b"%PDF-1.7"))

    client.get("https://drt.gov.in/a")
    client.get("https://cis.drt.gov.in/b")

    assert clock.slept == []


@pytest.mark.parametrize("status", [403, 429])
def test_a_block_stops_the_host_and_is_never_retried(status: int) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(status)

    client, _ = _client(handler)

    with pytest.raises(HostBlocked):
        client.get("https://drt.gov.in/a")
    with pytest.raises(HostBlocked):
        client.get("https://drt.gov.in/b")

    assert len(calls) == 1, "after a block, that host is not asked again"


def test_a_challenge_page_is_a_block() -> None:
    page = b"<html><title>Just a moment...</title><div class='g-recaptcha'></div></html>"
    client, _ = _client(lambda r: httpx.Response(200, content=page, headers={"content-type": "text/html"}))

    with pytest.raises(HostBlocked):
        client.get("https://cis.drt.gov.in/x")


def test_a_transient_server_error_is_retried_with_backoff() -> None:
    responses = iter([httpx.Response(503), httpx.Response(200, content=b"%PDF-1.7")])
    client, clock = _client(lambda r: next(responses))

    response = client.get("https://cis.drt.gov.in/x")

    assert response.content == b"%PDF-1.7"
    assert max(clock.slept) > MIN_INTERVAL_SECONDS, "backs off, not hammers"


def test_a_server_that_stays_down_gives_up() -> None:
    client, _ = _client(lambda r: httpx.Response(503))

    with pytest.raises(httpx.HTTPStatusError):
        client.get("https://cis.drt.gov.in/x")
