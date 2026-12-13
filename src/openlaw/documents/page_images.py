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



def render_page(page: "pymupdf.Page", page_number: int) -> bytes | None:
    """One page as an OCR-ready JPEG, or None if it cannot or should not be.

    The single definition of how a page is turned into an image for OCR --
    resolution, quality and the size guards below -- shared by
    `render_pdf_pages` and by the tribunal pipeline, which renders only the
    pages whose text layer is missing or garbled.
    """
    try:
        if _rendered_pixels(page) > MAX_OCR_PAGE_PIXELS:
            logger.warning(
                "skipping an implausibly large page before rendering it. "
                "page=%d pixels=%d limit=%d",
                page_number,
                _rendered_pixels(page),
                MAX_OCR_PAGE_PIXELS,
            )
            return None
        jpeg = page.get_pixmap(dpi=OCR_DPI).tobytes("jpeg", jpg_quality=OCR_JPEG_QUALITY)
    except Exception:  # noqa: BLE001 -- one bad page, not a bad file
        return None
    return jpeg if len(jpeg) <= MAX_OCR_IMAGE_BYTES else None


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
            jpeg = render_page(document[index], index + 1)
            if jpeg is None:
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
#: principle as `MAX_OCR_PAGE_PIXELS`.
#:
#: 24 MP covers any phone or camera somebody photographs a notice with, and
#: is deliberately far below Pillow's own bomb guard so a crafted header is
#: refused rather than decoded. It was 50 MP briefly, which was a ceiling set
#: above an existing bound for no reason: the output is normalised to
#: `MAX_OCR_PAGE_PIXELS` regardless, so every pixel between the two was
#: decoded only to be thrown away.
MAX_PHOTO_PIXELS = 24_000_000

#: What a photograph is downscaled TO, as distinct from the ceiling above
#: which one is refused.
#:
#: Measured, three transcriptions of the same photographed notice per size,
#: scored on six facts a reader would need (the amount, the deadline, the
#: names, the address):
#:
#:     9.0 MP  3464x2598  8085 prompt tokens  5,6,6 -> 5.7/6
#:     6.0 MP  2449x1837  7830 prompt tokens  5,6,5 -> 5.3/6
#:     4.0 MP  2309x1732  5300 prompt tokens  4,4,5 -> 4.3/6
#:     2.0 MP  1632x1224  2750 prompt tokens  3/6 (single sample)
#:     1.2 MP  1264x948   1718 prompt tokens  0/6 (single sample)
#:
#: Accuracy does fall with resolution. An earlier single sample per size
#: suggested 4 MP read as well as 9 and it does not, which is why each row
#: above says how many runs it is: at a fixed size the score varies by a
#: fact or two between identical requests, so one sample cannot separate
#: two neighbouring sizes.
#:
#: 6 MP is the row worth knowing: it costs within 3% of 9 MP's tokens,
#: because the provider tiles images rather than charging per pixel. Halving
#: the pixels does not halve the bill, so resolution is a poor cost lever --
#: the page cap and `document_ocr_enabled` are the ones with real leverage.
#:
#: 4 MP is a deliberate trade, chosen by the operator with these numbers in
#: hand: a third fewer prompt tokens for roughly one fact in six. Raising
#: this toward 9 MP buys that accuracy back for less than the pixel count
#: suggests. Below 2 MP transcription stops being usable, and at 1.2 MP --
#: what a 110 DPI page render produces -- it read nothing, which is why a
#: photograph cannot just reuse `OCR_DPI`.
#:
#: The test image used a small font, so it is a hard case, not a typical one.
PHOTO_TARGET_PIXELS = 4_000_000

#: Pixel modes `normalise_photo` will decode. Anything else -- 32-bit float
#: TIFF-style modes, CMYK, LAB -- is refused rather than converted, because
#: the conversion is where the surprising memory and the surprising decoder
#: paths live, and no phone produces them.
_PHOTO_MODES = frozenset({"L", "LA", "P", "RGB", "RGBA"})


#: The only decoders `normalise_photo` will let Pillow choose from, and the
#: declared content type each one is allowed to serve.
#:
#: Without this, `Image.open` picks from every decoder Pillow was built with,
#: so a file declared `image/jpeg` could actually be a crafted TIFF, DDS or
#: BLP and would be handed to a far less exercised decoder than the two this
#: feature was written and tested against. The content-type allowlist checks
#: what the upload CLAIMS to be; this checks what it IS. `extract_pages`
#: already holds the same line for documents -- a `.pdf` whose bytes are a
#: ZIP is refused before `pypdf` sees it -- and images were the one path
#: that did not.
_PHOTO_FORMATS: dict[str, str] = {"image/jpeg": "JPEG", "image/png": "PNG"}



def _fitted_size(
    width: int, height: int, target: int = PHOTO_TARGET_PIXELS
) -> tuple[int, int]:
    """Return `width`x`height` scaled down to fit `target` pixels.

    Returned unchanged when it already fits, so this is safe to hand to
    `Image.draft`, which only ever reduces.
    """
    pixels = width * height
    if pixels <= target:
        return (width, height)
    scale = (target / pixels) ** 0.5
    return (max(int(width * scale), 1), max(int(height * scale), 1))



def normalise_photo(data: bytes, content_type: str) -> bytes | None:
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

    Returns None for anything Pillow cannot open with one of the two
    permitted decoders, whose actual format does not match the declared
    `content_type`, or whose header declares more than `MAX_PHOTO_PIXELS`,
    so the caller's existing refusal path handles it.
    """
    expected = _PHOTO_FORMATS.get(content_type)
    if expected is None:
        return None

    try:
        with Image.open(io.BytesIO(data), formats=list(_PHOTO_FORMATS.values())) as image:
            if image.format != expected:
                logger.warning(
                    "refusing a photograph whose bytes are not what it claims. "
                    "declared=%s actual=%s",
                    content_type,
                    image.format,
                )
                return None
            pixels = image.width * image.height
            if pixels > MAX_PHOTO_PIXELS:
                logger.warning(
                    "refusing a photograph whose header declares too many "
                    "pixels. pixels=%d limit=%d",
                    pixels,
                    MAX_PHOTO_PIXELS,
                )
                return None
            if image.mode not in _PHOTO_MODES:
                logger.warning("refusing an unexpected pixel mode. mode=%s", image.mode)
                return None
            # Ask libjpeg to decode at a reduced scale where it can. Without
            # this the full-resolution pixels are materialised and then
            # thrown away by the resize below -- a 24 MP photo costs ~72 MB
            # of RGB to produce a 9 MP result. A no-op for PNG.
            image.draft("RGB", _fitted_size(image.width, image.height))
            frame = image.convert("RGB")
    except Exception:  # noqa: BLE001 -- not a readable image, see the docstring
        return None

    if frame.width * frame.height > PHOTO_TARGET_PIXELS:
        frame = frame.resize(
            _fitted_size(frame.width, frame.height), Image.LANCZOS
        )

    buffer = io.BytesIO()
    frame.save(buffer, "JPEG", quality=OCR_JPEG_QUALITY)
    return buffer.getvalue()


def as_data_uri(jpeg: bytes) -> str:
    """Return `jpeg` as the `data:` URI an image content part carries."""
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
