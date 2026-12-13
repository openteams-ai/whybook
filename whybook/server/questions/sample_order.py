"""The order rule: a table of samples with many measures asks whether its main variation follows the order of the samples (design iteration 1.164).

de Goffau et al. (2021) found two batches in the order of the samples of
Rackaityte et al.'s table of fetal gut bacteria: on the first principal
component against the place of each sample, the first 80 samples, up to
1616L, stood apart, and all of them were meconium. No column held that
batch, so no question could come from a column. "Does the main variation
follow the order of the samples?", answered by ``whybook.sample_order``
with no model, draws the first two components against the order.

A table of samples is one of three kinds:

- Samples as columns: every column holds numbers, there are 10 or more
  columns and more rows than columns, and another frame lists the samples,
  as a sample sheet does: as many rows as the table has columns, a column
  that names each row, and a column of 2 to 20 levels that sorts them into
  groups. ``kept`` lists the 210 columns of ``percent`` with their type.
- Samples as rows, every column holding numbers: 10 rows or more, and more
  columns than rows, as 318 samples by 4,812 proteins.
- Samples as rows beside other columns: 10 measures or more, where the
  columns of one measure numbered over days count once, and a column named
  as an ID whose whole numbers count the samples, such as MouseID from 1 to
  75. A sample ID that names each row once gives the order; one that starts
  again, as MouseID does in each round, leaves the order of the rows.

A frame whose column names are numbers or years is a series over time, and
gets no question. So does any other wide frame. In the 45 public notebooks
whose state research/real-notebooks.md kept, no frame is a table of samples
by these rules. Without its sample sheet, the first kind would take 18
frames of 8 of them, such as 1,000 loans by 47 columns of numbers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Protocol

from .. import codegen
from .batches import words
from .models import Context

# The fewest samples, and measures, that a table of samples has.
MIN_SAMPLES = 10
MIN_MEASURES = 10
# A sample sheet sorts its samples into 2 to this many groups.
MAX_SHEET_LEVELS = 20

NUMBER_NAME = re.compile(r"^[-+]?\d+(?:\.\d+)?$")
# The number that ends a column of one measure numbered over days: pain_1 and PAY_AMT6.
NUMBERED = re.compile(r"[_\s.-]*\d+$")
NUMBERS = frozenset({"int", "num"})

TEXT = "Does the main variation follow the order of the samples?"


class _Cell(Protocol):
    defs: tuple[str, ...]


def is_id_name(name: str) -> bool:
    """Whether a column's name says that it is an ID: MouseID, sample_id, ID; not idle_time or paid."""
    return "id" in words(name)


@dataclass(frozen=True)
class Table:
    """A table of samples: the frame, the axis that holds its samples, and how ``whybook.sample_order`` reads it."""

    frame: str
    samples: str
    count: int
    # The column that names each sample, and the column that orders them, of a frame with samples as rows.
    label: str | None = None
    order: str | None = None
    # Each measure scaled to a standard deviation of 1, for measures in different units.
    standardise: bool = False
    # The frame that lists the samples of a table with samples as columns.
    sheet: str | None = None


def _numbers_as_names(columns: Iterable[str]) -> bool:
    """Whether most of the column names are numbers, as the years of a series over time are."""
    names = [str(column) for column in columns]
    return bool(names) and sum(bool(NUMBER_NAME.match(name)) for name in names) * 2 >= len(names)


def sheet_of(frame: str, count: int, context: Context) -> str | None:
    """Another frame that lists ``count`` samples, a row each: a column that names each row, and one of 2 to 20 levels that groups them."""
    for other, columns in context.frames.items():
        if other == frame or context.frame_rows.get(other) != count:
            continue
        names = [column for column, tag in columns.items() if tag in ("cat", "text", "id") and context.levels(other, column) == count]
        groups = [
            column
            for column, tag in columns.items()
            if tag in ("cat", "ord", "bool") and 2 <= (context.levels(other, column) or 0) <= MAX_SHEET_LEVELS
        ]
        if names and groups:
            return other
    return None


def _counted_id(frame: str, column: str, rows: int, context: Context) -> bool:
    """Whether a column named as an ID holds whole numbers that count the samples: at least 10 values, from the lowest to the highest with few gaps."""
    stats = context.stats.get(frame, {}).get(column)
    if stats is None or stats.unique is None or stats.unique < MIN_SAMPLES:
        return False
    low, high = stats.minimum, stats.maximum
    if not isinstance(low, (int, float)) or not isinstance(high, (int, float)) or isinstance(low, bool) or isinstance(high, bool):
        return False
    if not (float(low).is_integer() and float(high).is_integer()):
        return False
    return high - low + 1 <= 1.1 * stats.unique and stats.unique <= rows


def measures_of(frame: str, context: Context) -> set[str]:
    """The measures of a frame with samples as rows: its columns of numbers that are no ID, of more than 5 values, with a measure numbered over days counted once."""
    found = set()
    for column, tag in context.frames.get(frame, {}).items():
        if tag not in NUMBERS or is_id_name(column):
            continue
        levels = context.levels(frame, column)
        if levels is not None and levels <= 5:
            continue
        found.add(NUMBERED.sub("", str(column)) or str(column))
    return found


def table_of(frame: str, context: Context) -> Table | None:
    """The frame as a table of samples, or None for any other frame."""
    columns = context.frames.get(frame, {})
    rows = context.frame_rows.get(frame)
    if not columns or rows is None or _numbers_as_names(columns):
        return None
    every = all(tag in NUMBERS for tag in columns.values())
    width = len(columns)
    if every and width >= MIN_SAMPLES and rows > width:
        sheet = sheet_of(frame, width, context)
        return Table(frame, "columns", width, sheet=sheet) if sheet else None
    if every and rows >= MIN_SAMPLES and width > rows:
        return Table(frame, "rows", rows)
    if len(measures_of(frame, context)) < MIN_MEASURES:
        return None
    for column, tag in columns.items():
        if tag in NUMBERS and is_id_name(column) and _counted_id(frame, column, rows, context):
            levels = context.levels(frame, column)
            # An ID that names each row once orders the samples; one that starts again in each round leaves the order of the rows.
            order = column if levels == rows else None
            return Table(frame, "rows", rows, label=column, order=order, standardise=True)
    return None


def _same_samples(table: Table, context: Context) -> tuple[object, ...]:
    """What tells one set of samples: the names of the columns that hold them, or the columns and the count of the rows."""
    columns = tuple(str(column) for column in context.frames[table.frame])
    return ("columns", columns) if table.samples == "columns" else ("rows", columns, table.count)


def pick(cells: Iterable[_Cell], context: Context) -> Table | None:
    """The table of samples to ask about, None without one.

    Tables of the same samples, such as the FPKM of 26 samples and their log,
    count as one set. The set that the newest cell makes goes first, and of
    it the table that the kernel lists first: the samples before a later
    step changed them, such as a correction of a batch.
    """
    sets: dict[tuple[object, ...], list[Table]] = {}
    for frame in context.frames:
        table = table_of(frame, context)
        if table is not None:
            sets.setdefault(_same_samples(table, context), []).append(table)
    if not sets:
        return None
    newest = {}
    for index, cell in enumerate(cells):
        for name in cell.defs:
            newest[name] = index
    latest = max(sets.values(), key=lambda tables: max(newest.get(table.frame, -1) for table in tables))
    return latest[0]


def code(table: Table) -> str:
    """The cell that answers the question: ``whybook.sample_order`` on the table."""
    arguments = [table.frame]
    if table.samples == "rows":
        arguments.append('samples="rows"')
    if table.label is not None:
        arguments.append(f"label={codegen.literal(table.label)}")
    if table.order is not None:
        arguments.append(f"order={codegen.literal(table.order)}")
    if table.standardise:
        arguments.append("standardise=True")
    return "\n".join([codegen.comment(TEXT), "import whybook", "", f"whybook.sample_order({', '.join(arguments)})"])


def reason(table: Table, context: Context) -> str:
    """Why the frame is a table of samples, under the question: "percent holds 210 samples as columns, listed in kept"."""
    if table.label is not None:
        stats = context.stats.get(table.frame, {}).get(table.label)
        low, high = (stats.minimum, stats.maximum) if stats else (None, None)
        span = f", {low:g} to {high:g}" if isinstance(low, (int, float)) and isinstance(high, (int, float)) else ""
        return f"{table.frame} numbers its {table.count:,} rows by {table.label}{span}"
    listed = f", listed in {table.sheet}" if table.sheet else ""
    return f"{table.frame} holds {table.count:,} samples as {table.samples}{listed}"
