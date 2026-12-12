"""Document artifact persistence, scoped to the owning identity (Plan 6 Task 14).

Extends the ownership model `openlaw.db.conversations` establishes to the
one kind of row more sensitive than conversation text: an uploaded eviction
notice, FIR, or medical record. `Owner`, `AccessDenied`, `owner_clause`, and
`owner_columns` are imported and reused from that module rather than
re-derived here -- the ownership rule (never the caller's responsibility to
filter correctly) must not have two implementations that can drift apart.

**Encrypted at rest, with a `key_id` that is never optional.**
`openlaw.documents.crypto.encrypt` always returns `(ciphertext, nonce,
key_id)`, and every write below uses all three. `Document.key_id`/
`DocumentExcerptRow.key_id` are `nullable=False` (Task 3b) specifically so a
write that tried to omit it, or pass a placeholder, fails loudly at the
database rather than silently breaking a future key rotation -- this module
never constructs either row without the `key_id` `encrypt` just returned.

**What gets encrypted, and under what AAD.** `Document.ciphertext` holds the
document's extracted text (all pages joined), AAD-bound to the document's
own id -- the whole-document copy a future "show me everything I uploaded"
view would read. `DocumentExcerptRow.ciphertext` holds one excerpt's text,
AAD-bound to that excerpt's own id -- the per-excerpt copy `load_excerpts`
decrypts for citation, which is deliberately re-derived from the stored
excerpts rather than by re-chunking the whole-document copy, so the two
never need to agree on chunking logic at read time. See `openlaw.documents
.crypto`'s module docstring for why AAD binding, not just the key, is what
stops a ciphertext blob from decrypting under a row it was never written
for.

**Anonymous rows expire; authenticated rows do not.** Same reasoning as
`openlaw.db.conversations.create_conversation` -- `store_document` sets
`expires_at` to `now + Settings.anonymous_upload_ttl_hours` for an
anonymous owner and `NULL` for an authenticated one.

**Every access leaves a record.** `audit` appends one row to
`document_access_log` (Task 2) -- deliberately not FK-linked to `documents`,
so the record outlives a deleted document. Every function below that
touches a document (create, read, delete) calls it, including the denial
path: a mismatch writes `action="denied"` before `AccessDenied` is raised
(`load_attached_documents`) or `False` is returned (`delete_document`), so
"who tried to read what, and when" survives even a refusal.

**...but only durably if the caller's transaction commits, which is why
`audit_fn` is injectable (Plan 6 Task 15 ruling).** `audit` writes on the
session it is handed, so it lives and dies with that session's transaction --
and a denied access is the single request most likely to end in a rollback,
which is precisely the row an audit trail exists to keep. This module cannot
fix that alone: it does not own the transaction boundary, the HTTP layer
does. Every function here therefore takes an `audit_fn` (defaulting to
`audit`, so nothing changes for an existing caller) and
`openlaw.api.artifacts` passes one that writes each row on its own session
and commits it immediately. See `AuditFn` below.
"""

from __future__ import annotations

import logging
import uuid
from typing import TYPE_CHECKING
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from openlaw.config import Settings
from openlaw.db.conversations import (
    AccessDenied,
    Owner,
    find_owned_conversation,
    owner_clause,
    owner_columns,
    unexpired_clause,
)
from openlaw.db.models import Document, DocumentAccessLog, DocumentExcerptRow
from openlaw.documents.context import DocumentExcerpt
from openlaw.documents.crypto import decrypt, encrypt, load_key, load_keyring
from openlaw.documents.extract import (
    ExtractedPage,
    ExtractionError,
    chunk_pages,
    extract_pages,
    has_synthetic_pages,
    scan_for_crisis,
)
from openlaw.documents.vision_ocr import VisionOcr

if TYPE_CHECKING:  # pragma: no cover
    from openlaw.api.turns import ReserveOcrFn


def audit(session: Session, document_id: str, owner: Owner, action: str) -> None:
    """Append one append-only row to `document_access_log`.

    `actor_kind`/`actor_ref` name the same identity `owner_clause` checks
    against -- `"user"`/`owner.user_id` for a signed-in caller, `"anon"`/
    `owner.anon_token` otherwise -- so the audit trail answers "which
    identity" in exactly the terms the rest of this module enforces access
    by. `document_id` is written verbatim and is NOT required to resolve to
    an existing row: `DocumentAccessLog.document_id` is deliberately not a
    foreign key (Task 2), both so a deleted document's access history
    survives it and so a denied attempt against an id that never existed
    (or belongs to someone else) can still be recorded.
    """
    actor_kind = "user" if owner.user_id is not None else "anon"
    actor_ref = owner.user_id if owner.user_id is not None else owner.anon_token
    session.add(
        DocumentAccessLog(
            document_id=document_id,
            actor_kind=actor_kind,
            actor_ref=actor_ref,
            action=action,
        )
    )
    session.flush()


#: How a function in this module records one access. Injectable for exactly
#: one reason (Plan 6 Task 15 ruling): `audit` above shares its caller's
#: transaction, so a DENIED cross-owner access whose request then rolls back
#: left no row at all -- which defeats the point of auditing denials, since a
#: denial is precisely the request most likely to end in a rollback. The HTTP
#: layer owns the transaction boundary, so it is the layer that passes an
#: `audit_fn` writing on its own, independently committed session (see
#: `openlaw.api.artifacts.durable_audit`). The default is `audit` itself, so
#: every existing caller keeps the previous same-transaction behaviour and
#: this module gains no knowledge of sessions it does not already have.
AuditFn = Callable[[Session, str, Owner, str], None]


@dataclass(frozen=True)
class AttachedDocuments:
    """Everything one turn needs from the documents attached to it.

    Two values from a single owner-scoped pass, rather than two passes and
    two sets of audit rows: the decrypted `excerpts` the answer may quote,
    and each document's STORED upload-time `crisis_kinds` verdict
    (`openlaw.db.models.Document.crisis_kind`, positionally aligned with the
    `document_ids` requested). The second is the one `openlaw.language
    .pipeline.answer_in_conversation` needs on every turn, including turns
    that select no excerpt at all -- a protection order can contribute its
    verdict while sharing no token with the question.
    """

    excerpts: tuple[DocumentExcerpt, ...]
    crisis_kinds: tuple[str | None, ...]


def _anonymous_expiry(owner: Owner, settings: Settings) -> datetime | None:
    """Return the TTL-bounded expiry for an anonymous `owner`, else `None`.

    `None` for an authenticated owner (history persists until the person
    deletes it) and for EVERY owner when `settings.retention_enforced` is
    false (Mode A): no account exists to keep anything in, so an expiry
    would only delete the operator's own work. The row is written with
    `expires_at IS NULL`, so the purge cannot find it -- structurally, not
    by a flag the purge checks.
    """
    if owner.user_id is not None or not settings.retention_enforced:
        return None
    return datetime.now(UTC) + timedelta(hours=settings.anonymous_upload_ttl_hours)


def _find_owned_document(
    session: Session, document_id: str, owner: Owner
) -> Document | None:
    """Return `document_id` if `owner` owns it, else `None`.

    The single filtered query `load_excerpts` and `delete_document` both
    build on -- see `openlaw.db.conversations`'s module docstring for why
    this must be one query, not a load followed by a Python-side check.
    """
    return session.execute(
        select(Document).where(
            Document.id == document_id,
            owner_clause(Document, owner),
            unexpired_clause(Document),
        )
    ).scalar_one_or_none()



logger = logging.getLogger(__name__)

#: The content types OCR can help. A `.docx` or plain text file with no text
#: genuinely has none; a PDF can carry its words as pixels, and a photograph
#: is nothing but pixels.
_OCR_CONTENT_TYPES = frozenset({"application/pdf", "image/jpeg", "image/png"})



def _pages_for(
    owner: Owner,
    data: bytes,
    content_type: str,
    settings: Settings,
    ocr: VisionOcr | None,
    reserve_ocr: "ReserveOcrFn | None",
) -> tuple[ExtractedPage, ...]:
    """Return the document's pages, reading a scan through `ocr` if needed.

    `extract_pages` raises `no_text` for a PDF whose words are pixels rather
    than text -- a scan, or a photograph of one, which is most legal
    paperwork an Indian citizen holds. Before OCR existed that refusal was
    the end of the upload. Now it is the point where the pages are shown to
    the generator instead (`openlaw.documents.vision_ocr`).

    **Rendered, then reserved, then read.** Rendering is local and costs
    nothing, so it happens first and its page count is what gets charged
    against `openlaw.db.ocr_budget`; only then are the pages read, one paid
    model call each. Doing it in this order is why `VisionOcr` has two steps
    instead of one: a single function would have produced the page count
    only after the calls it was supposed to authorise.

    `reserve_ocr` is a callable rather than a write on `session` on purpose,
    and for `durable_audit`'s reason. Reserving on the request's own
    transaction means the reservation is discarded whenever the upload is --
    and the upload most likely to be rolled back is a scan the model could
    not read, which is to say the one that already cost money. See
    `openlaw.api.turns.durable_ocr_reserve`. None disables the budget, for a
    caller that has not wired one.

    A document the budgets cannot cover is refused whole, not read in part.
    Half a legal document, summarised confidently, is worse than one not
    read at all.

    Every other `ExtractionError` propagates untouched: a corrupt file, a
    wrong type, an oversized one and a too-long one are all still refusals,
    and OCR would not change any of them. A `no_text` that OCR cannot read
    either re-raises the original refusal, so the person still gets the
    message that names their problem rather than a silent empty document.
    """
    try:
        pages = extract_pages(data, content_type, settings)
    except ExtractionError as error:
        if (
            error.reason != "no_text"
            or ocr is None
            or content_type not in _OCR_CONTENT_TYPES
        ):
            raise
        logger.info("no text layer; trying OCR. bytes=%d", len(data))
        images = ocr.render(data, content_type)
        if not images:
            raise
        if reserve_ocr is not None and not reserve_ocr(owner, len(images)):
            raise _ocr_budget_exhausted()
        pages = ocr.read(images)
        if not pages:
            raise
        return pages
    return _ocr_garbled_pages(owner, data, content_type, pages, ocr, reserve_ocr)


def _ocr_budget_exhausted() -> ExtractionError:
    return ExtractionError(
        "ocr_budget_exhausted",
        "We have read as many scanned pages as we can today. Please "
        "try again tomorrow, or send a file with selectable text.",
    )


def _ocr_garbled_pages(
    owner: Owner,
    data: bytes,
    content_type: str,
    pages: tuple[ExtractedPage, ...],
    ocr: VisionOcr | None,
    reserve_ocr: "ReserveOcrFn | None",
) -> tuple[ExtractedPage, ...]:
    """Read, by OCR, the pages whose text layer was glyph ids.

    A PDF can mix real text pages with pages set in a font that has no
    character map -- a typed judgment with a scanned annexure, or one
    court's header font. `extract_pages` keeps the readable pages and
    returns the others empty and marked `garbled`. Only those are rendered,
    charged to the OCR budget and read; the readable pages keep their text
    layer, which is exact. With OCR off, or a page OCR cannot read, the page
    stays empty -- never the glyph ids.

    A budget that cannot cover them refuses the upload whole, by the same
    rule as a full scan: half a legal document, summarised confidently, is
    worse than none.
    """
    garbled = [page.page_number for page in pages if page.garbled]
    if not garbled or ocr is None or content_type not in _OCR_CONTENT_TYPES:
        return pages
    rendered = ocr.render(data, content_type)
    # The renderer can stop early on its byte budget; a page it did not
    # render stays empty.
    chosen = [number for number in garbled if number <= len(rendered)]
    if not chosen:
        return pages
    if reserve_ocr is not None and not reserve_ocr(owner, len(chosen)):
        raise _ocr_budget_exhausted()
    logger.info("garbled text layer; reading pages by OCR. pages=%d", len(chosen))
    # `read` numbers the images it is given 1..n; map back to real pages.
    read = ocr.read(tuple(rendered[number - 1] for number in chosen))
    recovered = {chosen[page.page_number - 1]: page.text for page in read}
    return tuple(
        ExtractedPage(page_number=page.page_number, text=recovered.get(page.page_number, ""))
        if page.garbled
        else page
        for page in pages
    )


def store_document(
    session: Session,
    owner: Owner,
    conversation_id: str,
    filename: str,
    content_type: str,
    data: bytes,
    settings: Settings,
    audit_fn: AuditFn = audit,
    ocr_fn: VisionOcr | None = None,
    reserve_ocr: "ReserveOcrFn | None" = None,
) -> Document:
    """Extract, encrypt and store one uploaded document, with its excerpts.

    Raises `AccessDenied` if `owner` does not own `conversation_id` --
    checked before any extraction or encryption work runs, so an attacker
    cannot spend this function's cost (parsing, crisis scanning, AES-GCM)
    attaching a document to a conversation that is not theirs.
    `openlaw.documents.extract.extract_pages` raises `ExtractionError` for
    hostile or unreadable input (wrong type, too large, too many pages, no
    text, corrupt) -- propagated unchanged, since the caller (an API route)
    is what knows how to turn that into a user-facing refusal.

    `document.crisis_kind` is `openlaw.documents.extract.scan_for_crisis`'s
    verdict, computed once here and re-read on every later turn (see
    `openlaw.language.pipeline`'s module docstring) rather than re-scanned
    per question. Every write (`Document`, each `DocumentExcerptRow`) uses
    the `key_id` `encrypt` returns for that specific ciphertext -- never a
    shared or placeholder value -- and a `create` row is written to the
    access log on success.
    """
    conversation = find_owned_conversation(session, conversation_id, owner)
    if conversation is None:
        raise AccessDenied(
            f"conversation {conversation_id!r} is not accessible to this identity"
        )

    pages = _pages_for(
        owner, data, content_type, settings, ocr_fn, reserve_ocr
    )
    crisis_kind = scan_for_crisis(
        pages, synthetic_pagination=has_synthetic_pages(content_type)
    )
    document_id = str(uuid.uuid4())
    excerpts = chunk_pages(pages, document_id)

    key = load_key(settings)
    full_text = "\n\n".join(page.text for page in pages)
    ciphertext, nonce, key_id = encrypt(full_text, key, document_id)

    document = Document(
        id=document_id,
        **owner_columns(owner),
        conversation_id=conversation_id,
        filename=filename,
        content_type=content_type,
        byte_size=len(data),
        page_count=len(pages),
        ciphertext=ciphertext,
        nonce=nonce,
        key_id=key_id,
        crisis_kind=crisis_kind.value if crisis_kind is not None else None,
        expires_at=_anonymous_expiry(owner, settings),
    )
    session.add(document)

    for ordinal, (excerpt_id, page_number, excerpt_text) in enumerate(excerpts):
        excerpt_cipher, excerpt_nonce, excerpt_key_id = encrypt(
            excerpt_text, key, excerpt_id
        )
        session.add(
            DocumentExcerptRow(
                document_id=document_id,
                excerpt_id=excerpt_id,
                page_number=page_number,
                ciphertext=excerpt_cipher,
                nonce=excerpt_nonce,
                key_id=excerpt_key_id,
                ordinal=ordinal,
            )
        )

    session.flush()
    audit_fn(session, document_id, owner, "create")
    return document


def load_attached_documents(
    session: Session,
    document_ids: tuple[str, ...],
    owner: Owner,
    settings: Settings,
    audit_fn: AuditFn = audit,
) -> AttachedDocuments:
    """Return the decrypted excerpts and stored crisis verdicts of
    `document_ids`.

    Raises `AccessDenied` on the FIRST `document_id` that does not resolve
    under `owner`'s scoped query -- never a partial result that silently
    drops someone's document from the set while returning the others. The
    denial itself is still audited (`action="denied"`) before the
    exception is raised. A document that DOES resolve is audited as
    `action="read"` before its excerpts are decrypted and returned.

    `crisis_kinds` is positionally aligned with `document_ids`, so a caller
    can hand it straight to `openlaw.language.pipeline
    .answer_in_conversation`/`answer_in_language` without re-querying. It is
    read from the stored column only: nothing here re-scans or re-classifies
    document text, which is what keeps a document's crisis verdict free on
    every turn after the upload that computed it. A caller that wants ONLY
    those verdicts -- the uploads kill switch is one, see
    `load_document_crisis_kinds` -- should not come through here, because this
    function decrypts.

    **Every excerpt of every attached document is decrypted, and the bound on
    that is the page cap rather than a second selection pass.**
    `openlaw.documents.context.select_excerpts` keeps at most
    `MAX_DOCUMENT_EXCERPTS` of what this returns, so "decrypt only what is
    selected" is the obvious optimisation -- and it is not possible as stated:
    selection is BM25 over the document's own excerpts, so it needs the
    plaintext of ALL of them to compute term frequencies and the IDF
    denominator before it can rank any. Doing it anyway would mean two
    decryption passes over every row (one to score, one to fetch the winners)
    plus a streaming ranker, to save memory that is already bounded.

    What bounds it is `openlaw.documents.extract`'s page caps, which the final
    whole-plan review's HIGH-2 closed for every content type: at most
    `max_document_pages * MAX_PAGE_CHARS` characters per document (100 *
    12,000 = 1,200,000, so ~1,000 excerpt rows), times
    `max_documents_per_conversation`. Before HIGH-2 a single `.docx` could
    reach ~28,000 rows and ~32 MB of plaintext per question -- the
    amplification the review measured -- not because this function decrypts
    eagerly but because nothing bounded what had been stored.
    """
    if not document_ids:
        return AttachedDocuments(excerpts=(), crisis_kinds=())

    keyring = load_keyring(settings)
    excerpts: list[DocumentExcerpt] = []
    documents = _resolve_owned_documents(session, document_ids, owner, audit_fn)
    crisis_kinds: list[str | None] = [
        document.crisis_kind for document in documents
    ]
    for document_id, document in zip(document_ids, documents):
        rows = (
            session.execute(
                select(DocumentExcerptRow)
                .where(DocumentExcerptRow.document_id == document_id)
                .order_by(DocumentExcerptRow.ordinal)
            )
            .scalars()
            .all()
        )
        for row in rows:
            text = decrypt(row.ciphertext, row.nonce, keyring, row.excerpt_id, row.key_id)
            excerpts.append(
                DocumentExcerpt(
                    excerpt_id=row.excerpt_id,
                    document_id=document_id,
                    filename=document.filename,
                    page_number=row.page_number,
                    text=text,
                )
            )
    return AttachedDocuments(
        excerpts=tuple(excerpts), crisis_kinds=tuple(crisis_kinds)
    )


def _resolve_owned_documents(
    session: Session,
    document_ids: tuple[str, ...],
    owner: Owner,
    audit_fn: AuditFn,
) -> list[Document]:
    """Return the `Document` rows `owner` owns, in `document_ids` order.

    The single implementation of the ownership check and its audit trail,
    shared by `load_attached_documents` and `load_document_crisis_kinds` so
    the two cannot drift: a `denied` row is written (durably, by the caller's
    `audit_fn`) before the raise, a `read` row for every id that resolves, and
    the FIRST unresolvable id raises rather than a partial set coming back.
    """
    documents: list[Document] = []
    for document_id in document_ids:
        document = _find_owned_document(session, document_id, owner)
        if document is None:
            audit_fn(session, document_id, owner, "denied")
            raise AccessDenied(
                f"document {document_id!r} is not accessible to this identity"
            )
        audit_fn(session, document_id, owner, "read")
        documents.append(document)
    return documents


def load_document_crisis_kinds(
    session: Session,
    document_ids: tuple[str, ...],
    owner: Owner,
    audit_fn: AuditFn = audit,
) -> tuple[str | None, ...]:
    """Return only the STORED crisis verdicts of `document_ids`, aligned.

    The verdicts-without-text view of `load_attached_documents`, and the
    reason it exists is the uploads kill switch (final whole-plan review,
    LOW-2). With `Settings.uploads_enabled` off, `openlaw.api.turns` reads no
    document TEXT -- that is what the switch is for -- but it must still read
    the verdicts: a protection order uploaded before the switch was thrown is
    already stored, its crisis helplines were already being shown on every
    turn, and a disabled feature must not withdraw a safety signal it has
    already given. Capability is what the switch revokes; help is not a
    capability.

    Takes no `Settings` because it decrypts nothing -- `crisis_kind` is a
    plain column, written once at upload by
    `openlaw.documents.extract.scan_for_crisis`. Ownership and auditing are
    `_resolve_owned_documents`', identical to the full read.
    """
    if not document_ids:
        return ()
    return tuple(
        document.crisis_kind
        for document in _resolve_owned_documents(
            session, document_ids, owner, audit_fn
        )
    )


def load_excerpts(
    session: Session,
    document_ids: tuple[str, ...],
    owner: Owner,
    settings: Settings,
    audit_fn: AuditFn = audit,
) -> tuple[DocumentExcerpt, ...]:
    """Return every excerpt of every document in `document_ids`, decrypted.

    The excerpts-only view of `load_attached_documents`, kept because that is
    all most callers want -- and implemented BY it rather than beside it, so
    the ownership check, the audit rows and the decryption have exactly one
    implementation that cannot drift.
    """
    return load_attached_documents(
        session, document_ids, owner, settings, audit_fn
    ).excerpts


def delete_document(
    session: Session,
    document_id: str,
    owner: Owner,
    audit_fn: AuditFn = audit,
) -> bool:
    """Delete `document_id` if `owner` owns it. Returns whether a row was
    deleted.

    Same idempotent-delete shape as `openlaw.db.conversations.
    delete_conversation`: `False` for both "no such document" and "owned by
    someone else", audited as `action="denied"` either way; `True` for an
    actual delete, audited as `action="delete"` first. Cascades to the
    document's excerpts via the ORM relationship on `openlaw.db.models
    .Document`; the access-log rows above are untouched, by design -- see
    the module docstring.
    """
    document = _find_owned_document(session, document_id, owner)
    if document is None:
        audit_fn(session, document_id, owner, "denied")
        return False
    audit_fn(session, document_id, owner, "delete")
    session.delete(document)
    session.flush()
    return True


@dataclass(frozen=True)
class StoredDocument:
    """One document's METADATA. Deliberately carries no content of any kind.

    `ciphertext`, `nonce` and `key_id` are absent by construction rather than
    by discipline at the call site: a listing exists so a reader can see which
    of their files are attached and withdraw one, and nothing about that needs
    the document's text. A type that cannot carry the plaintext cannot leak it
    into a response body by a later edit.
    """

    id: str
    filename: str
    page_count: int
    expires_at: datetime | None


def list_conversation_documents(
    session: Session,
    conversation_id: str,
    owner: Owner,
) -> tuple[StoredDocument, ...]:
    """Return the metadata of every document `owner` has filed under
    `conversation_id`, oldest first.

    **Why this exists.** An authenticated upload is retained *until the owner
    deletes it*, and the per-document delete control is the only mechanism
    behind that promise. Without a listing, a page reload left the reader able
    to delete the whole conversation but not one file out of three -- a
    promise whose mechanism disappears on refresh, which is the same defect
    class as a documented retention window with no purge behind it.

    Owner-scoped in the query itself (`owner_clause`), not filtered in Python
    afterwards, and `conversation_id` is additionally resolved through
    `find_owned_conversation` so a conversation belonging to someone else is
    an empty result from a caller's point of view -- the route turns that into
    the same 404 an unknown id gets, never a 403 that would confirm the id
    exists.

    **No audit row is written.** `document_access_log` records reads of
    document CONTENT (`load_attached_documents` decrypts; this does not and
    cannot -- see `StoredDocument`). Logging a metadata listing as
    `action="read"` would put rows in the audit trail that did not read
    anything, which makes the trail less useful for the investigation it
    exists to serve, not more.
    """
    if find_owned_conversation(session, conversation_id, owner) is None:
        return ()
    rows = (
        session.execute(
            select(Document)
            .where(
                Document.conversation_id == conversation_id,
                owner_clause(Document, owner),
            )
            .order_by(Document.created_at, Document.id)
        )
        .scalars()
        .all()
    )
    return tuple(
        StoredDocument(
            id=row.id,
            filename=row.filename,
            page_count=row.page_count,
            expires_at=row.expires_at,
        )
        for row in rows
    )
