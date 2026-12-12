"""OCRia-nano through LiteParse: refused loudly when absent, real when present."""

from __future__ import annotations

import pytest

from openlaw.documents import local_ocr
from openlaw.documents.local_ocr import OcrBackendUnavailable, ocria_page_reader


def test_missing_models_fail_at_startup_with_the_fix_in_the_message(monkeypatch, tmp_path) -> None:
    # Without this check LiteParse would read nothing per page, every page
    # would fall to the paid LLM, and nobody would know why the bill rose.
    pytest.importorskip("liteparse")
    monkeypatch.setenv("LITEPARSE_MODEL_DIR", str(tmp_path))

    with pytest.raises(OcrBackendUnavailable) as raised:
        ocria_page_reader()

    message = str(raised.value)
    assert "lit models pull ocria-nano" in message
    assert "OPENLAW_DOCUMENT_OCR_BACKEND=llm" in message


def test_a_missing_liteparse_install_fails_with_the_fix(monkeypatch) -> None:
    import builtins

    real_import = builtins.__import__

    def no_liteparse(name: str, *args: object, **kwargs: object) -> object:
        if name == "liteparse" or name.startswith("liteparse."):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_liteparse)
    with pytest.raises(OcrBackendUnavailable, match="pip install liteparse"):
        ocria_page_reader()


def _installed() -> bool:
    try:
        from liteparse import models
    except ImportError:
        return False
    return any(m.name == local_ocr.OCRIA_MODEL and m.complete for m in models.list())


@pytest.mark.integration
@pytest.mark.skipif(not _installed(), reason="OCRia-nano models not installed")
def test_it_reads_a_rendered_page_for_real() -> None:
    import pymupdf

    from openlaw.documents.page_images import render_pdf_pages

    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((60, 100), "Section 138 of the Negotiable Instruments Act.", fontsize=14)
    jpeg = render_pdf_pages(document.tobytes(), 1)[0]

    read = ocria_page_reader()
    try:
        text = read(jpeg)
    finally:
        read.close()

    assert "Section 138" in text
    assert "Negotiable Instruments Act" in text
