"""The rule of repeated units: rows that repeat the same person, animal or sample, read by a test or a model as independent rows (design iteration 1.172).

Sharon et al. (2019) tested mice where each of 8 donors gave 16 to 37 of
them, Rackaityte et al. (2020) compared samples where each fetus gave up to
three, and a run of data-to-paper joined a table of intervals to one of
infections, so that each worker's outcome repeats on 1 to 6 rows. Each
analysis counted rows where the unit was larger. The kernel's listing gives,
for the columns of a frame whose values repeat over its rows, how many rows
each value holds, the other columns that stay the same within each value,
and those that with it name each row once (``repeats``). "Do the rows of mice
repeat the same Donor?" asks about such rows when a cell tests or models
them, and ``whybook.unit_repeats`` answers with no model.

A repeated column is the unit of an analysis in one of three ways:

- the outcome stays the same within each value, as a worker's symptoms do
  after the join (``copies``);
- a column that the analysis compares stays the same within each value, and
  the column has more values than the groups: each donor has one diagnosis
  (``nested``);
- its name says that it names a unit, as fetus, MouseID, subject and
  id.exposure do, and household_size does not, or the view knows it as the
  unit (``named``).

A column whose values mostly hold one row each, a median of fewer than two
rows, is no unit in any of these ways. A test of scipy that does not pair
its rows, and a model of statsmodels by a formula or on arrays, read the
rows as independent. A notebook that handles
the unit asks nothing about the frame: a mixed model or GEE with the unit as
its groups, errors clustered on it, a test with the unit as its subject, the
unit as a term of a model or in ``(1|unit)``, the means of each unit from a
groupby, or one row per unit by ``drop_duplicates``. A paired test asks
nothing either, and neither does a test of rows picked by a column that with
the unit names each row once, as the qPCR tests of one gene do: they read
one row per unit.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from typing import Iterable, Protocol

from .. import codegen
from . import batches, survey
from .marks import as_data
from .models import Context, Repeat

# The words of a column's name that say that it names a unit, beside the
# word id: the kernel's listing (kernel_code/inspect_variables.py,
# unit_words) holds the same. A plural, such as patients or children, more
# often counts units than names one.
UNIT_WORDS = frozenset(
    {
        "subject",
        "subj",
        "patient",
        "participant",
        "person",
        "individual",
        "respondent",
        "donor",
        "mouse",
        "animal",
        "rat",
        "fetus",
        "foetus",
        "embryo",
        "infant",
        "child",
        "baby",
        "worker",
        "employee",
        "student",
        "pupil",
        "user",
        "customer",
        "client",
        "household",
        "family",
        "litter",
        "dam",
        "cage",
        "sample",
        "specimen",
    }
)

# Tests of scipy that read their rows as independent, and those that pair them.
TESTS = frozenset(
    {
        "ttest_ind",
        "ttest_1samp",
        "mannwhitneyu",
        "ranksums",
        "kruskal",
        "f_oneway",
        "ks_2samp",
        "brunnermunzel",
        "median_test",
        "chi2_contingency",
        "fisher_exact",
        "pearsonr",
        "spearmanr",
        "kendalltau",
        "pointbiserialr",
    }
)
PAIRED = frozenset({"ttest_rel", "wilcoxon", "friedmanchisquare", "mcnemar"})
# The test of whybook.unit_repeats that compares the groups as each test of scipy does.
COMPARISONS = {"ttest_ind": "t", "mannwhitneyu": "mannwhitneyu", "ranksums": "mannwhitneyu", "kruskal": "kruskal", "f_oneway": "anova"}
# Models and tests whose arguments name the unit when they handle it.
GROUPED_CALLS = frozenset(
    {
        "mixedlm",
        "MixedLM",
        "gee",
        "GEE",
        "ordinal_gee",
        "nominal_gee",
        "OrdinalGEE",
        "NominalGEE",
        "BinomialBayesMixedGLM",
        "PoissonBayesMixedGLM",
        "AnovaRM",
        "rm_anova",
        "mixed_anova",
        "lmer",
        "glmer",
        "Lmer",
    }
)
# Keyword arguments that name the unit of any call: the groups of a model, the subject of a test, the clusters of the errors.
GROUP_KEYWORDS = frozenset({"groups", "group", "subject", "subjects", "cluster", "clusters", "entity"})
# Calls after a groupby that give one row per unit.
AGGREGATES = frozenset({"mean", "median", "agg", "aggregate", "first", "last"})
# Calls whose result has other rows than its frame: a frame made by one starts a chain of its own.
RESHAPING = frozenset({"groupby", "pivot", "pivot_table", "crosstab", "merge", "join", "concat", "melt", "stack", "unstack", "agg", "aggregate", "describe", "value_counts"})
# A column of times, by its name: the weeks of a patient in a long table.
TIMES = re.compile(
    r"^(?:(?:study|trial|visit|follow_?up)_)?"
    r"(?:week|day|month|year|hour|minute|visit|wave|timepoint|time_point|period|quarter|session|time|t|round|cycle|date)"
    r"(?:_(?:num|number|no|nr|index|idx))?$"
)
# The rule offers at most this many questions to "Worth asking next", one per frame.
MAX_QUESTIONS = 2
# Of the ways that a column is a unit, the stronger first. "repeats", a
# column that only repeats, is not one of the rule's ways: the evaluation
# measured what it costs in questions about columns of groups.
RANKS = {"copies": 3, "nested": 2, "named": 1, "repeats": 0}
WAYS = ("copies", "nested", "named")


class _Cell(Protocol):
    id: str
    label: str
    source: str
    formulas: tuple[str, ...]


# Words that name a unit beside the words of UNIT_WORDS: Sample Name, patient_code.
LABEL_WORDS = frozenset({"key", "code", "name", "label"})


def is_unit_name(name: str) -> bool:
    """Whether a column's name says that it names a unit: MouseID, fetus, id.exposure, subject, Sample Name; not Gender or household_size.

    A name with the word id names a unit, and so does a name whose words
    all name units or labels, with one that names a unit; a name with
    another word, such as size, names a measure of the unit.
    """
    found = [word for word in batches.words(name) if not word.isdigit()]
    if "id" in found or "ids" in found:
        return True
    return bool(found) and all(word in UNIT_WORDS or word in LABEL_WORDS for word in found) and any(word in UNIT_WORDS for word in found)


def noun(column: str) -> str:
    """The thing that a column names: "patient" for patient_id, "Mouse" for MouseID, "ID" for ID."""
    text = str(column)
    for suffix in ("_id", "_key", "id"):
        if text.lower().endswith(suffix) and len(text) > len(suffix):
            return text[: -len(suffix)].rstrip("_")
    return text


def plural(word: str) -> str:
    """The plural of a noun that a column names: Donors, IDs, fetuses, Mice."""
    if word.lower().endswith("mouse"):
        return word[:-5] + ("Mice" if word[-5] == "M" else "mice")
    if word.lower().endswith(("s", "x", "z", "ch", "sh")):
        return word + "es"
    return word + "s"


@dataclass(frozen=True)
class _Made:
    """What a name holds: the listed frames that its rows come from, nearest first, the columns compared on the way, and the column it picks."""

    frames: tuple[str, ...]
    compared: frozenset[str] = frozenset()
    column: str | None = None


@dataclass(frozen=True)
class Analysis:
    """A test or a model that reads the rows of a frame as independent."""

    cell: str
    label: str
    place: int
    kind: str
    call: str
    frames: tuple[str, ...]
    outcome: str | None
    compared: frozenset[str]
    terms: tuple[str, ...] = ()
    model: str | None = None
    paired: bool = False
    # The frames of a test of one column of two frames or more, as meconium["x"] and controls["x"].
    subsets: tuple[str, ...] = ()
    # The test of whybook.unit_repeats that compares the groups as this one does.
    test: str | None = None


def _picked(node: ast.AST) -> str | None:
    """The column that an expression picks last: "x" of ``df["x"]``, ``df.loc[mask, "x"]`` and ``df["x"].values``; None for a mask of rows."""
    while True:
        if isinstance(node, ast.Subscript):
            key = node.slice
            if isinstance(key, ast.Tuple) and key.elts:
                key = key.elts[-1]
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                return key.value
            node = node.value
        elif isinstance(node, ast.Attribute) and node.attr in ("values", "array", "to_numpy", "astype", "dropna", "copy"):
            node = node.value
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            node = node.func
        else:
            return None


def _names(node: ast.AST) -> list[str]:
    """The names that an expression reads, in order, each once."""
    found = [child.id for child in ast.walk(node) if isinstance(child, ast.Name)]
    return list(dict.fromkeys(found))


def _reshapes(node: ast.AST) -> bool:
    """Whether an expression makes rows of its own: a groupby, a pivot, a merge, a concat."""
    return any(isinstance(child, ast.Call) and batches._function(child) in RESHAPING for child in ast.walk(node))


def _statements(tree: ast.AST) -> list[ast.Assign]:
    """The assignments of a cell in the order of its lines, in loops and branches too."""
    found = [node for node in ast.walk(tree) if isinstance(node, ast.Assign)]
    return sorted(found, key=lambda node: (node.lineno, node.col_offset))


def _formula_text(node: ast.AST | None, strings: dict[str, str]) -> str | None:
    """The text of a formula: a string, a name assigned one, or an f-string whose placeholders stay as names."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return strings.get(node.id)
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant):
                parts.append(str(value.value))
            else:
                parts.append("_placeholder_")
        return "".join(parts)
    return None


def _formula_columns(formula: str) -> tuple[str | None, tuple[str, ...]]:
    """The outcome of a formula and the columns of its terms: ("MB_buried", ("ASD_diagnosis", "Gender"))."""
    sides = codegen.formula_terms(formula)
    if sides is None:
        return None, ()
    left, terms = sides
    outcome = codegen.factor_column(left)
    columns = []
    for term in terms:
        for factor in codegen.term_factors(term) or []:
            column = codegen.factor_column(factor)
            if column:
                columns.append(column)
    return (outcome if outcome != "_placeholder_" else None), tuple(dict.fromkeys(column for column in columns if column != "_placeholder_"))


def analyses(cells: Iterable[_Cell], context: Context) -> list[Analysis]:
    """The tests and models of the cells, with the listed frames that their rows come from, oldest first."""
    made: dict[str, _Made] = {name: _Made((name,)) for name in context.frames}
    strings: dict[str, str] = {}
    found: list[Analysis] = []

    def made_of(node: ast.AST) -> _Made | None:
        for name in _names(node):
            if name in made and made[name].frames:
                return made[name]
        return None

    for place, cell in enumerate(cells):
        try:
            tree = ast.parse(cell.source)
        except SyntaxError:
            continue
        for statement in _statements(tree):
            if len(statement.targets) != 1:
                continue
            target, value = statement.targets[0], statement.value
            if isinstance(value, ast.Constant) and isinstance(value.value, str) and isinstance(target, ast.Name):
                strings[target.id] = value.value
                continue
            if not isinstance(target, ast.Name) or target.id not in made and not made_of(value):
                continue
            sources = [made[name] for name in _names(value) if name in made and made[name].frames and name != target.id]
            listed = target.id in context.frames
            if not sources or len(sources) > 1 or _reshapes(value):
                made[target.id] = _Made((target.id,) if listed else ())
                continue
            source = sources[0]
            compared = frozenset(batches.compared_in(ast.get_source_segment(cell.source, value) or "")) | source.compared
            frames = ((target.id,) if listed else ()) + source.frames
            made[target.id] = _Made(frames, compared, _picked(value) or source.column)
        fitted: dict[int, str] = {}
        built: dict[str, ast.Call] = {}
        for statement in _statements(tree):
            if len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name) and isinstance(statement.value, ast.Call):
                built[statement.targets[0].id] = statement.value
        for statement in _statements(tree):
            value = statement.value
            if len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name) and isinstance(value, ast.Call):
                if batches._function(value) == "fit" and isinstance(value.func, ast.Attribute):
                    model = value.func.value
                    if isinstance(model, ast.Name) and model.id in built:
                        model = built[model.id]
                    fitted[id(model)] = statement.targets[0].id
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = batches._function(node)
            text = ast.get_source_segment(cell.source, node) or ""
            if name in TESTS or name in PAIRED:
                held = [(argument, made_of(argument)) for argument in node.args]
                held = [(argument, source) for argument, source in held if source is not None]
                if not held:
                    continue
                columns = [_picked(argument) or source.column for argument, source in held]
                compared = frozenset(batches.compared_in(text)).union(*(source.compared for _, source in held))
                subsets = tuple(
                    argument.value.id
                    for argument, _ in held
                    if isinstance(argument, ast.Subscript) and isinstance(argument.value, ast.Name) and argument.value.id in context.frames
                )
                one_column = len(held) >= 2 and len(subsets) == len(held) and len(set(columns)) == 1 and len(set(subsets)) == len(subsets)
                paired = name in PAIRED or any(keyword.arg == "paired" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True for keyword in node.keywords)
                test = COMPARISONS.get(name or "")
                if name == "ttest_ind" and any(keyword.arg == "equal_var" and isinstance(keyword.value, ast.Constant) and keyword.value.value is False for keyword in node.keywords):
                    test = "welch"
                found.append(
                    Analysis(
                        cell.id,
                        cell.label,
                        place,
                        "test",
                        name or "",
                        held[0][1].frames,
                        next((column for column in columns if column), None),
                        compared,
                        paired=paired,
                        subsets=subsets if one_column else (),
                        test=test,
                    )
                )
            elif name in survey.FORMULA_CALLS:
                formula = _formula_text(next((keyword.value for keyword in node.keywords if keyword.arg == "formula"), node.args[0] if node.args else None), strings)
                data = next((keyword.value for keyword in node.keywords if keyword.arg == "data"), node.args[1] if len(node.args) > 1 else None)
                source = made_of(data) if data is not None else None
                if formula is None or source is None:
                    continue
                outcome, terms = _formula_columns(formula)
                found.append(Analysis(cell.id, cell.label, place, "model", name or "", source.frames, outcome, source.compared, terms, fitted.get(id(node))))
            elif name in survey.ARRAY_MODELS and isinstance(node.func, ast.Attribute) and len(node.args) >= 2:
                source = made_of(node.args[0]) or made_of(node.args[1])
                if source is None:
                    continue
                outcome = _picked(node.args[0]) or (made[node.args[0].id].column if isinstance(node.args[0], ast.Name) and node.args[0].id in made else None)
                found.append(Analysis(cell.id, cell.label, place, "model", name or "", source.frames, outcome, source.compared, (), fitted.get(id(node))))
    return found


def _grouped_by(call: ast.Call, unit: str) -> bool:
    """Whether a call takes one value per unit from a groupby of the unit: ``df.groupby(["arm", "subject"])["y"].mean()``."""
    node: ast.AST = call.func
    while True:
        if isinstance(node, ast.Call):
            if batches._function(node) == "groupby":
                keys = [*node.args[:1], *(keyword.value for keyword in node.keywords if keyword.arg == "by")]
                return any(unit in batches._columns(key) for key in keys)
            node = node.func
        elif isinstance(node, (ast.Attribute, ast.Subscript)):
            node = node.value
        else:
            return False


def _formula_handles(formula: str, unit: str) -> bool:
    """Whether a formula holds the unit: as a term, or as the groups of ``(1|unit)``."""
    if re.search(rf"\|\s*{re.escape(unit)}\s*\)", formula):
        return True
    return unit in _formula_columns(formula)[1]


def handles(cells: Iterable[_Cell], unit: str) -> bool:
    """Whether a cell handles the unit: as the groups of a model, the subject of a test, a term, or the means of each unit."""
    for cell in cells:
        if any(_formula_handles(formula, unit) for formula in cell.formulas):
            return True
        try:
            tree = ast.parse(cell.source)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and "~" in node.value:
                if _formula_handles(node.value, unit):
                    return True
            if not isinstance(node, ast.Call):
                continue
            name = batches._function(node)
            if name in GROUPED_CALLS and any(unit in batches._columns(argument) for argument in [*node.args, *(keyword.value for keyword in node.keywords)]):
                return True
            for keyword in node.keywords:
                if keyword.arg in GROUP_KEYWORDS and unit in batches._columns(keyword.value):
                    return True
                if keyword.arg == "cov_kwds" and isinstance(keyword.value, ast.Dict):
                    for key, value in zip(keyword.value.keys, keyword.value.values):
                        if isinstance(key, ast.Constant) and key.value in GROUP_KEYWORDS and unit in batches._columns(value):
                            return True
            if name in AGGREGATES and _grouped_by(node, unit):
                return True
            if name == "drop_duplicates":
                keys = [*node.args[:1], *(keyword.value for keyword in node.keywords if keyword.arg == "subset")]
                if any(unit in batches._columns(key) for key in keys):
                    return True
    return False


@dataclass(frozen=True)
class Found:
    """A unit of the rows that an analysis reads, the way it counts as one, and the frame that holds both."""

    analysis: Analysis
    frame: str
    repeat: Repeat
    way: str
    # The column of the groups that stays the same within each unit, for the way "nested".
    group: str | None = None


def _outcome(analysis: Analysis, frame: str, context: Context) -> str | None:
    """The outcome of an analysis, or the one that the view knows when the frame holds it."""
    columns = context.frames.get(frame, {})
    if analysis.outcome is not None:
        return analysis.outcome if analysis.outcome in columns else None
    return context.outcome_in(frame)


def units_of(analysis: Analysis, context: Context, ways: Iterable[str] = WAYS) -> list[Found]:
    """The units of the rows that an analysis reads, in the frame of its chain furthest from it that holds the outcome."""
    for frame in reversed(analysis.frames):
        repeats = context.repeats.get(frame)
        outcome = _outcome(analysis, frame, context)
        if not repeats or outcome is None:
            continue
        columns = context.frames.get(frame, {})
        groups = [column for column in dict.fromkeys([*sorted(analysis.compared), *analysis.terms]) if column in columns and column != outcome]
        found = []
        for column, repeat in repeats.items():
            # A column whose values mostly hold one row each repeats too little to make the rows a unit's: the stage of a tumour as text.
            if column == outcome or column in analysis.compared or column in analysis.terms or repeat.median < 2:
                continue
            # A test of the rows of one level of a column that with the unit names each row once reads one row per unit.
            if analysis.kind == "test" and analysis.compared & repeat.over:
                continue
            nested = next((group for group in groups if group in repeat.fixed and repeat.units > (context.levels(frame, group) or repeat.units)), None)
            if "copies" in ways and outcome in repeat.fixed:
                found.append(Found(analysis, frame, repeat, "copies", nested))
            elif "nested" in ways and nested is not None:
                found.append(Found(analysis, frame, repeat, "nested", nested))
            elif "named" in ways and (is_unit_name(column) or column in context.units):
                found.append(Found(analysis, frame, repeat, "named"))
            elif "repeats" in ways:
                found.append(Found(analysis, frame, repeat, "repeats"))
        if found:
            return found
    return []


@dataclass(frozen=True)
class Question:
    """A question of the rule, with its reason, the code that answers it, the frame and the unit, and the cell to put the answer after."""

    text: str
    reason: str
    code: str
    frame: str
    unit: str
    cell: str
    label: str


def _listed(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def text(frame: str, unit: str) -> str:
    return f"Do the rows of {as_data(frame)} repeat the same {as_data(unit)}?"


def _code(found: Found, outcome: str) -> str:
    """The cell that answers the question: ``whybook.unit_repeats`` on the rows, the groups or the model of the analysis."""
    analysis = found.analysis
    unit = codegen.literal(found.repeat.column)
    if analysis.kind == "model" and analysis.model:
        call = f"whybook.unit_repeats({found.frame}, {unit}, model={analysis.model})"
    elif analysis.subsets:
        groups = ", ".join(f"{codegen.literal(subset)}: {subset}" for subset in analysis.subsets)
        test = f", test={codegen.literal(analysis.test)}" if analysis.test else ""
        call = f"whybook.unit_repeats({{{groups}}}, {unit}, {codegen.literal(outcome)}{test})"
    else:
        by = found.group or next((column for column in sorted(analysis.compared) if column != found.repeat.column), None)
        arguments = [found.frame, unit, codegen.literal(outcome)]
        if by is not None and analysis.kind == "test":
            arguments.append(f"by={codegen.literal(by)}")
            if analysis.test:
                arguments.append(f"test={codegen.literal(analysis.test)}")
        elif by is not None and found.group is not None:
            arguments.append(f"by={codegen.literal(by)}")
        call = f"whybook.unit_repeats({', '.join(arguments)})"
    return "\n".join([codegen.comment(text(found.frame, found.repeat.column)), "import whybook", "", call])


def _reason(found: Found, outcome: str, cells: list[Analysis], rows_of: int | None) -> str:
    """Why the rule asks: "the 206 rows of mice hold 8 Donors, each with one ASD_diagnosis, and [2] and [4] compare ASD_diagnosis row by row"."""
    repeat = found.repeat
    many = plural(noun(repeat.column))
    rows = f"{repeat.lowest:,} to {repeat.highest:,} rows each" if repeat.lowest != repeat.highest else f"{repeat.lowest:,} rows each"
    detail = f"each with one {outcome}" if found.way == "copies" else f"each with one {found.group}" if found.way == "nested" else rows
    time = next((column for column in sorted(repeat.over) if TIMES.match(column.lower())), None)
    if time is not None:
        detail += f", one per {time}"
    labels = _listed(list(dict.fromkeys(analysis.label for analysis in cells)))
    plural_cells = len({analysis.label for analysis in cells}) > 1
    groups = sorted({found.group} if found.group else {column for analysis in cells for column in analysis.compared if column != repeat.column})
    if all(analysis.kind == "model" for analysis in cells):
        does = f"{'fit models' if plural_cells else 'fits a model'} row by row"
    elif groups and len(groups) <= 2:
        does = f"{'compare' if plural_cells else 'compares'} {_listed(groups)} row by row"
    else:
        does = f"{'test' if plural_cells else 'tests'} {outcome} row by row"
    held = f"the {rows_of:,} rows of {found.frame}" if rows_of else f"the rows of {found.frame}"
    return f"{repeat.units:,} {many} hold {held}, {detail}, and {labels} {does}"


def questions(cells: Iterable[_Cell], context: Context, ways: Iterable[str] = WAYS) -> list[Question]:
    """The questions of the rule, at most MAX_QUESTIONS, one per frame: the strongest way first, then the newest cell."""
    cells = list(cells)
    ways = tuple(ways)
    by_unit: dict[tuple[str, str], list[Found]] = {}
    for analysis in analyses(cells, context):
        if analysis.paired:
            continue
        for found in units_of(analysis, context, ways):
            by_unit.setdefault((found.frame, found.repeat.column), []).append(found)
    handled_frames = {frame for frame, unit in by_unit if handles(cells, unit)}
    for frame in list(context.repeats):
        if any(handles(cells, unit) for unit in context.repeats[frame]):
            handled_frames.add(frame)
    ranked = []
    for (frame, unit), founds in by_unit.items():
        if frame in handled_frames:
            continue
        best = max(founds, key=lambda found: (RANKS[found.way], found.analysis.place))
        ranked.append((RANKS[best.way], max(found.analysis.place for found in founds), frame, unit, best, founds))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    asked: list[Question] = []
    frames: set[str] = set()
    for _, _, frame, unit, best, founds in ranked:
        if frame in frames:
            continue
        # The newest analysis with an outcome gives the answer; a cell that has not run, "[ ]", or runs now, "[*]", has made no model yet.
        usable = [found for found in founds if found.analysis.label != "[ ]" and "*" not in found.analysis.label]
        if not usable:
            continue
        answering = max(usable, key=lambda found: (found.analysis.place, RANKS[found.way]))
        if RANKS[answering.way] < RANKS[best.way]:
            answering = Found(answering.analysis, answering.frame, answering.repeat, best.way, best.group)
        outcome = _outcome(answering.analysis, frame, context)
        if outcome is None:
            continue
        frames.add(frame)
        analyses_here = sorted({found.analysis for found in founds}, key=lambda analysis: analysis.place)
        asked.append(
            Question(
                text(frame, unit),
                _reason(answering, outcome, analyses_here, context.frame_rows.get(frame)),
                _code(answering, outcome),
                frame,
                unit,
                answering.analysis.cell,
                answering.analysis.label,
            )
        )
        if len(asked) == MAX_QUESTIONS:
            break
    return asked
