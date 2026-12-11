"""Task 1: every constant in `openlaw.documents` is a named value with an
exact, pinned default -- not a magic number re-derived somewhere else."""

from openlaw.documents import (
    ALLOWED_CONTENT_TYPES,
    DOCUMENT_EXCERPT_PREFIX,
    MAX_CARRIED_CHUNKS,
    MAX_DOCUMENT_CONTEXT_CHARS,
    MAX_DOCUMENT_EXCERPTS,
    MAX_EXCERPT_CHARS,
    MAX_HISTORY_TURNS,
)


def test_allowed_content_types_matches_the_pinned_set() -> None:
    assert ALLOWED_CONTENT_TYPES == frozenset(
        {
            "application/pdf",
            "text/plain",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "image/jpeg",
            "image/png",
        }
    )


def test_allowed_content_types_includes_photographs() -> None:
    """Images were refused while there was no OCR; they are now read.

    The original rule was right for its time: an image-only upload would
    have been accepted and read as empty, which is worse than a refusal.
    Now `openlaw.documents.vision_ocr` reads it, and refusing would turn
    away how most Indian legal paperwork actually reaches anybody -- a
    notice held up to a phone camera.
    """
    assert "image/jpeg" in ALLOWED_CONTENT_TYPES
    assert "image/png" in ALLOWED_CONTENT_TYPES


def test_no_image_type_we_cannot_normalise_is_accepted() -> None:
    # `normalise_photo` is written against what Pillow can open and
    # re-encode; accepting a type it has never been tested on would mean
    # finding out in production.
    for speculative in ("image/heic", "image/tiff", "image/gif", "image/svg+xml"):
        assert speculative not in ALLOWED_CONTENT_TYPES


def test_document_excerpt_prefix_is_pinned() -> None:
    assert DOCUMENT_EXCERPT_PREFIX == "doc:"


def test_max_excerpt_chars_is_pinned() -> None:
    assert MAX_EXCERPT_CHARS == 1_200


def test_max_document_excerpts_is_pinned() -> None:
    assert MAX_DOCUMENT_EXCERPTS == 6


def test_max_document_context_chars_is_pinned() -> None:
    assert MAX_DOCUMENT_CONTEXT_CHARS == 12_000


def test_max_history_turns_is_pinned() -> None:
    assert MAX_HISTORY_TURNS == 6


def test_max_carried_chunks_is_pinned() -> None:
    assert MAX_CARRIED_CHUNKS == 8


def test_there_is_no_per_page_quota_cost_any_more() -> None:
    """Uploading is free, so no constant prices a page.

    `PAGES_PER_QUOTA_UNIT` was 5. It is gone rather than set to something
    harmless, because a constant that prices pages invites a caller to
    charge by them again, and the reason not to is a product decision:
    quota meters questions, one thing a person can count.
    """
    import openlaw.documents as documents

    assert not hasattr(documents, "PAGES_PER_QUOTA_UNIT")
