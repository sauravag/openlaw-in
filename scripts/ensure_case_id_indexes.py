"""Build the `case_id` payload index the MCP server's judgment hydration needs.

Run this once before using `openlaw.mcp`'s `get_document` on case law:

    .venv/bin/python scripts/ensure_case_id_indexes.py

Safe to run again. When the index already exists each collection costs one
cheap GET and nothing is rebuilt, so re-running it to check is the intended
way to find out whether it took.

**On `hc_judgments_v1` this takes tens of minutes** -- 31.4 million points
over roughly 68 GB of payload storage. The collection stays readable
throughout and no point is modified: a payload index is a lookup built beside
the data, so interrupting this leaves the corpus exactly as it was and the
next run simply starts that collection again.

See `openlaw.index.case_id_index` for why the index is `on_disk` and why the
request is given an hour.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

import httpx

from openlaw.config import get_settings
from openlaw.index.case_id_index import (
    INDEX_BUILD_TIMEOUT_SECONDS,
    INDEXED_COLLECTIONS,
    ensure_case_id_index,
)

logger = logging.getLogger("ensure_case_id_indexes")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--collection",
        action="append",
        choices=INDEXED_COLLECTIONS,
        help=(
            "Index only this collection; repeatable. Defaults to every "
            "judgment collection. Use it to do the small Supreme Court "
            "collection first and leave the long High Court build for later."
        ),
    )
    args = parser.parse_args()
    collections = tuple(args.collection) if args.collection else INDEXED_COLLECTIONS

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    settings = get_settings()

    # The client's own timeout has to outlast the build; the per-call timeout
    # in `create_case_id_index` covers the PUT itself.
    timeout = httpx.Timeout(INDEX_BUILD_TIMEOUT_SECONDS, connect=30.0)
    with httpx.Client(timeout=timeout) as client:
        for collection in collections:
            started = time.monotonic()
            try:
                built = ensure_case_id_index(client, settings.qdrant_url, collection)
            except Exception as error:  # noqa: BLE001 -- an operator needs the reason
                logger.error(
                    "failed to index %s: %s: %s",
                    collection,
                    type(error).__name__,
                    error,
                )
                return 1
            elapsed = time.monotonic() - started
            if built:
                logger.info("built case_id index on %s in %.0fs", collection, elapsed)
            else:
                logger.info("%s already had a case_id index; nothing to do", collection)

    logger.info("done -- `get_document` can now assemble full judgments")
    return 0


if __name__ == "__main__":
    sys.exit(main())
