"""Build `tribunals_v1` from collected decisions.

Reads what a crawl wrote (`decisions.jsonl` and `text/<sha256>.txt`, see
`openlaw.tribunals.pilot`), keeps the reasoned decisions
(`openlaw.tribunals.reasoned`) -- an order sheet is never embedded -- skips
repeat listings of one PDF, chunks the rest at the High Court chunk size,
embeds them with the same local voyage-4-nano model as `hc_judgments_v1`,
adds BM25 sparse vectors, and upserts. Point ids are deterministic, so a
re-run updates instead of duplicating.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Protocol

from openlaw.index.sparse import average_token_count, bm25_vector
from openlaw.tribunals.index import (
    PAYLOAD_INDEXES,
    TRIBUNALS_COLLECTION,
    DecisionChunk,
    build_tribunal_collection_payload,
    decision_chunks,
    tribunal_point,
)
from openlaw.tribunals.reasoned import is_reasoned_decision

logger = logging.getLogger(__name__)

#: Chunks per embed-and-upsert round.
BATCH_SIZE = 32
COLLECTION_ALREADY_EXISTS = 409
UPSERT_TIMEOUT_SECONDS = 120


class _Embedder(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...


class _Client(Protocol):
    def put(self, url: str, **kwargs: Any) -> Any: ...


def _ensure_collection(client: _Client, qdrant_url: str) -> None:
    created = client.put(f"{qdrant_url}/collections/{TRIBUNALS_COLLECTION}", json=build_tribunal_collection_payload())
    if created.status_code != COLLECTION_ALREADY_EXISTS:
        created.raise_for_status()
    for index in PAYLOAD_INDEXES:
        client.put(f"{qdrant_url}/collections/{TRIBUNALS_COLLECTION}/index", params={"wait": "true"}, json=index).raise_for_status()


def _kept(collected: Path) -> tuple[list[tuple[dict[str, Any], DecisionChunk]], dict[str, int]]:
    rows = [json.loads(line) for line in (collected / "decisions.jsonl").read_text().splitlines() if line.strip()]
    # One decision per PDF, by content: `duplicate_of` marks repeats in new
    # logs, and the hash catches them in logs written before it existed.
    unique: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        if row.get("duplicate_of") or row["sha256"] in seen:
            continue
        seen.add(row["sha256"])
        unique.append(row)
    chunks: list[tuple[dict[str, Any], DecisionChunk]] = []
    kept = 0
    for row in unique:
        text = (collected / "text" / f"{row['sha256']}.txt").read_text()
        if not is_reasoned_decision(text):
            continue
        kept += 1
        chunks.extend((row, chunk) for chunk in decision_chunks(row, text))
    counts = {
        "decisions": len(unique),
        "duplicates": len(rows) - len(unique),
        "kept": kept,
        "dropped_procedural": len(unique) - kept,
    }
    return chunks, counts


def build_tribunal_index(
    collected: Path, client: _Client, embedder: _Embedder, qdrant_url: str, corpus_version: str
) -> dict[str, int]:
    """Index the reasoned decisions under `collected`; return what happened."""
    chunks, counts = _kept(collected)
    _ensure_collection(client, qdrant_url)
    avg_len = average_token_count(chunk.text for _, chunk in chunks) if chunks else 1.0

    for start in range(0, len(chunks), BATCH_SIZE):
        batch = chunks[start : start + BATCH_SIZE]
        dense = embedder.embed_documents([chunk.text for _, chunk in batch])
        points = [
            tribunal_point(row, chunk, vector, bm25_vector(chunk.text, avg_len), corpus_version)
            for (row, chunk), vector in zip(batch, dense, strict=True)
        ]
        client.put(
            f"{qdrant_url}/collections/{TRIBUNALS_COLLECTION}/points",
            params={"wait": "true"},
            json={"points": points},
            timeout=UPSERT_TIMEOUT_SECONDS,
        ).raise_for_status()
        logger.info("[Tool] indexed %d/%d tribunal chunks", min(start + BATCH_SIZE, len(chunks)), len(chunks))

    return {**counts, "chunks": len(chunks)}
