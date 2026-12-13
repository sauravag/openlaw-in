"""Is a tribunal "final order" a reasoned decision, or a procedural order?

DRAT publishes everything that ends a matter as a "final order" -- including
"dismissed for non-prosecution", "dismissed as withdrawn" and "list on". In
the pilot (500 orders, 2026-12-13) only ~37% carried reasoning a citizen
could learn from. Indexing the rest would fill search results with order
sheets, so they are not indexed.

**The rule** (chosen by leave-one-batch-out cross-validation on 197
hand-labelled DRAT orders; three of four folds picked these settings):

1. If the closing paragraph disposes of the matter procedurally --
   withdrawn, non-prosecution, default, to settle, compromise, list on,
   adjourned -- it is procedural, however long the recited history above it.
2. Otherwise it is reasoned if it is at least `MIN_REASONED_CHARS` long and
   uses legal-argument language (submissions, contentions, statutes,
   precedent, "prima facie", "held"...) at least
   `MIN_REASONING_TERMS_PER_1000_CHARS` times per thousand characters.

**Measured**, cross-validated: precision 0.89, recall 0.74 against the
labels. Errors cluster on orders the labellers themselves called borderline
(short reasoned remands, directions-only disposals). Precision is favoured:
a missed reasoned order costs a source; a kept order sheet costs every
reader who meets it in search.

Tuned on DRAT. Re-measure on a labelled sample before applying to another
forum -- their order sheets will not read the same.
"""

from __future__ import annotations

import re

MIN_REASONED_CHARS = 2500
MIN_REASONING_TERMS_PER_1000_CHARS = 2.0

#: Where the disposition is written.
_CLOSING_CHARS = 600

_REASONING_TERMS = re.compile(
    r"\b(contend\w*|submi(t|ssion)\w*|argu\w*|perus\w*|held|observ\w*|in view of|consider\w*"
    r"|therefore|hence|settled (law|position)|prima facie|balance of convenience|irreparable"
    r"|SCC|AIR|Supreme Court|High Court|Section|S\.\s?\d+|Rule|Act)\b",
    re.IGNORECASE,
)

_PROCEDURAL_DISPOSITION = re.compile(
    r"(dismissed as withdrawn|withdrawn|non[- ]?prosecution|for default|to settle|settlement|compromise"
    r"|list(ed)? (the (case|matter) )?on|adjourn|stand over|not pressed|no objection)",
    re.IGNORECASE,
)


def is_reasoned_decision(text: str) -> bool:
    """True when `text` reads as a reasoned decision rather than an order sheet."""
    flat = " ".join(text.split())
    if len(flat) < MIN_REASONED_CHARS:
        return False
    if _PROCEDURAL_DISPOSITION.search(flat[-_CLOSING_CHARS:]):
        return False
    density = len(_REASONING_TERMS.findall(flat)) * 1000 / len(flat)
    return density >= MIN_REASONING_TERMS_PER_1000_CHARS
