"""Who pays when OCRia-nano cannot read an uploaded page.

OCRia-nano reads scans locally for nothing. A page it cannot read goes to an
LLM, which costs money -- so it follows the same rule as a question: the
operator's key while free questions remain, the user's own key after, and
nobody's when they have spent their free questions and added no key.
"""

from __future__ import annotations

import io
from pathlib import Path

from openlaw.answers.byok import LLMChoice
from openlaw.answers.models import Completion, ModelRegistry, ModelRole
from openlaw.documents.vision_ocr import build_ocr_fn
from tests.api.conftest import RecordingAnswerFn, bearer, build_client, upload
from tests.api.test_byok_routing import KEY, USER, _ask, _settings, _store_key


class _Adapter:
    def __init__(self, text: str) -> None:
        self.text = text
        self.calls = 0

    def complete(self, **kwargs: object) -> Completion:
        self.calls += 1
        return Completion(text=self.text, stop_reason="end_turn", raw={})


def _registry() -> ModelRegistry:
    return ModelRegistry(models={role: "openrouter:m" for role in ModelRole})


def _scanned_pdf() -> bytes:
    """One page with no text layer: what a phone scan looks like to pypdf."""
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def _client(tmp_path: Path, monkeypatch, **overrides: object):
    """A Mode B client whose OCRia-nano reads nothing, so every page falls back."""
    settings = _settings(tmp_path, free_questions=1, document_ocr_backend="ocria_nano", **overrides)
    client = build_client(tmp_path, settings, RecordingAnswerFn())
    operator = _Adapter("Read on the operator's key.")
    client.app.state.ocr_fn = build_ocr_fn(operator, _registry(), settings, local_reader=lambda jpeg: "")

    user = _Adapter("Read on the user's own key.")
    built: list[tuple[str, str]] = []

    def fake_build_user_llm(api_key: str, model: str, supports_reasoning: bool) -> LLMChoice:
        built.append((api_key, model))
        return LLMChoice(adapter=user, registry=_registry())

    monkeypatch.setattr("openlaw.api.artifacts.build_user_llm", fake_build_user_llm)
    return client, settings, operator, user, built


def _upload_scan(client):
    return upload(
        client, content=_scanned_pdf(), filename="scan.pdf",
        content_type="application/pdf", headers=bearer(USER),
    )


def test_while_free_questions_remain_the_operator_pays(tmp_path: Path, monkeypatch) -> None:
    client, _, operator, user, built = _client(tmp_path, monkeypatch)

    response = _upload_scan(client)

    assert response.status_code == 201, response.json()
    assert operator.calls == 1 and user.calls == 0
    assert built == []


def test_past_the_free_questions_the_users_own_key_pays(tmp_path: Path, monkeypatch) -> None:
    client, settings, operator, user, built = _client(tmp_path, monkeypatch)
    _ask(client)  # spends the one free question
    _store_key(settings, model="mistralai/mistral-nemo")

    response = _upload_scan(client)

    assert response.status_code == 201, response.json()
    assert user.calls == 1, "the unreadable page went to the user's model"
    assert operator.calls == 0, "and cost the operator nothing"
    assert built == [(KEY, "mistralai/mistral-nemo")]


def test_past_the_free_questions_with_no_key_nobody_pays(tmp_path: Path, monkeypatch) -> None:
    client, _, operator, user, _ = _client(tmp_path, monkeypatch)
    _ask(client)

    response = _upload_scan(client)

    # Nothing could read the page, so the scan is refused as unreadable --
    # the same honest answer as before OCR existed -- and nobody was billed.
    assert response.status_code == 422, response.json()
    assert operator.calls == 0 and user.calls == 0


def test_uploading_never_spends_a_free_question(tmp_path: Path, monkeypatch) -> None:
    client, _, operator, _, _ = _client(tmp_path, monkeypatch)

    _upload_scan(client)
    _upload_scan(client)

    assert operator.calls == 2, "both uploads were still inside the free allowance"
