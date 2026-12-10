"""Render a PDF's pages to images, so a model can read a scan.

`openlaw.documents.extract` reads a PDF's text LAYER. A scan has none --
`pypdf` returns an empty string for every page of one -- and most legal
paperwork an Indian citizen actually holds is a scan or a phone photo of
one: an FIR, a court order, a stamped rent agreement handed over as a
photocopy. Refusing those refuses the documents that matter most.

This module does the one thing that makes a scan readable: it turns each
page into a JPEG. It makes no model call and reaches no network; that is
`openlaw.documents.vision_ocr`'s job, kept separate so this half stays a
pure, cheap function of its bytes.

Bounded on three axes, because a PDF is attacker-controlled input:

* `OCR_DPI` fixes the raster size. A page at 110 DPI is ~900x1275px and
  ~110 KB of JPEG -- measured on a real Adobe Scan page, legible enough for
  a stamp certificate number while costing a fraction of a 300 DPI render.
* `MAX_OCR_PAGES` caps how many pages are rendered at all. Each page is a
  separate paid image the model must read, so this is the cost ceiling, and
  it is far below `Settings.max_document_pages` on purpose.
* `MAX_OCR_IMAGE_BYTES` discards a page that renders implausibly large
  rather than sending it. A single page cannot legitimately exceed this at
  `OCR_DPI`; one that does is a decompression bomb or a pathological vector
  page, and skipping it costs one page rather than the upload.
"""

from __future__ import annotations

import base64

import pymupdf

#: Raster resolution. Legible for stamped and typed documents at a fraction
#: of the token cost of a 300 DPI page -- see the module docstring.
OCR_DPI = 110

#: JPEG quality. 75 is visually lossless for text at this resolution.
OCR_JPEG_QUALITY = 75

#: How many pages of one PDF are ever rendered. The cost ceiling: each page
#: is a paid image. Deliberately far below `Settings.max_document_pages`.
MAX_OCR_PAGES = 10

#: A rendered page larger than this is discarded unread. At `OCR_DPI` a real
#: page is ~110 KB, so 4 MiB is three orders of headroom and still refuses a
#: decompression bomb.
MAX_OCR_IMAGE_BYTES = 4 * 1024 * 1024


def render_pdf_pages(data: bytes) -> tuple[bytes, ...]:
    """Return up to `MAX_OCR_PAGES` pages of `data` as JPEG bytes.

    Returns an empty tuple when `data` is not a PDF this renderer can open,
    rather than raising: the caller already has a refusal path for an
    unreadable document, and a renderer failure is not a different outcome
    from "no text could be read".

    A page that fails to render, or renders beyond `MAX_OCR_IMAGE_BYTES`, is
    skipped; the pages that did render are still returned, because a
    five-page scan with one bad page is still four pages of help.
    """
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception:  # noqa: BLE001 -- any malformed PDF, see the docstring
        return ()

    images: list[bytes] = []
    with document:
        for index in range(min(document.page_count, MAX_OCR_PAGES)):
            try:
                pixmap = document[index].get_pixmap(dpi=OCR_DPI)
                jpeg = pixmap.tobytes("jpeg", jpg_quality=OCR_JPEG_QUALITY)
            except Exception:  # noqa: BLE001 -- one bad page, not a bad file
                continue
            if len(jpeg) <= MAX_OCR_IMAGE_BYTES:
                images.append(jpeg)
    return tuple(images)


def as_data_uri(jpeg: bytes) -> str:
    """Return `jpeg` as the `data:` URI an image content part carries."""
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
