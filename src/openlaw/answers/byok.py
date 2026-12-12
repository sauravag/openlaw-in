"""The model calls for a question asked on the user's own OpenRouter key.

Mode B gives each signed-in user a fixed number of free questions on the
operator's key. Past them, a question runs entirely on the user's key and
their chosen model -- query rewrite, the answer, and the crisis classifier --
so that the operator pays nothing for it. (During the free questions the
classifier runs on the operator's key like everything else; it moves with
the bill.) The free, deterministic regex crisis check runs first either way
and needs no key at all.

**Why the adapter is wrapped.** OpenRouter refusing the user's key is not an
OpenLaw failure, and must not read like one: "something went wrong" after a
revoked key, an empty balance or a rate-limited free model sends people
looking for a bug here, when the fix is in their own settings. The wrapper
names those refusals as `ProviderKeyError`, and only those: the retriever
talks to Qdrant over HTTP too, so the translation lives on this adapter
rather than at the route, where a Qdrant failure could be misattributed to
somebody's key.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

import httpx

from openlaw.answers.models import Completion, LLMAdapter, ModelRegistry, ModelRole
from openlaw.answers.openrouter_client import DEFAULT_TIMEOUT_SECONDS, OpenRouterAdapter

#: OpenRouter statuses that are about the user's account, not an outage.
#: 401/403: the key is wrong or revoked. 402: out of credit. 429: the chosen
#: model is rate-limited -- free models are, sharply.
_STATUS_KINDS: dict[int, str] = {
    401: "rejected",
    403: "rejected",
    402: "no_credit",
    429: "rate_limited",
}

_shared_client: httpx.Client | None = None
_shared_client_lock = threading.Lock()


def _client() -> httpx.Client:
    """One pooled client for every user's adapter.

    Building an adapter per question would otherwise open a client per
    question and never close it. Sharing is safe because `OpenRouterAdapter`
    holds each user's `Authorization` header itself, not on the client.
    """
    global _shared_client
    with _shared_client_lock:
        if _shared_client is None:
            _shared_client = httpx.Client(timeout=DEFAULT_TIMEOUT_SECONDS)
        return _shared_client


class ProviderKeyError(RuntimeError):
    """OpenRouter refused the user's key: `rejected`, `no_credit` or
    `rate_limited`. Carries only the kind -- never the key, never the
    upstream message, which can echo request details."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


@dataclass(frozen=True)
class LLMChoice:
    """Who answers a question: an adapter and the model each role uses."""

    adapter: LLMAdapter
    registry: ModelRegistry


class _UserKeyAdapter:
    """Delegates to OpenRouter, naming the user's account failures."""

    def __init__(self, inner: OpenRouterAdapter) -> None:
        self._inner = inner

    def complete(
        self,
        model: str,
        system: str,
        messages: list[dict[str, Any]],
        output_schema: dict[str, Any] | None,
        max_tokens: int,
    ) -> Completion:
        try:
            return self._inner.complete(model, system, messages, output_schema, max_tokens)
        except httpx.HTTPStatusError as error:
            kind = _STATUS_KINDS.get(error.response.status_code)
            if kind is None:
                raise
            # `from None`: the original error holds the request, and the
            # request holds the user's Authorization header.
            raise ProviderKeyError(kind) from None


def build_user_llm(
    api_key: str,
    model: str,
    supports_reasoning: bool,
    client: Any = None,
) -> LLMChoice:
    """Return the `LLMChoice` for a question on the user's own key.

    Every role uses their one model: they chose it, they pay for it, and the
    catalogue only offers models that can do the strict structured output
    every role needs. Providers are pinned to ones honouring every parameter
    sent, and `reasoning` is left off for a model that rejects it -- without
    that, the cheapest compatible model would match no provider at all.
    """
    inner = OpenRouterAdapter(
        api_key,
        client=client if client is not None else _client(),
        send_reasoning=supports_reasoning,
        require_parameters=True,
    )
    registry = ModelRegistry({role: model for role in ModelRole})
    return LLMChoice(adapter=_UserKeyAdapter(inner), registry=registry)
