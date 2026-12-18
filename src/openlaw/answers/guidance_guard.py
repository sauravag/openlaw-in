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
    # Sanhita, imprisonment. `\d` above already matches Devanagari digits.
    re.compile(r"धारा|अधिनियम|अनुच्छेद|संहिता|कारावास"),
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


def guard_guidance(guidance: Guidance, claim_count: int) -> Guidance | None:
    """`guidance` with every unsafe part removed, or None if the summary is unsafe."""
    if not _is_clean(guidance.summary):
        return None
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
    return Guidance(summary=guidance.summary, steps=steps, contacts=contacts, ask_a_lawyer=questions)
