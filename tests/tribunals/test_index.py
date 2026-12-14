"""Turning a kept tribunal decision into Qdrant points for `tribunals_v1`."""

from __future__ import annotations

from openlaw.documents.extract import chunk_text
from openlaw.index.sparse import SPARSE_VECTOR_NAME
from openlaw.index.upsert import point_id
from openlaw.tribunals.index import (
    TARGET_CHUNK_CHARS,
    TRIBUNALS_COLLECTION,
    build_tribunal_collection_payload,
    decision_chunks,
    tribunal_point,
)

ROW = {
    "forum": "drat",
    "tribunal_id": 100,
    "tribunal_name": "DEBT RECOVERY APPELLATE TRIBUNAL - DELHI",
    "diary_number": "1679/2025",
    "case_number": "",
    "applicant": "PC JEWELLER LTD",
    "respondent": "STATE BANK OF INDIA & ORS.",
    "pronounced_by": "Justice Anil Kumar Srivastava",
    "order_date": "2025-10-07",
    "source_url": "https://cis.drt.gov.in/drtlive/view-document/L3VwbG9hZHM=",
    "sha256": "ab" * 32,
    "ocr_pages": [1, 2],
    "page_count": 10,
}


class TestChunkText:
    def test_the_upload_default_is_unchanged(self) -> None:
        text = "\n\n".join(["word " * 100] * 6)
        assert max(len(chunk) for chunk in chunk_text(text)) <= 1200

    def test_a_larger_limit_makes_fewer_chunks_on_paragraph_boundaries(self) -> None:
        paragraphs = [f"Paragraph {i}. " + "reasoning " * 60 for i in range(10)]
        chunks = chunk_text("\n\n".join(paragraphs), max_chars=TARGET_CHUNK_CHARS)
        assert all(len(chunk) <= TARGET_CHUNK_CHARS for chunk in chunks)
        assert len(chunks) < len(paragraphs)
        assert all(chunk.startswith("Paragraph") for chunk in chunks), "never split mid-paragraph when it fits"


class TestDecisionChunks:
    def test_chunks_carry_stable_ids_and_the_decision_id(self) -> None:
        text = "\n\n".join(["The appellant contended that the sale notice was defective. " * 30] * 4)

        chunks = decision_chunks(ROW, text)

        assert len(chunks) >= 2
        assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
        assert chunks[0].chunk_id == f"drat:{'ab' * 8}:0"
        assert {c.case_id for c in chunks} == {f"drat:{'ab' * 8}"}
        assert decision_chunks(ROW, text) == chunks, "same input, same chunks"


class TestPoint:
    def test_the_point_carries_what_a_citation_and_a_filter_need(self) -> None:
        chunk = decision_chunks(ROW, "The appeal is allowed for the reasons given above.")[0]

        point = tribunal_point(ROW, chunk, [0.1, 0.2], {"indices": [1], "values": [1.0]}, "v2026.12")

        assert point["id"] == point_id(chunk.chunk_id)
        assert set(point["vector"]) == {"dense", SPARSE_VECTOR_NAME}
        payload = point["payload"]
        assert payload["forum"] == "drat"
        assert payload["tribunal_name"] == "DEBT RECOVERY APPELLATE TRIBUNAL - DELHI"
        assert payload["title"] == "PC JEWELLER LTD v. STATE BANK OF INDIA & ORS."
        assert payload["judges"] == ["Justice Anil Kumar Srivastava"]
        assert payload["decision_date"] == "2025-10-07"
        assert payload["source_url"] == ROW["source_url"]
        assert payload["case_id"] == chunk.case_id
        assert payload["ocr"] is True
        assert payload["corpus_version"] == "v2026.12"

    def test_the_collection_matches_the_high_court_geometry(self) -> None:
        body = build_tribunal_collection_payload()

        assert body["vectors"]["dense"]["size"] == 1024
        assert body["sparse_vectors"][SPARSE_VECTOR_NAME]["modifier"] == "idf"
        assert TRIBUNALS_COLLECTION == "tribunals_v1"
