"""Tests for the production composition root.

`QdrantGraphRetriever` is exercised with injected `search_fn`/`expand_fn`, per
the task brief -- no live Qdrant or Neo4j required. `build_answer_fn` and
`production_app` are exercised only up to the point where they would need a
real Anthropic key or the local `voyage-4-nano` model: those branches are
covered by fast, fully-mocked paths so this suite never loads the local
embedding model or makes a network call, matching every other test in this
project (see `tests/api/test_routes.py`'s module docstring).
"""

import logging
from pathlib import Path

from neo4j.exceptions import ServiceUnavailable
import pytest
from fastapi.testclient import TestClient

from sqlalchemy import create_engine

from openlaw.answers.models import Completion, ModelRegistry
from openlaw.api.deps import (
    QdrantGraphRetriever,
    build_llm_adapter,
    _describe_one_error,
    _require_database_reachable,
    _require_proxy_acknowledgement,
    build_answer_fn,
    build_conversation_answer_fn,
    build_expand_fn,
    production_app,
)
from openlaw.config import Settings, get_settings
from openlaw.retrieval.context import ChunkKind, RetrievedChunk


class _Embedder:
    def embed_query(self, text: str) -> list[float]:
        return [0.1] * 1024


def _chunk(chunk_id: str, score: float) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        text="text",
        source_url=f"https://x.gov.in/{chunk_id}",
        score=score,
        kind=ChunkKind.PROVISION,
    )


def test_retriever_returns_a_context_for_the_query() -> None:
    retriever = QdrantGraphRetriever(
        embedder=_Embedder(),
        search_fn=lambda vector: (_chunk("a", 0.9),),
        expand_fn=lambda chunk_ids: (),
    )
    context = retriever.retrieve("my landlord kept my deposit")

    assert context.query == "my landlord kept my deposit"
    assert context.chunk_ids == frozenset({"a"})


def test_retriever_merges_graph_expansion_into_the_context() -> None:
    retriever = QdrantGraphRetriever(
        embedder=_Embedder(),
        search_fn=lambda vector: (_chunk("a", 0.9),),
        expand_fn=lambda chunk_ids: (_chunk("b", 0.4),),
    )
    assert retriever.retrieve("q").chunk_ids == frozenset({"a", "b"})


def test_graph_expansion_never_displaces_a_directly_retrieved_chunk() -> None:
    retriever = QdrantGraphRetriever(
        embedder=_Embedder(),
        search_fn=lambda vector: (_chunk("a", 0.9),),
        expand_fn=lambda chunk_ids: (_chunk("a", 0.1),),
    )
    context = retriever.retrieve("q")

    assert len(context.chunks) == 1
    assert context.chunks[0].score == 0.9


def test_expansion_is_asked_only_about_retrieved_chunks() -> None:
    seen: list[list[str]] = []

    def expand(chunk_ids: list[str]) -> tuple[RetrievedChunk, ...]:
        seen.append(list(chunk_ids))
        return ()

    QdrantGraphRetriever(
        embedder=_Embedder(),
        search_fn=lambda vector: (_chunk("a", 0.9),),
        expand_fn=expand,
    ).retrieve("q")

    assert seen == [["a"]]


def test_empty_search_yields_an_empty_context() -> None:
    retriever = QdrantGraphRetriever(
        embedder=_Embedder(),
        search_fn=lambda vector: (),
        expand_fn=lambda chunk_ids: (),
    )
    assert retriever.retrieve("q").chunks == ()


def _settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "vaquill_root": "/tmp/v",
        "kanoongpt_root": "/tmp/k",
    }
    return Settings(**{**defaults, **overrides})


def test_build_expand_fn_is_a_noop_when_graph_expansion_is_disabled() -> None:
    """Binding decision (Plan 3 T3, measured): expansion stays off the
    request path by default. `QdrantGraphRetriever` always calls `expand_fn`
    unconditionally, so honouring the default has to happen here."""
    expand = build_expand_fn(_settings(graph_expansion_enabled=False))

    assert expand(["a", "b"]) == ()


def test_build_expand_fn_returns_empty_for_no_chunk_ids_without_a_driver(
    monkeypatch,
) -> None:
    """Expansion enabled, but nothing was retrieved -- must not touch Neo4j
    at all for an empty `chunk_ids` (see `openlaw.graph.queries.expand_chunks`'s
    own no-op-on-empty-input contract, exercised here at the wiring layer)."""

    def _boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("must not open a driver for an empty expansion")

    monkeypatch.setattr("openlaw.api.deps.graph_driver", _boom)
    expand = build_expand_fn(_settings(graph_expansion_enabled=True))

    assert expand([]) == ()


def test_build_expand_fn_resolves_rows_into_citable_chunks(monkeypatch) -> None:
    from contextlib import contextmanager

    @contextmanager
    def _fake_driver(settings: Settings):
        yield object()

    def _fake_expand_chunks(
        driver: object, chunk_ids: list[str], limit: int
    ) -> list[dict]:
        assert chunk_ids == ["a"]
        assert limit == 20
        return [
            {"id": "j1", "label": "Judgment", "source_url": "https://x.gov.in/j1"},
            {"id": "s1", "label": "Section", "source_url": "https://x.gov.in/s1"},
            # Dropped: no source_url.
            {"id": "s2", "label": "Section", "source_url": None},
        ]

    monkeypatch.setattr("openlaw.api.deps.graph_driver", _fake_driver)
    monkeypatch.setattr("openlaw.api.deps.expand_chunks", _fake_expand_chunks)

    expand = build_expand_fn(_settings(graph_expansion_enabled=True))
    resolved = expand(["a"])

    assert {chunk.chunk_id for chunk in resolved} == {"j1", "s1"}
    by_id = {chunk.chunk_id: chunk for chunk in resolved}
    assert by_id["j1"].kind == ChunkKind.JUDGMENT
    assert by_id["s1"].kind == ChunkKind.PROVISION


# --- Task 5 review, H3: the reverse-proxy trust decision must be explicit -


def test_require_proxy_acknowledgement_rejects_the_ambiguous_default() -> None:
    """Neither `trusted_proxy_ips` nor `no_reverse_proxy` set -- the exact
    state that silently collapses per-IP rate limiting and the anonymous
    quota the moment a proxy is added without anyone updating the setting."""
    with pytest.raises(RuntimeError, match="OPENLAW_NO_REVERSE_PROXY"):
        _require_proxy_acknowledgement(
            _settings(trusted_proxy_ips=(), no_reverse_proxy=False)
        )


def test_require_proxy_acknowledgement_accepts_a_configured_proxy() -> None:
    _require_proxy_acknowledgement(
        _settings(trusted_proxy_ips=("172.18.0.1",), no_reverse_proxy=False)
    )


def test_require_proxy_acknowledgement_accepts_an_explicit_no_proxy() -> None:
    _require_proxy_acknowledgement(
        _settings(trusted_proxy_ips=(), no_reverse_proxy=True)
    )


# --- Task 5 review, M3: a bad database URL must fail at startup, not on the
# --- first authenticated request ------------------------------------------


def test_require_database_reachable_passes_for_a_reachable_database() -> None:
    engine = create_engine("sqlite://")
    _require_database_reachable(engine)  # must not raise


def test_require_database_reachable_fails_fast_with_no_credential_leak() -> None:
    """Connection refused (nothing listens on this port) -- must fail with a
    readable message, and that message must not include the password from
    the connection URL."""
    engine = create_engine(
        "postgresql+psycopg://openlaw:supersecret@localhost:1/nonexistent"
    )
    with pytest.raises(RuntimeError, match="cannot reach the configured database") as excinfo:
        _require_database_reachable(engine)
    assert "supersecret" not in str(excinfo.value)


def test_build_answer_fn_requires_an_anthropic_key() -> None:
    """Fails fast, before the (expensive) query embedder is ever built --
    see the startup-validation requirement in the task's binding
    requirements."""
    with pytest.raises(RuntimeError, match="OPENLAW_ANTHROPIC_API_KEY"):
        build_answer_fn(_settings(anthropic_api_key=None))


def test_build_answer_fn_never_loads_a_real_embedder_before_the_key_check(
    monkeypatch,
) -> None:
    """The Anthropic-key check must run before `build_query_embedder` --
    otherwise a missing key would only surface after a ~2.5s local model
    load (or a Voyage API construction). Proven here by patching the
    embedder factory to explode if it is ever reached."""

    def _boom(settings: Settings) -> None:
        raise AssertionError("embedder must not be built before the key check")

    monkeypatch.setattr("openlaw.api.deps.build_query_embedder", _boom)

    with pytest.raises(RuntimeError, match="OPENLAW_ANTHROPIC_API_KEY"):
        build_answer_fn(_settings(anthropic_api_key=None))


def test_production_app_fails_fast_with_a_readable_message_when_config_is_missing(
    monkeypatch,
) -> None:
    """`Settings.vaquill_root`/`kanoongpt_root` have no defaults -- a bare
    `pydantic.ValidationError` would be a stack trace naming pydantic
    internals, not an environment variable an operator can act on."""
    for name in ("OPENLAW_VAQUILL_ROOT", "OPENLAW_KANOONGPT_ROOT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(Settings, "model_config", {**Settings.model_config, "env_file": None})
    get_settings.cache_clear()

    try:
        with pytest.raises(RuntimeError, match="OPENLAW_VAQUILL_ROOT"):
            production_app()
    finally:
        get_settings.cache_clear()


def test_production_app_fails_fast_with_a_readable_message_for_malformed_trusted_proxy_ips(
    monkeypatch,
) -> None:
    """A genuinely malformed (non-blank) `OPENLAW_TRUSTED_PROXY_IPS` value
    must still fail loudly and readably -- only the blank-value case (Task 5
    review, C1) is special-cased to the safe empty tuple. Raises
    `pydantic.ValidationError` (caught via `NoDecode` + the field validator,
    see `openlaw.config`), not `SettingsError`."""
    monkeypatch.setenv("OPENLAW_VAQUILL_ROOT", "/tmp/v")
    monkeypatch.setenv("OPENLAW_KANOONGPT_ROOT", "/tmp/k")
    monkeypatch.setenv("OPENLAW_TRUSTED_PROXY_IPS", "not-json")
    get_settings.cache_clear()

    try:
        with pytest.raises(RuntimeError, match="trusted_proxy_ips"):
            production_app()
    finally:
        monkeypatch.delenv("OPENLAW_TRUSTED_PROXY_IPS", raising=False)
        get_settings.cache_clear()


def test_production_app_fails_fast_with_a_readable_message_for_malformed_json_config(
    monkeypatch,
) -> None:
    """A field that still uses pydantic-settings' own JSON decoding (unlike
    `trusted_proxy_ips`, which now decodes itself -- see the test above)
    raises `pydantic_settings.exceptions.SettingsError`, not
    `pydantic.ValidationError` -- a different exception type that must be
    caught separately or it reaches the operator as a raw stack trace."""
    monkeypatch.setenv("OPENLAW_VAQUILL_ROOT", "/tmp/v")
    monkeypatch.setenv("OPENLAW_KANOONGPT_ROOT", "/tmp/k")
    monkeypatch.setenv("OPENLAW_MODEL_TRANSLATOR_OVERRIDES", "not-json")
    get_settings.cache_clear()

    try:
        with pytest.raises(RuntimeError, match="invalid configuration"):
            production_app()
    finally:
        monkeypatch.delenv("OPENLAW_MODEL_TRANSLATOR_OVERRIDES", raising=False)
        get_settings.cache_clear()


def test_production_app_refuses_to_start_with_no_proxy_decision_made(
    monkeypatch,
) -> None:
    """End-to-end: even with every other setting present and valid,
    `production_app()` still refuses to start while the reverse-proxy trust
    question is unanswered (Task 5 review, H3) -- and does so before the
    Anthropic key check or anything expensive, since it is unreachable via
    `.env.example`'s own (unconfigured) values otherwise."""
    monkeypatch.setenv("OPENLAW_VAQUILL_ROOT", "/tmp/v")
    monkeypatch.setenv("OPENLAW_KANOONGPT_ROOT", "/tmp/k")
    monkeypatch.setenv("OPENLAW_ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("OPENLAW_DATABASE_URL", "sqlite://")
    monkeypatch.delenv("OPENLAW_TRUSTED_PROXY_IPS", raising=False)
    monkeypatch.delenv("OPENLAW_NO_REVERSE_PROXY", raising=False)
    get_settings.cache_clear()

    try:
        with pytest.raises(RuntimeError, match="reverse-proxy trust is not configured"):
            production_app()
    finally:
        get_settings.cache_clear()


def test_build_search_fn_forwards_the_question_and_vector_to_search(
    monkeypatch,
) -> None:
    """The per-request `search_fn` closure -- see its docstring for why it
    cannot be built once alongside the embedder -- must actually forward the
    curried question, the vector `QdrantGraphRetriever` hands it, and the
    pool constants to `openlaw.retrieval.search.search_many`. With no
    rewrites the original question is the only query."""
    import openlaw.api.deps as deps_module

    seen: dict = {}

    def _fake_search_many(
        client, qdrant_url, queries, limit, statute_floor, max_chars, court_codes
    ):
        seen.update(
            client=client, qdrant_url=qdrant_url, queries=queries, limit=limit,
            statute_floor=statute_floor, max_chars=max_chars,
            court_codes=court_codes,
        )
        return ("sentinel",)

    monkeypatch.setattr(deps_module, "search_many", _fake_search_many)

    search_fn = deps_module._build_search_fn(
        "fake-client", _settings(qdrant_url="http://q:6333"),
        "my landlord kept my deposit", None,
    )
    result = search_fn([0.1, 0.2])

    assert result == ("sentinel",)
    assert seen == {
        "client": "fake-client",
        "qdrant_url": "http://q:6333",
        "queries": (("my landlord kept my deposit", [0.1, 0.2]),),
        "limit": deps_module.RETRIEVAL_LIMIT,
        "statute_floor": deps_module.STATUTE_FLOOR,
        "max_chars": deps_module.RETRIEVAL_MAX_CHARS,
        "court_codes": (),
    }


def test_build_search_fn_searches_the_original_question_and_every_rewrite(
    monkeypatch,
) -> None:
    """The ORIGINAL query keeps the raw question as its sparse text, exactly
    as before (the separate non-English sparse issue is out of scope and must
    not get worse); each rewrite is searched with its own text and vector."""
    import openlaw.api.deps as deps_module

    seen: dict = {}
    monkeypatch.setattr(
        deps_module, "search_many",
        lambda client, qdrant_url, queries, **kwargs: seen.update(queries=queries) or (),
    )

    search_fn = deps_module._build_search_fn(
        "c", _settings(), "मेरा तलाक का केस", None
    )
    search_fn([0.1], (("speedy disposal of divorce petition", [0.2]),))

    assert seen["queries"] == (
        ("मेरा तलाक का केस", [0.1]),
        ("speedy disposal of divorce petition", [0.2]),
    )


class _RecordingEmbedder:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def embed_query(self, text: str) -> list[float]:
        self.texts.append(text)
        return [float(len(self.texts))]


def test_the_retriever_rewrites_the_english_query_and_searches_every_rewrite() -> None:
    embedder = _RecordingEmbedder()
    calls: list[tuple] = []
    asked: list[str] = []

    def _search(vector, rewrites=()):
        calls.append((vector, rewrites))
        return (_chunk("s21B", 0.9),)

    def _rewrite(english_query: str) -> tuple[str, ...]:
        asked.append(english_query)
        return ("speedy disposal of divorce petition", "limit on adjournments")

    retriever = QdrantGraphRetriever(
        embedder=embedder, search_fn=_search, expand_fn=lambda ids: (), rewrite_fn=_rewrite
    )
    context = retriever.retrieve("my divorce case is stuck")

    assert asked == ["my divorce case is stuck"]
    assert embedder.texts == [
        "my divorce case is stuck",
        "speedy disposal of divorce petition",
        "limit on adjournments",
    ]
    assert calls == [
        (
            [1.0],
            (
                ("speedy disposal of divorce petition", [2.0]),
                ("limit on adjournments", [3.0]),
            ),
        )
    ]
    # The rewrite is search text only: the context still carries the
    # person's own (translated) question.
    assert context.query == "my divorce case is stuck"


def test_the_retriever_searches_the_original_alone_when_the_rewrite_fails() -> None:
    calls: list[tuple] = []
    retriever = QdrantGraphRetriever(
        embedder=_Embedder(),
        search_fn=lambda vector: calls.append((vector,)) or (_chunk("a", 0.9),),
        expand_fn=lambda ids: (),
        rewrite_fn=lambda english_query: (),
    )

    context = retriever.retrieve("my landlord kept my deposit")

    assert len(calls) == 1
    assert context.chunk_ids == frozenset({"a"})


def test_build_rewrite_fn_uses_the_classifier_role_and_never_raises() -> None:
    import json

    from openlaw.answers.models import ModelRole, StubAdapter
    import openlaw.api.deps as deps_module

    registry = ModelRegistry()
    adapter = StubAdapter([json.dumps({"queries": ["speedy disposal"]})])

    rewrite_fn = deps_module._build_rewrite_fn(adapter, registry)

    assert rewrite_fn("my case is stuck") == ("speedy disposal",)
    assert adapter.calls[0]["model"] == registry.for_role(ModelRole.CLASSIFIER)
    assert rewrite_fn("my case is stuck") == ()  # stub exhausted -> fallback


def test_rewrite_text_never_reaches_the_answer_payload_or_the_generator() -> None:
    """End to end through the real pipeline: a sentinel rewrite is searched,
    but appears nowhere in the generator's prompt, the localised answer, or
    the API response."""
    import json

    from openlaw.answers.models import StubAdapter
    from openlaw.api.schemas import to_response
    from openlaw.language.glossary import Glossary
    from openlaw.language.pipeline import answer_in_conversation

    sentinel = "REWRITE-SENTINEL-speedy-disposal"
    question = "my divorce case has been stuck for years, how do I speed it up?"
    searched: list = []

    def _search(vector, rewrites=()):
        searched.append(rewrites)
        return (_chunk("IND_central_1560_s21B", 0.9),)

    retriever = QdrantGraphRetriever(
        embedder=_Embedder(),
        search_fn=_search,
        expand_fn=lambda ids: (),
        fetch_fn=lambda ids: (),
        rewrite_fn=lambda english_query: (sentinel,),
    )
    generator_reply = json.dumps(
        {
            "summary": "s",
            "claims": [{"text": "The court should finish within six months.", "chunk_ids": ["IND_central_1560_s21B"]}],
            "document_claims": [],
            "sufficient": True,
        }
    )
    adapter = StubAdapter([json.dumps({"crisis": "none"}), question, generator_reply])

    localised = answer_in_conversation(
        question, retriever, adapter, ModelRegistry(), Glossary(terms=()), language="en"
    )
    response = to_response(localised, "v1", 5, conversation_id="00000000-0000-0000-0000-000000000000")

    assert searched and searched[0][0][0] == sentinel
    assert localised.answer.is_answerable
    assert sentinel not in localised.model_dump_json()
    assert sentinel not in response.model_dump_json()
    assert all(sentinel not in json.dumps(call["messages"]) for call in adapter.calls)


def test_the_pool_reaching_the_generator_is_about_sixteen_with_eight_statute_slots() -> None:
    """Retrieval quality item 1: the old 10-chunk, ~5/5 interleaved pool cut
    HMA s.21B (statute rank 8) for a stuck-divorce question. The pool must
    also fit the generator's own bounds so nothing is silently trimmed."""
    import openlaw.api.deps as deps_module
    from openlaw.answers.generate import MAX_CONTEXT_CHARS, MAX_CONTEXT_CHUNKS

    assert deps_module.RETRIEVAL_LIMIT == 16
    assert deps_module.STATUTE_FLOOR == 8
    assert deps_module.RETRIEVAL_LIMIT <= MAX_CONTEXT_CHUNKS
    assert deps_module.RETRIEVAL_MAX_CHARS <= MAX_CONTEXT_CHARS


def test_production_app_builds_a_working_app_without_touching_qdrant_or_neo4j(
    monkeypatch,
) -> None:
    """Exercises the full `production_app()` composition root -- Anthropic
    adapter, model registry, glossary, query embedder, database engine, and
    `create_app` -- using the Voyage API embedder backend (construction only
    stores an API client; no network call, no local model load) so this test
    never touches the ~2.5s local `voyage-4-nano` model or a live datastore.
    Also exercises `answer_fn` and `session_factory` themselves (not just
    their existence), with `answer_in_conversation` stubbed out so no real
    Anthropic/Qdrant/Neo4j call is ever made.
    """
    import openlaw.api.deps as deps_module

    monkeypatch.setenv("OPENLAW_VAQUILL_ROOT", "/tmp/v")
    monkeypatch.setenv("OPENLAW_KANOONGPT_ROOT", "/tmp/k")
    monkeypatch.setenv("OPENLAW_ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("OPENLAW_QUERY_EMBEDDER_BACKEND", "voyage_api")
    monkeypatch.setenv("OPENLAW_VOYAGE_API_KEY", "voyage-test")
    monkeypatch.setenv("OPENLAW_DATABASE_URL", "sqlite://")
    monkeypatch.setenv("OPENLAW_NO_REVERSE_PROXY", "true")
    # This test is about composition, not accounts: Mode B would demand a
    # Supabase project it deliberately does not have.
    monkeypatch.setenv("OPENLAW_AUTH_ENABLED", "false")
    get_settings.cache_clear()

    seen: dict = {}

    # EVERY keyword deliberately has NO default (Task 5 review, H1, extended
    # for Plan 6 Task 15): the earlier stub's `state=None` default let
    # `answer_fn` silently drop `language` without any test ever noticing, and
    # `history`/`document_excerpts`/`document_crisis` are now three more
    # arguments that could be dropped the same way -- the last of them
    # silently hiding an attached FIR's crisis verdict. A stub that requires
    # all of them turns a dropped one back into an immediate `TypeError`.
    def _fake_answer_in_conversation(
        question, retriever, adapter, registry, glossary, *,
        history, document_excerpts, document_crisis, state, language,
        with_guidance,
    ):
        seen.update(
            question=question, retriever=retriever, state=state, language=language,
            history=history, document_excerpts=document_excerpts,
            document_crisis=document_crisis, with_guidance=with_guidance,
        )
        return "sentinel-answer"

    monkeypatch.setattr(
        deps_module, "answer_in_conversation", _fake_answer_in_conversation
    )

    try:
        app = production_app()
        assert callable(app.state.answer_fn)
        client = TestClient(app)
        response = client.get("/health")
        assert response.status_code == 200

        result = app.state.answer_fn("my landlord kept my deposit", "mr", "KA")
        assert result == "sentinel-answer"
        assert seen["question"] == "my landlord kept my deposit"
        assert seen["state"] == "KA"
        assert seen["language"] == "mr"
        assert isinstance(seen["retriever"], deps_module.QdrantGraphRetriever)
        assert seen["history"] == ()
        assert seen["document_crisis"] is None
        # Two-part answers: production always asks for "What you can do".
        assert seen["with_guidance"] is True

        with app.state.session_factory() as session:
            assert session.is_active
    finally:
        get_settings.cache_clear()


def test_production_answer_fn_runs_a_turn_on_the_llm_it_is_given(monkeypatch) -> None:
    """A question past the free allowance must run on the USER's key.

    The route passes `llm` for such a question; if `answer_fn` accepted it
    and kept using the operator's adapter, the user's questions would be
    billed to the operator forever and nothing would fail to say so. So the
    adapter and registry that reach `answer_in_conversation` are checked by
    identity, along with the default when no override is given.
    """
    import openlaw.api.deps as deps_module
    from openlaw.answers.byok import LLMChoice
    from openlaw.answers.models import ModelRegistry

    monkeypatch.setenv("OPENLAW_VAQUILL_ROOT", "/tmp/v")
    monkeypatch.setenv("OPENLAW_KANOONGPT_ROOT", "/tmp/k")
    monkeypatch.setenv("OPENLAW_ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("OPENLAW_QUERY_EMBEDDER_BACKEND", "voyage_api")
    monkeypatch.setenv("OPENLAW_VOYAGE_API_KEY", "voyage-test")
    monkeypatch.setenv("OPENLAW_DATABASE_URL", "sqlite://")
    monkeypatch.setenv("OPENLAW_NO_REVERSE_PROXY", "true")
    monkeypatch.setenv("OPENLAW_AUTH_ENABLED", "false")
    get_settings.cache_clear()

    seen: list[tuple] = []

    def _fake(question, retriever, adapter, registry, glossary, *,
              history, document_excerpts, document_crisis, state, language,
              with_guidance):
        seen.append((adapter, registry))
        return "sentinel"

    monkeypatch.setattr(deps_module, "answer_in_conversation", _fake)
    theirs = LLMChoice(adapter=object(), registry=ModelRegistry())

    try:
        app = production_app()
        app.state.answer_fn("q", None, None)
        app.state.answer_fn("q", None, None, llm=theirs)

        operator_adapter, _ = seen[0]
        assert seen[1] == (theirs.adapter, theirs.registry)
        assert operator_adapter is not theirs.adapter
    finally:
        get_settings.cache_clear()


def test_describe_one_error_handles_a_model_level_error_with_no_loc() -> None:
    """LOW, Task 5 review: pydantic's own typing allows `loc` to be empty
    for a model-level error -- indexing `loc[0]` unguarded would raise
    `IndexError` from inside this error-reporting path itself."""
    described = _describe_one_error({"loc": (), "msg": "something went wrong", "type": "value_error"})

    assert described == "(configuration: something went wrong)"


# --- provider keys are required by actual use, not by a fixed list --------


def test_an_all_openrouter_deployment_does_not_need_an_anthropic_key() -> None:
    """The failure this guards against is a correct self-host that looks
    broken: an operator who has deliberately moved every role to OpenRouter
    must not be told to set an Anthropic key they will never use."""
    openrouter_roles = {
        "model_generator": "openrouter:z-ai/glm-5.3-flash",
        "model_translator": "openrouter:z-ai/glm-5.3-flash",
        "model_classifier": "openrouter:z-ai/glm-5.3-flash",
    }
    settings = _settings(
        anthropic_api_key=None, openrouter_api_key="sk-or", **openrouter_roles
    )

    build_llm_adapter(settings, ModelRegistry.from_settings(settings))  # must not raise


def test_an_all_openrouter_deployment_still_demands_the_openrouter_key() -> None:
    settings = _settings(
        anthropic_api_key=None,
        openrouter_api_key=None,
        model_generator="openrouter:z-ai/glm-5.3-flash",
        model_translator="openrouter:z-ai/glm-5.3-flash",
        model_classifier="openrouter:z-ai/glm-5.3-flash",
    )

    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
        build_llm_adapter(settings, ModelRegistry.from_settings(settings))


def test_an_anthropic_only_deployment_does_not_need_an_openrouter_key() -> None:
    settings = _settings(anthropic_api_key="sk-ant", openrouter_api_key=None)

    build_llm_adapter(settings, ModelRegistry.from_settings(settings))  # must not raise


def test_a_mixed_deployment_demands_both_keys_and_names_the_missing_one() -> None:
    settings = _settings(
        anthropic_api_key="sk-ant",
        openrouter_api_key=None,
        model_generator="openrouter:z-ai/glm-5.3-flash",
    )

    with pytest.raises(RuntimeError) as excinfo:
        build_llm_adapter(settings, ModelRegistry.from_settings(settings))

    assert "OPENROUTER_API_KEY" in str(excinfo.value)
    assert "OPENLAW_ANTHROPIC_API_KEY" not in str(excinfo.value)


def test_a_provider_referenced_only_by_a_language_override_still_needs_its_key() -> None:
    """A per-language translator override is the one way a provider can be
    referenced by exactly one language and nothing else -- missing it would
    leave, say, every Marathi question failing while everything else works."""
    settings = _settings(
        anthropic_api_key="sk-ant",
        openrouter_api_key=None,
        model_translator_overrides={"mr": "openrouter:z-ai/glm-5.3-flash"},
    )

    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
        build_llm_adapter(settings, ModelRegistry.from_settings(settings))


def test_an_unknown_provider_prefix_fails_at_startup_naming_role_and_value() -> None:
    """A typo must be a readable startup refusal, not a 500 on a question."""
    settings = _settings(anthropic_api_key="sk-ant", model_generator="gpt5:some-model")

    with pytest.raises(RuntimeError) as excinfo:
        build_llm_adapter(settings, ModelRegistry.from_settings(settings))

    message = str(excinfo.value)
    assert "OPENLAW_MODEL_GENERATOR" in message
    assert "gpt5:some-model" in message


def test_build_answer_fn_requires_the_openrouter_key_before_the_embedder(
    monkeypatch,
) -> None:
    """Same fail-before-anything-expensive guarantee the Anthropic path has:
    a missing key must not cost a ~2.5s local model load first."""

    def _boom(settings: Settings) -> None:
        raise AssertionError("embedder must not be built before the key check")

    monkeypatch.setattr("openlaw.api.deps.build_query_embedder", _boom)

    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
        build_answer_fn(
            _settings(
                anthropic_api_key=None,
                openrouter_api_key=None,
                model_generator="openrouter:z-ai/glm-5.3-flash",
                model_translator="openrouter:z-ai/glm-5.3-flash",
                model_classifier="openrouter:z-ai/glm-5.3-flash",
            )
        )


def test_no_provider_client_is_constructed_for_an_unused_provider(monkeypatch) -> None:
    """Laziness is the mechanism behind "must not construct that client":
    proven by making the OpenRouter constructor explode if it is ever
    reached, then routing a real call through the Anthropic side."""
    built: list[str] = []

    def _boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("an unused provider client must never be built")

    class _FakeAnthropic:
        def __init__(self, api_key: str) -> None:
            built.append("anthropic")

        def complete(self, model, system, messages, output_schema, max_tokens):
            return Completion(text=model)

    monkeypatch.setattr("openlaw.api.deps.OpenRouterAdapter", _boom)
    monkeypatch.setattr("openlaw.api.deps.AnthropicAdapter", _FakeAnthropic)
    settings = _settings(anthropic_api_key="sk-ant")

    adapter = build_llm_adapter(settings, ModelRegistry.from_settings(settings))

    assert built == []  # nothing is built until a call actually routes
    assert adapter.complete("claude-haiku-4-5", "sys", [], None, 8).text == (
        "claude-haiku-4-5"
    )
    assert built == ["anthropic"]


# --- multi-turn is reachable in production (Plan 6 Task 15) ---------------


def test_the_retriever_refetches_carried_chunk_ids_rather_than_replaying_them() -> None:
    """The `ConversationRetriever` contract. A carried chunk must be fetched
    from the corpus again this turn, so one that has since left the corpus
    stops being citable -- see `openlaw.retrieval.fetch`."""
    fetched: list[tuple[str, ...]] = []

    def fetch_fn(chunk_ids: tuple[str, ...]):
        fetched.append(chunk_ids)
        return (
            RetrievedChunk(
                chunk_id="carried-1",
                text="carried provision",
                source_url="https://www.indiacode.nic.in/handle/1",
                score=0.0,
                kind=ChunkKind.PROVISION,
            ),
        )

    retriever = QdrantGraphRetriever(
        embedder=_Embedder(),
        search_fn=lambda vector: (),
        expand_fn=lambda chunk_ids: (),
        fetch_fn=fetch_fn,
    )

    context = retriever.retrieve("deposit refund", ("carried-1",))

    assert fetched == [("carried-1",)]
    assert [chunk.chunk_id for chunk in context.chunks] == ["carried-1"]


def test_a_retriever_with_no_fetcher_refuses_to_silently_drop_carried_ids() -> None:
    retriever = QdrantGraphRetriever(
        embedder=_Embedder(),
        search_fn=lambda vector: (),
        expand_fn=lambda chunk_ids: (),
    )

    with pytest.raises(ValueError, match="carried chunk ids"):
        retriever.retrieve("deposit refund", ("carried-1",))


def test_a_single_turn_retrieve_still_works_with_no_carried_ids() -> None:
    retriever = QdrantGraphRetriever(
        embedder=_Embedder(),
        search_fn=lambda vector: (),
        expand_fn=lambda chunk_ids: (),
    )

    assert retriever.retrieve("deposit refund").chunks == ()


def test_build_answer_fn_is_the_conversation_builder() -> None:
    """`build_answer_fn` must not be a second implementation that could drift
    from the conversation-aware one."""
    assert build_answer_fn is build_conversation_answer_fn


# --- fix round 1: room for earlier sources, follow-up rewrite context ------


def _provision_chunk(chunk_id: str, score: float, text: str | None = None) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id, text=text or f"Act: X | India | Central | In Force\nS\n\n{chunk_id}",
        source_url=f"https://x.gov.in/{chunk_id}", score=score, kind=ChunkKind.PROVISION,
    )


def _judgment_chunk(chunk_id: str, score: float) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id, text=f"judgment {chunk_id}", source_url=f"https://x.gov.in/{chunk_id}",
        score=score, kind=ChunkKind.JUDGMENT, case_id=chunk_id,
    )


def test_a_full_fresh_pool_plus_expansion_never_crowds_out_carried_chunks() -> None:
    """Review fix 2: a 16-chunk fresh pool used to leave 4 of the
    generator's 20 slots for expanded + carried chunks, and carried chunks
    (score 0, sorted last) fell off the prefix bound silently."""
    from openlaw.answers.generate import MAX_CONTEXT_CHUNKS, _bounded_chunks
    from openlaw.documents import MAX_CARRIED_CHUNKS

    fresh = tuple(
        [_provision_chunk(f"s{i}", 0.5 - i * 0.01) for i in range(8)]
        + [_judgment_chunk(f"j{i}", 0.9 - i * 0.01) for i in range(8)]
    )
    carried_ids = tuple(f"carried-{i}" for i in range(MAX_CARRIED_CHUNKS))
    retriever = QdrantGraphRetriever(
        embedder=_Embedder(),
        search_fn=lambda vector: fresh,
        expand_fn=lambda ids: tuple(_judgment_chunk(f"x{i}", 0.0) for i in range(10)),
        fetch_fn=lambda ids: tuple(_provision_chunk(i, 0.0, f"carried text {i}") for i in ids),
    )

    context = retriever.retrieve("follow-up question", carried_ids)
    shown = {chunk.chunk_id for chunk in _bounded_chunks(context.chunks)}

    assert len(context.chunks) <= MAX_CONTEXT_CHUNKS
    assert set(carried_ids) <= shown
    assert {f"s{i}" for i in range(8)} <= shown  # statute floor intact
    assert any(chunk_id.startswith("x") for chunk_id in shown)  # some expansion kept


def test_build_rewrite_fn_passes_the_previous_question_as_context() -> None:
    import json

    from openlaw.answers.models import StubAdapter
    import openlaw.api.deps as deps_module

    adapter = StubAdapter([json.dumps({"queries": ["appeal against divorce decree"]})])

    rewrite_fn = deps_module._build_rewrite_fn(
        adapter, ModelRegistry(), previous_question="my divorce case is stuck"
    )
    rewrite_fn("what about an appeal?")

    assert "my divorce case is stuck" in json.dumps(adapter.calls[0]["messages"])


def test_build_search_fn_scopes_retrieval_to_the_readers_own_high_court(
    monkeypatch,
) -> None:
    """`AskRequest.state` has existed and been allowlisted all along, but
    `openlaw.api.routes`' docstring deliberately left the state -> `court_code`
    mapping to this layer rather than the API module. This is that mapping.

    Without it `court_codes` was never passed, so `search`'s
    `_collections_to_search` gate stayed shut and no High Court judgment --
    binding or persuasive -- could reach any answer.
    """
    import openlaw.api.deps as deps_module

    seen: dict = {}
    monkeypatch.setattr(
        deps_module,
        "search_many",
        lambda client, qdrant_url, queries, **kwargs: seen.update(kwargs) or (),
    )

    search_fn = deps_module._build_search_fn(
        "c", _settings(), "my tenant stopped paying rent", "Haryana"
    )
    search_fn([0.1])

    assert seen["court_codes"] == ("3_22",)


def test_build_search_fn_leaves_an_unscoped_question_unscoped(monkeypatch) -> None:
    """With no state there is no binding/persuasive line to draw, so retrieval
    must behave exactly as it did before this feature existed."""
    import openlaw.api.deps as deps_module

    seen: dict = {}
    monkeypatch.setattr(
        deps_module,
        "search_many",
        lambda client, qdrant_url, queries, **kwargs: seen.update(kwargs) or (),
    )

    deps_module._build_search_fn("c", _settings(), "a question", None)([0.1])

    assert seen["court_codes"] == ()


def test_build_search_fn_maps_a_union_territory_to_its_high_court(
    monkeypatch,
) -> None:
    """Three allowlisted display names do not slugify to their corpus slug.
    A reader in Ladakh must still reach the Jammu & Kashmir High Court."""
    import openlaw.api.deps as deps_module

    seen: dict = {}
    monkeypatch.setattr(
        deps_module,
        "search_many",
        lambda client, qdrant_url, queries, **kwargs: seen.update(kwargs) or (),
    )

    deps_module._build_search_fn("c", _settings(), "a question", "Ladakh")([0.1])

    assert seen["court_codes"] == ("1_12",)


def test_build_fetch_fn_scopes_carried_chunks_to_the_readers_jurisdiction(
    monkeypatch,
) -> None:
    """A carried chunk is re-fetched by id every follow-up turn, and a payload
    carries no authority of its own. Without the state reaching this builder,
    a persuasive judgment came back labelled BINDING from turn 2 onwards."""
    import openlaw.api.deps as deps_module

    seen: dict = {}
    monkeypatch.setattr(
        deps_module,
        "fetch_chunks_by_id",
        lambda client, url, chunk_ids, **kwargs: seen.update(kwargs) or (),
    )

    deps_module._build_fetch_fn("c", _settings(), "Haryana")(("KAHC_1",))

    assert seen["court_codes"] == ("3_22",)


def test_build_fetch_fn_leaves_an_unscoped_turn_unscoped(monkeypatch) -> None:
    import openlaw.api.deps as deps_module

    seen: dict = {}
    monkeypatch.setattr(
        deps_module,
        "fetch_chunks_by_id",
        lambda client, url, chunk_ids, **kwargs: seen.update(kwargs) or (),
    )

    deps_module._build_fetch_fn("c", _settings(), None)(("KAHC_1",))

    assert seen["court_codes"] == ()


# --- expansion must not be able to take the answer down with it -------------


def test_expansion_degrades_to_nothing_when_neo4j_is_unreachable(
    monkeypatch, caplog
) -> None:
    """A graph outage must cost the expansion, not the answer.

    Expansion is on by default since 2026-12-05, so Neo4j went from optional
    to load-bearing. Reproduced live before this guard existed: with Neo4j
    down, `POST /ask` returned 500 for every question, discarding a complete
    statute-and-Supreme-Court answer that Qdrant had already served. A
    citizen asking about arrest rights got an error page because an optional
    enrichment subsystem was down.
    """
    import openlaw.api.deps as deps_module

    def _unreachable(settings):
        raise ServiceUnavailable("Couldn't connect to localhost:7687")

    monkeypatch.setattr(deps_module, "graph_driver", _unreachable)
    expand = deps_module.build_expand_fn(_settings(graph_expansion_enabled=True))

    with caplog.at_level(logging.WARNING):
        assert expand(["chunk-1"]) == ()

    assert any("expansion" in record.message.lower() for record in caplog.records)


def test_expansion_degrades_when_the_query_itself_fails(monkeypatch, caplog) -> None:
    """Not only connection failures: a Cypher error, a timeout or a half-built
    graph must degrade the same way."""
    import openlaw.api.deps as deps_module

    def _boom(driver, chunk_ids, limit):
        raise RuntimeError("Cypher blew up")

    monkeypatch.setattr(deps_module, "expand_chunks", _boom)
    expand = deps_module.build_expand_fn(_settings(graph_expansion_enabled=True))

    with caplog.at_level(logging.WARNING):
        assert expand(["chunk-1"]) == ()

    assert any("expansion" in record.message.lower() for record in caplog.records)


def test_the_readme_does_not_tell_self_hosters_neo4j_is_required() -> None:
    """The README described this guard backwards from the day it shipped.

    `d152b34` turned expansion on by default *and* added the degradation
    above in one commit, yet the paragraph announcing it read "there is no
    degradation path, and an unreachable Neo4j makes every question return
    500" -- the opposite of what that same commit did. The two tests above
    prove the behaviour; nothing proved the sentence a self-hoster actually
    reads, and spec criterion 12.7 is that someone can self-host from the
    README alone. Being told a subsystem is mandatory when it is not is a
    reason to provision a service you do not need, or to panic during an
    outage the code already absorbs.

    Whitespace is normalised so rewrapping the paragraph cannot break this.
    """
    readme = Path(__file__).resolve().parents[2] / "README.md"
    prose = " ".join(readme.read_text(encoding="utf-8").split())

    assert "there is no degradation path" not in prose
    assert "unreachable Neo4j makes every question return 500" not in prose
    assert "Neo4j is not required for answering" in prose
