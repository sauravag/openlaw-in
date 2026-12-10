"""A truncated document analysis must be visible, and must be made unlikely.

On 2026-12-10 a three-page legal notice produced no document answer at all.
The model returned ten good claims, cited every excerpt id correctly and had
none rejected -- but its JSON was cut mid-string at the token ceiling, so
`DocumentDraftAnswer.from_json` raised and `analyse_document` returned an
empty analysis. Nothing logged it, so from the outside the document looked
like it had nothing to say.

Raising the ceiling is not the fix and was measured not to be: at 1024 tokens
the reply was cut at 3,281 characters, at 4096 it was cut at 11,575. The model
writes until it is stopped, so the output has to be bounded at the source.
`DOCUMENT_ANSWER_JSON_SCHEMA` cannot carry `maxItems` -- it is sent in OpenAI
strict mode, which rejects it -- so the bound lives in the prompt.
"""

from __future__ import annotations

import logging

from openlaw.answers.document_analysis import analyse_document
from openlaw.answers.models import Completion, ModelRegistry, ModelRole
from openlaw.answers.prompts import DOCUMENT_SYSTEM_PROMPT
from openlaw.documents.context import DocumentContext, DocumentExcerpt


class _Adapter:
    """Returns whatever completion it is given, recording the token budget."""

    def __init__(self, completion: Completion) -> None:
        self._completion = completion
        self.max_tokens: int | None = None

    def complete(self, **kwargs: object) -> Completion:
        self.max_tokens = int(kwargs["max_tokens"])  # type: ignore[arg-type]
        return self._completion


def _context() -> DocumentContext:
    """One selected excerpt, built directly.

    Deliberately not via `select_excerpts`: its BM25 ranking scores every
    term at zero IDF when the document has a single excerpt, so a one-excerpt
    fixture selects nothing and `analyse_document` returns before it can log.
    This test is about the logging, not about ranking.
    """
    return DocumentContext(
        excerpts=(
            DocumentExcerpt(
                excerpt_id="doc:0f6b49b3-92ea-4baf-8711-da0cc5dcb1cf:p1:0",
                document_id="0f6b49b3-92ea-4baf-8711-da0cc5dcb1cf",
                filename="legal-notice.docx",
                page_number=1,
                text="The tenant shall pay the arrears of rent within fifteen days.",
            ),
        )
    )


def _registry() -> ModelRegistry:
    return ModelRegistry(models={role: "openrouter:m" for role in ModelRole})


def test_the_prompt_demands_a_useful_analysis() -> None:
    # The document pass exists to explain the document, not to hedge about it.
    assert "Be genuinely useful about the document" in DOCUMENT_SYSTEM_PROMPT
    assert "what they should check, gather or question" in DOCUMENT_SYSTEM_PROMPT


def test_a_truncated_reply_is_logged_rather_than_swallowed(caplog) -> None:
    truncated = Completion(
        text='{"document_claims": [{"text": "The notice demands arrears of re',
        stop_reason="max_tokens",
        raw={},
    )
    adapter = _Adapter(truncated)

    with caplog.at_level(logging.WARNING):
        analysis = analyse_document("q", _context(), adapter, _registry())

    assert analysis.answer.document_claims == ()
    message = " ".join(record.getMessage() for record in caplog.records)
    assert "malformed_json" in message
    assert "excerpts=1" in message
    # The budget is named so the next reader does not have to guess it.
    assert f"max_tokens={adapter.max_tokens}" in message


def test_an_empty_reply_is_logged_with_its_reason(caplog) -> None:
    adapter = _Adapter(Completion(text="   ", stop_reason="end_turn", raw={}))

    with caplog.at_level(logging.WARNING):
        analyse_document("q", _context(), adapter, _registry())

    message = " ".join(record.getMessage() for record in caplog.records)
    assert "empty_completion" in message


def test_no_warning_when_there_was_no_document_to_read(caplog) -> None:
    # An empty context spends no model call, so there is nothing to report.
    from openlaw.documents.context import EMPTY_DOCUMENT_CONTEXT

    adapter = _Adapter(Completion(text="", stop_reason="end_turn", raw={}))
    with caplog.at_level(logging.WARNING):
        analyse_document("q", EMPTY_DOCUMENT_CONTEXT, adapter, _registry())

    assert caplog.records == []


def test_a_cut_off_reply_keeps_the_claims_that_completed(caplog) -> None:
    """Truncation must cost the last claim, not the whole reading.

    The prompt deliberately sets no limit on how much the model may write --
    capping statements to make a reply fit costs the person analysis they
    needed. So a reply CAN hit the ceiling, and when it does the claims
    before the cut are intact and worth keeping.
    """
    cut_off = (
        '{"document_claims": ['
        '{"text": "The notice demands fifteen days.", "excerpt_ids": '
        '["doc:0f6b49b3-92ea-4baf-8711-da0cc5dcb1cf:p1:0"]}, '
        '{"text": "It claims eleven months of arrears.", "excerpt_ids": '
        '["doc:0f6b49b3-92ea-4baf-8711-da0cc5dcb1cf:p1:0"]}, '
        '{"text": "The third statement was cut off mid-sent'
    )
    adapter = _Adapter(Completion(text=cut_off, stop_reason="max_tokens", raw={}))

    with caplog.at_level(logging.WARNING):
        analysis = analyse_document("q", _context(), adapter, _registry())

    assert len(analysis.answer.document_claims) == 2
    kept = [claim.text for claim in analysis.answer.document_claims]
    assert kept == [
        "The notice demands fifteen days.",
        "It claims eleven months of arrears.",
    ]
    message = " ".join(record.getMessage() for record in caplog.records)
    assert "salvaged_truncated_json" in message
    assert "kept=2" in message


def test_the_prompt_sets_no_cap_on_how_much_may_be_written() -> None:
    # Removed 2026-12-10: an arbitrary statement count is a crude instrument,
    # and salvage makes truncation survivable without one.
    assert "at most TWELVE statements" not in DOCUMENT_SYSTEM_PROMPT
    assert "at most EIGHT statements" not in DOCUMENT_SYSTEM_PROMPT
