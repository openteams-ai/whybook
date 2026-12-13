"""Checks of how a study's samples were made: a batch that holds one group only, a main variation that follows the order of the samples, a date inside the sample IDs, and survey weights.

Rules of "Worth asking next" answer with these helpers, with no model
(design iterations 1.163, 1.164, 1.170 and 1.171). A column named as a
batch, such as the lane of a sequencer, beside a column that the analysis
compares asks whether the batch is confounded with it. A table of samples
with many measures asks whether its main variation follows the order of the
samples. A date inside the sample IDs, such as 180513 of TSH-PL180513004,
asks whether it is confounded with the groups. A model fitted without the
weights of a survey asks whether the weights change it. Each helper prints
its result in a few short lines and returns a pandas DataFrame, as the
helpers of explore.py do.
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
