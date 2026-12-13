"""Text from one tribunal decision PDF.

Per page: the PDF's own text layer when it is real text, otherwise the page
is rendered (`openlaw.documents.page_images.render_page`, the same rendering
uploads get) and read by OCR -- OCRia-nano in production, free and local.
A text layer of glyph ids counts as no text (`is_garbled_text`), so a
broken font is read, not stored.

Which pages were OCR'd is recorded, so a later, better reader can re-read
exactly those pages. A page nothing can read stays empty and is counted;
it is never filled with anything.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

import pymupdf

from openlaw.documents.extract import is_garbled_text
from openlaw.documents.page_images import render_page

logger = logging.getLogger(__name__)

#: Reads one page image (JPEG bytes) to text. `local_ocr.ocria_page_reader()`.
PageReader = Callable[[bytes], str]

PAGE_SEPARATOR = "\n\n"


@dataclass(frozen=True)
class ExtractedDecision:
    text: str
    page_count: int
    #: 1-based numbers of the pages read by OCR rather than the text layer.
    ocr_pages: tuple[int, ...]
    #: 1-based numbers of the pages nothing could read.
    unreadable_pages: tuple[int, ...]


def _ocr_page(page: "pymupdf.Page", index: int, ocr: PageReader) -> str:
    """OCR one page; a failure costs that page, not the decision."""
    image = render_page(page, index)
    if image is None:
        return ""
    try:
        return ocr(image).strip()
    except Exception as error:  # noqa: BLE001 -- one page, not the decision
        logger.warning("ocr failed for one page. page=%d error_type=%s", index, type(error).__name__)
        return ""


def extract_decision_text(data: bytes, ocr: PageReader) -> ExtractedDecision:
    """The decision's text, page by page. Raises ValueError if `data` is not a PDF."""
    if not data.startswith(b"%PDF"):
        raise ValueError("not a PDF")
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as error:  # noqa: BLE001 -- any malformed file
        raise ValueError("unreadable PDF") from error

    texts: list[str] = []
    ocr_pages: list[int] = []
    unreadable: list[int] = []
    with document:
        for index, page in enumerate(document, start=1):
            layer = page.get_text("text") or ""
            if layer.strip() and not is_garbled_text(layer):
                texts.append(layer.strip())
                continue
            read = _ocr_page(page, index, ocr)
            if read:
                ocr_pages.append(index)
                texts.append(read)
            else:
                unreadable.append(index)
        page_count = document.page_count

    return ExtractedDecision(
        text=PAGE_SEPARATOR.join(texts),
        page_count=page_count,
        ocr_pages=tuple(ocr_pages),
        unreadable_pages=tuple(unreadable),
    )
