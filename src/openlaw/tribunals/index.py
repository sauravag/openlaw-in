"""Tribunal decisions as Qdrant points, in their own collection `tribunals_v1`.

Same geometry and models as the High Court collection it is searched beside
-- 1024-dim voyage-4-nano dense vectors, cosine, and BM25 sparse vectors with
the `idf` modifier -- so a tribunal passage and a High Court passage are
scored on the same terms. Chunks are cut on paragraph boundaries at about
the High Court chunk size (median ~3,400 characters).

Ids are deterministic: a decision is `<forum>:<first 16 hex of its PDF's
SHA-256>` (`case_id`, which `get_document` and the payload index use to
reassemble a decision), and a chunk appends its index. Re-indexing the same
PDF therefore updates its points instead of duplicating them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from openlaw.documents.extract import chunk_text
from openlaw.index.qdrant_restore import CollectionSpec, build_collection_payload
from openlaw.index.sparse import SPARSE_VECTOR_NAME
from openlaw.index.upsert import point_id

TRIBUNALS_COLLECTION = "tribunals_v1"

#: About the High Court chunk size (median 3,434, p90 4,193 characters).
TARGET_CHUNK_CHARS = 3500

_DECISION_ID_HEX = 16

#: Payload fields with keyword indexes: `case_id` to reassemble a decision,
#: `forum` to filter to one tribunal.
PAYLOAD_INDEXES = (
    {"field_name": "case_id", "field_schema": {"type": "keyword", "on_disk": True}},
    {"field_name": "forum", "field_schema": {"type": "keyword", "on_disk": True}},
)


@dataclass(frozen=True)
class DecisionChunk:
    chunk_id: str
    case_id: str
    chunk_index: int
    text: str


def build_tribunal_collection_payload(shards: int = 1) -> dict[str, Any]:
    """The create-collection body: the High Court geometry, under this name."""
    spec = CollectionSpec(name=TRIBUNALS_COLLECTION, shards=shards, mirror="")
    return {
        **build_collection_payload(spec),
        "hnsw_config": {"on_disk": True},
        "sparse_vectors": {SPARSE_VECTOR_NAME: {"modifier": "idf", "index": {"on_disk": True}}},
    }


def decision_id(row: dict[str, Any]) -> str:
    return f"{row['forum']}:{row['sha256'][:_DECISION_ID_HEX]}"


def decision_chunks(row: dict[str, Any], text: str) -> tuple[DecisionChunk, ...]:
    """One decision's text as chunks, in reading order."""
    case_id = decision_id(row)
    return tuple(
        DecisionChunk(chunk_id=f"{case_id}:{index}", case_id=case_id, chunk_index=index, text=piece)
        for index, piece in enumerate(chunk_text(text, max_chars=TARGET_CHUNK_CHARS))
    )


def _title(row: dict[str, Any]) -> str | None:
    applicant, respondent = row.get("applicant") or "", row.get("respondent") or ""
    if applicant and respondent:
        return f"{applicant} v. {respondent}"
    return applicant or respondent or None


def tribunal_point(
    row: dict[str, Any],
    chunk: DecisionChunk,
    dense_vector: list[float],
    sparse_vector: dict[str, list],
    corpus_version: str,
) -> dict[str, Any]:
    """The Qdrant point for one chunk of one tribunal decision."""
    judge = row.get("pronounced_by") or ""
    payload: dict[str, Any] = {
        "chunk_id": chunk.chunk_id,
        "case_id": chunk.case_id,
        "chunk_index": chunk.chunk_index,
        "text": chunk.text,
        "forum": row["forum"],
        "tribunal_id": row["tribunal_id"],
        "tribunal_name": row["tribunal_name"],
        "title": _title(row),
        "diary_number": row.get("diary_number") or None,
        "case_number": row.get("case_number") or None,
        "judges": [judge] if judge else [],
        "decision_date": row.get("order_date") or None,
        "source_url": row["source_url"],
        # Some page of this decision was read by OCR, not a text layer, so
        # a later, better reader knows which decisions to revisit.
        "ocr": bool(row.get("ocr_pages")),
        "corpus_version": corpus_version,
    }
    return {
        "id": point_id(chunk.chunk_id),
        "vector": {"dense": dense_vector, SPARSE_VECTOR_NAME: sparse_vector},
        "payload": payload,
    }
