"""Tests for re-fetching carried chunks by id (Task 9).

Mocks the HTTP layer throughout -- no live Qdrant. The fake client's `.json()`
shape mirrors Qdrant's real points-RETRIEVE response (`{"result": [...]}`, a
flat list), which is distinct from the points-QUERY response
`tests/retrieval/test_search.py` fakes (`{"result": {"points": [...]}}`) --
`fetch_chunks_by_id` calls the retrieve endpoint, not query.
"""

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from openlaw.index.upsert import point_id
from openlaw.retrieval.context import Authority, ChunkKind, RetrievedChunk
from openlaw.retrieval.fetch import (
    CarriedFetchFailureEvent,
    append_carried_fetch_failure_events,
    build_carried_fetch_failure_event,
    fetch_chunks_by_id,
)
from openlaw.retrieval.rerank import merge_chunks
from openlaw.retrieval.search import ACTS_INDIA_V1, HC_COLLECTION, SC_COLLECTION

_QDRANT_URL = "http://127.0.0.1:6333"


def _point(chunk_id: str, text: str = "provision text") -> dict[str, Any]:
    return {
        "id": point_id(chunk_id),
        "payload": {
            "chunk_id": chunk_id,
            "text": text,
            "source_url": f"https://www.indiacode.nic.in/{chunk_id}",
        },
    }


class _FakeResponse:
    def __init__(self, points: list[dict[str, Any]]) -> None:
        self._points = points

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return {"result": self._points}


class _FakeScrollResponse:
    def __init__(self, points: list[dict[str, Any]]) -> None:
        self._points = points

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return {"result": {"points": self._points, "next_page_offset": None}}


class _FakeClient:
    """Records every request; answers from canned per-collection points.

    `unreachable_collections` names collections whose `.post` raises
    (simulating Qdrant being unreachable), independent of whether any point
    is configured for that collection.
    """

    def __init__(
        self,
        points_by_collection: dict[str, list[dict[str, Any]]],
        unreachable_collections: frozenset[str] = frozenset(),
        scroll_points_by_collection: dict[str, list[dict[str, Any]]] | None = None,
    ) -> None:
        self._points_by_collection = points_by_collection
        self._unreachable_collections = unreachable_collections
        self._scroll_points_by_collection = scroll_points_by_collection or {}
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.methods_called: set[str] = set()

    def post(self, url: str, json: dict[str, Any], timeout: float) -> Any:
        self.methods_called.add("post")
        self.requests.append((url, json))
        for collection in self._unreachable_collections:
            if collection in url:
                raise ConnectionError(f"connection refused: {collection}")
        if url.endswith("/points/scroll"):
            # Qdrant's scroll shape: {"result": {"points": [...]}}, filtered
            # here by the `chunk_id` match the request carries.
            wanted = set(json["filter"]["must"][0]["match"]["any"])
            for collection, points in self._scroll_points_by_collection.items():
                if collection in url:
                    hits = [p for p in points if p["payload"]["chunk_id"] in wanted]
                    return _FakeScrollResponse(hits)
            return _FakeScrollResponse([])
        for collection, points in self._points_by_collection.items():
            if collection in url:
                return _FakeResponse(points)
        return _FakeResponse([])

    def put(self, *args: Any, **kwargs: Any) -> Any:  # pragma: no cover
        self.methods_called.add("put")
        raise AssertionError("fetch_chunks_by_id must never write")

    def delete(self, *args: Any, **kwargs: Any) -> Any:  # pragma: no cover
        self.methods_called.add("delete")
        raise AssertionError("fetch_chunks_by_id must never write")


def test_resolves_ids_via_the_deterministic_point_id() -> None:
    """The request body must carry `point_id(chunk_id)`, not the raw chunk id --
    that is the whole re-fetch mechanism: same chunk_id -> same point id."""
    client = _FakeClient({ACTS_INDIA_V1: [_point("act:1")]})

    result = fetch_chunks_by_id(client, _QDRANT_URL, ("act:1",))

    assert [chunk.chunk_id for chunk in result] == ["act:1"]
    sent_ids = next(body["ids"] for _, body in client.requests if body["ids"])
    assert sent_ids == [point_id("act:1")]


def test_a_carried_id_that_no_longer_exists_drops_silently() -> None:
    """A chunk re-indexed away must not raise and must not appear -- exactly
    like an id that was never retrieved at all."""
    client = _FakeClient({ACTS_INDIA_V1: []})

    result = fetch_chunks_by_id(client, _QDRANT_URL, ("act:gone",))

    assert result == ()


def test_results_are_built_by_the_shared_chunk_from_point() -> None:
    """A payload `chunk_from_point` would reject (no source_url) must be
    rejected here too -- there is no second, divergent construction path."""
    client = _FakeClient(
        {
            ACTS_INDIA_V1: [
                {
                    "id": point_id("bad"),
                    "payload": {"chunk_id": "bad", "text": "t", "source_url": ""},
                }
            ]
        }
    )

    assert fetch_chunks_by_id(client, _QDRANT_URL, ("bad",)) == ()


def test_a_carried_chunk_already_in_primary_hits_appears_once() -> None:
    """Merging a re-fetched carried chunk with this turn's own primary hits,
    via the same `merge_chunks` the turn assembly uses, must not duplicate an
    id both sides agree on -- and the primary (fresh) copy wins."""
    primary = (
        RetrievedChunk(
            chunk_id="act:1",
            text="fresh text from this turn's own search",
            source_url="https://www.indiacode.nic.in/act:1",
            score=0.9,
            kind=ChunkKind.PROVISION,
        ),
    )
    client = _FakeClient({ACTS_INDIA_V1: [_point("act:1", text="stale carried text")]})

    carried = fetch_chunks_by_id(client, _QDRANT_URL, ("act:1",))
    merged = merge_chunks(primary, carried)

    assert [chunk.chunk_id for chunk in merged] == ["act:1"]
    assert merged[0].text == "fresh text from this turn's own search"


def test_a_carried_id_that_resolves_with_a_changed_payload_returns_the_current_form() -> None:
    """No cached copy is ever kept -- a re-indexed chunk's CURRENT text and
    source_url come back, not whatever an earlier turn originally saw."""
    client = _FakeClient(
        {SC_COLLECTION: [_point("case:1", text="the re-indexed, corrected headnote")]}
    )

    result = fetch_chunks_by_id(client, _QDRANT_URL, ("case:1",))

    assert result[0].text == "the re-indexed, corrected headnote"


def test_issues_no_write_of_any_kind() -> None:
    client = _FakeClient({ACTS_INDIA_V1: [_point("act:1")]})

    fetch_chunks_by_id(client, _QDRANT_URL, ("act:1",))

    assert client.methods_called == {"post"}


def test_never_touches_the_retired_acts_india_collection() -> None:
    client = _FakeClient({ACTS_INDIA_V1: [_point("act:1")]})

    fetch_chunks_by_id(client, _QDRANT_URL, ("act:1",))

    urls = {url for url, _ in client.requests}
    assert not any(
        url.rstrip("/").endswith("/collections/acts_india/points") for url in urls
    )
    assert any(ACTS_INDIA_V1 in url for url in urls)


def test_qdrant_unreachable_during_refetch_returns_empty_and_never_raises(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A transport/HTTP failure must not propagate into the caller -- the new
    question can still be answered, only the carried history goes empty."""
    client = _FakeClient(
        {}, unreachable_collections=frozenset({ACTS_INDIA_V1, SC_COLLECTION, HC_COLLECTION})
    )

    with caplog.at_level(logging.ERROR):
        result = fetch_chunks_by_id(client, _QDRANT_URL, ("act:1",))

    assert result == ()
    assert any("re-fetch failed" in record.message for record in caplog.records)


def test_a_failed_collection_is_logged_differently_from_a_plain_miss(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The silent-empty failure mode (Task 8's flagged risk) must be made
    observable: a genuine ordinary miss (id not found) logs nothing, while a
    transport failure logs an ERROR naming the collection."""
    client = _FakeClient(
        {ACTS_INDIA_V1: []},  # ordinary miss: no error expected
        unreachable_collections=frozenset({SC_COLLECTION}),
    )

    with caplog.at_level(logging.ERROR):
        result = fetch_chunks_by_id(client, _QDRANT_URL, ("missing-id",))

    assert result == ()
    error_messages = [record.message for record in caplog.records]
    assert any(SC_COLLECTION in message for message in error_messages)
    assert not any(ACTS_INDIA_V1 in message for message in error_messages)


def test_empty_chunk_ids_makes_no_request_at_all() -> None:
    client = _FakeClient({ACTS_INDIA_V1: [_point("act:1")]})

    result = fetch_chunks_by_id(client, _QDRANT_URL, ())

    assert result == ()
    assert client.requests == []


def test_result_order_matches_the_requested_chunk_ids_order() -> None:
    client = _FakeClient({ACTS_INDIA_V1: [_point("act:1"), _point("act:2")]})

    result = fetch_chunks_by_id(client, _QDRANT_URL, ("act:2", "act:1"))

    assert [chunk.chunk_id for chunk in result] == ["act:2", "act:1"]


# --- Task 14, ruling 4: a failed re-fetch is a countable event -------------


def test_on_failure_fires_for_a_transport_failure_not_a_plain_miss() -> None:
    """The callback must fire exactly where the ERROR log already does --
    never for an ordinary "id not found" miss."""
    client = _FakeClient(
        {ACTS_INDIA_V1: []},  # ordinary miss on this collection: no event
        unreachable_collections=frozenset({SC_COLLECTION}),
    )
    events: list[CarriedFetchFailureEvent] = []

    fetch_chunks_by_id(client, _QDRANT_URL, ("missing-id",), on_failure=events.append)

    assert len(events) == 1
    assert events[0].collection == SC_COLLECTION
    assert events[0].requested_ids == 1
    assert "ConnectionError" in events[0].error


def test_on_failure_fires_once_per_failing_collection() -> None:
    client = _FakeClient(
        {}, unreachable_collections=frozenset({ACTS_INDIA_V1, SC_COLLECTION, HC_COLLECTION})
    )
    events: list[CarriedFetchFailureEvent] = []

    fetch_chunks_by_id(client, _QDRANT_URL, ("act:1",), on_failure=events.append)

    assert {event.collection for event in events} == {
        ACTS_INDIA_V1,
        SC_COLLECTION,
        HC_COLLECTION,
    }


def test_on_failure_defaults_to_none_and_changes_no_existing_behaviour() -> None:
    """A caller that passes nothing gets exactly the pre-Task-14 behaviour:
    no exception just because nobody is listening for the event."""
    client = _FakeClient(
        {}, unreachable_collections=frozenset({ACTS_INDIA_V1, SC_COLLECTION, HC_COLLECTION})
    )

    result = fetch_chunks_by_id(client, _QDRANT_URL, ("act:1",))

    assert result == ()


def test_append_carried_fetch_failure_events_writes_jsonl(tmp_path: Path) -> None:
    path = tmp_path / "classifier_failures.jsonl"
    event = build_carried_fetch_failure_event(
        ACTS_INDIA_V1, [point_id("act:1")], RuntimeError("boom")
    )

    written = append_carried_fetch_failure_events((event,), path)

    assert written == 1
    line = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert line["collection"] == ACTS_INDIA_V1
    assert line["requested_ids"] == 1
    assert "boom" in line["error"]


def test_append_carried_fetch_failure_events_writes_nothing_when_empty(
    tmp_path: Path,
) -> None:
    path = tmp_path / "classifier_failures.jsonl"

    written = append_carried_fetch_failure_events((), path)

    assert written == 0
    assert not path.exists()


# --- authority is relational, so a re-fetch has to recompute it --------------


def test_a_carried_judgment_from_another_high_court_stays_persuasive() -> None:
    """The spec's first anti-goal, reached by the back door.

    Authority is a property of the pair (chunk, querying jurisdiction), so a
    chunk re-fetched by id carries no authority of its own -- and
    `RetrievedChunk.authority` defaults to BINDING. Turn 1 correctly showed a
    Karnataka ruling to a Haryana reader as persuasive; turn 2 re-fetched it
    and presented it as the law that governs them.
    """
    client = _FakeClient(
        {
            HC_COLLECTION: [
                {
                    "id": point_id("KAHC_1"),
                    "payload": {
                        "chunk_id": "KAHC_1",
                        "case_id": "KA-1",
                        "court_code": "29_3",
                        "text": "abandonment is a question of intention",
                        "source_url": "https://s3.amazonaws.com/KAHC_1",
                    },
                }
            ]
        }
    )

    (chunk,) = fetch_chunks_by_id(
        client, "http://q", ("KAHC_1",), court_codes=("3_22",)
    )

    assert chunk.authority is Authority.PERSUASIVE


def test_a_carried_judgment_from_the_readers_own_court_stays_binding() -> None:
    client = _FakeClient(
        {
            HC_COLLECTION: [
                {
                    "id": point_id("PHHC_1"),
                    "payload": {
                        "chunk_id": "PHHC_1",
                        "case_id": "PH-1",
                        "court_code": "3_22",
                        "text": "arrears on the first date of hearing",
                        "source_url": "https://s3.amazonaws.com/PHHC_1",
                    },
                }
            ]
        }
    )

    (chunk,) = fetch_chunks_by_id(
        client, "http://q", ("PHHC_1",), court_codes=("3_22",)
    )

    assert chunk.authority is Authority.BINDING


def test_a_carried_high_court_judgment_without_a_jurisdiction_is_persuasive() -> None:
    """Fail SAFE, not open: with no state this turn there is nothing that can
    make another court's ruling binding, so it must not claim to be."""
    client = _FakeClient(
        {
            HC_COLLECTION: [
                {
                    "id": point_id("KAHC_1"),
                    "payload": {
                        "chunk_id": "KAHC_1",
                        "case_id": "KA-1",
                        "court_code": "29_3",
                        "text": "abandonment is a question of intention",
                        "source_url": "https://s3.amazonaws.com/KAHC_1",
                    },
                }
            ]
        }
    )

    (chunk,) = fetch_chunks_by_id(client, "http://q", ("KAHC_1",))

    assert chunk.authority is Authority.PERSUASIVE


def test_carried_statutes_and_supreme_court_judgments_always_bind() -> None:
    """Statutes were state-scoped when they were first retrieved, and the
    Supreme Court binds nationwide; neither can be merely persuasive."""
    client = _FakeClient(
        {
            ACTS_INDIA_V1: [
                {
                    "id": point_id("a1"),
                    "payload": {
                        "chunk_id": "a1",
                        "text": "a landlord may apply for eviction",
                        "source_url": "https://indiacode.nic.in/a1",
                    },
                }
            ],
            SC_COLLECTION: [
                {
                    "id": point_id("s1"),
                    "payload": {
                        "chunk_id": "s1",
                        "case_id": "SC-1",
                        "text": "the appeal is allowed",
                        "source_url": "https://s3.amazonaws.com/s1",
                    },
                }
            ],
        }
    )

    chunks = fetch_chunks_by_id(client, "http://q", ("a1", "s1"), court_codes=("3_22",))

    assert {c.chunk_id: c.authority for c in chunks} == {
        "a1": Authority.BINDING,
        "s1": Authority.BINDING,
    }


# --- Statutes restored from the published dataset carry the dataset's own
# numeric point ids, not point_id(chunk_id); resolve those by chunk_id. ----


def _dataset_point(chunk_id: str, numeric_id: int = 893904376999538852) -> dict[str, Any]:
    point = _point(chunk_id)
    point["id"] = numeric_id
    return point


def _scrolls(client: _FakeClient) -> list[tuple[str, dict[str, Any]]]:
    return [(url, body) for url, body in client.requests if url.endswith("/points/scroll")]


def test_a_statute_stored_under_a_dataset_id_resolves_by_its_chunk_id() -> None:
    client = _FakeClient({}, scroll_points_by_collection={ACTS_INDIA_V1: [_dataset_point("IND_central_20099_s179")]})

    result = fetch_chunks_by_id(client, _QDRANT_URL, ("IND_central_20099_s179",))

    assert [chunk.chunk_id for chunk in result] == ["IND_central_20099_s179"]
    assert result[0].authority is Authority.BINDING


def test_the_fallback_asks_once_for_only_the_missing_ids_and_only_in_statutes() -> None:
    client = _FakeClient(
        {SC_COLLECTION: [_point("sc:found")]},
        scroll_points_by_collection={ACTS_INDIA_V1: [_dataset_point("act:a", 1), _dataset_point("act:b", 2)]},
    )

    result = fetch_chunks_by_id(client, _QDRANT_URL, ("act:a", "sc:found", "act:b"))

    assert [chunk.chunk_id for chunk in result] == ["act:a", "sc:found", "act:b"]
    scrolls = _scrolls(client)
    assert len(scrolls) == 1
    url, body = scrolls[0]
    assert url == f"{_QDRANT_URL}/collections/{ACTS_INDIA_V1}/points/scroll"
    assert sorted(body["filter"]["must"][0]["match"]["any"]) == ["act:a", "act:b"]
    assert body["with_vector"] is False


def test_no_fallback_request_when_every_id_resolved() -> None:
    client = _FakeClient({ACTS_INDIA_V1: [_point("act:1")]})

    fetch_chunks_by_id(client, _QDRANT_URL, ("act:1",))

    assert _scrolls(client) == []


def test_a_failed_fallback_never_raises_and_keeps_what_resolved() -> None:
    client = _FakeClient({SC_COLLECTION: [_point("sc:found")]}, unreachable_collections=frozenset({ACTS_INDIA_V1}))

    result = fetch_chunks_by_id(client, _QDRANT_URL, ("sc:found", "act:missing"))

    assert [chunk.chunk_id for chunk in result] == ["sc:found"]
