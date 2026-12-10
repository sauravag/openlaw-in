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
* `max_pages`, supplied by the caller from `Settings.max_document_pages`
  (`OPENLAW_MAX_DOCUMENT_PAGES`), caps how many pages are rendered. This
  module takes it as an argument rather than reading `Settings` itself, so it
  stays a pure function of its inputs and is trivially testable at any cap.
* `MAX_OCR_TOTAL_BYTES` bounds every kept page added together, because a
  per-page limit says nothing about a hundred pages of them.
* `MAX_OCR_IMAGE_BYTES` discards a page that renders implausibly large
  rather than sending it. A single page cannot legitimately exceed this at
  `OCR_DPI`; one that does is a decompression bomb or a pathological vector
  page, and skipping it costs one page rather than the upload.
"""

from __future__ import annotations

import base64
import io
import logging

import pymupdf
from PIL import Image

logger = logging.getLogger(__name__)

#: Raster resolution. Legible for stamped and typed documents at a fraction
#: of the token cost of a 300 DPI page -- see the module docstring.
OCR_DPI = 110

#: JPEG quality. 75 is visually lossless for text at this resolution.
OCR_JPEG_QUALITY = 75

#: A rendered page larger than this is discarded unread. At `OCR_DPI` a real
#: page is ~110 KB, so 4 MiB is three orders of headroom and still refuses a
#: decompression bomb.
MAX_OCR_IMAGE_BYTES = 4 * 1024 * 1024

#: Ceiling on every rendered page of one document ADDED TOGETHER.
#:
#: `MAX_OCR_IMAGE_BYTES` bounds one page; it says nothing about a hundred of
#: them. Since the page cap became the operator's `OPENLAW_MAX_DOCUMENT_PAGES`
#: (100 by default) a crafted PDF could hold 100 pages each just inside the
#: per-page limit, so the list being built here could reach ~400 MB before
#: anything was sent. A real 100-page scan at `OCR_DPI` is about 11 MB, so
#: 64 MiB is six times what a legitimate document needs and still refuses
#: that.
MAX_OCR_TOTAL_BYTES = 64 * 1024 * 1024

#: Pixel ceiling checked BEFORE rendering, which is the only check that can
#: prevent the allocation rather than measure it afterwards.
#:
#: `MAX_OCR_IMAGE_BYTES` alone was not enough: it sizes the finished JPEG, by
#: which point the pixmap is already in memory. A PDF declares its own page
#: size, and a 522-byte file declaring the format's maximum 14400x14400pt
#: MediaBox renders to 22,000x22,000px -- 484 megapixels, ~1.45 GB of RGB --
#: at `OCR_DPI`. Ten such pages inside one upload well under the 10 MiB limit
#: would exhaust a 16 GB host and take the API worker with it.
#:
#: A real scanned page at `OCR_DPI` is ~1.2 megapixels, so 9 is seven times
#: the headroom a legal document needs and still refuses the above outright.
MAX_OCR_PAGE_PIXELS = 9_000_000



def _rendered_pixels(page: "pymupdf.Page") -> int:
    """Return how many pixels `page` would occupy at `OCR_DPI`.

    Read from the page's own declared rectangle, so it costs nothing and is
    known before any allocation happens -- which is the whole point.
    """
    rect = page.rect
    return int(rect.width * OCR_DPI / 72) * int(rect.height * OCR_DPI / 72)



def render_pdf_pages(data: bytes, max_pages: int) -> tuple[bytes, ...]:
    """Return up to `max_pages` pages of `data` as JPEG bytes.

    `max_pages` is the operator's own `OPENLAW_MAX_DOCUMENT_PAGES`, so a
    scanned document is bounded by exactly the limit that already bounds a
    text one. An earlier version of this module invented its own lower
    constant, which meant a deployment that had raised the documented
    setting was silently still cut at ten pages.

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
    total_bytes = 0
    with document:
        for index in range(min(document.page_count, max(max_pages, 0))):
            try:
                page = document[index]
                if _rendered_pixels(page) > MAX_OCR_PAGE_PIXELS:
                    logger.warning(
                        "skipping an implausibly large page before rendering it. "
                        "page=%d pixels=%d limit=%d",
                        index + 1,
                        _rendered_pixels(page),
                        MAX_OCR_PAGE_PIXELS,
                    )
                    continue
                pixmap = page.get_pixmap(dpi=OCR_DPI)
                jpeg = pixmap.tobytes("jpeg", jpg_quality=OCR_JPEG_QUALITY)
            except Exception:  # noqa: BLE001 -- one bad page, not a bad file
                continue
            if len(jpeg) > MAX_OCR_IMAGE_BYTES:
                continue
            if total_bytes + len(jpeg) > MAX_OCR_TOTAL_BYTES:
                logger.warning(
                    "stopping render at the total byte budget. pages_kept=%d "
                    "bytes=%d limit=%d",
                    len(images),
                    total_bytes,
                    MAX_OCR_TOTAL_BYTES,
                )
                break
            images.append(jpeg)
            total_bytes += len(jpeg)
    return tuple(images)


#: Declared pixel ceiling for an uploaded photograph, read from the image
#: header before any pixels are decoded -- the same before-allocation
#: principle as `MAX_OCR_PAGE_PIXELS`. Generous enough for any real camera
#: (a 50 MP phone sensor fits) and far below Pillow's own bomb guard, so a
#: crafted header is refused rather than decoded.
MAX_PHOTO_PIXELS = 50_000_000


def normalise_photo(data: bytes) -> bytes | None:
    """Return an uploaded photograph as a JPEG a model can read, or None.

    Photographs are the other half of how Indian legal paperwork arrives: a
    notice held up to a phone camera, not a scanner. They need no PDF
    rendering -- the upload already IS a page image -- but they do need
    normalising, because a phone photo is bigger than anything this pipeline
    should send.

    A 12 MP photo (4032x3024) exceeds `MAX_OCR_PAGE_PIXELS`, so photographs
    are DOWNSCALED where a PDF page over that limit is skipped. The
    difference is intent: an oversized PDF page is a declared MediaBox and
    almost certainly hostile, while an oversized photo is simply what every
    modern phone produces. Skipping those would refuse the documents this
    feature exists to accept.

    Returns None for anything Pillow cannot open as an image, or whose
    header declares more than `MAX_PHOTO_PIXELS`, so the caller's existing
    refusal path handles it.
    """
    try:
        with Image.open(io.BytesIO(data)) as image:
            pixels = image.width * image.height
            if pixels > MAX_PHOTO_PIXELS:
                logger.warning(
                    "refusing a photograph whose header declares too many "
                    "pixels. pixels=%d limit=%d",
                    pixels,
                    MAX_PHOTO_PIXELS,
                )
                return None
            frame = image.convert("RGB")
    except Exception:  # noqa: BLE001 -- not a readable image, see the docstring
        return None

    if frame.width * frame.height > MAX_OCR_PAGE_PIXELS:
        scale = (MAX_OCR_PAGE_PIXELS / (frame.width * frame.height)) ** 0.5
        frame = frame.resize(
            (max(int(frame.width * scale), 1), max(int(frame.height * scale), 1)),
            Image.LANCZOS,
        )

    buffer = io.BytesIO()
    frame.save(buffer, "JPEG", quality=OCR_JPEG_QUALITY)
    return buffer.getvalue()


def as_data_uri(jpeg: bytes) -> str:
    """Return `jpeg` as the `data:` URI an image content part carries."""
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
