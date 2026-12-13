"""Debts Recovery Tribunals: what the public API returns, and where the PDF is.

Fixtures are real responses from https://drt.gov.in/drtapi (2026-12-13),
trimmed. The PDF link the API gives (`view-document/<base64>`) opens a
JavaScript viewer; the viewer itself fetches the file from
`drtlive2.0/api/view-pdf?path=<base64 of the /uploads path>`, a public
endpoint with no login, token or CAPTCHA.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from openlaw.tribunals.drt import (
    DRAT_FINAL_ORDER,
    DecisionRecord,
    parse_final_orders,
    parse_registry,
    pdf_fetch_url,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str):
    return json.loads((FIXTURES / name).read_text())


class TestRegistry:
    def test_appellate_tribunals_are_told_apart_from_drts(self) -> None:
        tribunals = parse_registry(_load("drt_registry.json"))

        drats = [t for t in tribunals if t.appellate]
        assert [t.id for t in drats] == [100, 101, 102, 103, 104]
        assert len(tribunals) == 44
        assert tribunals[0].name == "DEBTS RECOVERY TRIBUNAL DELHI(DRT 1)"

    def test_a_malformed_registry_is_refused(self) -> None:
        with pytest.raises(ValueError):
            parse_registry({"status": "error"})


class TestFinalOrders:
    def test_a_final_order_becomes_a_decision_record(self) -> None:
        records = parse_final_orders(_load("drat_final_orders.json"), tribunal_id=100, tribunal_name="DRAT DELHI")

        first = records[0]
        assert isinstance(first, DecisionRecord)
        assert first.forum == "drat"
        assert first.tribunal_id == 100
        assert first.diary_number == "1679/2025"
        assert first.applicant == "PC JEWELLER LTD"
        assert first.respondent == "STATE BANK OF INDIA & ORS.", "HTML entities decoded"
        assert first.pronounced_by == "Justice Anil Kumar Srivastava"
        assert first.order_date == "2025-10-07"

    def test_the_citation_is_the_public_viewer_page(self) -> None:
        first = parse_final_orders(_load("drat_final_orders.json"), 100, "DRAT DELHI")[0]

        assert first.source_url.startswith("https://cis.drt.gov.in/drtlive/view-document/"), "https, and a page a reader can open"

    def test_an_empty_or_error_response_is_no_orders(self) -> None:
        assert parse_final_orders({"status": "no data"}, 100, "x") == ()
        assert parse_final_orders([], 100, "x") == ()

    def test_an_order_without_a_pdf_is_skipped(self) -> None:
        rows = _load("drat_final_orders.json")
        rows[0]["dailyOrderPdf"] = ""

        records = parse_final_orders(rows, 100, "x")

        assert len(records) == len(rows) - 1

    def test_the_final_order_type_is_the_reasoned_one(self) -> None:
        assert DRAT_FINAL_ORDER == 2, "1 is daily orders (procedural); 2 is final judgments"


class TestPdfFetchUrl:
    VIEW = (
        "http://cis.drt.gov.in/drtlive/view-document/"
        "L3VwbG9hZHMvZHJ0L2RyYXQvanVkZ2VtZW50LzIwMjUvT2N0b2Jlci8wNzEwOTAwMTY3OTIwMjVfNTU3YWYzZDU3OGM5MDA1ZDE3YjkyNjdjMTc3YjJjMjYucGRm"
    )

    def test_the_viewer_link_maps_to_the_viewers_own_pdf_endpoint(self) -> None:
        url = pdf_fetch_url(self.VIEW)

        parsed = urlparse(url)
        assert (parsed.scheme, parsed.hostname, parsed.path) == ("https", "cis.drt.gov.in", "/drtlive2.0/api/view-pdf")
        path = base64.b64decode(parse_qs(parsed.query)["path"][0]).decode()
        assert path == "/uploads/drt/drat/judgement/2025/October/071090016792025_557af3d578c9005d17b9267c177b2c26.pdf"

    @pytest.mark.parametrize(
        "bad",
        [
            "https://evil.example/drtlive/view-document/L3VwbG9hZHMvZHJ0L3gucGRm",
            "http://cis.drt.gov.in/drtlive/view-document/" + base64.b64encode(b"/etc/passwd").decode(),
            "http://cis.drt.gov.in/drtlive/view-document/" + base64.b64encode(b"/uploads/drt/../../x.pdf").decode(),
            "not a url",
        ],
    )
    def test_only_a_drt_upload_path_on_the_drt_host_is_followed(self, bad: str) -> None:
        with pytest.raises(ValueError):
            pdf_fetch_url(bad)
