"""The rules the MCP tools enforce, tested without a transport.

Two properties carry the most weight here. A judgment must reassemble
*identically* every time, because the consuming workspace verifies a citation
by checking the quote occurs verbatim in the document it fetched -- and it
fetches twice, once for the answer and once for the citation panel. And a
search must not answer a question about one state with another state's
authority, so an unrecognised state is refused rather than silently widened.
"""

from __future__ import annotations

from typing import Any

import pytest

from openlaw.config import Settings
from openlaw.index.hc_upsert import HC_COLLECTION
from openlaw.index.upsert import SC_COLLECTION
from openlaw.mcp import service
from openlaw.mcp.schemas import (
    SOURCE_HC,
    SOURCE_SC,
    SOURCE_STATUTE,
    TRUNCATION_NOTICE,
)
from openlaw.mcp.service import (
    DocumentNotFoundError,
    UnknownStateError,
    fetch_full_judgment,
    get_document,
    list_indian_jurisdictions,
    search_indian_law,
    source_for_chunk,
)
from openlaw.retrieval.context import ChunkKind, RetrievedChunk

URL = "http://qdrant:6333"
#: Delhi's High Court, per `court_codes_for_state("Delhi")`.
DELHI_COURT_CODE = "7_26"


def _settings(**overrides: Any) -> Settings:
    return Settings(
        vaquill_root="/tmp/v", kanoongpt_root="/tmp/k", qdrant_url=URL, **overrides
    )


class _Embedder:
    def __init__(self) -> None:
        self.seen: list[str] = []

    def embed_query(self, text: str) -> list[float]:
        self.seen.append(text)
        return [0.1, 0.2, 0.3]


def _chunk(
    chunk_id: str,
    text: str = "some law",
    kind: ChunkKind = ChunkKind.JUDGMENT,
    case_id: str | None = "C1",
    court_code: str | None = None,
    score: float = 0.9,
    source_url: str = "https://example.gov.in/x",
    **extra: Any,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        text=text,
        source_url=source_url,
        score=score,
        kind=kind,
        case_id=case_id,
        court_code=court_code,
        **extra,
    )


class _ScrollResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def json(self) -> dict[str, Any]:
        return self._payload

    def raise_for_status(self) -> None:
        return None


class _ScrollClient:
    """Serves pages of points, recording the bodies it was asked for."""

    def __init__(self, pages: list[list[dict[str, Any]]]) -> None:
        self.pages = pages
        self.bodies: list[dict[str, Any]] = []

    def post(self, url: str, json: dict[str, Any]) -> _ScrollResponse:
        self.bodies.append(json)
        index = len(self.bodies) - 1
        points = self.pages[index] if index < len(self.pages) else []
        nxt = index + 1 if index + 1 < len(self.pages) else None
        return _ScrollResponse({"result": {"points": points, "next_page_offset": nxt}})


def _point(chunk_index: int, chunk_id: str, text: str, case_id: str = "C1") -> dict[str, Any]:
    return {
        "payload": {
            "chunk_id": chunk_id,
            "chunk_index": chunk_index,
            "text": text,
            "case_id": case_id,
            "source_url": "https://example.gov.in/judgment",
            "decision_date": "2017-08-24",
        },
        "score": 0.5,
    }


class TestSourceMapping:
    def test_a_provision_is_a_statute(self) -> None:
        chunk = _chunk("c1", kind=ChunkKind.PROVISION, case_id=None)

        assert source_for_chunk(chunk) == SOURCE_STATUTE

    def test_a_judgment_with_a_known_court_code_is_a_high_court(self) -> None:
        assert source_for_chunk(_chunk("c1", court_code=DELHI_COURT_CODE)) == SOURCE_HC

    def test_a_judgment_with_no_court_code_is_the_supreme_court(self) -> None:
        # The Supreme Court binds nationwide and carries no court_code; the
        # shared HC collection is what court_code exists to distinguish.
        assert source_for_chunk(_chunk("c1", court_code=None)) == SOURCE_SC


class TestSearch:
    def test_each_judgment_appears_once_however_many_chunks_matched(
        self, monkeypatch
    ) -> None:
        """Several chunks of one judgment routinely match one query.

        Returning them separately would spend the caller's limit re-listing
        one case instead of showing it others.
        """
        monkeypatch.setattr(
            service,
            "search_many",
            lambda *a, **k: (
                _chunk("c1", text="first passage", case_id="C1", score=0.9),
                _chunk("c2", text="second passage", case_id="C1", score=0.8),
                _chunk("c3", text="other case", case_id="C2", score=0.7),
            ),
        )

        hits = search_indian_law(object(), _Embedder(), _settings(), "bail")

        assert [h.source_id for h in hits] == ["C1", "C2"]
        assert hits[0].snippet == "first passage", "the best-ranked chunk is kept"
        assert hits[0].chunk_id == "c1"

    def test_a_statute_is_addressed_by_chunk_and_a_judgment_by_case(
        self, monkeypatch
    ) -> None:
        monkeypatch.setattr(
            service,
            "search_many",
            lambda *a, **k: (
                _chunk("prov-1", kind=ChunkKind.PROVISION, case_id=None),
                _chunk("jud-1", case_id="C9"),
            ),
        )

        hits = search_indian_law(object(), _Embedder(), _settings(), "q")

        assert (hits[0].source, hits[0].source_id) == (SOURCE_STATUTE, "prov-1")
        assert (hits[1].source, hits[1].source_id) == (SOURCE_SC, "C9")

    def test_naming_a_state_scopes_the_search_to_its_high_courts(
        self, monkeypatch
    ) -> None:
        captured: dict[str, Any] = {}

        def fake_search(*args: Any, **kwargs: Any) -> tuple[RetrievedChunk, ...]:
            captured.update(kwargs)
            return ()

        monkeypatch.setattr(service, "search_many", fake_search)

        search_indian_law(object(), _Embedder(), _settings(), "q", state="Delhi")

        assert captured["court_codes"] == (DELHI_COURT_CODE,)

    def test_an_unscoped_search_passes_no_court_codes(self, monkeypatch) -> None:
        captured: dict[str, Any] = {}
        monkeypatch.setattr(
            service, "search_many", lambda *a, **k: captured.update(k) or ()
        )

        search_indian_law(object(), _Embedder(), _settings(), "q")

        assert captured["court_codes"] is None

    def test_an_unknown_state_is_refused_not_silently_widened(self) -> None:
        """Answering a Kerala question with Delhi authority is the failure
        this prevents."""
        with pytest.raises(UnknownStateError) as exc_info:
            search_indian_law(object(), _Embedder(), _settings(), "q", state="Narnia")

        assert "list_indian_jurisdictions" in str(exc_info.value)

    def test_limit_and_floor_are_clamped_to_sane_bounds(self, monkeypatch) -> None:
        captured: dict[str, Any] = {}
        monkeypatch.setattr(
            service, "search_many", lambda *a, **k: captured.update(k) or ()
        )

        search_indian_law(
            object(), _Embedder(), _settings(), "q", limit=999, statute_floor=999
        )

        assert captured["limit"] == 25
        assert captured["statute_floor"] <= captured["limit"]

    def test_the_query_is_embedded_once(self, monkeypatch) -> None:
        monkeypatch.setattr(service, "search_many", lambda *a, **k: ())
        embedder = _Embedder()

        search_indian_law(object(), embedder, _settings(), "territorial jurisdiction")

        assert embedder.seen == ["territorial jurisdiction"]


class TestFullJudgmentAssembly:
    def test_chunks_are_ordered_by_chunk_index_not_scroll_order(self) -> None:
        """chunk_id sorts lexically, which puts chunk 10 before chunk 2."""
        client = _ScrollClient(
            [[_point(2, "c-2", "second"), _point(10, "c-10", "tenth"), _point(1, "c-1", "first")]]
        )

        doc = fetch_full_judgment(client, URL, SC_COLLECTION, "C1", 100_000)

        assert doc is not None
        assert doc.text == "first\n\nsecond\n\ntenth"

    def test_every_page_of_a_long_judgment_is_collected(self) -> None:
        client = _ScrollClient(
            [[_point(1, "c-1", "alpha")], [_point(2, "c-2", "beta")], []]
        )

        doc = fetch_full_judgment(client, URL, SC_COLLECTION, "C1", 100_000)

        assert doc is not None
        assert doc.text == "alpha\n\nbeta"
        assert doc.metadata.chunk_count == 2
        assert client.bodies[1]["offset"] == 1, "the next page was requested by offset"

    def test_the_scroll_filters_on_case_id(self) -> None:
        client = _ScrollClient([[_point(1, "c-1", "x")]])

        fetch_full_judgment(client, URL, SC_COLLECTION, "2017_INSC_123", 100_000)

        assert client.bodies[0]["filter"] == {
            "must": [{"key": "case_id", "match": {"value": "2017_INSC_123"}}]
        }
        assert client.bodies[0]["with_vector"] is False, "vectors are dead weight here"

    def test_assembly_is_byte_identical_across_calls(self) -> None:
        """The property citation verification rests on: the panel re-fetch
        must produce exactly what the answer quoted."""
        pages = [[_point(3, "c-3", "gamma"), _point(1, "c-1", "alpha"), _point(2, "c-2", "beta")]]

        first = fetch_full_judgment(_ScrollClient(pages), URL, SC_COLLECTION, "C1", 100_000)
        second = fetch_full_judgment(_ScrollClient(pages), URL, SC_COLLECTION, "C1", 100_000)

        assert first is not None and second is not None
        assert first.text == second.text

    def test_an_over_long_judgment_is_cut_and_says_so_in_the_body(self) -> None:
        client = _ScrollClient([[_point(1, "c-1", "word " * 500)]])

        doc = fetch_full_judgment(client, URL, SC_COLLECTION, "C1", 400)

        assert doc is not None
        assert len(doc.text) <= 400
        assert doc.text.endswith(TRUNCATION_NOTICE)
        # The consumer rejects a payload flagged truncated, so the flag stays
        # false and the notice carries the fact instead.
        assert doc.text_truncated is False

    def test_a_judgment_that_fits_is_not_marked_or_cut(self) -> None:
        client = _ScrollClient([[_point(1, "c-1", "short")]])

        doc = fetch_full_judgment(client, URL, SC_COLLECTION, "C1", 100_000)

        assert doc is not None
        assert doc.text == "short"
        assert TRUNCATION_NOTICE not in doc.text

    def test_a_case_with_no_chunks_is_not_found(self) -> None:
        assert fetch_full_judgment(_ScrollClient([[]]), URL, SC_COLLECTION, "X", 100) is None

    def test_the_caption_in_the_text_becomes_the_title(self) -> None:
        # A citation panel headed "1963_INSC_244" is useless to a reader
        # checking a quote; the judgment's own caption is not.
        client = _ScrollClient(
            [[_point(1, "c-1", "Case: A versus B [1964] 5 S.C.R. 683\nbody text")]]
        )

        doc = fetch_full_judgment(client, URL, SC_COLLECTION, "C1", 100_000)

        assert doc is not None
        assert doc.title == "A versus B [1964] 5 S.C.R. 683"

    def test_without_a_caption_the_title_falls_back_to_id_and_date(self) -> None:
        client = _ScrollClient([[_point(1, "c-1", "no caption here")]])

        doc = fetch_full_judgment(client, URL, SC_COLLECTION, "C1", 100_000)

        assert doc is not None
        assert doc.title == "C1 (2017-08-24)"


class TestGetDocument:
    def test_a_statute_is_fetched_by_id_without_scrolling(self, monkeypatch) -> None:
        monkeypatch.setattr(
            service,
            "fetch_chunks_by_id",
            lambda *a, **k: (
                _chunk("prov-1", text="the provision", kind=ChunkKind.PROVISION, case_id=None),
            ),
        )

        doc = get_document(object(), _settings(), SOURCE_STATUTE, "prov-1")

        assert doc.source == SOURCE_STATUTE
        assert doc.text == "the provision"
        assert doc.metadata.chunk_count == 1

    def test_a_missing_statute_is_reported_not_invented(self, monkeypatch) -> None:
        monkeypatch.setattr(service, "fetch_chunks_by_id", lambda *a, **k: ())

        with pytest.raises(DocumentNotFoundError):
            get_document(object(), _settings(), SOURCE_STATUTE, "nope")

    def test_each_judgment_source_reads_its_own_collection(self, monkeypatch) -> None:
        seen: list[str] = []
        monkeypatch.setattr(
            service,
            "fetch_full_judgment",
            lambda client, url, collection, case_id, max_chars: seen.append(collection)
            or service.DocumentPayload(
                source=SOURCE_SC, source_id=case_id, data_type="case_law",
                title="t", text="x",
            ),
        )

        get_document(object(), _settings(), SOURCE_SC, "C1")
        get_document(object(), _settings(), SOURCE_HC, "C2")

        assert seen == [SC_COLLECTION, HC_COLLECTION]

    def test_an_unknown_source_is_rejected(self) -> None:
        with pytest.raises(ValueError):
            get_document(object(), _settings(), "openlaw_district", "C1")

    def test_the_configured_character_cap_is_what_reaches_assembly(
        self, monkeypatch
    ) -> None:
        seen: dict[str, Any] = {}
        monkeypatch.setattr(
            service,
            "fetch_full_judgment",
            lambda client, url, collection, case_id, max_chars: seen.update(
                max_chars=max_chars
            )
            or service.DocumentPayload(
                source=SOURCE_SC, source_id=case_id, data_type="case_law",
                title="t", text="x",
            ),
        )

        get_document(object(), _settings(mcp_max_document_chars=1234), SOURCE_SC, "C1")

        assert seen["max_chars"] == 1234


class TestJurisdictions:
    def test_it_lists_exactly_what_the_state_argument_accepts(self) -> None:
        from openlaw.corpus.high_courts import state_slug

        listed = list_indian_jurisdictions()

        assert listed.states, "a model with no list would have to guess"
        for state in listed.states:
            assert state_slug(state) is not None, f"{state} is not accepted"

    def test_all_twenty_five_high_courts_are_listed(self) -> None:
        assert len(list_indian_jurisdictions().high_courts) == 25


class TestUnofficialCopies:
    """A provision that cites Vaquill's hosted copy says so to MCP clients too,
    so a client never presents a private mirror as the government's text."""

    HOSTED = "https://acts-india.vaquill.ai/REG_MCA_x/act.pdf"

    def test_a_search_hit_flags_a_hosted_copy(self, monkeypatch) -> None:
        hosted = _chunk("mca-1", kind=ChunkKind.PROVISION, case_id=None, source_url=self.HOSTED, official_source=False)
        official = _chunk("rbi-1", kind=ChunkKind.PROVISION, case_id=None)
        monkeypatch.setattr(service, "search_many", lambda *a, **k: (hosted, official))

        hits = {hit.chunk_id: hit for hit in search_indian_law(object(), _Embedder(), _settings(), "MCA rules")}

        assert hits["mca-1"].url == self.HOSTED
        assert hits["mca-1"].official_source is False
        assert hits["rbi-1"].official_source is True

    def test_a_fetched_statute_flags_a_hosted_copy(self, monkeypatch) -> None:
        monkeypatch.setattr(
            service,
            "fetch_chunks_by_id",
            lambda *a, **k: (
                _chunk("mca-1", kind=ChunkKind.PROVISION, case_id=None, source_url=self.HOSTED, official_source=False),
            ),
        )

        doc = get_document(object(), _settings(), SOURCE_STATUTE, "mca-1")

        assert doc.official_source is False


class TestTribunalDecisions:
    """A tribunal decision must never come back labelled as a court judgment.

    Regression for an automated security review finding: the source of a
    reassembled document was `SOURCE_HC if collection == HC_COLLECTION else
    SOURCE_SC`, so a tribunal decision fetched in full was labelled a
    Supreme Court judgment -- the most binding authority there is.
    """

    def _tribunal_point(self, index: int, text: str) -> dict[str, Any]:
        point = _point(index, f"drat:abab:{index}", text, case_id="drat:abab")
        point["payload"].update(
            tribunal_name="DEBT RECOVERY APPELLATE TRIBUNAL - DELHI",
            title="PC JEWELLER LTD v. STATE BANK OF INDIA",
            court_code=None,
        )
        return point

    def test_a_tribunal_decision_fetched_in_full_is_labelled_a_tribunal(self) -> None:
        from openlaw.mcp.schemas import SOURCE_TRIBUNAL
        from openlaw.tribunals.index import TRIBUNALS_COLLECTION

        client = _ScrollClient([[self._tribunal_point(0, "first"), self._tribunal_point(1, "second")]])

        doc = fetch_full_judgment(client, URL, TRIBUNALS_COLLECTION, "drat:abab", 100_000)

        assert doc is not None
        assert doc.source == SOURCE_TRIBUNAL, "never SOURCE_SC"
        assert doc.metadata.tribunal == "DEBT RECOVERY APPELLATE TRIBUNAL - DELHI"

    def test_an_unknown_collection_is_an_error_not_the_supreme_court(self) -> None:
        with pytest.raises(ValueError):
            fetch_full_judgment(_ScrollClient([[_point(0, "c", "t")]]), URL, "some_other_collection", "C1", 100_000)

    def test_a_search_hit_names_its_tribunal(self, monkeypatch) -> None:
        chunk = _chunk("drat:abab:0", case_id="drat:abab", tribunal="DEBT RECOVERY APPELLATE TRIBUNAL - DELHI")
        monkeypatch.setattr(service, "search_many", lambda *a, **k: (chunk,))

        hits = search_indian_law(object(), _Embedder(), _settings(), "pre-deposit")

        assert hits[0].source == "openlaw_tribunal"
        assert hits[0].tribunal == "DEBT RECOVERY APPELLATE TRIBUNAL - DELHI"
