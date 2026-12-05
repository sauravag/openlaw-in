# Test-suite review against the requirement specs — 2026-12-05

**Scope.** All 2,223 Python test functions (2,650 collected) and 841 web tests,
reviewed against 13,764 lines of spec and plan in `docs/superpowers/`. Six
reviewers covered documents, retrieval+answers, API+auth+persistence,
graph+multilingual+redteam, corpus+index+scripts, and the web frontend.

**Verdict.** The suite is unusually strong at the unit level — citation
validation, the fence/sanitiser, crypto, quota atomicity and the trust chain
for published shards are all genuinely well pinned. The weaknesses are at the
seams: nothing runs end to end, CI exercises less than the coverage number
suggests, and several safety-critical paths fail *open*.

"Bug free" is not reachable from a test review. What is reachable: closing the
seams, and fixing the defects below that reviewers found by reading and probing
the code.

---

## 1. Corrections to facts stated earlier in the reviewing session

| Claimed | Actual |
|---|---|
| Coverage is 98.34% of the codebase | `pyproject.toml:74` sets `omit = ["scripts/*"]`. It covers `src/openlaw` only. `validate_corpus.py`, `build_sparse_vectors.py`, `restore_acts_india.py`, `make_fixtures.py` have **no tests at all** |
| Mode A's document HTTP path is untested | It is tested, in `tests/api/test_modes.py` (upload+read in both modes, expiry, signup URL) |
| 263 document tests | ~353, counting `tests/redteam/`, `tests/language/`, `tests/db/` |
| 307 API tests | 448 collected nodes in `tests/api` |
| `tests/api/conftest.py:58` pins auth | It is `:60` |

The substantive Mode A/B finding **held, and is worse than stated**: **0 of
~410 HTTP tests inherit the session mode.** This contradicts the auth plan's
Task 15 Step 1, which required the fixture default to be `auth_enabled=False`
because "the product's default must be the test default, or the default is the
untested path." The deviation is documented at `tests/api/conftest.py:246-252`.

---

## 2. Defects in the persuasive-authority feature (shipped `e8c5e23`)

Four holes, all biased the same way: **every uncertain path resolves to
BINDING**, which is the direction the spec's first anti-goal forbids.

### 2.1 A carried persuasive judgment returns as BINDING on later turns
*Verified by reading.* `_build_fetch_fn` (`api/deps.py:508`) takes no `state`;
`fetch_chunks_by_id` rebuilds chunks via `chunk_from_point`, where `authority`
defaults to `BINDING` (`retrieval/context.py:49`). Turn 1 labels a Karnataka
ruling persuasive; turn 2 re-fetches it and presents it as governing law.
- Add `test_a_carried_judgment_from_another_high_court_stays_persuasive`:
  fetch returns `court_code="29_3"` with state Haryana; assert
  `context.by_id(id).authority is PERSUASIVE` and that it renders under the
  persuasive heading.
- Fix: thread `state`/`court_codes` into `_build_fetch_fn` and re-tag on fetch.

### 2.2 The web tests do not detect the defect they exist to prevent
*Verified by mutation.* Replacing `web/components/SourceList.tsx:183` with
`const binding = sources` leaves **all 16 SourceList tests passing**, including
the 5 added for this feature. A persuasive ruling then appears in *both* groups.
- Add `keeps a non-binding ruling out of the governing group`: assert the
  "Where this comes from" region does **not** contain `KAHC-2018-1`, and that
  exactly one link carries that name.

### 2.3 `AnswerView` still heads a persuasive-only answer "What the law says"
*Reviewer, from code.* `web/components/AnswerView.tsx:68,84-97`.
- Add `does not head an answer "What the law says" when every source is from
  another State`. Expected to fail today.

### 2.4 Unknown authority values fail open
`web/lib/api.ts:88-95` does not validate `authority`, and the filter
`!== 'persuasive'` places any unrecognised value in the governing group.
- Add `an unrecognised authority value never lands in the governing group`.

---

## 3. Defects found outside that feature

Confidence: **[confirmed]** = reproduced in the reviewing session;
**[probed]** = reviewer ran a probe; **[read]** = code reading only.

| # | Defect | Confidence |
|---|---|---|
| 3.1 | A crisis phrase straddling a synthetic page boundary escapes detection. `_paginate` cuts mid-word (`documents/extract.py:413`), `scan_for_crisis` rejoins with `"\n"` (`:267`). 8 of 20 cut offsets turn `SELF_HARM` into `None` | **[confirmed]** |
| 3.2 | PDF, PNG and UTF-16 bytes declared `text/plain` are accepted and charged. PNG stores NUL + U+FFFD; UTF-16 (Notepad "Save as Unicode") becomes mojibake. PDF and DOCX have magic-byte checks; `_extract_text_pages` (`:424`) has none | **[confirmed]** |
| 3.3 | Mode A allows 25 documents per conversation but `/ask` refuses more than 3: `api/turns.py:152` uses the raw cap, `api/artifacts.py:248` the effective one. Found independently by two reviewers | **[probed]** |
| 3.4 | Expired-but-unpurged documents **and** conversations are still served. `documents/store.py:151`, `db/conversations.py:149` have no expiry filter; only the purge cron honours `expires_at` | **[probed]** |
| 3.5 | A still-valid JWT recreates a deleted account via `upsert_user` after `DELETE /account` reports erasure (`api/routes.py:400,612`) | **[read]** |
| 3.6 | `source_url` is validated as `min_length=1` only, so `"N/A"`, `" "` or `javascript:` can reach a citation card (`retrieval/search.py:242`, `retrieval/context.py:55`) | **[read]** |
| 3.7 | A translator timeout discards an already-validated answer instead of degrading to English (`language/translate.py:374`), against the plan's "a translation failure degrades to English, never to silence" | **[probed]** |
| 3.8 | A question in a non-launch language with `language` omitted bypasses the en/hi gate via detection (`language/pipeline.py:741`); `LAUNCH_LANGUAGES` validates only the request field | **[probed]** |
| 3.9 | A `.docx` whose content is in tables loses it: `extract.py:321` reads `document.paragraphs` only. Rent schedules and party details live in tables | **[probed]** |
| 3.10 | A render exception removes every helpline: there is no `app/error.tsx`, and `isConversationTurnCard` (`web/lib/api.ts:216`) never validates `helplines`, so a non-array reaches `.map` | **[read]** |
| 3.11 | Concurrent turns on one conversation lose a turn: `turn_index = len(history)` with no unique constraint (`db/models.py:189`). Quota is charged twice | **[read]** |
| 3.12 | Fetch trusts its checkpoint over Qdrant and never counts what it restored, so a wiped volume yields "DONE" with a partial court (`scripts/fetch_corpus.py:529`) | **[read]** |
| 3.13 | A `--limit` smoke export is marked finished and prints a pin line, producing a valid-looking manifest for a truncated court (`scripts/export_corpus.py:350`) | **[read]** |

---

## 4. One contradiction to resolve by measurement, not by test

Three sources disagree on which model embedded the published statute and
Supreme Court vectors:

- `scripts/build_sc_index.py:136` calls `VoyageEmbedder(api_key)` with no model
  argument, so it defaults to `EMBEDDING_MODEL = "voyage-4"` (`index/embed.py:11`)
- every `manifest.json` hardcodes `embedding_model: "voyage-4-nano"`
  (`scripts/export_corpus.py:384`)
- `retrieval/search.py`'s module docstring states HC is nano-embedded
  "alongside **voyage-4-embedded** acts and Supreme Court judgments"

The live vectors are probably fine — a real cross-model mismatch scores ~15%
top-1, and the Gurgaon tenancy query did return topically-correct rent Acts. But
the published dataset may mislabel 2 of 14 slices, and the README names embedder
mismatch as the single most dangerous failure mode for a downstream user,
because it raises no error.

**Action:** measure one slice (embed a known query with local nano, search
`acts_india_v1` and `sc_judgments_v1`, compare top-1 relevance), then derive the
manifest's `embedding_model` from the builder rather than a literal, and have
`fetch_corpus.py` verify it — `:304-330` currently ignores both model and width,
and a missing `dense_dtype` defaults to pass.

---

## 5. Cross-cutting gaps — the real answer to "is it comprehensive"

### 5.1 CI exercises less than the coverage number suggests
Only a Postgres service is configured. Every Neo4j and Qdrant test skips
permanently, including `tests/retrieval/test_search_integration.py` — so the
persuasive-authority behaviour is pinned only by tests CI never runs. All 56
uncovered graph lines sit inside `with driver.session()` bodies.

Adding a Neo4j service alone will **not** close it:
1. add `neo4j:2026.06.0-community` with `NEO4J_AUTH=neo4j/openlawdev` and
   `NEO4J_PLUGINS=["graph-data-science"]` (3 algorithm tests error without it);
2. make the 8 `test_queries.py` integration tests self-seeding — they currently
   `pytest.skip` on an empty database, so the code stays uncovered anyway;
3. set `OPENLAW_ALLOW_DESTRUCTIVE_TESTS=1` and run the 2 drop tests last;
4. add `OPENLAW_REQUIRE_NEO4J=1` turning the skip into a failure, and pin the
   service in `tests/test_ci_workflow.py` as Postgres is pinned at `:100`.

Also: `tests/conftest.py:181` skips on **any** connection error, so a wrong
password stays green. The locally-"uncovered" `accounts/delete.py:132` and
`db/quota.py:138-139` are artefacts of this — their tests exist but need Postgres.

### 5.2 Nothing runs end to end
Every "document + question" test stubs half the pipeline: the redteam tests use
an `ObedientModel` that bypasses two-pass generation, the language tests
hand-build excerpts, `tests/api/test_conversations.py` asserts rendering over a
canned answer. Consequence: the redteam gate **would not catch a merged-prompt
regression**.

Worse, ~25 `tests/answers/test_generate.py` tests pin `build_retrieval_context`
/ `answer_question` (`generate.py:586-725`), which have **no caller** in `src/`
or `scripts/`. One asserts the opposite of production's `fit_around_reserved`.

**Highest-value single addition:** one test upload → real pipeline → answer,
asserting `document_citations[0]["excerpt_id"]` matches `doc:{id}:p1:0`, no
source `chunk_id` starts with `doc:`, and the legal-pass prompt lacks the
document notice.

### 5.3 The eval harness cannot catch a retrieval regression
`evaluation/retrieval_eval.py:113` calls plain `search(limit=10)` — no
`statute_floor`, no `court_codes`, no rewrites, no pool — so it does not measure
the production path. `EvalQuestion` has no `state` field, so `PERSUASIVE_CEILING`
cannot be tuned as its spec requires. 1 of a required 200 verified questions
exists. All 31 tests use fakes.

**Proposal:** commit ~50 real nano float16 vectors plus queries as a fixture; add
a CI golden test replaying recorded Qdrant responses for ~10 questions, asserting
gold ids survive the pool (e.g. HMA s.21B); add a negative control where queries
from another vector space must score below a floor.

### 5.4 Alembic is never executed
Two plans require `upgrade head` then `downgrade -1` to be clean. Every DB test
uses `Base.metadata.create_all`. (A static model-vs-migration comparison found no
drift today.)
- Add `test_migrations_reach_head_match_models_and_downgrade_to_base(live_engine)`
  in a scratch schema, asserting `compare_metadata(...) == []`.

### 5.5 Published claims are pinned to nothing
No test reads `README.md` or `docs/dataset-card.md` for corpus figures.
Stale **today**: `README.md:74` "two are onboarded"; `:506`/`:629` "the four High
Courts … ~7.15M chunks"; `:634` "79 GB" (also `index/publish.py:3`); `:869`
"25.6 million vectors" (that is the HC-only figure; the total is 26,983,152).

**Proposal — `tests/test_published_corpus_claims.py`:** for the README and the
dataset card, assert the total appears as
`f"{sum(PUBLISHED_POINT_COUNTS.values()):,}"`; each slice row matches its computed
points and GiB; every `(\w+|\d+) (of the \d+ )?High Courts` count resolves to
`len(PUBLISHED_COURT_SLUGS)`; every `([\d.]+) million vectors` equals the real
total; and `set(PUBLISHED_BYTES_PER_POINT) == set(PUBLISHED_POINT_COUNTS)`.
This would have caught the "eight High Courts" drift that survived three
publishes.

### 5.6 Mode A/B coverage is nominal
The matrix runs each suite twice and varies nothing for HTTP or web tests —
per-file web coverage tables are byte-identical between runs. Untested in Mode A
over HTTP: multi-turn history, transcript content, delete, cookie-vs-cookie
ownership, `/ask` with documents.

Also: `scripts/check-mode-a-bundle.mjs` proves 10 strings are absent, not that
auth code is absent — the current build ships "Sign in to keep it", "Signed in
as", "Delete my account" and "Sign out" in a shared chunk via `lib/strings.ts`,
and `/api/auth/session`, `/api/auth/delete-account`, `/api/auth/callback` are not
sentinels. `__tests__/checkModeABundle.test.ts:27` iterates `FORBIDDEN` itself,
so deleting a sentinel deletes its own test.

---

## 6. Vacuous or misdirected tests worth repairing

- `tests/documents/test_document_crisis.py:165` passes if `store_document`'s call
  is deleted — its grep matches the `def` line at `extract.py:218`.
- `tests/test_mode_composition.py:119` ends with `isinstance(client, TestClient)`
  and passes if the limiter key changes.
- `test_the_committed_lock_file_parses_and_pins_nothing_unverified` passes on an
  empty lock file.
- `tests/graph/test_queries.py:289` asserts `len(rows) <= 3`, true of an empty
  result; ~40 Cypher-substring tests pass on semantically broken Cypher.
- `test_extract.py:386` is relative to `MAX_PAGE_CHARS`, so raising the constant
  to 10**9 passes. `CHARS_PER_TEXT_PAGE`, `MAX_PAGE_CHARS` and `MAX_HISTORY_CHARS`
  are absent from `test_limits.py`.
- Constant-restating tests: `test_embedding_model_is_voyage_4`,
  `test_default_max_retries_is_five`, `test_recall_threshold_is_eighty_five_percent`,
  `test_minimum_eval_set_size_is_two_hundred`, `test_supreme_court_code_constant`,
  `test_high_court_dataclass_holds_all_four_fields`.
- Misnamed: `test_answer_is_unanswerable_when_insufficient_even_with_fully_valid_claims`
  asserts `is_answerable is True`; `test_system_prompt_has_eleven_numbered_rules`
  checks 1–11 of 14; `page.test.tsx:548` is titled "no English anywhere" but
  asserts only Hindi presence.
- `tests/corpus/test_high_courts.py` still has a test reasoning about two courts.

---

## 7. Proposed sequence

**Before the Dec 11 developer launch**
1. The four persuasive-authority holes (§2) — a shipped anti-goal, and §2.2
   means the feature is effectively untested in the browser.
2. The crisis page-boundary miss (§3.1) — safety-critical, two-line fix.
3. `text/plain` content sniffing and encoding (§3.2).
4. The published-claims test (§5.5) plus the stale README figures — cheap, and it
   stops a recurring class of error.
5. Decide the embedder-labelling question (§4) by measurement.

**Before a citizen-facing launch**
6. One real end-to-end test (§5.2), then delete or re-point the ~25 dead-path
   `test_generate.py` tests.
7. Mode A HTTP coverage: flip `api_settings` to default `auth_enabled=False` as
   the plan required, and parametrise the ownership tests over both modes (§5.6).
8. Expiry-before-purge (§3.4), deleted-account recreation (§3.5), the Mode A
   document cap (§3.3).
9. CI services for Neo4j and Qdrant, with the four caveats in §5.1.
10. Alembic up/down test (§5.4); concurrency tests for turns, uploads and
    anonymous quota.
11. The eval harness golden fixture (§5.3) — without it no retrieval regression
    can ever fail CI, including a `PERSUASIVE_CEILING` mis-tune.

**Opportunistic**
12. The vacuous tests in §6; `.docx` tables; the helpline error boundary;
    private-mode storage; focus management in the conversations panel; a
    browser-level test for the Hindi crisis journey at phone width.

---

## 8. What is already strong — leave it alone

Citation validation is the best-tested thing here: exact-id membership across
case, whitespace, prefix, homoglyph, NFD and zero-width variants, whole-claim
drop, and namespace separation between corpus chunks and document excerpts.
"Ruling A" (no document text reaches the legal-claims prompt) and "HIGH-2" (one
page-shaped limit for every format) are each pinned by tests that genuinely fail
if the invariant breaks. The published-shard trust chain refuses tampered shards,
re-hashed manifests, missing pins, unlisted shards and path-escaping names, each
asserting zero Qdrant writes. Quota atomicity is tested under 20 threads on live
Postgres. Crisis-first ordering is pinned for live, refused and restored turns,
and all six no-cooperation states reach `tel:` links. Translation reassembly by id
handles reorder, missing, invented, duplicated, empty and non-string text.
`select_pool`'s floor, ceiling and trim order are behavioural tests, as is export
resume after a mid-flush crash.
