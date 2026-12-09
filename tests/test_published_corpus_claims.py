"""The corpus tables must agree with the code, with themselves, and with the
card actually published.

Two claims in the publishing pipeline had no gate, and both drifted within a
single day in December 2026:

* A table's **Total** row was written by hand rather than summed from the rows
  above it, so Gauhati's Qdrant column said ~7 GB where the table's own stated
  rate (~9.4 GB per million points) gives 6.2, and a download total read
  102 GiB where the rows summed to 102.8.
* `data/export/README.md`, the file served as the dataset's README, is derived
  from `docs/dataset-card.md`. The derivation was a remembered manual step and
  was skipped once: the published card advertised 29,599,230 chunks across
  fifteen High Courts while the dataset already held sixteen.

Every other claim here is checked against a measurement or refused outright by
`scripts/export_corpus.py`. These two were checked against somebody's memory.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from openlaw.index.dataset_card import DRAFT_MARKER, REPO_ID_PLACEHOLDER
from openlaw.index.publish import PUBLISHED_COURT_SLUGS, PUBLISHED_POINT_COUNTS

_ROOT = Path(__file__).resolve().parents[1]
_CARD_PATH = _ROOT / "docs" / "dataset-card.md"
_README_PATH = _ROOT / "README.md"
_EXPORTED_CARD_PATH = _ROOT / "data" / "export" / "README.md"

_CARD = _CARD_PATH.read_text(encoding="utf-8")
_README = _README_PATH.read_text(encoding="utf-8")

#: Both tables quote Qdrant size at this rate, so a row must be consistent
#: with it rather than rounded to match its neighbour.
_QDRANT_GB_PER_POINT = 9.4 / 1_000_000


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _number(cell: str) -> float:
    for junk in ("**", "~", "GiB", "GB", ","):
        cell = cell.replace(junk, "")
    return float(cell.strip())


def _slice_rows(text: str) -> list[tuple[str, int, float, float]]:
    """Return (key, points, download GiB, Qdrant GB) for each slice row."""
    rows = []
    for line in text.splitlines():
        if not line.startswith("| `") or "GiB" not in line:
            continue
        cells = _cells(line)
        key = cells[0].split("`")[1]
        points, gib, gb = (_number(cell) for cell in cells[-3:])
        rows.append((key, int(points), gib, gb))
    return rows


def _total_row(text: str) -> tuple[int, float, float]:
    for line in text.splitlines():
        if line.startswith(("| **Total**", "| **everything**")):
            numeric = [c for c in _cells(line) if any(ch.isdigit() for ch in c)]
            points, gib, gb = (_number(cell) for cell in numeric)
            return int(points), gib, gb
    raise AssertionError("no totals row found")


DOCUMENTS = {"docs/dataset-card.md": _CARD, "README.md": _README}


@pytest.mark.parametrize("name", sorted(DOCUMENTS))
def test_the_totals_row_is_the_sum_of_the_rows_above_it(name: str) -> None:
    text = DOCUMENTS[name]
    rows = _slice_rows(text)
    points, gib, gb = _total_row(text)

    assert sum(row[1] for row in rows) == points, f"{name}: points"
    assert round(sum(row[2] for row in rows)) == round(gib), f"{name}: download GiB"
    assert round(sum(row[3] for row in rows)) == round(gb), f"{name}: Qdrant GB"


@pytest.mark.parametrize("name", sorted(DOCUMENTS))
def test_every_published_slice_has_a_row_quoting_its_measured_count(
    name: str,
) -> None:
    rows = {key: points for key, points, _gib, _gb in _slice_rows(DOCUMENTS[name])}

    for key, measured in PUBLISHED_POINT_COUNTS.items():
        assert key in rows, f"{name}: {key} is published but has no table row"
        assert rows[key] == measured, (
            f"{name}: {key} row says {rows[key]:,}, code says {measured:,}"
        )


@pytest.mark.parametrize("name", sorted(DOCUMENTS))
def test_no_table_row_describes_an_unpublished_slice(name: str) -> None:
    for key, *_ in _slice_rows(DOCUMENTS[name]):
        assert key in PUBLISHED_POINT_COUNTS, (
            f"{name}: {key} has a table row but is not published"
        )


@pytest.mark.parametrize("name", sorted(DOCUMENTS))
def test_each_court_row_quotes_qdrant_size_at_the_stated_rate(name: str) -> None:
    # Rounded to whole GB, so this only catches a row that was not derived
    # from the rate at all -- which is how Gauhati came to say ~7 GB.
    for key, points, _gib, gb in _slice_rows(DOCUMENTS[name]):
        if not key.startswith("hc_judgments_v1/"):
            continue
        expected = round(points * _QDRANT_GB_PER_POINT)
        assert gb == pytest.approx(expected, abs=1), (
            f"{name}: {key} says ~{gb:g} GB, but {points:,} points at "
            f"9.4 GB/million is {expected} GB"
        )


@pytest.mark.parametrize("name", sorted(DOCUMENTS))
def test_the_court_count_in_prose_matches_the_published_slugs(name: str) -> None:
    """The prose must match the slug list, in either regime.

    While courts were still building, these documents said "N of 25" and
    named how many were outstanding. The build finished on 2026-12-09, and
    prose still promising that courts are on their way is now simply false
    -- a reader planning around "the rest are not here yet" would wait for
    data that has already shipped. So the completed case asserts the
    opposite: the documents say all 25 are published, and carry none of the
    sentences that promise more.
    """
    text = DOCUMENTS[name]
    published = len(PUBLISHED_COURT_SLUGS)
    outstanding = 25 - published

    if outstanding:
        assert f"{published} of 25 High Courts" in text or (
            f"{published}\n  are published" in text
        ), f"{name}: prose does not state {published} published courts"
        assert f"other {outstanding} " in text.lower(), (
            f"{name}: prose does not state the remaining {outstanding} courts"
        )
        return

    assert "all 25" in text.lower(), (
        f"{name}: every court is published but the prose does not say so"
    )
    for promise in (
        "are still building",
        "not here yet",
        "queryable-but-empty and return nothing",
    ):
        assert promise not in text.lower(), (
            f"{name}: every court is published, but the prose still promises "
            f"more are coming: {promise!r}"
        )


# --- the published card, when an export is present ------------------------

_NO_EXPORT = pytest.mark.skipif(
    not _EXPORTED_CARD_PATH.exists(),
    reason="no local export; the published card only exists after an export",
)


@_NO_EXPORT
def test_the_exported_card_carries_no_draft_scaffolding() -> None:
    exported = _EXPORTED_CARD_PATH.read_text(encoding="utf-8")

    assert DRAFT_MARKER not in exported
    assert REPO_ID_PLACEHOLDER not in exported


@_NO_EXPORT
def test_the_exported_card_is_not_stale() -> None:
    """Every table line in the reviewed card must appear in the published one.

    This is the test that would have caught 2026-12-06: the published card's
    table still listed fifteen courts and the old totals.
    """
    exported = _EXPORTED_CARD_PATH.read_text(encoding="utf-8")

    claims = [
        line
        for line in _CARD.splitlines()
        if line.startswith("| `") or line.startswith("| **Total**")
    ]
    assert claims, "no table lines found in docs/dataset-card.md"
    missing = [line for line in claims if line not in exported]
    assert not missing, (
        "data/export/README.md is stale -- re-run scripts/export_corpus.py "
        f"with --repo-id. Missing {len(missing)} line(s), first: {missing[0]}"
    )
