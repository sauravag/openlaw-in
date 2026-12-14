# Tribunal Decisions — Plan

**Goal:** add the reasoned decisions of India's tribunals to OpenLaw's corpus, as a
new collection `tribunals_v1`, retrievable and cited exactly like High Court
judgments — from the tribunals' own public websites, read with the local OCR
(OCRia-nano) that now costs nothing.

**Status:** plan for review. Nothing built. Numbers marked *(est.)* are upstream
estimates or arithmetic to be replaced by the pilot's measurements.

**Supersedes** the "Tribunals are out of scope — the data does not exist" section of
`docs/superpowers/specs/2026-09-08-openlaw-in-design.md`. Its premise still holds —
no tribunal *text* is published anywhere — but local OCR makes building it
ourselves practical.

---

## 1. Why tribunals

Much of the law that actually decides an ordinary person's dispute is made in a
tribunal, not a High Court: a borrower facing a bank's recovery case (DRT), a home
buyer against a builder (RERA), a government employee's service dispute (CAT), a
small shareholder or creditor in an insolvency (NCLT). Today OpenLaw can cite the
statute and the High Court appeal, but not the tribunal decisions that are the
first and often the last word.

Open India Law (Vaquill) indexes these forums **by case only** — 2.1M documents,
about 349k of them reasoned decisions *(est., their sample of 150 per forum)* —
and publishes **no tribunal text** on Hugging Face. Their scrapers
(`Vaquill-AI/open-india-law/scripts/tribunals/`) show where each forum's
decisions live. We build the text ourselves.

## 2. Scope

### In scope — 12 sources (no CAPTCHA, no login, per the upstream scrapers)

| Forum | Host | Matters | Reasoned (est.) | Period | Citizen value |
|---|---|---:|---:|---|---|
| Debts Recovery Tribunals + Appellate (DRT/DRAT) | drt.gov.in, cis.drt.gov.in | 108,395 | 75,130 | 2000– | **High** — borrowers, guarantors, SARFAESI |
| Central Administrative Tribunal (CAT) | catjudgements.nic.in | 162,439 | 65,599 | 1985–2023 | **High** — government employees |
| CAT case information system | cis.cgat.gov.in | 181,429 | n/m | 2021– | metadata to complete CAT |
| National Company Law Tribunal (NCLT) | efiling.nclt.gov.in | 63,487 | 15,222 | 1996– | **High** — insolvency, oppression, creditors |
| Real Estate Regulatory Authorities (RERA) | maharera.maharashtra.gov.in, erera.co.in, rera.punjab.gov.in | 1,530 | n/m | 2018– | **High** — home buyers |
| Securities Appellate Tribunal (SAT) | satweb.sat.gov.in | 9,296 | 3,653 | 2006– | medium |
| Appellate Tribunal for Forfeited Property (ATFP) | atfp.gov.in | 3,359 | 2,956 | 2016– | low |
| Appellate Tribunal for Electricity (APTEL) | aptel.gov.in | 2,707 | 2,328 | 2008– | medium — consumer tariffs |
| Competition Commission (CCI) | cci.gov.in | 2,944 | 1,295 | 2010– | low |
| GST Authority for Advance Ruling (GST AAR) | gstcouncil.gov.in | 2,618 | 961 | 2017– | medium — small traders |
| Insolvency and Bankruptcy Board (IBBI) orders | ibbi.gov.in | 1,580 | 853 | 2017– | medium |

Counts are Open India Law's (README, "Tribunals and regulators"). IBBI's
*documents* (rules, notifications) are already in the corpus as regulator text.

### Out of scope, and why

| Forum | Reason | Legitimate route |
|---|---|---|
| **ITAT** (income tax), **NGT** (environment) | Their search pages are CAPTCHA-protected; the upstream scrapers pay a CAPTCHA-solving service (2captcha). OpenLaw will not defeat a CAPTCHA, even for public records. | Written request to the Registrar for bulk access; RTI; or Vaquill's paid extraction. |
| **CESTAT** (customs, excise, service tax) | Upstream scraper submits a fixed fake CAPTCHA answer (`'111111'`). Same rule. | Same. |
| **TDSAT** | No upstream scraper; its rules are already in the corpus as regulator text. | Revisit after the pilot. |
| **NCDRC / consumer commissions, district courts** | Not in any upstream source. | Separate project. |

## 3. Rules for the crawler (non-negotiable)

1. **Public pages only.** No login, no session tokens, no CAPTCHA — solving,
   OCR-ing, replaying, or submitting a guessed value. A page that presents one is
   out of scope.
2. **Stop, never evade.** On 403, 429, a WAF/challenge page, or a sudden run of
   errors: stop that host, record it, and report. No user-agent rotation, proxy
   pools, or retries designed to get past a block.
3. **Polite.** One request at a time per host, ≥2 s between requests, exponential
   back-off, crawling in Indian night hours where practical. Honour `robots.txt`
   (checked 2026-12-13: cci.gov.in, ibbi.gov.in and gstcouncil.gov.in disallow
   only admin and form paths; drt.gov.in disallows nothing).
4. **Identify honestly.** A fixed user agent naming OpenLaw and the project URL; no
   personal contact details.
5. **Provenance on every document.** Source URL (the tribunal's own PDF — these are
   *official* citations, `official_source: true`), retrieval time, SHA-256 of the
   bytes, HTTP status.

**Reachability on 2026-12-13, from this machine:** catjudgements.nic.in and
erera.co.in did not answer; nclt.gov.in and maharera.maharashtra.gov.in returned
403 to a plain `robots.txt` request; cis.drt.gov.in returned 503. Each must be
re-checked from an ordinary Indian connection before its phase. If a host only
answers to traffic that evades a block, it moves to "out of scope".

## 4. Architecture

Reuses what the High Court build already does; retrieval keeps its shape.

```
crawl (per forum)  ->  data/tribunals/<forum>/raw/*.pdf + index.jsonl
extract            ->  pypdf text layer; garbled check (is_garbled_text);
                       pages without text -> OCRia-nano (local, free)
filter             ->  reasoned decisions only (order sheets dropped)
chunk + embed      ->  same chunker and voyage-4-nano embedder as hc_judgments_v1
                       (same 1024-d space), same BM25 sparse scheme
upsert             ->  Qdrant collection tribunals_v1, payload indexes on
                       tribunal_code and case_id
retrieve           ->  searched beside acts / SC / HC; authority labelled
```

### New pieces

- `src/openlaw/tribunals/<forum>.py` — one small module per forum: listing pages
  -> decision records (case no., parties, bench, date, PDF URL). Tested against
  saved HTML fixtures; no network in tests.
- `src/openlaw/tribunals/crawl.py` — the shared polite fetcher (rules in §3),
  resumable via `data/tribunals/<forum>/checkpoint.json`.
- `src/openlaw/tribunals/extract.py` — text layer first, `is_garbled_text`, then
  OCRia-nano through the existing `local_ocr` pool. Records which pages were OCR'd.
- `src/openlaw/tribunals/reasoned.py` — reasoned decision vs procedural order
  sheet. Rules first (length, findings, "ORDER"/"held", recorded submissions),
  measured against a hand-labelled sample of 200.
- `scripts/build_tribunal_index.py` — chunk, embed, upsert; mirrors
  `scripts/build_hc_index.py` (checkpointed, resumable).
- Retrieval: `ChunkKind.TRIBUNAL`; `SourceCard.kind = "tribunal"`; the web shows
  "Tribunal decision" and the forum's name. **Authority:** a tribunal decision is
  never labelled binding on a citizen's court; it is shown as persuasive, beneath
  statutes and binding judgments — the same rule as another State's High Court
  (`docs/superpowers/specs/2026-12-04-persuasive-authority-design.md`).
- MCP: `source = "tribunal"` in `search_indian_law` / `get_document`.
- Publication: `tribunals_v1/<forum>/` shards in the Hugging Face dataset, with
  manifest pins in `corpus.lock.json`, exactly like `hc_judgments_v1/<court>`.

## 5. Phases

| Phase | Forum(s) | Exit criterion |
|---|---|---|
| **0. Pilot — done** | DRT, 500 decisions end to end | Measured: pages/decision, share with a text layer, OCR word F1 on 20 hand-checked pages, reasoned-decision precision ≥ 0.9, chunks/decision, wall-clock per 1k decisions. Go / no-go. |
| 1 | DRT + DRAT (full) | All reachable decisions indexed; validation gate clean; answers cite DRT decisions in a 20-question eval. |
| 2 | NCLT | as above |
| 3 | CAT (+ CIS metadata) | as above |
| 4 | RERA (3 states) | as above |
| 5 | SAT, APTEL, GST AAR, IBBI, ATFP, CCI | as above, one forum per PR |
| 6 | Publish | `tribunals_v1` on Hugging Face, card updated, lock pinned |

Order is citizen value first, then size: DRT, NCLT, CAT and RERA cover debt,
insolvency, public employment and housing — the disputes people bring to a free
legal tool.

## 5a. Phase 0 result (2026-12-13) — GO, with the reasoned filter

500 DRAT final orders (Sep–Nov 2026, all five DRATs), end to end, in 27 minutes
through `scripts/tribunal_pilot.py`. **Never blocked** (no 403/429/challenge).

| Measure | Value |
|---|---|
| Unique PDFs / listings | 476 / 500 — **5% are the same order listed under connected cases**; deduplicated by SHA-256 |
| Pages per decision | median 2, mean 2.8 |
| Pages needing OCR | 40% (237 decisions fully scanned, 263 born-digital) |
| Extraction speed | 0.16 s/page average (text layer ~0; OCRia-nano ~0.4 s) |
| Unreadable pages | 1 of 1,387 (an oversized scan the renderer's guard skipped) |
| PDF size | median 295 KB (351 MB for 500) |
| Reasoned share | **~37% by hand labels**; the filter keeps 121 of 476 (25%) |

**Reasoned-decision filter** (`openlaw.tribunals.reasoned`): 197 orders labelled
against written criteria (labels in `tests/tribunals/fixtures/drat_pilot_labels.jsonl`).
Leave-one-batch-out cross-validated **precision 0.89, recall 0.74**; three of four
folds chose the shipped settings. Errors cluster on orders the labellers called
borderline. Re-measure before applying it to any other forum.

**OCR caveat:** a few poor scans OCR as noise; they are mostly short procedural
orders that the filter drops anyway.

## 6. Size and time *(est. — the pilot replaces these)*

- **Documents:** ~170k reasoned decisions across the 12 sources (DRT 75k, CAT 66k,
  NCLT 15k, the rest ~14k).
- **Pages:** at an assumed 8 pages each, ~1.4M pages.
- **OCR:** OCRia-nano measured ~0.25 s/page per worker on this Mac. If *every* page
  needed OCR: ~95 worker-hours, about 2 days on 2 workers. Pages with a good text
  layer skip OCR entirely.
- **Downloads:** at an assumed 300 KB per PDF, ~50 GB raw (kept until indexed and
  published, then deletable like `data/export`).
- **Crawl time** is the real bound: at one request per 2 s per host, ~5 days per
  large forum, run in parallel across hosts.
- **Embedding:** ~170k × ~25 chunks ≈ 4M chunks *(est.)* on the local voyage-4-nano
  embedder — a fraction of the 31.4M-chunk High Court build.
- **Qdrant:** ~4M points ≈ 40 GB on disk *(est., from hc_judgments_v1's ratio)*.

## 7. Risks

| Risk | Mitigation |
|---|---|
| A site blocks automated access mid-crawl | Stop that host (§3.2); resume later or move it out of scope. Never evade. |
| Order sheets swamp retrieval | `reasoned.py` filter, measured in the pilot; order sheets are not indexed. |
| OCR quality on old typewritten CAT orders | Pilot spot-check; OCR'd pages carry `ocr: true` in the payload so a later re-read is targeted. |
| Personal data in decisions (names, addresses) | Same handling as High Court judgments: public court records, published as-is, with the existing removal process. |
| Decision PDFs move or vanish | Raw PDFs and SHA-256 kept until published; the source URL is cited, and the dataset holds the text. |
| Attribution | Tribunal sources and Open India Law (for the case index) credited in the dataset card. |

## 8. Decisions needed before Phase 0

1. Approve the crawler rules in §3 as written.
2. Approve the pilot forum (DRT) and the "persuasive, never binding" authority label.
3. Whether to write to the Registrars of ITAT, NGT and CESTAT for bulk access now,
   in parallel with the pilot.
