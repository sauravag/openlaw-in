"""A Mode B user's own OpenRouter key: validate, store, load, forget.

Past their free questions, a user's questions are billed to a key they
supply, so that the operator pays nothing for them. This module is the only
place that key is handled in the clear, and it keeps to three rules:

1. **Encrypted at rest**, with the documents keyring, bound to the user and
   the purpose (see `openlaw.db.models.UserProviderKey`).
2. **Never returned.** `provider_key_status` reports whether a key exists
   and its last four characters; nothing else in the API sees more.
3. **Never logged.** No log line here carries the key, its ciphertext, or an
   exception message that might echo it -- only an error's type.

Validation asks OpenRouter itself (`GET /api/v1/key`) whether the key is
live, because a format check alone would accept a revoked key and the person
would learn otherwise only when their first question failed. The host is
fixed, so this is not a user-controlled fetch.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any, NamedTuple, Protocol

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from openlaw.config import Settings
from openlaw.db.models import UserProviderKey
from openlaw.documents.crypto import (
    DocumentKeyError,
    decrypt,
    encrypt,
    load_key,
    load_keyring,
)

logger = logging.getLogger(__name__)

#: OpenRouter's own "is this key live?" endpoint. Fixed, never configurable,
#: so validating a key cannot be turned into a request to anywhere else.
OPENROUTER_KEY_URL = "https://openrouter.ai/api/v1/key"

#: Every OpenRouter key begins with this. Checked before any network call so
#: an obviously wrong paste is refused instantly and never sent anywhere.
OPENROUTER_KEY_PREFIX = "sk-or-"

#: Real keys are far longer; anything this short is a truncated paste.
MIN_KEY_LENGTH = 32

#: How long to wait for OpenRouter before reporting "could not check".
VALIDATION_TIMEOUT_SECONDS = 10.0


class StoredKey(NamedTuple):
    """A user's decrypted key and what their adapter needs to use it."""

    api_key: str
    model: str
    supports_reasoning: bool


class InvalidProviderKey(ValueError):
    """The key is malformed, or OpenRouter says it is not a live key."""


class KeyValidationUnavailable(RuntimeError):
    """OpenRouter could not be asked. Says nothing about the key itself."""


class _HttpClient(Protocol):
    def get(self, url: str, headers: dict[str, str], timeout: float) -> Any: ...


def _associated_id(user_id: str) -> str:
    # Purpose-prefixed, so this ciphertext and a document's can never be
    # swapped for one another even under the same keyring.
    return f"openrouter-key:{user_id}"


def validate_openrouter_key(api_key: str, client: _HttpClient) -> None:
    """Raise unless OpenRouter accepts `api_key` as a live key.

    Distinguishes "the key is wrong" from "we could not check": telling
    somebody their key is invalid because OpenRouter was briefly down would
    send them off to regenerate a perfectly good key.
    """
    candidate = (api_key or "").strip()
    if not candidate.startswith(OPENROUTER_KEY_PREFIX) or len(candidate) < MIN_KEY_LENGTH:
        raise InvalidProviderKey("that does not look like an OpenRouter key")

    try:
        response = client.get(
            OPENROUTER_KEY_URL,
            headers={"Authorization": f"Bearer {candidate}"},
            timeout=VALIDATION_TIMEOUT_SECONDS,
        )
    except Exception as error:  # noqa: BLE001 -- any transport failure is "could not check"
        logger.warning("openrouter key check unreachable. error_type=%s", type(error).__name__)
        raise KeyValidationUnavailable("could not reach OpenRouter") from None

    if response.status_code in (401, 403):
        raise InvalidProviderKey("OpenRouter did not accept that key")
    if response.status_code != 200:
        logger.warning("openrouter key check failed. status=%d", response.status_code)
        raise KeyValidationUnavailable("OpenRouter could not check the key")


def save_provider_key(
    session: Session,
    user_id: str,
    api_key: str,
    model: str,
    settings: Settings,
    supports_reasoning: bool = True,
) -> None:
    """Encrypt and store `api_key` and `model` for `user_id`, replacing any.

    Assumes the caller validated the key; this stores, it does not judge.
    """
    plaintext = api_key.strip()
    ciphertext, nonce, key_id = encrypt(
        plaintext, load_key(settings), _associated_id(user_id)
    )
    row = session.get(UserProviderKey, user_id)
    if row is None:
        row = UserProviderKey(user_id=user_id)
        session.add(row)
    row.ciphertext = ciphertext
    row.nonce = nonce
    row.key_id = key_id
    row.key_hint = plaintext[-4:]
    row.model = model
    row.supports_reasoning = supports_reasoning
    row.updated_at = datetime.now(UTC)
    session.commit()


def load_provider_key(
    session: Session, user_id: str, settings: Settings
) -> StoredKey | None:
    """Return `user_id`'s decrypted key, model and model capability, or None.

    None also when the row exists but will not decrypt -- a key rotated out
    of the keyring, or a row that does not belong to this user. Either way
    there is no usable key, and the caller asks the person to add one again
    rather than failing their question with a decryption error.
    """
    row = session.get(UserProviderKey, user_id)
    if row is None:
        return None
    try:
        api_key = decrypt(
            row.ciphertext, row.nonce, load_keyring(settings),
            _associated_id(user_id), row.key_id,
        )
    except DocumentKeyError:
        logger.warning("stored provider key would not decrypt; treating as absent")
        return None
    return StoredKey(api_key, row.model, row.supports_reasoning)


def provider_key_status(session: Session, user_id: str) -> dict[str, Any]:
    """What the settings page may know: whether a key exists, and its hint."""
    row = session.get(UserProviderKey, user_id)
    if row is None:
        return {"has_key": False, "key_hint": None, "model": None}
    return {"has_key": True, "key_hint": row.key_hint, "model": row.model}


def delete_provider_key(session: Session, user_id: str) -> None:
    """Forget `user_id`'s key. Idempotent."""
    session.execute(delete(UserProviderKey).where(UserProviderKey.user_id == user_id))
    session.commit()
