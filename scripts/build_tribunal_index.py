"""Index collected tribunal decisions into `tribunals_v1`.

    .venv/bin/python scripts/build_tribunal_index.py --collected data/tribunals/drt-pilot

Reads a crawl's `decisions.jsonl` and `text/`, keeps reasoned decisions only,
embeds locally with voyage-4-nano (the same model as `hc_judgments_v1`) and
upserts. Safe to re-run: point ids are deterministic. See
`openlaw.tribunals.build`.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from openlaw.config import get_settings  # noqa: E402
from openlaw.index.qdrant_http import build_index_client  # noqa: E402
from openlaw.retrieval.local_nano import LocalNanoDocumentEmbedder  # noqa: E402
from openlaw.tribunals.build import build_tribunal_index  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--collected", type=Path, required=True, help="a crawl's output directory")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    settings = get_settings()
    embedder = LocalNanoDocumentEmbedder(model_dir=settings.nano_model_dir)
    with build_index_client(timeout=120) as client:
        report = build_tribunal_index(args.collected, client, embedder, settings.qdrant_url, settings.corpus_version)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
