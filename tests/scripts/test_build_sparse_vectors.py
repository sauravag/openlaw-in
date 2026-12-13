"""Adding the regulator instruments that cite Vaquill's hosted copy.

137,441 provisions were left out of `acts_india_v1` because they had no
government URL. They now cite the copy Vaquill hosts, so `--add-hosted`
copies exactly those -- and only those -- without rewriting the 915,000
points already published.
"""

from __future__ import annotations

from typing import Any

import pytest

from scripts import build_sparse_vectors as build

HOSTED = "https://acts-india.vaquill.ai/{}/act.pdf"


def _point(pid: int, source_url: str, pdf_id: str | None = None) -> dict[str, Any]:
    payload = {"chunk_id": f"c{pid}", "text": "the regulation applies", "source_url": source_url}
    if pdf_id:
        payload["pdf_url"] = HOSTED.format(pdf_id)
    return {"id": pid, "payload": payload, "vector": {"dense": [0.1, 0.2]}}


class _Response:
    def __init__(self, body: dict[str, Any]) -> None:
        self._body = body
        self.status_code = 200

    def json(self) -> dict[str, Any]:
        return self._body

    def raise_for_status(self) -> None:
        return None


class _Qdrant:
    """One page of `acts_india` points; records what is written to v1."""

    def __init__(self, points: list[dict[str, Any]]) -> None:
        self.points = points
        self.written: list[dict[str, Any]] = []

    def post(self, url: str, json: dict[str, Any]) -> _Response:
        assert url.endswith("/collections/acts_india/points/scroll"), "the source is only read"
        page = self.points if json.get("offset") is None else []
        return _Response({"result": {"points": page, "next_page_offset": None}})

    def put(self, url: str, json: dict[str, Any]) -> _Response:
        if url.endswith("/points?wait=true"):
            self.written.extend(json["points"])
        return _Response({"result": True})


@pytest.fixture(autouse=True)
def _checkpoint_in_tmp(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(build, "CHECKPOINT_PATH", tmp_path / "sparse_checkpoint.json")


SOURCE = [
    _point(1, "https://rbi.org.in/Scripts/x.aspx?id=1", "REG_RBI_1"),  # official: already in v1
    _point(2, "", "REG_TRAI_2"),  # no URL: previously excluded
    _point(3, "14300", "REG_MCA_3"),  # bare id: in v1 with a broken link
    _point(4, "", None),  # nothing citable at all
]


def test_add_hosted_copies_only_the_instruments_that_cite_a_hosted_copy() -> None:
    qdrant = _Qdrant(SOURCE)

    copied, skipped = build.rebuild_into_copy(
        qdrant, "http://q", 100.0, "v2026.08", include=build.cites_hosted_copy, checkpoint_key=build.HOSTED_CHECKPOINT
    )

    assert sorted(point["id"] for point in qdrant.written) == [2, 3]
    assert (copied, skipped) == (2, 2)


def test_copied_points_keep_their_vectors_and_gain_bm25() -> None:
    qdrant = _Qdrant(SOURCE)

    build.rebuild_into_copy(qdrant, "http://q", 100.0, "v2026.08", include=build.cites_hosted_copy, checkpoint_key=build.HOSTED_CHECKPOINT)

    vector = qdrant.written[0]["vector"]
    assert vector["dense"] == [0.1, 0.2], "the publisher's embedding is copied, not recomputed"
    assert build.SPARSE_VECTOR_NAME in vector
    assert qdrant.written[0]["payload"]["corpus_version"] == "v2026.08"


def test_the_default_copy_now_includes_hosted_copies_but_never_the_uncitable() -> None:
    qdrant = _Qdrant(SOURCE)

    build.rebuild_into_copy(qdrant, "http://q", 100.0, "v2026.08")

    assert sorted(point["id"] for point in qdrant.written) == [1, 2, 3]


def test_add_hosted_keeps_its_own_checkpoint() -> None:
    build.write_checkpoint(build.ACTS_TARGET, None, 961_136, "v2026.08")
    qdrant = _Qdrant(SOURCE)

    build.rebuild_into_copy(qdrant, "http://q", 100.0, "v2026.08", include=build.cites_hosted_copy, checkpoint_key=build.HOSTED_CHECKPOINT)

    assert qdrant.written, "a finished full copy's checkpoint does not stop the hosted pass"
    assert build.read_checkpoint(build.HOSTED_CHECKPOINT)["written"] == 2
