"""The DRT pilot runner, against a fake DRT and a fake OCR."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pymupdf
import pytest

from openlaw.tribunals.crawl import HostBlocked
from openlaw.tribunals.drt import DRAT_ORDERS_ENDPOINT, REGISTRY_ENDPOINT
from openlaw.tribunals.pilot import run_pilot

FIXTURES = Path(__file__).parent / "fixtures"


def _pdf(text: str | None) -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    if text:
        page.insert_text((60, 100), text, fontsize=12)
    return document.tobytes()


class _FakeDrt:
    """Registry -> one DRAT with orders in one month -> PDFs."""

    def __init__(self, blocked_after: int | None = None, shared_pdf: str | None = None) -> None:
        self.shared_pdf = shared_pdf
        self.pdfs: dict[str, bytes] = {}
        self.orders = json.loads((FIXTURES / "drat_final_orders.json").read_text())
        self.requests: list[str] = []
        self.blocked_after = blocked_after

    def post_form(self, url: str, fields: dict) -> httpx.Response:
        self.requests.append(url)
        if url == REGISTRY_ENDPOINT:
            return httpx.Response(200, json=[{"SchemaName": "DRAT DELHI", "schemeNameDrtId": "100"}, {"SchemaName": "DRT 1", "schemeNameDrtId": "1"}])
        assert url == DRAT_ORDERS_ENDPOINT
        assert fields["dratDailyFinalOrderId"] == 2, "final judgments only"
        return httpx.Response(200, json=self.orders if fields["fromDate"] == "01/10/2025" else [])

    def get(self, url: str) -> httpx.Response:
        self.requests.append(url)
        if self.blocked_after is not None and sum(1 for r in self.requests if "view-pdf" in r) > self.blocked_after:
            raise HostBlocked("cis.drt.gov.in", "HTTP 403")
        # A distinct scanned document per URL, unless the test says two
        # listings share one. Cached: pymupdf writes a fresh id on every save.
        key = self.shared_pdf or url
        if key not in self.pdfs:
            document = pymupdf.open()
            document.new_page(width=595, height=842)
            document.set_metadata({"title": key[-40:]})
            self.pdfs[key] = document.tobytes()
        return httpx.Response(200, content=self.pdfs[key])


def test_it_collects_decisions_and_measures_them(tmp_path: Path) -> None:
    drt = _FakeDrt()

    report = run_pilot(drt, lambda image: "THE APPEAL IS ALLOWED", tmp_path, target=2, start=(2025, 11), max_months=3)

    lines = [json.loads(line) for line in (tmp_path / "decisions.jsonl").read_text().splitlines()]
    assert len(lines) == 2, "stops at the target"
    first = lines[0]
    assert first["diary_number"] == "1679/2025"
    assert first["page_count"] == 1 and first["ocr_pages"] == [1]
    assert (tmp_path / "raw" / f"{first['sha256']}.pdf").exists()
    assert "THE APPEAL IS ALLOWED" in (tmp_path / "text" / f"{first['sha256']}.txt").read_text()
    assert report["decisions"] == 2 and report["blocked"] is None
    assert not any(r.endswith("/1") for r in drt.requests), "only the appellate tribunals are asked"


def test_a_second_run_resumes_instead_of_refetching(tmp_path: Path) -> None:
    run_pilot(_FakeDrt(), lambda image: "TEXT", tmp_path, target=2, start=(2025, 10), max_months=1)
    again = _FakeDrt()

    run_pilot(again, lambda image: "TEXT", tmp_path, target=2, start=(2025, 10), max_months=1)

    assert not [r for r in again.requests if "view-pdf" in r], "no PDF downloaded twice"


def test_a_block_stops_the_pilot_and_is_reported(tmp_path: Path) -> None:
    report = run_pilot(_FakeDrt(blocked_after=1), lambda image: "TEXT", tmp_path, target=10, start=(2025, 10), max_months=1)

    assert report["blocked"] == "cis.drt.gov.in blocked the crawler: HTTP 403"
    assert report["decisions"] == 1
    assert json.loads((tmp_path / "report.json").read_text())["blocked"]


def test_one_pdf_listed_twice_is_one_decision(tmp_path: Path) -> None:
    """The same order is published under each connected case (5% of the pilot)."""
    report = run_pilot(_FakeDrt(shared_pdf="same order"), lambda image: "TEXT", tmp_path, target=10, start=(2025, 10), max_months=1)

    lines = [json.loads(line) for line in (tmp_path / "decisions.jsonl").read_text().splitlines()]
    originals = [line for line in lines if not line.get("duplicate_of")]
    assert len(originals) == 1
    assert all(line["duplicate_of"] == originals[0]["sha256"] for line in lines if line.get("duplicate_of"))
    assert report["decisions"] == 1 and report["duplicate_listings"] == len(lines) - 1
    assert len(list((tmp_path / "raw").iterdir())) == 1
