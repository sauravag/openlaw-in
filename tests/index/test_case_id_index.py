"""The `case_id` index must be safe to run twice and exact when it runs once.

This is an operator command against a collection holding 31.4 million points,
where building the index takes tens of minutes. Two properties matter more
than anything else it does: re-running it when the index exists must cost one
cheap GET rather than another forty minutes, and the body it sends must match
what this project already uses for a large keyword index
(`openlaw.index.hc_upsert.COURT_CODE_INDEX`).
"""

from __future__ import annotations

from typing import Any

import pytest

from openlaw.index.case_id_index import (
    CASE_ID_FIELD,
    INDEX_BUILD_TIMEOUT_SECONDS,
    INDEXED_COLLECTIONS,
    ensure_all_case_id_indexes,
    ensure_case_id_index,
    has_case_id_index,
)

URL = "http://qdrant:6333"


class _Response:
    def __init__(self, payload: dict[str, Any], status: int = 200) -> None:
        self._payload = payload
        self.status_code = status

    def json(self) -> dict[str, Any]:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _FakeQdrant:
    """Records what was asked of it, and whether the index already exists."""

    def __init__(self, indexed: set[str] | None = None, get_status: int = 200) -> None:
        self.indexed = indexed or set()
        self.get_status = get_status
        self.gets: list[str] = []
        self.puts: list[dict[str, Any]] = []

    def get(self, url: str, **kwargs: Any) -> _Response:
        self.gets.append(url)
        collection = url.rsplit("/", 1)[-1]
        schema = (
            {CASE_ID_FIELD: {"data_type": "keyword"}} if collection in self.indexed else {}
        )
        return _Response({"result": {"payload_schema": schema}}, status=self.get_status)

    def put(self, url: str, **kwargs: Any) -> _Response:
        self.puts.append({"url": url, **kwargs})
        self.indexed.add(url.split("/collections/")[1].split("/")[0])
        return _Response({"result": True})


class TestDetection:
    def test_an_indexed_collection_is_reported_as_indexed(self) -> None:
        client = _FakeQdrant(indexed={"sc_judgments_v1"})

        assert has_case_id_index(client, URL, "sc_judgments_v1") is True

    def test_a_collection_with_no_payload_schema_is_not_indexed(self) -> None:
        assert has_case_id_index(_FakeQdrant(), URL, "hc_judgments_v1") is False

    def test_an_unreadable_collection_raises_rather_than_saying_no(self) -> None:
        """Reporting "no index" for a collection that cannot be read would
        send an operator into an hour-long build against nothing."""
        client = _FakeQdrant(get_status=404)

        with pytest.raises(RuntimeError):
            has_case_id_index(client, URL, "sc_judgments_v1")


class TestEnsure:
    def test_a_missing_index_is_built_with_the_on_disk_keyword_schema(self) -> None:
        client = _FakeQdrant()

        built = ensure_case_id_index(client, URL, "hc_judgments_v1")

        assert built is True
        assert len(client.puts) == 1
        put = client.puts[0]
        assert put["url"] == f"{URL}/collections/hc_judgments_v1/index"
        assert put["params"] == {"wait": "true"}
        assert put["json"] == {
            "field_name": "case_id",
            "field_schema": {"type": "keyword", "on_disk": True},
        }

    def test_the_build_is_given_an_hour_not_an_ordinary_timeout(self) -> None:
        # Qdrant answers only when the index is finished. A default timeout
        # would abandon a build that is progressing perfectly well, and the
        # retry would start it over.
        client = _FakeQdrant()

        ensure_case_id_index(client, URL, "hc_judgments_v1")

        assert client.puts[0]["timeout"] == INDEX_BUILD_TIMEOUT_SECONDS
        assert INDEX_BUILD_TIMEOUT_SECONDS >= 3_600

    def test_re_running_it_costs_one_get_and_builds_nothing(self) -> None:
        """The property that makes this safe to run again when unsure."""
        client = _FakeQdrant(indexed={"hc_judgments_v1"})

        built = ensure_case_id_index(client, URL, "hc_judgments_v1")

        assert built is False
        assert client.puts == [], "no forty-minute rebuild"
        assert len(client.gets) == 1


class TestAllCollections:
    def test_both_judgment_collections_are_covered_and_statutes_are_not(self) -> None:
        # A statutory provision is addressed by its own chunk_id and needs no
        # assembly, so acts_india_v1 has nothing to scroll for.
        assert INDEXED_COLLECTIONS == ("sc_judgments_v1", "hc_judgments_v1")
        assert "acts_india_v1" not in INDEXED_COLLECTIONS
        assert "acts_india" not in INDEXED_COLLECTIONS, "the retired collection"

    def test_it_reports_which_collections_it_actually_built(self) -> None:
        client = _FakeQdrant(indexed={"sc_judgments_v1"})

        result = ensure_all_case_id_indexes(client, URL)

        assert result == {"sc_judgments_v1": False, "hc_judgments_v1": True}

    def test_a_second_run_builds_nothing_at_all(self) -> None:
        client = _FakeQdrant()
        ensure_all_case_id_indexes(client, URL)
        client.puts.clear()

        again = ensure_all_case_id_indexes(client, URL)

        assert again == {"sc_judgments_v1": False, "hc_judgments_v1": False}
        assert client.puts == []
