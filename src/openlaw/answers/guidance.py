"""Practical guidance: "What you can do", shown before "What the law says".

The cited answer says what the law is; this says what the person can do
about it -- a short read of their position, next steps, who to contact and
what to ask a lawyer. It is model prose that is NOT validated against
chunks, unlike every claim in the answer, so it is boxed in:

- It is written only from the answer's already-validated claims and the
  person's question, and may point at law only by claim number
  (`GuidanceStep.claim_refs`), never by stating it.
- It names contacts only by key into `openlaw.answers.contacts.CONTACTS`;
  the number and link are rendered from that vetted table.
- `openlaw.answers.guidance_guard` then removes anything that still looks
  like law (sections, Acts, cases, penalties) or a contact detail.
- It is labelled "Practical guidance, not legal advice." on screen.

**It never raises and never blocks an answer.** Any failure, timeout or
malformed reply returns None and the turn is shown exactly as before. An
answer with no validated claims gets `FALLBACK_GUIDANCE` (legal aid only)
with no model call: with no law to build on there is nothing to reason from.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from openlaw.answers.contacts import CONTACTS
from openlaw.answers.models import LLMAdapter, ModelRegistry, ModelRole
from openlaw.answers.validate import ValidatedAnswer

logger = logging.getLogger(__name__)

GUIDANCE_TIMEOUT_SECONDS = 20.0
#: The translation of guidance is bounded too, so a Hindi answer is never held
#: past the browser's 120 s limit by optional guidance (final review).
GUIDANCE_TRANSLATION_TIMEOUT_SECONDS = 15.0
#: Six steps from a verbose model overran 700 tokens mid-JSON (live check).
GUIDANCE_MAX_TOKENS = 1500
#: The question is context, not the subject; the claims are always sent whole.
GUIDANCE_QUESTION_CHARS = 4000
MAX_GUIDANCE_STEPS = 6
MAX_LAWYER_QUESTIONS = 3

#: Bounded calls that time out are abandoned but keep their worker until the
#: provider answers; 8 leaves headroom for two stages per turn under a slowdown.
_GUIDANCE_WORKERS = 8
#: Shared with `openlaw.language.translate.translate_guidance`.
GUIDANCE_EXECUTOR = ThreadPoolExecutor(
    max_workers=_GUIDANCE_WORKERS, thread_name_prefix="guidance"
)


class GuidanceStep(BaseModel):
    """One thing the person can do, optionally pointing at numbered claims."""

    model_config = ConfigDict(frozen=True)

    text: str = Field(min_length=1)
    #: 1-based indices into the answer's validated claims.
    claim_refs: tuple[int, ...] = ()


class Guidance(BaseModel):
    """The "What you can do" part of an answer."""

    model_config = ConfigDict(frozen=True)

    summary: str = Field(min_length=1)
    steps: tuple[GuidanceStep, ...] = ()
    contacts: tuple[str, ...] = ()
    ask_a_lawyer: tuple[str, ...] = ()


FALLBACK_GUIDANCE = Guidance(
    summary=(
        "We could not find the law on this in our sources, so we cannot "
        "suggest specific steps. A free legal aid lawyer can look at your "
        "situation."
    ),
    contacts=("legal_aid",),
)

GUIDANCE_SYSTEM_PROMPT = f"""\
You help a person in India understand what they can practically do about \
their situation. You are given their question and numbered legal points \
that have already been checked against Indian law.

Write in plain, kind, simple English:
- "summary": two or three sentences on where they stand.
- "steps": up to {MAX_GUIDANCE_STEPS} concrete things they can do, most urgent \
first, each under 30 words. When a step relies on a legal point, put that point's number in \
"claim_refs" instead of restating the law.
- "contacts": which of these contacts would help, by key only: \
{", ".join(sorted(CONTACTS))}.
- "ask_a_lawyer": up to {MAX_LAWYER_QUESTIONS} short questions to ask a lawyer.

Rules:
- Do not cite law yourself: no Act names, section, article or rule numbers, \
case names, or punishments. Refer to the numbered points instead.
- Never contradict the numbered points, and never add legal rules they do \
not contain.
- Never write a phone number, website, email or address; use contact keys.
- Do not promise outcomes. Do not tell them to break the law or use force.
- Practical steps such as keeping records, getting a medical examination, \
asking for things in writing or seeing a lawyer are welcome.

Respond with strict JSON only, matching the given schema."""

GUIDANCE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "claim_refs": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["text", "claim_refs"],
                "additionalProperties": False,
            },
        },
        "contacts": {"type": "array", "items": {"type": "string", "enum": sorted(CONTACTS)}},
        "ask_a_lawyer": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "steps", "contacts", "ask_a_lawyer"],
    "additionalProperties": False,
}


def _guidance_input(question: str, answer: ValidatedAnswer) -> str:
    points = "\n".join(f"{i}. {claim.text}" for i, claim in enumerate(answer.claims, start=1))
    return f"Question:\n{question[:GUIDANCE_QUESTION_CHARS]}\n\nLegal points:\n{points}"


def _parse_guidance(payload: str) -> Guidance:
    """Parse the model's JSON, capping list lengths; raises on any mismatch."""
    data = json.loads(payload)
    if not isinstance(data, dict) or set(data) != set(GUIDANCE_SCHEMA["required"]):
        raise ValueError("guidance is not an object with exactly the schema's keys")
    # A blank item would fail validation and lose ALL the guidance (and break
    # the translation parse), so it is dropped here instead.
    steps = [step for step in data["steps"] if isinstance(step, dict) and str(step.get("text", "")).strip()]
    questions = [q for q in data["ask_a_lawyer"] if isinstance(q, str) and q.strip()]
    data["steps"] = steps[:MAX_GUIDANCE_STEPS]
    data["ask_a_lawyer"] = questions[:MAX_LAWYER_QUESTIONS]
    return Guidance.model_validate(data)


def generate_guidance(
    question: str,
    answer: ValidatedAnswer,
    adapter: LLMAdapter,
    registry: ModelRegistry,
    timeout_seconds: float = GUIDANCE_TIMEOUT_SECONDS,
) -> Guidance | None:
    """Guidance for `answer`, `FALLBACK_GUIDANCE` when it has no claims, or
    None on any failure. Never raises -- see the module docstring."""
    if not answer.claims:
        return FALLBACK_GUIDANCE
    future = GUIDANCE_EXECUTOR.submit(
        adapter.complete,
        model=registry.for_role(ModelRole.GENERATOR),
        system=GUIDANCE_SYSTEM_PROMPT,
        messages=[
            {"role": "user", "content": [{"type": "text", "text": _guidance_input(question, answer)}]}
        ],
        output_schema=GUIDANCE_SCHEMA,
        max_tokens=GUIDANCE_MAX_TOKENS,
    )
    try:
        return _parse_guidance(future.result(timeout=timeout_seconds).text)
    except FutureTimeoutError:
        future.cancel()
        logger.warning("guidance timed out after %.1fs; answering without it.", timeout_seconds)
    except ValidationError as error:
        # Field locations and error types only, never values: they can echo
        # the person's own words.
        fields = ", ".join(".".join(map(str, e["loc"])) + f" ({e['type']})" for e in error.errors())
        logger.warning("guidance reply was invalid; answering without it. fields=%s", fields)
    except ValueError as error:
        logger.warning("guidance reply was invalid; answering without it. error=%s", type(error).__name__)
    except Exception as error:
        logger.warning("guidance failed; answering without it. error=%s: %s", type(error).__name__, error)
    return None
