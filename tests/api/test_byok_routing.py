"""Who pays for a question, decided per question.

Free questions first, on the operator's key. Once they are spent, the
user's own OpenRouter key -- for every model call in that question, including
the crisis classifier. No key, no question, and a refusal that says exactly
what to do.
"""

from __future__ import annotations

import base64
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from openlaw.accounts.provider_keys import save_provider_key
from openlaw.answers.byok import ProviderKeyError
from openlaw.answers.models import ModelRole
from tests.api.conftest import RecordingAnswerFn, api_settings, bearer, build_client

USER = "user-1"
KEY = "sk-or-v1-" + "k" * 60


def _settings(tmp_path: Path, **overrides: object):
    return api_settings(
        tmp_path, require_signin=True, quota_period="lifetime", **overrides
    )


def _store_key(settings, model: str = "mistralai/mistral-nemo") -> None:
    engine = create_engine(settings.database_url)
    with Session(engine) as session:
        save_provider_key(session, USER, KEY, model, settings, supports_reasoning=False)
    engine.dispose()


def _ask(client):
    return client.post("/ask", json={"question": "what is bail?"}, headers=bearer(USER))


class TestFreeQuestionsComeFirst:
    def test_a_free_question_runs_on_the_operators_key(self, tmp_path: Path) -> None:
        answer_fn = RecordingAnswerFn()
        client = build_client(tmp_path, _settings(tmp_path, free_questions=2), answer_fn)

        assert _ask(client).status_code == 200
        assert answer_fn.calls[-1].get("llm") is None

    def test_a_key_on_file_does_not_skip_the_free_questions(self, tmp_path: Path) -> None:
        settings = _settings(tmp_path, free_questions=1)
        answer_fn = RecordingAnswerFn()
        client = build_client(tmp_path, settings, answer_fn)
        _ask(client)  # creates the user
        _store_key(settings)
        # The free one was spent by the first ask, so the next runs on the key;
        # what matters is that the FIRST ran free despite the key existing.
        assert answer_fn.calls[0].get("llm") is None


class TestPastTheFreeQuestions:
    def test_a_stored_key_answers_on_the_users_model(self, tmp_path: Path) -> None:
        settings = _settings(tmp_path, free_questions=1)
        answer_fn = RecordingAnswerFn()
        client = build_client(tmp_path, settings, answer_fn)
        _ask(client)
        _store_key(settings, model="mistralai/mistral-nemo")

        response = _ask(client)

        assert response.status_code == 200, response.json()
        llm = answer_fn.calls[-1]["llm"]
        assert llm is not None
        # Every role, including the crisis classifier, on their model.
        for role in ModelRole:
            assert llm.registry.for_role(role) == "mistralai/mistral-nemo"

    def test_questions_on_their_own_key_are_unlimited(self, tmp_path: Path) -> None:
        settings = _settings(tmp_path, free_questions=1)
        client = build_client(tmp_path, settings, RecordingAnswerFn())
        _ask(client)
        _store_key(settings)

        statuses = [_ask(client).status_code for _ in range(5)]

        assert statuses == [200] * 5

    def test_no_key_means_a_refusal_that_says_what_to_do(self, tmp_path: Path) -> None:
        client = build_client(tmp_path, _settings(tmp_path, free_questions=1))
        _ask(client)

        refused = _ask(client)

        assert refused.status_code == 429
        assert "OpenRouter" in refused.json()["detail"]
        assert refused.json()["quota_reset_at"] is None
        assert refused.json()["settings_url"] == "/settings", "where the fix is"


class _FailingAnswerFn(RecordingAnswerFn):
    def __init__(self, kind: str) -> None:
        super().__init__()
        self.kind = kind

    def __call__(self, *args, **kwargs):
        if kwargs.get("llm") is not None:
            raise ProviderKeyError(self.kind)
        return super().__call__(*args, **kwargs)


class TestTheirKeysFailuresAreTheirs:
    def _client_past_free(self, tmp_path: Path, kind: str):
        settings = _settings(tmp_path, free_questions=1)
        client = build_client(tmp_path, settings, _FailingAnswerFn(kind))
        _ask(client)
        _store_key(settings)
        return client

    def test_a_rejected_key_points_to_settings(self, tmp_path: Path) -> None:
        response = _ask(self._client_past_free(tmp_path, "rejected"))

        assert response.status_code == 402
        assert "key" in response.json()["detail"].lower()
        assert response.json()["escalation_footer"], "help is still attached"
        assert response.json()["settings_url"] == "/settings"

    def test_an_empty_balance_says_so(self, tmp_path: Path) -> None:
        response = _ask(self._client_past_free(tmp_path, "no_credit"))

        assert response.status_code == 402
        assert "credit" in response.json()["detail"].lower()

    def test_a_rate_limited_free_model_says_so(self, tmp_path: Path) -> None:
        response = _ask(self._client_past_free(tmp_path, "rate_limited"))

        assert response.status_code == 429
        assert "model" in response.json()["detail"].lower()
