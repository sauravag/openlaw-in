"""Tests for hybrid dense+sparse Qdrant search.

Binding corrections over the original task brief (see task-2-report.md):
  * Searches `acts_india_v1` (the rebuilt, citable collection), not the broken
    `acts_india`.
  * The query-side sparse vector is built from `tokenise`/`token_index` with a
    weight of 1.0 per distinct query term -- NOT `bm25_vector`, which is the
    document-side function and would double-apply term-frequency weighting on
    top of Qdrant's `modifier: "idf"` (query-time IDF from live collection
    stats). Getting this wrong silently degrades keyword matching.
  * The verified-against-a-live-server Qdrant wire shape: within each prefetch
    entry, and in a standalone query, `using` is a SIBLING of `query`, never
    nested inside it. For a sparse vector, `query` must be wrapped in
    `{"nearest": {...}}` -- a bare `{"indices": ..., "values": ...}` at the
    query key returns HTTP 400 "Not existing vector name error".
"""

from typing import Any

import httpx
import pytest

from openlaw.index.sparse import token_index, tokenise
from openlaw.retrieval.context import Authority, ChunkKind
from openlaw.retrieval.search import (
    ACTS_INDIA_V1,
    HC_COLLECTION,
    SC_COLLECTION,
    SEARCH_COLLECTIONS,
    build_dense_only_request,
    build_hybrid_request,
    build_sparse_only_request,
    build_sparse_query_vector,
    chunk_from_point,
    search,
    search_dense_only,
    search_many,
    search_sparse_only,
)


def test_searches_the_rebuilt_citable_acts_collection() -> None:
    """Not `acts_india` -- that collection has no corpus_version and mixes two
    incompatible sparse-vector weighting schemes (see openlaw.index.sparse)."""
    assert ACTS_INDIA_V1 == "acts_india_v1"
    assert ACTS_INDIA_V1 in SEARCH_COLLECTIONS
    assert "acts_india" not in SEARCH_COLLECTIONS


def test_searches_the_supreme_court_collection() -> None:
    assert SC_COLLECTION == "sc_judgments_v1"
    assert SC_COLLECTION in SEARCH_COLLECTIONS


def test_searches_the_high_court_collection() -> None:
    """One shared collection across every registered High Court -- see
    openlaw.corpus.high_courts -- not one collection per court."""
    assert HC_COLLECTION == "hc_judgments_v1"
    assert HC_COLLECTION in SEARCH_COLLECTIONS


def test_hybrid_request_scopes_to_a_single_high_court_jurisdiction() -> None:
    """A Punjab & Haryana judgment must never satisfy a query scoped to a
    different High Court's jurisdiction -- court_code is the filter field."""
    sparse = build_sparse_query_vector("theft")
    request = build_hybrid_request(
        [0.1] * 1024, sparse, limit=10, court_codes=("3_22",)
    )
    condition = request["filter"]["must"][0]
    assert condition["key"] == "court_code"
    assert condition["match"]["any"] == ["3_22"]


def test_sparse_query_vector_weights_every_distinct_term_equally() -> None:
    """Query-side weight is 1.0 per distinct term; Qdrant's `modifier: "idf"`
    supplies the inverse-document-frequency component at query time from real
    collection statistics."""
    sparse = build_sparse_query_vector("theft theft punishment")

    assert len(sparse["indices"]) == 2  # two distinct terms
    assert set(sparse["values"]) == {1.0}


def test_sparse_query_vector_matches_the_shared_tokeniser() -> None:
    sparse = build_sparse_query_vector("Section 138")
    expected_indices = sorted(
        token_index(token) for token in set(tokenise("Section 138"))
    )
    assert sparse["indices"] == expected_indices


def test_sparse_query_vector_is_empty_for_text_with_no_tokens() -> None:
    assert build_sparse_query_vector("...") == {"indices": [], "values": []}


def test_hybrid_request_prefetches_dense_and_sparse() -> None:
    """The published collections carry a sparse BM25 vector alongside dense."""
    sparse = build_sparse_query_vector("theft")
    request = build_hybrid_request([0.1] * 1024, sparse, limit=10, court_codes=None)
    assert {entry["using"] for entry in request["prefetch"]} == {"dense", "sparse"}


def test_hybrid_request_wraps_the_sparse_prefetch_query_in_nearest() -> None:
    """Verified against the live server: a bare sparse vector at the `query` key
    returns HTTP 400 -- it must be wrapped in `{"nearest": {...}}`."""
    sparse = build_sparse_query_vector("theft")
    request = build_hybrid_request([0.1] * 1024, sparse, limit=10, court_codes=None)
    sparse_entry = next(e for e in request["prefetch"] if e["using"] == "sparse")
    assert sparse_entry["query"] == {"nearest": sparse}


def test_hybrid_request_dense_prefetch_uses_the_bare_vector() -> None:
    sparse = build_sparse_query_vector("theft")
    request = build_hybrid_request([0.1] * 1024, sparse, limit=10, court_codes=None)
    dense_entry = next(e for e in request["prefetch"] if e["using"] == "dense")
    assert dense_entry["query"] == [0.1] * 1024


def test_hybrid_request_fuses_with_reciprocal_rank_fusion() -> None:
    sparse = build_sparse_query_vector("theft")
    request = build_hybrid_request([0.1] * 1024, sparse, limit=10, court_codes=None)
    assert request["query"]["fusion"] == "rrf"
    assert "using" not in request  # top-level `using` is only valid for a single vector


def test_hybrid_request_asks_for_payloads_but_not_vectors() -> None:
    sparse = build_sparse_query_vector("theft")
    request = build_hybrid_request([0.1] * 1024, sparse, limit=10, court_codes=None)
    assert request["with_payload"] is True
    assert request["with_vector"] is False


def test_hybrid_request_applies_a_court_filter_when_given() -> None:
    sparse = build_sparse_query_vector("theft")
    request = build_hybrid_request(
        [0.1] * 1024, sparse, limit=10, court_codes=("SCI",)
    )
    condition = request["filter"]["must"][0]
    assert condition["key"] == "court_code"
    assert condition["match"]["any"] == ["SCI"]


def test_hybrid_request_omits_the_filter_when_no_courts_given() -> None:
    sparse = build_sparse_query_vector("theft")
    request = build_hybrid_request([0.1] * 1024, sparse, 10, None)
    assert "filter" not in request


def test_chunk_from_point_maps_a_provision_payload() -> None:
    point = {
        "score": 0.87,
        "payload": {
            "chunk_id": "IND_central_2385_388",
            "text": "An order of a District Judge ...",
            "source_url": "https://www.indiacode.nic.in/handle/123456789/2385",
            "title": "The Indian Succession Act, 1925",
        },
    }
    chunk = chunk_from_point(point)
    assert chunk is not None
    assert chunk.kind is ChunkKind.PROVISION
    assert chunk.score == 0.87


def test_chunk_from_point_maps_a_judgment_payload() -> None:
    point = {
        "score": 0.75,
        "payload": {
            "chunk_id": "2016_INSC_1151_001",
            "case_id": "2016_INSC_1151",
            "text": "the appeal is dismissed",
            "source_url": "https://indian-supreme-court-judgments.s3.amazonaws.com/x.pdf",
            "court_code": "SCI",
            "decision_date": "2016-12-15",
            "headnote": "Contempt: scope of powers",
        },
    }
    chunk = chunk_from_point(point)
    assert chunk is not None
    assert chunk.kind is ChunkKind.JUDGMENT
    assert chunk.headnote == "Contempt: scope of powers"


def test_chunk_from_point_maps_a_high_court_judgment_payload() -> None:
    point = {
        "score": 0.6,
        "payload": {
            "chunk_id": "PHHC010641322019_001",
            "case_id": "PHHC010641322019",
            "text": "the writ petition is allowed",
            "source_url": "https://phhc-example.gov.in/x.pdf",
            "court_code": "3_22",
            "decision_date": "2019-05-10",
        },
    }
    chunk = chunk_from_point(point)
    assert chunk is not None
    assert chunk.kind is ChunkKind.JUDGMENT
    assert chunk.court_code == "3_22"


def test_chunk_from_point_rejects_a_payload_without_a_source_url() -> None:
    """Defence in depth -- such a point should never have been indexed."""
    point = {"score": 0.9, "payload": {"chunk_id": "x", "text": "t", "source_url": ""}}
    assert chunk_from_point(point) is None


def test_chunk_from_point_rejects_a_payload_without_text() -> None:
    point = {
        "score": 0.9,
        "payload": {"chunk_id": "x", "text": "", "source_url": "https://x.gov.in"},
    }
    assert chunk_from_point(point) is None


def test_chunk_from_point_rejects_a_missing_payload() -> None:
    assert chunk_from_point({"score": 0.9, "payload": None}) is None


class _FakeResponse:
    def __init__(self, points: list[dict[str, Any]]) -> None:
        self._points = points

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return {"result": {"points": self._points}}


class _FakeClient:
    """Records every POST it receives and answers with canned per-collection hits."""

    def __init__(self, points_by_collection: dict[str, list[dict[str, Any]]]) -> None:
        self._points_by_collection = points_by_collection
        self.requests: list[tuple[str, dict[str, Any]]] = []

    def post(self, url: str, json: dict[str, Any], timeout: float) -> _FakeResponse:
        self.requests.append((url, json))
        for collection, points in self._points_by_collection.items():
            if collection in url:
                return _FakeResponse(points)
        return _FakeResponse([])


def test_search_queries_the_default_collections_and_merges_by_rank() -> None:
    """Both collections' top hits are rank 1 in their own results, so they
    must tie in the fused score -- the assertion only relies on both being
    present and HC being excluded, not on a specific tie-break order."""
    client = _FakeClient(
        {
            ACTS_INDIA_V1: [
                {
                    "score": 0.5,
                    "payload": {
                        "chunk_id": "a1",
                        "text": "provision text",
                        "source_url": "https://indiacode.nic.in/a1",
                    },
                }
            ],
            SC_COLLECTION: [
                {
                    "score": 0.9,
                    "payload": {
                        "chunk_id": "j1",
                        "case_id": "case1",
                        "text": "judgment text",
                        "source_url": "https://s3.amazonaws.com/j1",
                    },
                }
            ],
        }
    )

    result = search(client, "http://127.0.0.1:6333", "theft", [0.1] * 1024, limit=10)

    assert {chunk.chunk_id for chunk in result} == {"j1", "a1"}
    assert len(client.requests) == len(SEARCH_COLLECTIONS) - 1  # HC excluded by default
    urls = {url for url, _ in client.requests}
    assert any(ACTS_INDIA_V1 in url for url in urls)
    assert any(SC_COLLECTION in url for url in urls)
    assert not any(HC_COLLECTION in url for url in urls)


def test_search_omits_the_high_court_collection_by_default() -> None:
    """High Court judgments bind only within their own jurisdiction. An
    unscoped, nationwide query must not silently merge Punjab & Haryana
    authority in as if it applied everywhere."""
    client = _FakeClient({ACTS_INDIA_V1: [], SC_COLLECTION: [], HC_COLLECTION: []})

    search(client, "http://127.0.0.1:6333", "theft", [0.1] * 1024, limit=5)

    urls = {url for url, _ in client.requests}
    assert not any(HC_COLLECTION in url for url in urls)
    # Statutes, the Supreme Court and tribunal decisions (persuasive, never
    # scoped) -- three requests, none of them to the High Court collection.
    assert len(client.requests) == 3


def test_search_omits_the_high_court_collection_for_a_non_high_court_jurisdiction() -> None:
    """Passing court_codes for a non-High-Court jurisdiction (e.g. the
    Supreme Court's own code) must not open the HC gate either."""
    client = _FakeClient({ACTS_INDIA_V1: [], SC_COLLECTION: [], HC_COLLECTION: []})

    search(
        client, "http://127.0.0.1:6333", "theft", [0.1] * 1024, limit=5,
        court_codes=("SCI",),
    )

    urls = {url for url, _ in client.requests}
    assert not any(HC_COLLECTION in url for url in urls)


def test_search_includes_the_high_court_collection_for_a_matching_jurisdiction() -> None:
    client = _FakeClient({ACTS_INDIA_V1: [], SC_COLLECTION: [], HC_COLLECTION: []})

    search(
        client, "http://127.0.0.1:6333", "theft", [0.1] * 1024, limit=5,
        court_codes=("3_22",),
    )

    urls = [url for url, _ in client.requests]
    assert any(HC_COLLECTION in url for url in urls)
    # The judgments collection is asked TWICE -- the reader's own High Court
    # and every other one -- so one request per collection plus one.
    assert len(client.requests) == len(SEARCH_COLLECTIONS) + 1
    assert sum(1 for url in urls if HC_COLLECTION in url) == 2


def test_search_respects_the_limit_across_merged_collections() -> None:
    # Listed best-first, as Qdrant itself returns hits -- the fused rank
    # order must follow this, not the raw score value.
    many_points = [
        {
            "score": float(20 - i),
            "payload": {
                "chunk_id": f"c{i}",
                "text": "t",
                "source_url": "https://indiacode.nic.in/x",
            },
        }
        for i in range(20)
    ]
    client = _FakeClient({ACTS_INDIA_V1: many_points, SC_COLLECTION: []})

    result = search(client, "http://127.0.0.1:6333", "theft", [0.1] * 1024, limit=3)

    assert [chunk.chunk_id for chunk in result] == ["c0", "c1", "c2"]


def test_search_merges_by_reciprocal_rank_not_raw_score() -> None:
    """A low-scoring rank-1 hit from one collection must outrank a much
    higher-scoring rank-2 hit from another -- raw scores are not comparable
    across collections (different models, different content, different score
    scales)."""
    client = _FakeClient(
        {
            ACTS_INDIA_V1: [
                {
                    "score": 0.05,
                    "payload": {
                        "chunk_id": "a_rank1",
                        "text": "t",
                        "source_url": "https://indiacode.nic.in/a",
                    },
                },
            ],
            SC_COLLECTION: [
                {
                    "score": 0.99,
                    "payload": {
                        "chunk_id": "s_rank1",
                        "case_id": "c1",
                        "text": "t",
                        "source_url": "https://s3.amazonaws.com/s1",
                    },
                },
                {
                    "score": 0.95,
                    "payload": {
                        "chunk_id": "s_rank2",
                        "case_id": "c2",
                        "text": "t",
                        "source_url": "https://s3.amazonaws.com/s2",
                    },
                },
            ],
        }
    )

    result = search(client, "http://127.0.0.1:6333", "theft", [0.1] * 1024, limit=10)

    ids = [chunk.chunk_id for chunk in result]
    assert ids.index("a_rank1") < ids.index("s_rank2")


def test_search_returns_the_fused_rank_score_not_the_raw_qdrant_score() -> None:
    client = _FakeClient(
        {
            ACTS_INDIA_V1: [
                {
                    "score": 12.5,  # deliberately far outside cosine's [-1, 1]
                    "payload": {
                        "chunk_id": "a1",
                        "text": "t",
                        "source_url": "https://indiacode.nic.in/a1",
                    },
                }
            ],
            SC_COLLECTION: [],
        }
    )

    result = search(client, "http://127.0.0.1:6333", "theft", [0.1] * 1024, limit=5)

    assert result[0].score == pytest.approx(1.0 / 61)  # RRF_K=60, rank=1


def test_search_builds_a_sparse_vector_from_the_query_text() -> None:
    """The sparse prefetch must reflect the raw query text, not the dense
    embedding -- the two are built from independent inputs."""
    client = _FakeClient({ACTS_INDIA_V1: [], SC_COLLECTION: []})

    search(client, "http://127.0.0.1:6333", "theft punishment", [0.1] * 1024, limit=5)

    _, body = client.requests[0]
    sparse_entry = next(e for e in body["prefetch"] if e["using"] == "sparse")
    expected = build_sparse_query_vector("theft punishment")
    assert sparse_entry["query"] == {"nearest": expected}


def test_search_drops_unusable_points_silently() -> None:
    client = _FakeClient(
        {
            ACTS_INDIA_V1: [{"score": 0.9, "payload": {"chunk_id": "x", "text": ""}}],
            SC_COLLECTION: [],
        }
    )
    result = search(client, "http://127.0.0.1:6333", "theft", [0.1] * 1024, limit=5)
    assert result == ()


# --- dense-only / sparse-only search variants ----------------------------
#
# Added beyond the original brief: the evaluation harness (Task 9) needs to
# measure dense-only vs sparse-only vs hybrid retrieval separately -- one of
# the three open questions it must answer is whether the sparse signal helps
# or hurts (see rulings-addendum.md: sparse noise took hybrid rank 1 above
# the correct Rent Control Act on a real query). These are request-building
# and search functions the request path never calls; production traffic
# always goes through hybrid `search`.


def test_dense_only_request_has_no_prefetch_or_fusion() -> None:
    request = build_dense_only_request([0.1] * 1024, limit=10, court_codes=None)
    assert "prefetch" not in request
    assert "fusion" not in request.get("query", {})
    assert request["using"] == "dense"
    assert request["query"] == [0.1] * 1024


def test_dense_only_request_applies_a_court_filter_when_given() -> None:
    request = build_dense_only_request([0.1] * 1024, limit=10, court_codes=("SCI",))
    assert request["filter"]["must"][0]["match"]["any"] == ["SCI"]


def test_dense_only_request_omits_the_filter_when_no_courts_given() -> None:
    request = build_dense_only_request([0.1] * 1024, limit=10, court_codes=None)
    assert "filter" not in request


def test_sparse_only_request_wraps_the_query_in_nearest() -> None:
    sparse = build_sparse_query_vector("theft")
    request = build_sparse_only_request(sparse, limit=10, court_codes=None)
    assert request["using"] == "sparse"
    assert request["query"] == {"nearest": sparse}
    assert "prefetch" not in request


def test_sparse_only_request_applies_a_court_filter_when_given() -> None:
    sparse = build_sparse_query_vector("theft")
    request = build_sparse_only_request(sparse, limit=10, court_codes=("SCI",))
    assert request["filter"]["must"][0]["match"]["any"] == ["SCI"]


def test_search_dense_only_queries_the_default_collections_and_merges_by_rank() -> None:
    client = _FakeClient(
        {
            ACTS_INDIA_V1: [
                {
                    "score": 0.4,
                    "payload": {
                        "chunk_id": "a1",
                        "text": "provision text",
                        "source_url": "https://indiacode.nic.in/a1",
                    },
                }
            ],
            SC_COLLECTION: [
                {
                    "score": 0.9,
                    "payload": {
                        "chunk_id": "j1",
                        "case_id": "case1",
                        "text": "judgment text",
                        "source_url": "https://s3.amazonaws.com/j1",
                    },
                }
            ],
            HC_COLLECTION: [],
        }
    )

    result = search_dense_only(client, "http://127.0.0.1:6333", [0.1] * 1024, limit=10)

    assert {chunk.chunk_id for chunk in result} == {"j1", "a1"}
    assert not any(HC_COLLECTION in url for url, _ in client.requests)
    for _, body in client.requests:
        assert body["using"] == "dense"
        assert "prefetch" not in body


def test_search_sparse_only_builds_its_vector_from_the_query_text() -> None:
    client = _FakeClient({ACTS_INDIA_V1: [], SC_COLLECTION: []})

    search_sparse_only(client, "http://127.0.0.1:6333", "theft punishment", limit=5)

    _, body = client.requests[0]
    assert body["using"] == "sparse"
    expected = build_sparse_query_vector("theft punishment")
    assert body["query"] == {"nearest": expected}


def test_search_sparse_only_respects_the_requested_limit() -> None:
    # Listed best-first, as Qdrant itself returns hits.
    many_points = [
        {
            "score": float(20 - i),
            "payload": {
                "chunk_id": f"c{i}",
                "text": "t",
                "source_url": "https://indiacode.nic.in/x",
            },
        }
        for i in range(20)
    ]
    client = _FakeClient({ACTS_INDIA_V1: many_points, SC_COLLECTION: []})

    result = search_sparse_only(client, "http://127.0.0.1:6333", "theft", limit=3)

    assert [chunk.chunk_id for chunk in result] == ["c0", "c1", "c2"]


@pytest.mark.integration
def test_search_raises_on_a_transport_error() -> None:
    """A real `httpx.Client` against an unreachable URL raises, rather than the
    search silently returning nothing."""
    with httpx.Client(timeout=1) as client:
        with pytest.raises(httpx.HTTPError):
            search(client, "http://127.0.0.1:1", "theft", [0.1] * 1024, limit=1)


# --- the payload fields a citation needs, no longer discarded --------------
#
# Plan 6 Task 7. `case_id` and `judges` were read off the payload only to
# decide `ChunkKind` (case_id) or not at all (judges), so a judgment reached
# the browser as a null title above a raw tarball URL. They are carried on
# the chunk now, and through `openlaw.answers.validate.Source` from there.


def test_chunk_from_point_carries_the_case_id_and_judges_of_a_judgment() -> None:
    point = {
        "score": 0.75,
        "payload": {
            "chunk_id": "2016_INSC_1151_001",
            "case_id": "2016_INSC_1151",
            "text": "the appeal is dismissed",
            "source_url": "https://indian-supreme-court-judgments.s3.amazonaws.com/x.tar",
            "judges": ["Dipak Misra", "A M Khanwilkar"],
        },
    }

    chunk = chunk_from_point(point)

    assert chunk is not None
    assert chunk.case_id == "2016_INSC_1151"
    assert chunk.judges == ("Dipak Misra", "A M Khanwilkar")


def test_chunk_from_point_leaves_judgment_fields_empty_for_a_provision() -> None:
    """A provision payload has no `case_id` and no `judges` key at all. The
    absent value must be an honest empty, never a fabricated placeholder --
    and must not make the chunk unusable."""
    point = {
        "score": 0.87,
        "payload": {
            "chunk_id": "IND_central_2385_388",
            "text": "An order of a District Judge ...",
            "source_url": "https://www.indiacode.nic.in/handle/123456789/2385",
            "title": "The Indian Succession Act, 1925",
        },
    }

    chunk = chunk_from_point(point)

    assert chunk is not None
    assert chunk.case_id is None
    assert chunk.judges == ()


def test_chunk_from_point_survives_an_explicit_null_judges_payload() -> None:
    """A stored `"judges": null` must not drop the whole chunk out of
    retrieval on a type error."""
    point = {
        "score": 0.5,
        "payload": {
            "chunk_id": "c1",
            "case_id": "2016_INSC_1151",
            "text": "t",
            "source_url": "https://example.gov.in/c1",
            "judges": None,
        },
    }

    chunk = chunk_from_point(point)

    assert chunk is not None
    assert chunk.judges == ()


# --- statute floor + dedupe pool (retrieval quality, item 1) --------------


def _acts_points(count: int) -> list[dict[str, Any]]:
    return [
        {
            "score": 1.0,
            "payload": {
                "chunk_id": f"a{i}",
                "text": f"Act: X | India | Central | In Force\nSection {i}\n\nbody {i}",
                "source_url": f"https://indiacode.nic.in/a{i}",
            },
        }
        for i in range(count)
    ]


def _sc_points(count: int) -> list[dict[str, Any]]:
    return [
        {
            "score": 1.0,
            "payload": {
                "chunk_id": f"j{i}",
                "case_id": f"case{i}",
                "text": f"judgment {i}",
                "source_url": f"https://s3.amazonaws.com/j{i}",
            },
        }
        for i in range(count)
    ]


def test_search_with_a_statute_floor_returns_the_quota_split_pool() -> None:
    client = _FakeClient({ACTS_INDIA_V1: _acts_points(20), SC_COLLECTION: _sc_points(20)})

    result = search(
        client, "http://127.0.0.1:6333", "divorce delay", [0.1] * 1024,
        limit=16, statute_floor=8,
    )

    kinds = [chunk.kind for chunk in result]
    assert len(result) == 16
    assert kinds.count(ChunkKind.PROVISION) == 8
    assert kinds.count(ChunkKind.JUDGMENT) == 8


def test_search_with_a_statute_floor_asks_each_collection_for_the_full_limit() -> None:
    """Each collection must return enough candidates to fill its share even
    after duplicates are dropped -- asking each for the whole limit does."""
    client = _FakeClient({ACTS_INDIA_V1: [], SC_COLLECTION: []})

    search(
        client, "http://127.0.0.1:6333", "divorce delay", [0.1] * 1024,
        limit=16, statute_floor=8,
    )

    assert all(body["limit"] == 16 for _, body in client.requests)


def test_search_with_a_statute_floor_drops_duplicate_sections() -> None:
    duplicate_body = "Act: P | India | State | In Force\nSection 32\n\nsame words"
    points = [
        {"score": 1.0, "payload": {"chunk_id": cid, "text": text, "source_url": "https://indiacode.nic.in/x"}}
        for cid, text in (
            ("state_copy", duplicate_body),
            ("central_copy", duplicate_body.replace("State", "Central")),
            ("other", "Act: Q | India | Central | In Force\nSection 1\n\ndifferent"),
        )
    ]
    client = _FakeClient({ACTS_INDIA_V1: points, SC_COLLECTION: []})

    result = search(
        client, "http://127.0.0.1:6333", "x", [0.1] * 1024, limit=16, statute_floor=8
    )

    assert [chunk.chunk_id for chunk in result] == ["state_copy", "other"]


# --- multi-query search with per-collection fusion (item 2) ---------------


class _QueryAwareClient:
    """Answers per (collection, query text), identifying the query by the
    sparse vector `search_many` built from its text."""

    def __init__(self, hits: dict[tuple[str, str], list[dict[str, Any]]]) -> None:
        self._hits = {
            (collection, tuple(build_sparse_query_vector(text)["indices"])): points
            for (collection, text), points in hits.items()
        }
        self.requests: list[tuple[str, dict[str, Any]]] = []

    def post(self, url: str, json: dict[str, Any], timeout: float) -> _FakeResponse:
        self.requests.append((url, json))
        sparse = next(e for e in json["prefetch"] if e["using"] == "sparse")
        indices = tuple(sparse["query"]["nearest"]["indices"])
        collection = next(c for c in SEARCH_COLLECTIONS if c in url)
        return _FakeResponse(self._hits.get((collection, indices), []))


def _act(chunk_id: str) -> dict[str, Any]:
    return {
        "score": 1.0,
        "payload": {
            "chunk_id": chunk_id,
            "text": f"Act: X | India | Central | In Force\nSection\n\n{chunk_id}",
            "source_url": f"https://indiacode.nic.in/{chunk_id}",
        },
    }


def test_search_many_runs_every_query_against_every_collection() -> None:
    client = _QueryAwareClient({})

    search_many(
        client, "http://127.0.0.1:6333",
        (("raw question", [0.1] * 1024), ("speedy disposal", [0.2] * 1024)),
        limit=16, statute_floor=8,
    )

    assert len(client.requests) == 2 * 3  # two queries x (acts + SC + tribunals)
    sparse_queries = {
        tuple(next(e for e in body["prefetch"] if e["using"] == "sparse")["query"]["nearest"]["indices"])
        for _, body in client.requests
    }
    assert sparse_queries == {
        tuple(build_sparse_query_vector("raw question")["indices"]),
        tuple(build_sparse_query_vector("speedy disposal")["indices"]),
    }


def test_search_many_fuses_each_collections_query_lists_by_reciprocal_rank() -> None:
    """`s21B` is 2nd for both queries; `noise` is 1st for only the raw one.
    Summed reciprocal ranks (2/62 > 1/61) put s21B first -- a rewrite that
    agrees with the original lifts the provision both of them found."""
    client = _QueryAwareClient(
        {
            (ACTS_INDIA_V1, "raw question"): [_act("noise"), _act("s21B")],
            (ACTS_INDIA_V1, "speedy disposal"): [_act("other"), _act("s21B")],
        }
    )

    result = search_many(
        client, "http://127.0.0.1:6333",
        (("raw question", [0.1] * 1024), ("speedy disposal", [0.2] * 1024)),
        limit=16, statute_floor=8,
    )

    assert result[0].chunk_id == "s21B"
    assert {chunk.chunk_id for chunk in result} == {"s21B", "noise", "other"}


def test_search_many_reaches_a_provision_only_a_rewrite_found() -> None:
    client = _QueryAwareClient(
        {
            (ACTS_INDIA_V1, "raw question"): [_act(f"raw{i}") for i in range(16)],
            (ACTS_INDIA_V1, "speedy disposal"): [_act("s21B")],
        }
    )

    result = search_many(
        client, "http://127.0.0.1:6333",
        (("raw question", [0.1] * 1024), ("speedy disposal", [0.2] * 1024)),
        limit=16, statute_floor=8,
    )

    assert "s21B" in {chunk.chunk_id for chunk in result}


def test_search_with_a_floor_is_search_many_with_one_query() -> None:
    points = {ACTS_INDIA_V1: _acts_points(20), SC_COLLECTION: _sc_points(20)}

    single = search(
        _FakeClient(points), "http://127.0.0.1:6333", "q", [0.1] * 1024,
        limit=16, statute_floor=8,
    )
    many = search_many(
        _FakeClient(points), "http://127.0.0.1:6333", (("q", [0.1] * 1024),),
        limit=16, statute_floor=8,
    )

    assert single == many


def test_a_failing_rewrite_query_is_dropped_not_fatal(caplog) -> None:
    import logging

    class _FailsOnRewrite(_QueryAwareClient):
        def post(self, url, json, timeout):
            sparse = next(e for e in json["prefetch"] if e["using"] == "sparse")
            if tuple(sparse["query"]["nearest"]["indices"]) == tuple(
                build_sparse_query_vector("speedy disposal")["indices"]
            ):
                raise httpx.ConnectError("qdrant hiccup")
            return super().post(url, json, timeout)

    client = _FailsOnRewrite({(ACTS_INDIA_V1, "raw question"): [_act("a1")]})

    with caplog.at_level(logging.WARNING, logger="openlaw.retrieval.search"):
        result = search_many(
            client, "http://127.0.0.1:6333",
            (("raw question", [0.1] * 1024), ("speedy disposal", [0.2] * 1024)),
            limit=16, statute_floor=8,
        )

    assert [chunk.chunk_id for chunk in result] == ["a1"]
    assert "rewrite" in caplog.text


def test_a_failing_original_query_still_fails_the_search() -> None:
    class _AlwaysFails:
        def post(self, url, json, timeout):
            raise httpx.ConnectError("qdrant down")

    with pytest.raises(httpx.ConnectError):
        search_many(
            _AlwaysFails(), "http://127.0.0.1:6333",
            (("raw question", [0.1] * 1024), ("speedy disposal", [0.2] * 1024)),
            limit=16, statute_floor=8,
        )


# --- per-collection filters: a court filter must not reach the statutes -------


def _requests_by_collection(client: _FakeClient) -> dict[str, dict[str, Any]]:
    """The FIRST body sent to each collection.

    First, not last: the judgments collection now receives two requests -- the
    binding `must` one and the persuasive `must_not` one, in that order -- and
    keying on the last would silently hand every caller here the persuasive
    request instead of the one they are asserting about.
    """
    bodies: dict[str, dict[str, Any]] = {}
    for url, body in client.requests:
        for collection in SEARCH_COLLECTIONS:
            if collection in url:
                bodies.setdefault(collection, body)
    return bodies


def test_the_court_filter_reaches_only_the_high_court_collection() -> None:
    """Statute chunks carry no `court_code`, so sending that filter to the
    statutes collection matched nothing: scoping a query to a High Court used
    to delete every statute from the answer."""
    client = _FakeClient({})
    search(
        client, "http://q", "rent arrears", [0.1] * 1024, limit=8, court_codes=("3_22",)
    )

    bodies = _requests_by_collection(client)
    assert bodies[HC_COLLECTION]["filter"]["must"][0]["key"] == "court_code"
    assert "court_code" not in str(bodies[ACTS_INDIA_V1].get("filter", {}))
    assert "filter" not in bodies[SC_COLLECTION]


def test_statutes_are_scoped_to_central_law_and_the_courts_own_states() -> None:
    """State rent-control Acts are near-identical in wording, so nothing but a
    jurisdiction filter stops Maharashtra's Act answering a Haryana question."""
    client = _FakeClient({})
    search(
        client, "http://q", "rent arrears", [0.1] * 1024, limit=8, court_codes=("3_22",)
    )

    condition = _requests_by_collection(client)[ACTS_INDIA_V1]["filter"]["must"][0]
    assert condition["key"] == "state"
    assert set(condition["match"]["any"]) == {
        "central",
        "punjab",
        "haryana",
        "chandigarh",
    }


def test_an_unscoped_query_leaves_statutes_unfiltered() -> None:
    client = _FakeClient({})
    search(client, "http://q", "rent arrears", [0.1] * 1024, limit=8, court_codes=None)
    assert "filter" not in _requests_by_collection(client)[ACTS_INDIA_V1]


# --- sparse query: jurisdiction is a filter, not a search term ---------------


def test_state_names_are_dropped_from_the_sparse_query() -> None:
    """Jurisdiction is expressed structurally by the filters above. Spending
    sparse weight on it instead matches judgment captions ("IN THE HIGH COURT
    OF PUNJAB AND HARYANA"), which carry no reasoning."""
    sparse = build_sparse_query_vector("rent arrears in haryana")
    assert token_index("haryana") not in sparse["indices"]
    assert token_index("rent") in sparse["indices"]


def test_court_words_survive_the_sparse_query() -> None:
    """`contempt of court` is a legal concept, not jurisdiction noise."""
    sparse = build_sparse_query_vector("contempt of court")
    assert token_index("contempt") in sparse["indices"]
    assert token_index("court") in sparse["indices"]


def test_document_tokenisation_still_keeps_state_names() -> None:
    """The corpus's BM25 vectors were built with this tokeniser. Dropping a
    token here rather than in the query path would silently invalidate every
    sparse vector in the published corpus."""
    assert "haryana" in tokenise("IN THE HIGH COURT OF PUNJAB AND HARYANA")


# --- persuasive authority: other High Courts' case law, separately labelled --


class _FilterAwareClient:
    """Answers per collection AND per filter shape, so the two requests sent to
    the judgments collection can be told apart.

    `_FakeClient` keys only on the collection in the URL, which cannot
    distinguish the binding (`must`) request from the persuasive (`must_not`)
    one -- both would get the same canned hits and the merge would silently
    keep whichever arrived first.
    """

    def __init__(
        self,
        statutes: list[dict[str, Any]] | None = None,
        supreme: list[dict[str, Any]] | None = None,
        binding: list[dict[str, Any]] | None = None,
        persuasive: list[dict[str, Any]] | None = None,
    ) -> None:
        self._statutes = statutes or []
        self._supreme = supreme or []
        self._binding = binding or []
        self._persuasive = persuasive or []
        self.requests: list[tuple[str, dict[str, Any]]] = []

    def post(self, url: str, json: dict[str, Any], timeout: float) -> _FakeResponse:
        self.requests.append((url, json))
        if HC_COLLECTION in url:
            condition = json.get("filter") or {}
            if "must_not" in condition:
                return _FakeResponse(self._persuasive)
            return _FakeResponse(self._binding)
        if ACTS_INDIA_V1 in url:
            return _FakeResponse(self._statutes)
        if SC_COLLECTION in url:
            return _FakeResponse(self._supreme)
        return _FakeResponse([])

    def hc_filters(self) -> list[dict[str, Any]]:
        return [
            body.get("filter") or {}
            for url, body in self.requests
            if HC_COLLECTION in url
        ]


def _hc_point(chunk_id: str, court_code: str, score: float = 0.5) -> dict[str, Any]:
    return {
        "score": score,
        "payload": {
            "chunk_id": chunk_id,
            "case_id": f"case-{chunk_id}",
            "court_code": court_code,
            "text": f"judgment text {chunk_id}",
            "source_url": f"https://s3.amazonaws.com/{chunk_id}",
        },
    }


def test_a_scoped_query_asks_the_judgments_collection_twice() -> None:
    """Once for the reader's own High Court (`must`) and once for every other
    High Court (`must_not`).

    Two requests rather than one unfiltered request, because an unfiltered
    query cannot guarantee the reader's own court any slots at all -- 24 other
    High Courts outnumber it, and its judgments are the ones that bind.
    """
    client = _FilterAwareClient()

    search(client, "http://q", "rent arrears", [0.1] * 1024, limit=8,
           court_codes=("3_22",))

    filters = client.hc_filters()
    assert len(filters) == 2
    binding, persuasive = filters
    assert binding["must"][0]["key"] == "court_code"
    assert binding["must"][0]["match"]["any"] == ["3_22"]
    assert persuasive["must_not"][0]["key"] == "court_code"
    assert persuasive["must_not"][0]["match"]["any"] == ["3_22"]


def test_the_persuasive_request_never_reaches_the_statutes_collection() -> None:
    """A statute of one state does not apply in another, so the `must_not`
    widening is for case law ONLY -- the statutes request keeps carrying just
    its `state` filter."""
    client = _FilterAwareClient()

    search(client, "http://q", "rent arrears", [0.1] * 1024, limit=8,
           court_codes=("3_22",))

    statute_bodies = [
        body for url, body in client.requests if ACTS_INDIA_V1 in url
    ]
    assert len(statute_bodies) == 1
    condition = statute_bodies[0]["filter"]
    assert "must_not" not in condition
    assert condition["must"][0]["key"] == "state"


def test_an_unscoped_query_asks_for_no_judgments_at_all() -> None:
    """With no jurisdiction known there is no binding/persuasive line to draw,
    so the High Court gate stays shut -- including for persuasive authority."""
    client = _FilterAwareClient(persuasive=[_hc_point("p1", "29_3")])

    result = search(client, "http://q", "rent arrears", [0.1] * 1024, limit=8)

    assert client.hc_filters() == []
    assert all(chunk.chunk_id != "p1" for chunk in result)


def test_other_high_courts_judgments_are_tagged_persuasive() -> None:
    """The reader asked about Punjab & Haryana; a Karnataka judgment is real
    authority for them, but it does not bind."""
    client = _FilterAwareClient(
        binding=[_hc_point("own", "3_22", score=0.9)],
        persuasive=[_hc_point("other", "29_3", score=0.9)],
    )

    result = search(client, "http://q", "rent arrears", [0.1] * 1024, limit=8,
                    court_codes=("3_22",))

    by_id = {chunk.chunk_id: chunk for chunk in result}
    assert by_id["own"].authority is Authority.BINDING
    assert by_id["other"].authority is Authority.PERSUASIVE


def test_statutes_and_supreme_court_judgments_always_bind() -> None:
    """Statutes are already scoped by `state`, and the Supreme Court binds
    nationwide -- neither can ever be merely persuasive."""
    client = _FilterAwareClient(
        statutes=[
            {
                "score": 0.5,
                "payload": {
                    "chunk_id": "a1",
                    "text": "provision text",
                    "source_url": "https://indiacode.nic.in/a1",
                },
            }
        ],
        supreme=[
            {
                "score": 0.5,
                "payload": {
                    "chunk_id": "s1",
                    "case_id": "sc-1",
                    "text": "supreme court text",
                    "source_url": "https://s3.amazonaws.com/s1",
                },
            }
        ],
    )

    result = search(client, "http://q", "rent arrears", [0.1] * 1024, limit=8,
                    court_codes=("3_22",))

    by_id = {chunk.chunk_id: chunk for chunk in result}
    assert by_id["a1"].authority is Authority.BINDING
    assert by_id["s1"].authority is Authority.BINDING


def test_search_many_also_splits_binding_from_persuasive_judgments() -> None:
    """The production path is `search_many` (question plus rewrites), so the
    split must hold there too -- not only in single-query `search`."""
    client = _FilterAwareClient(
        binding=[_hc_point("own", "3_22", score=0.9)],
        persuasive=[_hc_point("other", "29_3", score=0.9)],
    )

    result = search_many(
        client,
        "http://q",
        (("rent arrears", [0.1] * 1024), ("eviction notice", [0.2] * 1024)),
        limit=8,
        statute_floor=2,
        court_codes=("3_22",),
    )

    by_id = {chunk.chunk_id: chunk for chunk in result}
    assert by_id["own"].authority is Authority.BINDING
    assert by_id["other"].authority is Authority.PERSUASIVE


def test_only_registered_high_court_codes_scope_the_judgments_requests() -> None:
    """A caller may pass the Supreme Court's code alongside a High Court's.
    `must_not` must exclude only the High Court, or the persuasive request
    would be narrowed by a code the collection never carries."""
    client = _FilterAwareClient()

    search(client, "http://q", "theft", [0.1] * 1024, limit=5,
           court_codes=("3_22", "SCI"))

    binding, persuasive = client.hc_filters()
    assert binding["must"][0]["match"]["any"] == ["3_22"]
    assert persuasive["must_not"][0]["match"]["any"] == ["3_22"]


# --- what a chunk cites ------------------------------------------------------

_HOSTED = "https://acts-india.vaquill.ai/REG_MCA_mcanotifications14300gsr259e/act.pdf"


def _provision(**payload: object) -> dict:
    base = {"chunk_id": "c1", "text": "Pre-work experience.", "title": "G.S.R.259 (E)"}
    return {"payload": {**base, **payload}, "score": 0.5}


def test_an_mca_passage_cites_the_hosted_copy_marked_unofficial() -> None:
    chunk = chunk_from_point(_provision(source_url="14300", pdf_url=_HOSTED))

    assert chunk is not None
    assert chunk.source_url == _HOSTED
    assert chunk.official_source is False


def test_a_government_source_is_official() -> None:
    chunk = chunk_from_point(_provision(source_url="https://rbi.org.in/Scripts/x.aspx?id=1"))

    assert chunk is not None
    assert chunk.official_source is True


def test_a_passage_with_nothing_citable_is_dropped() -> None:
    assert chunk_from_point(_provision(source_url="14300")) is None
