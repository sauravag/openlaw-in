"""Live check of two-part answers on real questions, with the real model.

Runs each question through the production answer function
(`build_conversation_answer_fn`, which turns guidance on) and prints, per
question: outcome, claim count, guidance step count, contacts, and whether
any guidance text would trip the guard's law/contact patterns (it never
should: the guard has already run). Exits non-zero if any answered question
lacks guidance or any guidance text is unclean.

Run from the main checkout (it needs `.env`), with this tree's code:

    PYTHONPATH=<tree>/src .venv/bin/python <tree>/scripts/guidance_smoke.py
"""

from __future__ import annotations

import sys

from openlaw.answers.guidance_guard import _is_clean
from openlaw.api.deps import build_conversation_answer_fn
from openlaw.config import get_settings

QUESTIONS: dict[str, tuple[str, str | None]] = {
    "hra": ("Is a registered rent agreement mandatory for HRA in Gurgaon? Company informing 3 weeks before joining.", "Haryana"),
    "police": ("2 men claiming to be police came to my house to take my brother for questioning. What are my rights?", None),
    "lpa_copy": ("My case in Delhi High Court was dismissed in limine on Dec 1. To file an LPA we need the order copy but my counsel cannot get it. Is there any way to get it faster?", "Delhi"),
    "challan": ("Traffic police filed two Rs 1000 challans against my father, a school cab driver, because he refused to pay a bribe. He has all documents and wears his seat belt. What can we do?", "Delhi"),
    "false_dv": ("My sister keeps hitting my father and me and threatens to file a false domestic violence complaint against us. We want her to stay away from our home. How can we protect ourselves legally?", None),
    "abusive_son": ("My 34 year old brother got drunk and assaulted my parents who are in their 60s and me, and demands money and cars from my father. Can we get him removed from my parents' house and get protection?", None),
    "police_rights": ("When police come to question someone at home without any written notice, what are that person's rights?", None),
    "father_in_law": ("My bedridden father-in-law owns his house, but his son and daughter-in-law treat him badly and want us to take him away. What are his rights?", "Karnataka"),
    "loan": ("My father paid a friend's debts between 2007 and 2012 with no written agreement. Can we still recover the money?", "Karnataka"),
}


def _texts(guidance) -> list[str]:
    return [guidance.summary, *(s.text for s in guidance.steps), *guidance.ask_a_lawyer]


def main() -> int:
    answer_fn = build_conversation_answer_fn(get_settings())
    failures = 0
    for key, (question, state) in QUESTIONS.items():
        result = answer_fn(question, None, state)
        answered = result.answer.is_answerable
        guidance = result.guidance
        unclean = [t for t in _texts(guidance) if not _is_clean(t)] if guidance else []
        missing = answered and guidance is None
        failures += bool(unclean) + bool(missing)
        print(
            f"{key}\tanswered={answered}\tcrisis={result.crisis.value if result.crisis else '-'}"
            f"\tclaims={len(result.answer.claims)}"
            f"\tsteps={len(guidance.steps) if guidance else '-'}"
            f"\tcontacts={','.join(guidance.contacts) if guidance else '-'}"
            f"\tunclean={len(unclean)}{'\tMISSING GUIDANCE' if missing else ''}",
            flush=True,
        )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
