"""Phase 0 of the tribunal plan: N DRAT final judgments, end to end, measured.

Newest month first, for each Debts Recovery Appellate Tribunal: list the
month's final judgments, download each PDF through the polite client, keep
the raw bytes under their SHA-256, extract the text (text layer or
OCRia-nano), and append one JSON line of measurements to `decisions.jsonl`.
`report.json` summarises what the go/no-go decision needs: pages per
decision, how many pages needed OCR, how long reading took, bytes per PDF.

Resumable: a decision already in `decisions.jsonl` is never fetched again.
A block stops the run (`HostBlocked`) and is written into the report.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import logging
import statistics
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Protocol

import httpx

from openlaw.tribunals.crawl import HostBlocked
from openlaw.tribunals.drt import (
    DRAT_FINAL_ORDER,
    DRAT_ORDERS_ENDPOINT,
    REGISTRY_ENDPOINT,
    DecisionRecord,
    parse_final_orders,
    parse_registry,
    pdf_fetch_url,
)
from openlaw.tribunals.extract import PageReader, extract_decision_text

logger = logging.getLogger(__name__)

MONTHS_PER_YEAR = 12


class _TargetReached(Exception):
    """Enough decisions collected; unwinds the nested loops."""


class _Client(Protocol):
    def get(self, url: str) -> httpx.Response: ...

    def post_form(self, url: str, fields: dict[str, Any]) -> httpx.Response: ...


def _months_back(start: tuple[int, int], count: int) -> list[tuple[int, int]]:
    year, month = start
    months = []
    for _ in range(count):
        months.append((year, month))
        year, month = (year - 1, MONTHS_PER_YEAR) if month == 1 else (year, month - 1)
    return months


def _month_range(year: int, month: int) -> tuple[str, str]:
    """The API's `fromDate`/`toDate` (day/month/year) for one whole month."""
    last_day = calendar.monthrange(year, month)[1]
    return f"01/{month:02d}/{year}", f"{last_day:02d}/{month:02d}/{year}"


def _done(out: Path) -> set[str]:
    path = out / "decisions.jsonl"
    if not path.exists():
        return set()
    return {json.loads(line)["source_url"] for line in path.read_text().splitlines() if line.strip()}


def _process(
    client: _Client, ocr: PageReader, record: DecisionRecord, out: Path, seen: set[str]
) -> dict[str, Any]:
    started = time.perf_counter()
    data = client.get(pdf_fetch_url(record.source_url)).content
    fetched = time.perf_counter()
    sha = hashlib.sha256(data).hexdigest()
    if sha in seen:
        # The same order, published again under a connected case: one
        # decision, recorded as a pointer, never extracted or counted twice.
        return {**asdict(record), "duplicate_of": sha}
    (out / "raw" / f"{sha}.pdf").write_bytes(data)
    extracted = extract_decision_text(data, ocr)
    (out / "text" / f"{sha}.txt").write_text(extracted.text)
    return {
        **asdict(record),
        "sha256": sha,
        "bytes": len(data),
        "page_count": extracted.page_count,
        "ocr_pages": list(extracted.ocr_pages),
        "unreadable_pages": list(extracted.unreadable_pages),
        "chars": len(extracted.text),
        "fetch_seconds": round(fetched - started, 2),
        "extract_seconds": round(time.perf_counter() - fetched, 2),
    }


def _summary(all_rows: list[dict[str, Any]], blocked: str | None) -> dict[str, Any]:
    rows = [row for row in all_rows if not row.get("duplicate_of")]
    pages = sum(row["page_count"] for row in rows)
    ocr = sum(len(row["ocr_pages"]) for row in rows)
    extract_seconds = sum(row["extract_seconds"] for row in rows)
    return {
        "decisions": len(rows),
        "duplicate_listings": len(all_rows) - len(rows),
        "blocked": blocked,
        "pages": pages,
        "pages_per_decision_median": statistics.median(r["page_count"] for r in rows) if rows else 0,
        "ocr_page_share": round(ocr / pages, 3) if pages else 0,
        "unreadable_pages": sum(len(r["unreadable_pages"]) for r in rows),
        "extract_seconds_per_page": round(extract_seconds / pages, 3) if pages else 0,
        "bytes_per_pdf_median": statistics.median(r["bytes"] for r in rows) if rows else 0,
        "chars_per_decision_median": statistics.median(r["chars"] for r in rows) if rows else 0,
    }


def run_pilot(
    client: _Client,
    ocr: PageReader,
    out: Path,
    *,
    target: int,
    start: tuple[int, int],
    max_months: int,
) -> dict[str, Any]:
    """Collect up to `target` DRAT final judgments; return and write the report."""
    for sub in ("raw", "text"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    done = _done(out)
    previous = [json.loads(line) for line in (out / "decisions.jsonl").read_text().splitlines()] if (out / "decisions.jsonl").exists() else []
    seen = {row["sha256"] for row in previous if row.get("sha256")}
    unique = len(seen)
    log_path = out / "decisions.jsonl"
    blocked: str | None = None

    try:
        tribunals = [t for t in parse_registry(client.post_form(REGISTRY_ENDPOINT, {}).json()) if t.appellate]
        for year, month in _months_back(start, max_months):
            from_date, to_date = _month_range(year, month)
            for tribunal in tribunals:
                if unique >= target:
                    raise _TargetReached
                fields = {
                    "schemeNameDrtId": tribunal.id,
                    "dratDailyFinalOrderId": DRAT_FINAL_ORDER,
                    "fromDate": from_date,
                    "toDate": to_date,
                }
                records = parse_final_orders(
                    client.post_form(DRAT_ORDERS_ENDPOINT, fields).json(), tribunal.id, tribunal.name
                )
                for record in records:
                    if unique >= target:
                        raise _TargetReached
                    if record.source_url in done:
                        continue
                    try:
                        row = _process(client, ocr, record, out, seen)
                    except ValueError as error:
                        logger.warning("skipping a decision. url=%s reason=%s", record.source_url, error)
                        continue
                    with log_path.open("a") as log:
                        log.write(json.dumps(row, ensure_ascii=False) + "\n")
                    done.add(record.source_url)
                    if row.get("duplicate_of"):
                        logger.info("[Tool] duplicate listing of %s: %s", row["duplicate_of"][:12], record.diary_number)
                        continue
                    seen.add(row["sha256"])
                    unique += 1
                    logger.info("[Tool] %d/%d %s %s pages=%d ocr=%d", unique, target, tribunal.name, record.diary_number, row["page_count"], len(row["ocr_pages"]))
    except _TargetReached:
        pass
    except HostBlocked as error:
        blocked = str(error)
        logger.error("[Tool] stopped: %s", blocked)

    all_rows = [json.loads(line) for line in log_path.read_text().splitlines()] if log_path.exists() else []
    report = _summary(all_rows, blocked)
    (out / "report.json").write_text(json.dumps(report, indent=2))
    return report
