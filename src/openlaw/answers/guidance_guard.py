"""Keep law and contact details out of the practical guidance.

The guidance is unvalidated model prose (`openlaw.answers.guidance`), so
nothing in it may look like a legal rule or a way to reach someone, in
English or (after translation) Hindi: law
belongs only in the validated claims, and contacts only in
`openlaw.answers.contacts.CONTACTS`. This guard is deliberately blunt --
it drops a whole step or lawyer question that matches any pattern rather
than trying to repair it, and drops the whole guidance if the summary does.
Pure: no I/O, no model.
"""

from __future__ import annotations

import logging
import re

from openlaw.answers.contacts import CONTACTS
from openlaw.answers.guidance import Guidance, GuidanceStep

logger = logging.getLogger(__name__)

_LAW_OR_CONTACT_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Provisions: "section 12", "Section 179(2)", "Article 21", "Rule 139".
    re.compile(r"\b(?:sections?|sec\.|articles?|rules?|order)\s*\d", re.IGNORECASE),
    # Case names: "Lalita Kumari v. State", "X vs. Y".
    re.compile(r"\bvs?\.\s+[A-Z]"),
    # Named statutes: "Domestic Violence Act", "Act, 2005"; not "Act quickly".
    re.compile(r"\b[A-Z][A-Za-z]*\s+Act\b|\bAct,?\s+\d{4}"),
    re.compile(r"\bSanhita\b|\bCode of\b"),
    # Penalties and amounts.
    re.compile(r"(?:₹|\bRs\.?)\s*\d"),
    re.compile(r"\bimprisonment\b", re.IGNORECASE),
    # Phone numbers and other long digit runs, including "5,000".
    re.compile(r"\d[\d,\s-]{2,}\d|\d{3,}"),
    # Links and emails.
    re.compile(r"https?://|\bwww\.|@"),
    # The same in Hindi, because translated guidance is guarded again
    # (`openlaw.language.pipeline._answer_turn`): section, Act, article,
    # Sanhita, imprisonment, jail, punishment, fine; and Marathi "kalam"
    # (section). `\d` above already matches Devanagari digits.
    re.compile(r"धारा|अधिनियम|अनुच्छेद|संहिता|कारावास|जेल|सज़ा|सजा|जुर्माना|कलम"),
    # Law written in words (final review): statute abbreviations, lowercase
    # statute names, "Section" with the number spelled out, case names
    # without the dot, and penalties.
    re.compile(r"\b(?:IPC|BNSS?|BSA|CrPC|CPC|POCSO|PWDV|NI\s+Act)\b"),
    re.compile(
        r"\b(?:violence|procedure|protection|citizens|evidence|contract|limitation|"
        r"technology|corruption|vehicles|rent|tenancy|consumer|marriage|succession|"
        r"maintenance|police|penal)\s+act\b|\bcode\s+of\b|\bsections?\b|\barticles?\s+[a-z]",
        re.IGNORECASE,
    ),
    re.compile(r"\bvs?\.?\s+(?:State|Union)\b"),
    re.compile(r"\b(?:jail|prison|punish\w*|fined|fine\s+of|lakh|crore|penalty)\b", re.IGNORECASE),
    # Deadlines and durations, in digits or words, English and Hindi: a
    # wrong time limit in unvalidated text is as harmful as a wrong law.
    re.compile(
        r"\d+\s*(?:days?|weeks?|months?|years?|hours?|दिन|सप्ताह|हफ़्त|महीन|साल|वर्ष|घंट)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
        r"fifteen|twenty|thirty|forty|sixty|ninety|hundred)[\s-]+"
        r"(?:days?|weeks?|months?|years?|hours?)\b",
        re.IGNORECASE,
    ),
    re.compile(r"(?:एक|दो|तीन|चार|पांच|पाँच|छह|सात|आठ|नौ|दस|तीस)\s+(?:दिन|महीन|साल|वर्ष)"),
)


def _is_clean(text: str) -> bool:
    return not any(pattern.search(text) for pattern in _LAW_OR_CONTACT_PATTERNS)


def _guard_step(step: GuidanceStep, claim_count: int) -> GuidanceStep | None:
    if not _is_clean(step.text):
        return None
    refs = tuple(ref for ref in step.claim_refs if 1 <= ref <= claim_count)
    if step.claim_refs and not refs:
        return None
    return step if refs == step.claim_refs else step.model_copy(update={"claim_refs": refs})


#: Swapped in for a summary that names law, a penalty or a deadline, so one
#: sentence does not cost the person every step (live check, 2026-12-18).
NEUTRAL_SUMMARY = "Here are some practical steps you can take."


def guard_guidance(
    guidance: Guidance, claim_count: int, replace_unsafe_summary: bool = True
) -> Guidance | None:
    """`guidance` with every unsafe part removed.

    An unsafe summary is replaced by `NEUTRAL_SUMMARY` on the English pass;
    after translation (`replace_unsafe_summary=False`) there is no fixed
    summary in that language to fall back to, so the guidance is dropped.
    """
    summary = guidance.summary
    if not _is_clean(summary):
        if not replace_unsafe_summary:
            return None
        logger.info("guidance guard replaced the summary with the neutral one")
        summary = NEUTRAL_SUMMARY
    steps = tuple(
        guarded for step in guidance.steps if (guarded := _guard_step(step, claim_count)) is not None
    )
    contacts = tuple(dict.fromkeys(key for key in guidance.contacts if key in CONTACTS))
    questions = tuple(q for q in guidance.ask_a_lawyer if _is_clean(q))
    if len(steps) < len(guidance.steps) or len(questions) < len(guidance.ask_a_lawyer):
        # Counts only: the dropped text can hold a person's details.
        logger.info(
            "guidance guard dropped %d of %d steps and %d of %d lawyer questions",
            len(guidance.steps) - len(steps),
            len(guidance.steps),
            len(guidance.ask_a_lawyer) - len(questions),
            len(guidance.ask_a_lawyer),
        )
    return Guidance(summary=summary, steps=steps, contacts=contacts, ask_a_lawyer=questions)
