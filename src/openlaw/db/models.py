"""Database tables.

Deliberately minimal on personal data: a user is an email and an id. We never
store names, phone numbers, case numbers or Aadhaar — a legal-aid tool holding
that data becomes a target, and asking for it deters the people who most need to
use it.

Quota is tracked per user per calendar month, with `period_month` normalised to
the first day of the month so a period is a single comparable value.

**`Conversation` and `Message` stopped being placeholder tables in Plan 6
Task 2 (conversations-and-artifacts, this migration).** Their schema is now
the real one -- ownership (`user_id`/`anon_token`, with a check constraint
that forbids an ownerless row), retention (`expires_at`), and the validated
claim/language columns multi-turn, document-aware answering needs. **No
shipped code writes to them YET** -- `grep -rn` across `src/` and `scripts/`
still turns up nothing but this docstring and the table definitions
themselves -- the first writer lands in Task 14 ("Persistence, scoped to the
owning identity"). `Document`, `DocumentExcerptRow`, and
`DocumentAccessLog` (new in this migration) are the same story: schema
finalised now, writer arriving in a later Plan 6 task. None of this is
accidental debt; it is the schema Task 14 and friends are written against.

**`HallucinationLog` remains reserved for future use and is NOT written by
any shipped code path today** (final whole-plan review, M3 -- `grep -rn`
across `src/` and `scripts/` turns up only this docstring; `tests/db/` is the
only thing that constructs it, to prove the schema itself is sound), and
stays that way until a maintainer sets up the restricted database role its
own class docstring requires. It stays in the migration deliberately rather
than being dropped -- this is intentional forward schema design, not
accidental debt -- but see README's "Reserved, currently-unused tables"
section for why that distinction needs to be visible to an operator reading
the schema, not only to someone reading this comment.
"""

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _now() -> datetime:
    """Return the current UTC time."""
    return datetime.now(UTC)


def _new_id() -> str:
    """Return a new UUID4 string."""
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    """Declarative base for every table."""


class User(Base):
    """A signed-up person. Email is the only identifier stored."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class QuotaUsage(Base):
    """Questions used by one user in one calendar month."""

    __tablename__ = "quota_usage"
    __table_args__ = (
        UniqueConstraint("user_id", "period_month"),
        # A negative counter is a quota that can be bypassed; costs nothing
        # to forbid at the database layer. Incrementing is the caller's
        # concern (an atomic SQL increment, not read-modify-write) -- this
        # constraint only rules out the counter ever going negative.
        CheckConstraint(
            "questions_used >= 0", name="ck_quota_usage_questions_used_nonnegative"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    period_month: Mapped[date] = mapped_column(Date, nullable=False)
    questions_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class OcrPageUsage(Base):
    """OCR pages read against one budget scope in one period.

    An operator-side spend rail, NOT a user-facing quota. Uploading costs no
    quota (`openlaw.api.artifacts.upload_document`), and a scanned document
    is read by the model page by page, so without this the only bound on
    paid OCR is the per-IP burst window -- which is in-memory, resets on
    restart, and allows roughly 30 uploads a minute. At 100 pages each that
    is real money per minute from one caller.

    `scope` is deliberately a free-form key rather than a user id, because
    two different budgets share this table and the mechanism:

    - `'global'` -- the whole deployment, per day. The ceiling that actually
      bounds what this service can spend, which no caller can escape by
      clearing a cookie or signing out.
    - `'user:<subject>'` / `'anon:<token>'` -- one identity, per month. Not a
      spend ceiling (a cookie is cheap to discard) but it stops one caller
      consuming the global budget and denying everybody else, which is what
      a global-only cap would turn a cost attack into.

    Keyed by identity, never by IP, for the reason
    `openlaw.api.routes`'s module docstring gives about quota: shared
    addresses are the norm here -- a cybercafe, a carrier NAT -- and an
    IP-keyed budget would have one person exhaust a village's.
    """

    __tablename__ = "ocr_page_usage"
    __table_args__ = (
        UniqueConstraint("scope", "period"),
        # Same reasoning as `quota_usage`: a negative counter is a budget
        # that can be bypassed, and forbidding it at the database layer
        # costs nothing. The atomic UPDATE is what enforces the limit.
        CheckConstraint("pages_used >= 0", name="ck_ocr_page_usage_pages_nonnegative"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    scope: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    period: Mapped[date] = mapped_column(Date, nullable=False)
    pages_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class UserProviderKey(Base):
    """A Mode B user's own OpenRouter key, encrypted, and the model they chose.

    Once a user's free questions are spent, every further question is billed
    to this key -- which is the point: the operator funds a fixed number of
    questions per person and nothing after. It is therefore a credential to
    somebody else's money, and stored like one:

    - Encrypted with the same AES-GCM keyring as uploaded documents
      (`openlaw.documents.crypto`), so key rotation already covers it.
    - The associated data is `openrouter-key:<user_id>`, binding each
      ciphertext to its owner AND its purpose: a row copied to another user
      does not decrypt, and neither does a document ciphertext moved here.
    - `key_hint` is the last four characters only, so the settings page can
      say "key ending 9f3c" and a person can recognise their own key. The
      key itself never leaves the server after it arrives.

    One row per user. `model` is chosen from the catalogue of models that
    support strict structured output (`openlaw.accounts.model_catalogue`),
    because every call in the answer pipeline depends on it.
    """

    __tablename__ = "user_provider_keys"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    key_id: Mapped[str] = mapped_column(String(64), nullable=False)
    key_hint: Mapped[str] = mapped_column(String(8), nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    # Whether `model` accepts OpenRouter's `reasoning` parameter. Recorded at
    # save time from the catalogue so a question never waits on it: with
    # providers pinned to supported parameters, sending `reasoning` to a
    # model that rejects it matches no provider and fails every request.
    supports_reasoning: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class DeletedAccount(Base):
    """A subject id that erased its account, so a live token cannot revive it.

    `openlaw.accounts.delete.delete_account` removes the `users` row, but a
    Supabase access token stays valid until it expires -- up to an hour.
    `openlaw.api.auth.upsert_user` creates a row when it finds none, so the
    very next request with that same token silently recreated the account
    after the person had been told it was erased (test-suite review
    2026-12-05, finding 3.5; reproduced 2026-12-10).

    Holds the OPAQUE subject id and a timestamp, deliberately nothing else.
    No email, no name: the point of the row is to make an erasure final, and
    retaining personal data to prove data was erased would defeat it. The id
    is a Supabase UUID that identifies nobody on its own.

    It only has to outlive a token, not forever --
    `scripts/purge_retention.py` is the natural place to drop rows older
    than any possible token lifetime, and that is not done yet.
    """

    __tablename__ = "deleted_accounts"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    deleted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False
    )


class Conversation(Base):
    """A thread of questions and answers.

    Owned by exactly one identity, never neither: `ck_conversations_has_owner`
    forbids a row with both `user_id` and `anon_token` NULL. Ownership binds
    to the same subject `openlaw.api.auth` already trusts -- `user_id` is a
    `users.id` (itself the Supabase token subject, never the email, per
    `auth.upsert_user`'s docstring) -- and `anon_token` is the opaque
    per-client cookie token (`openlaw.api.app`'s `ANON_COOKIE_NAME`) for a
    conversation started without signing in. Exactly one of the two is set
    for any given row; a signed-in conversation never carries an
    `anon_token`, and vice versa.

    `expires_at` is what lets `scripts/purge_retention.py` (Task 16) find
    expired anonymous conversations without a full scan -- indexed for
    exactly that query. An authenticated conversation leaves it NULL: per
    the plan, authenticated history persists until the user deletes it,
    while an anonymous conversation is session-scoped with a bounded TTL
    (`Settings.anonymous_conversation_ttl_hours`).
    """

    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint(
            "user_id IS NOT NULL OR anon_token IS NOT NULL",
            name="ck_conversations_has_owner",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    anon_token: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )

    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )
    documents: Mapped[list["Document"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )


class Message(Base):
    """One turn in a conversation, with its verified source cards.

    `content` holds only the user's verbatim question on `role="user"` rows
    and the rendered claim text on assistant rows -- never a mix of the two,
    and never the raw claim/citation structure, which lives in `claims` and
    `document_claims` instead. `claims` carries validated corpus citations
    (`[{"text": "...", "chunk_ids": ["IND_central_2385_s12_p0"]}]`);
    `document_claims` carries the same shape for excerpts quoted from a
    user-uploaded document (`openlaw.documents.DOCUMENT_EXCERPT_PREFIX`
    ids). Kept as two separate JSON columns, not one tagged list, because a
    later citation validator (Task 7) treats the two namespaces as disjoint
    and must never let one contaminate the other.
    """

    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="ck_messages_role_valid"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    conversation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    sources: Mapped[list] = mapped_column(JSON, default=list)
    turn_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    claims: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    document_claims: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    #: "What you can do" (`openlaw.answers.guidance.Guidance`) as JSON, assistant
    #: rows only; NULL for turns stored before guidance existed or without it.
    guidance: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="en")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class Document(Base):
    """A user-uploaded document artifact, encrypted at rest.

    Owned the same way `Conversation` is (see its docstring): exactly one of
    `user_id`/`anon_token` is set, enforced by `ck_documents_has_owner`.
    `ciphertext`/`nonce` are AES-256-GCM output (`openlaw.documents.crypto`,
    Task 3) bound by AAD to this row's id -- `test_documents_never_store
    _plaintext` is the standing guarantee that no `Text`/`String` column
    here ever holds extracted document content instead. `key_id` (Task 3b)
    is `openlaw.documents.crypto.key_fingerprint`'s output for whichever key
    encrypted this row -- a short, non-secret label, never key material --
    so a later key rotation can tell which of the configured keys to
    decrypt a given row with instead of every row being locked to whatever
    single key happens to be configured at read time.

    `expires_at` mirrors `Conversation.expires_at`: NULL for an
    authenticated upload (persists until the user deletes it), set to a
    bounded TTL for an anonymous one (`Settings.anonymous_upload_ttl_hours`),
    and indexed so `scripts/purge_retention.py` can find expired rows
    without a full scan.
    """

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "user_id IS NOT NULL OR anon_token IS NOT NULL",
            name="ck_documents_has_owner",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    anon_token: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    conversation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    content_type: Mapped[str] = mapped_column(String(255), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    key_id: Mapped[str] = mapped_column(String(16), nullable=False)
    crisis_kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )

    conversation: Mapped[Conversation] = relationship(back_populates="documents")
    excerpts: Mapped[list["DocumentExcerptRow"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class DocumentExcerptRow(Base):
    """One encrypted excerpt of a `Document`, addressable by its `doc:` id.

    `excerpt_id` is the `openlaw.documents.DOCUMENT_EXCERPT_PREFIX`-prefixed
    id a `document_claims` entry (see `Message`) cites back to; the unique
    constraint on `(document_id, excerpt_id)` is what makes that id
    unambiguous within its own document. `ciphertext`/`nonce` are, like
    `Document`'s, AES-256-GCM output bound by AAD to this row's `excerpt_id`
    -- never the extracted text itself. `key_id` (Task 3b) names which key
    produced this row's ciphertext, exactly as `Document.key_id` does --
    kept per-excerpt rather than inherited from the parent `Document`
    because an excerpt can in principle be (re-)encrypted independently of
    the document it was extracted from.
    """

    __tablename__ = "document_excerpts"
    __table_args__ = (
        UniqueConstraint(
            "document_id", "excerpt_id", name="uq_document_excerpts_document_excerpt"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    document_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    excerpt_id: Mapped[str] = mapped_column(String(255), nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    key_id: Mapped[str] = mapped_column(String(16), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)

    document: Mapped[Document] = relationship(back_populates="excerpts")


class DocumentAccessLog(Base):
    """Append-only audit trail of who accessed which document, and how.

    `document_id` is deliberately NOT a foreign key: an audit record must
    outlive the document it describes (a user can delete a document; the
    fact that someone read or was denied access to it should not vanish
    with it), so there is nothing here for a `Document` deletion to cascade
    into. `actor_ref` is the same identity `Conversation.user_id`/
    `anon_token` carries -- the token subject for a signed-in actor, the
    anonymous cookie token otherwise -- named by `actor_kind`.
    """

    __tablename__ = "document_access_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    document_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, index=True
    )


class HallucinationLog(Base):
    """Citations the validator refused to render — a safety metric and eval data.

    This is a second copy of the same class of verbatim, potentially sensitive
    text (a rejected claim's question and quoted text) that
    `openlaw.answers.escalation`'s JSONL hallucination log already holds. That
    sibling earns the right to keep the text verbatim by pairing it with two
    real controls: owner-only (`0600`) file permissions and a 90-day
    retention window (`DEFAULT_HALLUCINATION_LOG_RETENTION_DAYS`,
    `purge_stale_events`). This table must carry the same weight, not a
    lesser version of it, because a database's blast radius (any query, any
    backup, any read replica) is wider than a single file's:

    - Retention: `openlaw.db.retention.purge_stale_hallucination_log` deletes
      rows older than `DEFAULT_HALLUCINATION_LOG_RETENTION_DAYS` (default 90,
      matching the JSONL log) and is intended to run periodically, the same
      way `purge_stale_events` does for its file.
    - Access: **nothing may write to this table in production until it is
      reachable only through a restricted database role** (not the general
      application credential) analogous to the JSONL log's `0600`
      permissions. A maintainer wiring a writer to this table for the first
      time must set that role up first — this is a hard precondition, not a
      follow-up.
    - Schema: `openlaw.answers.escalation.HallucinationEvent` carries a
      second id namespace, `dropped_excerpt_ids` (the excerpt ids of a
      refused claim about a user's uploaded document, Plan 6 Task 7).
      This table has no column for it, deliberately -- adding one to a
      table nothing writes would be a migration with no reader. The same
      maintainer who wires the writer must add that sibling column in the
      same change: excerpt ids must never be folded into
      `dropped_chunk_ids`, which names the corpus namespace, and dropping
      them would discard the one signal that shows a prompt-injection
      attempt inside an uploaded file.
    """

    __tablename__ = "hallucination_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)
    dropped_chunk_ids: Mapped[list] = mapped_column(JSON, default=list)
    retrieved_chunk_ids: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, index=True
    )
