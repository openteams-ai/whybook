"""The batch rule: a column named as a batch, beside a column of categories that the analysis compares (design iteration 1.163).

In Lin et al.'s comparison of human and mouse tissues (PNAS 2014), 22 of
the 26 samples sat in a lane of the sequencer that held one species only.
The cross table of lane and species shows it, and no question proposed it.
A column whose name says that it is a batch, such as ``lane``, ``plate`` or
``processing_date``, and a column that the cells compare ask "Is lane
confounded with species?", which ``whybook.confounded`` answers with no
model.

A column is compared when a cell names it in a formula, groups by it
(``groupby``, ``pd.crosstab``, ``pivot_table``, the ``hue`` or a facet of a
plot), compares it with ``==``, ``!=``, ``in``, ``eq``, ``ne`` or
``isin``, or picks rows with it, as ``kept[kept["control"]]`` does. A test
between groups picks its groups in one of these ways, and so does reading
a clustering against labels, as ``same_species`` of the ENCODE notebook
does. Without a column named as a batch, or with a batch column that is the
outcome, the rule offers nothing.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Protocol

from .. import codegen
from .marks import as_data
from .models import Context, Variable
from .templates import MAX_GROUP_LEVELS, TIME_NAME, is_time, is_unit

# The words that name a batch: where, on what, when or by whom the samples
# were processed. A name matches by its whole words, in snake_case or in
# camelCase: lane, flowcellID and run_id do, and runtime does not.
BATCH_WORDS = frozenset(
    {
        "lane",
        "flowcell",
        "run",
        "plate",
        "batch",
        "chip",
        "array",
        "kit",
        "lot",
        "centre",
        "center",
        "site",
        "operator",
        "instrument",
        "machine",
        "sequencer",
        "extraction",
    }
)
# Two words that name a batch together: flow_cell, scanDate, processing_date.
BATCH_PAIRS = frozenset({("flow", "cell"), ("scan", "date"), ("processing", "date")})

_PARTS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")

# The tags of the listing that a batch can have: a lane is text, a plate a
# whole number, a processing date a date, and a plate_id an id.
BATCH_TAGS = frozenset({"cat", "ord", "bool", "int", "num", "id", "date"})
# The tags of a column of groups, and of those the ones whose values are
# named: a species reads better in a question than a flag.
GROUP_TAGS = frozenset({"cat", "ord", "bool", "int", "num"})
NAMED_TAGS = frozenset({"cat", "ord"})

# Keyword arguments that split rows into groups in any call: the hue and the facets of a plot.
GROUPING_KEYWORDS = frozenset({"hue", "col", "row", "style"})
# Keyword arguments that split rows into groups in calls of these functions only: sort_values(by=...) splits nothing.
GROUPING_CALLS = {
    "groupby": frozenset({"by"}),
    "boxplot": frozenset({"by"}),
    "hist": frozenset({"by"}),
    "pivot_table": frozenset({"index", "columns"}),
    "pivot": frozenset({"index", "columns"}),
    "crosstab": frozenset({"index", "columns"}),
}
# What reads a column's values as they are: .values, .to_numpy() and the like.
_PASSING_ATTRIBUTES = frozenset({"values", "array", "str", "dt", "cat"})
_PASSING_CALLS = frozenset({"to_numpy", "astype", "to_list", "tolist", "copy", "fillna", "dropna", "unique"})
_COMPARING_METHODS = frozenset({"eq", "ne", "isin"})

# A frame offers at most this many batch questions to "Worth asking next".
MAX_QUESTIONS = 2
# The template of the question in the options of a drop, which goes first there.
TEMPLATE = "batch_confounding"


class _Cell(Protocol):
    source: str
    formulas: tuple[str, ...]


def words(name: str) -> list[str]:
    """The words of a name in lower case: ["flowcell", "id"] for flowcellID, ["scan", "date"] for scan_date."""
    return [part.lower() for part in _PARTS.findall(str(name))]


def is_batch(name: str) -> bool:
    """Whether a column's name says that it is a batch: lane, plate_no, FlowCell, processing_date."""
    found = words(name)
    return any(word in BATCH_WORDS for word in found) or any(pair in BATCH_PAIRS for pair in zip(found, found[1:]))


def _column(node: ast.AST) -> str | None:
    """The column that an expression reads: "species" for ``samples["species"]``, ``samples["species"].values[best]`` and ``df.species``."""
    while True:
        if isinstance(node, ast.Subscript):
            key = node.slice
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                return key.value
            if (
                isinstance(key, ast.Tuple)
                and isinstance(node.value, ast.Attribute)
                and node.value.attr in ("loc", "at")
                and key.elts
                and isinstance(key.elts[-1], ast.Constant)
                and isinstance(key.elts[-1].value, str)
            ):
                return key.elts[-1].value
            # A position or a mask of the column's values: [best], [:3].
            node = node.value
        elif isinstance(node, ast.Attribute) and node.attr in _PASSING_ATTRIBUTES:
            node = node.value
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _PASSING_CALLS:
            node = node.func.value
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            # df.species: a column only where the frame has one of that name, which the caller checks.
            return node.attr
        else:
            return None


def _columns(node: ast.AST | None) -> set[str]:
    """The columns that a value names: a string, a list of strings, or expressions that read columns."""
    if node is None:
        return set()
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, (ast.List, ast.Tuple)):
        return {name for item in node.elts for name in _columns(item)}
    found = _column(node)
    return {found} if found else set()


def _mask(node: ast.AST) -> str | None:
    """The column that picks rows as a mask, as in ``kept[kept["control"]]`` and ``df.loc[~df["control"], "x"]``."""
    if isinstance(node, ast.Tuple) and node.elts:
        node = node.elts[0]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.Invert, ast.Not)):
        node = node.operand
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
        return node.slice.value
    return None


def _function(call: ast.Call) -> str | None:
    func = call.func
    return func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None


def compared_in(source: str, formulas: Iterable[str] = ()) -> set[str]:
    """The columns that one cell compares, by name: in a formula, as a key of groups, in a comparison, or as a mask of rows."""
    found: set[str] = set()
    for formula in formulas:
        sides = codegen.formula_terms(formula)
        if sides is None:
            continue
        outcome, terms = sides
        for term in [outcome, *terms]:
            for factor in codegen.term_factors(term) or []:
                column = codegen.factor_column(factor)
                if column:
                    found.add(column)
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return found
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.NotEq, ast.In, ast.NotIn)):
            for side in (node.left, node.comparators[0]):
                column = _column(side)
                if column:
                    found.add(column)
        elif isinstance(node, ast.Call):
            name = _function(node)
            if isinstance(node.func, ast.Attribute) and name in _COMPARING_METHODS:
                column = _column(node.func.value)
                if column:
                    found.add(column)
            if name == "groupby" and node.args:
                found |= _columns(node.args[0])
            if name == "crosstab":
                for argument in node.args[:2]:
                    found |= _columns(argument)
            wanted = GROUPING_KEYWORDS | GROUPING_CALLS.get(name or "", frozenset())
            for keyword in node.keywords:
                if keyword.arg in wanted:
                    found |= _columns(keyword.value)
        elif isinstance(node, ast.Subscript):
            column = _mask(node.slice)
            if column:
                found.add(column)
    return found


def compared_columns(cells: Iterable[_Cell]) -> Counter[str]:
    """The columns that the cells compare, by name, with how many cells compare each."""
    counts: Counter[str] = Counter()
    for cell in cells:
        counts.update(compared_in(cell.source, cell.formulas))
    return counts


def _outcomes(context: Context) -> set[str]:
    return {str(name) for name in (context.outcome, *context.outcomes) if name}


def _few(levels: int | None, rows: int | None, tag: str, named: frozenset[str]) -> bool:
    """Whether a column holds 2 to MAX_GROUP_LEVELS values, two rows or more each on average.

    Without a count from the view, a category of the listing counts: it
    holds at most 50 values, or one for every two rows.
    """
    if levels is None:
        return tag in named
    return 2 <= levels <= MAX_GROUP_LEVELS and (rows is None or 2 * levels <= rows)


def batch_column(frame: str, column: str, context: Context) -> bool:
    """Whether a column of ``frame`` is a batch that a question can ask about: named as one, of few levels, and not the outcome."""
    tag = context.frames.get(frame, {}).get(column)
    if tag not in BATCH_TAGS or not is_batch(column) or str(column) in _outcomes(context):
        return False
    return _few(context.levels(frame, column), context.frame_rows.get(frame), tag, NAMED_TAGS | {"bool"})


def group_column(frame: str, column: str, context: Context) -> bool:
    """Whether a column of ``frame`` holds groups to compare: a category of few levels that is no batch, no unit and no time."""
    tag = context.frames.get(frame, {}).get(column)
    if tag not in GROUP_TAGS or is_batch(column) or column == context.unit or TIME_NAME.match(str(column).lower()):
        return False
    return _few(context.levels(frame, column), context.frame_rows.get(frame), tag, NAMED_TAGS | {"bool"})


@dataclass(frozen=True)
class Pair:
    """A batch and the groups that the cells compare, in the frame that holds both with the most rows."""

    frame: str
    batch: str
    group: str
    # How many cells compare the group.
    cells: int


def pairs(cells: Iterable[_Cell], context: Context) -> list[Pair]:
    """The batches to ask about, each with the column of groups that most cells compare, at most MAX_QUESTIONS.

    Of two columns of groups that as many cells compare, a named category
    goes before a flag or a number: "Is batch confounded with type?"
    before "... with control?". Then the one with fewer levels.
    """
    compared = compared_columns(cells)
    found: dict[tuple[str, str], Pair] = {}
    for frame, columns in context.frames.items():
        rows = context.frame_rows.get(frame, 0)
        for batch in columns:
            if not batch_column(frame, batch, context):
                continue
            for group, count in compared.items():
                if group == batch or group not in columns or not group_column(frame, group, context):
                    continue
                key = (str(batch), str(group))
                if key not in found or rows > context.frame_rows.get(found[key].frame, 0):
                    found[key] = Pair(frame, batch, group, count)
    best: dict[str, Pair] = {}

    def rank(pair: Pair) -> tuple[int, int, int]:
        tag = context.frames[pair.frame][pair.group]
        levels = context.levels(pair.frame, pair.group) or MAX_GROUP_LEVELS
        return (pair.cells, tag in NAMED_TAGS, -levels)

    for pair in found.values():
        if pair.batch not in best or rank(pair) > rank(best[pair.batch]):
            best[pair.batch] = pair
    return sorted(best.values(), key=lambda pair: -pair.cells)[:MAX_QUESTIONS]


def text(batch: str, group: str) -> str:
    return f"Is {as_data(batch)} confounded with {as_data(group)}?"


def unit_of(frame: str, batch: str, group: str, context: Context) -> str | None:
    """The unit that the answer counts once, when ``frame`` holds it: the patients of a frame of their visits."""
    unit = context.unit
    return unit if unit and unit in context.frames.get(frame, {}) and unit not in (batch, group) else None


def code(frame: str, batch: str, group: str, unit: str | None = None) -> str:
    """The cell that answers the question: the cross table of ``whybook.confounded``, each unit once with ``unit``."""
    by_unit = f", unit={codegen.literal(unit)}" if unit else ""
    return "\n".join(
        [
            codegen.comment(text(batch, group)),
            "import whybook",
            "",
            f"whybook.confounded({frame}, {codegen.literal(batch)}, {codegen.literal(group)}{by_unit})",
        ]
    )


def reason(pair: Pair) -> str:
    return f"{pair.batch} names a batch, and the analysis compares {pair.group}"


# The kinds of a dropped column that a batch can have, and that groups can have.
BATCH_KINDS = frozenset({"categorical", "binary", "numeric", "id", "datetime"})
GROUP_KINDS = frozenset({"categorical", "binary"})


def dropped(a: Variable, b: Variable, context: Context) -> tuple[Variable, Variable] | None:
    """The batch and the groups of two columns of one frame dropped onto each other, in either order; None when they are no such pair."""
    for batch, group in ((a, b), (b, a)):
        if batch.parent is None or batch.parent != group.parent or not codegen.is_name(batch.parent):
            continue
        if batch.kind not in BATCH_KINDS or not is_batch(batch.label) or batch.label in _outcomes(context):
            continue
        if group.kind not in GROUP_KINDS or is_batch(group.label) or is_unit(group, context) or is_time(group):
            continue
        if not all(variable.unique is None or 2 <= variable.unique <= MAX_GROUP_LEVELS for variable in (batch, group)):
            continue
        return batch, group
    return None
