"""Checks of how a study's samples were made: a batch that holds one group only, and a main variation that follows the order of the samples.

Two rules of "Worth asking next" answer with these helpers, with no model
(design iterations 1.163 and 1.164). A column named as a batch, such as the
lane of a sequencer, beside a column that the analysis compares asks whether
the batch is confounded with it. A table of samples with many measures asks
whether its main variation follows the order of the samples. Each helper
prints its result in a few short lines and returns a pandas DataFrame, as the
helpers of explore.py do.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from .explore import WholeTextFrame, _f_sf, _level_text, _noun, _number, _observed, _p, _plural, _share
from .plots import _pandas, scatter

# Two groups whose shares in every level of the batch lie within this
# Cramér's V of each other count as crossed in about the same shares.
EVEN = 0.1


def _listed(items: list[str]) -> str:
    """"a", "a and b", "a, b and c"."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _cramers_v(counts: pd.DataFrame) -> float:
    observed = counts.to_numpy(dtype=float)
    total = observed.sum()
    expected = observed.sum(axis=1, keepdims=True) * observed.sum(axis=0, keepdims=True) / total
    statistic = float(((observed - expected) ** 2 / expected).sum())
    return math.sqrt(statistic / (total * (min(observed.shape) - 1)))


def confounded(data: Any, batch: str, group: str, *, unit: str | None = None):
    """How the levels of a batch, such as the lane of a sequencer, hold the groups that an analysis compares.

    The table has a row per level of ``batch`` with its count of each level
    of ``group``. The lines name the levels of the batch that hold one group
    only: their rows cannot tell a difference of the groups from a difference
    of the batch. When some levels of the batch hold every group, a line
    names them: inside them the groups can be compared. When every level
    holds every group, the line says whether in about the same shares: a
    Cramér's V of 0.1 or less.

    With ``unit``, when the batch and the group stay the same within each
    unit, as the site and the arm of a patient do, each unit counts once, as
    ``cross_table`` counts them: the weeks of one patient are no samples of
    their own.
    """
    frame = _pandas(data)
    extra = [unit] if unit and unit not in (batch, group) else []
    part = frame[[batch, group, *extra]].dropna()
    counted = "rows"
    if extra and len(part):
        grouped = part.groupby(unit, observed=True)
        if bool((grouped[batch].nunique() <= 1).all()) and bool((grouped[group].nunique() <= 1).all()):
            part = part.drop_duplicates(subset=[unit])
            counted = f"{_noun(unit)}s"
    counts = pd.crosstab(_observed(part[batch]), _observed(part[group]))
    if counts.empty:
        print(f"No row has both {batch} and {group}.")
        return WholeTextFrame({counted: []})
    levels = [_level_text(level) for level in counts.index]
    groups = [_level_text(level) for level in counts.columns]
    table = WholeTextFrame(counts.to_numpy(), index=counts.index, columns=groups)
    table[counted] = counts.sum(axis=1).to_numpy()
    table.index.name = batch
    if len(levels) < 2:
        print(f"Every row has one level of {batch}, {levels[0]}: {batch} cannot stand in for {group}.")
        return table
    if len(groups) < 2:
        print(f"Every row has one level of {group}, {groups[0]}: there are no groups to compare.")
        return table
    held = counts.to_numpy() > 0
    each = f"both {groups[0]} and {groups[1]}" if len(groups) == 2 else f"every level of {group}"
    single = [index for index, row in enumerate(held) if row.sum() == 1]
    lacking = [index for index, row in enumerate(held) if 1 < row.sum() < len(groups)]
    every = [index for index, row in enumerate(held) if row.all()]
    if not single and not lacking:
        shares = counts.div(counts.sum(axis=1), axis=0)
        # Of two groups the second, as cross_table names it; of more, the one whose share differs most between the levels.
        shown = counts.columns[1] if len(groups) == 2 else (shares.max() - shares.min()).idxmax()
        low, high = shares[shown].idxmin(), shares[shown].idxmax()
        if _share(shares[shown][low]) == _share(shares[shown][high]):
            within = f"{group} {_level_text(shown)} is {_share(shares[shown][low])} of the {counted} of each level of {batch}."
        else:
            within = (
                f"The share of {group} {_level_text(shown)} runs from {_share(shares[shown][low])} in {batch} {_level_text(low)}"
                f" to {_share(shares[shown][high])} in {batch} {_level_text(high)}."
            )
        even = "about the same" if _cramers_v(counts) <= EVEN else "different"
        print(f"Every level of {batch} holds {each}, in {even} shares.")
        print(within)
        return table
    if single:
        verb = "holds" if len(single) == 1 else "hold"
        line = f"{len(single)} of {len(levels)} levels of {batch} {verb} one {group} only"
        if len(single) <= 2:
            named = [f"{levels[index]} holds {groups[int(np.argmax(held[index]))]} only" for index in single]
            line += ": " + "; ".join(named)
        print(line + ".")
    if lacking:
        verb = "lacks" if len(lacking) == 1 else "lack"
        line = f"{len(lacking)} of {len(levels)} levels of {batch} {verb} some levels of {group}"
        if len(lacking) <= 2:
            named = [f"{levels[index]} has no {_listed([groups[at] for at in np.flatnonzero(~held[index])])}" for index in lacking]
            line += ": " + "; ".join(named)
        print(line + ".")
    if len(every) == 1:
        print(f"{batch} {levels[every[0]]} holds {each}: compare the groups inside it.")
    elif every:
        named = [levels[index] for index in every[:3]]
        more = f" and {len(every) - 3} more" if len(every) > 3 else ""
        print(f"{len(every)} levels of {batch} hold {each}: compare the groups inside them, {', '.join(named)}{more}.")
    else:
        print(f"No level of {batch} holds {each}: no comparison of the groups is free of {batch}.")
    return table


def _running_median(values: np.ndarray) -> np.ndarray:
    """Each value as the median of itself and its two neighbours; the ends keep their own value as a neighbour."""
    before = np.concatenate([values[:1], values[:-1]])
    after = np.concatenate([values[1:], values[-1:]])
    return np.median(np.stack([before, values, after]), axis=0)


def _ranks(values: np.ndarray) -> np.ndarray:
    return pd.Series(values).rank().to_numpy()


def _pettitt(values: np.ndarray) -> np.ndarray:
    """Pettitt's statistic U of each split of the order, after the first k values for k from 1 to n - 1."""
    n = len(values)
    counted = np.arange(1, n)
    return 2 * np.cumsum(_ranks(values))[:-1] - counted * (n + 1)


def _spearman(values: np.ndarray) -> tuple[float, float]:
    """Spearman's rho of ``values`` with their order, and its two-sided p-value from the t distribution."""
    n = len(values)
    rho = float(np.corrcoef(np.arange(n), _ranks(values))[0, 1])
    if not math.isfinite(rho):
        return 0.0, 1.0
    if abs(rho) >= 1:
        return rho, 0.0
    t2 = rho**2 * (n - 2) / (1 - rho**2)
    return rho, _f_sf(t2, 1, n - 2)


def sample_order(data: Any, samples: str = "columns", *, label: str | None = None, order: str | None = None, standardise: bool = False):
    """Whether the main variation of a table of samples follows the order of the samples.

    It draws the first two principal components against the place of each
    sample, and its lines name the place where the profile shifts most and
    how closely the first component follows the order.

    With ``samples="columns"``, each column is a sample, in the order of the
    columns, and the rows are its measures, as in a table of 1,102 OTUs by
    210 samples. With ``samples="rows"``, each row is a sample, in the order
    of the rows, or of the column ``order``, and its columns of numbers but
    ``label`` and ``order`` are its measures. ``label`` names each sample in
    the lines; without it, a sample is named by its column, or by the index
    of its row. ``standardise`` scales each measure to a standard deviation
    of 1 first, for measures in different units.

    A measure that more than a tenth of the samples lack is left out, and
    then each sample that lacks one of the others. The place where the
    profile shifts most splits the order into two runs where the first
    component of one run lies above that of the other most often, by ranks
    (Pettitt's test, 1979), after a running median of three samples, so that
    one sample out of line does not move it. Its p-value is Pettitt's, from
    the first component itself. On the fetal gut's table of Rackaityte et
    al. (2020), the split with the largest difference of means falls after
    sample 182, where the controls at the end of the table pull the first
    component down, and the split by ranks falls after sample 80, 1616L,
    where de Goffau et al. (2021) found the batch.
    """
    frame = _pandas(data)
    if samples not in ("columns", "rows"):
        raise ValueError('samples must be "columns" or "rows"')
    if samples == "columns":
        measures = frame.select_dtypes("number")
        names = [_level_text(column) for column in measures.columns]
        values = measures.to_numpy(dtype=float).T
    else:
        if order is not None:
            frame = frame.sort_values(order, kind="stable")
        kept = frame.drop(columns=[column for column in (label, order) if column is not None])
        measures = kept.select_dtypes("number")
        # A row is named by its label, or by its index unless the index only counts the rows.
        if label is not None:
            names = [f"{label} {_level_text(value)}" for value in frame[label]]
        elif isinstance(frame.index, pd.RangeIndex):
            names = [""] * len(frame)
        else:
            names = [_level_text(value) for value in frame.index]
        values = measures.to_numpy(dtype=float)
    total, measured = values.shape
    present = np.isfinite(values)
    columns = present.mean(axis=0) >= 0.9 if total else np.zeros(measured, dtype=bool)
    rows = present[:, columns].all(axis=1)
    values = values[rows][:, columns]
    places = np.flatnonzero(rows) + 1
    names = [name for name, kept_row in zip(names, rows) if kept_row]
    if len(values):
        values = values[:, values.std(axis=0) > 0]
    count, width = values.shape
    if count < 6 or width < 2:
        print(f"{_plural(count, 'sample')} with {_plural(width, 'measure')} that vary: too few to read an order from.")
        return WholeTextFrame({"samples": []})
    if standardise:
        values = values / values.std(axis=0, ddof=1)
    centred = values - values.mean(axis=0)
    left, sizes, loadings = np.linalg.svd(centred, full_matrices=False)
    shares = sizes**2 / float((sizes**2).sum())
    components = left[:, :2] * sizes[:2]
    # The sign of a component is arbitrary: its largest loading is positive, so that a rerun draws the same picture.
    for index in range(components.shape[1]):
        if loadings[index][np.argmax(np.abs(loadings[index]))] < 0:
            components[:, index] *= -1
    first = components[:, 0]
    statistic = _pettitt(_running_median(first))
    split = int(np.argmax(np.abs(statistic))) + 1
    raw = float(_pettitt(first)[split - 1])
    p_shift = min(1.0, 2 * math.exp(-6 * raw**2 / (count**3 + count**2)))
    before, after = float(first[:split].mean()), float(first[split:].mean())
    rho, p_trend = _spearman(first)
    # The sample that ends the first run, by its place and its name: "80 of 210, 1616L".
    at = names[split - 1] or f"sample {places[split - 1]:,}"
    where = f"{places[split - 1]:,} of {total:,}" + (f", {names[split - 1]}" if names[split - 1] else "")
    if p_shift < 0.05:
        print(f"The profile shifts most after sample {where}:")
        print(f"PC1 ({_share(shares[0])} of the variance) averages {_number(before)} up to it and {_number(after)} after it (Pettitt's p {_p(p_shift)}).")
    else:
        print(f"No place in the order of the {total:,} samples splits the profile clearly: the largest step")
        print(f"of PC1 ({_share(shares[0])} of the variance), after sample {where}, has Pettitt's p {_p(p_shift)}.")
    if p_trend < 0.05:
        print(f"PC1 follows the order of the samples: Spearman's rho = {rho:.2f} (p {_p(p_trend)}).")
    else:
        print(f"PC1 does not follow the order of the samples steadily: Spearman's rho = {rho:.2f} (p {_p(p_trend)}).")
    scaled = ", each scaled to a standard deviation of 1" if standardise else ""
    of_measures = f"{width:,} of {measured:,} measures" if width < measured else _plural(width, "measure")
    of_samples = f"{count:,} of {total:,} samples" if count < total else _plural(count, "sample")
    others = ": the others lack values or do not vary" if width < measured or count < total else ""
    print(f"Principal components of {of_measures}, over {of_samples}{scaled}{others}.")
    runs = [f"up to {at}", f"after {at}"]
    view = pd.DataFrame(
        {
            "place": places,
            "PC1": first,
            "PC2": components[:, 1] if components.shape[1] > 1 else np.zeros(count),
            "run": [runs[0]] * split + [runs[1]] * (count - split),
        }
    )
    scatter(view, "place", "PC1", by="run", title=f"PC1, {_share(shares[0])} of the variance, by the place of each sample")
    if components.shape[1] > 1:
        scatter(view, "place", "PC2", by="run", title=f"PC2, {_share(shares[1])} of the variance, by the place of each sample")
    table = WholeTextFrame(
        {
            "samples": [split, count - split],
            "first": [names[0] or f"sample {places[0]:,}", names[split] or f"sample {places[split]:,}"],
            "last": [at, names[-1] or f"sample {places[-1]:,}"],
            "PC1 mean": [float(f"{before:.4g}"), float(f"{after:.4g}")],
            "PC2 mean": [float(f"{value:.4g}") for value in (view["PC2"][:split].mean(), view["PC2"][split:].mean())],
        },
        index=pd.Index(runs, name="run"),
    )
    return table
