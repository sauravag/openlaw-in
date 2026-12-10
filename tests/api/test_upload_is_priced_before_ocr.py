"""An upload's pages are priced before OCR spends money on them.

`upload_quota_cost` has priced uploads by page count since d731b65, but the
route charged ONE unit before extraction and the rest after, and justified
that in its own docstring: extraction was "parsing, crisis scanning and
AES-GCM" -- local work. OCR (c955f49) made extraction up to
`max_document_pages` paid model calls, so one unit now buys a caller the
entire OCR run of a scanned document and the remainder is charged only once
the money is spent.

These tests pin the ordering, not the pricing: what a page costs is
unchanged, and a one-page notice still costs exactly one unit.
"""

import io

import pytest
from PIL import Image
from pypdf import PdfWriter

from openlaw.api.artifacts import _upfront_cost, upload_quota_cost
from openlaw.config import Settings
from openlaw.documents.extract import declared_page_count


def _pdf(pages: int) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def _jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (400, 300), "white").save(buffer, "JPEG")
    return buffer.getvalue()


def _settings(max_document_pages: int = 100) -> Settings:
    return Settings(max_document_pages=max_document_pages)


class TestDeclaredPageCount:
    """Pages must be countable without rendering or reading a single one."""

    def test_a_pdf_reports_its_page_count_from_its_structure(self) -> None:
        assert declared_page_count(_pdf(7), "application/pdf") == 7

    def test_a_photograph_is_one_page(self) -> None:
        # An image IS a page; there is nothing to count and nothing to decode.
        assert declared_page_count(_jpeg(), "image/jpeg") == 1
        assert declared_page_count(b"\x89PNG\r\n\x1a\n", "image/png") == 1

    def test_a_type_whose_pages_are_synthetic_reports_unknown(self) -> None:
        # A .docx or text file is paginated by this project's own chunking,
        # so there is no count to read ahead of extraction -- and neither can
        # reach OCR, so nothing needs one.
        docx = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        assert declared_page_count(b"PK\x03\x04", docx) is None
        assert declared_page_count(b"hello", "text/plain") is None

    def test_an_unreadable_pdf_reports_unknown_rather_than_raising(self) -> None:
        assert declared_page_count(b"%PDF-broken", "application/pdf") is None


class TestUpfrontCost:
    """What is taken BEFORE extraction can spend money."""

    def test_a_one_page_notice_still_costs_exactly_one_unit(self) -> None:
        # The product's whole point: somebody on a borrowed phone with three
        # free questions uploading one page must not be priced out.
        assert _upfront_cost(_pdf(1), "application/pdf", _settings()) == 1
        assert _upfront_cost(_jpeg(), "image/jpeg", _settings()) == 1

    def test_a_multi_page_scan_is_charged_in_full_before_ocr_runs(self) -> None:
        # The fix: 20 pages cost four units up front, not one unit up front
        # and three after twenty model calls have already been paid for.
        assert _upfront_cost(_pdf(20), "application/pdf", _settings()) == 4
        assert _upfront_cost(_pdf(20), "application/pdf", _settings()) == upload_quota_cost(20)

    def test_the_upfront_cost_never_exceeds_the_full_cost(self) -> None:
        # Otherwise the second stage would refund, which it cannot do.
        for pages in (1, 2, 5, 6, 11, 50, 100):
            data = _pdf(pages)
            assert _upfront_cost(data, "application/pdf", _settings()) <= upload_quota_cost(pages)

    def test_a_pdf_over_the_page_cap_still_costs_one(self) -> None:
        # It is refused by `_require_page_count_within_cap` before extraction
        # reads anything and long before OCR, so charging its 101 pages would
        # bill a caller for work nobody did.
        over = _pdf(5)
        assert _upfront_cost(over, "application/pdf", _settings(max_document_pages=4)) == 1

    def test_an_uncountable_upload_falls_back_to_one_unit(self) -> None:
        # Unchanged behaviour for the types that cannot reach OCR.
        docx = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        assert _upfront_cost(b"PK\x03\x04", docx, _settings()) == 1
        assert _upfront_cost(b"%PDF-broken", "application/pdf", _settings()) == 1


class TestOcrNeverRunsForACallerWhoCannotPayForIt:
    """The ordering, proved by whether the model was called at all.

    The arithmetic above is necessary but not the claim. The claim is that a
    caller who cannot afford a scanned document's pages never gets them
    OCR'd -- that the refusal lands before the spend, not after it.
    """

    def test_an_unaffordable_scan_is_refused_without_a_single_ocr_call(
        self, tmp_path
    ) -> None:
        from tests.api.conftest import api_settings, build_client

        calls: list[int] = []

        def spy(data: bytes, content_type: str):
            calls.append(len(data))
            raise AssertionError("OCR ran for a caller who could not pay for it")

        # One unit of allowance against a 20-page scan, which costs four.
        client = build_client(tmp_path, api_settings(tmp_path, anonymous_quota=1))
        client.app.state.ocr_fn = spy

        response = client.post(
            "/documents",
            files={"file": ("scan.pdf", _pdf(20), "application/pdf")},
        )

        assert response.status_code == 429
        assert calls == []

    def test_an_affordable_scan_does_reach_ocr(self, tmp_path) -> None:
        # The guard must not be the reason nothing works: the same upload
        # with enough allowance reaches the OCR seam.
        from tests.api.conftest import api_settings, build_client

        calls: list[str] = []

        def spy(data: bytes, content_type: str):
            calls.append(content_type)
            return ()  # read nothing, so the upload still refuses -- but it ASKED

        client = build_client(tmp_path, api_settings(tmp_path, anonymous_quota=10))
        client.app.state.ocr_fn = spy

        client.post("/documents", files={"file": ("scan.pdf", _pdf(20), "application/pdf")})

        assert calls == ["application/pdf"]
