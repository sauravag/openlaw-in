# Persuasive Authority Retrieval — Design

**Status:** approved and built — see "As built" at the end
**Date:** 2026-12-04

## Intent

A High Court judgment binds only within its own state(s). It is nonetheless
real authority everywhere else: where a question has no local ruling, another
High Court's reasoning is often the only authority there is, and advocates rely
on it daily to formulate arguments.

Retrieval today does one of two things, and neither is right:

- **Unscoped query:** `hc_judgments_v1` is excluded entirely, so no High Court
  reasoning reaches the answer at all.
- **Scoped query:** judgments are filtered to the named court, so 24 other High
  Courts' reasoning is discarded.

This design keeps statutes scoped by jurisdiction — settled in `3316bf2`, and
correct, because a statute of one state simply does not apply in another — while
surfacing other High Courts' **case law** as separately labelled persuasive
authority.

## Why now

The Gurgaon shop-tenancy test query made the cost concrete. Before `3316bf2`
it retrieved the Karnataka, Arunachal Pradesh and Jharkhand rent **Acts** for a
Haryana question: wrong law, confidently ranked. After the fix those are gone,
and the query returns zero statutes — because the Haryana Urban (Control of Rent
and Eviction) Act, 1973 sits in the corpus as 53 OCR-damaged chunks with its
operative eviction section (s.13) missing.

So for a non-trivial class of questions, another High Court's reasoning is not a
nice-to-have. It is the only usable authority the corpus holds.

## The one design decision everything else follows from

**Authority is relational, not intrinsic.** The same Karnataka judgment is
*binding* for a Karnataka user and *persuasive* for a Haryana user. It is a
property of the pair (chunk, querying jurisdiction), not of the chunk.

Therefore it is computed at retrieval time and never stored. No payload change,
no re-embedding, no corpus rebuild — which matters, because the corpus is
25.6M chunks and six weeks of GPU time.

## Goals

1. A jurisdiction-scoped question returns binding authority **and**, separately
   identified, persuasive authority from other High Courts.
2. The binding/persuasive distinction reaches the **generator's prompt**, not
   only the UI.
3. Persuasive authority can never displace binding authority from the pool.
4. An unscoped question behaves exactly as it does today.

## Non-goals

- Changing the corpus, the embeddings, or the sparse tokeniser.
- Ranking by legal significance, or detecting overruled judgments.
- District courts or tribunals (not in the corpus).
- Fixing judgment-caption over-ranking — a separate open problem; the dense side
  drives it, not lexical matching.
- Fixing damaged statute extractions — separate, and currently the binding
  constraint on answer quality for statute-led questions.

## Anti-goals

These make the feature a failure even if it ships and works:

- A persuasive judgment presented as governing law in an answer.
- Binding authority crowded out of the pool by persuasive authority.
- Jurisdiction silently defaulting to one state when the user gave none.

## Constraints

- **No corpus rebuild.** Everything is query-side.
- **`AskRequest.state` already exists** and is allowlisted, but currently feeds
  only `openlaw.answers.escalation.escalation_footer`. `api/routes.py`'s
  docstring states deliberately that the state→`court_code` mapping belongs to
  the retrieval wiring layer (`build_answer_fn` / `QdrantGraphRetriever`), not to
  the API module, and that leaving it unwired is the safe default. This design
  wires it **in that layer**, preserving that decision.
- **Keep the `_collections_to_search` gate** for unscoped queries. With no
  jurisdiction known there is no binding/persuasive line to draw, so excluding
  the High Court collection remains correct.
- TDD; 88-column lines; the document-side tokeniser must not change.

## Design

### 1. Jurisdiction plumbing (prerequisite)

- Add `court_codes_for_state(state)` to `openlaw.corpus.high_courts`, inverting
  the `COURT_STATES` mapping added in `3316bf2`.
- **Verify the vocabularies match.** `AskRequest.state`'s allowlist and the
  corpus `state` slugs (`KNOWN_STATE_SLUGS`) may differ in case or spelling. A
  mismatch fails silently — the same class of bug `KNOWN_STATE_SLUGS` exists to
  prevent. Normalise at the boundary and test it.
- Wire `state → court_codes` in the retrieval wiring layer only.

### 2. Retrieval: two requests to the judgments collection

`_request_for_collection` already branches per collection. Extend it so
`hc_judgments_v1` is queried twice:

```
binding:    {"must":     [{"key": "court_code", "match": {"any": codes}}]}
persuasive: {"must_not": [{"key": "court_code", "match": {"any": codes}}]}
```

Two requests rather than one unfiltered request, because an unfiltered query
cannot guarantee the user's own court any slots — 24 other courts outnumber it.

### 3. Chunk tagging

```python
class Authority(StrEnum):
    BINDING = "binding"
    PERSUASIVE = "persuasive"
```

Add `authority: Authority = Authority.BINDING` to `RetrievedChunk`. Set by
`search()`:

| Source | Authority |
|---|---|
| Statutes (already state-scoped) | BINDING |
| Supreme Court (binds nationwide) | BINDING |
| The querying jurisdiction's High Court | BINDING |
| Any other High Court | PERSUASIVE |

### 4. Pool: a ceiling, by the logic `statute_floor` already uses

`pool.py` records the failure that produced `statute_floor`: rank-interleaving
starved statutes until they got guaranteed slots. Persuasive authority carries
the mirror risk, so it gets a **ceiling**, not a floor.

Order within `select_pool`:

1. Drop duplicate provisions (existing).
2. **Drop duplicate judgments across courts (new).** The same ratio appears in
   several High Courts; without this, three courts saying one thing could fill
   every persuasive slot.
3. Seat statutes up to `statute_floor`.
4. Seat binding judgments.
5. Seat persuasive judgments up to `persuasive_ceiling`, never displacing
   anything above.

`persuasive_ceiling` defaults to 2 of 10. That number is a guess and should be
tuned with `openlaw.evaluation.retrieval_eval` rather than argued about.

### 5. Context and prompt — the part that actually matters

If the generator sees a Karnataka case in an undifferentiated context block, it
will write "the High Court has held…" as though it governed Gurgaon. A UI badge
does not prevent this. The labelling must be in the prompt.

- `RetrievalContext` gains grouping accessors (binding / persuasive) rather than
  a new stored field; `chunks` stays the single ordered source of truth.
- `build_retrieval_context` and `_generate_from_context` render two labelled
  blocks, e.g. `## Binding authority` and `## Persuasive authority — other High
  Courts (does NOT bind in <state>; reasoning only)`.
- The prompt instructs: cite persuasive authority *as* persuasive, never as
  governing; prefer binding authority where it exists.
- `DraftAnswer`, `ValidatedAnswer` and `AskResponse` carry the distinction so the
  web layer can render it.

### 6. Web

A separate, visually distinct section for persuasive authority, carrying the
same non-binding warning as the prompt. A citizen must not have to infer it.

## Tests that define "done"

- A scoped query issues a `must_not` request to the judgments collection, and
  the statutes request still carries only the `state` filter.
- An unscoped query issues no judgments request at all.
- Statutes, Supreme Court and in-jurisdiction judgments are tagged BINDING;
  other courts' judgments PERSUASIVE.
- `select_pool` never seats a persuasive chunk in place of a binding one, at any
  `persuasive_ceiling`.
- Duplicate judgments across courts collapse to one.
- The rendered context contains both labelled headings, and the persuasive
  heading names the querying state.
- The generator's prompt contains the persuasive instruction whenever a
  persuasive chunk is present.
- `court_codes_for_state` round-trips with `COURT_STATES`, and every
  `AskRequest.state` allowlist value maps to at least one court.
- The document-side tokeniser is unchanged (guards the published corpus).

## Left to the builder

- The exact wording of the two context headings and the prompt instruction.
- The judgment-deduplication strategy: `case_id` equality is cheap and probably
  sufficient; near-duplicate text matching is not required by this design.
- Whether `persuasive_ceiling` is a `Settings` value or a call-site argument.
- The web section's visual treatment.

## Risks

| Risk | Mitigation |
|---|---|
| Persuasive authority cited as governing | Prompt-level labelling, tested; not UI-only |
| State vocabulary mismatch fails silently | Normalise at the boundary; test every allowlist value |
| Persuasive crowds out binding | Ceiling, applied after binding is seated; tested |
| Ceiling value guessed | Tune with `retrieval_eval` before Phase 2 launch |
| Users read "persuasive" as "applies to me" | Warning in prompt, response and UI; wording is a builder decision worth care |

## Sequencing

Not a blocker for the Dec 11 developer launch. **It is a prerequisite for the
citizen-facing Phase 2 launch**, for the same reason the statute scoping was:
without it, the answer either omits the only available authority or misstates
what binds.

## As built

Implemented in full. Every test listed above exists and passes; the
tokeniser guard was already in place from `3316bf2`. Five decisions differ
from, or narrow, what this document specified, and they are recorded here
rather than quietly absorbed.

1. **`DraftAnswer` does not carry the distinction, deliberately.** The design
   said `DraftAnswer`, `ValidatedAnswer` and `AskResponse` should all carry
   it. `DraftAnswer` is the generator's own JSON output schema, so putting
   authority on it would make the one thing this feature must guarantee into
   something the model asserts — and can get wrong. Authority is computed at
   retrieval and flows `RetrievedChunk` -> `Source` -> `SourceCard`, never
   through the model. `ValidatedAnswer` carries it via its `sources`.

2. **Judgment deduplication is narrower than the risk it was aimed at.** The
   design motivated it with "the same ratio appears in several High Courts".
   `case_id` equality cannot detect that: the same reasoning in two courts is
   two cases with two ids, and near-duplicate text matching was declared out
   of scope. What `drop_duplicate_persuasive_cases` does prevent is one case
   monopolising the section, which is how crowding actually occurs in the
   top-ranked hits. **Cross-court duplicate reasoning is NOT handled** and
   remains open.

3. **The web copy does not name the state.** The design wanted the heading to
   name the jurisdiction, as the prompt's does. `AskResponse` carries no
   `state`, and adding one to the response purely for a heading was not worth
   the wire change: the copy reads "These rulings do not apply where you
   live", which is unambiguous without it. The PROMPT heading does name the
   state, which is where the design's reasoning actually bites.

4. **`persuasive_ceiling` is a `select_pool` keyword with a module constant
   default (`PERSUASIVE_CEILING = 2`), not a `Settings` value.** Nothing needs
   to vary it per deployment yet.

5. **Jurisdiction plumbing landed in `_build_search_fn`, not in `answer_fn`.**
   Both are the retrieval wiring layer `routes.py` nominates. `_build_search_fn`
   was chosen because it is directly testable — nothing in the suite can
   construct the full production `answer_fn` without a live model stack.

One correctness note the design predicted and that proved real: the
`AskRequest.state` allowlist and the corpus `state` slugs are different
vocabularies, and three of the 36 allowlisted names do not slugify to their
slug (`Jammu and Kashmir` -> `jammu-kashmir`, `Andaman and Nicobar Islands`
-> `andaman-nicobar`, `Dadra and Nagar Haveli and Daman and Diu` ->
`dadra-nagar-haveli`). `_IRREGULAR_STATE_SLUGS` maps them explicitly and a
test walks every allowlisted value, because the failure mode is silent: the
filter matches nothing and the reader loses every statute.

**Open, and not addressed here:** judgment-caption over-ranking (dense-side
driven), damaged statute extractions such as the Haryana Act's missing s.13,
and tuning `PERSUASIVE_CEILING` against `retrieval_eval`.
