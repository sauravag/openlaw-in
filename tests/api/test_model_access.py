"""The settings surface: how many free questions are left, and the user's key.

The key arrives once, in a PUT, and never comes back out. Everything that
leaves the server reports only that a key exists and its last four
characters -- enough for a person to recognise their own key, nothing a
leaked response could use.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import openlaw.api.account_keys as account_keys
from openlaw.accounts.model_catalogue import CatalogueModel, CatalogueUnavailable
from openlaw.accounts.provider_keys import InvalidProviderKey, KeyValidationUnavailable
from tests.api.conftest import api_settings, bearer, build_client

KEY = "sk-or-v1-" + "s" * 56 + "7e21"
NEMO = CatalogueModel(
    id="mistralai/mistral-nemo", name="Mistral Nemo", prompt_per_million=0.03,
    completion_per_million=0.03, context_length=131_072, supports_reasoning=False,
)
FREE = CatalogueModel(
    id="meta/muse-ember-1.1:free", name="Muse Ember", prompt_per_million=0.0,
    completion_per_million=0.0, context_length=1_048_576, supports_reasoning=True,
)


class _Catalogue:
    def __init__(self, models=(FREE, NEMO), error: Exception | None = None) -> None:
        self._models, self._error = models, error

    def models(self):
        if self._error:
            raise self._error
        return self._models

    def get(self, model_id):
        return next((m for m in self.models() if m.id == model_id), None)


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(account_keys, "validate_openrouter_key", lambda key, client: None)
    settings = api_settings(tmp_path, require_signin=True, quota_period="lifetime", free_questions=3)
    test_client = build_client(tmp_path, settings)
    test_client.app.state.model_catalogue = _Catalogue()
    return test_client


def _put(client, api_key=KEY, model=NEMO.id):
    return client.put(
        "/account/openrouter-key", json={"api_key": api_key, "model": model}, headers=bearer()
    )


class TestAllowance:
    def test_a_new_user_has_every_free_question(self, client) -> None:
        body = client.get("/account/model-access", headers=bearer()).json()

        assert body["free_questions_total"] == 3
        assert body["free_questions_remaining"] == 3
        assert body["has_key"] is False

    def test_asking_spends_one(self, client) -> None:
        client.post("/ask", json={"question": "q"}, headers=bearer())

        body = client.get("/account/model-access", headers=bearer()).json()

        assert body["free_questions_remaining"] == 2

    def test_signed_out_visitors_get_nothing(self, client) -> None:
        assert client.get("/account/model-access").status_code == 401


class TestCatalogue:
    def test_lists_the_eligible_models_free_first(self, client) -> None:
        models = client.get("/models/openrouter", headers=bearer()).json()["models"]

        assert [m["id"] for m in models] == [FREE.id, NEMO.id]
        assert models[0]["is_free"] is True
        assert models[0]["verified"] is True, "muse-ember was measured"
        assert models[1]["prompt_per_million"] == pytest.approx(0.03)

    def test_says_so_when_openrouter_cannot_be_reached(self, client) -> None:
        client.app.state.model_catalogue = _Catalogue(error=CatalogueUnavailable("down"))

        assert client.get("/models/openrouter", headers=bearer()).status_code == 503


class TestSavingAKey:
    def test_a_valid_key_is_stored_and_reported_by_its_last_four(self, client) -> None:
        response = _put(client)

        assert response.status_code == 200, response.json()
        assert response.json()["has_key"] is True
        assert response.json()["key_hint"] == "7e21"
        assert response.json()["model"] == NEMO.id

    def test_the_key_never_comes_back_out(self, client) -> None:
        put = _put(client)
        status = client.get("/account/model-access", headers=bearer())

        for body in (put.text, status.text):
            assert KEY not in body
            assert KEY[:-4] not in body

    def test_a_model_not_in_the_catalogue_is_refused(self, client) -> None:
        # Anything else could not do the strict output every call needs.
        response = _put(client, model="some/model-without-structured-output")

        assert response.status_code == 422

    def test_a_key_openrouter_rejects_is_refused(self, client, monkeypatch) -> None:
        def reject(key, http):
            raise InvalidProviderKey("no")

        monkeypatch.setattr(account_keys, "validate_openrouter_key", reject)

        response = _put(client)

        assert response.status_code == 422
        assert client.get("/account/model-access", headers=bearer()).json()["has_key"] is False

    def test_an_unreachable_openrouter_is_not_called_a_bad_key(self, client, monkeypatch) -> None:
        def unavailable(key, http):
            raise KeyValidationUnavailable("down")

        monkeypatch.setattr(account_keys, "validate_openrouter_key", unavailable)

        assert _put(client).status_code == 503

    def test_the_models_capability_is_recorded_from_the_catalogue(
        self, client, tmp_path: Path
    ) -> None:
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session

        from openlaw.db.models import UserProviderKey

        _put(client, model=NEMO.id)

        engine = create_engine(f"sqlite:///{tmp_path / 'openlaw.sqlite'}")
        with Session(engine) as session:
            assert session.get(UserProviderKey, "user-1").supports_reasoning is False
        engine.dispose()

    def test_signed_out_visitors_cannot_save_a_key(self, client) -> None:
        response = client.put(
            "/account/openrouter-key", json={"api_key": KEY, "model": NEMO.id}
        )

        assert response.status_code == 401


class TestRemovingAKey:
    def test_removing_forgets_it(self, client) -> None:
        _put(client)

        assert client.delete("/account/openrouter-key", headers=bearer()).status_code == 204
        assert client.get("/account/model-access", headers=bearer()).json()["has_key"] is False

    def test_removing_when_there_is_none_is_fine(self, client) -> None:
        assert client.delete("/account/openrouter-key", headers=bearer()).status_code == 204
