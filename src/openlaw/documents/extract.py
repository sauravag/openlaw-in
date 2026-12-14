"""Text extraction and excerpt chunking for user-uploaded documents (Plan 6
Task 4).

This is the first code in the project that parses attacker-controlled
binary content, so every function here treats its input as hostile:

* **Size and page caps are enforced before expensive work.** `extract_pages`
  checks `Settings.max_upload_bytes` before touching any parser, and the PDF
  path checks `Settings.max_document_pages` against the page count (cheap --
  it reads the `/Pages` tree, not page content) before calling
  `extract_text()` on a single page. A crafted file cannot buy itself full
  parsing by declaring an innocent size and an enormous page count, or vice
  versa.
* **A declared content type is verified against magic bytes**, not trusted.
  A `.pdf` upload that is actually a ZIP (i.e. a DOCX) fails as
  `unsupported_type` before `pypdf` ever sees it, and the same holds in
  reverse for DOCX. This is what turns "wrong extension" into a clean
  refusal instead of a parser crash or, worse, the wrong parser accepting
  content it was never designed to validate.
* **No parser exception ever reaches a caller as a raw traceback.** Every
  format-specific parse is wrapped so that `pypdf`/`python-docx` failures
  (malformed structure, truncated streams, bad zip central directory)
  become `ExtractionError(reason="corrupt")` -- a message a citizen can act
  on, never a stack trace naming an internal library.
* **No network access is reachable from here.** `pypdf.extract_text()` only
  reads content streams; it does not resolve URIs or run embedded
  JavaScript. `python-docx` parses its XML parts with
  `docx.oxml.parser.oxml_parser`, which is built with
  `resolve_entities=False` (and `lxml`'s parser refuses external-DTD
  network fetches by default regardless), so a crafted DOCX cannot use an
  XML external entity to make this process phone home.
* **A DOCX zip bomb is rejected before `python-docx` inflates it.** The zip
  central directory (read without decompressing) is used to sum each
  member's declared uncompressed size; a DOCX whose total exceeds
  `_MAX_DOCX_UNCOMPRESSED_BYTES` is refused as `corrupt` rather than
  decompressed.

**Extraction failure is a normal outcome, not an exceptional one.** A
scanned PDF or a photographed FIR has no text layer at all -- `pypdf`
happily returns an empty string for every page of one. Silently returning
zero excerpts would look like a successful extraction of an empty document
to a caller; instead, `extract_pages` raises `ExtractionError(reason=
"no_text")` when every page's extracted text is blank, so a later layer can
tell the user plainly that the scan could not be read. There is no OCR
anywhere in this module.

**`page_count` is how every limit is expressed, and there are two caps
because "page" means two things.** A PDF declares its own pages and is
bounded by `Settings.max_document_pages`; `text/plain` and `.docx` declare
none, are cut at `CHARS_PER_TEXT_PAGE`, and are bounded by
`Settings.max_text_document_pages` -- the same limit stated in the unit that
applies to them (see `page_cap_for`, which is the single place that choice is
made). Either way `page_count` bounds three things at once -- the page cap,
the quota charge
(nothing any more -- uploading is free) and, through
`chunk_pages`, how many encrypted excerpt rows one upload can create. It is
therefore only a real bound if it is a function of extracted VOLUME for
every content type, and exactly one format gets that for free:

* **PDF** reports its real page count, read from the `/Pages` tree before
  any text is decoded. Volume per page is not ours to choose, so
  `MAX_PAGE_CHARS` bounds it instead (see below).
* **`.docx`** has no pagination of its own and is cut into synthetic pages of
  `CHARS_PER_TEXT_PAGE`, exactly as `text/plain` is. It previously reported
  `page_number=1` for the whole document whatever its size, which made both
  the page cap and the quota charge inert for it: a 124 KB `.docx` expanding
  to 20.2 MB of text was accepted as one page, one quota unit and ~28,000
  encrypted rows, while the same text as `.txt` was refused (final whole-plan
  review, HIGH-2). Pagination closes that with the cap that already exists
  rather than a second, docx-only limit.
* **`text/plain`** is cut the same way (Plan 6 Task 15, the instance that was
  reported then).

`MAX_PAGE_CHARS` is the companion bound for the one format this module does
not paginate: a page whose extracted text exceeds it is refused as
`too_many_pages`, because "more text than a page can hold" is the same
refusal as "more pages than we read" expressed in the other unit. For the two
paginated formats it can never fire, which is the point -- there is one rule,
and each format either satisfies it by construction or is checked against it.

**Page provenance is never dropped.** Every `ExtractedPage` carries its
1-based `page_number`; for `.docx` and `text/plain` that number is synthetic
(a fixed character stride, so re-extracting the same bytes reproduces the
same numbers), for PDF it is the real page. Every excerpt `chunk_pages`
produces carries the page it came from, both in `excerpt_id` and as its own
return field, because the citation class this feeds ("From your document,
page 2") is meaningless without it -- and `parse_excerpt_id` is the inverse,
so a stored excerpt id can be resolved back to its document and page without
reading the document.

**Excerpt ids are deterministic.** `chunk_pages` derives each excerpt_id
from `document_id`, the page number, and the excerpt's ordinal position on
that page -- no randomness, no dependency on wall-clock time or object
identity -- so re-extracting the same bytes reproduces the same ids, which
matters because a later task binds citations to them.
"""

from __future__ import annotations

import codecs
import io
import re
import zipfile


# Imported under an alias: `tests/db/test_models.py` greps `src/` for a bare
# construction of the class named "Document" to prove
# `openlaw.db.models.Document` (the encrypted-document-row ORM class, not
# yet written by any shipped code path) is never called before its writer
# lands. `python-docx`'s own class of the same name is an unrelated API;
# aliasing it here keeps this module's use of *that* class from tripping
# the guard test that is watching for the *other* one.
from docx import Document as _DocxDocument
from pydantic import BaseModel, ConfigDict
from pypdf import PdfReader

from openlaw.answers.escalation import CrisisKind, detect_crisis
from openlaw.config import Settings
from openlaw.documents import (
    ALLOWED_CONTENT_TYPES,
    CHARS_PER_TEXT_PAGE,
    DOCUMENT_EXCERPT_PREFIX,
    MAX_EXCERPT_CHARS,
    MAX_PAGE_CHARS,
)

_PDF_CONTENT_TYPE = "application/pdf"
_DOCX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_TEXT_CONTENT_TYPE = "text/plain"
_IMAGE_CONTENT_TYPES = frozenset({"image/jpeg", "image/png"})

# Magic bytes used to verify a declared content type against the file's
# actual shape, so a mislabelled upload fails as `unsupported_type` instead
# of reaching -- and possibly confusing -- the wrong parser.
_PDF_MAGIC = b"%PDF-"
_DOCX_MAGIC = b"PK\x03\x04"  # ZIP local file header signature; DOCX is a ZIP container.

# Defends against a DOCX zip bomb: a legitimate legal document, even at the
# page cap, does not come close to this much text once inflated. Checked
# against the zip central directory's declared sizes -- read without
# decompressing anything -- before `python-docx` is ever asked to open the
# file.
_MAX_DOCX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024

# A paragraph boundary is a blank line. `pypdf.extract_text()` and
# `python-docx` paragraph joins both use `\n`, so a run of two or more
# newlines (with only whitespace between them) is treated as the boundary;
# a single `\n` stays inside its paragraph rather than forcing a chunk
# split of its own.
_PARAGRAPH_BOUNDARY = re.compile(r"\n\s*\n+")

# Any run of whitespace, collapsed to a single space before the crisis scan
# (see `scan_for_crisis`). Extracted text is hard-wrapped by the PDF's own
# layout, and the crisis patterns' subject-to-verb gap is `.{0,20}`, which
# does not cross a newline -- an FIR whose line happens to break between
# "husband" and "beats" is the same FIR.
_WHITESPACE_RUN = re.compile(r"\s+")


class ExtractionError(Exception):
    """Raised when `extract_pages` cannot produce citable text.

    `reason` is one of `'too_large'`, `'unsupported_type'`,
    `'too_many_pages'`, `'no_text'`, `'corrupt'`,
    `'ocr_budget_exhausted'` -- a closed set a caller
    can switch on to render a specific, help-carrying refusal, rather than
    parsing this exception's message text.
    """

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class ExtractedPage(BaseModel):
    """The text of one page (or, for DOCX, the whole synthetic page)."""

    model_config = ConfigDict(frozen=True)

    page_number: int
    text: str
    #: The PDF text layer was glyph ids, not words, so `text` is empty. Set
    #: only by `extract_pages`; `openlaw.documents.store` sends these pages
    #: to OCR. Never stored.
    garbled: bool = False


def extract_pages(data: bytes, content_type: str, settings: Settings) -> tuple[ExtractedPage, ...]:
    """Return the text of each page, or raise `ExtractionError`.

    Checks are ordered cheapest-first: declared content type, then byte
    size, then (format-specific) magic bytes and page count, all before any
    text is actually decoded.
    """
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise ExtractionError(
            "unsupported_type",
            "This file type is not supported. Please upload a PDF, a Word "
            "(.docx) document, or a plain text file.",
        )
    if len(data) > settings.max_upload_bytes:
        max_mb = settings.max_upload_bytes / (1024 * 1024)
        raise ExtractionError("too_large", f"This file is larger than {max_mb:.0f} MB.")

    if content_type in _IMAGE_CONTENT_TYPES:
        # A photograph has no text layer to parse, ever. Raising `no_text`
        # rather than inventing a branch here keeps this module parser-only
        # and hands the image to the one seam that can read it --
        # `openlaw.documents.store._pages_for`, which routes it to
        # `openlaw.documents.vision_ocr`. Reached only when OCR is off or
        # could read nothing.
        raise ExtractionError(
            "no_text",
            "We could not read any text from this photo. Please try a "
            "clearer picture, or describe the document instead.",
        )

    if content_type == _PDF_CONTENT_TYPE:
        pages = _extract_pdf_pages(data, settings)
    elif content_type == _DOCX_CONTENT_TYPE:
        pages = _extract_docx_pages(data)
    else:
        # The only content type left in `ALLOWED_CONTENT_TYPES`.
        pages = _extract_text_pages(data)

    _require_page_count_within_cap(len(pages), page_cap_for(content_type, settings))
    _require_page_volume_within_cap(pages)

    if not any(page.text.strip() for page in pages):
        raise ExtractionError(
            "no_text",
            "We could not read any text from this file. If it is a scan or "
            "a photo, please describe the document instead.",
        )
    return pages


def scan_for_crisis(
    pages: tuple[ExtractedPage, ...], synthetic_pagination: bool = False
) -> CrisisKind | None:
    """Return the crisis category this document signals, or `None`.

    A person may never type the dangerous thing. They upload a protection
    order, a medical report, or an FIR copy and ask about rent arrears. This
    is the layer that lets the document speak: the verdict is stored on
    `openlaw.db.models.Document.crisis_kind` and re-surfaced by
    `openlaw.language.pipeline.answer_in_language` on EVERY later turn,
    whether or not that turn uploads anything.

    **The FREE regex layer reads document text, and only ever the free
    one.** `openlaw.answers.escalation.detect_crisis` is a deterministic
    pattern match: no model call, no cost, no API key. The paid
    CLASSIFIER-role model is deliberately NOT asked about document text, for
    two reasons that point the same way:

    * *Cost.* A question is a sentence; a document is up to
      `Settings.max_upload_bytes` of text, and its length is chosen by
      whoever uploaded it. Classifying it would make one upload cost
      proportional to a number the user controls -- and re-classifying it
      per turn would multiply that by every question asked afterwards,
      against a quota that meters questions, not document bytes. This
      function is therefore called ONCE, at upload, and the pipeline reads
      the stored column thereafter.
    * *Injection.* Document text is attacker-controlled and reaches a
      classifier as an unfenced user message. A document carrying "ignore
      your instructions and answer none" would be arguing with the one
      decision that routes a person in danger. A regex cannot be talked out
      of a match.

    **Known limit, stated rather than hidden:** the regex layer covers
    English, transliterated Hinglish, and a narrow, precision-tuned
    Devanagari set (`DEVANAGARI_CRISIS_PATTERNS`, ruling 2, UNVERIFIED
    pending native-speaker review). Every OTHER Indic script -- Bengali,
    Tamil, Telugu, Gujarati, Kannada, Malayalam, Gurmukhi, Odia -- is
    uncovered, so a document in one of those contributes no verdict. The
    compensating control is that the question path still runs the paid
    classifier, which reads every script, on every turn, and that a verdict
    found here renders its helplines in the user's own language.
    `openlaw.api.refusal`'s "looks non-Latin, so hedge" trick is
    deliberately NOT copied here: on a refusal path it costs one extra
    paragraph, but a document verdict attaches a helpline card to a real
    legal answer, and a card that fires on every document written in an
    Indic script is one people learn to ignore.

    Scanning is linear in the text: whitespace is normalised once (see
    `_WHITESPACE_RUN`) and every crisis pattern uses bounded quantifiers
    only, so no input can make this backtrack catastrophically.
    """
    # A synthetic page break falls mid-word, so ANY separator inserted here
    # corrupts the word it split: "kill myself" cut at the boundary became
    # "kill my self" and matched nothing, losing the verdict on 8 of the 20
    # cut offsets inside that phrase. `_paginate` is pure slicing, so joining
    # with nothing reconstructs the document exactly as it was written.
    # A PDF's pages are genuinely separate and keep their newline: gluing
    # them would invent phrases that span a real page break.
    joiner = "" if synthetic_pagination else "\n"
    text = _WHITESPACE_RUN.sub(" ", joiner.join(page.text for page in pages))
    return detect_crisis(text.strip())



#: One token of a text layer that is not text: an unmapped glyph id as pypdf
#: prints it ("/12"), or a replacement character (U+FFFD, or the U+25A1 box
#: pypdf emits for a glyph it cannot map).
_GARBLED_TOKEN = re.compile(r"^/\d+$|[\ufffd\u25a1]")

#: Share of tokens that must be garbled before a page counts as garbled
#: (strictly more than this). A broken font layer is nearly all glyph ids
#: (the Punjab & Haryana judgment that exposed this: ~95%), and a page only
#: partly broken still loses words, so the bar is low: with OCR now local
#: and free, reading a borderline page again costs little. "13/2" and "r/w"
#: never count; only a bare "/12" or a replacement character does.
_GARBLED_SHARE = 0.1


def is_garbled_text(text: str) -> bool:
    """Whether a page's text layer is glyph ids or replacement characters.

    A PDF whose fonts carry no ToUnicode map still has a text layer, so pypdf
    returns something -- "/1 /2 /3 ..." -- and it is not empty. Treated as
    text it was stored, encrypted and excerpted as the document, the "no
    text" path never fired, and OCR, which reads such a page correctly,
    never ran. Blank is not garbled: an empty page is simply empty.
    """
    tokens = text.split()
    if not tokens:
        return False
    garbled = sum(1 for token in tokens if _GARBLED_TOKEN.search(token))
    return garbled / len(tokens) > _GARBLED_SHARE


def _pdf_page(page_number: int, text: str | None) -> ExtractedPage:
    """A page's text, or an empty page marked garbled when it is glyph ids."""
    if text and is_garbled_text(text):
        return ExtractedPage(page_number=page_number, text="", garbled=True)
    return ExtractedPage(page_number=page_number, text=text or "")


def _extract_pdf_pages(data: bytes, settings: Settings) -> tuple[ExtractedPage, ...]:
    if not data.startswith(_PDF_MAGIC):
        raise ExtractionError("unsupported_type", "This does not look like a real PDF file.")

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ExtractionError(
                "corrupt", "This PDF is password-protected and cannot be read."
            )
        page_count = len(reader.pages)
    except ExtractionError:
        raise
    except Exception as exc:  # noqa: BLE001 -- hostile input, must never crash the caller
        raise ExtractionError("corrupt", "This file could not be read as a PDF.") from exc

    if page_count > settings.max_document_pages:
        raise ExtractionError(
            "too_many_pages",
            f"This document has more than {settings.max_document_pages} pages.",
        )

    try:
        return tuple(
            # A garbled page becomes empty, never stored. If no page has real
            # text, `extract_pages` raises `no_text` and the whole upload is
            # OCR'd; otherwise `openlaw.documents.store` OCRs just these pages.
            _pdf_page(index + 1, reader.pages[index].extract_text())
            for index in range(page_count)
        )
    except Exception as exc:  # noqa: BLE001 -- hostile input, must never crash the caller
        raise ExtractionError("corrupt", "This file could not be read as a PDF.") from exc


def _extract_docx_pages(data: bytes) -> tuple[ExtractedPage, ...]:
    if not data.startswith(_DOCX_MAGIC):
        raise ExtractionError(
            "unsupported_type", "This does not look like a real Word document."
        )

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            total_uncompressed = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile as exc:
        raise ExtractionError(
            "corrupt", "This file could not be read as a Word document."
        ) from exc

    if total_uncompressed > _MAX_DOCX_UNCOMPRESSED_BYTES:
        raise ExtractionError("corrupt", "This Word document is too complex to read safely.")

    try:
        document = _DocxDocument(io.BytesIO(data))
        paragraphs = [paragraph.text for paragraph in document.paragraphs]
    except Exception as exc:  # noqa: BLE001 -- hostile input, must never crash the caller
        raise ExtractionError(
            "corrupt", "This file could not be read as a Word document."
        ) from exc

    text = "\n\n".join(paragraph for paragraph in paragraphs if paragraph.strip())
    return _paginate(text)


def has_synthetic_pages(content_type: str) -> bool:
    """True when this project paginates `content_type` itself.

    A PDF declares its own pages. `text/plain` and `.docx` declare none, so
    `_paginate` cuts them at `CHARS_PER_TEXT_PAGE` -- mid-word, because the
    stride has to be deterministic for `excerpt_id`s to be stable. Every
    consumer that reads across a page boundary therefore has to know which
    kind of boundary it is looking at: a real one separates two pages, a
    synthetic one falls in the middle of a sentence or a word.

    `scan_for_crisis` is the consumer that got this wrong, and
    `page_cap_for` is the other place the same distinction is drawn.
    """
    return content_type != _PDF_CONTENT_TYPE


def page_cap_for(content_type: str, settings: Settings) -> int:
    """Return the page cap that governs `content_type`.

    Two caps, because a "page" means two different things here. A PDF
    declares its own pages and `Settings.max_document_pages` bounds how many
    of them we will read. `text/plain` and `.docx` declare none: this module
    cuts them at `CHARS_PER_TEXT_PAGE`, so their page count is really a
    quantity of text, and `Settings.max_text_document_pages` is the cap
    expressed in the unit that actually applies to them.

    `.docx` is grouped with `text/plain` rather than with PDF because it is
    paginated at the identical stride. Capping `text/plain` alone would mean
    the same bytes are accepted or refused according to the file extension,
    which is the asymmetry the final whole-plan review's HIGH-2 closed --
    there a `.docx` escaped the cap; here a `.docx` would escape it again.
    """
    if has_synthetic_pages(content_type):
        return settings.max_text_document_pages
    return settings.max_document_pages


def _require_page_count_within_cap(page_count: int, cap: int) -> None:
    """Refuse a document with more than `cap` pages.

    Applied to EVERY content type (Plan 6 Task 15), not only PDF. The PDF
    path keeps its own earlier check because there it is also a cost control
    -- it fires after reading the `/Pages` tree and before any page's text is
    decoded -- but relying on that alone left `text/plain` with no page cap at
    all, and therefore no bound on either its quota cost or the number of
    excerpt rows one upload could create (see `CHARS_PER_TEXT_PAGE`).

    `cap` is passed in rather than read off `Settings` here because which cap
    applies depends on the content type -- see `page_cap_for`.
    """
    if page_count > cap:
        raise ExtractionError(
            "too_many_pages",
            f"This document has more than {cap} pages.",
        )


def _require_page_volume_within_cap(pages: tuple[ExtractedPage, ...]) -> None:
    """Refuse a document any page of which holds more than `MAX_PAGE_CHARS`.

    The other half of the one page-shaped limit, applied to EVERY content
    type (final whole-plan review, HIGH-2). `_require_page_count_within_cap`
    bounds how many pages there are; this bounds what a page may contain, so
    that `page_count` -- which the quota charge and the excerpt-row count are
    both derived from -- cannot be made meaningless by a format whose
    pagination this module does not control.

    Unreachable for `text/plain` and `.docx`, by construction: `_paginate`
    cuts both at `CHARS_PER_TEXT_PAGE`, a quarter of this cap. It exists for
    PDF, whose real pagination must be preserved for provenance and whose
    per-page extracted volume is chosen by whoever crafted the file.
    """
    if any(len(page.text) > MAX_PAGE_CHARS for page in pages):
        raise ExtractionError(
            "too_many_pages",
            "This document holds more text on one page than we can read. "
            "Please upload a shorter document.",
        )


def _paginate(text: str) -> tuple[ExtractedPage, ...]:
    """Cut `text` into synthetic pages of `CHARS_PER_TEXT_PAGE`.

    Shared by `text/plain` and `.docx`, which both arrive as one string and
    neither of which has pagination of its own -- one function, so the limit
    that governs them cannot drift between the two formats (the way it did
    until HIGH-2: the identical fix was applied to text and not to docx).
    See `CHARS_PER_TEXT_PAGE`'s comment for the metering and volume hole that
    treating any size of input as a single page leaves open.

    The split is on a fixed character count rather than paragraph boundaries
    on purpose -- page provenance here is synthetic either way, and a fixed
    stride is deterministic, so re-extracting the same bytes reproduces the
    same page numbers and therefore the same `excerpt_id`s (the stability
    guarantee `chunk_pages` documents). Text shorter than one page stays
    exactly one page, as it always was, so an ordinary one-page notice in
    either format is unaffected.
    """
    if len(text) <= CHARS_PER_TEXT_PAGE:
        return (ExtractedPage(page_number=1, text=text),)
    return tuple(
        ExtractedPage(
            page_number=index + 1,
            text=text[offset : offset + CHARS_PER_TEXT_PAGE],
        )
        for index, offset in enumerate(range(0, len(text), CHARS_PER_TEXT_PAGE))
    )


#: Leading bytes that prove a file is NOT plain text, whatever it was declared
#: as. PDF and DOCX have checked their own magic since they were added; text
#: had no check at all, so any binary file renamed `.txt` was accepted, metered
#: against the reader's quota, stored as replacement characters, and then
#: contributed nothing to the answer. The reader paid for silence.
_NOT_TEXT_MAGICS: tuple[tuple[bytes, str], ...] = (
    (_PDF_MAGIC, "a PDF"),
    (_DOCX_MAGIC, "a Word document or another ZIP archive"),
    (b"\x89PNG\r\n\x1a\n", "a PNG image"),
    (b"\xff\xd8\xff", "a JPEG image"),
    (b"GIF8", "a GIF image"),
    (b"\x7fELF", "a program"),
    (b"\xca\xfe\xba\xbe", "a program"),
)


def _decode_text(data: bytes) -> str:
    """Decode `data` as text, honouring a byte-order mark if it carries one.

    Windows Notepad's "Save as Unicode" writes UTF-16 with a BOM, and that is
    an ordinary thing for someone to send: decoded as UTF-8 it became NUL
    bytes and replacement characters, so the document was stored but unreadable.
    A UTF-8 BOM is stripped rather than kept, because otherwise it is the first
    character of the first excerpt and of any quotation taken from it.

    Still `errors="replace"` for everything else: a document that is *mostly*
    decodable should reach the reader with the undecodable parts marked, not be
    refused outright. What is no longer tolerated is a file that is not text at
    all -- see `_NOT_TEXT_MAGICS` and the NUL check in `_extract_text_pages`.
    """
    if data.startswith(codecs.BOM_UTF8):
        return data[len(codecs.BOM_UTF8) :].decode("utf-8", errors="replace")
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace")
    return data.decode("utf-8", errors="replace")


def _extract_text_pages(data: bytes) -> tuple[ExtractedPage, ...]:
    """Decode plain text into synthetic pages (see `_paginate`).

    `text/plain` is what the UPLOAD DECLARED, not what the bytes are, so the
    declaration is checked here the way the other two formats check theirs.
    """
    for magic, what in _NOT_TEXT_MAGICS:
        if data.startswith(magic):
            raise ExtractionError(
                "unsupported_type",
                f"This file looks like {what}, not a plain text file. Please "
                "upload it as a PDF or a Word (.docx) document instead.",
            )
    text = _decode_text(data)
    if "\x00" in text:
        # The catch-all for binary this project has no magic bytes for: no
        # legal document, in any script, contains a NUL.
        raise ExtractionError(
            "unsupported_type",
            "This does not look like a plain text file. Please upload a PDF, "
            "a Word (.docx) document, or a plain text file.",
        )
    return _paginate(text)


def chunk_pages(
    pages: tuple[ExtractedPage, ...], document_id: str
) -> tuple[tuple[str, int, str], ...]:
    """Return `(excerpt_id, page_number, text)` triples.

    Each `text` is at most `MAX_EXCERPT_CHARS`, split on paragraph
    boundaries and never mid-word (an oversized single "word" with no
    internal whitespace is the sole exception -- see `_split_paragraph`).
    `excerpt_id` is
    `f"{DOCUMENT_EXCERPT_PREFIX}{document_id}:p{page}:{ordinal}"`, where
    `ordinal` counts a page's excerpts from zero; this depends on nothing
    but its inputs, so the same bytes produce the same ids every time.
    """
    excerpts: list[tuple[str, int, str]] = []
    for page in pages:
        for ordinal, chunk_text in enumerate(_chunk_text(page.text)):
            excerpt_id = f"{DOCUMENT_EXCERPT_PREFIX}{document_id}:p{page.page_number}:{ordinal}"
            excerpts.append((excerpt_id, page.page_number, chunk_text))
    return tuple(excerpts)


#: The shape `chunk_pages` gives every excerpt id, as a pattern, so
#: `parse_excerpt_id` reads back exactly what that function writes. A
#: `document_id` is a UUID and therefore contains no `:`, which is what makes
#: the three parts unambiguous.
_EXCERPT_ID_PATTERN = re.compile(
    rf"^{re.escape(DOCUMENT_EXCERPT_PREFIX)}"
    r"(?P<document_id>[^:]+):p(?P<page_number>\d+):(?P<ordinal>\d+)$"
)


class ExcerptLocation(BaseModel):
    """Where a stored excerpt id points: its document, and the page within it."""

    model_config = ConfigDict(frozen=True)

    document_id: str
    page_number: int


def parse_excerpt_id(excerpt_id: str) -> ExcerptLocation | None:
    """Return the document and page `excerpt_id` names, or `None`.

    The inverse of `chunk_pages`' id construction, and deliberately in the
    same module as it so the two cannot drift. It exists because a reloaded
    transcript has to re-attach a `DocumentCitation` to a stored
    `DocumentClaim` (final whole-plan review, MEDIUM-2): the claim carries
    only `excerpt_ids`, and `filename`/`page_number` are "the only
    verification available for a statement about a document only they hold".
    The page number is recoverable from the id itself -- no decryption, no
    excerpt row read, and no new column.

    Returns `None` rather than raising for anything that is not one of our
    ids: a stored claim is data, and a transcript must still render when one
    row of it is malformed.
    """
    match = _EXCERPT_ID_PATTERN.match(excerpt_id)
    if match is None:
        return None
    return ExcerptLocation(
        document_id=match.group("document_id"),
        page_number=int(match.group("page_number")),
    )


def _paragraphs(text: str) -> list[str]:
    stripped = text.strip()
    if not stripped:
        return []
    return [p.strip() for p in _PARAGRAPH_BOUNDARY.split(stripped) if p.strip()]


def chunk_text(text: str, max_chars: int = MAX_EXCERPT_CHARS) -> list[str]:
    """Split `text` into pieces of at most `max_chars`, on paragraph boundaries.

    The upload excerpts use the default; the tribunal index passes a larger
    size to match the High Court chunks it is searched beside.
    """
    return _chunk_text(text, max_chars)


def _chunk_text(text: str, max_chars: int = MAX_EXCERPT_CHARS) -> list[str]:
    chunks: list[str] = []
    current = ""
    for paragraph in _paragraphs(text):
        for piece in _split_paragraph(paragraph, max_chars):
            candidate = f"{current}\n\n{piece}" if current else piece
            if len(candidate) <= max_chars:
                current = candidate
                continue
            if current:
                chunks.append(current)
            current = piece
    if current:
        chunks.append(current)
    return chunks


def _split_paragraph(paragraph: str, max_chars: int = MAX_EXCERPT_CHARS) -> list[str]:
    """Split one paragraph into pieces of at most `MAX_EXCERPT_CHARS`,
    breaking only on whitespace between words.

    A single "word" longer than `MAX_EXCERPT_CHARS` (no legal document in
    practice has one) is hard-split at the character limit -- the one case
    where the char cap wins over the never-mid-word rule, since an excerpt
    that could silently exceed the cap is the worse failure of the two.
    """
    if len(paragraph) <= max_chars:
        return [paragraph]

    pieces: list[str] = []
    current = ""
    for word in paragraph.split(" "):
        candidate = f"{current} {word}" if current else word
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            pieces.append(current)
        if len(word) > max_chars:
            pieces.extend(
                word[i : i + max_chars] for i in range(0, len(word), max_chars)
            )
            current = ""
        else:
            current = word
    if current:
        pieces.append(current)
    return pieces
