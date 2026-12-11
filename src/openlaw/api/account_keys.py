"""Settings for a Mode B user: free questions left, and their own key.

Four endpoints, all for a signed-in user only:

- `GET /account/model-access`: free questions total and remaining, and
  whether a key is on file (with its last four characters and model).
- `GET /models/openrouter`: the models a key may be used with -- only those
  that can do the strict structured output every answer depends on
  (`openlaw.accounts.model_catalogue`).
- `PUT /account/openrouter-key`: validate a key with OpenRouter, then store
  it encrypted with the chosen model.
- `DELETE /account/openrouter-key`: forget it.

**The key goes in and never comes out.** No response here, and nothing
logged, carries it -- only `has_key` and a four-character hint, so a person
can recognise their own key and a leaked response is useless.

Each endpoint goes through `free_caller`, so it is burst-limited and the
sign-in gate applies before any work. Saving a key costs one request to
OpenRouter; without the limit, this would be a free oracle for testing
stolen keys.
"""

from __future__ import annotations

import threading
from typing import Any

import httpx
from fastapi import APIRouter, Header, Request, Response
from pydantic import BaseModel, Field

from openlaw.accounts.model_catalogue import CatalogueUnavailable
from openlaw.accounts.provider_keys import (
    InvalidProviderKey,
    KeyValidationUnavailable,
    delete_provider_key,
    provider_key_status,
    save_provider_key,
    validate_openrouter_key,
)
from openlaw.api.refusal import raise_refusal
from openlaw.api.routes import free_caller
from openlaw.db.quota import period_for, remaining_quota

router = APIRouter()

_validation_client: httpx.Client | None = None
_validation_lock = threading.Lock()


def _http() -> httpx.Client:
    global _validation_client
    with _validation_lock:
        if _validation_client is None:
            _validation_client = httpx.Client()
        return _validation_client


class OpenRouterKeyRequest(BaseModel):
    """A key and the model to use it with. Bounded so a pasted novel is
    refused by validation rather than encrypted and stored."""

    api_key: str = Field(min_length=1, max_length=300)
    model: str = Field(min_length=1, max_length=200)


class CatalogueEntry(BaseModel):
    id: str
    name: str
    prompt_per_million: float
    completion_per_million: float
    context_length: int
    is_free: bool
    #: Run through OpenLaw's real pipeline and seen to give cited answers.
    verified: bool


class CatalogueResponse(BaseModel):
    models: list[CatalogueEntry]


class ModelAccess(BaseModel):
    """What the settings page may know. Deliberately no field for the key."""

    free_questions_total: int
    free_questions_remaining: int
    has_key: bool
    key_hint: str | None
    model: str | None


def _user_id(request: Request, authorization: str | None) -> str:
    """The signed-in user, or a 401 -- these endpoints have no anonymous form."""
    settings = request.app.state.settings
    owner = free_caller(
        request, settings, request.app.state.session_factory, authorization, None
    )
    if owner.user_id is None:
        raise_refusal("signin_required")
    return owner.user_id


def _access(request: Request, user_id: str) -> ModelAccess:
    settings = request.app.state.settings
    with request.app.state.session_factory() as session:
        status = provider_key_status(session, user_id)
        remaining = remaining_quota(
            session, user_id, settings.free_questions, settings.quota_enabled,
            period_for(settings.quota_period),
        )
    return ModelAccess(
        free_questions_total=settings.free_questions,
        free_questions_remaining=remaining,
        **status,
    )


@router.get("/account/model-access", response_model=ModelAccess)
def model_access(
    request: Request, authorization: str | None = Header(default=None)
) -> ModelAccess:
    return _access(request, _user_id(request, authorization))


@router.get("/models/openrouter", response_model=CatalogueResponse)
def openrouter_models(
    request: Request, authorization: str | None = Header(default=None)
) -> CatalogueResponse:
    _user_id(request, authorization)
    try:
        models = request.app.state.model_catalogue.models()
    except CatalogueUnavailable:
        raise_refusal("model_catalogue_unavailable")
    return CatalogueResponse(
        models=[
            CatalogueEntry(
                id=m.id, name=m.name, prompt_per_million=m.prompt_per_million,
                completion_per_million=m.completion_per_million,
                context_length=m.context_length, is_free=m.is_free,
                verified=m.verified,
            )
            for m in models
        ]
    )


@router.put("/account/openrouter-key", response_model=ModelAccess)
def save_openrouter_key(
    request: Request,
    body: OpenRouterKeyRequest,
    authorization: str | None = Header(default=None),
) -> ModelAccess:
    """Validate, then store. Nothing is stored unless OpenRouter accepts it."""
    user_id = _user_id(request, authorization)
    settings = request.app.state.settings
    if not settings.document_encryption_key:
        raise_refusal("key_storage_unavailable")

    try:
        chosen: Any = request.app.state.model_catalogue.get(body.model)
    except CatalogueUnavailable:
        raise_refusal("model_catalogue_unavailable")
    if chosen is None:
        raise_refusal("model_not_offered")

    try:
        validate_openrouter_key(body.api_key, _http())
    except InvalidProviderKey:
        raise_refusal("provider_key_invalid")
    except KeyValidationUnavailable:
        raise_refusal("provider_key_unverifiable")

    with request.app.state.session_factory() as session:
        save_provider_key(
            session, user_id, body.api_key, chosen.id, settings,
            supports_reasoning=chosen.supports_reasoning,
        )
    return _access(request, user_id)


@router.delete("/account/openrouter-key", status_code=204)
def remove_openrouter_key(
    request: Request, authorization: str | None = Header(default=None)
) -> Response:
    user_id = _user_id(request, authorization)
    with request.app.state.session_factory() as session:
        delete_provider_key(session, user_id)
    return Response(status_code=204)
