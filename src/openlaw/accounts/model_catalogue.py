"""The OpenRouter models a Mode B user may choose for their own key.

**Why the list is filtered rather than complete.** Every call in the answer
pipeline -- the answer, document analysis, query rewriting, the crisis
classifier -- asks for strict JSON-schema output, and the parsers fail
closed on anything else. A model that cannot produce it does not give a
worse answer; it gives none, in a way indistinguishable from OpenLaw being
broken. So only models that advertise both `structured_outputs` and
`response_format` are offered, and the bring-your-own-key adapter pins
OpenRouter to providers that honour them (`require_parameters`).

Measured on 2026-12-11: of 464 OpenRouter models, 400 qualify, and only 4 of
those are free. Paid ones start near $0.03 per million tokens, about a
hundredth of a cent per question -- which is why the list is sorted free
first and then by price, rather than hiding paid models.

**Two exclusions beyond the capability check:**

- Meta-routers (`openrouter/auto`, `openrouter/free`) pick a different model
  per request, so a capability they advertise is not a promise about the
  model that actually answers.
- Models whose context window cannot hold the prompt: retrieved law plus
  conversation history routinely runs to tens of thousands of tokens.

`supports_reasoning` is recorded because the request normally carries a
`reasoning` field, and with providers pinned, a model that does not accept
it would match no provider at all. The cheapest compatible model on the day
this was written, `mistralai/mistral-nemo`, is one such.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

#: OpenRouter's public model list. Needs no key.
OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"

#: Both must be present: `structured_outputs` is the strict-schema mode the
#: pipeline asks for, `response_format` is the parameter that carries it.
REQUIRED_PARAMETERS = frozenset({"structured_outputs", "response_format"})

#: Model ids under this prefix route to some other model per request.
META_ROUTER_PREFIX = "openrouter/"

#: Enough room for retrieved law, history and the answer. Below this a
#: request fails on length before the model reads a word.
MIN_CONTEXT_TOKENS = 32_000

#: How long a fetched catalogue is trusted. Prices and models change, but
#: not by the minute, and the list is fetched on a user's settings visit.
DEFAULT_TTL_SECONDS = 3_600

PER_MILLION = 1_000_000

#: Free models run through the real pipeline on the bring-your-own-key path
#: (retrieval over the live corpus, query rewrite, crisis classifier,
#: generation) on 2026-12-11, asking about punishment under s.138 of the
#: Negotiable Instruments Act:
#:
#:     meta/muse-ember-1.1:free           13.4s  5 validated claims, 3 sources
#:     nvidia/nemotron-3.5-super-vl:free  19.5s  2 validated claims, 3 sources
#:
#: Both stated the law correctly. Both also returned malformed JSON to the
#: query-rewrite step, which falls back to searching the original question --
#: answers still arrive, retrieval is a little less sharp. Advertising
#: `structured_outputs` is therefore necessary and not sufficient, which is
#: why "verified" is a measured list and not an inference.
#: `liquid/lfm-3-1.7b:free` could not be evaluated: rate-limited throughout.
VERIFIED_MODELS: frozenset[str] = frozenset(
    {"meta/muse-ember-1.1:free", "nvidia/nemotron-3.5-super-vl:free"}
)


class CatalogueUnavailable(RuntimeError):
    """OpenRouter's model list could not be fetched and none is cached."""


@dataclass(frozen=True)
class CatalogueModel:
    """One model a user may pick, with what the UI and adapter need."""

    id: str
    name: str
    prompt_per_million: float
    completion_per_million: float
    context_length: int
    supports_reasoning: bool

    @property
    def verified(self) -> bool:
        """Run through the real pipeline and seen to produce cited answers."""
        return self.id in VERIFIED_MODELS

    @property
    def is_free(self) -> bool:
        return self.prompt_per_million == 0 and self.completion_per_million == 0


def _entry(raw: Any) -> CatalogueModel | None:
    if not isinstance(raw, dict):
        return None
    try:
        model_id = str(raw["id"])
        params = set(raw.get("supported_parameters") or [])
        pricing = raw.get("pricing") or {}
        context = int(raw.get("context_length") or 0)
        prompt = float(pricing.get("prompt") or 0) * PER_MILLION
        completion = float(pricing.get("completion") or 0) * PER_MILLION
    except (KeyError, TypeError, ValueError):
        return None
    if (
        model_id.startswith(META_ROUTER_PREFIX)
        or not REQUIRED_PARAMETERS <= params
        or context < MIN_CONTEXT_TOKENS
        or prompt < 0
        or completion < 0
    ):
        return None
    return CatalogueModel(
        id=model_id,
        name=str(raw.get("name") or model_id),
        prompt_per_million=prompt,
        completion_per_million=completion,
        context_length=context,
        supports_reasoning="reasoning" in params,
    )


def parse_catalogue(payload: dict[str, Any]) -> tuple[CatalogueModel, ...]:
    """Return the eligible models in `payload`, free first, then cheapest.

    A malformed entry is skipped rather than failing the whole list: one odd
    model should not leave every user with nothing to choose from.
    """
    models = [m for m in (_entry(raw) for raw in payload.get("data") or []) if m]
    return tuple(
        sorted(
            models,
            # Verified free models first, then other free ones, then paid by
            # price: the best known-good choice leads the list.
            key=lambda m: (
                not m.is_free,
                not m.verified,
                m.prompt_per_million + m.completion_per_million,
                m.id,
            ),
        )
    )


class ModelCatalogue:
    """A cached view of the eligible models, tolerant of OpenRouter outages.

    A failed refresh keeps serving the last good list: a user saving their
    key while OpenRouter's list endpoint hiccups should not be refused over a
    list that was correct an hour ago. Only with nothing cached at all does a
    failure surface, as `CatalogueUnavailable`.
    """

    def __init__(
        self,
        fetch: Callable[[], dict[str, Any]],
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fetch = fetch
        self._ttl = ttl_seconds
        self._clock = clock
        self._models: tuple[CatalogueModel, ...] | None = None
        self._fetched_at = 0.0

    def models(self) -> tuple[CatalogueModel, ...]:
        fresh = (
            self._models is not None
            and self._clock() - self._fetched_at < self._ttl
        )
        if fresh:
            return self._models  # type: ignore[return-value]
        try:
            self._models = parse_catalogue(self._fetch())
            self._fetched_at = self._clock()
        except Exception as error:  # noqa: BLE001 -- any failure falls back to the cache
            logger.warning("openrouter model list unavailable. error_type=%s", type(error).__name__)
            if self._models is None:
                raise CatalogueUnavailable("could not fetch OpenRouter's model list") from None
        return self._models

    def get(self, model_id: str) -> CatalogueModel | None:
        return next((m for m in self.models() if m.id == model_id), None)


def fetch_openrouter_models() -> dict[str, Any]:
    """Fetch OpenRouter's public model list. No key is sent: none is needed,
    and none should travel where it is not needed."""
    import httpx

    response = httpx.get(OPENROUTER_MODELS_URL, timeout=15.0)
    response.raise_for_status()
    return response.json()
