"""Render the published dataset card from this repository's reviewed copy.

`docs/dataset-card.md` is the reviewed source of truth for what the corpus
contains. The file served as the Hugging Face dataset's README is a mechanical
derivative of it: the draft blockquote aimed at this repository's readers is
dropped, and the placeholder repo id is replaced with the real one.

That derivation used to be a remembered manual step, and on 2026-12-06 it was
forgotten. The published card went on advertising 29,599,230 chunks across
fifteen High Courts while the dataset it described already held sixteen,
Gauhati's 663,094 points included. Nothing caught it, because every other
claim in the publishing pipeline is checked against a measurement or refused
outright by `scripts/export_corpus.py`, while this one was checked against
somebody's memory.

`scripts/export_corpus.py` now calls this after a successful export, so the
card cannot lag the shards it describes.

The transform is deliberately one-way: a source with no draft blockquote is
refused rather than passed through, because "already rendered" and "a card
whose scaffolding was never removed" are indistinguishable, and the second
must never reach the public dataset.
"""

from __future__ import annotations

import re

#: Opening of the blockquote that addresses readers of this repository rather
#: than users of the dataset. Its whole paragraph is dropped when publishing.
DRAFT_MARKER = "> **Draft dataset card.**"

#: Stand-in for the dataset repo id. There is no default repo id anywhere in
#: this codebase on purpose -- see `openlaw.index.corpus_trust` -- so the
#: caller supplies the real one.
REPO_ID_PLACEHOLDER = "<your-org>/<your-repo>"

_BLANK_RUN = re.compile(r"\n{3,}")
_REPO_ID = re.compile(r"\A[^/\s]+/[^/\s]+\Z")

__all__ = ["DRAFT_MARKER", "REPO_ID_PLACEHOLDER", "render_dataset_card"]


def _without_draft_blockquote(source: str) -> str:
    """Return `source` with the draft blockquote paragraph removed.

    The paragraph is the run of quoted lines beginning at `DRAFT_MARKER`,
    together with the blank line that separates it from the body.
    """
    lines = source.splitlines()
    kept: list[str] = []
    index = 0
    while index < len(lines):
        if lines[index].startswith(DRAFT_MARKER):
            while index < len(lines) and lines[index].startswith(">"):
                index += 1
            # Drop the blank line the paragraph break leaves behind, so the
            # body does not inherit a leading gap.
            while index < len(lines) and not lines[index].strip():
                index += 1
            continue
        kept.append(lines[index])
        index += 1
    return "\n".join(kept)


def render_dataset_card(source: str, repo_id: str) -> str:
    """Return the dataset card to publish for `repo_id`.

    `source` is the text of `docs/dataset-card.md`. Raises `ValueError` if
    `repo_id` is not `owner/name`, or if `source` does not carry the draft
    blockquote -- meaning it is not the reviewed card, and publishing it
    would risk shipping unremoved scaffolding.
    """
    if not _REPO_ID.match(repo_id.strip()):
        raise ValueError(
            f"repo id must be owner/name, got {repo_id!r}; "
            "there is no default on purpose"
        )
    if DRAFT_MARKER not in source:
        raise ValueError(
            f"source carries no draft blockquote ({DRAFT_MARKER!r}), so it is "
            "not docs/dataset-card.md; refusing to publish a card whose "
            "scaffolding may never have been removed"
        )

    rendered = _without_draft_blockquote(source)
    rendered = rendered.replace(REPO_ID_PLACEHOLDER, repo_id.strip())
    return _BLANK_RUN.sub("\n\n", rendered).rstrip() + "\n"
