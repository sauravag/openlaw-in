"""Tests for `openlaw.api.schemas` -- request validation and response shaping.

The launch-language gate (final whole-plan review, H4) belongs here: Plan 4's
review restricted launch to English and Hindi because only Hindi has every
glossary term verified by a native speaker
(`scripts/review_translations.py`). Before this fix that restriction existed
ONLY in `web/lib/languages.ts` -- a UI affordance a plain `fetch` to `/ask`
could simply bypass, e.g. `{"language": "ta"}`, and receive Tamil legal prose
translated with zero pinned terminology, wearing a real government citation.
`AskRequest.language`'s validator (`schemas.LAUNCH_LANGUAGES`) is the actual
enforcement; `test_frontend_language_list_matches_the_launch_gate` below is
the boundary test that keeps the UI list from silently drifting wider than
what the server will actually accept -- the mirror image of
`tests/answers/test_fallback_helpline_consistency.py`, which does the same
kind of Python-reads-TypeScript check for the helpline fallback data.
"""

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from openlaw.answers.escalation import CrisisKind, crisis_helplines
from openlaw.answers.escalation import crisis_response as crisis_text
from openlaw.answers.schema import Claim, DocumentClaim
from openlaw.answers.validate import DocumentCitation, Source, ValidatedAnswer
from openlaw.api.schemas import (
    LAUNCH_LANGUAGES,
    AskRequest,
    AskResponse,
    SourceCard,
    to_response,
)
from openlaw.language.pipeline import LocalisedAnswer
from openlaw.retrieval.context import Authority, ChunkKind

_REPO_ROOT = Path(__file__).resolve().parents[2]
_LANGUAGES_TS_PATH = _REPO_ROOT / "web" / "lib" / "languages.ts"

#: Matches `{ code: 'xx', label: '...' }` entries inside `LANGUAGES`'s array
#: literal in `languages.ts`.
_CODE_PATTERN = re.compile(r"code:\s*'([a-z]{2})'")


def _frontend_language_codes() -> frozenset[str]:
    source = _LANGUAGES_TS_PATH.read_text(encoding="utf-8")
    # The declaration is `export const LANGUAGES: readonly Language[] = [...]`
    # -- `Language[]` itself contains a `[]` pair, so the match must anchor on
    # the `=` that starts the actual array literal, not merely "the first
    # `[...]` after LANGUAGES".
    match = re.search(r"LANGUAGES[^=]*=\s*\[(.*?)\]", source, re.DOTALL)
    assert match is not None, (
        f"could not find LANGUAGES's array literal in {_LANGUAGES_TS_PATH} "
        "-- did its declaration shape change?"
    )
    return frozenset(_CODE_PATTERN.findall(match.group(1)))


def test_languages_ts_file_is_where_this_test_expects_it() -> None:
    assert _LANGUAGES_TS_PATH.is_file()


def test_frontend_language_list_matches_the_launch_gate() -> None:
    """The UI's language picker must offer exactly the languages the server
    will accept -- no more (an unglossaried language reachable through the
    UI, H4's exact failure mode) and no less (a language the server accepts
    but the UI never offers, a silently unreachable feature)."""
    assert _frontend_language_codes() == LAUNCH_LANGUAGES


@pytest.mark.parametrize("language", sorted(LAUNCH_LANGUAGES))
def test_ask_request_accepts_every_launch_language(language: str) -> None:
    AskRequest(question="q", language=language)


def test_ask_request_rejects_a_glossary_incomplete_language() -> None:
    """Reproduces the H4 finding directly: a plain request for Tamil -- no
    auth, no special client -- must be rejected at this boundary, not routed
    to a translator with no pinned terminology."""
    with pytest.raises(ValidationError, match="language must be one of"):
        AskRequest(question="q", language="ta")


def test_ask_request_rejects_every_non_launch_supported_language() -> None:
    """Every one of `openlaw.language.detect.SUPPORTED_LANGUAGES` other than
    the launch set must still be rejected here -- the gate is the API
    boundary, not `SUPPORTED_LANGUAGES` itself (which the translation
    pipeline's detector still recognises for its own, separate purposes)."""
    from openlaw.language.detect import SUPPORTED_LANGUAGES

    for language in SUPPORTED_LANGUAGES:
        if language in LAUNCH_LANGUAGES:
            continue
        with pytest.raises(ValidationError):
            AskRequest(question="q", language=language)


# --- what a citation carries onto the wire ---------------------------------
#
# Plan 6 Task 7. `SourceCard` mirrored `Source`'s three fields, so `/ask`
# gave the browser no `kind`, no `case_id`, no `decision_date`, no `judges`
# and no `headnote`: every judgment arrived as a null title above a raw
# tarball URL, and `web/lib/sourceKind.ts` had to guess the citation's kind
# from its hostname. The server has always known all of it.


def _localised_with(source: Source) -> LocalisedAnswer:
    answer = ValidatedAnswer(
        unverified_summary="unverified model prose -- must never render",
        claims=(Claim(text="Notice is required.", chunk_ids=(source.chunk_id,)),),
        sources=(source,),
        is_answerable=True,
    )
    return LocalisedAnswer(
        answer=answer,
        english_answer=answer,
        language="en",
        english_query="q",
        crisis=None,
        footer="NALSA: 15100",
    )


def test_a_judgment_reaches_the_client_with_everything_needed_to_cite_it() -> None:
    source = Source(
        chunk_id="1963_INSC_244_c3",
        source_url="https://example.s3.amazonaws.com/data/tar/1963_INSC_244.tar",
        kind=ChunkKind.JUDGMENT,
        case_id="1963_INSC_244",
        court_code="SC",
        decision_date="1963-04-05",
        judges=("K Subba Rao",),
        headnote="Whether notice was required.",
    )

    card = to_response(_localised_with(source), "v1", 5, conversation_id="c-1").sources[0]

    assert card.kind is ChunkKind.JUDGMENT
    assert card.case_id == "1963_INSC_244"
    assert card.court_code == "SC"
    assert card.decision_date == "1963-04-05"
    assert card.judges == ("K Subba Rao",)
    assert card.headnote == "Whether notice was required."


def test_a_provision_card_leaves_judgment_fields_absent_rather_than_invented() -> None:
    source = Source(
        chunk_id="IND_central_2385_388",
        source_url="https://www.indiacode.nic.in/handle/123456789/2385",
        kind=ChunkKind.PROVISION,
        title="The Indian Succession Act, 1925",
    )

    card = to_response(_localised_with(source), "v1", 5, conversation_id="c-1").sources[0]

    assert card.kind is ChunkKind.PROVISION
    assert card.case_id is None
    assert card.judges == ()


def test_the_source_card_has_no_field_a_document_excerpt_could_fill() -> None:
    """`/ask` publishes citations of the LAW. There is no `excerpt_id`,
    `filename` or `page_number` on this shape, so no route exists by which a
    user's uploaded document could be serialised into the source list a
    reader treats as legal provenance."""
    for field in ("excerpt_id", "document_id", "filename", "page_number"):
        assert field not in SourceCard.model_fields


def test_the_response_never_carries_the_unverified_summary() -> None:
    source = Source(
        chunk_id="a",
        source_url="https://www.indiacode.nic.in/handle/1",
        kind=ChunkKind.PROVISION,
    )

    response = to_response(_localised_with(source), "v1", 5, conversation_id="c-1")

    assert "unverified_summary" not in AskResponse.model_fields
    assert "must never render" not in response.model_dump_json()


def test_the_kind_reaches_the_browser_as_a_plain_string() -> None:
    """`web/lib/sourceKind.ts` compares it against string literals, so the
    wire value -- not the Python enum's repr -- is what has to be right."""
    source = Source(
        chunk_id="c",
        source_url="https://example.s3.amazonaws.com/x.tar",
        kind=ChunkKind.JUDGMENT,
    )

    payload = to_response(_localised_with(source), "v1", 5, conversation_id="c-1").model_dump(mode="json")

    assert payload["sources"][0]["kind"] == "judgment"


def test_document_claims_cannot_make_a_response_answerable() -> None:
    """Security review gap: `is_answerable` is computed in exactly two
    places -- `validate_answer` (legal claims only) and here, where it is
    copied -- and nothing pinned the second. A turn whose only surviving
    content is the user's own paperwork must render the fixed refusal, not
    an answer, and must not leak the document prose into `answer`.
    """
    answer = ValidatedAnswer(
        unverified_summary=None,
        document_claims=(
            DocumentClaim(text="Your notice is dated 4 March.", excerpt_ids=("doc:a:p1:0",)),
        ),
        document_citations=(
            DocumentCitation(
                excerpt_id="doc:a:p1:0",
                document_id="a",
                filename="notice.pdf",
                page_number=1,
            ),
        ),
        is_answerable=False,
    )
    localised = LocalisedAnswer(
        answer=answer,
        english_answer=answer,
        language="en",
        english_query="q",
        crisis=None,
        footer="NALSA: 15100",
    )

    response = to_response(localised, "v1", 5, conversation_id="c-1")

    assert response.is_answerable is False
    assert response.answer.startswith("We could not find a verifiable answer")
    assert response.sources == []
    assert "4 March" not in response.answer

    # Plan 6 Task 15 changed what happens to the document claim itself, on
    # purpose. Until this task `to_response` rendered `document_claims`
    # NOWHERE, so this test asserted the prose was absent from the entire
    # body -- correct while there was no field for it, and the reason document
    # analysis reached nobody at all. It now leaves through its own field,
    # under its own heading. The property that actually mattered is unchanged
    # and still asserted above: a turn with no citable law reports
    # `is_answerable=False`, renders the fixed refusal as `answer`, and lets
    # no document prose anywhere near it.
    assert response.document_answer is not None
    assert "4 March" in response.document_answer
    assert response.document_citations[0].excerpt_id == "doc:a:p1:0"


# --- a document-derived crisis is rendered ALONGSIDE the answer -----------
#
# Plan 6 Task 10, ruling 1. `to_response` branches on `localised.crisis` to
# decide whether a turn carries a legal answer at all, so the document path
# deliberately sets `document_crisis` instead. These tests are the boundary:
# if that distinction were ever collapsed, the woman who attached an old FIR
# to a question about rent would lose her rent answer.


def _localised_with_document_crisis(crisis: CrisisKind | None) -> LocalisedAnswer:
    source = Source(
        chunk_id="IND_central_2385_s12_p0",
        source_url="https://www.indiacode.nic.in/handle/123456789/1",
        kind=ChunkKind.PROVISION,
        title="Section 12",
    )
    answer = ValidatedAnswer(
        unverified_summary="unverified model prose -- must never render",
        claims=(Claim(text="Notice is required.", chunk_ids=(source.chunk_id,)),),
        sources=(source,),
        is_answerable=True,
    )
    footer = "NALSA: 15100" if crisis is None else f"{crisis_text(crisis, 'en')}\n\n15100"
    return LocalisedAnswer(
        answer=answer,
        english_answer=answer,
        language="en",
        english_query="q",
        crisis=None,
        document_crisis=crisis,
        footer=footer,
        helplines=crisis_helplines(crisis, "en") if crisis else (),
    )


def test_a_document_crisis_turn_still_renders_its_legal_answer() -> None:
    response = to_response(
        _localised_with_document_crisis(CrisisKind.DOMESTIC_VIOLENCE),
        "v1",
        5,
        conversation_id="c-1",
    )

    assert response.answer == "Notice is required."
    assert response.sources[0].chunk_id == "IND_central_2385_s12_p0"
    assert response.is_answerable is True


def test_a_document_crisis_turn_also_carries_the_helpline_card() -> None:
    response = to_response(
        _localised_with_document_crisis(CrisisKind.DOMESTIC_VIOLENCE),
        "v1",
        5,
        conversation_id="c-1",
    )

    assert response.crisis_response is not None
    assert "181" in response.crisis_response
    assert "181" in {helpline.number for helpline in response.helplines}


def test_an_ordinary_turn_carries_no_crisis_response() -> None:
    response = to_response(_localised_with_document_crisis(None), "v1", 5, conversation_id="c-1")

    assert response.crisis_response is None


# --- the person's goal is not covered (retrieval quality item 4) ----------


def _localised_goal(
    goal_not_covered: bool, language: str = "en", is_answerable: bool = True
) -> LocalisedAnswer:
    source = Source(
        chunk_id="transfer", source_url="https://indiacode.nic.in/t", kind=ChunkKind.PROVISION
    )
    answer = ValidatedAnswer(
        unverified_summary="unverified model prose -- must never render" if is_answerable else None,
        claims=(Claim(text="A case can be transferred.", chunk_ids=("transfer",)),),
        sources=(source,),
        is_answerable=is_answerable,
        goal_not_covered=goal_not_covered,
    )
    return LocalisedAnswer(
        answer=answer, english_answer=answer, language=language,
        english_query="q", crisis=None, footer="NALSA: 15100",
    )


_CONVERSATION = "00000000-0000-0000-0000-000000000000"


def test_an_uncovered_goal_leads_the_answer_with_the_fixed_notice() -> None:
    response = to_response(_localised_goal(True), "v1", 5, conversation_id=_CONVERSATION)

    notice, _, rest = response.answer.partition("\n\n")
    assert notice.startswith("We could not find a source that directly covers what you are trying to do.")
    assert rest == "A case can be transferred."
    assert "unverified model prose" not in response.answer


def test_the_uncovered_goal_notice_is_static_hindi_for_a_hindi_turn() -> None:
    response = to_response(
        _localised_goal(True, language="hi"), "v1", 5, conversation_id=_CONVERSATION
    )

    assert "We could not" not in response.answer
    assert response.answer.startswith("हमें ऐसा कोई स्रोत नहीं मिला")


def test_a_covered_goal_renders_no_notice() -> None:
    response = to_response(_localised_goal(False), "v1", 5, conversation_id=_CONVERSATION)

    assert response.answer == "A case can be transferred."


def test_an_unanswerable_turn_keeps_only_the_no_verifiable_answer_message() -> None:
    response = to_response(
        _localised_goal(True, is_answerable=False), "v1", 5, conversation_id=_CONVERSATION
    )

    assert response.answer == "We could not find a verifiable answer to this question in the corpus."


# --- a state's own law was not found: general answer + notice ---------------


def _localised_state_gap(
    state: str | None, language: str = "en", goal_not_covered: bool = False
) -> LocalisedAnswer:
    source = Source(
        chunk_id="kerala", source_url="https://indiacode.nic.in/k", kind=ChunkKind.PROVISION
    )
    answer = ValidatedAnswer(
        unverified_summary="unverified model prose -- must never render",
        claims=(Claim(text="Under the Kerala Act, abandonment is a ground.", chunk_ids=("kerala",)),),
        sources=(source,),
        is_answerable=True,
        goal_not_covered=goal_not_covered,
        state_law_not_found=state,
    )
    return LocalisedAnswer(
        answer=answer, english_answer=answer, language=language,
        english_query="q", crisis=None, footer="NALSA: 15100",
    )


def test_a_state_gap_leads_the_general_answer_with_a_notice_naming_the_state() -> None:
    response = to_response(_localised_state_gap("Haryana"), "v1", 5, conversation_id=_CONVERSATION)

    notice, _, rest = response.answer.partition("\n\n")
    assert notice.startswith("We could not find Haryana's own law on every part of this in our sources.")
    assert "general" in notice
    assert rest == "Under the Kerala Act, abandonment is a ground."
    assert "unverified model prose" not in response.answer


def test_the_state_gap_notice_is_static_hindi_for_a_hindi_turn() -> None:
    response = to_response(
        _localised_state_gap("Haryana", language="hi"), "v1", 5, conversation_id=_CONVERSATION
    )

    assert "We could not" not in response.answer
    assert response.answer.startswith("हमें हमारे स्रोतों में इस विषय के हर हिस्से पर Haryana")


def test_both_notices_lead_state_first_when_both_flags_are_set() -> None:
    response = to_response(
        _localised_state_gap("Haryana", goal_not_covered=True), "v1", 5, conversation_id=_CONVERSATION
    )

    first, second, rest = response.answer.split("\n\n")
    assert first.startswith("We could not find Haryana's own law")
    assert second.startswith("We could not find a source that directly covers")
    assert rest == "Under the Kerala Act, abandonment is a ground."


def test_no_state_gap_renders_no_notice() -> None:
    response = to_response(_localised_state_gap(None), "v1", 5, conversation_id=_CONVERSATION)

    assert response.answer == "Under the Kerala Act, abandonment is a ground."


def test_a_source_card_publishes_whether_the_authority_binds() -> None:
    """`SourceCard` mirrors `openlaw.answers.validate.Source` field for field.
    The browser must never have to infer whether a citation governs the reader
    -- the same class of defect as inferring a citation's kind from its
    hostname, which is why `kind` is on this shape at all."""
    card = SourceCard(
        chunk_id="KAHC_1",
        source_url="https://s3.amazonaws.com/KAHC_1",
        kind=ChunkKind.JUDGMENT,
        case_id="KA-1",
        court_code="29_3",
        authority=Authority.PERSUASIVE,
    )
    assert card.authority is Authority.PERSUASIVE
    assert card.model_dump()["authority"] == "persuasive"


def test_a_source_card_binds_by_default() -> None:
    """Every citation produced without a jurisdiction genuinely binds: central
    statutes, the reader's own state's statutes, and the Supreme Court."""
    card = SourceCard(
        chunk_id="a1",
        source_url="https://indiacode.nic.in/a1",
        kind=ChunkKind.PROVISION,
    )
    assert card.authority is Authority.BINDING


def test_a_source_card_publishes_whether_its_link_is_the_official_text() -> None:
    hosted = SourceCard(
        chunk_id="mca",
        source_url="https://acts-india.vaquill.ai/REG_MCA_x/act.pdf",
        kind=ChunkKind.PROVISION,
        official_source=False,
    )
    assert hosted.model_dump()["official_source"] is False
    assert SourceCard(chunk_id="a1", source_url="https://indiacode.nic.in/a1", kind=ChunkKind.PROVISION).official_source is True


def test_a_chunk_id_written_into_claim_text_never_reaches_the_reader() -> None:
    """Seen live: "...restore the case (REG_TRIB_CAT_211procedurerules1987_s015)."
    The citation is the source card; a raw id in the sentence is noise."""
    from openlaw.answers.schema import Claim
    from openlaw.api.schemas import render_claim_answer

    claims = (
        Claim(text="The Tribunal shall restore the case (REG_TRIB_CAT_x_s015).", chunk_ids=("REG_TRIB_CAT_x_s015",)),
        Claim(text="The appeal was restored [2007_INSC_341_000] on cause shown.", chunk_ids=("2007_INSC_341_000",)),
        Claim(text="See 2019_INSC_147_002 for the costs.", chunk_ids=("2019_INSC_147_002",)),
    )

    rendered = render_claim_answer(claims, "en")

    assert "REG_TRIB_CAT_x_s015" not in rendered and "2007_INSC_341_000" not in rendered and "2019_INSC_147_002" not in rendered
    assert "The Tribunal shall restore the case." in rendered
    assert "The appeal was restored on cause shown." in rendered


def test_text_that_merely_resembles_an_id_is_left_alone() -> None:
    from openlaw.answers.schema import Claim
    from openlaw.api.schemas import render_claim_answer

    claims = (Claim(text="Section 13(2) of the Act (as amended in 2016) applies.", chunk_ids=("acts_s13",)),)

    assert render_claim_answer(claims, "en") == "Section 13(2) of the Act (as amended in 2016) applies."


# --- Two-part answers plan, Task 6: guidance on the wire --------------------

from openlaw.answers.guidance import Guidance, GuidanceStep  # noqa: E402

_GUIDANCE = Guidance(
    summary="Ask for a written notice.",
    steps=(GuidanceStep(text="Ask the officers for it in writing.", claim_refs=(1,)),),
    contacts=("legal_aid", "cyber_crime"),
    ask_a_lawyer=("Can they question him at home?",),
)


def _a_source() -> Source:
    return Source(chunk_id="s1", source_url="https://www.indiacode.nic.in/x", kind=ChunkKind.PROVISION)


def test_guidance_reaches_the_client_with_contacts_resolved() -> None:
    localised = _localised_with(_a_source()).model_copy(update={"guidance": _GUIDANCE})

    guidance = to_response(localised, "v1", 5, conversation_id="c-1").guidance

    assert guidance.summary == "Ask for a written notice."
    assert guidance.steps[0].claim_refs == (1,)
    assert guidance.ask_a_lawyer == ["Can they question him at home?"]
    assert [(c.label, c.phone, c.url) for c in guidance.contacts] == [
        ("Free legal aid (NALSA)", "15100", None),
        ("Cyber crime helpline", "1930", "https://cybercrime.gov.in"),
    ]


def test_guidance_contacts_are_labelled_in_hindi_for_a_hindi_answer() -> None:
    localised = _localised_with(_a_source()).model_copy(update={"guidance": _GUIDANCE, "language": "hi"})

    contacts = to_response(localised, "v1", 5, conversation_id="c-1").guidance.contacts

    assert contacts[0].label == "मुफ़्त कानूनी सहायता (NALSA)"


def test_an_answer_without_guidance_sends_null() -> None:
    payload = to_response(_localised_with(_a_source()), "v1", 5, conversation_id="c-1").model_dump(mode="json")

    assert payload["guidance"] is None
