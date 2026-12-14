"""Building `tribunals_v1` from collected decisions: which are kept, what is written."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from openlaw.tribunals.build import build_tribunal_index
from openlaw.tribunals.index import TRIBUNALS_COLLECTION

REASONED = (
    "Learned counsel for the appellant contended that the sale notice was defective under Section 13(2) "
    "of the SARFAESI Act. The respondent bank submitted that it complied with Rule 8. On perusal of the "
    "record, and having considered the submissions, this Tribunal holds that the Supreme Court in ITC "
    "Limited held that a prima facie case must be shown.\n\n"
) * 9 + "In view of the above, the appeal is allowed."
ORDER_SHEET = "None appears for the appellant. List on 29.01.2027."


def _row(sha: str, **extra: Any) -> dict[str, Any]:
    return {
        "forum": "drat", "tribunal_id": 100, "tribunal_name": "DRAT DELHI", "diary_number": f"{sha[:3]}/2025",
        "case_number": "", "applicant": "A", "respondent": "B", "pronounced_by": "Justice X",
        "order_date": "2025-10-07", "source_url": f"https://cis.drt.gov.in/drtlive/view-document/{sha}",
        "item_no": "1", "sha256": sha, "ocr_pages": [], **extra,
    }


def _collected(tmp_path: Path) -> Path:
    (tmp_path / "text").mkdir()
    rows = [_row("a" * 64), _row("b" * 64), {**_row("a" * 64), "sha256": None, "duplicate_of": "a" * 64}]
    (tmp_path / "text" / f"{'a' * 64}.txt").write_text(REASONED)
    (tmp_path / "text" / f"{'b' * 64}.txt").write_text(ORDER_SHEET)
    (tmp_path / "decisions.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return tmp_path


class _Embedder:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.texts.extend(texts)
        return [[0.1] * 4 for _ in texts]


class _Response:
    def __init__(self, status: int = 200) -> None:
        self.status_code = status

    def raise_for_status(self) -> None:
        return None


class _Qdrant:
    def __init__(self) -> None:
        self.created: list[dict] = []
        self.indexes: list[str] = []
        self.points: list[dict] = []

    def put(self, url: str, **kwargs: Any) -> _Response:
        if url.endswith(f"/collections/{TRIBUNALS_COLLECTION}"):
            self.created.append(kwargs["json"])
        elif url.endswith("/index"):
            self.indexes.append(kwargs["json"]["field_name"])
        elif url.endswith("/points"):
            self.points.extend(kwargs["json"]["points"])
        return _Response()


def test_only_reasoned_unique_decisions_are_indexed(tmp_path: Path) -> None:
    qdrant, embedder = _Qdrant(), _Embedder()

    report = build_tribunal_index(_collected(tmp_path), qdrant, embedder, "http://q", "v2026.12")

    assert report == {"decisions": 2, "duplicates": 1, "kept": 1, "dropped_procedural": 1, "chunks": len(qdrant.points)}
    assert {p["payload"]["case_id"] for p in qdrant.points} == {f"drat:{'a' * 16}"}
    assert ORDER_SHEET not in "".join(embedder.texts), "an order sheet is never embedded"


def test_the_collection_and_its_indexes_are_made(tmp_path: Path) -> None:
    qdrant = _Qdrant()

    build_tribunal_index(_collected(tmp_path), qdrant, _Embedder(), "http://q", "v2026.12")

    assert len(qdrant.created) == 1
    assert set(qdrant.indexes) == {"case_id", "forum"}


def test_every_point_has_dense_and_sparse_vectors(tmp_path: Path) -> None:
    qdrant = _Qdrant()

    build_tribunal_index(_collected(tmp_path), qdrant, _Embedder(), "http://q", "v2026.12")

    assert qdrant.points and all(set(p["vector"]) == {"dense", "sparse"} for p in qdrant.points)
    assert all(p["payload"]["corpus_version"] == "v2026.12" for p in qdrant.points)


def test_repeat_listings_of_one_pdf_are_counted_once_even_unmarked(tmp_path: Path) -> None:
    """A log written before deduplication existed carries no `duplicate_of`."""
    collected = _collected(tmp_path)
    rows = [json.loads(line) for line in (collected / "decisions.jsonl").read_text().splitlines()]
    rows = [r for r in rows if not r.get("duplicate_of")] + [_row("a" * 64, diary_number="999/2025")]
    (collected / "decisions.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")

    report = build_tribunal_index(collected, _Qdrant(), _Embedder(), "http://q", "v2026.12")

    assert report["decisions"] == 2 and report["duplicates"] == 1 and report["kept"] == 1
