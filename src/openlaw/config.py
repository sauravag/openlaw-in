"""Environment-driven settings for the OpenLaw corpus pipeline."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


#: Mode A documents-per-conversation. A real case file (notice, reply,
#: orders, receipts, correspondence) runs to a few dozen papers; excerpt
#: selection keeps each prompt bounded regardless of how many are filed.
MODE_A_MAX_DOCUMENTS_PER_CONVERSATION = 25


class Settings(BaseSettings):
    """Configuration read from the environment or a local .env file."""

    # `populate_by_name` so a field carrying a `validation_alias` (see
    # `openrouter_api_key` below) can still be constructed by its own Python
    # name -- `Settings(openrouter_api_key=...)` -- which is how tests and
    # every other in-process caller build one. Without it, an aliased field
    # becomes settable ONLY from the environment.
    model_config = SettingsConfigDict(
        env_prefix="OPENLAW_",
        env_file=".env",
        extra="ignore",
        populate_by_name=True,
    )

    vaquill_root: Path
    kanoongpt_root: Path
    qdrant_url: str = "http://localhost:6333"
    voyage_api_key: str | None = None
    corpus_version: str = "v2026.08"
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "openlawdev"
    # Query embedding (Plan 3 T1): local voyage-4-nano is the default, per the
    # measured decision in docs/superpowers/sdd/.../task-1-brief.md -- the Voyage
    # API stays available as a configurable alternative.
    # --- MCP server (`openlaw.mcp`) -----------------------------------
    # Exposes retrieval over Streamable HTTP so an external legal workspace
    # can search Indian law and read whole judgments. It runs as its own
    # container and shares nothing with the question-answering app but this
    # settings object and the Qdrant corpus.
    #
    # Unset means no authentication, which is only defensible on a private
    # Docker network. Set it and `/mcp` fails closed with 401.
    mcp_auth_token: str | None = None
    mcp_host: str = "0.0.0.0"
    mcp_port: int = 8001
    # Mirrors the retrieval defaults: how many statute chunks the pool keeps
    # before judgments compete for the rest, and how many hits a search
    # returns.
    mcp_statute_floor: int = 8
    mcp_default_limit: int = 16
    # Deliberately below the consuming workspace's own 1,000,000-character
    # ceiling for a source document. A judgment assembled above the
    # consumer's limit is rejected whole, so the margin is the difference
    # between a long judgment being readable and being unusable.
    mcp_max_document_chars: int = 950_000

    query_embedder_backend: str = "local_nano"
    # Task 5 review, M2: a bare `OPENLAW_NANO_MODEL_DIR=` (present, empty --
    # exactly what a naive .env.example entry with no value looks like) does
    # NOT stay unset: pydantic parses the empty string as `Path("")`, which
    # `pathlib` normalises to `Path(".")` -- the repository root -- not
    # `None`. Silently truthy (`Path` has no `__bool__`, so `Path(".")` is
    # truthy like every other `Path`), so `openlaw.retrieval._nano_compat
    # .prepare_local_model_dir` would `rglob` and symlink the entire repo
    # tree (`.venv`, `data/`, everything) into the model cache before
    # failing to find a model there. The validator below is what actually
    # keeps "leave unset to fetch from the Hub" true for an empty value, not
    # just for a genuinely absent one.
    nano_model_dir: Path | None = None
    # Graph expansion: ON by default, by operator decision on 2026-12-05,
    # reversing the Plan 3 T3 fix-round-2 default.
    #
    # Read `openlaw.retrieval.rerank`'s module docstring before changing this
    # back or relying on it: the measured case AGAINST expansion still stands
    # and has not been retested. Only ~4% of INTERPRETS edges reach a real
    # Section, INTERPRETS fired zero times across three live questions, and
    # REFERENCES fans out through supernodes (one hit referencing the IT Act
    # 2000, which 6,405 sections reference, pulled in unrelated SEBI/TRAI
    # material). Everything expansion adds becomes CITABLE, so its failure
    # mode is a validly-cited, legally wrong answer.
    #
    # Two operational consequences of the default being on:
    #   * Neo4j becomes a hard dependency of answering. `api.deps`'
    #     `build_expand_fn` has no exception handling, so an unreachable
    #     Neo4j turns every question into a 500 rather than degrading to the
    #     search-only answer Qdrant could still serve.
    #   * `api.deps._resolve_expanded_chunks` drops rows without a
    #     `source_url`, and only `Section` nodes carry one, so in practice
    #     expansion contributes far less than the graph holds.
    # Set OPENLAW_GRAPH_EXPANSION_ENABLED=false to get the old behaviour.
    graph_expansion_enabled: bool = True
    # Per-role model configuration (Plan 3 T4): the generator does grounded
    # legal reasoning and warrants a frontier model; translation and
    # classification do not, and paying frontier prices for them is waste at
    # the ~10K-user scale this product targets. See openlaw.answers.models.
    #
    # Each value may also name its PROVIDER, as `<provider>:<model>` --
    # e.g. `openrouter:z-ai/glm-5.3-flash`. An unprefixed value means
    # Anthropic, so every value below (and every existing deployment's)
    # keeps meaning exactly what it always did. Provider selection is
    # per-role on purpose: a deployment can run the generator on OpenRouter
    # while leaving translation and classification on Anthropic Haiku, which
    # no single global provider switch could express. The prefix is parsed
    # and validated at startup by openlaw.answers.routing -- see that
    # module's docstring for why the provider lives inside the model string
    # rather than in three parallel settings of its own.
    model_generator: str = "claude-opus-5"
    model_translator: str = "claude-haiku-4-5"
    model_classifier: str = "claude-haiku-4-5"
    # Per-language translator overrides, e.g.
    # OPENLAW_MODEL_TRANSLATOR_OVERRIDES='{"mr": "some-indic-specialist-model"}'.
    # ModelRegistry has supported per-language routing from the start (Indic
    # specialists often beat general models on Indian languages), but nothing
    # wired it from the environment, so the capability was unreachable without
    # editing code. Empty by default: every language uses model_translator.
    # A per-language override carries its provider too, for free: the value
    # is a model string like any other, so
    # OPENLAW_MODEL_TRANSLATOR_OVERRIDES='{"mr": "openrouter:some-model"}'
    # routes Marathi translation to OpenRouter and nothing else changes.
    model_translator_overrides: dict[str, str] = {}
    # Provider API keys. Only the ones actually referenced by some role (or
    # per-language override) are required at startup -- see
    # `openlaw.api.deps._require_provider_keys`. A deployment running every
    # role on OpenRouter needs no Anthropic key at all, and never builds an
    # Anthropic client.
    anthropic_api_key: str | None = None
    # Deliberately NOT `OPENLAW_`-prefixed. `OPENROUTER_API_KEY` is the name
    # OpenRouter's own documentation, SDKs and CLI use, so it is the name
    # already sitting in operators' `.env` files and secret stores;
    # `validation_alias` bypasses this model's `env_prefix` to read it
    # verbatim rather than making everyone rename their key to suit us.
    openrouter_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("OPENROUTER_API_KEY", "openrouter_api_key"),
    )
    # Hallucination log (Plan 3 T7, fix round 1): the log can carry verbatim,
    # sensitive user text (abuse, immigration status, debt disclosures), so
    # its location must be a deployment decision -- e.g. a restricted-access
    # volume -- rather than a literal hard-coded at a call site. See
    # openlaw.answers.escalation.append_events / purge_stale_events.
    hallucination_log_path: Path = Path("data/hallucinations.jsonl")
    # Crisis-classifier failure log (Plan 3 T8b, fix round 2): a classifier
    # outage is silent and sustained -- every question asked during it loses
    # the second layer of crisis routing -- so the failures must be countable
    # after the fact, not just a log line nobody was watching. Same verbatim,
    # sensitive question text as the hallucination log, so same 0600 treatment
    # and same "put it on a restricted volume" deployment decision. See
    # openlaw.answers.crisis_classifier.append_classifier_failure_events.
    classifier_failure_log_path: Path = Path("data/classifier_failures.jsonl")
    # Application database (Plan 5 T1): users, quota, conversations and the
    # hallucination log. Local default matches docker-compose.yml's postgres
    # service, bound to 127.0.0.1 only. See openlaw.db.models for what is and
    # is not stored.
    database_url: str = "postgresql+psycopg://openlaw:openlaw@localhost:5432/openlaw"
    # Authentication mode (Plan 7 Task 1). FALSE is the default and the
    # open-source experience: no login, no signup, no quota, no expiry, every
    # feature available with zero Supabase setup. TRUE is what a public
    # deployment runs.
    #
    # Mode A is NOT safe on a publicly reachable deployment: anyone who finds
    # the URL gets unlimited model calls on the operator's API key, with NO
    # spend cap of any kind available -- quota requires auth (see
    # `_resolve_quota_enabled`), deliberately, because a cap with no sign-in
    # has no next step to offer the person it refuses. That is unbounded
    # spend, not a theoretical risk. Mode A is for local and trusted-network
    # use; a public deployment wants auth_enabled=true.
    #
    # Must agree with the frontend's build-time NEXT_PUBLIC_OPENLAW_AUTH_ENABLED
    # -- see `openlaw.api.auth_routes.auth_status` and Task 3 for how a
    # disagreement is detected rather than left to confuse someone.
    auth_enabled: bool = False
    # Quota. Must be declared AFTER `auth_enabled` (the validators read it).
    # Unset resolves to `auth_enabled`: off in the open-source mode, on for a
    # public deployment. Auth ON leaves it freely configurable (a firm
    # running logins internally may want no caps). Auth OFF with quota ON is
    # rejected at startup, not ignored -- the owner's rule is "i will never
    # run the no auth version publicly", so the cap-without-login state is
    # made unrepresentable rather than offered as a knob: do NOT "fix" the
    # missing option back in. This is NOT an alias for `auth_enabled`.
    quota_enabled: bool = Field(default=None, validate_default=True)  # type: ignore[assignment]
    # OCR page budgets -- an operator spend rail, not a user-facing quota.
    # Uploading is free and a scan is read page by page, so these are what
    # actually bound what this deployment can spend on OCR. Deliberately
    # generous: a person reading their own paperwork will never see them,
    # which is the point of a rail rather than a currency.
    #
    # The global figure is the real ceiling and is per DAY, because a spend
    # cap nobody can escape is worth more than a tidy monthly number: 2,000
    # pages is roughly $3 a day at the current per-page cost.
    ocr_pages_per_day: int = 2_000
    # Per identity, per month. Not a spend ceiling (an anonymous caller can
    # discard a cookie) but it stops one caller draining the global budget
    # and refusing everybody else -- which is the failure a global-only cap
    # invites.
    ocr_pages_per_month_per_owner: int = 300

    # Free questions a signed-in user gets on the operator's key, and the
    # only thing quota meters: an upload is free
    # (`openlaw.api.artifacts.upload_document`), so this number means what
    # the UI calls it -- "Free questions left".
    #
    # Once, not monthly, by default (`quota_period`). Mode B is a public
    # deployment where every question past these is paid for by the person
    # asking it, on their own OpenRouter key, so a renewing allowance would
    # be the operator funding strangers indefinitely. Formerly
    # `monthly_quota` (30 a month); renamed because a field called "monthly"
    # holding a lifetime allowance would mislead the next person to read it.
    free_questions: int = 10
    # `lifetime`: one bucket that never renews. `monthly`: the allowance
    # comes back on the first of each month, for an operator who chooses to
    # fund that. Only these two -- a refusal reports a reset date for
    # `monthly` and none for `lifetime`, and anything else would have no
    # honest answer to "when does it come back?".
    quota_period: Literal["lifetime", "monthly"] = "lifetime"
    # Whether a visitor must sign in before asking or uploading anything.
    # Unset follows `auth_enabled`, so Mode B is sign-in-only by default --
    # the public site shows a landing page and nothing that costs money to
    # somebody who has not signed up. Kept as its own setting rather than
    # implied by a zero anonymous quota, so turning the quota off can never
    # quietly open the app to anonymous visitors.
    require_signin: bool = Field(default=None, validate_default=True)  # type: ignore[assignment]
    # Raised from 3. A person photographing a notice used to spend one unit
    # on the upload and was out of questions two turns later, which ended
    # the exact journey this product exists for. Five leaves room to read a
    # document and actually talk about it.
    anonymous_quota: int = 5
    # Supabase auth (email + Google). Left unset in self-hosted/dev use.
    supabase_url: str | None = None
    supabase_jwt_secret: str | None = None
    # Optional; when set, deleting an account also deletes the Supabase
    # identity. Leave unset and the local data is still erased -- delete the
    # identity from the Supabase dashboard. Never expose this value to the
    # frontend; it bypasses every row-level policy. `repr=False` keeps it out
    # of any logged Settings repr (the repo's other secrets are plain `str`,
    # so this matches the convention rather than introducing SecretStr).
    supabase_service_role_key: str | None = Field(default=None, repr=False)
    # Reverse-proxy trust (Task 4 review, C1). `openlaw.api.routes._client_key`
    # uses the raw TCP peer address (`request.client.host`) UNLESS that peer
    # is listed here, in which case it walks `X-Forwarded-For` from the right
    # and returns the first hop NOT in this set. Empty (the default) means
    # trust nothing -- every request's peer is used as-is.
    #
    # This matters because every self-hosted deployment of this product sits
    # behind a reverse proxy (nginx/Caddy/Traefik/Docker Compose's bridge
    # network) by design. Left at the default behind such a proxy, EVERY
    # request's peer address is the proxy itself -- one constant value -- so
    # the per-caller rate limit and (pre-fix) the anonymous quota collapse
    # into one shared bucket for the whole deployment; see the Task 4 review,
    # finding C1, for the concrete failure ("the fourth visitor ever gets
    # blocked"). The fix is NOT to trust `X-Forwarded-For` unconditionally --
    # that header is attacker-supplied, and honouring it with no configured
    # trust turns both controls into a single spoofable header, i.e.
    # unbounded model spend on what is meant to be a free, capped service.
    # An operator running behind a known proxy MUST set this to that proxy's
    # address (its Docker Compose service IP, or `127.0.0.1` for a local
    # nginx) for per-caller accounting to work at all.
    #
    # `Annotated[..., NoDecode]` plus the validator below (Task 5 review, C1):
    # pydantic-settings normally JSON-decodes a tuple-typed env value BEFORE
    # any field validator runs, so `OPENLAW_TRUSTED_PROXY_IPS=` (empty --
    # exactly what the shipped .env.example had) raised
    # `pydantic_settings.exceptions.SettingsError` from inside the settings
    # SOURCE, unconditionally, for every process that ever constructs
    # `Settings()` -- `cp .env.example .env` broke the entire test suite and
    # `alembic`, before a single line of this project's own code ran.
    # `NoDecode` defers decoding to the validator, which treats a blank
    # value the same way `signup_url`'s default handles "nothing configured"
    # -- as the safe empty tuple -- so this can no longer be reproduced by
    # hand-editing the file, not just by fixing today's shipped value.
    trusted_proxy_ips: Annotated[tuple[str, ...], NoDecode] = ()
    # Explicit acknowledgement that no reverse proxy sits in front of this
    # service (Task 5 review, H3). `production_app` refuses to start unless
    # EITHER `trusted_proxy_ips` above is non-empty OR this is `true` --
    # `trusted_proxy_ips` left at its empty default is otherwise
    # indistinguishable between "no proxy, correctly trusting nothing" and
    # "there IS a proxy and nobody configured it", and the latter fails
    # silently: no crash, no 500, just the fourth visitor of the day getting
    # a normal-looking 429 while every caller behind the proxy shares one
    # rate-limit/anonymous-quota bucket. Forcing the choice at startup turns
    # an easy-to-miss comment into a state the service will not run in
    # unnoticed. See `openlaw.api.deps._require_proxy_acknowledgement`.
    no_reverse_proxy: bool = False
    # Set this to the frontend's real signup page; left unset, refusals omit
    # the link rather than pointing at a 404. Only ever emitted when
    # `auth_enabled` is on (see `routes._signup_url`).
    signup_url: str | None = None
    # Anonymous-quota cookie `Secure` flag (Task 4 review, low finding,
    # dispatched to Task 5 -- `openlaw.api.app._ensure_anonymous_token`).
    # Cannot be unconditional: a `Secure` cookie is dropped by every browser
    # on a plain-HTTP connection, which is exactly `docker compose up`
    # local development (no TLS). Defaults to True -- the safe choice for
    # any real deployment, which must be reached over HTTPS regardless (see
    # `trusted_proxy_ips` above: the reverse proxy a self-hosted deployment
    # sits behind is also where TLS is terminated). Self-hosters running
    # plain HTTP locally must set this to false, or the cookie silently
    # never round-trips and every request looks like a first visit.
    cookie_secure: bool = True
    # Conversations and document uploads (Plan 6 T1). `uploads_enabled=False`
    # is a working kill switch: openlaw.documents' upload path must check it
    # before doing anything else with a request, so a deployment can turn the
    # whole feature off (e.g. while `document_encryption_key` is unset) without
    # code changes.
    uploads_enabled: bool = True

    # Whether a PDF with no text layer -- a scan or a photographed document,
    # which is most legal paperwork an Indian citizen actually holds -- is
    # read by showing its pages to the generator
    # (`openlaw.documents.vision_ocr`). On by default: the alternative is
    # refusing the documents that matter most. It is a separate switch from
    # `uploads_enabled` because it is the one part of an upload that spends
    # model money -- one paid image per page, capped by
    # `max_document_pages` below -- so an operator on a
    # fixed budget can keep uploads while turning this off.
    document_ocr_enabled: bool = True
    # Which reader turns a scanned page into text. `ocria_nano` (default)
    # runs OCRia-nano locally on CPU -- free, no key, process-isolated --
    # and hands a page it cannot read to the LLM. `llm` sends every page
    # to the GENERATOR model, one paid image each. See
    # openlaw.documents.local_ocr for why the default changed.
    document_ocr_backend: Literal["ocria_nano", "llm"] = "ocria_nano"
    # Base64-encoded 32 random bytes, used to encrypt uploaded document
    # content at rest. Generate with:
    #   python -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode())"
    # `openlaw.documents.crypto` tags every row it encrypts with this key's
    # fingerprint (`key_id`), so rotating this value is now safe going
    # forward: new uploads use the new key, and existing rows stay readable
    # as long as their key is still available -- see
    # `document_encryption_key_previous` below. Treat it like any other
    # long-lived secret regardless. NEVER log or include this value in an
    # error message.
    document_encryption_key: str | None = None
    # Base64-encoded 32 random bytes: the PREVIOUS `document_encryption_key`,
    # kept only so documents encrypted under it stay decryptable after a
    # rotation. Read-only -- `openlaw.documents.crypto.encrypt` never uses
    # this key, only `decrypt` (via `load_keyring`) consults it, selecting it
    # by its fingerprint when a row's stored `key_id` names it instead of the
    # current key. Leave unset for a normal single-key deployment; set it to
    # the OLD value of `document_encryption_key` for exactly as long as
    # documents still exist that were encrypted under it. NEVER log or
    # include this value in an error message.
    document_encryption_key_previous: str | None = None
    # Per-upload size cap in bytes (10 MiB). Named here, not re-derived or
    # hard-coded at any call site -- see openlaw.documents' module docstring
    # for the full set of limits this settings block owns.
    max_upload_bytes: int = 10_485_760
    # Per-document page cap. Since uploading costs no quota, this and
    # `max_documents_per_conversation` are what actually bound one upload's
    # model-context and OCR cost -- a limit rather than a currency.
    #
    # Raised from 20 because the cap binds hardest on the format it fits
    # worst. `text/plain` has no pages of its own: openlaw.documents
    # paginates it at `CHARS_PER_TEXT_PAGE`, so 20 pages refused any text
    # document over ~60,000 characters -- well short of a long lease, a
    # chargesheet or a full judgment, which is exactly the paperwork this
    # product exists to read. 100 keeps every protection the cap provides,
    # only further out: text and .docx are bounded at 300,000 characters,
    # PDF at `max_document_pages * MAX_PAGE_CHARS` (1,200,000), and a
    # full-size upload meters at 20 quota units rather than 4.
    max_document_pages: int = 100
    # Per-document page cap for the formats this project paginates ITSELF --
    # `text/plain` and `.docx`, neither of which has pages of its own (see
    # `openlaw.documents.CHARS_PER_TEXT_PAGE`). Separate from
    # `max_document_pages` because for those formats a "page" is a stride
    # through a character stream, not a thing the file declares, so the
    # sensible ceiling is a quantity of TEXT: 34 pages is 102,000 characters,
    # about 100 KB, which covers a long lease, a chargesheet or a full
    # judgment. The old shared 20-page cap allowed only ~60 KB and refused
    # all three.
    #
    # It governs `.docx` as well as `text/plain`, and that is deliberate: a
    # `.docx` is paginated at exactly the same stride, so a cap on `.txt`
    # alone would be bypassed by saving the same bytes as a Word file -- the
    # asymmetry HIGH-2 closed, running the other way.
    max_text_document_pages: int = 34
    # Per-conversation document cap.
    max_documents_per_conversation: int = 3
    # How long an anonymous caller's uploaded document stays retrievable
    # before it is purged. ONLY consulted when `retention_enforced` (Mode B);
    # in Mode A nothing is written with an expiry at all.
    anonymous_upload_ttl_hours: int = 24
    # How long an anonymous caller's conversation stays retrievable before it
    # is purged.
    anonymous_conversation_ttl_hours: int = 24
    # Append-only audit log of document access (who read which uploaded
    # document, when) -- same "restricted-access volume is a deployment
    # decision" reasoning as `hallucination_log_path` above, since document
    # content can be arbitrarily sensitive user-supplied material.
    document_audit_log_path: Path = Path("data/document_access.jsonl")

    @property
    def retention_enforced(self) -> bool:
        """True when material not owned by an account expires.

        False in Mode A: there is no account to migrate to, so an expiry is a
        deletion with no remedy -- and Mode A promises indefinite retention.
        `openlaw.db.conversations._anonymous_expiry` and
        `openlaw.documents.store._anonymous_expiry` both consult this, so a
        Mode A row is written with `expires_at IS NULL` and
        `scripts/purge_retention.py` has nothing to find.
        """
        return self.auth_enabled

    @property
    def burst_limit_enforced(self) -> bool:
        """True when the per-IP burst limiter runs.

        An abuse control for a public deployment (Mode B). Mode A is local /
        trusted-network use only, where it merely interrupts a developer
        testing in a loop, so it is not applied at all rather than raised.
        """
        return self.auth_enabled

    @property
    def effective_max_documents_per_conversation(self) -> int:
        """Documents allowed per conversation.

        `max_documents_per_conversation` (default 3) is a policy number sized
        for a stranger on the internet. Mode A is the operator analysing
        their own case file, so it gets `MODE_A_MAX_DOCUMENTS_PER_CONVERSATION`
        (or the configured value if that is higher). This is not a technical
        bound: only the page and byte caps are, and those apply in both modes.
        """
        if self.auth_enabled:
            return self.max_documents_per_conversation
        return max(
            self.max_documents_per_conversation,
            MODE_A_MAX_DOCUMENTS_PER_CONVERSATION,
        )

    @field_validator("quota_enabled", mode="before")
    @classmethod
    def _default_quota_to_auth_mode(cls, value: object, info: ValidationInfo) -> object:
        """Unset quota follows the auth mode; an explicit value is kept."""
        if value is None or value == "":
            return bool(info.data.get("auth_enabled", False))
        return value

    @field_validator("quota_enabled", mode="after")
    @classmethod
    def _resolve_quota_enabled(cls, value: bool, info: ValidationInfo) -> bool:
        """Reject quota without auth (one-directional; see the field comment)."""
        if value and not info.data.get("auth_enabled", False):
            raise ValueError(
                "OPENLAW_QUOTA_ENABLED=true requires OPENLAW_AUTH_ENABLED=true: "
                "a usage cap with no sign-in has nothing to offer the person it "
                "refuses, so quota exists only in the authenticated mode. Either "
                "set OPENLAW_QUOTA_ENABLED=false (open-source mode, no limits) "
                "or set OPENLAW_AUTH_ENABLED=true (and the frontend's "
                "NEXT_PUBLIC_OPENLAW_AUTH_ENABLED=true)."
            )
        return value

    @field_validator("require_signin", mode="before")
    @classmethod
    def _default_signin_to_auth_mode(cls, value: object, info: ValidationInfo) -> object:
        """Unset follows the auth mode: Mode B requires sign-in by default."""
        if value is None or value == "":
            return bool(info.data.get("auth_enabled", False))
        return value

    @field_validator("require_signin", mode="after")
    @classmethod
    def _signin_needs_auth(cls, value: bool, info: ValidationInfo) -> bool:
        """Requiring sign-in with no sign-in would lock every visitor out."""
        if value and not info.data.get("auth_enabled", False):
            raise ValueError(
                "OPENLAW_REQUIRE_SIGNIN=true requires OPENLAW_AUTH_ENABLED=true: "
                "with sign-in off nobody could ever sign in, so every question "
                "would be refused."
            )
        return value

    @field_validator("nano_model_dir", mode="before")
    @classmethod
    def _blank_nano_model_dir_means_unset(cls, value: object) -> object:
        """Treat an empty string as `None`, not `Path("")`/`Path(".")`.

        See `nano_model_dir`'s docstring above -- an empty env value is what
        a naive `.env.example` entry with no value looks like, and `pathlib`
        silently normalises `Path("")` to the repository root rather than
        raising, so this has to be caught explicitly.
        """
        if value == "":
            return None
        return value

    @field_validator("trusted_proxy_ips", mode="before")
    @classmethod
    def _decode_trusted_proxy_ips(cls, value: object) -> object:
        """Parse `trusted_proxy_ips` from its raw (undecoded, see `NoDecode`
        above) env-var string, treating blank as the safe empty tuple.

        Still accepts the documented JSON-array syntax (`["1.2.3.4"]`) for
        anything genuinely configured; only the empty-value case is special-
        cased, so a malformed non-empty value still fails loudly with a
        clear parse error rather than being silently swallowed.
        """
        if isinstance(value, str):
            if value.strip() == "":
                return ()
            return tuple(json.loads(value))
        return value


@lru_cache
def get_settings() -> Settings:
    """Return process-wide settings, constructed once."""
    return Settings()
