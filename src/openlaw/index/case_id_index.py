"""The `case_id` payload index that makes full-judgment hydration possible.

A judgment lives in Qdrant as many chunks, each carrying the `case_id` of the
case it came from. Retrieval returns a chunk; reading a judgment means
collecting every chunk that shares its `case_id`. Without a payload index on
that field Qdrant answers such a filter by scanning the collection -- on
`hc_judgments_v1` that is 31.4 million points, which is not a request anybody
can wait for.

With the index it is a keyed lookup, and `openlaw.mcp.service` can assemble a
complete judgment while a caller waits.

`on_disk` matches the `court_code` index `openlaw.index.hc_upsert` already
declares, and for the same reason: an index over a high-cardinality field
across 31.4M points is large, the machine holding this corpus is already
carrying ~325 GB of Qdrant data, and a little lookup latency is worth more
than that much RAM.

This lives apart from `hc_upsert.ensure_hc_collection`, which can only index
`court_code` on a collection it is creating for the first time
(`if created.status_code != COLLECTION_ALREADY_EXISTS`). The collections here
already exist and already hold every point, so the index has to be added
beside them -- a one-off operator action taking tens of minutes on the High
Court collection.

Creating a payload index modifies no point. It builds a lookup beside the
data, so an interrupted run leaves the collection's contents exactly as they
were.
"""

from __future__ import annotations

import logging
from typing import Any, Protocol

logger = logging.getLogger(__name__)

#: The payload field the index is built on.
CASE_ID_FIELD = "case_id"

#: Collections whose points carry a `case_id`. `acts_india_v1` is deliberately
#: absent: a statutory provision is addressed by its own `chunk_id` and needs
#: no assembly, so it is fetched directly rather than scrolled for.
INDEXED_COLLECTIONS: tuple[str, ...] = ("sc_judgments_v1", "hc_judgments_v1")

#: Qdrant takes tens of minutes to index 31.4M points and answers the request
#: only when it is done. An ordinary HTTP timeout would abandon a build that
#: is progressing perfectly well, and the retry would start it again.
INDEX_BUILD_TIMEOUT_SECONDS = 3_600.0

#: The index body, shaped exactly like `hc_upsert.COURT_CODE_INDEX`.
CASE_ID_INDEX: dict[str, Any] = {
    "field_name": CASE_ID_FIELD,
    "field_schema": {"type": "keyword", "on_disk": True},
}


class _Client(Protocol):
    """The slice of `httpx.Client` this module uses."""

    def get(self, url: str, **kwargs: Any) -> Any: ...

    def put(self, url: str, **kwargs: Any) -> Any: ...


def has_case_id_index(client: _Client, qdrant_url: str, collection: str) -> bool:
    """Return whether `collection` already carries a `case_id` payload index.

    Read from `payload_schema`, which is what Qdrant reports for indexed
    fields. A collection that cannot be read raises rather than reporting
    False: answering "no index" for a collection that is missing or
    unreachable would send the caller into an hour-long build against nothing.
    """
    response = client.get(f"{qdrant_url}/collections/{collection}")
    response.raise_for_status()
    schema = response.json()["result"].get("payload_schema") or {}
    return CASE_ID_FIELD in schema


def create_case_id_index(client: _Client, qdrant_url: str, collection: str) -> None:
    """Build the `case_id` payload index on `collection`, waiting for it."""
    response = client.put(
        f"{qdrant_url}/collections/{collection}/index",
        params={"wait": "true"},
        json=CASE_ID_INDEX,
        timeout=INDEX_BUILD_TIMEOUT_SECONDS,
    )
    response.raise_for_status()


def ensure_case_id_index(client: _Client, qdrant_url: str, collection: str) -> bool:
    """Ensure `collection` has the index. Returns True if this call built one.

    Idempotent by design: this is an operator command somebody will run again
    when they are unsure whether it took, and re-running it must cost one
    cheap GET rather than another forty minutes.
    """
    if has_case_id_index(client, qdrant_url, collection):
        logger.info("case_id index already present. collection=%s", collection)
        return False

    logger.info(
        "building case_id index -- this can take tens of minutes on a large "
        "collection, which stays readable throughout. collection=%s",
        collection,
    )
    create_case_id_index(client, qdrant_url, collection)
    logger.info("case_id index built. collection=%s", collection)
    return True


def ensure_all_case_id_indexes(
    client: _Client,
    qdrant_url: str,
    collections: tuple[str, ...] = INDEXED_COLLECTIONS,
) -> dict[str, bool]:
    """Ensure every collection in `collections` has the index.

    Returns a map of collection to whether this call built it, so a caller
    reports what actually happened rather than claiming work it skipped.
    """
    return {
        collection: ensure_case_id_index(client, qdrant_url, collection)
        for collection in collections
    }
