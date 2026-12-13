"""Text from a tribunal PDF: the text layer where it is real, OCR where not."""

from __future__ import annotations

import pymupdf
import pytest

from openlaw.tribunals.extract import ExtractedDecision, extract_decision_text


def _pdf(pages: list[str | None]) -> bytes:
    """A PDF whose pages carry the given text, or none (a scan) where None."""
    document = pymupdf.open()
    for text in pages:
        page = document.new_page(width=595, height=842)
        if text is not None:
            page.insert_text((60, 100), text, fontsize=12)
    return document.tobytes()


class _Ocr:
    def __init__(self, text: str = "OCR READ THIS PAGE") -> None:
        self.text = text
        self.calls = 0

    def __call__(self, image: bytes) -> str:
        self.calls += 1
        return self.text


def test_a_born_digital_decision_is_read_without_ocr() -> None:
    ocr = _Ocr()

    result = extract_decision_text(_pdf(["The appeal is allowed.", "No order as to costs."]), ocr)

    assert isinstance(result, ExtractedDecision)
    assert "The appeal is allowed." in result.text and "No order as to costs." in result.text
    assert result.ocr_pages == ()
    assert ocr.calls == 0


def test_a_scanned_page_is_read_by_ocr_and_recorded() -> None:
    ocr = _Ocr("Order signed and pronounced in open Court.")

    result = extract_decision_text(_pdf(["Typed first page.", None]), ocr)

    assert result.ocr_pages == (2,)
    assert result.page_count == 2
    assert "Typed first page." in result.text
    assert "Order signed and pronounced in open Court." in result.text
    assert ocr.calls == 1


def test_pages_stay_in_order() -> None:
    result = extract_decision_text(_pdf([None, "Middle page.", None]), _Ocr("SCANNED"))

    assert result.text.index("SCANNED") < result.text.index("Middle page.")
    assert result.ocr_pages == (1, 3)


def test_a_page_nothing_can_read_is_counted_not_invented() -> None:
    result = extract_decision_text(_pdf(["Readable.", None]), _Ocr(""))

    assert result.unreadable_pages == (2,)
    assert result.text.strip() == "Readable."


def test_not_a_pdf_is_refused() -> None:
    with pytest.raises(ValueError):
        extract_decision_text(b"<!doctype html><html></html>", _Ocr())


def test_an_ocr_failure_on_one_page_costs_that_page_only() -> None:
    def failing(image: bytes) -> str:
        raise TimeoutError("worker timed out")

    result = extract_decision_text(_pdf(["Readable.", None]), failing)

    assert result.text.strip() == "Readable."
    assert result.unreadable_pages == (2,)
