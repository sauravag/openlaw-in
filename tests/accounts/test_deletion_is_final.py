"""A deleted account must stay deleted while its token is still valid.

Test-suite review of 2026-12-05, finding 3.5. `delete_account` removes the
`users` row; `upsert_user` creates one when it finds none. A Supabase access
token stays valid until it expires, so the next request carrying the same
token silently recreated the account the person had just been told was
erased. Probed on 2026-12-10: the row came straight back.

The deletion of their DATA was real -- conversations, documents and quota
rows were gone. What came back was the account itself, which means the
erasure notice was true about the content and false about the account, and
the person would still appear signed in.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from openlaw.accounts.delete import delete_account
from openlaw.api.auth import AuthenticatedUser, AuthError, upsert_user
from openlaw.db.models import Base, DeletedAccount, User

_SUBJECT = "sub-abc-123"


def _session() -> Session:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return Session(engine)


def _identity(email: str = "person@example.com") -> AuthenticatedUser:
    return AuthenticatedUser(user_id=_SUBJECT, email=email)


def _signed_in(session: Session) -> None:
    upsert_user(session, _identity())
    session.flush()


def test_a_live_token_cannot_recreate_a_deleted_account() -> None:
    session = _session()
    _signed_in(session)
    delete_account(session, _SUBJECT)
    session.flush()

    with pytest.raises(AuthError):
        upsert_user(session, _identity())

    assert session.execute(select(User.id)).scalars().all() == []


def test_the_tombstone_keeps_only_the_opaque_subject_and_a_time() -> None:
    # Retaining an email to prove an email was erased would defeat the
    # erasure. The subject id identifies nobody on its own.
    session = _session()
    _signed_in(session)
    delete_account(session, _SUBJECT)
    session.flush()

    tombstone = session.get(DeletedAccount, _SUBJECT)
    assert tombstone is not None
    assert tombstone.deleted_at is not None
    assert not hasattr(tombstone, "email")


def test_deleting_twice_is_still_idempotent() -> None:
    # `delete_account` promises this in its docstring; a plain INSERT of the
    # tombstone would have broken it on the second call.
    session = _session()
    _signed_in(session)
    delete_account(session, _SUBJECT)
    session.flush()

    delete_account(session, _SUBJECT)
    session.flush()

    assert session.get(DeletedAccount, _SUBJECT) is not None


def test_an_unrelated_subject_can_still_sign_in_afterwards() -> None:
    session = _session()
    _signed_in(session)
    delete_account(session, _SUBJECT)
    session.flush()

    other = upsert_user(
        session, AuthenticatedUser(user_id="sub-other", email="other@example.com")
    )
    session.flush()

    assert other.id == "sub-other"


def test_an_already_signed_in_person_is_unaffected() -> None:
    # The guard is on the CREATE path only, so an ordinary request by
    # somebody who never deleted anything costs no extra query.
    session = _session()
    _signed_in(session)

    again = upsert_user(session, _identity())

    assert again.id == _SUBJECT
