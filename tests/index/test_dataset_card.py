"""Rendering the published dataset card from the repo's own copy.

`docs/dataset-card.md` is the reviewed source of truth; the file uploaded as
the Hugging Face dataset README is a mechanical derivative of it. It was
derived by hand until 2026-12-07, and on 2026-12-06 the hand step was
forgotten: the published card advertised 29,599,230 chunks across fifteen
High Courts while the dataset it described already held sixteen. The data was
right and verified -- only the card describing it lagged. These tests pin the
derivation so a human no longer has to remember it.
"""

from __future__ import annotations

import pytest

from openlaw.index.dataset_card import (
    DRAFT_MARKER,
    REPO_ID_PLACEHOLDER,
    render_dataset_card,
)

REPO_ID = "an-org/a-corpus"

SOURCE = f"""# Title

{DRAFT_MARKER} This is the text to publish as the README of the
> Hugging Face dataset repo.
> Replace `{REPO_ID_PLACEHOLDER}` with the real repo id.

Body paragraph.

    python scripts/fetch_corpus.py --repo-id {REPO_ID_PLACEHOLDER} \\
      --revision abc123

Tail.
"""


def test_drops_the_draft_blockquote() -> None:
    rendered = render_dataset_card(SOURCE, REPO_ID)

    assert DRAFT_MARKER not in rendered
    assert "Hugging Face dataset repo." not in rendered
    assert "Body paragraph." in rendered
    assert "Tail." in rendered


def test_replaces_every_placeholder_with_the_real_repo_id() -> None:
    rendered = render_dataset_card(SOURCE, REPO_ID)

    assert REPO_ID_PLACEHOLDER not in rendered
    assert f"--repo-id {REPO_ID}" in rendered


def test_leaves_no_run_of_blank_lines_where_the_blockquote_was() -> None:
    rendered = render_dataset_card(SOURCE, REPO_ID)

    assert "\n\n\n" not in rendered
    assert rendered.endswith("\n")
    assert not rendered.endswith("\n\n")


def test_rendered_output_is_not_itself_a_valid_source() -> None:
    # The transform is one-way by design: the exporter always renders from
    # `docs/dataset-card.md`, never from its own output. Accepting its own
    # output would mean accepting a source whose draft blockquote is already
    # gone -- indistinguishable from a card whose scaffolding was never
    # removed, which is the failure this module exists to prevent.
    rendered = render_dataset_card(SOURCE, REPO_ID)

    with pytest.raises(ValueError, match="draft blockquote"):
        render_dataset_card(rendered, REPO_ID)


def test_refuses_a_source_with_no_draft_blockquote() -> None:
    # Silently publishing a card whose scaffolding was never removed is the
    # failure this whole module exists to prevent, so a source that does not
    # look like the reviewed card is an error rather than a pass-through.
    with pytest.raises(ValueError, match="draft blockquote"):
        render_dataset_card("# Title\n\nNo blockquote here.\n", REPO_ID)


@pytest.mark.parametrize("repo_id", ["", "   ", "no-slash", "too/many/slashes"])
def test_refuses_a_repo_id_that_is_not_owner_slash_name(repo_id: str) -> None:
    with pytest.raises(ValueError, match="repo id"):
        render_dataset_card(SOURCE, repo_id)
