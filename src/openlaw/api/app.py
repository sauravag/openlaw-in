"""FastAPI application factory.

Dependencies are injected rather than imported, so tests substitute a stub
answer function and an in-memory database without touching a model or a
vector store. `answer_fn` in particular is expected to be built ONCE, at
process startup, by the caller (Task 5's `build_answer_fn`) -- it closes over
a `Retriever` whose query embedder (`openlaw.retrieval.factory.
build_query_embedder`, local `voyage-4-nano` by default) takes roughly 2.5
seconds to load. `create_app` never constructs or reloads that embedder
itself; it only ever calls the `answer_fn` it was handed, once per request,
so the expensive load happens exactly once for the life of the process
rather than once per question.

What a caller sees when something goes wrong, deliberately: a structured
quota/rate-limit body on 429 (`escalation_footer`, and `crisis_response` when
warranted, on BOTH kinds of 429 -- see `openlaw.api.refusal`'s module
docstring), an invalid or expired bearer token falling back to the anonymous
allowance rather than a bare 401 (see `routes._authenticated_decision`), a
malformed request body (an over-long question, an unrecognised `state`) on
422 carrying the same `escalation_footer`/`helplines` rather than FastAPI's
bare default validation-error shape (final review, M1), and -- for anything
unforeseen (a database outage, a retrieval or model-provider failure) -- a
fixed generic 500 body that STILL carries the same
`escalation_footer`/`crisis_response` (Task 4 review, M4: a retrieval or
model outage is the failure most likely to be sustained, so "try again" is
not enough on its own). The real exception is always logged server-side
with a traceback; the client never sees one.

**Anonymous quota is keyed by an opaque cookie, not the caller's IP (Task 4
review, C1/C1b).** `_ensure_anonymous_token` middleware below reads (or, on
a caller's first visit, mints and sets) a long-lived, `HttpOnly` cookie
before the request reaches any route, and stores it on `request.state
.anon_token` for `routes._anonymous_decision` to key the allowance by. Using
middleware rather than setting the cookie inside the `/ask` handler is what
makes the token survive a REFUSAL: a route that raises `HTTPException` never
gets to touch the response object FastAPI would otherwise let it decorate,
but Starlette's `ExceptionMiddleware` (which converts an `HTTPException` into
a response) sits INSIDE this user middleware, so `call_next` still returns
normally and the cookie gets set -- a first-time caller gets their token even
on the very request that refuses them (a 429, an auth failure, a 422).

**Final review, M6 correction: this does NOT extend to an unhandled 500.**
Registering an `@app.exception_handler(Exception)` (below) puts Starlette's
`ServerErrorMiddleware` OUTSIDE this user middleware, not inside it -- so for
an exception `_unhandled_error` catches, `await call_next(request)` itself
raises, `set_cookie` at the bottom of `_ensure_anonymous_token` never runs,
and a first-time caller who hits a 500 on their very first request leaves
with no cookie. Harmless in practice (their next request mints one the same
way), but a docstring claiming "success or exception, always" here would be
wrong, not merely imprecise -- see `_ensure_anonymous_token`'s own docstring
for the precise boundary. `Secure` is set from `Settings.cookie_secure`
(Task 4 review low finding, closed in Task 5) rather than hard-coded True --
see that setting's docstring for why it cannot be unconditional.
"""

import logging
import secrets
from collections.abc import Callable

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from openlaw.api.artifacts import router as artifacts_router
from openlaw.api.auth_routes import migration_router, router as auth_router
from openlaw.api.conversation_list import router as conversation_list_router
from openlaw.api.refusal import crisis_extras, refusal_detail
from openlaw.api.routes import router
from openlaw.accounts.model_catalogue import ModelCatalogue, fetch_openrouter_models
from openlaw.api.account_keys import router as account_keys_router
from openlaw.config import Settings
from openlaw.documents.vision_ocr import VisionOcr

logger = logging.getLogger(__name__)

#: Cookie name and lifetime for the anonymous-quota token (see the module
#: docstring). A year is generous on purpose: this is a cost-control
#: convenience, not a security boundary -- a cleared cookie simply starts a
#: fresh allowance, which is an accepted trade-off (the IP rate limit still
#: bounds abuse regardless).
ANON_COOKIE_NAME = "openlaw_anon_id"
_ANON_COOKIE_MAX_AGE_SECONDS = 60 * 60 * 24 * 365


def _register_anonymous_token_middleware(app: FastAPI) -> None:
    """Attach (and, on a first visit, mint) the anonymous-quota cookie.

    Middleware, not code inside the `/ask` handler -- see the module
    docstring's "Anonymous quota is keyed by an opaque cookie" note for why
    that is what makes the token survive a refusal.
    """

    @app.middleware("http")
    async def _ensure_anonymous_token(request: Request, call_next: Callable):
        existing = request.cookies.get(ANON_COOKIE_NAME)
        request.state.anon_token = existing or secrets.token_urlsafe(16)
        response = await call_next(request)
        if not existing:
            settings: Settings = request.app.state.settings
            response.set_cookie(
                ANON_COOKIE_NAME,
                request.state.anon_token,
                max_age=_ANON_COOKIE_MAX_AGE_SECONDS,
                httponly=True,
                samesite="lax",
                secure=settings.cookie_secure,
            )
        return response


def _http_error_content(exc: StarletteHTTPException) -> dict:
    """Return the JSON body for `exc.detail` -- structured (quota/rate-limit)
    or a bare string, wrapped the same way FastAPI's default handler would."""
    return exc.detail if isinstance(exc.detail, dict) else {"detail": exc.detail}


def _unhandled_error_content(request: Request) -> dict:
    """Build the fixed 500 body -- generic detail plus the same escalation
    footer (and crisis helplines, when warranted) every refusal path
    carries (Task 4 review, M4): an outage is the failure most likely to be
    sustained, so "try again" alone would leave the caller with no route to
    a human. Reads `request.state.question`/`.state`/`.language`, stashed by
    `routes.ask` before it could fail -- absent for a failure outside that
    handler (e.g. `/health`), in which case the footer alone still goes out.
    """
    question = getattr(request.state, "question", "")
    state = getattr(request.state, "state", None)
    language = getattr(request.state, "language", None)
    footer, crisis, helplines = crisis_extras(question, state, language)
    return {
        "detail": refusal_detail("server_error", language),
        "escalation_footer": footer,
        "crisis_response": crisis,
        # Plain dicts, not `Helpline` instances -- `JSONResponse` serialises
        # this dict with the stdlib `json` module directly, which does not
        # know how to encode a pydantic model (Task 6 fix round, C2).
        "helplines": [helpline.model_dump() for helpline in helplines],
    }


def _register_error_handlers(app: FastAPI) -> None:
    """Wire up the two response shapes described in the module docstring:
    structured HTTPExceptions (with their headers, e.g. `Retry-After`,
    intact) and a fixed, crisis-aware body for anything unforeseen."""

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_http_error_content(exc),
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def _unhandled_error(request: Request, exc: Exception) -> JSONResponse:
        """Never let an unexpected failure leak a traceback or exception
        text. The real exception (with its traceback) is logged
        server-side, where it is actually actionable; nothing from it
        reaches the response body."""
        logger.exception("unhandled error while answering a request")
        return JSONResponse(status_code=500, content=_unhandled_error_content(request))

    @app.exception_handler(RequestValidationError)
    async def _validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """A malformed request body must not be FastAPI's bare default
        `{"detail": [...]}` 422 (final review, M1) -- `refusal.py`'s opening
        claim is that EVERY terminal response carries help, and this is a
        terminal response like any other (an over-long question, an
        unrecognised `state`, a malformed body all land here, before
        `routes.ask` ever runs).

        Reuses `_unhandled_error_content`'s shape rather than a third one.
        `request.state.question`/`.state`/`.language` are never set for this
        failure -- it happens during request parsing, before `routes.ask`'s
        body (where those are stashed) ever executes -- so crisis detection
        falls back to the generic footer/no-crisis case, the same as any
        other route with nothing stashed. That is a narrower safety net than
        a well-formed request gets, not a missing one: a citizen typing a
        crisis question that also happens to run long still receives the
        escalation footer and a full helpline list, just not a category-
        specific crisis response derived from text the server rejected
        before reading it.
        """
        return JSONResponse(status_code=422, content=_unhandled_error_content(request))


def create_app(
    answer_fn: Callable,
    session_factory: Callable,
    settings: Settings,
    ocr_fn: VisionOcr | None = None,
) -> FastAPI:
    """Build the application with its dependencies wired in.

    `ocr_fn` reads a PDF or photograph whose words are pixels rather than
    text, by showing its pages to the generator
    (`openlaw.documents.vision_ocr`). It is a `VisionOcr`, not one callable,
    because rendering and reading are deliberately separate steps: the OCR
    page budget is reserved from the rendered count before anything is paid
    to read it (`openlaw.db.ocr_budget`).

    Optional and defaulting to None so that a test app, and any caller that
    does not want to spend model money on uploads, behaves exactly as
    before: a scan is refused with `no_text` rather than read.
    """
    app = FastAPI(title="OpenLaw.in", version="0.1.0")
    app.state.answer_fn = answer_fn
    app.state.ocr_fn = ocr_fn
    app.state.session_factory = session_factory
    app.state.settings = settings
    app.state.anonymous_used = {}
    app.state.rate_limit_hits = {}
    app.include_router(router)
    # The conversation/document surface (Plan 6 T15). A second router
    # rather than more endpoints in `routes.py`: it shares every error
    # handler and the anonymous-cookie middleware registered below, which
    # is what makes "every terminal response carries help" hold for the
    # upload paths too without a second implementation of it.
    app.include_router(artifacts_router)
    # Unconditional: `/auth/status` answering `false` in Mode A is how a
    # frontend built with sign-in detects a mismatched backend. Routes that
    # only make sense with accounts are registered only when auth is on.
    app.include_router(auth_router)
    if settings.auth_enabled:
        # Free questions left and the user's own OpenRouter key: only
        # meaningful with accounts, like the routes beside it.
        app.include_router(account_keys_router)
        app.state.model_catalogue = ModelCatalogue(fetch_openrouter_models)
        app.include_router(migration_router)
        # "Your conversations" has no meaning without accounts (review H1b).
        app.include_router(conversation_list_router)

    _register_anonymous_token_middleware(app)
    _register_error_handlers(app)

    return app
