"""Which OpenRouter models a user may pick, and why the list is short.

Every call in the answer pipeline -- the answer itself, document analysis,
query rewriting, the crisis classifier -- requires strict JSON-schema output.
A model that cannot do it does not produce a worse answer; it produces no
answer, in a way that looks like OpenLaw is broken. So the catalogue offers
only models that support structured outputs, and records the one other
capability the request depends on.

Measured on 2026-12-11: of 464 OpenRouter models, 400 support structured
outputs and only 4 of those are free. Paid ones start near $0.03 per million
tokens -- roughly a hundredth of a cent per question.
"""

from __future__ import annotations

import pytest

from openlaw.accounts.model_catalogue import (
    MIN_CONTEXT_TOKENS,
    CatalogueUnavailable,
    ModelCatalogue,
    parse_catalogue,
)


def _model(
    mid: str,
    prompt: str = "0",
    completion: str = "0",
    params: tuple[str, ...] = ("structured_outputs", "response_format", "reasoning"),
    context: int = 128_000,
) -> dict:
    return {
        "id": mid,
        "name": mid.title(),
        "pricing": {"prompt": prompt, "completion": completion},
        "supported_parameters": list(params),
        "context_length": context,
    }


class TestFiltering:
    def test_only_models_with_strict_structured_output_are_offered(self) -> None:
        models = parse_catalogue({"data": [
            _model("good/one"),
            _model("no/schema", params=("response_format",)),
            _model("no/format", params=("structured_outputs",)),
        ]})

        assert [m.id for m in models] == ["good/one"]

    def test_meta_routers_are_excluded(self) -> None:
        # `openrouter/free` and `openrouter/auto` pick a different model per
        # request, so a capability they advertise is not a promise about the
        # model that actually answers.
        models = parse_catalogue({"data": [_model("openrouter/free"), _model("real/model")]})

        assert [m.id for m in models] == ["real/model"]

    def test_models_too_small_to_hold_the_prompt_are_excluded(self) -> None:
        models = parse_catalogue({"data": [
            _model("tiny/ctx", context=MIN_CONTEXT_TOKENS - 1),
            _model("enough/ctx", context=MIN_CONTEXT_TOKENS),
        ]})

        assert [m.id for m in models] == ["enough/ctx"]

    def test_free_models_come_first_then_cheapest(self) -> None:
        models = parse_catalogue({"data": [
            _model("pricey/x", prompt="0.000002", completion="0.000004"),
            _model("free/y"),
            _model("cheap/z", prompt="0.00000003", completion="0.00000003"),
        ]})

        assert [m.id for m in models] == ["free/y", "cheap/z", "pricey/x"]
        assert models[0].is_free and not models[1].is_free

    def test_prices_are_reported_per_million_tokens(self) -> None:
        (model,) = parse_catalogue(
            {"data": [_model("m/x", prompt="0.00000003", completion="0.00000006")]}
        )

        assert model.prompt_per_million == pytest.approx(0.03)
        assert model.completion_per_million == pytest.approx(0.06)

    def test_reasoning_support_is_recorded(self) -> None:
        # `mistralai/mistral-nemo` -- the cheapest compatible model on the
        # day this was written -- does not accept `reasoning`. Sending it with
        # providers pinned to supported parameters would fail every request.
        models = parse_catalogue({"data": [
            _model("with/reasoning"),
            _model("without/reasoning", params=("structured_outputs", "response_format")),
        ]})

        by_id = {m.id: m for m in models}
        assert by_id["with/reasoning"].supports_reasoning is True
        assert by_id["without/reasoning"].supports_reasoning is False

    def test_malformed_entries_are_skipped_not_fatal(self) -> None:
        models = parse_catalogue({"data": [
            {"id": "broken"},
            _model("fine/model"),
            "not even a dict",
        ]})

        assert [m.id for m in models] == ["fine/model"]


class _Fetch:
    def __init__(self, payloads: list) -> None:
        self.payloads, self.calls = list(payloads), 0

    def __call__(self) -> dict:
        self.calls += 1
        item = self.payloads.pop(0) if self.payloads else self.payloads_last
        self.payloads_last = item
        if isinstance(item, Exception):
            raise item
        return item


class TestCaching:
    def test_one_fetch_serves_repeated_lookups(self) -> None:
        fetch = _Fetch([{"data": [_model("a/b")]}])
        catalogue = ModelCatalogue(fetch, ttl_seconds=3600, clock=lambda: 0)

        catalogue.models()
        catalogue.models()

        assert fetch.calls == 1

    def test_it_refreshes_after_the_ttl(self) -> None:
        now = [0.0]
        fetch = _Fetch([{"data": [_model("a/b")]}, {"data": [_model("c/d")]}])
        catalogue = ModelCatalogue(fetch, ttl_seconds=60, clock=lambda: now[0])

        catalogue.models()
        now[0] = 61
        refreshed = catalogue.models()

        assert [m.id for m in refreshed] == ["c/d"]

    def test_a_failed_refresh_keeps_serving_the_last_good_list(self) -> None:
        now = [0.0]
        fetch = _Fetch([{"data": [_model("a/b")]}, TimeoutError("down")])
        catalogue = ModelCatalogue(fetch, ttl_seconds=60, clock=lambda: now[0])
        catalogue.models()
        now[0] = 61

        assert [m.id for m in catalogue.models()] == ["a/b"]

    def test_with_nothing_cached_a_failure_says_so(self) -> None:
        catalogue = ModelCatalogue(_Fetch([TimeoutError("down")]), ttl_seconds=60)

        with pytest.raises(CatalogueUnavailable):
            catalogue.models()

    def test_lookup_by_id(self) -> None:
        catalogue = ModelCatalogue(_Fetch([{"data": [_model("a/b")]}]), ttl_seconds=60)

        assert catalogue.get("a/b").id == "a/b"
        assert catalogue.get("not/offered") is None


class TestVerified:
    def test_measured_models_are_marked_and_lead_the_free_list(self) -> None:
        models = parse_catalogue({"data": [
            _model("aaa/unmeasured:free"),
            _model("meta/muse-ember-1.1:free"),
        ]})

        assert [m.id for m in models] == ["meta/muse-ember-1.1:free", "aaa/unmeasured:free"]
        assert models[0].verified is True
        assert models[1].verified is False
