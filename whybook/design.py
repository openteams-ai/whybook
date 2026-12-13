"""Checks of how a study's samples were made: a batch that holds one group only, a main variation that follows the order of the samples, a date inside the sample IDs, survey weights, and rows that repeat a unit.

Rules of "Worth asking next" answer with these helpers, with no model
(design iterations 1.163, 1.164, 1.170, 1.171 and 1.172). A column named as
a batch, such as the lane of a sequencer, beside a column that the analysis
compares asks whether the batch is confounded with it. A table of samples
with many measures asks whether its main variation follows the order of the
samples. A date inside the sample IDs, such as 180513 of TSH-PL180513004,
asks whether it is confounded with the groups. A model fitted without the
weights of a survey asks whether the weights change it. Rows that repeat the
same unit, such as the mice of one donor, ask how alike they are and what a
comparison of the means of each unit gives. Two columns dropped onto each
other ask whether one is nested within the other or they are crossed, and
whether all their combinations are observed (design iteration 1.173). Each
helper prints its result in a few short lines and returns a pandas
DataFrame, as the helpers of explore.py do.
"""

from __future__ import annotations

import datetime
import math
import re
import warnings
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from .explore import WholeTextFrame, _f_sf, _icc_numbers, _level_text, _noun, _number, _observed, _p, _plural, _share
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


# A date inside sample IDs (design iteration 1.170), found by the rule of the
# kernel's listing (id_date in server/kernel_code/inspect_variables.py):
# tests/data/id_codes.json holds the cases that both pass.
_DIGITS = re.compile(r"\d+")
_LETTERS = re.compile(r"[A-Za-z]+")
_SIX_DIGITS = re.compile(r"\d{6}")
_DATES = (("YYYYMMDD", 8), ("YYMMDD", 6))
# Of up to this many groups, a line for each two says which codes they share.
PAIRED_GROUPS = 4
_ORDINALS = ("first", "second", "third", "fourth", "fifth")


def _is_date(text: str, digits: int) -> bool:
    try:
        if digits == 8:
            year = int(text[:4])
            if not 1900 <= year <= 2099:
                return False
            datetime.date(year, int(text[4:6]), int(text[6:8]))
        else:
            datetime.date(2000 + int(text[:2]), int(text[2:4]), int(text[4:6]))
    except ValueError:
        return False
    return True


def _as_date(code: str, digits: int) -> str:
    """A code as an ISO date: 180513 as 2018-05-13, 991231 as 1999-12-31."""
    if digits == 8:
        return f"{code[:4]}-{code[4:6]}-{code[6:8]}"
    year = int(code[:2])
    return f"{1900 + year if year >= 69 else 2000 + year}-{code[2:4]}-{code[4:6]}"


def _form(text: str) -> str:
    """The form of an ID: its punctuation as it is, each run of letters as A and each run of digits as #."""
    return _LETTERS.sub("A", _DIGITS.sub("#", text))


@dataclass(frozen=True)
class IdDate:
    """Where a date sits in IDs of one form: the form, the run of digits that starts with the date, and its format."""

    form: str
    run: int
    digits: int
    format: str
    # The lengths of that run of digits in the IDs: (6, 6) for the whole run, (9, 9) for TSH-PL180513004.
    lengths: tuple[int, int]
    # The text before the run of digits, where every ID has the same: TSH-PL.
    before: str | None = None

    def code(self, text: Any) -> str | None:
        """The date of an ID of this form, None for any other ID."""
        if not isinstance(text, str) or _form(text) != self.form:
            return None
        return _DIGITS.findall(text)[self.run][: self.digits]

    def where(self) -> str:
        """Where the date sits, in words: "the first 6 of the 9 digits after TSH-PL"."""
        shortest, longest = self.lengths
        if shortest == longest == self.digits:
            digits = f"the {self.digits} digits"
        elif shortest == longest:
            digits = f"the first {self.digits} of the {longest} digits"
        else:
            digits = f"the first {self.digits} digits"
        if self.before:
            return f"{digits} after {self.before}"
        if self.run == 0 and self.form.startswith("#"):
            return f"{digits} at the start of each ID"
        place = _ORDINALS[self.run] if self.run < len(_ORDINALS) else f"number {self.run + 1}"
        return f"{digits} of the {place} number in each ID"


def id_date(texts: list[str], fewest: int = 5) -> IdDate | None:
    """Where a date sits in most of the IDs, None without one.

    The IDs of one form, with punctuation as it is, any run of letters and
    any run of digits, hold at least half of the texts: CTRL_180513_01 and
    CASE_180601_02 are of one form, and BC_Lung_ND1 is of another. In one
    run of digits of that form, the first 8 digits of every ID read as
    YYYYMMDD, or the first 6 as YYMMDD, and the date is only a part of the
    ID: 180513 of TSH-PL180513004, but not a column of dates written as
    20180513.
    """
    texts = [text for text in texts if isinstance(text, str)]
    if len(texts) < fewest or not any(_SIX_DIGITS.search(text) for text in texts[:200]):
        return None
    forms = [_form(text) for text in texts]
    counted: dict[str, int] = {}
    for form in forms:
        counted[form] = counted.get(form, 0) + 1
    form = max(counted, key=counted.__getitem__)
    if counted[form] < fewest or counted[form] * 2 < len(texts):
        return None
    held = [text for text, of in zip(texts, forms) if of == form]
    runs = [_DIGITS.findall(text) for text in held]
    for run in range(form.count("#")):
        parts = [found[run] for found in runs]
        lengths = (min(len(part) for part in parts), max(len(part) for part in parts))
        for name, digits in _DATES:
            if lengths[0] < digits or (form == "#" and lengths[1] == digits):
                continue
            if all(_is_date(code, digits) for code in {part[:digits] for part in parts}):
                # The text before the first run of digits, where every ID has the same: TSH-PL.
                before = {_DIGITS.split(text, maxsplit=1)[0] for text in held} if run == 0 else set()
                return IdDate(form, run, digits, name, lengths, before.pop() or None if len(before) == 1 else None)
    return None


def _group_labels(data: Any, groups: str | None, ids: str | None) -> tuple[pd.Series, pd.Series, str, list[str] | None]:
    """The IDs, the group of each, the name of the groups, and their order: the keys of a mapping of lists in their order, or a column of a frame."""
    if isinstance(data, Mapping):
        if groups is not None or ids is not None:
            raise ValueError("a mapping of lists of IDs names its groups by its keys: give no groups and no ids")
        pairs = [(item, str(label)) for label, items in data.items() for item in items]
        values = pd.Series([item for item, _ in pairs], dtype=object)
        return values, pd.Series([label for _, label in pairs], dtype=object), "group", [str(label) for label in data]
    if groups is None:
        raise ValueError("give the column of the groups, or a mapping of lists of IDs")
    frame = _pandas(data)
    values = frame[ids] if ids is not None else frame.index.to_series()
    return pd.Series(values.to_numpy(), dtype=object), frame[groups].reset_index(drop=True), groups, None


def _shared(counts: pd.DataFrame, a: str, b: str) -> str:
    """Which codes two groups share, as a line: "10 post samples share code 181205 with 142 healthy samples"."""
    both = counts.index[(counts[a] > 0) & (counts[b] > 0)]
    if not len(both):
        return f"No {b} sample shares a code with any {a} sample."
    named = [str(code) for code in both]
    codes = f"code {named[0]}" if len(named) == 1 else f"codes {_listed(named)}" if len(named) <= 3 else f"{len(named)} codes"
    n_a, n_b = int(counts.loc[both, a].sum()), int(counts.loc[both, b].sum())
    verb = "shares" if n_b == 1 else "share"
    return f"{_plural(n_b, f'{b} sample')} {verb} {codes} with {_plural(n_a, f'{a} sample')}."


def code_in_ids(data: Any, groups: str | None = None, *, ids: str | None = None):
    """Whether a date inside the sample IDs, such as 180513 of TSH-PL180513004, splits the groups that an analysis compares.

    ``data`` is a mapping of lists of IDs, one list per group, as
    ``{"healthy": healthy_samples, "pre_diagnosis": pre_diagnosis_samples}``,
    or a frame with the groups in the column ``groups`` and the IDs in its
    index, or in the column ``ids``.

    The date is the first 8 digits, as YYYYMMDD, or the first 6, as YYMMDD,
    of one run of digits in IDs of one form, which hold at least half of the
    IDs: a lab often names its samples by the day a batch was handled. The
    table has a row per code with its count of each group, where a sample
    on many rows, as in a long table, counts once. The lines say which codes
    hold one group only, and, for up to four groups, which codes each two
    groups share: where two groups share no code, no comparison of them is
    free of the batch that the code may mark. When each group has one code
    of its own, the code is the group's label, and the lines say so.
    """
    values, labels, noun, order = _group_labels(data, groups, ids)
    kept = values.notna() & labels.notna()
    values, labels = values[kept], labels[kept]
    once = ~pd.DataFrame({"id": values.to_numpy(), "group": labels.to_numpy()}).duplicated().to_numpy()
    values, labels = values[once], labels[once]
    found = id_date(list(values))
    if found is None:
        print(f"No date sits in one place in the {_plural(len(values), 'ID')}: the IDs hold no date code.")
        return WholeTextFrame({"samples": []})
    codes = values.map(found.code)
    held = codes.notna()
    counts = pd.crosstab(codes[held], _observed(labels[held]))
    if order is not None:
        counts = counts[[label for label in order if label in counts.columns]]
    names = [_level_text(column) for column in counts.columns]
    counts.columns = names
    first, last = _as_date(counts.index[0], found.digits), _as_date(counts.index[-1], found.digits)
    print(f"In {'the ' if held.all() else ''}{_plural(int(held.sum()), 'ID')}, {found.where()} read as a date, {found.format}: {_plural(len(counts), 'code')} from {first} to {last}.")
    if not held.all():
        print(f"The other {_plural(int((~held).sum()), 'ID')} have another form, and the table leaves them out.")
    table = WholeTextFrame(counts.to_numpy(), index=pd.Index(counts.index, name="code"), columns=names)
    table["samples"] = counts.sum(axis=1).to_numpy()
    if len(names) < 2:
        print(f"Every ID is in one {noun}, {names[0]}: there are no groups to compare.")
        return table
    if len(counts) < 2:
        print(f"Every ID holds the code {counts.index[0]}: the code cannot stand in for the groups.")
        return table
    held_by = (counts.to_numpy() > 0).sum(axis=1)
    single = [code for code, count in zip(counts.index, held_by) if count == 1]
    if len(single) == len(counts) and len(counts) == len(names):
        print("Each group has a code of its own, and each code one group: the code is the group's label, so the IDs cannot tell a batch from the groups.")
        return table
    if len(single) == len(counts):
        print(f"Each of the {len(counts)} codes holds one group only.")
    elif single:
        verb = "holds" if len(single) == 1 else "hold"
        line = f"{len(single)} of {len(counts)} codes {verb} one group only"
        if len(single) <= 2:
            named = [f"{code} holds {names[int(np.argmax(counts.loc[code].to_numpy() > 0))]} only" for code in single]
            line += ": " + "; ".join(named)
        print(line + ".")
    if (held_by == len(names)).all():
        even = "about the same" if _cramers_v(counts) <= EVEN else "different"
        each = f"both {names[0]} and {names[1]}" if len(names) == 2 else "every group"
        print(f"Every code holds {each}, in {even} shares.")
        return table
    if len(names) <= PAIRED_GROUPS:
        for index, a in enumerate(names):
            for b in names[index + 1 :]:
                print(_shared(counts, a, b))
        return table
    every = [str(code) for code, count in zip(counts.index, held_by) if count == len(names)]
    if every:
        more = f" and {len(every) - 3} more" if len(every) > 3 else ""
        print(f"{_plural(len(every), 'code')} hold every group: compare the groups inside them, {', '.join(every[:3])}{more}.")
    else:
        print("No code holds every group: no comparison of the groups is free of the code.")
    return table


# The p-value that the lines of ``weighted`` compare the two fits at.
ALPHA = 0.05
# Of the terms whose p-value crosses ALPHA or whose sign changes, the lines name at most this many.
NAMED_TERMS = 5


def _family(fit: Any):
    """The family of a GLM that refits a fitted model of statsmodels, None for a model of another kind."""
    import statsmodels.api as sm
    from statsmodels.discrete.discrete_model import Logit, Poisson, Probit
    from statsmodels.genmod.generalized_linear_model import GLM
    from statsmodels.regression.linear_model import OLS

    model = fit.model
    if isinstance(model, GLM):
        return model.family
    if isinstance(model, Logit):
        return sm.families.Binomial()
    if isinstance(model, Probit):
        return sm.families.Binomial(link=sm.families.links.Probit())
    if isinstance(model, Poisson):
        return sm.families.Poisson()
    if type(model) is OLS:
        return sm.families.Gaussian()
    return None


def _rows_of(fit: Any, frame: pd.DataFrame) -> pd.DataFrame:
    """The rows of ``frame`` that a model was fitted on: by the labels of its rows, or by place for a model fitted on arrays of the same length."""
    labels = getattr(getattr(fit.model, "data", None), "row_labels", None)
    if labels is not None:
        missing = pd.Index(labels).difference(frame.index)
        if len(missing):
            raise ValueError(f"{len(missing):,} rows of the model are not in the frame, such as {missing[0]!r}: give the frame that the model was fitted on")
        return frame.loc[labels]
    if len(frame) != int(fit.nobs):
        raise ValueError(f"the model was fitted on arrays of {int(fit.nobs):,} rows and the frame has {len(frame):,}: give the frame of its rows")
    return frame


def _clusters(part: pd.DataFrame, strata: str | None, psu: str | None) -> tuple[np.ndarray | None, str]:
    """The cluster of each row, a PSU within its stratum, and a line that says how the standard errors are computed."""
    if psu is None:
        return None, "With no PSUs, the standard errors are robust (HC1) and not clustered."
    if strata is not None:
        keys = part[strata].astype(str) + "\x1f" + part[psu].astype(str)
        codes, levels = pd.factorize(keys)
        return codes, f"The standard errors are clustered on {len(levels):,} PSUs of {psu} within the strata of {strata}."
    codes, levels = pd.factorize(part[psu].astype(str))
    return codes, f"The standard errors are clustered on {len(levels):,} PSUs of {psu}."


def _mean_line(name: str, values: pd.Series, w: pd.Series) -> tuple[str, float, float]:
    """The weighted and the unweighted share of a column of 0 and 1, or its mean, as a line."""
    numbers = pd.to_numeric(values, errors="coerce").astype(float)
    kept = numbers.notna() & w.notna()
    weighted_mean = float(np.average(numbers[kept], weights=w[kept])) if kept.any() else float("nan")
    plain_mean = float(numbers[kept].mean()) if kept.any() else float("nan")
    if kept.any() and set(numbers[kept].unique()) <= {0.0, 1.0}:
        # A tenth of a percent: weights often move a share by less than a point.
        return f"{name} is {100 * weighted_mean:.1f}% weighted, and {100 * plain_mean:.1f}% unweighted.", weighted_mean, plain_mean
    return f"The mean of {name} is {_number(weighted_mean)} weighted, and {_number(plain_mean)} unweighted.", weighted_mean, plain_mean


def weighted(
    data: Any,
    weights: str,
    *,
    strata: str | None = None,
    psu: str | None = None,
    model: Any = None,
    outcome: str | None = None,
    by: str | None = None,
):
    """How the design of a survey changes a model, or the means of a column: its weights, and its clusters within strata.

    ``data`` is the frame that holds the weights, the column ``weights``, and
    the strata and the primary sampling units (PSUs) where it has them, as
    ``_LLCPWT``, ``_STSTR`` and ``_PSU`` of BRFSS. With ``model``, a fitted
    model of statsmodels (OLS, a GLM, logit, probit or Poisson), it refits
    the model on the same rows with the weights, scaled to a mean of 1, and
    with standard errors clustered on the PSUs within their strata: the
    table gives each term's estimate, standard error and p-value from the
    model as it was fitted beside those with the design, and the lines name
    the terms whose p-value crosses 0.05 or whose sign changes. A cluster
    of PSUs gives the standard errors that a survey package gives within
    about 1%, as R's survey gives for BRFSS, though it leaves out the
    gain of the strata. With ``outcome``, and ``by`` for its groups, the
    lines and the table give its weighted and unweighted share, or mean.
    The model's outcome gets the same line.
    """
    frame = _pandas(data)
    part = _rows_of(model, frame) if model is not None else frame
    w = pd.to_numeric(part[weights], errors="coerce").astype(float)
    usable = w.notna() & (w >= 0)
    rows = f"the {_plural(len(part), 'row')} of the model" if model is not None else f"the {_plural(len(part), 'row')}"
    print(f"The weights {weights} run from {_number(w[usable].min())} to {_number(w[usable].max())} in {rows}.")
    if not usable.all():
        print(f"{_plural(int((~usable).sum()), 'row')} have no weight, and every weighted number leaves them out.")
    name = outcome or (str(model.model.endog_names) if model is not None else None)
    if name is not None:
        values = part[name] if name in part.columns else pd.Series(np.asarray(model.model.endog), index=part.index)
        if by is not None:
            table = []
            for level, rows_of_level in part.groupby(by, observed=True, sort=True).groups.items():
                line, weighted_mean, plain_mean = _mean_line(name, values.loc[rows_of_level], w.loc[rows_of_level].where(usable))
                table.append((_level_text(level), weighted_mean, plain_mean, len(rows_of_level)))
                print(f"{by} {_level_text(level)}: {line[0].lower() + line[1:] if line.startswith('The') else line}")
            if model is None:
                frame_out = WholeTextFrame([row[1:] for row in table], index=pd.Index([row[0] for row in table], name=by), columns=["weighted", "unweighted", "rows"])
                return frame_out
        else:
            line, weighted_mean, plain_mean = _mean_line(name, values, w.where(usable))
            print(line)
            if model is None:
                return WholeTextFrame({"weighted": [weighted_mean], "unweighted": [plain_mean], "rows": [int(usable.sum())]}, index=pd.Index([name], name="column"))
    if model is None:
        print("Give a model or an outcome: there is nothing to weigh.")
        return WholeTextFrame({"weighted": [], "unweighted": []})
    family = _family(model)
    if family is None:
        print(f"The refit takes OLS, a GLM, logit, probit and Poisson models of statsmodels: {type(model.model).__name__} is none of them.")
        return WholeTextFrame({"estimate": []})
    import statsmodels.api as sm
    from statsmodels.tools.sm_exceptions import SpecificationWarning

    clusters, how = _clusters(part, strata, psu)
    endog, exog = np.asarray(model.model.endog, dtype=float), np.asarray(model.model.exog, dtype=float)
    kept = usable.to_numpy().copy()
    if clusters is not None:
        kept &= clusters >= 0
    scaled = w.to_numpy()[kept] / w.to_numpy()[kept].mean()
    refit = sm.GLM(endog[kept], exog[kept], family=family, var_weights=scaled)
    with warnings.catch_warnings():
        # statsmodels warns that var_weights with clusters are not fully supported: on BRFSS the errors match R's survey within 1%.
        warnings.simplefilter("ignore", SpecificationWarning)
        fitted = refit.fit(cov_type="cluster", cov_kwds={"groups": clusters[kept]}) if clusters is not None else refit.fit(cov_type="HC1")
    print(how)
    terms = list(model.model.exog_names)
    before = [np.asarray(getattr(model, part_name), dtype=float) for part_name in ("params", "bse", "pvalues")]
    after = [np.asarray(getattr(fitted, part_name), dtype=float) for part_name in ("params", "bse", "pvalues")]
    table = WholeTextFrame(
        {
            "estimate": before[0],
            "SE": before[1],
            "p": before[2],
            "weighted estimate": after[0],
            "weighted SE": after[1],
            "weighted p": after[2],
        },
        index=pd.Index(terms, name="term"),
    )
    changed = [
        term
        for term, row in table.iterrows()
        if term not in ("Intercept", "const") and ((row["p"] < ALPHA) != (row["weighted p"] < ALPHA) or np.sign(row["estimate"]) != np.sign(row["weighted estimate"]))
    ]
    counted = len([term for term in terms if term not in ("Intercept", "const")])
    design = "the weights and the clusters" if clusters is not None else "the weights"
    if not changed:
        print(f"No term crosses p = {ALPHA} or changes sign with {design}.")
    else:
        verbs = ("crosses", "changes") if len(changed) == 1 else ("cross", "change")
        print(f"{len(changed)} of {_plural(counted, 'term')} {verbs[0]} p = {ALPHA} or {verbs[1]} sign with {design}:")
        for term in changed[:NAMED_TERMS]:
            row = table.loc[term]
            print(
                f"{term}: {_number(row['estimate'])} (p {_p(row['p'])}) as fitted, and {_number(row['weighted estimate'])}"
                f" (SE {_number(row['weighted SE'])}, p {_p(row['weighted p'])}) with the design."
            )
        if len(changed) > NAMED_TERMS:
            print(f"And {len(changed) - NAMED_TERMS} more, in the table.")
    return table


# Rows that repeat the same unit, such as the mice of one donor or the weeks
# of one patient (design iteration 1.172).
# A column of times, by its name: the weeks or the rounds of a long table.
_TIMES = re.compile(
    r"^(?:(?:study|trial|visit|follow_?up)_)?"
    r"(?:week|day|month|year|hour|minute|visit|wave|timepoint|time_point|period|quarter|session|time|t|round|cycle|date)"
    r"(?:_(?:num|number|no|nr|index|idx))?$"
)
# The view shows a printed text of up to this many lines in full (SHORT_TEXT_LINES in src/model/logs.ts), and the refit names up to UNIT_TERMS terms.
SHOWN_LINES = 10
UNIT_TERMS = 3
# The tests that compare the groups, by the name that ``test`` takes.
_TESTS = {
    "t": "Student's t test",
    "welch": "Welch's t test",
    "anova": "a one-way analysis of variance",
    "mannwhitneyu": "the Mann-Whitney U test",
    "kruskal": "the Kruskal-Wallis test",
}


def _many(noun: str) -> str:
    """The plural of a noun that a column names: Donors, IDs, fetuses, mice."""
    if noun.lower().endswith("mouse"):
        return noun[:-5] + ("Mice" if noun[-5] == "M" else "mice")
    if noun.lower().endswith(("s", "x", "z", "ch", "sh")):
        return noun + "es"
    return noun + "s"


def _a(noun: str) -> str:
    """The noun with its article: "a Donor", "an ID", "an SNP"."""
    sounds = noun[:1] in "AEIOaeio" or (noun.isupper() and len(noun) <= 4 and noun[:1] in "AEFHILMNORSX")
    return f"{'an' if sounds else 'a'} {noun}"


def _compare(values: list[np.ndarray], test: str) -> float:
    """The p-value of a test of the groups' values: a t test, a one-way analysis of variance, or a test of ranks from scipy."""
    if test in ("mannwhitneyu", "kruskal"):
        from scipy import stats

        return float(stats.mannwhitneyu(*values).pvalue if test == "mannwhitneyu" else stats.kruskal(*values).pvalue)
    if test in ("t", "welch"):
        a, b = values
        va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
        if test == "welch":
            se2 = va + vb
            df = se2**2 / (va**2 / (len(a) - 1) + vb**2 / (len(b) - 1))
        else:
            df = len(a) + len(b) - 2
            pooled = ((len(a) - 1) * a.var(ddof=1) + (len(b) - 1) * b.var(ddof=1)) / df
            se2 = pooled * (1 / len(a) + 1 / len(b))
        t2 = (a.mean() - b.mean()) ** 2 / se2 if se2 > 0 else math.inf
        return 0.0 if math.isinf(t2) else _f_sf(t2, 1, df)
    joined = np.concatenate(values)
    groups = np.repeat(np.arange(len(values)), [len(group) for group in values])
    sizes = np.array([len(group) for group in values])
    means = np.array([group.mean() for group in values])
    k, n = len(values), len(joined)
    between = float((sizes * (means - joined.mean()) ** 2).sum()) / (k - 1)
    within = float(((joined - means[groups]) ** 2).sum()) / (n - k)
    return 0.0 if within == 0 else _f_sf(between / within, k - 1, n - k)


def _long_over(frame: pd.DataFrame, unit: str, skip: set[str]) -> str | None:
    """A column of times that with the unit names each row once, as the week of a patient does; None without one."""
    for column in frame.columns:
        if column in skip or column == unit:
            continue
        values = frame[column]
        if not (pd.api.types.is_datetime64_any_dtype(values) or _TIMES.match(str(column).lower())):
            continue
        both = frame[[unit, column]].dropna()
        if values.nunique() >= 2 and len(both) and not both.duplicated().any():
            return str(column)
    return None


def _term_columns(term: str) -> list[str | None]:
    """The columns that a term of a formula reads, None for a factor that transforms its column: ["arm", "sex"] for "arm:C(sex)"."""
    from .explore import _factor_column, _top_level

    factors = [part for piece in _top_level(term, "*") for part in _top_level(piece, ":")]
    return [_factor_column(factor) for factor in factors]


def _fixed_terms(model: Any, frame: pd.DataFrame, unit: str, noun: str) -> str | None:
    """The line that names the columns of a model's terms that stay the same within each unit: "Each Donor has one ASD_diagnosis."."""
    from .explore import _top_level

    formula = getattr(model.model, "formula", None)
    if not isinstance(formula, str) or "~" not in formula:
        return None
    rows = _rows_of(model, frame)
    columns = [
        column
        for term in _top_level(formula.split("~", 1)[1], "+")
        for column in _term_columns(term.strip())
        if column is not None and column in rows.columns and column != unit
    ]
    columns = list(dict.fromkeys(columns))
    fixed = [column for column in columns if bool((rows.groupby(unit, observed=True)[column].nunique() <= 1).all())]
    if not fixed:
        return None
    if len(fixed) <= 3:
        return f"Each {noun} has one {_listed(fixed)}."
    share = f"All {len(columns)}" if len(fixed) == len(columns) else f"{len(fixed)} of the {len(columns)}"
    return f"{share} columns of the model's terms stay the same within each {noun}, such as {_listed(fixed[:3])}."


def _refit_on_means(model: Any, frame: pd.DataFrame, unit: str, noun: str, nouns: str) -> tuple[list[str], list[str], Any, int]:
    """The model refitted on one row per unit, the means of its numbers: the lines on the fit, the lines of its terms, a table of the terms of both fits, None when no refit can run, and how many terms cross p = 0.05 or change sign."""
    from .explore import _top_level

    formula = getattr(model.model, "formula", None)
    if not isinstance(formula, str) or "~" not in formula:
        return ["The refit on the means needs a model fitted from a formula."], [], None, 0
    rows = _rows_of(model, frame)
    outcome, right = (part.strip() for part in formula.split("~", 1))
    kept, left_out, used = [], [], set()
    for term in (part.strip() for part in _top_level(right, "+")):
        columns = _term_columns(term)
        varying = [
            column
            for column in columns
            if column is not None
            and column in rows.columns
            and not pd.api.types.is_numeric_dtype(rows[column].dtype)
            and bool((rows.groupby(unit, observed=True)[column].nunique() > 1).any())
        ]
        if None in columns or varying:
            left_out.append(term)
        else:
            kept.append(term)
            used.update(columns)
    outcome_column = _term_columns(outcome)[0]
    if outcome_column is None or not kept:
        return [f"The model's terms vary within the {nouns}: no model of the {noun} means can hold them."], [], None, 0
    columns = [column for column in dict.fromkeys([outcome_column, *used]) if column in rows.columns]
    grouped = rows.groupby(unit, observed=True)
    numbers = [column for column in columns if pd.api.types.is_numeric_dtype(rows[column].dtype) and not pd.api.types.is_bool_dtype(rows[column].dtype)]
    means = grouped[numbers].mean() if numbers else pd.DataFrame(index=grouped.size().index)
    others = [column for column in columns if column not in numbers]
    if others:
        means = means.join(grouped[others].first())
    from statsmodels.genmod.generalized_linear_model import GLM

    arguments = {"family": model.model.family} if isinstance(model.model, GLM) else {}
    refit = type(model.model).from_formula(f"{outcome} ~ {' + '.join(kept)}", data=means.reset_index(), **arguments)
    if len(means) <= len(refit.exog_names):
        return [f"The {len(means):,} {noun} means are too few for the {len(refit.exog_names)} terms of the model."], [], None, 0
    try:
        fitted = refit.fit(disp=0)
    except TypeError:
        fitted = refit.fit()
    said = []
    if left_out:
        verb = "varies" if len(left_out) == 1 else "vary"
        said.append(f"{_listed(left_out)} {verb} within the {nouns}, and the model of their means leaves {'it' if len(left_out) == 1 else 'them'} out.")
    terms = [term for term in fitted.params.index if term in model.params.index]
    table = WholeTextFrame(
        {
            "estimate": [float(model.params[term]) for term in terms],
            "p": [float(model.pvalues[term]) for term in terms],
            f"estimate on the {noun} means": [float(fitted.params[term]) for term in terms],
            f"p on the {noun} means": [float(fitted.pvalues[term]) for term in terms],
        },
        index=pd.Index(terms, name="term"),
    )
    named = [term for term in terms if term not in ("Intercept", "const")]
    changed = [
        term
        for term in named
        if (table.loc[term, "p"] < ALPHA) != (table.loc[term, f"p on the {noun} means"] < ALPHA)
        or np.sign(table.loc[term, "estimate"]) != np.sign(table.loc[term, f"estimate on the {noun} means"])
    ]
    where = f"on the {len(means):,} {noun} means"
    if not changed:
        said.append(f"No term crosses p = {ALPHA} or changes sign {where}.")
    else:
        verbs = ("crosses", "changes") if len(changed) == 1 else ("cross", "change")
        said.append(f"{len(changed)} of {_plural(len(named), 'term')} {verbs[0]} p = {ALPHA} or {verbs[1]} sign {where}:")
    # The terms that change first, then the others by their p-value on the rows.
    shown = changed + sorted((term for term in named if term not in changed), key=lambda term: table.loc[term, "p"])
    lines = [
        f"{term}: {_number(table.loc[term, 'estimate'])} (p {_p(table.loc[term, 'p'])}) on the rows,"
        f" and {_number(table.loc[term, f'estimate on the {noun} means'])} (p {_p(table.loc[term, f'p on the {noun} means'])}) on the means."
        for term in shown
    ]
    return said, lines, table, len(changed)


def unit_repeats(data: Any, unit: str, outcome: str | None = None, by: str | None = None, *, model: Any = None, test: str | None = None):
    """How the rows of a frame repeat the same unit, such as the mice of one donor, and what that does to a comparison of the rows.

    The lines give how many units and rows there are, and the rows of one
    unit (the fewest, the median and the most); how alike the rows of one
    unit are for ``outcome``, as the intraclass correlation ICC(1), within
    each level of ``by`` when it is given; and the number of independent rows
    that the rows count as, ``n / (1 + (m - 1) ICC)``, where m is the mean
    count of rows of a unit weighted by those counts (Kish's design effect).
    A column of times that with the unit names each row once, such as a
    week, makes the rows a long table of measures over time, and a line
    says so.

    ``by`` names the groups that an analysis compares: the line gives the
    comparison on the rows and on the means of each unit, one row per unit
    and level of ``by``, with ``test``: "t" for Student's t test, "welch",
    "anova", "mannwhitneyu" or "kruskal". Without ``test``, Welch's t test
    compares two groups and a one-way analysis of variance more. ``data`` can
    also be a mapping of frames, one per group: ``{"meconium": meconium,
    "controls": controls}``. With ``model``, a model of statsmodels fitted
    from a formula on ``data``, the model is fitted again on the means of
    each unit, and the lines name the terms whose p-value crosses 0.05 or
    whose sign changes, those first. A term of text that varies within the
    units stays out of that refit. The lines are at most SHOWN_LINES, as
    many as Whybook shows of a printed text in full.
    """
    names = None
    if isinstance(data, Mapping):
        if by is not None:
            raise ValueError("a mapping of frames names its groups by its keys: give no by")
        names = [str(label) for label in data]
        by = "group" if all("group" not in _pandas(part).columns for part in data.values()) else "__group__"
        frame = pd.concat([_pandas(part).assign(**{by: str(label)}) for label, part in data.items()], ignore_index=True)
    else:
        frame = _pandas(data)
    if outcome is None and model is not None:
        outcome = str(model.model.endog_names)
    if outcome is None:
        raise ValueError("give the outcome, or a model whose outcome it is")
    noun = _noun(unit)
    nouns = _many(noun)
    needed = [column for column in dict.fromkeys([unit, outcome, *([by] if by else [])])]
    without = int(frame[unit].isna().sum())
    part = frame[needed].dropna()
    sizes = part.groupby(unit, observed=True).size()
    sizes = sizes[sizes > 0]
    k, n = len(sizes), int(sizes.sum())
    if k < 2 or sizes.max() < 2:
        print(f"{_plural(n, 'row')} of {_plural(k, noun)}: no {noun} has two rows, so no row repeats one.")
        return WholeTextFrame({"rows": []})
    said = []
    if sizes.min() == sizes.max():
        said.append(f"{n:,} rows of {k:,} {nouns}, {sizes.min():,} each.")
    else:
        said.append(f"{n:,} rows of {k:,} {nouns}: {sizes.min():,} to {sizes.max():,} rows each, median {_number(sizes.median())}.")
    if without:
        said.append(f"{_plural(without, 'row')} have no {unit}, and the lines leave them out.")
    over = _long_over(frame, unit, {outcome, *([by] if by else [])})
    if over:
        said.append(f"Each {noun} has one row per {over}: a long table of measures over {over}.")
    fixed = _fixed_terms(model, frame, unit, noun) if model is not None else None
    if fixed:
        said.append(fixed)
    if by is not None:
        held = part.groupby(unit, observed=True)[by].nunique()
        what = "group" if names else by
        if bool((held <= 1).all()):
            counts = part.drop_duplicates(subset=[unit]).groupby(by, observed=True).size()
            if len(counts) <= 4:
                pieces = [f"{_level_text(level)} holds {_plural(int(count), noun) if index == 0 else f'{int(count):,}'}" for index, (level, count) in enumerate(counts.items())]
                said.append(f"Each {noun} has one {what}: {_listed(pieces)}.")
            else:
                said.append(f"Each {noun} has one {what}: the {len(counts)} levels of {what} hold {counts.min():,} to {counts.max():,} {nouns} each.")
        else:
            mixed = int((held > 1).sum())
            said.append(f"{mixed:,} of the {k:,} {nouns} have rows in more than one {'group' if names else f'level of {by}'}.")
    values = part[outcome].astype(float)
    what = f"the variance of {outcome}"
    if model is not None:
        # What the model leaves: the terms that it fits are no likeness of a unit's rows.
        left = model.resid if hasattr(model, "resid") else model.resid_response
        residuals = pd.Series(np.asarray(left, dtype=float), index=_rows_of(model, frame).index)
        values = residuals.reindex(part.index).dropna()
        part = part.loc[values.index]
        what = "the variance that the model leaves"
    elif by is not None:
        # Within the groups: the difference between them is the comparison itself, not a likeness of a unit's rows.
        values = values - values.groupby(part[by], observed=True).transform("mean")
    if bool((part.groupby(unit, observed=True)[outcome].nunique() <= 1).all()):
        estimate = 1.0
        said.append(f"{outcome} is the same in every row of {_a(noun)}: all of its variance lies between the {nouns}.")
    else:
        found = _icc_numbers(values, part[unit])
        estimate, low, high = (found[0], found[1], found[2]) if found else (0.0, 0.0, 0.0)
        within = f"Within each {'group' if names else f'level of {by}'}, " if by is not None and model is None else ""
        share = f"{_share(max(estimate, 0.0))} of {what}"
        said.append(f"{within}{share if within else share[0].upper() + share[1:]} lies between the {nouns} (ICC {estimate:.2f}, 95% CI {low:.2f} to {high:.2f}).")
    weighted_size = float((sizes**2).sum()) / n
    effect = 1 + (weighted_size - 1) * min(max(estimate, 0.0), 1.0)
    said.append(f"So the {n:,} rows count as about {round(n / effect):,} independent rows (design effect {effect:.1f}).")
    if model is not None:
        refit_said, term_lines, table, crossed = _refit_on_means(model, frame, unit, noun, nouns)
        said += refit_said
        if table is not None:
            # As many terms as the view shows in full, and a line for the others that cross or change sign: the table holds them.
            room = max(1, min(UNIT_TERMS, SHOWN_LINES - len(said) - 1))
            said += term_lines[:room]
            if crossed > room:
                said.append(f"And {crossed - room} more, in the table.")
            print("\n".join(said))
            return table
    print("\n".join(said))
    if by is None:
        return WholeTextFrame(
            {
                nouns: [k],
                "rows": [n],
                "rows of one": [f"{sizes.min():,} to {sizes.max():,}, median {_number(sizes.median())}"],
                "ICC": [round(estimate, 3)],
                "design effect": [round(effect, 2)],
                "independent rows": [round(n / effect)],
            },
            index=pd.Index([outcome]),
        )
    levels = list(pd.unique(part[by])) if names is None else [name for name in names if name in set(part[by])]
    if test is None:
        test = "welch" if len(levels) == 2 else "anova"
    if test not in _TESTS:
        raise ValueError(f"test must be one of {', '.join(_TESTS)}")
    if test in ("t", "welch", "mannwhitneyu") and len(levels) != 2:
        test = "anova" if test != "mannwhitneyu" else "kruskal"
    means = part.groupby([unit, by], observed=True)[outcome].mean().reset_index()
    rows_p = _compare([part.loc[part[by] == level, outcome].to_numpy(dtype=float) for level in levels], test)
    means_p = _compare([means.loc[means[by] == level, outcome].to_numpy(dtype=float) for level in levels], test)
    compared = _listed([str(level) for level in levels]) if names else by
    print(f"{compared} on the {n:,} rows, {_TESTS[test]}: p {_p(rows_p)}.")
    nested = len(means) == k
    on = f"the {len(means):,} {noun} means" if nested else f"the {len(means):,} means of each {noun} in each {'group' if names else f'level of {by}'}"
    print(f"The same test on {on}: p {_p(means_p)}.")
    return WholeTextFrame(
        {"n": [n, len(means)], "test": [_TESTS[test], _TESTS[test]], "p": [_p(rows_p).removeprefix("= "), _p(means_p).removeprefix("= ")]},
        index=pd.Index(["the rows", f"the {noun} means"], name=outcome),
    )


# Whether two columns are crossed or nested, and which of their combinations
# hold rows (design iteration 1.173): the answers of two questions that a
# column dropped onto another offers.


def _pair(data: Any, a: str, b: str) -> pd.DataFrame:
    """The table of the counts of each combination of the levels of ``a``, by row, and ``b``, by column."""
    part = _pandas(data)[[a, b]].dropna()
    return pd.crosstab(_observed(part[a]), _observed(part[b]))


def nesting(data: Any, a: str, b: str):
    """Whether ``a`` is nested within ``b``, crossed with it, or neither: for each level of ``a``, how many levels of ``b`` it meets.

    ``a`` is nested in ``b`` when each level of ``a`` meets one level of
    ``b``, as each mouse sits in one donor; the two are crossed when each
    level of ``a`` meets every level of ``b``, as each donor gives both
    treatments. The table has a row per level of ``a`` with its rows and the
    count of the levels of ``b`` that it meets, and that level when it meets
    one. The lines name the result, and a mixed result with its counts.
    """
    counts = _pair(data, a, b)
    if counts.empty:
        print(f"No row has both {a} and {b}.")
        return WholeTextFrame({"rows": []})
    held = counts.to_numpy() > 0
    met, holding = held.sum(axis=1), held.sum(axis=0)
    levels, groups = len(counts.index), len(counts.columns)
    table = WholeTextFrame(
        {
            "rows": counts.sum(axis=1).to_numpy(),
            f"levels of {b}": met,
            b: [_level_text(counts.columns[int(np.argmax(row))]) if row.sum() == 1 else "" for row in held],
        },
        index=counts.index,
    )
    table.index.name = a
    if levels < 2 or groups < 2:
        lone, many = (a, b) if levels < 2 else (b, a)
        print(f"Every row has one level of {lone}: {a} and {b} can be neither nested nor crossed.")
        return table
    if (met == 1).all():
        print(f"Each of the {levels:,} levels of {a} sits in one level of {b}: {a} is nested in {b}.")
        if groups <= 4:
            pieces = [f"{_level_text(level)} holds {count:,}" for level, count in zip(counts.columns, holding)]
            print(f"{_listed(pieces)} levels of {a}.")
        else:
            print(f"Each level of {b} holds {holding.min():,} to {holding.max():,} levels of {a}.")
        return table
    if (met == groups).all():
        each = f"both {_level_text(counts.columns[0])} and {_level_text(counts.columns[1])}" if groups == 2 else f"all {groups} levels of {b}"
        print(f"{a} and {b} are crossed: each level of {a} has {each}.")
        return table
    if (holding == 1).all():
        print(f"{a} is not nested in {b}: each of the {groups:,} levels of {b} sits in one level of {a}, so {b} is nested in {a}.")
        return table
    one, every = int((met == 1).sum()), int((met == groups).sum())
    between = met[(met > 1) & (met < groups)]
    verbs = {count: "meets" if count == 1 else "meet" for count in (one, every, len(between))}
    parts = []
    if one:
        parts.append(f"{one:,} {verbs[one]} one level of {b}")
    if every:
        parts.append(f"{every:,} {verbs[every]} {'both' if groups == 2 else f'all {groups}'}")
    if len(between):
        spread = f"{between.min()}" if between.min() == between.max() else f"{between.min()} to {between.max()}"
        parts.append(f"{len(between):,} {verbs[len(between)]} {spread}")
    print(f"{a} is neither nested in {b} nor crossed with it: of the {levels:,} levels of {a}, {_listed(parts)}.")
    return table


def combinations(data: Any, a: str, b: str):
    """Which combinations of the levels of ``a`` and ``b`` hold rows: the cross table, and the combinations that hold none.

    The table has a row per level of ``a`` and a column per level of ``b``
    with the count of rows of each combination, and the rows of each level of
    ``a``. The lines count the combinations that hold no row, and name up to
    three of them, or say that every combination holds rows and how many.
    """
    counts = _pair(data, a, b)
    if counts.empty:
        print(f"No row has both {a} and {b}.")
        return WholeTextFrame({"rows": []})
    names = [_level_text(level) for level in counts.columns]
    table = WholeTextFrame(counts.to_numpy(), index=counts.index, columns=names)
    table["rows"] = counts.sum(axis=1).to_numpy()
    table.index.name = a
    total = counts.size
    empty = [(_level_text(level), names[at]) for level, row in zip(counts.index, counts.to_numpy()) for at in np.flatnonzero(row == 0)]
    if not empty:
        low, high = int(counts.to_numpy().min()), int(counts.to_numpy().max())
        rows = f"{low:,} rows each" if low == high else f"{low:,} to {high:,} rows each"
        print(f"Every one of the {total:,} combinations of {a} and {b} holds rows: {rows}.")
        return table
    verb = "holds" if len(empty) == 1 else "hold"
    line = f"{len(empty):,} of {total:,} combinations of {a} and {b} {verb} no row"
    if len(empty) <= 3:
        line += ": " + _listed([f"{first} with {second}" for first, second in empty])
    print(line + ".")
    held = counts.to_numpy() > 0
    if (held.sum(axis=1) == 1).all():
        print(f"Each level of {a} meets one level of {b}: the empty combinations are those of a nesting.")
    elif (held.sum(axis=0) == 1).all():
        print(f"Each level of {b} meets one level of {a}: the empty combinations are those of a nesting.")
    return table
