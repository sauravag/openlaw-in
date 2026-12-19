# Two-Part Answers ("What you can do" + "What the law says") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every answered question shows practical, plain-language guidance first ("What you can do"), then today's cited legal answer ("What the law says"), with retrieval that finds the right law more often.

**Architecture:** Three additions to the existing pipeline. (1) The existing query rewrite (`openlaw.answers.query_rewrite`) becomes a stronger issue-spotter that may name likely Acts, sections and landmark cases as *search text only*. (2) A new guidance step runs after `generate_turn` on the validated English claims and the person's question, producing a structured `Guidance` (summary, steps, contact keys, questions for a lawyer); a guard strips anything that looks like law or a phone number, so all law stays in part two and all contacts come from a vetted list. (3) The guidance is translated, stored, returned by `/ask` and rendered above the cited answer.

**Tech Stack:** Python 3.14 / FastAPI / Pydantic / SQLAlchemy + Alembic; Next.js 16 / React / Vitest.

**Spec:** this conversation, 2026-12-17/18 (user approved direction: guidance first, then the law). Rulings without a written spec are recorded in Global Constraints.

## Global Constraints

- Order on screen: crisis response (if any) → **"What you can do"** → **"What the law says"** → sources.
- Exact copy (en): heading `What you can do`; heading `What the law says`; label under the first heading `Practical guidance, not legal advice.` (hi): `आप क्या कर सकते हैं` / `क़ानून क्या कहता है` / `व्यावहारिक मार्गदर्शन, क़ानूनी सलाह नहीं।`
- The guidance never contains law: no Act names, section/article/rule numbers, case names, or punishments. A step may point to law only as a reference to a validated claim (`claim_refs`, 1-based indices into the answer's claims).
- The guidance never contains a phone number, URL or email. Contacts are keys into the vetted `CONTACTS` directory; the API and UI render the number/URL from the directory.
- The guidance step never blocks or fails an answer: any error, timeout or invalid output → `guidance = None`, and the turn is returned exactly as today.
- Crisis-only turns (no legal answer) get no guidance. Unanswerable turns get the fixed fallback guidance (legal-aid contact only), no LLM call.
- Guidance uses `ModelRole.GENERATOR`, `max_tokens=700`, bounded by `GUIDANCE_TIMEOUT_SECONDS = 20.0`; it runs on the same adapter as the turn (so BYOK users pay for it with their own key).
- The rewrite stays search-only: rewritten queries never reach the generator prompt, the answer or the response.
- No change to MCP tools or the corpus.

## Review Focus

1. **Guidance contradicting the cited law** (e.g. "you must go to the station" when claim 2 says she need not) — the guidance prompt receives the claims verbatim and is told never to contradict them; Task 3 has a test that the prompt contains every validated claim's text.
2. **A step that references a claim that was dropped by validation** — Task 4 drops `claim_refs` outside `1..len(claims)` and drops a step left with an invalid ref.
3. **Old conversations stored before this change** (no `guidance` column value) — Task 6 test: reading such a turn returns `guidance: null` and the web renders today's layout.
4. **Translation of guidance fails while the answer translates** — Task 5 test: guidance falls back to `None` in that language rather than showing English inside a Hindi answer.
5. **A 10,000-character question** — Task 3 test: the guidance input truncates the question to `GUIDANCE_QUESTION_CHARS = 4000` with the claims always included in full.

---

### Task 1: Stronger issue-spotting before retrieval

**Files:**
- Modify: `src/openlaw/answers/query_rewrite.py` (`REWRITE_SYSTEM_PROMPT`, `MAX_REWRITE_QUERIES`, `REWRITE_TIMEOUT_SECONDS`)
- Modify: `src/openlaw/evaluation/dataset.py` (add cases)
- Test: `tests/answers/test_query_rewrite.py`, `tests/evaluation/test_dataset.py`

**Interfaces:**
- Produces: unchanged `rewrite_query(english_query, adapter, registry, previous_question=None) -> tuple[str, ...]`, now returning up to 4 queries.

- [ ] **Step 1: Write the failing tests**

```python
def test_up_to_four_queries_are_kept() -> None:
    assert MAX_REWRITE_QUERIES == 4  # and a 4-item JSON payload parses to 4 queries

def test_the_prompt_allows_naming_likely_acts_and_sections() -> None:
    assert "name the Act, section or landmark case" in REWRITE_SYSTEM_PROMPT
    assert "Do not answer the question" in REWRITE_SYSTEM_PROMPT

def test_rewrite_timeout_is_eight_seconds() -> None:
    assert REWRITE_TIMEOUT_SECONDS == 8.0
```

And in the evaluation dataset, six new cases taken from questions that failed on 2026-12-16/18 (HRA rent agreement; police "for questioning" at home; certified copy for an LPA; false traffic challan; sister's false DV threat; abusive adult son), each with the expected source ids OpenLaw found when the question was phrased legally.

- [ ] **Step 2: Run — expect FAIL** (`pytest tests/answers/test_query_rewrite.py -v`)
- [ ] **Step 3: Implement.** Prompt adds: "Where you can, name the Act, section or landmark case a lawyer would look up (for example: "Bharatiya Nagarik Suraksha Sanhita section 179 attendance of witnesses"); this is search text only." Keep every existing rule. `MAX_REWRITE_QUERIES = 4`, `REWRITE_TIMEOUT_SECONDS = 8.0`; update the schema's `maxItems`.
- [ ] **Step 4: Run tests — expect PASS.** Then run `python -m openlaw.evaluation.retrieval_eval` before and after on the full dataset. **Acceptance:** recall@k on the existing cases does not drop, and at least 4 of the 6 new cases retrieve an expected source. Record both numbers in the commit body.
- [ ] **Step 5: Commit** `feat: issue-spotting rewrite may name likely Acts and sections`

### Task 2: Vetted contacts directory

**Files:**
- Create: `src/openlaw/answers/contacts.py`
- Test: `tests/answers/test_contacts.py`

**Interfaces:**
- Produces: `class Contact(BaseModel)` with `key: str`, `label: str`, `label_hi: str`, `phone: str | None`, `url: str | None`, `source_url: str`, `verified_on: date`; `CONTACTS: dict[str, Contact]`; `contacts_for(keys: Iterable[str]) -> tuple[Contact, ...]` (unknown keys dropped, order kept, duplicates removed).

- [ ] **Step 1: Failing tests** — every contact has `phone or url`; every `source_url` is `https` on a `.gov.in`/`.nic.in` host; `contacts_for(["legal_aid", "nope", "legal_aid"])` returns one `legal_aid`.
- [ ] **Step 2: Run — expect FAIL.**
- [ ] **Step 3: Implement** with these keys only: `emergency` (112), `legal_aid` (NALSA 15100, reuse `NALSA_HELPLINE`), `women_helpline` (181), `mental_health` (Tele-MANAS 14416), `cyber_crime` (1930 + `https://cybercrime.gov.in`), `elder_helpline` (Elderline 14567), `child_helpline` (1098). **Each number is checked against its official government page before commit; `source_url` records that page.** Reuse the labels already in `openlaw.answers.escalation._HELPLINE_LABELS` where they exist rather than duplicating copy.
- [ ] **Step 4: Run — expect PASS.**
- [ ] **Step 5: Commit** `feat: vetted contacts directory for practical guidance`

### Task 3: Guidance generation

**Files:**
- Create: `src/openlaw/answers/guidance.py`
- Test: `tests/answers/test_guidance.py`

**Interfaces:**
- Consumes: `CONTACTS` keys (Task 2); `ValidatedAnswer` claims (existing).
- Produces:
  - `class GuidanceStep(BaseModel)`: `text: str`, `claim_refs: tuple[int, ...] = ()`
  - `class Guidance(BaseModel)`: `summary: str`, `steps: tuple[GuidanceStep, ...]`, `contacts: tuple[str, ...]`, `ask_a_lawyer: tuple[str, ...]`
  - `FALLBACK_GUIDANCE: Guidance` (summary in fixed copy, no steps, `contacts=("legal_aid",)`)
  - `generate_guidance(question: str, answer: ValidatedAnswer, adapter: LLMAdapter, registry: ModelRegistry) -> Guidance | None`
  - Constants: `GUIDANCE_TIMEOUT_SECONDS = 20.0`, `GUIDANCE_MAX_TOKENS = 700`, `GUIDANCE_QUESTION_CHARS = 4000`, `MAX_GUIDANCE_STEPS = 6`, `MAX_LAWYER_QUESTIONS = 3`.

- [ ] **Step 1: Failing tests** (fake adapter):
  - the user prompt contains every validated claim's text, numbered from 1, and the question truncated to 4000 chars;
  - the system prompt forbids law citations, phone numbers and contradicting the numbered points, and lists exactly the `CONTACTS` keys;
  - a valid JSON reply parses into `Guidance` with at most 6 steps and 3 lawyer questions;
  - adapter raising, timing out, or returning malformed JSON → `None`;
  - an answer with no claims → `FALLBACK_GUIDANCE` and the adapter is not called.
- [ ] **Step 2: Run — expect FAIL.**
- [ ] **Step 3: Implement** one `ModelRole.GENERATOR` call under a strict JSON schema, bounded like `query_rewrite` (its own small executor). Log failures at WARNING without the question text.
- [ ] **Step 4: Run — expect PASS.**
- [ ] **Step 5: Commit** `feat: generate practical guidance from validated claims`

### Task 4: Guidance guard

**Files:**
- Create: `src/openlaw/answers/guidance_guard.py`
- Test: `tests/answers/test_guidance_guard.py`

**Interfaces:**
- Consumes: `Guidance` (Task 3), `CONTACTS` (Task 2).
- Produces: `guard_guidance(guidance: Guidance, claim_count: int) -> Guidance | None`

- [ ] **Step 1: Failing tests** — a step or lawyer question is **dropped** when it contains: `section 12`, `Section 179(2)`, `Article 21`, `Rule 139`, an `X v. Y` case name, `Act, 2005`, `Sanhita`, `Code of`, `₹`/`Rs` with an amount, `imprisonment`, a run of 3+ digits, `http`, `www.`, or `@`; `claim_refs` outside `1..claim_count` are removed and a step whose only refs were invalid is dropped; unknown contact keys are removed; a summary that fails the same checks → whole guidance `None`; guidance left with no summary → `None`. A clean guidance passes through unchanged.
- [ ] **Step 2: Run — expect FAIL.**
- [ ] **Step 3: Implement** with compiled regexes in one tuple `_LAW_OR_CONTACT_PATTERNS`; pure function, no I/O.
- [ ] **Step 4: Run — expect PASS.**
- [ ] **Step 5: Commit** `feat: guard guidance against law citations and invented contacts`

### Task 5: Pipeline and translation

**Files:**
- Modify: `src/openlaw/language/pipeline.py` (`LocalisedAnswer`, `_answer_turn`, `_answer_crisis_turn`)
- Modify: `src/openlaw/language/translate.py` (`translate_answer`)
- Test: `tests/language/test_pipeline.py`, `tests/language/test_translate.py`

**Interfaces:**
- Produces: `LocalisedAnswer.guidance: Guidance | None = None` (in the reply language) and `LocalisedAnswer.english_guidance: Guidance | None = None`.

- [ ] **Step 1: Failing tests** — an answered English turn carries guarded guidance; a crisis turn with no legal answer has `guidance is None`; a crisis turn that is also answered keeps `crisis` set and carries guidance; a Hindi turn translates `summary`, step texts and lawyer questions but not `claim_refs` or `contacts`; a translation failure for guidance yields `guidance=None` while the answer is still translated.
- [ ] **Step 2: Run — expect FAIL.**
- [ ] **Step 3: Implement:** after `generate_turn`, call `guard_guidance(generate_guidance(...), len(claims))` on the English result; translate in the same `translate_answer` call path.
- [ ] **Step 4: Run — expect PASS.**
- [ ] **Step 5: Commit** `feat: practical guidance in the answer pipeline`

### Task 6: API and storage

**Files:**
- Modify: `src/openlaw/api/schemas.py` (`GuidanceCard`, `AskResponse.guidance`, `to_response`, conversation turn view)
- Modify: `src/openlaw/db/models.py` (`Message.guidance: Mapped[dict | None] = mapped_column(JSON, nullable=True)`)
- Create: `migrations/versions/<rev>_message_guidance.py`
- Modify: `src/openlaw/api/turns.py` (`persist_turn`, conversation read)
- Test: `tests/api/test_schemas.py`, `tests/api/test_routes.py`, `tests/db/test_migrations.py`

**Interfaces:**
- Produces: `class ContactCard(BaseModel)`: `label`, `phone`, `url`; `class GuidanceCard(BaseModel)`: `summary`, `steps: list[GuidanceStep]`, `contacts: list[ContactCard]`, `ask_a_lawyer: list[str]`; `AskResponse.guidance: GuidanceCard | None = None`. Contacts are resolved from `CONTACTS` in the response language (`label_hi` for `hi`).

- [ ] **Step 1: Failing tests** — `/ask` returns `guidance` with resolved contacts; a stored turn round-trips its guidance through `GET` of the conversation; a message row with `guidance NULL` (written before this change) reads back as `guidance: null`; the migration upgrades and downgrades cleanly.
- [ ] **Step 2: Run — expect FAIL.**
- [ ] **Step 3: Implement**; the migration only adds a nullable column (no backfill).
- [ ] **Step 4: Run — expect PASS**, plus `alembic upgrade head` against the local Postgres.
- [ ] **Step 5: Commit** `feat: return and store practical guidance`

### Task 7: Web — guidance first, then the law

**Files:**
- Create: `web/components/GuidanceView.tsx`
- Modify: `web/components/AnswerView.tsx`, `web/lib/types.ts`, `web/lib/strings.ts`
- Test: `web/components/__tests__/GuidanceView.test.tsx`, `web/components/__tests__/AnswerView.test.tsx`

**Interfaces:**
- Consumes: `guidance` on `AnswerData` and on conversation turns (Task 6).
- Produces: `GuidanceView({ guidance, language }: { guidance: GuidanceData; language: string })`; strings `guidanceHeading`, `guidanceLabel`, `lawHeading`, `askALawyerHeading`, `contactsHeading` (en + hi, copy from Global Constraints).

- [ ] **Step 1: Failing tests** — with guidance: the "What you can do" heading comes before "What the law says" in document order, and any crisis block comes before both; steps render as an ordered list; a step with `claim_refs: [2]` shows "See point 2" linking to the second claim; contacts render as `tel:` / external links; without guidance the view is exactly today's (no new headings); Hindi copy renders.
- [ ] **Step 2: Run — expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run — expect PASS**, plus `npx tsc --noEmit` and `npm run check:mode-a-bundle` after a build.
- [ ] **Step 5: Commit** `feat: show practical guidance before the cited law`

### Task 8: Live check on real questions

**Files:**
- Create: `scripts/guidance_smoke.py`
- Modify: `README.md` (answers section: the two parts and their guardrails)

- [ ] **Step 1:** `guidance_smoke.py` runs the six Task 1 questions plus three earlier successes (police questioning rights, bedridden father-in-law, loan limitation) through `build_conversation_answer_fn` and prints, per question: outcome kind, number of claims, guidance step count, contacts, and any step the guard dropped.
- [ ] **Step 2:** Run it with the real model. **Acceptance:** every answered question has guidance; no printed guidance contains a citation or number; the domestic-violence and blackmail questions keep their crisis response on top.
- [ ] **Step 3:** Update the README; commit `docs: two-part answers`.
