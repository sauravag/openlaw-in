"""A user's own OpenRouter key: stored so it can be used, and never shown.

Once a Mode B user's free questions are spent, every further question is
billed to the key they supply. That key is a credential to somebody's money,
so the properties pinned here are about containment, not convenience:

- It is encrypted at rest, and the ciphertext is bound to BOTH the user and
  the purpose. A row moved to another user does not decrypt, and neither
  does a document ciphertext moved into this table.
- Nothing that leaves the server carries it. Status reports whether a key
  exists and its last four characters, so a person can recognise their own
  key, and nothing more.
- Deleting the account deletes the key.
"""

from __future__ import annotations

import base64

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from openlaw.accounts.provider_keys import (
    KeyValidationUnavailable,
    InvalidProviderKey,
    delete_provider_key,
    load_provider_key,
    provider_key_status,
    save_provider_key,
    validate_openrouter_key,
)
from openlaw.config import Settings
from openlaw.db.models import Base, User, UserProviderKey

KEY = "sk-or-v1-" + "a" * 56 + "9f3c"
SETTINGS = Settings(
    vaquill_root="/tmp/v",
    kanoongpt_root="/tmp/k",
    document_encryption_key=base64.b64encode(b"1" * 32).decode(),
)


@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as open_session:
        open_session.add_all([User(id="u1", email="a@x.in"), User(id="u2", email="b@x.in")])
        open_session.commit()
        yield open_session


class TestStorage:
    def test_a_saved_key_loads_back_with_its_model(self, session: Session) -> None:
        save_provider_key(session, "u1", KEY, "mistralai/mistral-nemo", SETTINGS)

        stored = load_provider_key(session, "u1", SETTINGS)

        assert (stored.api_key, stored.model) == (KEY, "mistralai/mistral-nemo")

    def test_the_model_capability_is_stored_with_it(self, session: Session) -> None:
        save_provider_key(
            session, "u1", KEY, "mistralai/mistral-nemo", SETTINGS,
            supports_reasoning=False,
        )

        assert load_provider_key(session, "u1", SETTINGS).supports_reasoning is False

    def test_the_key_is_not_stored_in_plaintext(self, session: Session) -> None:
        save_provider_key(session, "u1", KEY, "m", SETTINGS)

        row = session.execute(select(UserProviderKey)).scalar_one()
        assert KEY.encode() not in row.ciphertext
        assert KEY not in repr(row.__dict__)

    def test_a_row_moved_to_another_user_does_not_decrypt(self, session: Session) -> None:
        """The ciphertext is bound to its owner, so a copied row is useless."""
        save_provider_key(session, "u1", KEY, "m", SETTINGS)
        row = session.execute(select(UserProviderKey)).scalar_one()
        session.add(
            UserProviderKey(
                user_id="u2", ciphertext=row.ciphertext, nonce=row.nonce,
                key_id=row.key_id, key_hint=row.key_hint, model=row.model,
                supports_reasoning=row.supports_reasoning,
            )
        )
        session.commit()

        assert load_provider_key(session, "u2", SETTINGS) is None

    def test_saving_again_replaces_the_key(self, session: Session) -> None:
        save_provider_key(session, "u1", KEY, "m1", SETTINGS)
        save_provider_key(session, "u1", "sk-or-v1-" + "b" * 60, "m2", SETTINGS)

        assert load_provider_key(session, "u1", SETTINGS).model == "m2"
        assert len(session.execute(select(UserProviderKey)).scalars().all()) == 1

    def test_deleting_removes_it(self, session: Session) -> None:
        save_provider_key(session, "u1", KEY, "m", SETTINGS)

        delete_provider_key(session, "u1")

        assert load_provider_key(session, "u1", SETTINGS) is None

    def test_a_user_with_no_key_loads_nothing(self, session: Session) -> None:
        assert load_provider_key(session, "u1", SETTINGS) is None


class TestStatus:
    def test_status_says_a_key_exists_and_never_what_it_is(self, session: Session) -> None:
        save_provider_key(session, "u1", KEY, "mistralai/mistral-nemo", SETTINGS)

        status = provider_key_status(session, "u1")

        assert status == {
            "has_key": True,
            "key_hint": "9f3c",
            "model": "mistralai/mistral-nemo",
        }
        assert KEY not in str(status)

    def test_status_with_no_key(self, session: Session) -> None:
        assert provider_key_status(session, "u1") == {
            "has_key": False,
            "key_hint": None,
            "model": None,
        }


class _Response:
    def __init__(self, status: int) -> None:
        self.status_code = status


class _Client:
    def __init__(self, status: int | None = None, error: Exception | None = None) -> None:
        self.status, self.error, self.calls = status, error, []

    def get(self, url: str, headers: dict[str, str], timeout: float) -> _Response:
        self.calls.append((url, headers))
        if self.error:
            raise self.error
        return _Response(self.status)


class TestValidation:
    def test_a_key_openrouter_accepts_is_valid(self) -> None:
        client = _Client(200)

        validate_openrouter_key(KEY, client)

        url, headers = client.calls[0]
        assert url == "https://openrouter.ai/api/v1/key"
        assert headers["Authorization"] == f"Bearer {KEY}"

    @pytest.mark.parametrize("status", [401, 403])
    def test_a_key_openrouter_rejects_is_invalid(self, status: int) -> None:
        with pytest.raises(InvalidProviderKey):
            validate_openrouter_key(KEY, _Client(status))

    def test_an_unreachable_openrouter_is_not_mistaken_for_a_bad_key(self) -> None:
        # Telling somebody their key is wrong because OpenRouter was down
        # would send them off to regenerate a perfectly good key.
        with pytest.raises(KeyValidationUnavailable):
            validate_openrouter_key(KEY, _Client(error=TimeoutError("down")))

    def test_a_server_error_is_unavailable_not_invalid(self) -> None:
        with pytest.raises(KeyValidationUnavailable):
            validate_openrouter_key(KEY, _Client(502))

    @pytest.mark.parametrize("bad", ["", "   ", "not-a-key", "sk-or-v1-short"])
    def test_an_obviously_malformed_key_is_rejected_without_a_network_call(
        self, bad: str
    ) -> None:
        client = _Client(200)

        with pytest.raises(InvalidProviderKey):
            validate_openrouter_key(bad, client)

        assert client.calls == [], "no point asking OpenRouter about that"
