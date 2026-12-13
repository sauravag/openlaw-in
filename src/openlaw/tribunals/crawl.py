"""The polite fetcher every tribunal crawler goes through.

Enforces, in code, the crawler rules of
`docs/superpowers/plans/2026-12-13-tribunals.md` section 3, so that no forum
module can forget one:

- **Honest.** One fixed user agent naming OpenLaw. It never pretends to be a
  browser; the upstream scrapers this work learned from do, and we do not.
- **Polite.** One request at a time per host, at least `MIN_INTERVAL_SECONDS`
  apart. Different hosts do not wait on each other.
- **Stop, never evade.** A 401, 403 or 429, or a page that is a challenge (a
  CAPTCHA, a "checking your browser" interstitial), raises `HostBlocked` and
  marks the host blocked for the rest of the run: it is not asked again, and
  nothing here rotates identities or retries around a block.
- **Transient failures back off.** A 5xx or a timeout is retried a few times
  with growing waits, then raised. Government servers go down; hammering
  them while they recover is the opposite of polite.

The clock and sleep are injectable so the rules are tested without waiting.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

USER_AGENT = "OpenLaw-research/0.1 (+https://github.com/sauravag/openlaw-in)"

#: Minimum gap between two requests to the same host.
MIN_INTERVAL_SECONDS = 2.0

#: Attempts for a transient failure (5xx, timeout), and the first back-off.
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = 10.0

REQUEST_TIMEOUT_SECONDS = 60.0

#: Statuses that mean "you are not welcome": stop, do not retry.
BLOCK_STATUSES = frozenset({401, 403, 429})

#: Markers of a challenge page served with a 200. Checked only on HTML, and
#: only in the first part of the body, where an interstitial announces itself.
_CHALLENGE = re.compile(
    rb"captcha|cf-chl|just a moment|checking your browser|verify you are human|access denied",
    re.IGNORECASE,
)
_CHALLENGE_SCAN_BYTES = 8192


class HostBlocked(RuntimeError):
    """The host refused us. The crawl must stop for this host and report it."""

    def __init__(self, host: str, reason: str) -> None:
        super().__init__(f"{host} blocked the crawler: {reason}")
        self.host = host
        self.reason = reason


class PoliteClient:
    """An httpx client that cannot be impolite."""

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = httpx.Client(
            transport=transport,
            headers={"User-Agent": USER_AGENT},
            timeout=REQUEST_TIMEOUT_SECONDS,
            follow_redirects=True,
        )
        self._clock = clock
        self._sleep = sleep
        self._last_request: dict[str, float] = {}
        self._blocked: dict[str, str] = {}

    def get(self, url: str) -> httpx.Response:
        return self._request("GET", url)

    def post_form(self, url: str, fields: dict[str, Any]) -> httpx.Response:
        """POST as multipart/form-data, which is what the DRT API expects."""
        return self._request("POST", url, files={k: (None, str(v)) for k, v in fields.items()})

    def close(self) -> None:
        self._client.close()

    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        host = urlparse(url).hostname or ""
        if host in self._blocked:
            raise HostBlocked(host, self._blocked[host])

        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._wait_turn(host)
            try:
                response = self._client.request(method, url, **kwargs)
            except httpx.TransportError as error:
                if attempt == MAX_ATTEMPTS:
                    raise
                self._back_off(host, attempt, type(error).__name__)
                continue

            self._refuse_if_blocked(host, response)
            if response.status_code >= 500 and attempt < MAX_ATTEMPTS:
                self._back_off(host, attempt, f"HTTP {response.status_code}")
                continue
            response.raise_for_status()
            return response
        raise AssertionError("unreachable")  # the loop always returns or raises

    def _wait_turn(self, host: str) -> None:
        last = self._last_request.get(host)
        if last is not None:
            wait = MIN_INTERVAL_SECONDS - (self._clock() - last)
            if wait > 0:
                self._sleep(wait)
        self._last_request[host] = self._clock()

    def _back_off(self, host: str, attempt: int, reason: str) -> None:
        delay = BACKOFF_SECONDS * attempt
        logger.warning("transient failure; backing off. host=%s reason=%s wait=%.0fs", host, reason, delay)
        self._sleep(delay)

    def _refuse_if_blocked(self, host: str, response: httpx.Response) -> None:
        reason = None
        if response.status_code in BLOCK_STATUSES:
            reason = f"HTTP {response.status_code}"
        elif "html" in response.headers.get("content-type", "") and _CHALLENGE.search(
            response.content[:_CHALLENGE_SCAN_BYTES]
        ):
            reason = "challenge page"
        if reason is not None:
            self._blocked[host] = reason
            logger.error("host blocked the crawler; stopping it. host=%s reason=%s", host, reason)
            raise HostBlocked(host, reason)
