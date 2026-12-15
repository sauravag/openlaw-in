"""Supabase JWT verification.

Supabase handles email and Google OAuth, so no password ever reaches this
service. We verify the token it issues and record only the subject and email
-- see `openlaw.db.models.User` for why nothing else is ever persisted about
a signed-in person. An unverifiable token is treated as anonymous, never as
trusted: `decode_token` raises on anything it cannot fully verify, and it is
the caller's job (see `openlaw.api.routes`, Task 4) to fall back to the
anonymous allowance rather than let a rejected token through.

Security notes, since this module is the entire trust boundary between an
HTTP request and a database write:

- **Two kinds of key, never mixed.** Supabase signs session tokens with an
  asymmetric key (ES256, or RS256) on current projects and the local CLI, and
  with the shared HS256 secret on older ones. The token's `alg` header picks
  WHICH verification runs, but only from a fixed list, and each kind is bound
  to its own key: HS256 only with `OPENLAW_SUPABASE_JWT_SECRET`, ES256/RS256
  only with a public key from the configured project's JWKS, matched by key
  id. So an HS256 token "signed" with the public key, the classic
  confusion attack, is checked against the secret and fails. The JWKS
  address comes only from `OPENLAW_SUPABASE_URL`, never from the token.
- Within each kind, `algorithms=[...]` is passed explicitly and is never derived from the
  token itself. This is what defeats the classic JWT "algorithm confusion"
  attack, where a token forged with `{"alg": "none"}` (or with an
  attacker-controlled algorithm) is presented for verification -- without a
  pinned algorithm list, some verifiers would honour whatever the token
  claims and skip signature checking entirely.
- `exp`, `sub`, `aud` and `role` are all in `options={"require": [...]}`, not
  merely checked if present. PyJWT only *verifies* `exp` when the claim exists in
  the payload -- a token that omits it outright is otherwise treated as
  never expiring. That matters here specifically because a real, legitimately
  issued token can end up cached in a browser or a shared/cybercafe-device
  proxy, which is an ordinary setting for the people this product serves;
  requiring `exp` closes that window regardless of how the token got there.
- `audience="authenticated"` is verified, not skipped. Supabase signs its
  public `anon` API key with this same project JWT secret, and that key is
  shipped into every frontend by design -- it is not a secret. Before this
  check, such a key was only rejected by accident, because it happens to
  omit `sub`/`email`. Verifying `aud == "authenticated"` (the claim Supabase
  puts on real user session tokens, and never on the anon/service keys)
  makes that rejection a guarantee rather than a coincidence.
- `role` is checked against `"authenticated"` too, alongside `aud`. `aud`
  alone is the primary defense against the anon/service-role keys above;
  this is a second, independent claim carrying the same distinction, kept
  cheap and separate so a token that is ever issued (by misconfiguration or
  a future Supabase change) with `aud: authenticated` but a non-user `role`
  still fails.
- The signing secret itself is length-checked (`_MIN_SECRET_LENGTH`, 32
  bytes -- the minimum PyJWT itself warns is recommended for HS256 per RFC
  7518 Section 3.2) and must be non-empty. Both make `decode_token` fail
  closed on its own if it is ever invoked with a weak or missing secret,
  rather than depending on every future caller to have checked first.
- `AuthenticatedUser.email` is `EmailStr`, not a bare `str`: a syntactically
  invalid "email" claim is rejected here, at the boundary, rather than
  reaching `openlaw.db.models.User.email` -- see the project's own rule that
  external input is validated at the boundary, never trusted downstream.
- Identity is bound to the token's `sub` (the Supabase subject), never to
  its `email` -- see `upsert_user`'s docstring for why matching on email
  alone was unsafe.
- Email is folded to lowercase before it is ever stored or compared
  (`_normalize_email`). `EmailStr` only lowercases the domain half of an
  address, not the local part, so without this "Victim@x.com" and
  "victim@x.com" would be two distinct rows -- harmless today (each still
  gets its own account, nothing is inherited), but it silently breaks the
  "one email, one person" assumption that any future email-keyed feature
  would reasonably make.
- `AuthError.__str__` is always the same fixed, uninformative string. The
  real reason lives in `.detail`, for a caller that wants to log it
  server-side, but is never meant to reach an HTTP client: a caller that
  does `detail=str(error)` (as planned for the `/ask` endpoint) cannot leak
  PyJWT internals, claim contents, or "no signing secret configured" to
  someone who is, by definition, not yet authenticated.
- Nothing in this module logs a token, a secret, or a full email address.
  Keep it that way in anything built on top of it.
"""

from functools import lru_cache
from typing import Any, Protocol
from urllib.parse import urlparse

import jwt
from pydantic import BaseModel, ConfigDict, EmailStr, ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from openlaw.db.models import DeletedAccount, User

_BEARER_PREFIX = "bearer "
_SYMMETRIC_ALGORITHM = "HS256"
#: Asymmetric algorithms Supabase signs session tokens with.
_ASYMMETRIC_ALGORITHMS = frozenset({"ES256", "RS256"})
#: Where a Supabase project publishes its public signing keys.
_JWKS_PATH = "/auth/v1/.well-known/jwks.json"
#: Hosts a JWKS may be fetched from over plain http: this machine only, as the
#: web client allows (`web/lib/auth/gotrue.ts`). Exact names, so a look-alike
#: public host is refused.
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "host.docker.internal"})
_JWKS_TIMEOUT_SECONDS = 5
_JWKS_CACHE_SECONDS = 600
#: After a refresh, an unknown key id is rejected at once rather than
#: refetched until this has passed -- so tokens with random key ids cannot
#: turn into one outbound request each (measured: 50 such tokens, 1 fetch).
_JWKS_REFRESH_COOLDOWN_SECONDS = 30
_REQUIRED_CLAIMS = ["exp", "sub", "aud", "role"]
_REQUIRED_AUDIENCE = "authenticated"
_REQUIRED_ROLE = "authenticated"
# RFC 7518 Section 3.2's recommended minimum HMAC key length for SHA-256 --
# also what PyJWT itself warns about (InsecureKeyLengthWarning) below this.
_MIN_SECRET_LENGTH = 32

_GENERIC_AUTH_FAILURE_MESSAGE = "authentication failed"


class AuthError(Exception):
    """Raised when a token is missing, malformed, or fails verification.

    `str(error)` is always `_GENERIC_AUTH_FAILURE_MESSAGE`, deliberately --
    see the module docstring's note on why the specific reason must never
    reach an HTTP client. That reason is still available, for server-side
    logs only, as `.detail`.
    """

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(_GENERIC_AUTH_FAILURE_MESSAGE)


class AuthenticatedUser(BaseModel):
    """The identity carried by a verified token."""

    model_config = ConfigDict(frozen=True)

    user_id: str
    email: EmailStr


def extract_bearer(header: str | None) -> str | None:
    """Return the token from an `Authorization` header, or None."""
    if not header or not header.lower().startswith(_BEARER_PREFIX):
        return None
    return header[len(_BEARER_PREFIX) :].strip() or None


def _normalize_email(email: str) -> str:
    """Fold `email` to a single canonical form for storage and comparison.

    `EmailStr` validates shape but only lowercases the domain half of an
    address -- lowercasing the whole thing here is what actually makes
    "Victim@x.com" and "victim@x.com" the same identity. Called both here
    (the token boundary) and again in `upsert_user` (the persistence
    boundary), so the guarantee holds even for an `AuthenticatedUser` built
    directly rather than via `decode_token`.
    """
    return email.strip().lower()


class SigningKeys(Protocol):
    """The slice of `jwt.PyJWKClient` used here: a public key for a token's `kid`."""

    def get_signing_key_from_jwt(self, token: str) -> Any: ...


def _verify(token: str, key: Any, algorithm: str) -> dict:
    try:
        return jwt.decode(
            token,
            key,
            algorithms=[algorithm],
            audience=_REQUIRED_AUDIENCE,
            options={"require": _REQUIRED_CLAIMS},
        )
    except jwt.PyJWTError as error:
        raise AuthError(f"token verification failed: {error}") from error


def _decode_claims(token: str, secret: str, signing_keys: SigningKeys | None) -> dict:
    """Verify `token`'s signature, algorithm, audience and required claims.

    Raises AuthError on any failure. Does not yet look at `sub`/`email`/
    `role` individually -- that is `decode_token`'s job, since only the
    caller knows what an empty-but-present claim should mean.
    """
    try:
        algorithm = jwt.get_unverified_header(token).get("alg")
    except jwt.PyJWTError as error:
        raise AuthError(f"malformed token: {error}") from error

    if algorithm == _SYMMETRIC_ALGORITHM:
        if not secret:
            raise AuthError("no signing secret configured")
        if len(secret) < _MIN_SECRET_LENGTH:
            raise AuthError(f"signing secret shorter than {_MIN_SECRET_LENGTH} bytes")
        return _verify(token, secret, _SYMMETRIC_ALGORITHM)

    if algorithm in _ASYMMETRIC_ALGORITHMS:
        if signing_keys is None:
            raise AuthError("asymmetric token but no JWKS configured")
        try:
            key = signing_keys.get_signing_key_from_jwt(token).key
        except (jwt.PyJWTError, OSError, ValueError) as error:
            # Unknown key id, unreachable JWKS, malformed key set: fail closed.
            raise AuthError(f"no verifying key: {type(error).__name__}") from error
        return _verify(token, key, algorithm)

    raise AuthError("unsupported token algorithm")


def jwks_url(supabase_url: str | None) -> str | None:
    """The configured project's JWKS address, or None if it cannot be trusted.

    https, or plain http to this machine only (a local Supabase).
    """
    base = (supabase_url or "").strip().rstrip("/")
    if not base:
        return None
    parsed = urlparse(base)
    if parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname in _LOCAL_HOSTS):
        return base + _JWKS_PATH
    return None


@lru_cache(maxsize=4)
def _jwks_client(url: str) -> jwt.PyJWKClient:
    """One cached key client per JWKS address.

    Keys are fetched once and kept for `_JWKS_CACHE_SECONDS`. An unknown key
    id triggers at most one refresh per `_JWKS_REFRESH_COOLDOWN_SECONDS`; in
    between it is rejected without a request. Set explicitly rather than left
    to PyJWT's default, and pinned by test, so a library upgrade cannot
    quietly reopen outbound-request amplification.
    """
    return jwt.PyJWKClient(
        url,
        cache_keys=True,
        lifespan=_JWKS_CACHE_SECONDS,
        timeout=_JWKS_TIMEOUT_SECONDS,
        cooldown_duration=_JWKS_REFRESH_COOLDOWN_SECONDS,
    )


def verify_token(token: str, settings: Any) -> AuthenticatedUser:
    """Verify a request's token against the configured Supabase project.

    The one entry point the routes use: it supplies both kinds of key from
    configuration, so no route can pass the wrong one.
    """
    url = jwks_url(settings.supabase_url)
    return decode_token(token, settings.supabase_jwt_secret or "", _jwks_client(url) if url else None)


def decode_token(
    token: str, secret: str, signing_keys: SigningKeys | None = None
) -> AuthenticatedUser:
    """Verify `token` and return the identity it carries.

    Raises AuthError on any failure: a missing, empty or too-short secret; a
    bad signature; a malformed token; an expired token; a token whose
    audience is not "authenticated" (which excludes Supabase's public anon
    key, signed with this same secret) or whose role is not "authenticated"
    (a second, independent check against the same class of non-user token);
    a token missing the subject, audience, role or email claims this
    service relies on; or an email claim that is not a syntactically valid
    email address.
    """
    payload = _decode_claims(token, secret, signing_keys)

    subject = payload.get("sub")
    email = payload.get("email")
    role = payload.get("role")
    if not subject or not email:
        raise AuthError("token is missing a subject or email claim")
    if role != _REQUIRED_ROLE:
        raise AuthError("token role is not authenticated")

    try:
        return AuthenticatedUser(
            user_id=str(subject), email=_normalize_email(str(email))
        )
    except ValidationError as error:
        raise AuthError("token email claim is not a valid email address") from error


def _email_owned_by_another_subject(
    session: Session, email: str, subject: str
) -> bool:
    """True if `email` already belongs to a user whose id is not `subject`."""
    conflict = (
        session.query(User)
        .filter(User.email == email, User.id != subject)
        .one_or_none()
    )
    return conflict is not None


def upsert_user(session: Session, identity: AuthenticatedUser) -> User:
    """Return the stored user for `identity`, creating it on first sign-in.

    Users are identified by the Supabase subject (`identity.user_id`), never
    by email. Matching on email alone -- the brief's original shape -- let a
    *different* Supabase identity that later controls the same email address
    (an email change on Supabase's side, or an unrelated person receiving a
    recycled mailbox; `users` rows are removed only by an explicit account
    erasure (`openlaw.accounts.delete`), so an old email stays
    claimed otherwise) silently inherit an existing account: its id, and
    therefore every `Conversation` row already bound to that id. For a
    legal-aid product this is not a hypothetical -- it is one plausible path
    from "person disclosed a family situation" to "the person who now
    controls their mailbox reads the transcript."

    Raises AuthError, instead of silently returning a foreign row, when the
    token's email already belongs to a different subject. This can happen
    both when creating a brand-new row and when an already-known subject's
    email has changed on Supabase's side to collide with someone else's --
    both are handled the same way here.

    No schema migration is needed for this: `users.id` was already being set
    to `identity.user_id` on creation (see the brief's original code), so
    every row already carries the correct Supabase subject as its primary
    key today. The only defect was the *lookup* matching on email instead of
    id. A deployment that had already accepted real sign-ins under the old
    logic would need to audit for duplicate/foreign email claims before
    upgrading, since two different Supabase subjects could already be
    sharing one row's id under the old behaviour -- not applicable here,
    since this project holds no production data yet.

    Email is re-normalized here (see `_normalize_email`) rather than trusted
    from `identity.email` as-is, so the "one email, one person" guarantee
    holds even for an `AuthenticatedUser` constructed directly instead of
    via `decode_token`.
    """
    email = _normalize_email(identity.email)
    if _email_owned_by_another_subject(session, email, identity.user_id):
        raise AuthError("email is registered to a different account")

    user = session.get(User, identity.user_id)
    if user is not None:
        if user.email != email:
            user.email = email
            _flush_or_deny(session)
        return user

    if _account_was_deleted(session, identity.user_id):
        raise AuthError("this account was deleted")

    user = User(id=identity.user_id, email=email)
    session.add(user)
    _flush_or_deny(session)
    return user


def _account_was_deleted(session: Session, user_id: str) -> bool:
    """Whether `user_id` erased its account and must not be recreated.

    Checked only on the CREATE path. An existing row is returned as before,
    so this costs a query exactly once per genuinely-new subject and never
    on an ordinary request by a signed-in person.
    """
    return (
        session.get(DeletedAccount, user_id) is not None
    )


def _flush_or_deny(session: Session) -> None:
    """Flush `session`, converting a uniqueness race into an AuthError.

    The pre-check in `upsert_user` is not atomic with this write: two
    concurrent sign-ins for the same email under different subjects could
    both pass the check before either commits. The `unique=True` constraint
    on `User.email` is the real backstop; this only turns its violation into
    the same denial the pre-check would have given, instead of an
    unhandled database error.

    Side effect a future caller must know about: `session.rollback()` on an
    IntegrityError discards *every* pending change in `session`, not just
    this upsert -- SQLAlchemy rolls back the whole transaction, because a
    failed flush leaves the session's state ambiguous with respect to what
    the database actually holds. That is harmless today, since
    authentication runs before anything else and the request aborts on
    AuthError regardless. It stops being harmless the moment a caller (a
    likely shape for the `/ask` endpoint, Task 4) stages other work -- a
    quota increment, a message insert -- on the *same* session before
    calling `upsert_user`: an email collision here would silently discard
    that other work too. Call `upsert_user` on a session that holds nothing
    else pending, or commit/flush prior work before calling it.
    """
    try:
        session.flush()
    except IntegrityError as error:
        session.rollback()
        raise AuthError("email is registered to a different account") from error
