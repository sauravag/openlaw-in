"""Phase 0 of the tribunal plan: N DRAT final judgments, end to end, measured.

    .venv/bin/python scripts/tribunal_pilot.py                 # 500 decisions
    .venv/bin/python scripts/tribunal_pilot.py --target 50     # a smaller run

Resumable: re-run the same command to continue. Every request goes through
`openlaw.tribunals.crawl.PoliteClient` (one request at a time per host, two
seconds apart, an honest user agent, stop on any block). Needs OCRia-nano
(`lit models pull ocria-nano`). Writes `decisions.jsonl`, raw PDFs, text and
`report.json` under `--out`; see `openlaw.tribunals.pilot`.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from openlaw.documents.local_ocr import ocria_page_reader  # noqa: E402
from openlaw.tribunals.crawl import PoliteClient  # noqa: E402
from openlaw.tribunals.pilot import run_pilot  # noqa: E402


def _last_full_month(today: date) -> tuple[int, int]:
    return (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--target", type=int, default=500, help="decisions to collect (default 500)")
    parser.add_argument("--months", type=int, default=24, help="how many months back to look at most")
    parser.add_argument("--out", type=Path, default=Path("data/tribunals/drt-pilot"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    ocr = ocria_page_reader()
    client = PoliteClient()
    try:
        report = run_pilot(
            client, ocr, args.out, target=args.target, start=_last_full_month(date.today()), max_months=args.months
        )
    finally:
        client.close()
    print(json.dumps(report, indent=2))
    return 1 if report["blocked"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
