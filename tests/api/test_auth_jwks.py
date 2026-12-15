"""Tokens signed with Supabase's asymmetric keys (ES256/RS256), verified via JWKS.

Supabase now signs session tokens with asymmetric keys; new cloud projects and
the local CLI both do. The API accepted only HS256, so every signed-in request
was rejected (found bringing Mode B up against a local Supabase, 2026-12-15).

The security property that must survive: the algorithm is never trusted from
the token. HS256 is verified only with the shared secret; ES256/RS256 only
with a public key from the configured JWKS, matched by key id.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from openlaw.api.auth import AuthError, decode_token, jwks_url

SECRET = "s" * 40
EC_KEY = ec.generate_private_key(ec.SECP256R1())
RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _claims(**overrides: Any) -> dict[str, Any]:
    claims = {"sub": "user-1", "email": "person@example.com", "aud": "authenticated",
              "role": "authenticated", "exp": int(time.time()) + 600}
    claims.update(overrides)
    return {k: v for k, v in claims.items() if v is not None}


class _Keys:
    """A stand-in JWKS client: knows one public key under one key id."""

    def __init__(self, public_key: Any, kid: str = "kid-1") -> None:
        self.public_key, self.kid = public_key, kid
        self.calls = 0

    def get_signing_key_from_jwt(self, token: str) -> Any:
        self.calls += 1
        if jwt.get_unverified_header(token).get("kid") != self.kid:
            raise jwt.PyJWKClientError("unknown kid")
        return type("SigningKey", (), {"key": self.public_key})()


def _es256(**claims: Any) -> str:
    return jwt.encode(_claims(**claims), EC_KEY, algorithm="ES256", headers={"kid": "kid-1"})


class TestAsymmetric:
    def test_an_es256_session_token_is_accepted(self) -> None:
        user = decode_token(_es256(), SECRET, _Keys(EC_KEY.public_key()))
        assert (user.user_id, user.email) == ("user-1", "person@example.com")

    def test_an_rs256_session_token_is_accepted(self) -> None:
        token = jwt.encode(_claims(), RSA_KEY, algorithm="RS256", headers={"kid": "kid-1"})
        assert decode_token(token, SECRET, _Keys(RSA_KEY.public_key())).user_id == "user-1"

    def test_an_unknown_key_id_is_refused(self) -> None:
        token = jwt.encode(_claims(), EC_KEY, algorithm="ES256", headers={"kid": "someone-else"})
        with pytest.raises(AuthError):
            decode_token(token, SECRET, _Keys(EC_KEY.public_key()))

    def test_a_token_signed_by_another_key_under_a_known_kid_is_refused(self) -> None:
        forger = ec.generate_private_key(ec.SECP256R1())
        token = jwt.encode(_claims(), forger, algorithm="ES256", headers={"kid": "kid-1"})
        with pytest.raises(AuthError):
            decode_token(token, SECRET, _Keys(EC_KEY.public_key()))

    def test_without_a_jwks_an_asymmetric_token_is_refused(self) -> None:
        with pytest.raises(AuthError):
            decode_token(_es256(), SECRET, None)

    @pytest.mark.parametrize("overrides", [{"aud": "anon"}, {"role": "anon"}, {"exp": None}, {"exp": int(time.time()) - 10}])
    def test_the_same_claim_checks_apply(self, overrides: dict) -> None:
        with pytest.raises(AuthError):
            decode_token(_es256(**overrides), SECRET, _Keys(EC_KEY.public_key()))

    def test_an_unreachable_jwks_fails_closed(self) -> None:
        class _Down:
            def get_signing_key_from_jwt(self, token: str) -> Any:
                raise jwt.PyJWKClientConnectionError("connection refused")

        with pytest.raises(AuthError):
            decode_token(_es256(), SECRET, _Down())


class TestAlgorithmIsNeverTakenFromTheToken:
    def test_hs256_forged_with_the_public_key_as_secret_is_refused(self) -> None:
        """The classic confusion attack: sign HS256 with the (public) verifying key."""
        public_pem = EC_KEY.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        # PyJWT refuses to HMAC with a PEM key, so the forgery is built by hand.
        b64 = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
        signing_input = f"{b64(json.dumps({'alg': 'HS256', 'typ': 'JWT', 'kid': 'kid-1'}).encode())}.{b64(json.dumps(_claims()).encode())}"
        forged = signing_input + "." + b64(hmac.new(public_pem, signing_input.encode(), hashlib.sha256).digest())

        keys = _Keys(EC_KEY.public_key())
        with pytest.raises(AuthError):
            decode_token(forged, SECRET, keys)
        assert keys.calls == 0, "an HS256 token never consults the JWKS"

    def test_alg_none_is_refused(self) -> None:
        token = jwt.encode(_claims(), None, algorithm="none")
        with pytest.raises(AuthError):
            decode_token(token, SECRET, _Keys(EC_KEY.public_key()))

    def test_the_hs256_path_is_unchanged(self) -> None:
        token = jwt.encode(_claims(), SECRET, algorithm="HS256")
        assert decode_token(token, SECRET, None).user_id == "user-1"


class TestJwksUrl:
    def test_it_is_built_only_from_configuration(self) -> None:
        assert jwks_url("https://abcd.supabase.co/") == "https://abcd.supabase.co/auth/v1/.well-known/jwks.json"

    @pytest.mark.parametrize("url", ["http://localhost:55321", "http://127.0.0.1:55321", "http://host.docker.internal:55321"])
    def test_plain_http_only_to_this_machine(self, url: str) -> None:
        assert jwks_url(url) == f"{url}/auth/v1/.well-known/jwks.json"

    @pytest.mark.parametrize("url", ["http://abcd.supabase.co", "http://host.docker.internal.evil.example", "ftp://x", "", None])
    def test_anything_else_gives_no_jwks(self, url: str | None) -> None:
        assert jwks_url(url) is None


class TestNoOutboundAmplification:
    """Tokens carrying random key ids must not become one JWKS request each.

    Raised by automated security review; measured live at 50 tokens -> 1
    fetch. Pinned here so a PyJWT upgrade cannot change it silently."""

    def test_unknown_key_ids_trigger_at_most_one_refresh_per_cooldown(self, monkeypatch) -> None:
        import uuid

        from openlaw.api import auth

        auth._jwks_client.cache_clear()
        client = auth._jwks_client("https://example.supabase.co/auth/v1/.well-known/jwks.json")
        jwk = {**json.loads(jwt.algorithms.ECAlgorithm.to_jwk(EC_KEY.public_key())), "kid": "kid-1", "alg": "ES256", "use": "sig"}
        fetches: list[int] = []

        def fetch_data() -> dict[str, Any]:
            fetches.append(1)
            return {"keys": [jwk]}

        monkeypatch.setattr(client, "fetch_data", fetch_data)

        for _ in range(50):
            token = jwt.encode(_claims(), EC_KEY, algorithm="ES256", headers={"kid": str(uuid.uuid4())})
            with pytest.raises(AuthError):
                decode_token(token, SECRET, client)

        assert len(fetches) <= 2, f"{len(fetches)} JWKS fetches for 50 unknown key ids"
        # The real key still verifies from the cached set, without another fetch.
        before = len(fetches)
        assert decode_token(_es256(), SECRET, client).user_id == "user-1"
        assert len(fetches) == before
        auth._jwks_client.cache_clear()
