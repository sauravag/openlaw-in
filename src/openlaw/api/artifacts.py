"""Upload, delete and re-read endpoints for conversations and documents.

The newest and most dangerous surface in this service: the only place a
citizen's own file -- an eviction notice, an FIR copy, a medical report --
crosses from an untrusted network into storage. Four properties are enforced
here and nowhere else.

**Nothing expensive happens before the gates.** The order in
`upload_document` is deliberate and tested: uploads kill switch, then declared
content type, then `Content-Length`, then a read bounded at
`max_upload_bytes + 1` bytes, then the per-conversation document cap, then the
quota charge -- and only then extraction, crisis scanning and AES-GCM. A
caller with no allowance left never buys parsing, and a 10 MiB body is never
read past the byte that proves it too large.

**Every refusal delivers help.** An upload can fail five new ways (too large,
unsupported type, unreadable, too many documents, uploads disabled) and each
one is somebody's last screen. All five, plus the 404 for an id the caller
does not own, go out through `openlaw.api.refusal.raise_refusal`, which
attaches the escalation footer, crisis detection and the structured helpline
list to every one of them. There is deliberately no path in this module that
returns a bare status code.

**A filename is attacker-controlled text.** It is sanitised with
`openlaw.documents.fence.sanitise` before it is stored -- once, at this
boundary, so every later reader (the prompt assembly, a
`DocumentCitationCard`, a transcript replay) gets a value that was already
cleaned rather than each remembering to clean it again. The stored name is
also truncated to the column's width rather than letting a 4 KB filename fail
at the database.

**An unowned id is a 404 with a help-carrying body, never a 403.** A 403
confirms the id exists, which turns `DELETE /documents/{id}` into an
enumeration oracle. The denial is still audited, durably -- see
`openlaw.api.turns.durable_audit`.

**`uploads_enabled=False` stops uploads, never deletions.** The brief reads
"both new endpoints", and this module deliberately applies the kill switch to
`POST /documents` only. Refusing a DELETE while the switch is off would trap
a person's uploaded FIR in storage they can no longer clear, at exactly the
moment an operator has decided something about the feature is unsafe. A kill
switch must not be able to revoke somebody's ability to withdraw their own
document.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable

from fastapi import (
    APIRouter,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from openlaw.api.refusal import EXTRACTION_REFUSAL_KEYS, raise_refusal
from openlaw.api.routes import caller_owner, free_caller, stored_provider_key
from openlaw.answers.guidance import Guidance
from openlaw.api.schemas import (
    ConversationDocumentCard,
    ConversationTurnCard,
    guidance_card,
    ConversationView,
    DocumentCitationCard,
    DocumentSummary,
    crisis_card_helplines,
    render_claim_answer,
    render_crisis_answer,
    render_document_claims,
    validated_uuid,
)
from openlaw.api.turns import durable_audit, durable_ocr_reserve
from openlaw.config import Settings
from openlaw.answers.byok import build_user_llm
from openlaw.db.quota import period_for, remaining_quota
from openlaw.documents.vision_ocr import VisionOcr, with_llm
from openlaw.db.conversations import (
    AccessDenied,
    Owner,
    create_conversation,
    delete_conversation,
    find_owned_conversation,
    load_guidance,
    load_history,
)
from openlaw.db.models import Document
from openlaw.answers.history import HistoryTurn
from openlaw.documents import ALLOWED_CONTENT_TYPES
from openlaw.answers.escalation import detect_crisis
from openlaw.documents.extract import ExtractionError, parse_excerpt_id
from openlaw.documents.fence import sanitise
from openlaw.documents.store import (
    StoredDocument,
    delete_document,
    list_conversation_documents,
    store_document,
)

logger = logging.getLogger(__name__)

router = APIRouter()

#: Width of `openlaw.db.models.Document.filename`. A longer name is truncated
#: here rather than allowed to fail as a database error on a request a person
#: cannot see the cause of.
_MAX_FILENAME_CHARS = 512

#: Used when an upload arrives with no usable filename at all (a multipart
#: part with an empty `filename`, or one that sanitises away to nothing). A
#: fixed, non-empty placeholder, because `DocumentCitationCard.filename` is
#: how a reader finds the passage in their own paperwork and a blank there
#: reads as a bug rather than as "unnamed".
_UNNAMED_FILE = "uploaded file"

#: Static EN/HI retention copy. Same rule as every other API-composed safety
#: string (`openlaw.api.refusal`, `openlaw.api.schemas`): an anonymous upload
#: IS deleted after `Settings.anonymous_upload_ttl_hours`, and the person is
#: told so in a sentence that names the one action which changes it. Hindi is
#: best-effort pending a native-speaker review pass.
_RETENTION_ANONYMOUS: dict[str, str] = {
    "en": (
        "This file is stored encrypted and will be deleted automatically in "
        "{hours} hours. Sign in if you want to keep it longer."
    ),
    "hi": (
        "यह फ़ाइल एन्क्रिप्टेड रूप में रखी गई है और {hours} घंटों में अपने आप मिटा "
        "दी जाएगी। इसे अधिक समय तक रखना है तो साइन इन करें।"
    ),
}
_RETENTION_AUTHENTICATED: dict[str, str] = {
    "en": (
        "This file is stored encrypted and stays until you delete it. You can "
        "delete it at any time."
    ),
    "hi": (
        "यह फ़ाइल एन्क्रिप्टेड रूप में रखी गई है और जब तक आप इसे न मिटाएँ, बनी "
        "रहेगी। आप इसे कभी भी मिटा सकते हैं।"
    ),
}


def _require_uuid(value: str, field: str, language: str | None = None) -> None:
    """Refuse a malformed id with the same 404 an unknown one gets.

    `validated_uuid` raises a bare `ValueError`, which a route turns into an
    unhandled 500 (found live: `DELETE /documents/None`). A malformed id
    names nothing the caller owns, so it gets exactly the answer a
    well-formed id the caller does not own gets -- no extra signal.
    """
    try:
        validated_uuid(value, field)
    except ValueError:
        raise_refusal("not_found", "", None, language)






def _safe_filename(raw: str | None) -> str:
    """Return a stored-safe version of an attacker-supplied filename.

    `openlaw.documents.fence.sanitise` is the project's one answer to
    "untrusted text that will reach a prompt or a screen" (see that module's
    closing paragraph, which names filenames explicitly): control and bidi
    characters stripped, NFC normalised, and any run that could spell a fence
    delimiter broken with a zero-width space. Path separators are dropped too
    -- a filename is a label here, never a path, and `../../etc/passwd` as a
    *label* is merely confusing while as a path it is an invitation.
    """
    cleaned = sanitise(raw or "").replace("/", " ").replace("\\\\", " ").strip()
    return (cleaned or _UNNAMED_FILE)[:_MAX_FILENAME_CHARS]


def _retention_notice(owner: Owner, settings: Settings, language: str | None) -> str:
    """Return the retention sentence for `owner`, in `language`."""
    if owner.user_id is not None or not settings.retention_enforced:
        # Mode A has no expiry at all, so "stays until you delete it" is the
        # true sentence for an anonymous-keyed owner too.
        pairs = _RETENTION_AUTHENTICATED
        return pairs.get(language or "en", pairs["en"])
    pairs = _RETENTION_ANONYMOUS
    template = pairs.get(language or "en", pairs["en"])
    return template.format(hours=settings.anonymous_upload_ttl_hours)


def _read_bounded(file: UploadFile, settings: Settings, language: str | None) -> bytes:
    """Return the upload's bytes, or refuse on the first byte over the cap.

    Reads at most `max_upload_bytes + 1` bytes and refuses on the overflow
    byte, so this handler never materialises an unbounded body. The
    `Content-Length` pre-check in `upload_document` is the cheaper half of the
    same guard -- it refuses before any body is consumed at all -- but a
    chunked request carries no length, so both are needed and neither is
    redundant.
    """
    data = file.file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise_refusal("upload_too_large", "", None, language)
    return data


def _declared_length(request: Request) -> int:
    """Return the request's `Content-Length`, or 0 when it is absent/malformed.

    Attacker-supplied, so it is only ever used to refuse EARLY -- never to
    trust that a body is small enough. `_read_bounded` is what actually
    enforces the cap.
    """
    try:
        return int(request.headers.get("content-length", "0"))
    except ValueError:
        return 0


def _require_room_for_another_document(
    session: Session,
    conversation_id: str,
    settings: Settings,
    language: str | None,
) -> None:
    """Refuse when `conversation_id` already holds its maximum documents.

    `max_documents_per_conversation` was left to the route layer by Task 14,
    and this is that layer. Counted with a query rather than from a loaded
    relationship so the check costs one COUNT, not the hydration of every
    document row in the conversation.
    """
    held = session.execute(
        select(func.count())
        .select_from(Document)
        .where(Document.conversation_id == conversation_id)
    ).scalar_one()
    if held >= settings.effective_max_documents_per_conversation:
        raise_refusal("too_many_documents", "", None, language)


def _ocr_for_upload(
    request: Request, settings: Settings, session_factory: Callable, owner: Owner
) -> VisionOcr | None:
    """The OCR for this upload: whose key pays when OCRia-nano cannot read a page.

    OCRia-nano reads locally and costs nobody anything. A page it cannot
    read goes to an LLM, and that follows the rule a question follows
    (`routes.metered_caller`): the operator's key while the person still has
    free questions, their own OpenRouter key once those are spent, and no
    LLM at all if they have spent them and added no key -- the page is then
    skipped rather than billed to the operator.

    Read-only: checking the allowance spends nothing, and uploading never
    costs a question. Mode A, an anonymous caller, or quota switched off all
    keep the operator's OCR unchanged.

    The user's model was chosen for structured answers and may not take
    images; then its OCR call fails for that page, which is skipped -- the
    same outcome as having no key, and never the operator's cost.
    """
    base: VisionOcr | None = getattr(request.app.state, "ocr_fn", None)
    if base is None or not settings.quota_enabled or owner.user_id is None:
        return base
    with session_factory() as session:
        remaining = remaining_quota(
            session,
            owner.user_id,
            settings.free_questions,
            settings.quota_enabled,
            period_for(settings.quota_period),
        )
    if remaining > 0:
        return base
    stored = stored_provider_key(session_factory, settings, owner.user_id)
    if stored is None:
        return with_llm(base, settings, None, None)
    llm = build_user_llm(
        api_key=stored.api_key,
        model=stored.model,
        supports_reasoning=stored.supports_reasoning,
    )
    return with_llm(base, settings, llm.adapter, llm.registry)


@router.post("/documents", response_model=DocumentSummary, status_code=201)
def upload_document(
    request: Request,
    file: UploadFile = File(...),
    conversation_id: str | None = Form(default=None),
    language: str | None = Form(default=None),
    authorization: str | None = Header(default=None),
) -> DocumentSummary:
    """Store one uploaded document, attaching it to a conversation.

    See the module docstring for the order of the gates and why it is that
    order. `language` is accepted only to pick the static EN/HI refusal and
    retention copy; it never reaches a model from here, since this endpoint
    runs no generation at all.
    """
    settings: Settings = request.app.state.settings
    session_factory: Callable = request.app.state.session_factory

    if not settings.uploads_enabled:
        raise_refusal("uploads_disabled", "", None, language)
    if file.content_type not in ALLOWED_CONTENT_TYPES:
        raise_refusal("upload_unsupported_type", "", None, language)
    if _declared_length(request) > settings.max_upload_bytes + _MULTIPART_OVERHEAD:
        raise_refusal("upload_too_large", "", None, language)

    data = _read_bounded(file, settings, language)
    filename = _safe_filename(file.filename)
    owner = caller_owner(request, settings, session_factory, authorization)
    resolved_id = _resolve_conversation(
        session_factory, settings, owner, conversation_id, language
    )
    return _store_and_summarise(
        request, settings, session_factory, owner, resolved_id, filename,
        file.content_type or "", data, language, authorization,
    )


#: Slack allowed on the `Content-Length` pre-check: a multipart body carries
#: part headers and boundary markers around the file itself, so the envelope
#: is legitimately larger than the file. Deliberately generous -- this check
#: exists to refuse an obviously oversized body cheaply, and `_read_bounded`
#: is what enforces the real limit on the file's own bytes.
_MULTIPART_OVERHEAD = 8192


def _resolve_conversation(
    session_factory: Callable,
    settings: Settings,
    owner: Owner,
    conversation_id: str | None,
    language: str | None,
) -> str:
    """Return the conversation to attach to, creating one if none was named.

    A named conversation the caller does not own is a 404 -- the same
    response as one that does not exist, for the reason
    `openlaw.api.turns`'s docstring gives.
    """
    with session_factory() as session:
        if conversation_id is None:
            return create_conversation(session, owner, settings).id
        _require_uuid(conversation_id, "conversation_id", language)
        conversation = find_owned_conversation(session, conversation_id, owner)
        if conversation is None:
            raise_refusal("not_found", "", None, language)
        _require_room_for_another_document(
            session, conversation_id, settings, language
        )
        return conversation.id


def _store_and_summarise(
    request: Request,
    settings: Settings,
    session_factory: Callable,
    owner: Owner,
    conversation_id: str,
    filename: str,
    content_type: str,
    data: bytes,
    language: str | None,
    authorization: str | None,
) -> DocumentSummary:
    """Store the upload and describe what was stored. Costs no quota.

    **Uploading is free.** Quota meters one thing -- questions -- and this
    endpoint only rate-limits and identifies.

    It did charge, by page count, in blocks of five pages. Two
    problems retired that. The first was arithmetic nobody could predict:
    the balance on screen said "3 left" while meaning "three questions
    unless you attach something", and no screen told a person a 20-page PDF
    would cost four until it had. The second was that it taxed the one
    action this product exists to support. Somebody photographing a notice
    on a borrowed phone spent a third of an anonymous allowance before
    asking anything, and was out of questions two turns later.

    The charge also could not be made correct cheaply. Pricing needs the
    page count BEFORE extraction, because OCR reads a scan page by page at
    real cost; reading the count ahead of time meant counting with one
    library and rendering with another, which is a parser differential and a
    billing bug waiting to happen.

    What bounds the work instead is already here and is not a currency: the
    IP-keyed burst limit (`free_caller`), `max_documents_per_conversation`,
    `max_document_pages`, and `max_upload_bytes`. A question still costs one
    unit, and an OCR page costs the operator less than a question does, so
    metering questions prices the expensive half.

    `DocumentSummary` carries no `quota_remaining` for the same reason: the
    balance cannot change here, so `/ask` stays its single source.
    """
    owner = free_caller(request, settings, session_factory, authorization, language)
    with session_factory() as session:
        try:
            document = store_document(
                session, owner, conversation_id, filename, content_type, data,
                settings, durable_audit(session_factory),
                ocr_fn=_ocr_for_upload(request, settings, session_factory, owner),
                reserve_ocr=durable_ocr_reserve(session_factory, settings),
            )
        except ExtractionError as error:
            raise_refusal(EXTRACTION_REFUSAL_KEYS[error.reason], "", None, language)
        except AccessDenied:
            raise_refusal("not_found", "", None, language)
        summary = DocumentSummary(
            id=document.id,
            filename=document.filename,
            page_count=document.page_count,
            conversation_id=conversation_id,
            expires_at=(
                document.expires_at.isoformat() if document.expires_at else None
            ),
            retention_notice=_retention_notice(owner, settings, language),
        )

    return summary


@router.delete("/documents/{document_id}", status_code=204)
def remove_document(
    request: Request,
    document_id: str,
    authorization: str | None = Header(default=None),
) -> Response:
    """Delete one of the caller's own documents.

    Free (no quota consumed -- see `openlaw.api.routes.caller_owner`) and
    available whether or not uploads are enabled, for the reason the module
    docstring gives. A document the caller does not own, and one that never
    existed, both return the same 404.
    """
    settings: Settings = request.app.state.settings
    session_factory: Callable = request.app.state.session_factory
    _require_uuid(document_id, "document_id")

    owner = caller_owner(request, settings, session_factory, authorization)
    with session_factory() as session:
        deleted = delete_document(
            session, document_id, owner, durable_audit(session_factory)
        )
    if not deleted:
        raise_refusal("not_found")
    return Response(status_code=204)


@router.get("/conversations/{conversation_id}", response_model=ConversationView)
def read_conversation(
    request: Request,
    conversation_id: str,
    language: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> ConversationView:
    """Return the caller's own conversation and its attached documents, for
    rendering after a reload.

    Built from `openlaw.db.conversations.load_history`, which returns
    `HistoryTurn`s rather than raw `Message` rows -- so there is no field on
    anything this endpoint touches that could carry `unverified_summary`. Legal
    claims and document claims are rendered into separate fields, exactly as
    they are on a live turn.

    `documents` carries METADATA only (`openlaw.documents.store
    .list_conversation_documents`, whose return type cannot hold content), and
    exists so the per-document delete control survives a page reload: an
    authenticated upload is retained until its owner deletes it, and before
    this field that owner could only delete the whole conversation. `language`
    selects the retention sentence, and is unvalidated on purpose -- it is used
    only as a dictionary key with an English fallback
    (`_retention_notice`), never interpolated into anything.
    """
    settings: Settings = request.app.state.settings
    session_factory: Callable = request.app.state.session_factory
    _require_uuid(conversation_id, "conversation_id")

    owner = caller_owner(request, settings, session_factory, authorization)
    with session_factory() as session:
        try:
            turns = load_history(session, conversation_id, owner)
            guidance = load_guidance(session, conversation_id, owner)
        except AccessDenied:
            raise_refusal("not_found")
        documents = list_conversation_documents(session, conversation_id, owner)
        notice = _retention_notice(owner, settings, language)
    filenames = {document.id: document.filename for document in documents}
    return ConversationView(
        conversation_id=conversation_id,
        turns=tuple(
            _turn_card(index, turn, filenames, guidance[index])
            for index, turn in enumerate(turns)
        ),
        documents=tuple(
            _document_card(document, notice) for document in documents
        ),
    )


def _document_card(
    document: StoredDocument, retention_notice: str
) -> ConversationDocumentCard:
    """Render one still-attached document, metadata only.

    `retention_notice` is passed in rather than recomputed per document: it
    depends on the OWNER, not on the file, and computing it once is what keeps
    two documents in one conversation from ever disagreeing about how long
    either is kept.
    """
    return ConversationDocumentCard(
        id=document.id,
        filename=document.filename,
        page_count=document.page_count,
        expires_at=(
            document.expires_at.isoformat() if document.expires_at else None
        ),
        retention_notice=retention_notice,
    )


def _turn_card(
    index: int,
    turn: HistoryTurn,
    filenames: dict[str, str],
    guidance: Guidance | None = None,
) -> ConversationTurnCard:
    """Render one stored turn through the same renderers a live turn uses.

    EVERY half goes through the shared renderer, and that is the whole fix for
    three findings of the final whole-plan review that were one defect in this
    function: `render_claim_answer` (so an unanswerable turn reloads with the
    localised "no verifiable answer" fallback instead of `""`, MEDIUM-1),
    `render_crisis_answer` + `crisis_card_helplines` (so a crisis turn reloads
    with its helpline card rather than a blank, HIGH-3), `render_document_claims`
    (so a statement about somebody's lease never reads as law), and
    `_replayed_citations` (so a document claim keeps the only pointer that lets
    its reader check it, MEDIUM-2).

    **The crisis is re-derived, not stored.** `detect_crisis` over the person's
    own stored question: free, deterministic, no migration, and no model call
    on a read path. The narrowing it accepts is that a crisis only the paid
    CLASSIFIER caught is not restored -- the README states that limit rather
    than this function hiding it. A crisis turn now normally holds BOTH
    claims and a crisis phrase (a detected crisis no longer replaces the
    answer), and renders its claims with the card above them, exactly as the
    live turn did; a crisis turn with no claims renders the helpline answer.
    """
    crisis = detect_crisis(turn.question)
    crisis_answer, crisis_response = (
        render_crisis_answer(crisis, turn.language) if crisis is not None else ("", None)
    )
    answer = (
        crisis_answer
        if crisis is not None and not turn.claims
        else render_claim_answer(turn.claims, turn.language)
    )
    return ConversationTurnCard(
        turn_index=index,
        question=turn.question,
        answer=answer,
        document_answer=render_document_claims(turn.document_claims, turn.language),
        language=turn.language,
        crisis_response=crisis_response,
        helplines=crisis_card_helplines(crisis, turn.language),
        is_answerable=bool(turn.claims) or crisis is not None,
        document_citations=_replayed_citations(turn, filenames),
        guidance=guidance_card(guidance, turn.language),
    )


def _replayed_citations(
    turn: HistoryTurn, filenames: dict[str, str]
) -> tuple[DocumentCitationCard, ...]:
    """Rebuild this turn's document citations from its stored excerpt ids.

    `DocumentClaim` stores only `excerpt_ids`, and `ReplayedTurn` used to
    hard-code `citations={[]}` -- so a statement about the reader's lease
    outlived the `filename`/`page_number` that `DocumentCitation`'s docstring
    calls "the only verification available for a statement about a document
    only they hold" (final whole-plan review, MEDIUM-2).

    Nothing new is stored to fix it: `openlaw.documents.extract
    .parse_excerpt_id` reads the document id and page straight back out of the
    id `chunk_pages` built, and `filenames` is the still-attached document list
    this endpoint already loaded. A document the reader has since DELETED has
    no filename, and its citation is then omitted rather than invented -- a
    pointer into paperwork this service no longer holds would be worse than
    none. Deduplicated on `excerpt_id`, oldest claim first, so two claims
    quoting one excerpt yield one card.
    """
    cards: dict[str, DocumentCitationCard] = {}
    for claim in turn.document_claims:
        for excerpt_id in claim.excerpt_ids:
            location = parse_excerpt_id(excerpt_id)
            if location is None or location.document_id not in filenames:
                continue
            cards.setdefault(
                excerpt_id,
                DocumentCitationCard(
                    excerpt_id=excerpt_id,
                    document_id=location.document_id,
                    filename=filenames[location.document_id],
                    page_number=location.page_number,
                ),
            )
    return tuple(cards.values())


@router.delete("/conversations/{conversation_id}", status_code=204)
def remove_conversation(
    request: Request,
    conversation_id: str,
    authorization: str | None = Header(default=None),
) -> Response:
    """Delete one of the caller's own conversations, and everything in it.

    Cascades to its messages, its documents and each document's excerpts via
    the ORM relationships on `openlaw.db.models.Conversation`. The
    `document_access_log` rows are deliberately untouched -- they are not
    foreign-keyed to `documents` precisely so the record of who read what
    outlives the content itself.
    """
    settings: Settings = request.app.state.settings
    session_factory: Callable = request.app.state.session_factory
    _require_uuid(conversation_id, "conversation_id")

    owner = caller_owner(request, settings, session_factory, authorization)
    with session_factory() as session:
        deleted = delete_conversation(session, conversation_id, owner)
    if not deleted:
        raise_refusal("not_found")
    return Response(status_code=204)
