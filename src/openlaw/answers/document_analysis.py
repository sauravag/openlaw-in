"""The second generation pass: what the person's own document says.

**Why there are two passes at all** (Plan 6 Task 13, ruling A). The security
review of Task 7 found a route the citation validator cannot close: text
inside an uploaded document, once rendered into the generator's prompt, can
steer `Claim.text` -- a false, legal-sounding sentence attached to a
`chunk_id` that really was retrieved this turn. It passes every check in
`openlaw.answers.validate` (which proves "this chunk was retrieved", never
"this sentence is what that chunk says"), renders above a genuine government
URL, and sets `is_answerable=True`.

**Half of that containment was lifted on 2026-12-10, deliberately.**
`_generate_from_context` now DOES take a `document_context` and is shown the
fenced document, because withholding it made the legal pass answer "you have
not shared any details of the case" directly above a correct summary of the
case that had just been attached. The project owner accepted the tradeoff
knowingly. So the WORDING of a legal claim can now be influenced by document
text, and `openlaw.answers.validate` still cannot detect that: it proves a
chunk was retrieved, never that a sentence reflects it.

What remains is the part that stops an injection manufacturing AUTHORITY,
and that is still structural. Document analysis is this module, which has no
parameter able to carry a corpus chunk. Document analysis is this module, which has no
parameter able to carry a corpus chunk and returns a
`openlaw.answers.schema.DocumentDraftAnswer` -- a type with exactly one
field, `document_claims`. `validate_answer` runs against the retrieval
context alone, so every legal claim must still cite a really-retrieved
chunk, and `openlaw.answers.validate.with_document_answer` copies this
pass's addendum onto the legal answer and copies nothing else. Document text
therefore still cannot become a `Claim`, a `Source` or a government URL, and
cannot make a turn answerable. An injection can colour prose; it cannot
forge a citation.

The fence and rule 5a of `openlaw.answers.prompts.SYSTEM_PROMPT` carry the
rest, and those are instructions a model follows rather than properties the
code enforces -- which is precisely the weakening that was accepted.

**The two prompts never share an id namespace.** This pass is shown the
document's fenced excerpts and no chunk; the legal pass is shown chunks and
no excerpt. `openlaw.answers.prompts.build_turn_messages` narrows replayed
conversation history to the ids actually shown, so the narrowing falls out
for free in both directions: this pass replays earlier document claims and
never an earlier legal claim, and the legal pass replays earlier legal
claims and never a document one.

**What it costs, and when.** One extra generation call, and only on a turn
that actually has excerpts selected -- `analyse_document` returns
immediately, without touching the adapter, for an empty `DocumentContext`,
and `openlaw.answers.generate.generate_turn` skips it entirely for the same
case. The cost was weighed and accepted against the alternative of leaving
an unclosable injection route open on every document turn.

**Nothing here can make a turn answerable, and nothing here is prose.**
There is no `summary` field on this pass's draft -- no document-flavoured
equivalent of `unverified_summary` for unchecked prose to hide in -- and
`is_answerable` is decided solely by the legal pass. A failed, refused or
malformed response yields no document claims rather than raising: the
person's legal answer must not be lost because the reading of their
attachment failed.
"""

import logging

from pydantic import BaseModel, ConfigDict

from openlaw.answers.escalation import HallucinationEvent, build_hallucination_events
from openlaw.answers.history import HistoryTurn
from openlaw.answers.models import LLMAdapter, ModelRegistry, ModelRole
from openlaw.answers.prompts import DOCUMENT_SYSTEM_PROMPT, build_document_turn_messages
from openlaw.answers.schema import DOCUMENT_ANSWER_JSON_SCHEMA, DocumentDraftAnswer
from openlaw.answers.validate import (
    EMPTY_VALIDATED_DOCUMENT_ANSWER,
    ValidatedDocumentAnswer,
    rejected_document_claims,
    validate_document_answer,
)
from openlaw.documents.context import DocumentContext
from openlaw.retrieval.context import RetrievalContext

logger = logging.getLogger(__name__)

#: Bounds this pass's own output. Lower than
#: `openlaw.answers.generate.MAX_ANSWER_TOKENS` because a document addendum
#: is a handful of short statements about one person's paperwork, never a
#: full legal answer -- and because this pass runs in addition to, not
#: instead of, the legal one.
#:
#: Raised from 1024 to 4096 on 2026-12-10. Every claim must repeat its excerpt id
#: verbatim to survive validation, and a real id is 45 characters
#: (`doc:<uuid>:p1:0`), so ten claims spend ~450 characters on ids alone. A
#: three-page legal notice produced exactly that and the JSON was cut
#: mid-string at 3,281 characters; `DocumentDraftAnswer.from_json` then
#: rejected it as malformed and this pass returned nothing. The person saw a
#: generic refusal with no sign their document had been read at all.
MAX_DOCUMENT_ANSWER_TOKENS = 4096

#: The corpus context every hallucination event from this pass is logged
#: against: empty, because this pass is shown no chunk. Recording the legal
#: pass's retrieval set here instead would file a document refusal under
#: evidence the document pass never saw.
_NO_CORPUS = RetrievalContext(query="")


class DocumentAnalysis(BaseModel):
    """Everything the document pass produces for one turn.

    Deliberately carries no `crisis`, `footer` or `classifier_failures`:
    those belong to the turn, not to this pass, and this pass must not be
    able to influence any of them. `events` follows the same "build now,
    persist later" split as `openlaw.answers.generate.AnswerResult.events` --
    the caller merges them into the turn's events and one
    `persist_answer_events` call writes both passes' refusals.
    """

    model_config = ConfigDict(frozen=True)

    answer: ValidatedDocumentAnswer = EMPTY_VALIDATED_DOCUMENT_ANSWER
    events: tuple[HallucinationEvent, ...] = ()


_EMPTY_ANALYSIS = DocumentAnalysis()


def _salvage_claims(payload: str) -> str | None:
    """Return a valid draft JSON rebuilt from a truncated `payload`, or None.

    The model is given no cap on how much it may write, by design: capping
    statements to make a response fit is a crude instrument that costs the
    person analysis they needed. The cost of that freedom is that a reply can
    be cut off at the token ceiling mid-object, and `json.loads` then rejects
    the whole thing -- which is how a complete, accurate ten-claim reading of
    a legal notice became an empty answer on 2026-12-10.

    A cut-off reply is not worthless: every claim *before* the cut is intact.
    This scans the `document_claims` array and keeps the objects that closed,
    discarding only the partial one at the end. Claim order is the model's own
    order of importance, so what survives is the part it thought mattered
    most.

    Returns None when nothing whole can be recovered, leaving the caller's
    existing empty-analysis path to handle it.
    """
    start = payload.find("[")
    if start == -1:
        return None

    objects: list[str] = []
    depth = 0
    in_string = False
    escaped = False
    object_start = -1
    for index in range(start, len(payload)):
        char = payload[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            if depth == 0:
                object_start = index
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0 and object_start != -1:
                objects.append(payload[object_start : index + 1])
                object_start = -1

    if not objects:
        return None
    return '{"document_claims": [' + ", ".join(objects) + "]}"


def analyse_document(
    question: str,
    document_context: DocumentContext,
    adapter: LLMAdapter,
    registry: ModelRegistry,
    history: tuple[HistoryTurn, ...] = (),
) -> DocumentAnalysis:
    """Report what the person's uploaded document says about `question`.

    Has no `RetrievalContext` parameter and no `carried_chunk_ids`
    parameter, by design: this pass cannot be shown the law, so it can never
    be asked to restate it, and the `DocumentDraftAnswer` it parses has no
    field in which a legal claim could travel out of here even if the model
    produced one.

    Spends no model call at all for an empty `document_context` -- a turn
    with no document attached, or one where `select_excerpts` matched
    nothing, costs exactly what it cost before this pass existed.

    Never raises. A refusal, an empty completion or malformed JSON all
    return an empty analysis: the legal answer for this turn has already
    been produced by a pass this one cannot affect, and losing the document
    addendum is strictly better than losing the answer.
    """
    if not document_context.excerpts:
        return _EMPTY_ANALYSIS

    # Each exit below loses the document addendum while keeping the legal
    # answer, which is the right trade -- but all four were silent, and on
    # 2026-12-10 that cost hours: a truncated response was indistinguishable
    # from "the document had nothing to say". The excerpt count and reason are
    # enough to tell those apart; no document text is ever logged.
    completion = adapter.complete(
        model=registry.for_role(ModelRole.GENERATOR),
        system=DOCUMENT_SYSTEM_PROMPT,
        messages=build_document_turn_messages(question, document_context, history),
        output_schema=DOCUMENT_ANSWER_JSON_SCHEMA,
        max_tokens=MAX_DOCUMENT_ANSWER_TOKENS,
    )
    if completion.stop_reason == "refusal" or not completion.text.strip():
        logger.warning(
            "document analysis produced nothing; answering from the law alone. "
            "reason=%s excerpts=%d stop_reason=%s",
            "refusal" if completion.stop_reason == "refusal" else "empty_completion",
            len(document_context.excerpts),
            completion.stop_reason,
        )
        return _EMPTY_ANALYSIS

    try:
        draft = DocumentDraftAnswer.from_json(completion.text)
    except ValueError as error:
        salvaged = _salvage_claims(completion.text)
        draft = None
        if salvaged is not None:
            try:
                draft = DocumentDraftAnswer.from_json(salvaged)
            except ValueError:
                draft = None
        if draft is None:
            # The exception TYPE only, never its message. `_from_json` wraps
            # pydantic's ValidationError, whose str() quotes the offending
            # input -- and that input is model output derived from the
            # person's own document, so logging it would write fragments of
            # somebody's FIR or medical record into the application log. The
            # character count and the budget already identify a truncation,
            # which is the diagnostic that matters.
            logger.warning(
                "document analysis produced nothing; answering from the law "
                "alone. reason=malformed_json excerpts=%d chars=%d "
                "max_tokens=%d error_type=%s",
                len(document_context.excerpts),
                len(completion.text),
                MAX_DOCUMENT_ANSWER_TOKENS,
                type(error).__name__,
            )
            return _EMPTY_ANALYSIS
        logger.warning(
            "document analysis was cut off; kept the complete claims. "
            "reason=salvaged_truncated_json excerpts=%d chars=%d "
            "max_tokens=%d kept=%d",
            len(document_context.excerpts),
            len(completion.text),
            MAX_DOCUMENT_ANSWER_TOKENS,
            len(draft.document_claims),
        )

    return DocumentAnalysis(
        answer=validate_document_answer(draft, document_context),
        events=build_hallucination_events(
            question, rejected_document_claims(draft, document_context), _NO_CORPUS
        ),
    )
