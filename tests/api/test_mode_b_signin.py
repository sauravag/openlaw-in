"""Mode B: sign in to ask, and a one-time allowance of free questions.

Mode B is the public deployment. A visitor who has not signed in gets the
landing page and nothing that costs money -- no question, no upload. A
signed-in user gets a fixed number of free questions, once, on the
operator's key; after that they bring their own key.

Two properties of the old quota refusal are kept on purpose and pinned here,
because both are easy to lose in a redesign:

- A refusal still runs the free, regex crisis check and carries helplines.
  Somebody in danger who has not signed up must be pointed at help, not at a
  sign-up form.
- A refusal never promises a reset date it cannot keep. A lifetime allowance
  does not come back next month, so it must not say it will.
"""

from __future__ import annotations

from pathlib import Path

from openlaw.config import Settings
from tests.api.conftest import api_settings, bearer, build_client, upload

DANGER = "my husband beats me"


def _mode_b(tmp_path: Path, **overrides: object) -> Settings:
    # The production defaults for Mode B, not the fixture's opt-outs.
    return api_settings(
        tmp_path, require_signin=True, quota_period="lifetime", **overrides
    )


class TestSignedOutVisitors:
    def test_cannot_ask(self, tmp_path: Path) -> None:
        client = build_client(tmp_path, _mode_b(tmp_path))

        response = client.post("/ask", json={"question": "what is bail?"})

        assert response.status_code == 401
        body = response.json()
        assert body["signup_required"] is True

    def test_are_given_the_signup_link_when_one_is_configured(
        self, tmp_path: Path
    ) -> None:
        client = build_client(
            tmp_path, _mode_b(tmp_path, signup_url="https://openlaw.in/signup")
        )

        response = client.post("/ask", json={"question": "what is bail?"})

        assert response.json()["signup_url"] == "https://openlaw.in/signup"

    def test_are_still_pointed_at_help_when_in_danger(self, tmp_path: Path) -> None:
        """The refusal runs the free crisis check before refusing."""
        client = build_client(tmp_path, _mode_b(tmp_path))

        response = client.post("/ask", json={"question": DANGER})

        assert response.status_code == 401
        assert response.json()["crisis_response"] is not None
        assert "181" in response.json()["crisis_response"]
        assert response.json()["helplines"], "tap-to-call data, not just prose"

    def test_cannot_upload(self, tmp_path: Path) -> None:
        # An upload costs storage and, for a scan, OCR -- and is no use to
        # somebody who cannot then ask about it.
        client = build_client(tmp_path, _mode_b(tmp_path))

        response = upload(client)

        assert response.status_code == 401
        assert response.json()["signup_required"] is True

    def test_a_bad_token_is_treated_as_signed_out(self, tmp_path: Path) -> None:
        client = build_client(tmp_path, _mode_b(tmp_path))

        response = client.post(
            "/ask",
            json={"question": "what is bail?"},
            headers={"Authorization": "Bearer not-a-real-token"},
        )

        assert response.status_code == 401


class TestSignedInUsers:
    def test_can_ask(self, tmp_path: Path) -> None:
        client = build_client(tmp_path, _mode_b(tmp_path))

        response = client.post(
            "/ask", json={"question": "what is bail?"}, headers=bearer()
        )

        assert response.status_code == 200, response.json()

    def test_can_upload(self, tmp_path: Path) -> None:
        client = build_client(tmp_path, _mode_b(tmp_path))

        assert upload(client, headers=bearer()).status_code == 201

    def test_get_exactly_the_configured_number_of_free_questions(
        self, tmp_path: Path
    ) -> None:
        client = build_client(tmp_path, _mode_b(tmp_path, free_questions=3))

        statuses = [
            client.post("/ask", json={"question": "q"}, headers=bearer()).status_code
            for _ in range(4)
        ]

        assert statuses == [200, 200, 200, 429]

    def test_an_exhausted_lifetime_allowance_promises_no_reset_date(
        self, tmp_path: Path
    ) -> None:
        client = build_client(tmp_path, _mode_b(tmp_path, free_questions=1))
        client.post("/ask", json={"question": "q"}, headers=bearer())

        refused = client.post("/ask", json={"question": "q"}, headers=bearer())

        assert refused.status_code == 429
        assert refused.json()["quota_reset_at"] is None
        assert "Retry-After" not in refused.headers

    def test_the_allowance_is_per_user(self, tmp_path: Path) -> None:
        client = build_client(tmp_path, _mode_b(tmp_path, free_questions=1))
        client.post(
            "/ask", json={"question": "q"}, headers=bearer("user-a", "a@example.com")
        )

        other = client.post(
            "/ask", json={"question": "q"}, headers=bearer("user-b", "b@example.com")
        )

        assert other.status_code == 200


class TestDefaults:
    def test_signing_in_is_required_whenever_sign_in_exists(self) -> None:
        base = {"vaquill_root": "/tmp/v", "kanoongpt_root": "/tmp/k"}
        assert Settings(**base, auth_enabled=True, supabase_jwt_secret="x" * 32).require_signin is True
        assert Settings(**base, auth_enabled=False).require_signin is False

    def test_the_free_allowance_is_ten_questions_once(self) -> None:
        settings = Settings(vaquill_root="/tmp/v", kanoongpt_root="/tmp/k")
        assert settings.free_questions == 10
        assert settings.quota_period == "lifetime"
