# Deployment runbook — Configuration A (complete corpus, $100/month)

**Target:** every published slice — all 25 High Courts, the Supreme Court and
the statutes — served publicly, free to users, inside a $100/month ceiling.

**Shape of the bill:** ~$37 hosting, ~$63 of LLM tokens. The LLM is metered
per token rather than rate-limited, so capacity is a budget decision, not a
permission one. At Qwen3-8B prices that is roughly **2,900 questions/day**.

> The corpus build finished on 2026-12-09, so every corpus figure below is
> measured on the completed 25-court index rather than projected. Provider
> prices move — one tracker showed an 8B model's input price change 900% in
> ninety days — so re-check before committing spend.

---

## 1. What you are provisioning

| Resource | Needed | Why |
|---|---|---|
| Disk | **~330 GB used** of ≥512 GB | ~313 GB corpus + services + OS |
| RAM | **16 GB minimum**, 32–64 GB comfortable | Qdrant ~2 GB resident, API+embedder 2 GB, Postgres 0.5 GB; the rest is page cache, which is what makes on-disk HNSW fast |
| CPU | 4–8 cores | voyage-4-nano runs on CPU at this volume |
| GPU | **none** | see §7 |
| Bandwidth | trivial | ~17 MB/day of answers at 2,900 q/day |

A Hetzner AX41-NVMe (64 GB RAM, 2×512 GB NVMe in RAID 1) fits with room to
spare at roughly €32–37/month. Any equivalent box works; the binding
constraint is **512 GB of fast NVMe**, not cores.

Two corpus sizes appear below and they measure different things. `du` on the
finished build machine reports **~313 GB** for the published slices, while the
slice table in the README sums its per-slice figures to **306 GB**. Provision
against the larger: `du` includes the optimiser's working segments, which a
freshly restored copy will also allocate.

Qdrant idles at **~1.7 GiB of RAM for the full 31.4M points**, because HNSW
and the sparse index live on disk — the Nov 2026 OOM fix. It held nearer
5 GiB while the index was being *written*; a serving deployment never does
that, so size for the idle figure plus headroom and do not "optimise" the
on-disk indexes back into memory on this box.

### Disk during the restore

`scripts/fetch_corpus.py` deletes each parquet shard after upserting it
unless `--keep-downloads` is passed. Peak disk is therefore the corpus plus
one shard, **not** corpus + 111 GiB of staging. Do not pass
`--keep-downloads` on a 512 GB disk.

---

## 2. Order of operations

1. Provision the host; Docker and Compose.
2. Firewall: **80/443 only**. Qdrant (6333), Postgres (5432) and Neo4j (7687)
   stay bound to loopback. They have no authentication worth the name in this
   deployment and must never be reachable.
3. Clone the repo, write `.env` (§4).
4. `docker compose up -d qdrant postgres`
5. `alembic upgrade head`
6. Restore the corpus (§3).
7. **Verify the restore (§3.2). Do not skip this.**
8. `docker compose up -d api web proxy`
9. DNS, then TLS via Let's Encrypt.
10. Confirm `/readyz` reports `ok` for both postgres and qdrant.

---

## 3. Restoring 313 GB

### 3.1 Run it

```bash
PYTHONPATH=src python scripts/fetch_corpus.py \
  --repo-id sauravag/openlaw-in-corpus \
  --revision <the revision pinned in corpus.lock.json>
```

Expect several hours. The download is ~111 GiB; Qdrant's indexing, not the
network, is the slow part. Run it under `tmux` or `systemd-run --scope` so a
dropped SSH session does not kill it.

Every shard is verified against its manifest SHA-256 **before** the first
write for that target, and the manifests themselves against `corpus.lock.json`.
A tampered or truncated shard stops the run before anything reaches Qdrant.

If it is interrupted, re-run the identical command. It resumes from its
checkpoint.

### 3.2 Verify, every time

Since December 2026 the fetch verifies itself: it counts what Qdrant actually
holds for each target — exactly, filtered by `court_code` for a court slice —
both when a checkpoint claims the target is already complete and after the
restore loop finishes. A mismatch raises `IntegrityError` and exits non-zero
with an `INTEGRITY FAILURE` line.

That guard exists because a checkpoint is a file on local disk while the
points are in Qdrant, and the two can disagree: recreate the storage volume
and the checkpoint outlives it. Before the guard, the fetch announced
"already complete" over an empty collection and exited 0.

Run this independent check anyway, because it costs seconds and the failure
it catches is silent:

```bash
PYTHONPATH=src python - <<'PY'
import httpx
from openlaw.index.publish import PUBLISHED_POINT_COUNTS, resolve_targets, court_code_filter

bad = 0
with httpx.Client(timeout=300) as c:
    for t in resolve_targets(None, None):
        body = {"exact": True}
        if t.court_code:
            body["filter"] = court_code_filter(t.court_code)
        got = c.post(
            f"http://127.0.0.1:6333/collections/{t.collection}/points/count", json=body
        ).json()["result"]["count"]
        want = PUBLISHED_POINT_COUNTS[t.key]
        ok = got == want
        bad += not ok
        print(("OK  " if ok else "FAIL"), t.key, f"{got:,} vs {want:,}")
print("\nALL GOOD" if not bad else f"\n{bad} SLICE(S) WRONG -- do not go live")
PY
```

Every line must read `OK`. A missing court does not error at query time — it
returns fewer citations, which reads as a cautious answer rather than a
broken one.

---

## 4. Configuration

```bash
# --- mode: public means authenticated. Non-negotiable. -----------------
OPENLAW_AUTH_ENABLED=true
OPENLAW_QUOTA_ENABLED=true
OPENLAW_MONTHLY_QUOTA=30
OPENLAW_ANONYMOUS_QUOTA=3

# --- the LLM: one open-weight model for all three roles ----------------
OPENLAW_MODEL_GENERATOR=openrouter:qwen/qwen3-8b
OPENLAW_MODEL_CLASSIFIER=openrouter:qwen/qwen3-8b
OPENLAW_MODEL_TRANSLATOR=openrouter:qwen/qwen3-8b

# --- graph expansion: off in production (see §6) -----------------------
OPENLAW_GRAPH_EXPANSION_ENABLED=false

# --- proxy trust: nginx terminates TLS, so declare it ------------------
OPENLAW_NO_REVERSE_PROXY=false
OPENLAW_TRUSTED_PROXY_IPS=<the proxy's address>
```

**Mode A must never be exposed.** It has no sign-in and no quota, so a single
script drains a month of tokens in an afternoon. The README says the same
thing for a different reason; both reasons hold.

**Set a hard spend cap at the provider.** Per-token billing has no natural
ceiling. The cap is what turns "no rate limit" into "no surprise invoice".

**Keep a free model configured as the fallback** for when the cap is reached,
so exhausting the budget degrades the service instead of ending it.

### Why 30 questions a month per user

`OPENLAW_MONTHLY_QUOTA=30` against a ~89,000 question/month budget supports
about 3,000 users at full consumption, and realistically 15,000–30,000
registered users, since most never approach their allowance. Raise it only
after watching actual consumption for a month.

---

## 5. The two levers, if the budget binds

1. **`MAX_CONTEXT_CHARS` (`openlaw.answers.generate`, currently 60,000).**
   93% of token spend is the retrieved context. Halving it to 30,000 roughly
   halves cost per question and doubles daily capacity. `select_pool` ranks by
   fused relevance with a guaranteed statute floor, so what you drop is the
   tail of the ranking, not the core. Measure the effect with
   `openlaw.evaluation.retrieval_eval` before and after.
2. **Corpus tiering.** Statutes plus the Supreme Court is 12.4 GB and answers
   every central-law question. The 294 GB of High Courts buys *state-law*
   answers specifically. If query logs show mostly central-law traffic, that
   294 GB is subsidising a minority of questions.

---

## 6. Graph expansion: leave it off here

The default is on, but for this deployment set it `false` and do not run
Neo4j at all. It saves ~3 GB of RAM, an entire service, and the graph build.

The measured case is unchanged: only ~4% of `INTERPRETS` edges reach a real
`Section`, the relation fired zero times across three live citizen questions,
and `REFERENCES` fans out through supernodes — one hit referencing the IT Act
2000, which 6,405 sections reference, pulled in unrelated SEBI and TRAI
material. Everything expansion adds becomes **citable**, so its failure mode
is a validly-cited, legally wrong answer.

Expansion now degrades rather than fails when Neo4j is unreachable, so
leaving it on is survivable — but it buys nothing measurable and costs a
service. Turn it on when `evaluate_graph_expansion` shows it earning a place.

---

## 7. Why there is no GPU

| Option | Monthly | Verdict |
|---|---|---|
| IndiaAI Compute Portal, ₹65/GPU-hr, 24/7 | ~₹47,000 (~$550) | 5× the budget |
| Commercial L40S / H100, 24/7 | $290–2,200 | far over |
| Serverless per token | scales with use | ✅ |

A served model needs its GPU resident whatever the traffic; at 2,900
questions a day it would idle ~95% of the time. Pay per token instead.

**IndiaAI compute is still worth having — for batch.** Embedding the corpus,
building the knowledge graph and running evaluation sweeps are exactly what
subsidised GPU-hours are for. The request path is not.

---

## 8. Before going public

From `docs/test-suite-review-2026-12-05.md`, in priority order:

1. ~~`fetch_corpus` trusting its checkpoint over Qdrant~~ — **fixed**, §3.2.
2. **Expired documents and conversations are still served** before the purge
   cron runs (§3.4). You are making a retention promise to real users.
3. **A still-valid JWT recreates a deleted account** (§3.5) after deletion
   reports success.
4. **No end-to-end test exists** (§5.2). One upload → real pipeline → answer
   test is the single highest-value addition.

Also worth knowing: **CI runs only Postgres**, so every Qdrant and Neo4j test
skips there permanently. The suite being green in CI says less about this
deployment than the number suggests.

---

## 9. Operating it

- **Watch spend daily for the first week.** Per-question cost varies with
  retrieved context length, and the estimate assumes ~12,900 input tokens.
- **Watch `/readyz`.** It reports `degraded` until both `acts_india_v1` and
  `sc_judgments_v1` hold vectors. It does **not** check Neo4j.
- **Back up Postgres only** (~72 MB). The corpus is reproducible from Hugging
  Face at the pinned revision; backing up 313 GB of it is wasted money.
- **Qdrant containers can be recreated by the platform without warning** —
  one was, on the build machine, on 2026-12-05, resetting `RestartCount` to 0
  so a restart-count alarm could not see it. Alert on `StartedAt` changing,
  not on the counter.
