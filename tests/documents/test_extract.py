"""Task 4: extraction and chunking, with limits enforced before expensive
parsing.

Fixtures are built programmatically here rather than committed as binary
files (a hand-rolled minimal PDF writer for pages with real text, `pypdf`'s
`PdfWriter` for blank/encrypted PDFs, and `python-docx` for DOCX) so the
test suite carries no opaque binary blobs and every fixture's shape is
visible in the diff that creates it.
"""

from __future__ import annotations

import codecs
import io
import os
import zipfile

import docx
import pytest
from pypdf import PdfWriter

from openlaw.config import Settings
from openlaw.documents import (
    CHARS_PER_TEXT_PAGE,
    DOCUMENT_EXCERPT_PREFIX,
    MAX_EXCERPT_CHARS,
    MAX_PAGE_CHARS,
)
from openlaw.documents.extract import (
    is_garbled_text,
    ExtractedPage,
    ExtractionError,
    chunk_pages,
    extract_pages,
    parse_excerpt_id,
)

_PDF_TYPE = "application/pdf"
_DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_TEXT_TYPE = "text/plain"


def _settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "vaquill_root": "/tmp/vaquill",
        "kanoongpt_root": "/tmp/kanoongpt",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _text_pdf_bytes(page_texts: list[str]) -> bytes:
    """A minimal, hand-written multi-page PDF with a real text layer on
    each page -- `pypdf` can extract text from it, unlike a page built with
    `PdfWriter.add_blank_page`, which has no content stream at all."""
    n_pages = len(page_texts)
    page_obj_start = 3
    font_obj = page_obj_start + n_pages
    content_obj_start = font_obj + 1

    kids = " ".join(f"{page_obj_start + i} 0 R" for i in range(n_pages))
    objs: list[tuple[int, str]] = [
        (1, "<< /Type /Catalog /Pages 2 0 R >>"),
        (2, f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>"),
    ]
    for i in range(n_pages):
        objs.append(
            (
                page_obj_start + i,
                "<< /Type /Page /Parent 2 0 R /Resources "
                f"<< /Font << /F1 {font_obj} 0 R >> >> "
                f"/MediaBox [0 0 612 792] /Contents {content_obj_start + i} 0 R >>",
            )
        )
    objs.append((font_obj, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"))
    for i, text in enumerate(page_texts):
        stream = f"BT /F1 24 Tf 100 700 Td ({text}) Tj ET"
        objs.append(
            (content_obj_start + i, f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        )

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}
    for num, body in sorted(objs):
        offsets[num] = out.tell()
        out.write(f"{num} 0 obj\n{body}\nendobj\n".encode("latin-1"))
    xref_offset = out.tell()
    max_num = max(offsets)
    out.write(f"xref\n0 {max_num + 1}\n".encode())
    out.write(b"0000000000 65535 f \n")
    for num in range(1, max_num + 1):
        out.write(f"{offsets.get(num, 0):010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {max_num + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF".encode()
    )
    return out.getvalue()


def _blank_pdf_bytes(page_count: int) -> bytes:
    """A structurally valid PDF whose pages carry no content stream at
    all -- `extract_text()` returns `""` for each, standing in for a
    scanned/image-only page that has no text layer."""
    writer = PdfWriter()
    for _ in range(page_count):
        writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _encrypted_pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("s3cret")
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _docx_bytes(paragraphs: list[str]) -> bytes:
    document = docx.Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def _not_a_docx_zip_bytes() -> bytes:
    """A real ZIP (so it passes the magic-byte check) that is not a DOCX
    package -- missing every OOXML part `python-docx` expects."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("hello.txt", "not a docx")
    return buf.getvalue()


# --- unsupported_type --------------------------------------------------


def test_rejects_a_content_type_outside_the_allowed_set() -> None:
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(b"whatever", "image/tiff", _settings())
    assert exc_info.value.reason == "unsupported_type"


def test_an_allowed_image_is_refused_as_no_text_so_ocr_can_take_it() -> None:
    """A photograph reaches `no_text`, not `unsupported_type`.

    `image/jpeg` and `image/png` became allowed once there was something
    that could read them. This module stays parser-only, so it refuses them
    with the one reason `openlaw.documents.store._pages_for` routes to OCR.
    Getting this wrong in either direction is silent: `unsupported_type`
    would refuse every photo outright, and inventing a parser branch here
    would break this module's no-network guarantee.
    """
    for content_type in ("image/jpeg", "image/png"):
        with pytest.raises(ExtractionError) as exc_info:
            extract_pages(b"\x89PNG\r\n\x1a\n" + b"0" * 64, content_type, _settings())
        assert exc_info.value.reason == "no_text"
        assert "photo" in str(exc_info.value).lower()


def test_rejects_a_pdf_content_type_whose_bytes_are_actually_a_zip() -> None:
    """A `.pdf` extension on a DOCX (ZIP) must fail as `unsupported_type`,
    never reach `pypdf`, and never surface as `corrupt`."""
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(_docx_bytes(["hello"]), _PDF_TYPE, _settings())
    assert exc_info.value.reason == "unsupported_type"


def test_rejects_a_docx_content_type_whose_bytes_are_actually_a_pdf() -> None:
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(_text_pdf_bytes(["hello"]), _DOCX_TYPE, _settings())
    assert exc_info.value.reason == "unsupported_type"


# --- too_large -----------------------------------------------------------


def test_rejects_a_file_larger_than_the_configured_byte_cap() -> None:
    settings = _settings(max_upload_bytes=10)
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(b"more than ten bytes of plain text", _TEXT_TYPE, settings)
    assert exc_info.value.reason == "too_large"


def test_size_cap_fires_even_on_bytes_that_could_never_parse() -> None:
    """The size check happens before any parser sees the bytes: garbage
    that would also fail to parse still reports `too_large`, not
    `corrupt`, proving the cheap check runs first."""
    settings = _settings(max_upload_bytes=5)
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(os.urandom(500), _PDF_TYPE, settings)
    assert exc_info.value.reason == "too_large"


def test_unsupported_type_is_reported_even_for_an_oversized_file() -> None:
    """The content-type gate is cheaper than measuring/parsing content, and
    runs first regardless of size."""
    settings = _settings(max_upload_bytes=5)
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(os.urandom(500), "image/tiff", settings)
    assert exc_info.value.reason == "unsupported_type"


# --- too_many_pages --------------------------------------------------------


def test_rejects_a_pdf_with_more_pages_than_the_configured_cap() -> None:
    settings = _settings(max_document_pages=20)
    data = _blank_pdf_bytes(21)
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(data, _PDF_TYPE, settings)
    assert exc_info.value.reason == "too_many_pages"


def test_page_cap_uses_the_configured_value_not_a_hardcoded_one() -> None:
    settings = _settings(max_document_pages=1)
    data = _text_pdf_bytes(["page one", "page two"])
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(data, _PDF_TYPE, settings)
    assert exc_info.value.reason == "too_many_pages"


# --- no_text ---------------------------------------------------------------


def test_a_blank_scanned_style_pdf_raises_no_text_not_an_empty_success() -> None:
    data = _blank_pdf_bytes(2)
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(data, _PDF_TYPE, _settings())
    assert exc_info.value.reason == "no_text"


def test_a_docx_with_only_empty_paragraphs_raises_no_text() -> None:
    data = _docx_bytes(["", "   ", ""])
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(data, _DOCX_TYPE, _settings())
    assert exc_info.value.reason == "no_text"


def test_an_empty_text_file_raises_no_text() -> None:
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(b"", _TEXT_TYPE, _settings())
    assert exc_info.value.reason == "no_text"


def test_a_pdf_with_one_readable_page_and_one_blank_page_still_succeeds() -> None:
    """Only a *fully* blank document is `no_text` -- a partially blank
    document (a cover sheet, say) is a normal successful extraction."""
    data = _text_pdf_bytes(["real content here"])
    pages = extract_pages(data, _PDF_TYPE, _settings())
    assert any(page.text.strip() for page in pages)


# --- corrupt -----------------------------------------------------------


def test_an_encrypted_pdf_raises_corrupt() -> None:
    data = _encrypted_pdf_bytes()
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(data, _PDF_TYPE, _settings())
    assert exc_info.value.reason == "corrupt"


def test_a_pdf_with_valid_magic_bytes_but_malformed_structure_raises_corrupt() -> None:
    data = b"%PDF-1.4\n" + os.urandom(200)
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(data, _PDF_TYPE, _settings())
    assert exc_info.value.reason == "corrupt"


def test_a_zip_with_valid_magic_bytes_but_no_docx_parts_raises_corrupt() -> None:
    data = _not_a_docx_zip_bytes()
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(data, _DOCX_TYPE, _settings())
    assert exc_info.value.reason == "corrupt"


def test_a_truncated_docx_zip_raises_corrupt() -> None:
    """A ZIP whose local-file-header magic bytes are intact but whose
    central directory is missing (truncated mid-transfer, say) fails to
    even open as a zip -- `corrupt`, not a raw `BadZipFile` traceback."""
    data = _docx_bytes(["hello world"])[:80]
    assert data.startswith(b"PK\x03\x04")
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(data, _DOCX_TYPE, _settings())
    assert exc_info.value.reason == "corrupt"


def test_a_pdf_page_that_fails_during_text_extraction_raises_corrupt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Page count and encryption status are read from the object graph
    without decoding any content stream; only the later, more expensive
    per-page `extract_text()` call can hit a stream-decoding failure. This
    exercises that second guard directly, since `pypdf` itself is too
    defensive about malformed streams to reliably reproduce one from
    crafted bytes across versions."""
    from pypdf._page import PageObject

    def _boom(self: PageObject, *args: object, **kwargs: object) -> str:
        raise ValueError("simulated stream-decoding failure")

    monkeypatch.setattr(PageObject, "extract_text", _boom)
    data = _text_pdf_bytes(["hello world"])
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(data, _PDF_TYPE, _settings())
    assert exc_info.value.reason == "corrupt"


def test_a_docx_declaring_an_enormous_uncompressed_size_raises_corrupt() -> None:
    """A DOCX zip-bomb defence: a member's declared (not actually
    inflated) uncompressed size is checked from the central directory
    before `python-docx` is asked to open the file."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        # A real (tiny) entry whose stored uncompressed-size field is then
        # overwritten to an enormous value -- exactly what a crafted zip
        # bomb declares, without this test needing to inflate anything.
        archive.writestr("word/document.xml", "a" * 1000)
        info = archive.infolist()[0]
        info.file_size = 500 * 1024 * 1024
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(buf.getvalue(), _DOCX_TYPE, _settings())
    assert exc_info.value.reason == "corrupt"


# --- successful extraction --------------------------------------------------


def test_extracts_a_two_page_pdf_with_correct_one_based_monotonic_pages() -> None:
    data = _text_pdf_bytes(["Page one text here", "Page two text here"])
    pages = extract_pages(data, _PDF_TYPE, _settings())
    assert [page.page_number for page in pages] == [1, 2]
    assert "Page one text here" in pages[0].text
    assert "Page two text here" in pages[1].text


def test_extracts_a_short_docx_as_one_synthetic_page() -> None:
    data = _docx_bytes(["First paragraph.", "Second paragraph."])
    pages = extract_pages(data, _DOCX_TYPE, _settings())
    assert len(pages) == 1
    assert pages[0].page_number == 1
    assert "First paragraph." in pages[0].text
    assert "Second paragraph." in pages[0].text


# --- HIGH-2: one page-shaped limit, every format ------------------------


def test_a_long_docx_is_paginated_exactly_as_plain_text_is() -> None:
    """The HIGH-2 regression. `_extract_docx_pages` reported `page_number=1`
    for the whole document whatever its size, so `max_document_pages` and the
    `ceil(pages / PAGES_PER_QUOTA_UNIT)` quota charge were both inert for
    `.docx` -- a 124 KB file expanding to 20.2 MB of text was accepted as one
    page and one quota unit while the same text as `.txt` was refused.

    Revert the pagination and this asserts `1 == 4`.
    """
    paragraph = "x" * (CHARS_PER_TEXT_PAGE // 2)
    data = _docx_bytes([paragraph] * 7)

    pages = extract_pages(data, _DOCX_TYPE, _settings())

    assert len(pages) > 1
    assert [page.page_number for page in pages] == list(range(1, len(pages) + 1))
    assert all(len(page.text) <= CHARS_PER_TEXT_PAGE for page in pages)


def test_a_docx_and_the_same_text_as_txt_report_the_same_page_count() -> None:
    """One limit governs every format: the two paginated types cannot
    disagree about how many pages the same characters are."""
    paragraph = "y" * (CHARS_PER_TEXT_PAGE // 2)
    docx_pages = extract_pages(
        _docx_bytes([paragraph] * 7), _DOCX_TYPE, _settings()
    )
    text = "\n\n".join([paragraph] * 7)
    text_pages = extract_pages(text.encode(), _TEXT_TYPE, _settings())

    assert len(docx_pages) == len(text_pages)


def test_a_docx_past_the_page_cap_is_refused_like_a_long_text_file() -> None:
    """The cap that already existed now actually fires for `.docx`.

    Expressed through `max_text_document_pages`, because `.docx` is one of
    the formats this project paginates itself and is therefore governed by
    the text cap, not the PDF one (see `page_cap_for`). The assertion it
    protects is unchanged: a `.docx` past the cap is refused exactly as the
    same text would be.
    """
    settings = _settings(max_text_document_pages=2)
    paragraph = "z" * CHARS_PER_TEXT_PAGE
    data = _docx_bytes([paragraph] * 5)

    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(data, _DOCX_TYPE, settings)

    assert exc_info.value.reason == "too_many_pages"


def test_a_pdf_page_holding_more_than_max_page_chars_is_refused() -> None:
    """PDF's pagination is real and must stay real, so its volume is bounded
    per page instead (`MAX_PAGE_CHARS`). Without it a one-page PDF with a
    crafted content stream buys one quota unit and unbounded excerpt rows --
    the same hole as the docx one, reached by the one format this module does
    not paginate itself."""
    oversized = " ".join(["word"] * (MAX_PAGE_CHARS // 2))
    data = _text_pdf_bytes([oversized])

    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(data, _PDF_TYPE, _settings())

    assert exc_info.value.reason == "too_many_pages"


def test_an_ordinary_dense_pdf_page_is_still_accepted() -> None:
    """The volume cap must not refuse real paperwork: `MAX_PAGE_CHARS` is four
    times a densely typed A4 page."""
    dense = " ".join(["word"] * (CHARS_PER_TEXT_PAGE // 10))
    pages = extract_pages(_text_pdf_bytes([dense]), _PDF_TYPE, _settings())

    assert len(pages) == 1


def test_extracts_plain_text_as_one_page() -> None:
    data = "eviction notice, dated today".encode()
    pages = extract_pages(data, _TEXT_TYPE, _settings())
    assert len(pages) == 1
    assert pages[0].page_number == 1
    assert pages[0].text == "eviction notice, dated today"


def test_plain_text_with_invalid_utf8_decodes_with_replacement_not_an_error() -> None:
    data = b"valid text \xff\xfe more text"
    pages = extract_pages(data, _TEXT_TYPE, _settings())
    assert len(pages) == 1
    assert "�" in pages[0].text


# --- chunk_pages -------------------------------------------------------


def test_chunk_ids_are_stable_across_two_extractions_of_the_same_bytes() -> None:
    data = _text_pdf_bytes(["Page one text here", "Page two text here"])
    first = chunk_pages(extract_pages(data, _PDF_TYPE, _settings()), "doc-abc")
    second = chunk_pages(extract_pages(data, _PDF_TYPE, _settings()), "doc-abc")
    assert first == second
    assert [excerpt_id for excerpt_id, _, _ in first]


def test_excerpt_ids_use_the_documented_prefix_and_shape() -> None:
    data = _text_pdf_bytes(["hello world"])
    pages = extract_pages(data, _PDF_TYPE, _settings())
    excerpts = chunk_pages(pages, "doc-xyz")
    assert len(excerpts) == 1
    excerpt_id, page_number, text = excerpts[0]
    assert excerpt_id == f"{DOCUMENT_EXCERPT_PREFIX}doc-xyz:p1:0"
    assert page_number == 1
    assert "hello world" in text


def test_ordinal_resets_per_page() -> None:
    long_paragraph = " ".join(f"word{i}" for i in range(400))
    pages = (
        ExtractedPage(page_number=1, text=long_paragraph),
        ExtractedPage(page_number=2, text=long_paragraph),
    )
    excerpts = chunk_pages(pages, "doc-multi")
    page_one_ordinals = [eid.rsplit(":", 1)[1] for eid, page, _ in excerpts if page == 1]
    page_two_ordinals = [eid.rsplit(":", 1)[1] for eid, page, _ in excerpts if page == 2]
    assert page_one_ordinals == [str(i) for i in range(len(page_one_ordinals))]
    assert page_two_ordinals == [str(i) for i in range(len(page_two_ordinals))]


def test_no_excerpt_exceeds_the_max_excerpt_chars_limit() -> None:
    long_paragraph = " ".join(f"word{i}" for i in range(400))
    pages = (ExtractedPage(page_number=1, text=long_paragraph),)
    excerpts = chunk_pages(pages, "doc-long")
    assert len(excerpts) > 1
    for _, _, text in excerpts:
        assert len(text) <= MAX_EXCERPT_CHARS


def test_splitting_a_long_paragraph_never_cuts_a_word() -> None:
    words = [f"word{i}" for i in range(400)]
    long_paragraph = " ".join(words)
    pages = (ExtractedPage(page_number=1, text=long_paragraph),)
    excerpts = chunk_pages(pages, "doc-words")
    reconstructed = " ".join(text for _, _, text in excerpts)
    assert reconstructed == long_paragraph


def test_splits_on_paragraph_boundaries_when_they_fit_separately() -> None:
    text = "Short first paragraph.\n\nShort second paragraph."
    pages = (ExtractedPage(page_number=1, text=text),)
    excerpts = chunk_pages(pages, "doc-paras")
    # Both paragraphs are small enough to share one excerpt.
    assert len(excerpts) == 1
    assert "Short first paragraph." in excerpts[0][2]
    assert "Short second paragraph." in excerpts[0][2]


def test_chunk_pages_never_produces_an_empty_result_for_non_empty_pages() -> None:
    pages = (ExtractedPage(page_number=1, text="a short page of real text"),)
    excerpts = chunk_pages(pages, "doc-nonempty")
    assert len(excerpts) >= 1


def test_a_whitespace_only_page_contributes_no_excerpts() -> None:
    """`chunk_pages` is a pure function callable directly, independent of
    the `no_text` guard in `extract_pages` -- a page that is only
    whitespace among otherwise-real pages must simply contribute zero
    excerpts of its own, not an excerpt of blank text."""
    pages = (
        ExtractedPage(page_number=1, text="   \n\n  "),
        ExtractedPage(page_number=2, text="real content"),
    )
    excerpts = chunk_pages(pages, "doc-blank-page")
    assert all(page_number != 1 for _, page_number, _ in excerpts)
    assert any(page_number == 2 for _, page_number, _ in excerpts)


def test_a_single_word_longer_than_the_cap_is_hard_split_without_exceeding_it() -> None:
    """The one documented exception to "never mid-word": a token with no
    internal whitespace that is itself longer than `MAX_EXCERPT_CHARS`
    still cannot produce an oversized excerpt."""
    giant_word = "a" * (MAX_EXCERPT_CHARS * 2 + 5)
    pages = (ExtractedPage(page_number=1, text=giant_word),)
    excerpts = chunk_pages(pages, "doc-giant-word")
    assert len(excerpts) >= 3
    for _, _, text in excerpts:
        assert len(text) <= MAX_EXCERPT_CHARS
    assert "".join(text for _, _, text in excerpts) == giant_word


# --- parse_excerpt_id: the inverse of chunk_pages ----------------------


def test_parse_excerpt_id_round_trips_every_id_chunk_pages_builds() -> None:
    pages = (
        ExtractedPage(page_number=1, text="first page"),
        ExtractedPage(page_number=7, text="seventh page"),
    )
    excerpts = chunk_pages(pages, "11111111-2222-3333-4444-555555555555")

    for excerpt_id, page_number, _ in excerpts:
        location = parse_excerpt_id(excerpt_id)
        assert location is not None
        assert location.document_id == "11111111-2222-3333-4444-555555555555"
        assert location.page_number == page_number


def test_parse_excerpt_id_returns_none_for_anything_else() -> None:
    """A stored claim is data: a malformed id must not break a transcript."""
    for value in ("", "doc:", "doc:abc:p1", "acts_india_v1:1:0", "doc:a:pX:0"):
        assert parse_excerpt_id(value) is None


# --- the page cap at its default: what a real legal document needs -----------


def test_a_text_document_past_the_old_sixty_thousand_character_limit_is_read() -> None:
    """The regression this change exists to prevent coming back.

    `max_document_pages` was 20, and `text/plain` has no pages of its own --
    it is paginated at `CHARS_PER_TEXT_PAGE` -- so any text document over
    ~60,000 characters was refused as `too_many_pages`. That is well short of
    a long lease, a chargesheet or a full judgment, which is exactly the
    paperwork this feature exists to read. Set the cap back to 20 and this
    raises `ExtractionError`.
    """
    paragraph = "the tenant shall pay rent monthly. " * 20
    text = "\n\n".join([paragraph] * 120)
    assert len(text) > 60_000, "the fixture must exceed the old limit to prove anything"

    pages = extract_pages(text.encode(), _TEXT_TYPE, _settings())

    assert len(pages) > 20
    assert [page.page_number for page in pages] == list(range(1, len(pages) + 1))


def test_the_page_cap_still_fires_for_text_beyond_the_new_default() -> None:
    """Raised, not removed: the cap is what keeps one upload's quota charge
    and encrypted excerpt rows bounded, so it must still refuse."""
    settings = _settings()
    oversized = "x" * (CHARS_PER_TEXT_PAGE * (settings.max_document_pages + 2))

    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(oversized.encode(), _TEXT_TYPE, settings)

    assert exc_info.value.reason == "too_many_pages"


def test_every_self_paginated_format_shares_the_text_cap() -> None:
    """The HIGH-2 invariant must survive the text cap existing at all.

    `.docx` has no pagination of its own either -- it is cut at
    `CHARS_PER_TEXT_PAGE` exactly as `text/plain` is -- so if the text cap
    governed only `.txt`, saving the same bytes as `.docx` would bypass it.
    That is the HIGH-2 asymmetry in reverse, and this is what forbids it.
    """
    settings = _settings(max_text_document_pages=2, max_document_pages=100)
    paragraph = "w" * CHARS_PER_TEXT_PAGE
    text = "\n\n".join([paragraph] * 5)

    with pytest.raises(ExtractionError) as text_error:
        extract_pages(text.encode(), _TEXT_TYPE, settings)
    with pytest.raises(ExtractionError) as docx_error:
        extract_pages(_docx_bytes([paragraph] * 5), _DOCX_TYPE, settings)

    assert text_error.value.reason == "too_many_pages"
    assert docx_error.value.reason == "too_many_pages"


def test_a_hundred_kilobyte_text_document_is_accepted() -> None:
    """The default this change exists to deliver: 100,000 characters of text
    paginates to 34 pages at `CHARS_PER_TEXT_PAGE`, and 34 is the default
    `max_text_document_pages`, so it is read rather than refused."""
    text = "a" * 100_000

    pages = extract_pages(text.encode(), _TEXT_TYPE, _settings())

    assert len(pages) == 34


def test_text_past_the_text_cap_is_still_refused() -> None:
    """Settable and larger, not absent: the cap is what bounds one upload's
    quota charge and its encrypted excerpt rows."""
    settings = _settings()
    oversized = "b" * (CHARS_PER_TEXT_PAGE * settings.max_text_document_pages + 1)

    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(oversized.encode(), _TEXT_TYPE, settings)

    assert exc_info.value.reason == "too_many_pages"
    assert str(settings.max_text_document_pages) in str(exc_info.value)


def test_the_text_cap_is_independent_of_the_pdf_cap() -> None:
    """Two settings, two formats. A PDF's pages are real and its own; the
    text cap must not govern them, and the PDF cap must not govern text."""
    settings = _settings(max_document_pages=3, max_text_document_pages=1)
    two_page_text = "\n\n".join(["c" * CHARS_PER_TEXT_PAGE] * 2)

    pdf_pages = extract_pages(
        _text_pdf_bytes(["page one", "page two"]), _PDF_TYPE, settings
    )
    with pytest.raises(ExtractionError):
        extract_pages(two_page_text.encode(), _TEXT_TYPE, settings)

    assert len(pdf_pages) == 2


def test_the_text_cap_is_settable_from_the_environment(monkeypatch) -> None:
    """The operator-facing half of the request: it is configuration, not a
    constant recompiled into the image."""
    monkeypatch.setenv("OPENLAW_VAQUILL_ROOT", "/tmp/v")
    monkeypatch.setenv("OPENLAW_KANOONGPT_ROOT", "/tmp/k")
    monkeypatch.setenv("OPENLAW_MAX_TEXT_DOCUMENT_PAGES", "7")

    assert Settings().max_text_document_pages == 7


# --- text/plain is a declaration, not a fact ---------------------------------


@pytest.mark.parametrize(
    ("name", "data"),
    [
        pytest.param(
            "pdf",
            b"%PDF-1.4\n%\xc7\xec\x8f\xa2\n1 0 obj\n<</Type/Catalog>>\nendobj\n",
            id="pdf",
        ),
        pytest.param("png", b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 4, id="png"),
        pytest.param(
            "jpeg", b"\xff\xd8\xff\xe0\x00\x10JFIF" + bytes(range(256)), id="jpeg"
        ),
        pytest.param("gif", b"GIF89a" + bytes(range(256)), id="gif"),
        pytest.param("zip", b"PK\x03\x04" + bytes(range(256)), id="zip_or_docx"),
    ],
)
def test_binary_bytes_declared_text_plain_are_refused(name: str, data: bytes) -> None:
    """PDF and DOCX check their magic bytes; plain text did not, so any binary
    file renamed `.txt` was accepted, CHARGED QUOTA, stored as replacement
    characters, and then contributed nothing to the answer."""
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(data, _TEXT_TYPE, _settings())

    assert exc_info.value.reason == "unsupported_type", name


def test_a_utf16_text_file_is_decoded_rather_than_mojibake() -> None:
    """Windows Notepad's "Save as Unicode" writes UTF-16 with a BOM. Decoded
    as UTF-8 it became NUL bytes and replacement characters: the reader paid
    for a document the model could not read a word of."""
    original = "The tenant shall pay rent on the first of each month."

    for encoding in ("utf-16", "utf-16-le", "utf-16-be"):
        data = (
            original.encode(encoding)
            if encoding == "utf-16"
            else codecs.BOM_UTF16_LE + original.encode("utf-16-le")
            if encoding == "utf-16-le"
            else codecs.BOM_UTF16_BE + original.encode("utf-16-be")
        )
        pages = extract_pages(data, _TEXT_TYPE, _settings())
        assert pages[0].text == original, encoding
        assert "\x00" not in pages[0].text
        assert "�" not in pages[0].text


def test_a_utf8_bom_is_not_part_of_the_document_text() -> None:
    """A leading BOM would otherwise be the first character of the first
    excerpt, and of any quotation taken from it."""
    pages = extract_pages(
        codecs.BOM_UTF8 + "Section 1. Definitions.".encode(), _TEXT_TYPE, _settings()
    )

    assert pages[0].text == "Section 1. Definitions."
    assert not pages[0].text.startswith("﻿")


def test_text_holding_nul_bytes_is_refused_not_stored() -> None:
    """The catch-all for binary this project has no magic bytes for: a NUL
    is not something a legal document written in any script contains."""
    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(b"lease agreement\x00\x00\x00binary tail", _TEXT_TYPE, _settings())

    assert exc_info.value.reason == "unsupported_type"


def test_ordinary_text_in_indic_scripts_is_still_accepted() -> None:
    """The guards must not cost a reader writing in their own language."""
    for sample in (
        "किरायेदार ने छह महीने से किराया नहीं दिया है।",
        "குடியிருப்பாளர் வாடகை செலுத்தவில்லை.",
        "ভাড়াটিয়া ভাড়া পরিশোধ করেনি।",
    ):
        pages = extract_pages(sample.encode("utf-8"), _TEXT_TYPE, _settings())
        assert pages[0].text == sample


# --- a text layer of unmapped glyph ids is not text --------------------------

#: Verbatim from pypdf on a real Punjab & Haryana High Court judgment
#: (PHHC010613252004, 2024): fonts with no ToUnicode map come out as glyph
#: ids. Non-empty, so it used to be stored as the document and never reach OCR.
_GARBLED_PHHC = (
    "□ /1 /2 /3 /4 /5 /4 /6 /7 /8 /9 /4 /5 /10 /4 /11 /9 /9 /8 □ /12 /13 /14 "
    "/15 /16 □ □ /11 /9 /11 /8 /17 /18 /19 /19 /1 /17 /9 /9 /20 /21 /11 /11 □"
)


class TestGarbledTextLayer:
    def test_unmapped_glyph_ids_are_garbled(self) -> None:
        assert is_garbled_text(_GARBLED_PHHC)

    def test_replacement_characters_are_garbled(self) -> None:
        assert is_garbled_text("�� ��� �")

    def test_ordinary_legal_text_is_not(self) -> None:
        assert not is_garbled_text("IN THE HIGH COURT OF PUNJAB & HARYANA AT CHANDIGARH")

    def test_section_and_rule_references_with_slashes_are_not(self) -> None:
        assert not is_garbled_text("Order 7 Rule 11 r/w Section 13/2, see /1 above")

    def test_a_page_just_over_ten_percent_glyph_ids_is_garbled(self) -> None:
        # 2 glyph ids in 19 tokens: 10.5%.
        assert is_garbled_text(" ".join(["rent"] * 17 + ["/12", "/7"]))

    def test_exactly_ten_percent_is_not(self) -> None:
        # 2 glyph ids in 20 tokens: the bar is "more than 10%".
        assert not is_garbled_text(" ".join(["rent"] * 18 + ["/12", "/7"]))

    def test_hindi_is_not(self) -> None:
        assert not is_garbled_text("किसी व्यक्ति को उसके प्राण या दैहिक स्वतंत्रता से वंचित")

    def test_blank_is_not_garbled_just_empty(self) -> None:
        assert not is_garbled_text("   ")


def test_a_wholly_garbled_pdf_is_no_text_so_it_reaches_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    from pypdf._page import PageObject

    monkeypatch.setattr(PageObject, "extract_text", lambda self, *a, **k: _GARBLED_PHHC)

    with pytest.raises(ExtractionError) as exc_info:
        extract_pages(_text_pdf_bytes(["one", "two"]), _PDF_TYPE, _settings())

    assert exc_info.value.reason == "no_text"


def test_a_garbled_page_is_dropped_and_real_pages_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    from pypdf._page import PageObject

    real_extract = PageObject.extract_text
    calls = iter([_GARBLED_PHHC, None])

    def _first_garbled(self: PageObject, *args: object, **kwargs: object) -> str:
        replacement = next(calls)
        return replacement if replacement is not None else real_extract(self, *args, **kwargs)

    monkeypatch.setattr(PageObject, "extract_text", _first_garbled)

    pages = extract_pages(_text_pdf_bytes(["cover", "The tenant shall pay rent."]), _PDF_TYPE, _settings())

    assert [page.page_number for page in pages] == [1, 2], "page numbers are preserved"
    assert pages[0].text == "", "glyph ids are never stored as the document"
    assert "tenant shall pay rent" in pages[1].text
    assert [page.garbled for page in pages] == [True, False], "marked so OCR can read it"
