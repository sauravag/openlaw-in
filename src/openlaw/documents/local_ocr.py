"""Read a page image on this machine, with OCRia-nano through LiteParse.

The default page reader for `openlaw.documents.vision_ocr`. Measured against
the LLM reader on real High Court judgments and Hindi pages
(`scripts/ocr_bakeoff.py`): as accurate or better on every set, ~13x faster,
and free -- no key, no network, no per-page bill. Its mistakes are misread
letters, where the LLM's were fluent invention (a client's surname swapped
for another on a clean page), which for legal paperwork is the difference
that matters.

**Process-isolated.** Pages are parsed in LiteParse's pool of worker
processes, not in the API process. The input is an upload from anyone, and
the parser is native code (Rust and ONNX Runtime): a crafted image that
crashes or hangs it kills one worker, which is replaced, rather than the
server. `PARSE_TIMEOUT_SECONDS` is a hard deadline per page for the same
reason. The pool is also what makes one reader safe to share across the
threads FastAPI runs synchronous handlers on.

**Refused loudly when absent.** LiteParse falls back to Tesseract when the
OCRia-nano models are missing unless told the backend explicitly -- and told
explicitly, it fails every page. Either would push every page onto the paid
LLM fallback with nobody knowing why the bill rose, so a missing install is
an error at startup with the fix in the message.

Licence: LiteParse is Apache-2.0; the OCRia-nano weights are under the
OCRia-nano Model License (RAIL-M based), free for non-commercial and small
organisations. See README.
"""

from __future__ import annotations

import atexit
import logging
from typing import Any

logger = logging.getLogger(__name__)

#: The LiteParse model package, and the backend name it registers.
OCRIA_MODEL = "ocria-nano"

#: Worker processes. Each holds its own copy of the ~100 MB of models; two
#: lets one slow page not stall every other upload.
OCR_WORKERS = 2

#: Hard deadline for one page. A normal page takes well under a second.
PARSE_TIMEOUT_SECONDS = 60.0

_FIX = (
    "Run `lit models pull ocria-nano` (the Docker image does this at build), "
    "or set OPENLAW_DOCUMENT_OCR_BACKEND=llm to read scans with the LLM instead."
)


class OcrBackendUnavailable(RuntimeError):
    """The configured local OCR backend cannot run on this machine."""


class OcriaReader:
    """Reads one page image (JPEG or PNG bytes) to text."""

    def __init__(self, parser: Any) -> None:
        self._parser = parser

    def __call__(self, image: bytes) -> str:
        return str(self._parser.parse(image).text)

    def close(self) -> None:
        """Stop the worker processes. They also exit with the parent."""
        self._parser.close()


def ocria_page_reader() -> OcriaReader:
    """Return a reader, or raise `OcrBackendUnavailable` saying how to fix it."""
    try:
        from liteparse import LiteParse, models
    except ImportError as error:
        raise OcrBackendUnavailable(f"LiteParse is not installed (pip install liteparse). {_FIX}") from error

    installed = [m for m in models.list() if m.name == OCRIA_MODEL and m.complete]
    if not installed:
        raise OcrBackendUnavailable(f"The OCRia-nano models are not installed. {_FIX}")

    parser = LiteParse(
        ocr_backend=OCRIA_MODEL,
        output_format="text",
        quiet=True,
        max_pages=1,
        pool_size=OCR_WORKERS,
        parse_timeout=PARSE_TIMEOUT_SECONDS,
    )
    reader = OcriaReader(parser)
    # Close the worker pool on a normal exit. Left to garbage collection at
    # interpreter shutdown, LiteParse tears down its pipes after the I/O
    # machinery is gone and Python aborts with a fatal error -- on every
    # API shutdown and redeploy.
    atexit.register(reader.close)
    logger.info("ocria-nano ready. version=%s workers=%d", installed[0].version, OCR_WORKERS)
    return reader
