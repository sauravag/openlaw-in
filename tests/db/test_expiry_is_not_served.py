"""An expired row must stop being served the moment it expires.

Test-suite review of 2026-12-05, finding 3.4 (probed): `expires_at` was
honoured only by `scripts/purge_retention.py`. Every read path -- 
`find_owned_conversation` and `documents/store._find_owned_document`, which
every other read builds on -- filtered by owner and never by expiry. So a
row stayed fully readable for as long as the purge had not yet run, which is
up to the cron's interval rather than the TTL the person was promised.

That promise is explicit: an anonymous upload's `retention_notice` tells the
person their file is kept for a bounded window. Serving it after that window
because a cron has not fired yet is a retention promise broken by
scheduling, and the person has no way to see it.

The expiry belongs in the query for the same reason ownership does -- see
`openlaw.db.conversations`'s "query clause, not a caller's remembered
filter" paragraph. A caller that must remember to check is a caller that
will forget.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from openlaw.config import Settings
from openlaw.db.conversations import Owner, find_owned_conversation
from openlaw.db.models import Base, Conversation, Document
from openlaw.documents.store import _find_owned_document

_TOKEN = "anon-token-1"


def _session() -> Session:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return Session(engine)


def _settings(**overrides: object) -> Settings:
    return Settings(vaquill_root="/tmp/v", kanoongpt_root="/tmp/k", **overrides)


def _conversation(session: Session, expires_at: datetime | None) -> Conversation:
    conversation = Conversation(
        id=f"conv-{expires_at}", anon_token=_TOKEN, expires_at=expires_at
    )
    session.add(conversation)
    session.flush()
    return conversation


def _document(session: Session, expires_at: datetime | None) -> Document:
    conversation = _conversation(session, None)
    document = Document(
        id=f"doc-{expires_at}",
        anon_token=_TOKEN,
        conversation_id=conversation.id,
        filename="notice.pdf",
        content_type="application/pdf",
        byte_size=10,
        page_count=1,
        ciphertext=b"x",
        nonce=b"y",
        key_id="k1",
        expires_at=expires_at,
    )
    session.add(document)
    session.flush()
    return document


def _owner() -> Owner:
    return Owner(user_id=None, anon_token=_TOKEN)


def test_an_expired_conversation_is_not_served() -> None:
    session = _session()
    expired = _conversation(session, datetime.now(UTC) - timedelta(seconds=1))

    assert find_owned_conversation(session, expired.id, _owner()) is None


def test_a_conversation_still_inside_its_window_is_served() -> None:
    session = _session()
    live = _conversation(session, datetime.now(UTC) + timedelta(hours=1))

    assert find_owned_conversation(session, live.id, _owner()) is not None


def test_a_conversation_with_no_expiry_is_served() -> None:
    # NULL `expires_at` is how an authenticated owner's history, and every
    # row in Mode A, is kept: it must never read as expired.
    session = _session()
    kept = _conversation(session, None)

    assert find_owned_conversation(session, kept.id, _owner()) is not None


def test_an_expired_document_is_not_served() -> None:
    session = _session()
    expired = _document(session, datetime.now(UTC) - timedelta(seconds=1))

    assert _find_owned_document(session, expired.id, _owner()) is None


def test_a_document_still_inside_its_window_is_served() -> None:
    session = _session()
    live = _document(session, datetime.now(UTC) + timedelta(hours=1))

    assert _find_owned_document(session, live.id, _owner()) is not None


def test_a_document_with_no_expiry_is_served() -> None:
    session = _session()
    kept = _document(session, None)

    assert _find_owned_document(session, kept.id, _owner()) is not None
