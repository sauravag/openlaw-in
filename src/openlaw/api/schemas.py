"""API request and response shapes.

`crisis_response` is a separate field rather than folded into the answer text, so
the interface can render it above the legal content. A helpline printed below a
statutory explanation has already failed the person reading it.

**The rendered `answer` is built from `ValidatedAnswer.claims`, never from
`ValidatedAnswer.unverified_summary`.** That field is explicitly the model's
unchecked prose -- see `openlaw.answers.validate`'s module docstring: a model
can keep its `claims` well-cited while hiding a hallucination in free-form
summary text, and there is no citation check that ever runs against it. It is
`None` whenever the answer is not answerable, precisely so a careless render
fails loud (empty string / attribute error) rather than leaking unverified
text. `_render_answer` below mirrors `scripts/review_translations.py`'s
`_render_claims` -- the only other place in the codebase that turns a
`ValidatedAnswer` into displayable text, and for the identical reason.
"""

import re
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from openlaw.answers.contacts import contacts_for
from openlaw.answers.guidance import Guidance, GuidanceStep
from openlaw.answers.escalation import (
    CrisisKind,
    Helpline,
    crisis_helplines,
    dedupe_helplines,
    most_urgent_crisis,
    nalsa_helpline,
)
from openlaw.answers.schema import Claim, DocumentClaim
from openlaw.answers.escalation import crisis_response as crisis_text
from openlaw.answers.validate import ValidatedAnswer
from openlaw.api.jurisdictions import INDIAN_STATES_AND_UTS
from openlaw.language.pipeline import LocalisedAnswer
from openlaw.retrieval.context import Authority, ChunkKind

#: Languages the API will actually accept and serve (final review, H4).
#: Deliberately narrower than `openlaw.language.detect.SUPPORTED_LANGUAGES`
#: (13 codes): Plan 4's review gated launch to English and Hindi because only
#: Hindi has every glossary term verified by a native speaker
#: (`scripts/review_translations.py`) -- Marathi/Bengali/Tamil pin two terms
#: each, and Telugu/Gujarati/Kannada/Malayalam/Punjabi/Odia/Urdu/Assamese pin
#: none. Before this fix the gate existed ONLY in `web/lib/languages.ts`
#: (a UI affordance, easily bypassed): a plain `fetch` to `/ask` with
#: `{"language": "ta"}` returned Tamil legal prose translated with zero
#: pinned terminology, wearing a real government citation. This constant,
#: enforced by `AskRequest._language_must_be_supported` below, is what
#: actually stops that request -- `languages.ts`'s list stays as UX, not as
#: the control. `tests/api/test_schemas.py::
#: test_frontend_language_list_matches_the_launch_gate` keeps the two in
#: sync. Widen only alongside a glossary review, never alone.
LAUNCH_LANGUAGES: frozenset[str] = frozenset({"en", "hi"})

#: Shown when validation left nothing safe to render -- never the model's raw
#: summary. Matches the spirit (not the exact wording, this is API-facing
#: rather than an internal review sheet) of
#: `scripts/review_translations.py`'s fallback.
#:
#: Static EN/HI pair, not a live translation -- same rule as
#: `openlaw.api.refusal._REFUSAL_DETAIL` and
#: `openlaw.answers.escalation._CRISIS_RESPONSES_HI`: this string can be the
#: entire body of a Hindi user's unanswerable turn, and an error-path string
#: must not depend on the very translation pipeline that may have just
#: produced nothing (final review, M4). English is the fallback for any
#: `language` other than `"hi"` -- see `_static_text`.
_NO_VERIFIABLE_ANSWER: dict[str, str] = {
    "en": "We could not find a verifiable answer to this question in the corpus.",
    "hi": "हमें इस सवाल का कोई सत्यापित उत्तर इस कॉर्पस में नहीं मिला।",
}

#: Leads `answer` when the generator reported that none of the excerpts
#: addresses what the person is trying to achieve
#: (`ValidatedAnswer.goal_not_covered`, retrieval quality item 4). Fixed text,
#: never model prose -- "none of the sources covers this" has no chunk id to
#: cite, so as a claim it could never pass validation, and nothing
#: unverified may reach the reader. Static EN/HI, the same rule as
#: `_NO_VERIFIABLE_ANSWER`.
_GOAL_NOT_COVERED: dict[str, str] = {
    "en": (
        "We could not find a source that directly covers what you are trying "
        "to do. Below is the closest related law we found. A lawyer or your "
        "District Legal Services Authority can advise on your specific situation."
    ),
    "hi": (
        "हमें ऐसा कोई स्रोत नहीं मिला जो सीधे उस बात के बारे में हो जो आप करना "
        "चाहते हैं। नीचे इससे जुड़ा सबसे नज़दीकी क़ानून दिया गया है जो हमें मिला। "
        "आपकी ख़ास स्थिति के लिए कोई वकील या आपका ज़िला विधिक सेवा प्राधिकरण सलाह "
        "दे सकता है।"
    ),
}

#: Leads `answer` when the generator reported that the excerpts hold no law
#: of the state the person asked about (`ValidatedAnswer.state_law_not_found`,
#: SYSTEM_PROMPT rule 14), so the cited claims below are general law. Fixed
#: text for the same reason as `_GOAL_NOT_COVERED`; `{state}` is only ever
#: an allowlisted name (`openlaw.api.jurisdictions`).
_STATE_LAW_NOT_FOUND: dict[str, str] = {
    "en": (
        "We could not find {state}'s own law on every part of this in our "
        "sources. Where a point below does not name {state}'s law, it is general "
        "information from central law, court rulings or other states' laws, and "
        "the rules in {state} may differ. A lawyer or the {state} State Legal "
        "Services Authority can tell you how it applies there."
    ),
    "hi": (
        "हमें हमारे स्रोतों में इस विषय के हर हिस्से पर {state} का अपना क़ानून नहीं "
        "मिला। नीचे जिस बात में {state} के क़ानून का नाम नहीं है, वह केंद्रीय क़ानून, "
        "अदालती फ़ैसलों या दूसरे राज्यों के क़ानूनों पर आधारित सामान्य जानकारी है, "
        "और {state} में नियम अलग हो सकते हैं। वहाँ यह कैसे लागू होता है, यह कोई "
        "वकील या {state} राज्य विधिक सेवा प्राधिकरण बता सकता है।"
    ),
}

#: Shown as `answer` on a crisis turn, ahead of the specific `crisis_response`
#: helpline text -- see `to_response`'s H3 fix below. A client that renders
#: only `answer` (the naive, most likely default) must still see something
#: true and reassuring, not the unrelated "could not find an answer" string.
#:
#: Static EN/HI pair (final review, H1) -- the same rule as
#: `_NO_VERIFIABLE_ANSWER` above. Before this fix, this one string was
#: hardcoded English and prepended to `answer` on EVERY crisis turn,
#: including Hindi: `localised.language` was already in hand one line above
#: (for `crisis_text`) but never consulted for this sentence, so a Hindi
#: domestic-violence crisis turn opened with an English sentence above
#: correctly-Hindi helpline text -- the single highest-stakes response this
#: system produces. See
#: `tests/api/test_routes.py::test_hindi_crisis_answer_contains_no_english_sentence`.
_HELP_IS_AVAILABLE: dict[str, str] = {
    "en": "Help is available right now -- see below.",
    "hi": "मदद अभी उपलब्ध है -- नीचे देखें।",
}


#: Heading rendered above `AskResponse.document_answer` (Plan 6 Task 15).
#: `openlaw.answers.validate.ValidatedAnswer` states the obligation --
#: "present these as what your document says, visibly apart from the legal
#: claims, never under a heading that reads as law" -- and until this task
#: nothing rendered `document_claims` at all, so the obligation was carried
#: by a docstring and nothing else. Two things make it real here: document
#: claims go out in their OWN field, never merged into `answer`, and that
#: field opens with this heading, so even a client that naively concatenates
#: the two still shows the reader where the law stops and their own paperwork
#: starts. Static EN/HI, the same rule as every other API-composed safety
#: string in this module -- a renderer must not depend on the translation
#: pipeline to tell a person which half of an answer is law.
_FROM_YOUR_DOCUMENT: dict[str, str] = {
    "en": "From the document you uploaded (this is what your paper says, not the law):",
    "hi": "आपने जो दस्तावेज़ भेजा, उसमें से (यह आपके कागज़ की बात है, क़ानून नहीं):",
}

#: Absolute cap on how many `document_ids` one request body may carry. This
#: is a parse bound, not the product limit: the product limit is
#: `Settings.max_documents_per_conversation`, which is configurable at
#: runtime and therefore cannot live in a pydantic field constraint, and which
#: `openlaw.api.routes` enforces with a help-carrying `too_many_documents`
#: refusal. Both exist on purpose -- a static bound stops an attacker posting
#: a hundred thousand ids and making the server validate every one of them,
#: and the configurable one is what a deployment actually tunes.
MAX_DOCUMENT_IDS = 32


def validated_uuid(value: str, field: str) -> str:
    """Return `value` if it is a UUID string, else raise.

    `conversation_id` and `document_id` are interpolated into database
    lookups and echoed back in responses, and arrive from the same untrusted
    place `state` and `language` do. Parsing them as UUIDs at the boundary is
    the same rule those two already follow (see `AskRequest`'s docstring):
    anything that is not one is rejected here rather than trusted downstream.
    Returns the ORIGINAL string, not `str(uuid.UUID(value))` -- stored ids are
    whatever `uuid.uuid4()` produced, and silently re-canonicalising a
    caller's value would make a lookup succeed or fail on formatting.
    """
    try:
        uuid.UUID(value)
    except (ValueError, AttributeError, TypeError) as error:
        raise ValueError(f"{field} must be a UUID") from error
    return value


def _static_text(pairs: dict[str, str], language: str) -> str:
    """Return the static EN/HI string for `language`, falling back to English.

    Same rule as `openlaw.api.refusal.refusal_detail`: only English and Hindi
    have a hand-authored pair (Plan 4's launch gate), and there is never a
    live-translation fallback for these API-composed safety strings -- an
    error/no-answer path must not depend on the system that may have just
    failed to produce one.
    """
    return pairs.get(language, pairs["en"])


#: The longest question `/ask` accepts. Long enough for a detailed account of
#: someone's situation; the web composer's `QUESTION_MAX_LENGTH` must match.
MAX_QUESTION_CHARS = 10_000


class AskRequest(BaseModel):
    """A question from a user.

    `state` routes the escalation footer to the right State Legal Services
    Authority (see `openlaw.answers.escalation.escalation_footer`) and is
    forwarded to `answer_fn` unchanged. It is still deliberately NOT turned
    into a retrieval `court_codes` filter anywhere in this module: that
    mapping belongs to the retrieval wiring layer, and lives there
    (`openlaw.api.deps._build_search_fn` ->
    `openlaw.corpus.high_courts.court_codes_for_state`). See `routes.ask`'s
    docstring.

    One consequence worth stating at this boundary: the allowlist below and
    the corpus's own `state` slugs are two different vocabularies, and three
    allowlisted names do not slugify to their slug ("Jammu and Kashmir" ->
    `jammu-kashmir`). A mismatch there fails SILENTLY -- the statutes filter
    matches nothing and the answer loses every statute -- so
    `court_codes_for_state` maps the exceptions explicitly and
    `tests/corpus/test_high_courts.py` walks every value this allowlist
    accepts.

    `state` and `language` are both allowlisted (Task 4 review, H2): `state`
    is interpolated verbatim into `escalation_footer` -- the one sentence
    that tells a citizen who to call for help -- and an unvalidated value let
    a proof-of-concept request land a `<script>` tag and a phishing URL
    inside a real response body. `language` reaches a model prompt via
    `answer_fn`/the translation pipeline. Neither is free text; both are
    rejected at this boundary rather than trusted downstream.
    """

    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    language: str | None = Field(default=None, max_length=8)
    state: str | None = Field(default=None, max_length=64)
    #: The conversation this turn continues, or `None` to start a new one.
    #: A conversation the caller does not own is a 404, never a 403 -- see
    #: `openlaw.api.refusal`'s `"not_found"` entry.
    conversation_id: str | None = Field(default=None, max_length=36)
    #: Documents already uploaded to `conversation_id` whose text this turn
    #: may quote. Ids only: this request never carries document bytes, so the
    #: upload path's size, type and page caps cannot be bypassed through
    #: `/ask`.
    document_ids: tuple[str, ...] = Field(default=(), max_length=MAX_DOCUMENT_IDS)

    @field_validator("conversation_id")
    @classmethod
    def _conversation_id_must_be_a_uuid(cls, value: str | None) -> str | None:
        """Reject a non-UUID conversation id at the boundary."""
        if value is None:
            return None
        return validated_uuid(value, "conversation_id")

    @field_validator("document_ids")
    @classmethod
    def _document_ids_must_be_uuids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        """Reject any non-UUID document id, and any duplicate.

        Duplicates are rejected rather than silently deduplicated: the same
        id twice would be audited twice, cost its excerpts twice in the
        prompt budget, and tell the caller nothing about why their answer
        looked odd.
        """
        for document_id in value:
            validated_uuid(document_id, "document_ids")
        if len(set(value)) != len(value):
            raise ValueError("document_ids must not contain duplicates")
        return value

    @field_validator("question")
    @classmethod
    def _question_must_not_be_blank(cls, value: str) -> str:
        """Reject whitespace-only questions.

        `min_length=1` alone does not catch this: a string of three spaces has
        length 3. Without this check a blank question would sail through
        validation and reach `answer_fn` as an empty-content turn.
        """
        if not value.strip():
            raise ValueError("question cannot be blank")
        return value

    @field_validator("state")
    @classmethod
    def _state_must_be_a_real_jurisdiction(cls, value: str | None) -> str | None:
        """Reject anything not a real Indian state or union territory.

        See `openlaw.api.jurisdictions` and the class docstring: `state`
        reaches `escalation_footer` verbatim, so free text here is a direct
        injection vector into a safety-critical sentence.
        """
        if value is not None and value not in INDIAN_STATES_AND_UTS:
            raise ValueError(
                "state must be a recognised Indian state or union territory"
            )
        return value

    @field_validator("language")
    @classmethod
    def _language_must_be_supported(cls, value: str | None) -> str | None:
        """Reject any code outside the launch-gated language set.

        `LAUNCH_LANGUAGES` (module-level, above) is deliberately narrower
        than `openlaw.language.detect.SUPPORTED_LANGUAGES`: see that
        constant's docstring for why (final review, H4) -- this is the
        server-side enforcement of Plan 4's en/hi launch gate, not merely
        `web/lib/languages.ts`'s UI list.
        """
        if value is not None and value not in LAUNCH_LANGUAGES:
            raise ValueError(f"language must be one of {sorted(LAUNCH_LANGUAGES)}")
        return value


class SourceCard(BaseModel):
    """One verified citation of the LAW, rendered to the reader.

    Mirrors `openlaw.answers.validate.Source` field for field. It used to
    mirror only three of them -- `chunk_id`, `source_url`, `title` -- which
    meant `/ask` published no `kind`, no `case_id`, no `decision_date`, no
    `judges` and no `headnote`, so every judgment reached the browser as a
    null title above a raw tarball URL and `web/lib/sourceKind.ts` had to
    infer the citation's kind from its hostname. The server has always known
    all of it; this shape was simply throwing it away.

    Nothing is composed or inferred here: an absent field means the corpus
    does not record it (no judgment payload carries `title`, no provision
    payload carries `case_id`), and a renderer must fall back honestly
    rather than print a placeholder.

    `judges` and `headnote` are on the wire but are not rendered by
    `web/components/SourceList.tsx` today, and that is a decision rather
    than an oversight (security review LOW-2): a corpus headnote is English
    prose, so printing it unconditionally would put English text inside a
    Hindi answer -- the same defect class as the translated-path bypass this
    task's review found. Rendering either one belongs to the task that
    designs the citation display, together with how it handles a
    non-English reader.

    There is deliberately no shape on this API for a citation of the user's
    own uploaded document. `openlaw.answers.validate.DocumentCitation` has
    no `source_url` and no counterpart here: the source list a reader treats
    as legal provenance can only ever be filled from the corpus.
    """

    model_config = ConfigDict(frozen=True)

    chunk_id: str
    source_url: str
    kind: ChunkKind
    title: str | None = None
    case_id: str | None = None
    court_code: str | None = None
    decision_date: str | None = None
    judges: tuple[str, ...] = ()
    #: False when `source_url` is Vaquill's hosted copy, not a government
    #: page. The reader must be told; the browser must not infer it from a
    #: hostname.
    official_source: bool = True
    #: The tribunal that decided it, for a tribunal decision; None otherwise.
    #: On the wire so the browser labels it without guessing from a URL.
    tribunal: str | None = None
    #: Who issued a regulator instrument, in full; None otherwise.
    issuer: str | None = None
    #: Whether this authority BINDS the reader's own jurisdiction or is a
    #: ruling from another State's High Court that merely persuades. On the
    #: wire for the same reason `kind` is: the browser must not have to infer
    #: it, and a citation shown as governing law when it is not is a
    #: provenance error, not a cosmetic one. Meaningful only for the query
    #: that produced it -- authority is relational, so the SAME judgment is
    #: binding for a reader in its own State and persuasive for one outside.
    authority: Authority = Authority.BINDING
    headnote: str | None = None


class DocumentCitationCard(BaseModel):
    """One pointer into the reader's OWN uploaded document.

    Mirrors `openlaw.answers.validate.DocumentCitation` field for field, and
    inherits the field that type most pointedly does not have: there is no
    `source_url` here, not optional, not `None`, absent. A lease has no
    government URL and must not be able to acquire one by passing through an
    API shape -- see `DocumentCitation`'s docstring and `SourceCard`'s closing
    paragraph. `filename` and `page_number` are here so a person can find the
    passage in their own paperwork, which is the only verification available
    for a statement about a document only they hold.

    `filename` is attacker-controlled text that reaches a browser. It is
    sanitised once, at the upload boundary (`openlaw.api.artifacts`, via
    `openlaw.documents.fence.sanitise`), so what is stored is already safe and
    this type never has to re-clean it on the way out.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    excerpt_id: str
    document_id: str
    filename: str
    page_number: int



class ContactCard(BaseModel):
    """A vetted contact, rendered from `openlaw.answers.contacts.CONTACTS`."""

    model_config = ConfigDict(frozen=True)

    label: str
    phone: str | None = None
    url: str | None = None


class GuidanceCard(BaseModel):
    """"What you can do": practical guidance shown before the cited law.

    Unvalidated model prose, guarded (`openlaw.answers.guidance_guard`) and
    labelled on screen as practical guidance, not legal advice. Contacts are
    resolved here from the vetted table; the model only ever named keys.
    """

    model_config = ConfigDict(frozen=True)

    summary: str
    steps: list[GuidanceStep]
    contacts: list[ContactCard]
    ask_a_lawyer: list[str]


def guidance_card(guidance: Guidance | None, language: str) -> GuidanceCard | None:
    """The wire form of `guidance` in `language`, or None."""
    if guidance is None:
        return None
    return GuidanceCard(
        summary=guidance.summary,
        steps=list(guidance.steps),
        contacts=[
            ContactCard(
                label=contact.label_hi if language == "hi" else contact.label,
                phone=contact.phone,
                url=contact.url,
            )
            for contact in contacts_for(guidance.contacts)
        ],
        ask_a_lawyer=list(guidance.ask_a_lawyer),
    )


class AskResponse(BaseModel):
    """A verified answer with everything needed to render it responsibly.

    `helplines` is structured tap-to-call data (Task 6 fix round, C2) --
    always at least the NALSA number `footer` cites, plus category-specific
    numbers on a crisis turn. It exists so a client renders `tel:` links
    directly from this list rather than pattern-matching digits out of
    `footer`/`crisis_response` prose, which cannot survive localisation (a
    Hindi crisis message using Devanagari numerals would silently defeat a
    regex built for ASCII digits).
    """

    answer: str
    sources: list[SourceCard]
    language: str
    corpus_version: str
    footer: str
    crisis_response: str | None = None
    helplines: tuple[Helpline, ...] = ()
    is_answerable: bool
    quota_remaining: int
    #: The conversation this turn belongs to -- minted on a first turn, so a
    #: client can continue the thread without a second round trip.
    conversation_id: str
    #: This turn's 0-based position in `conversation_id`, straight from
    #: `LocalisedAnswer.turn_index`.
    turn_index: int = 0
    #: What the reader's OWN uploaded document says, rendered SEPARATELY from
    #: `answer` and never merged into it (Plan 6 Task 15). `None` when no
    #: document contributed anything to this turn. See `_FROM_YOUR_DOCUMENT`
    #: for why separation alone was not judged enough, and
    #: `_render_document_answer` for what it is built from.
    document_answer: str | None = None
    #: The excerpts `document_answer` points at -- filename and page, no URL.
    document_citations: tuple[DocumentCitationCard, ...] = ()
    #: "What you can do", shown before the answer; None when there is none.
    guidance: GuidanceCard | None = None


class DocumentSummary(BaseModel):
    """What a successful upload returns.

    `expires_at` and `retention_notice` are the honest half of the anonymous
    path: a cookie-keyed identity cannot reliably delete anything later, so an
    anonymous upload is purged after `Settings.anonymous_upload_ttl_hours` and
    the person is TOLD so, with the one action that changes it (signing in)
    named in the same sentence. An authenticated upload carries
    `expires_at=None` and a notice that says the file stays until they delete
    it -- never an empty string, because a blank notice renders as no notice
    at all and silence about retention is the thing this field exists to
    prevent.

    There is deliberately no `quota_remaining`. It was here because an
    upload used to cost more than one unit, so a client that learned the
    balance only from `/ask` would show a figure that silently jumped.
    Uploading is free now, the balance cannot change here, and `/ask`
    is its single source.
    """

    model_config = ConfigDict(frozen=True)

    id: str
    filename: str
    page_count: int
    conversation_id: str
    expires_at: str | None = None
    retention_notice: str


class ConversationTurnCard(BaseModel):
    """One past turn, as it is replayed after a page reload.

    Built from `openlaw.answers.history.HistoryTurn` -- validated claims and
    the person's own question. There is deliberately no field here that could
    hold `unverified_summary`: `HistoryTurn` does not have one, nothing in
    `openlaw.db.conversations` stores one, and this shape could not render one
    if a future caller tried.

    `answer` and `document_answer` are split exactly as they are on
    `AskResponse`, for the identical reason -- a reloaded transcript must not
    be the one place where a statement about someone's lease reads as law.

    **The crisis fields exist because this shape was where a helpline card
    went to die** (final whole-plan review, HIGH-3/MEDIUM-1/MEDIUM-2). A
    crisis turn is persisted like any other, with `claims=[]`; this card
    carried no crisis, no helplines and no `is_answerable`, and
    `openlaw.api.artifacts._turn_card` joined the (empty) claim list into
    `answer`. So a woman who asked about self-harm in Hindi, was shown
    Tele-MANAS, and whose phone browser then reclaimed the tab, came back to
    her own disclosure above an empty paragraph -- the most safety-critical
    response this system produces was the one that did not survive a reload.
    The same hop also dropped the localised "no verifiable answer" fallback
    for EVERY unanswerable turn (MEDIUM-1), and left a document claim on
    screen with no `filename`/`page_number` to check it against (MEDIUM-2),
    which `DocumentCitation`'s own docstring calls "the only verification
    available for a statement about a document only they hold". One defect in
    one renderer; these four fields plus `_render_answer` are the fix.

    `crisis_response`/`helplines`/`is_answerable` mean exactly what they mean
    on `AskResponse`, so a client has one shape to render live and restored
    turns with.
    """

    model_config = ConfigDict(frozen=True)

    turn_index: int
    question: str
    answer: str
    document_answer: str | None = None
    language: str
    #: Category-specific helpline prose when this turn was a crisis turn --
    #: re-derived from the person's own stored question by the FREE regex
    #: layer, never stored and never a model call. A crisis the paid
    #: classifier alone caught is therefore not restored, which is a known
    #: narrowing stated in the README rather than a silent one.
    crisis_response: str | None = None
    #: Structured tap-to-call numbers, same rule as `AskResponse.helplines`:
    #: at minimum the NALSA number every footer cites.
    helplines: tuple[Helpline, ...] = ()
    #: True when this turn carried either a surviving legal claim or a crisis
    #: response -- the identical rule `to_response` applies live, so a crisis
    #: turn is never replayed as unanswerable.
    is_answerable: bool = False
    #: Where in the reader's OWN paperwork each document claim came from.
    #: Rebuilt from the stored `excerpt_id`s (`openlaw.documents.extract
    #: .parse_excerpt_id`) plus the filename of the still-attached document --
    #: no new column, and no decryption.
    document_citations: tuple[DocumentCitationCard, ...] = ()
    #: The guidance stored with this turn; None for turns stored without it.
    guidance: GuidanceCard | None = None


class ConversationDocumentCard(BaseModel):
    """One document still attached to a conversation, after a reload.

    **Metadata only, and that is enforced by the type, not by the caller.**
    There is no field here that could carry document text, a decrypted
    excerpt, a ciphertext blob, or a URL -- the same reason
    `DocumentCitationCard` has no `source_url`. A reader needs to recognise
    their own file and withdraw it; neither needs its content back.

    Built from `openlaw.documents.store.StoredDocument`, which also cannot
    hold content. `retention_notice` is the same sentence the upload response
    carried (`openlaw.api.artifacts._retention_notice`) so a restored list
    repeats the promise that was made rather than paraphrasing it.
    """

    model_config = ConfigDict(frozen=True)

    id: str
    filename: str
    page_count: int
    expires_at: str | None = None
    retention_notice: str


class ConversationView(BaseModel):
    """A conversation's turns and its still-attached documents, for rendering
    after a reload.

    `documents` exists because an authenticated upload is retained *until the
    owner deletes it*, and per-document deletion is the only mechanism behind
    that promise. Before this field the list came back empty on reload, so the
    reader could delete the whole conversation but not one file out of three
    -- see `openlaw.documents.store.list_conversation_documents`.
    """

    model_config = ConfigDict(frozen=True)

    conversation_id: str
    turns: tuple[ConversationTurnCard, ...] = ()
    documents: tuple[ConversationDocumentCard, ...] = ()


class QuotaExceeded(BaseModel):
    """Returned with HTTP 429 -- both for an exhausted quota AND a tripped
    short-burst rate limit (`openlaw.api.routes`). One shape for both, since
    a caller-facing refusal needs the same things regardless of which limit
    fired.

    A refusal must never be a bare "limit reached" dead end: someone can hit
    either limit in the middle of a genuine legal emergency. `escalation_footer`
    (routing to free legal aid) is therefore always present, and
    `crisis_response` is populated by `openlaw.api.refusal.crisis_extras` --
    see that module's docstring for why this still stops short of the paid
    CLASSIFIER-role check the main answer path uses. `quota_reset_at` (ISO
    date, the reset for the *monthly/anonymous allowance*) and `signup_url`
    tell the caller what to do next; `quota_reset_at` is `None` for a
    rate-limit refusal, where "reset" is a `Retry-After` header (seconds
    away), not a calendar date.
    """

    model_config = ConfigDict(frozen=True)

    detail: str
    quota_remaining: int = 0
    signup_required: bool = False
    escalation_footer: str
    crisis_response: str | None = None
    #: Structured tap-to-call data (Task 6 fix round, C2) -- see
    #: `AskResponse.helplines`'s docstring; same rule here.
    helplines: tuple[Helpline, ...] = ()
    quota_reset_at: str | None = None
    signup_url: str | None = None
    #: Set when the remedy lives in Settings: free questions spent, or the
    #: user's own OpenRouter key rejected, out of credit, or on a busy model.
    #: A path on this site, so the client links to it rather than inferring
    #: a fix from a status code.
    settings_url: str | None = None


def render_claim_answer(claims: tuple[Claim, ...], language: str) -> str:
    """Render the only content ever safe to show a user: claim text.

    The ONE renderer for the legal half of an answer, live or restored, for
    exactly the reason `render_document_claims` gives for the document half.
    `openlaw.api.artifacts._turn_card` used to join claim text itself and so
    was the one path with no fallback at all: every unanswerable turn reloaded
    as the reader's question above an empty paragraph (final whole-plan
    review, MEDIUM-1). It is also what makes the localised fallback below
    reachable from both sides of the persistence boundary.

    Never reads `unverified_summary` -- see the module docstring; this
    function is handed claims and cannot reach anything else. When no claim
    survived, a fixed, non-model string in `language` is returned rather than
    an empty (or wrong-language, final review M4) answer.
    """
    if not claims:
        return _static_text(_NO_VERIFIABLE_ANSWER, language)
    cited = {chunk_id for claim in claims for chunk_id in claim.chunk_ids}
    return "\n\n".join(_without_ids(claim.text, cited) for claim in claims)


def _without_ids(text: str, chunk_ids: set[str]) -> str:
    """`text` with any of `chunk_ids` the model wrote into it removed.

    Only exact cited ids are removed -- with the brackets around them and
    the space before -- so ordinary text like "Section 13(2)" is never
    touched. The citation is shown as a source card; a raw id in the
    sentence ("...restore the case (REG_TRIB_CAT_..._s015).") is noise.
    """
    for chunk_id in chunk_ids:
        escaped = re.escape(chunk_id)
        text = re.sub(rf"\s*[\(\[]\s*{escaped}\s*[\)\]]", "", text)
        text = re.sub(rf"\s*\b{escaped}\b", "", text)
    return re.sub(r"\s+([.,;:])", r"\1", text).strip()


def render_crisis_answer(crisis: CrisisKind, language: str) -> tuple[str, str]:
    """Return `(answer, crisis_response)` for a crisis turn, in `language`.

    The ONE renderer for the H3 shape -- `_HELP_IS_AVAILABLE` above the
    category's helpline text -- used by both `_crisis_only_response` (live)
    and `openlaw.api.artifacts._turn_card` (restored). Two copies is how the
    restored path came to render `""` where the live one rendered Tele-MANAS
    (HIGH-3): a client that renders `answer` alone, the naive and most likely
    default, must see real help on both.

    Both halves are static EN/HI text (`openlaw.answers.escalation`), never a
    live translation, so no model failure can hold the most safety-critical
    response this system produces hostage.
    """
    help_text = crisis_text(crisis, language)
    return f"{_static_text(_HELP_IS_AVAILABLE, language)}\n\n{help_text}", help_text


def crisis_card_helplines(
    crisis: CrisisKind | None, language: str
) -> tuple[Helpline, ...]:
    """The numbers a turn renders: the category's, then NALSA, deduplicated.

    The same composition `openlaw.language.pipeline._crisis_answer` performs
    for a live turn, as one function, so a restored crisis turn cannot come
    back with a different set of numbers than the one that was shown. Always
    at least the NALSA number the escalation footer cites, crisis or not.
    """
    numbers = crisis_helplines(crisis, language) if crisis is not None else ()
    return dedupe_helplines(numbers + (nalsa_helpline(language),))


def _render_answer(answer: ValidatedAnswer, language: str) -> str:
    """Render a live turn's legal answer through `render_claim_answer`.

    NOT called for a crisis turn that carries no legal answer -- see
    `to_response`, which branches before this function ever runs (H3).

    Fixed notices lead the claims: `_STATE_LAW_NOT_FOUND` when the excerpts
    held no law of the state asked about, then `_GOAL_NOT_COVERED` when no
    excerpt addresses the person's goal. They are added only when there ARE
    claims to show: an unanswerable turn already says it found no verifiable
    answer.
    """
    claims = answer.claims if answer.is_answerable else ()
    rendered = render_claim_answer(claims, language)
    if not claims:
        return rendered
    notices = []
    if answer.state_law_not_found:
        notices.append(
            _static_text(_STATE_LAW_NOT_FOUND, language).format(
                state=answer.state_law_not_found
            )
        )
    if answer.goal_not_covered:
        notices.append(_static_text(_GOAL_NOT_COVERED, language))
    return "\n\n".join((*notices, rendered))


def render_document_claims(
    claims: tuple[DocumentClaim, ...], language: str
) -> str | None:
    """Render what the reader's own document says, or `None`.

    The ONE renderer for document claims, used both for a live turn
    (`to_response`) and for a reloaded transcript
    (`openlaw.api.artifacts.read_conversation`). One function rather than two,
    because the rule it enforces -- document claims are visibly apart from
    legal ones, under a heading that does not read as law -- is exactly the
    kind of property this project has lost to a second code path before.

    Built from claim text only, never from `unverified_summary`: a
    `DocumentClaim` has no such field, and neither does `HistoryTurn`, so this
    function could not reach one if it tried. Returns `None`, not an empty
    string, when no document claim survived -- `None` is a field a client can
    branch on, while `""` renders as a heading above nothing.

    The heading (`_FROM_YOUR_DOCUMENT`) is part of the returned text rather
    than a separate field so the distinction cannot be lost by a client that
    renders this value alone, or concatenates it onto `answer`.
    """
    if not claims:
        return None
    heading = _static_text(_FROM_YOUR_DOCUMENT, language)
    body = "\n\n".join(claim.text for claim in claims)
    return f"{heading}\n\n{body}"


def _document_citation_cards(
    localised: LocalisedAnswer,
) -> tuple[DocumentCitationCard, ...]:
    """Map this turn's document citations onto their API shape."""
    return tuple(
        DocumentCitationCard(
            excerpt_id=citation.excerpt_id,
            document_id=citation.document_id,
            filename=citation.filename,
            page_number=citation.page_number,
        )
        for citation in localised.document_citations
    )


def _crisis_only_response(
    localised: LocalisedAnswer,
    corpus_version: str,
    quota_remaining: int,
    conversation_id: str,
) -> AskResponse:
    """Render a question-derived crisis turn that carries NO legal answer
    (Task 4 review, H3) -- the helpline-only fallback, or a turn where no
    claim survived validation.

    `answer` leads with `_HELP_IS_AVAILABLE` and then the helpline text, and
    `is_answerable` is reported True -- see `to_response`'s docstring for why
    this turn is complete and correct despite carrying no cited legal claim.
    A document answer, if the document pass produced one, still renders in
    its own field.
    """
    answer_text, help_text = render_crisis_answer(
        localised.crisis, localised.language
    )
    return AskResponse(
        answer=answer_text,
        sources=[],
        language=localised.language,
        corpus_version=corpus_version,
        footer=localised.footer,
        crisis_response=help_text,
        helplines=localised.helplines,
        is_answerable=True,
        quota_remaining=quota_remaining,
        conversation_id=conversation_id,
        turn_index=localised.turn_index,
        document_answer=render_document_claims(
            localised.document_claims, localised.language
        ),
        document_citations=_document_citation_cards(localised),
    )


def _crisis_help(localised: LocalisedAnswer) -> str | None:
    """The helpline prose for `AskResponse.crisis_response`, or `None`.

    A QUESTION-derived crisis wins (it is the person telling us, now, that
    they are in danger). Otherwise the two alongside-strength verdicts -- an
    attached document's stored one and a crisis disclosed in an EARLIER
    turn's question (CF-18, reversed -- see `LocalisedAnswer.history_crisis`)
    -- resolve by severity rather than by which layer found one. In every
    case the pipeline has already prepended the numbers to `helplines` and
    the prose to `footer`.
    """
    shown = localised.crisis or most_urgent_crisis(
        (localised.document_crisis, localised.history_crisis)
    )
    return crisis_text(shown, localised.language) if shown is not None else None


def to_response(
    localised: LocalisedAnswer,
    corpus_version: str,
    quota_remaining: int,
    *,
    conversation_id: str,
) -> AskResponse:
    """Map a localised answer onto the API response.

    **A question-derived crisis turn carries the crisis response AND the
    legal answer** (the owner's ruling: "Even if the app detects a crisis,
    it should provide the crisis response and also answer the question").
    `crisis_response` carries the category's helpline prose -- the interface
    renders it ABOVE everything else -- and `answer`, `sources` and the
    document fields render exactly as on any other turn.

    **A crisis turn is never rendered as unanswerable (Task 4 review, H3).**
    When a crisis turn carries no legal answer (the helpline-only fallback
    after a failed generation, or nothing surviving validation),
    `localised.answer` is unanswerable -- but surfacing that verbatim would
    lead the most safety-critical response this system produces with "We
    could not find a verifiable answer", a discouraging falsehood, on the
    one turn where real help IS being given. So `answer` instead carries
    `_HELP_IS_AVAILABLE` plus the same helpline text as `crisis_response`
    (a client rendering `answer` alone still sees the actual help), and
    `is_answerable` is reported `True`.

    **An ALONGSIDE-strength crisis is the other shape, and takes the ordinary
    branch on purpose (Plan 6 Task 10, ruling 1).** Two verdicts arrive at
    that shape: an attached document's stored one, and -- since the final
    whole-plan review reversed carry-forward 18 -- a crisis disclosed in an
    EARLIER turn's question. They are the same strength of evidence (a
    disclosure on turn one is historical by turn four), resolve by severity,
    and are rendered through the one `crisis_response` field below.
    `localised.document_crisis` means the question was clean and a crisis
    phrase was found only in an attached file -- weaker evidence, possibly
    historical or about someone else. That turn carries a real legal answer,
    so `answer`, `sources` and `is_answerable` render exactly as any other
    turn's, and the helpline card is attached beside them through the fields
    that already exist for it: `crisis_response` (set below) plus
    `helplines`/`footer`, which
    `openlaw.language.pipeline._with_alongside_crisis` has already prepended
    the category's numbers to. Branching on `document_crisis` the way this
    function branches on `crisis` would throw away the answer that path
    exists to preserve.

    **`document_claims` leave through their own field, never through
    `answer`.** `openlaw.answers.validate.ValidatedAnswer` has required since
    Task 7 that a statement about the reader's own paperwork be presented
    "visibly apart from the legal claims, never under a heading that reads as
    law" -- and until this task nothing on this API rendered them at all, so
    the requirement was enforced by a docstring and no code. `document_answer`
    and `document_citations` are that enforcement: `_render_answer` reads only
    `answer.claims`, `_render_document_answer` reads only
    `answer.document_claims`, and neither can reach the other's content. See
    `tests/api/test_conversations.py::
    test_document_claims_render_apart_from_legal_claims`, which fails if
    either half of that leaks into the other.
    """
    if localised.crisis is not None and not localised.answer.is_answerable:
        return _crisis_only_response(
            localised, corpus_version, quota_remaining, conversation_id
        )

    return AskResponse(
        answer=_render_answer(localised.answer, localised.language),
        sources=[
            SourceCard(
                chunk_id=source.chunk_id,
                source_url=source.source_url,
                kind=source.kind,
                title=source.title,
                case_id=source.case_id,
                court_code=source.court_code,
                decision_date=source.decision_date,
                judges=source.judges,
                official_source=source.official_source,
                tribunal=source.tribunal,
                issuer=source.issuer,
                headnote=source.headnote,
                authority=source.authority,
            )
            for source in localised.answer.sources
        ],
        language=localised.language,
        corpus_version=corpus_version,
        footer=localised.footer,
        crisis_response=_crisis_help(localised),
        helplines=localised.helplines,
        is_answerable=localised.answer.is_answerable,
        quota_remaining=quota_remaining,
        conversation_id=conversation_id,
        turn_index=localised.turn_index,
        document_answer=render_document_claims(
            localised.document_claims, localised.language
        ),
        document_citations=_document_citation_cards(localised),
        guidance=guidance_card(localised.guidance, localised.language),
    )
