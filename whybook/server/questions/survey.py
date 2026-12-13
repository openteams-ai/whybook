"""The survey rule: a frame that carries a survey design, and code that leaves the design out (design iteration 1.171).

BRFSS, NHANES and NHIS sample people with unequal chances, by strata and
clusters, and give each respondent a weight: the people that the respondent
stands for. The runs of data-to-paper fitted BRFSS 2015 unweighted, and with
the weights and the clusters, the interaction that a paper reported went from
p = 1.9e-7 to p = 0.069. A frame that holds such a design asks "Does [4]
change with the survey weights of df?" about a cell that fits a model, runs a
test or takes means on it without the weights, and ``whybook.weighted``
answers with no model.

The design is found by the parts of the columns' names and by their values,
never by the name of a survey: a weight, such as ``_LLCPWT``, ``WTMEC2YR`` or
``WTFA``, whose values span orders of magnitude, as BRFSS's 1.2 to 30,480,
beside primary sampling units, such as ``_PSU``, ``SDMVPSU`` or ``PPSU``, and
their strata, such as ``_STSTR``, ``SDMVSTRA`` or ``PSTRAT``. A weight also
counts alone (``WEIGHT_ALONE``), as NSFG's ``finalwgt``, unless its name is
only ``wt``, which also stands for wild type. A body weight, ``weight``,
``Weight_kg`` or ``wt``, has a unit in its name or values of one order of
magnitude, and counts as no survey weight. The values come with the stats of
a frame of 400 columns or fewer: a wider frame asks nothing.

Code that leaves the design out: a model of statsmodels, by a formula or on
arrays, a fit of scikit-learn, a test of scipy, or the means of groups, on
that frame or on a name made from it, with none of ``weights``,
``freq_weights``, ``var_weights`` and ``sample_weight``. A notebook that
imports a survey package, such as samplics, asks nothing.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Iterable, Protocol

from .. import codegen
from .batches import compared_in, words
from .marks import as_code, as_data
from .models import Context

# The words of a weight, and the parts that start or end the name of one: WTMEC2YR, _LLCPWT, finalwgt, pspwght.
WEIGHT_WORDS = frozenset({"weight", "weights", "wt", "wgt", "wght", "pweight"})
WEIGHT_STARTS = ("wt",)
WEIGHT_ENDS = ("wt", "wgt", "wght")
# Words that make a weight a body's: Weight_kg, totalwgt_lb, birthwgt_oz.
BODY_WORDS = frozenset(
    {"kg", "kgs", "kilo", "kilos", "kilogram", "kilograms", "lb", "lbs", "pound", "pounds", "oz", "ounce", "ounces", "g", "gram", "grams", "body", "birth"}
)
# Strata, by a word or its end: strata, stratum, _STSTR, SDMVSTRA, PSTRAT, VARSTR.
# They count only beside PSUs, since trimestr and cpbestr of NSFG end as strata do.
STRATA_WORDS = frozenset({"strata", "stratum", "strat"})
STRATA_ENDS = ("str", "stra", "strat")
# Primary sampling units: psu, _PSU, SDMVPSU, PPSU, VARPSU.
PSU_ENDS = ("psu",)
# A word of the weight that a survey gives for analyses, after its adjustments: finalwgt before basewgt.
FINAL_WORD = "final"

# A weight counts alone, without PSUs, when its values span orders of magnitude.
WEIGHT_ALONE = True
# A raw weight, the people that one respondent stands for, reaches 1,000 and
# spans a ratio of 20 between its highest and lowest value, or has zeros for
# respondents outside a subsample. A normalised weight averages 1: it
# reaches 2 to 100, with the same ratio. A body weight in kg or lb, 40 to
# 200, is neither.
RAW_LOWEST_TOP = 1000
NORMALISED_TOPS = (2, 100)
RATIO = 20

# Keyword arguments that pass weights to a fit.
WEIGHT_KEYWORDS = frozenset({"weights", "freq_weights", "var_weights", "sample_weight", "sample_weights"})
# Packages for survey data: a notebook that imports one uses the design.
SURVEY_PACKAGES = frozenset({"samplics", "svy", "survey", "surveyweights", "weightedcalcs"})

# The functions of statsmodels' formula API, and its models on arrays.
FORMULA_CALLS = frozenset(
    {"ols", "wls", "gls", "glm", "logit", "probit", "poisson", "negativebinomial", "mnlogit", "quantreg", "rlm", "from_formula"}
)
ARRAY_MODELS = frozenset({"OLS", "WLS", "GLS", "GLM", "Logit", "Probit", "Poisson", "NegativeBinomial", "MNLogit", "QuantReg", "RLM"})
# Tests of scipy.stats between groups or of an association.
TESTS = frozenset(
    {
        "ttest_ind",
        "ttest_rel",
        "ttest_1samp",
        "mannwhitneyu",
        "ranksums",
        "wilcoxon",
        "kruskal",
        "f_oneway",
        "chi2_contingency",
        "fisher_exact",
        "pearsonr",
        "spearmanr",
        "kendalltau",
        "pointbiserialr",
    }
)
# The rule offers at most this many questions to "Worth asking next".
MAX_QUESTIONS = 2


class _Cell(Protocol):
    id: str
    label: str
    source: str


@dataclass(frozen=True)
class Design:
    """The survey design of a frame: its weight, and its strata and primary sampling units where it has them."""

    frame: str
    weight: str
    strata: str | None = None
    psu: str | None = None


def is_weight_name(name: str) -> bool:
    """Whether a column's name says that it is a weight and not a body's: _LLCPWT, WTMEC2YR, finalwgt, but not Weight_kg."""
    found = words(name)
    if any(word in BODY_WORDS for word in found):
        return False
    # A word that ends as a weight has a part before the ending, as llcpwt and perwt do, and newt does not.
    return any(
        word in WEIGHT_WORDS or (len(word) > 2 and word.startswith(WEIGHT_STARTS)) or (len(word) > 4 and word.endswith(WEIGHT_ENDS))
        for word in found
    )


def is_strata_name(name: str) -> bool:
    """Whether a column's name says that it holds strata: _STSTR, SDMVSTRA, PSTRAT, stratum."""
    return any(word in STRATA_WORDS or word.startswith("strat") or (len(word) > 3 and word.endswith(STRATA_ENDS)) for word in words(name))


def is_psu_name(name: str) -> bool:
    """Whether a column's name says that it holds primary sampling units: _PSU, SDMVPSU, PPSU."""
    return any(word.endswith(PSU_ENDS) for word in words(name))


def weight_values(minimum: object, maximum: object) -> str | None:
    """The kind of survey weight that a column's lowest and highest values fit: "raw", "normalised", or None for neither."""
    if not all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in (minimum, maximum)):
        return None
    low, high = float(minimum), float(maximum)  # type: ignore[arg-type]
    if low < 0 or high <= 0:
        return None
    if high >= RAW_LOWEST_TOP and (low == 0 or high / low >= RATIO):
        return "raw"
    if low > 0 and NORMALISED_TOPS[0] <= high <= NORMALISED_TOPS[1] and high / low >= RATIO:
        return "normalised"
    return None


def design_of(frame: str, context: Context, alone: bool = WEIGHT_ALONE) -> Design | None:
    """The survey design that a frame carries, None without one.

    A column named as a weight, of numbers whose lowest and highest values
    fit a survey weight, beside PSUs and their strata, or alone when
    ``alone`` holds and its name is more than ``wt``. Of several, a final
    weight first, then a raw one, then a normalised one, in the order of the
    columns: finalwgt before basewgt of NSFG, and WTMEC2YR before BMXWT, a
    body weight in kg of NHANES, whose values fit no survey weight.
    """
    columns = context.frames.get(frame, {})
    codes = ("num", "int", "cat", "id")
    psu = next((column for column, tag in columns.items() if tag in codes and is_psu_name(column)), None)
    strata = next((column for column, tag in columns.items() if tag in codes and is_strata_name(column)), None) if psu else None
    ranked = []
    for order, column in enumerate(columns):
        if columns[column] not in ("num", "int") or not is_weight_name(column) or column in (strata, psu):
            continue
        stats = context.stats.get(frame, {}).get(column)
        kind = weight_values(stats.minimum, stats.maximum) if stats is not None else None
        if kind is not None:
            ranked.append((FINAL_WORD not in str(column).lower(), kind != "raw", order, column))
    if not ranked:
        return None
    weight = min(ranked)[3]
    # Alone, the word wt of WT_Ctl-No-IR_1 more often names a wild type, beside counts that span orders of magnitude.
    if psu is None and not (alone and "wt" not in words(weight)):
        return None
    return Design(frame, weight, strata, psu)


@dataclass(frozen=True)
class Unweighted:
    """A cell that fits a model, runs a test or takes means on a frame of a survey, without its weights."""

    cell: str
    label: str
    frame: str
    # "model", "fit", "test" or "means".
    kind: str
    # The fitted model's name, for a model of statsmodels.
    model: str | None = None
    # The column that the means or the fit explain, and the column of their groups.
    outcome: str | None = None
    by: str | None = None
    call: str = ""
    # Where the call is: the place of its cell in the notebook, and its line and column in the cell.
    place: tuple[int, int, int] = (0, 0, 0)


def _function(call: ast.Call) -> str | None:
    func = call.func
    return func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None


def _names(node: ast.AST) -> set[str]:
    return {child.id for child in ast.walk(node) if isinstance(child, ast.Name)}


def _weighted(call: ast.Call) -> bool:
    """Whether a call passes weights: a keyword of WEIGHT_KEYWORDS, or the third argument of WLS."""
    if any(keyword.arg in WEIGHT_KEYWORDS for keyword in call.keywords):
        return True
    return _function(call) == "WLS" and len(call.args) >= 3


def _column_of(node: ast.AST) -> str | None:
    """The column that an expression names first: "y" of ``df["y"]``, ``df.loc[:, "y"]`` and ``df[["y", "x"]]``."""
    for child in ast.walk(node):
        if isinstance(child, ast.Subscript):
            key = child.slice
            if isinstance(key, ast.Tuple) and key.elts:
                key = key.elts[-1]
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                return key.value
            if isinstance(key, ast.List) and key.elts and isinstance(key.elts[0], ast.Constant) and isinstance(key.elts[0].value, str):
                return key.elts[0].value
    return None


def _key_of(node: ast.AST) -> str | None:
    """The column that a key of groups names: "x" of ``"x"``, ``["x", "z"]`` and ``df["x"]``."""
    if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
        node = node.elts[0]
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return _column_of(node)


def _means(call: ast.Call) -> bool:
    """Whether a call takes means: ``.mean()``, or ``.agg``/``.aggregate`` with "mean" among its arguments."""
    name = _function(call)
    if name == "mean":
        return True
    if name in ("agg", "aggregate"):
        return any(isinstance(node, ast.Constant) and node.value == "mean" for argument in call.args for node in ast.walk(argument))
    return False


def _grouped(call: ast.Call) -> ast.Call | None:
    """The groupby call that a chain of calls starts from: ``df.groupby("x")["y"].mean()``."""
    node: ast.AST = call.func
    while True:
        if isinstance(node, ast.Call):
            if _function(node) == "groupby":
                return node
            node = node.func
        elif isinstance(node, (ast.Attribute, ast.Subscript)):
            node = node.value
        else:
            return None


def uses_survey_package(cells: Iterable[_Cell]) -> bool:
    """Whether a cell imports a package for survey data, such as samplics."""
    for cell in cells:
        try:
            tree = ast.parse(cell.source)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import) and any(alias.name.split(".")[0] in SURVEY_PACKAGES for alias in node.names):
                return True
            if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in SURVEY_PACKAGES:
                return True
    return False


def unweighted(cells: Iterable[_Cell], designs: dict[str, Design]) -> list[Unweighted]:
    """The cells that fit, test or take means on a frame of ``designs``, or on a name made from one, without weights, oldest first.

    A name is made from a frame when a cell assigns it an expression that
    reads the frame, as ``y = df_cleaned["Diabetes_binary"]`` and
    ``X = sm.add_constant(X)`` are.
    """
    made: dict[str, str] = {}
    found: list[Unweighted] = []

    def frame_of(node: ast.AST) -> str | None:
        for name in sorted(_names(node)):
            if name in designs:
                return name
            if name in made:
                return made[name]
        return None

    for index, cell in enumerate(cells):
        try:
            tree = ast.parse(cell.source)
        except SyntaxError:
            continue
        # The models of statsmodels that the cell builds, by the name they are assigned to.
        built: dict[str, ast.Call] = {}
        for statement in tree.body:
            if isinstance(statement, ast.Assign):
                frame = frame_of(statement.value)
                for target in statement.targets:
                    name = target.id if isinstance(target, ast.Name) else None
                    if name is None and isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
                        name = target.value.id
                    if name and frame and name not in designs:
                        made[name] = frame
                    if isinstance(target, ast.Name) and isinstance(statement.value, ast.Call):
                        built[target.id] = statement.value
        fitted: dict[int, str] = {}
        for statement in ast.walk(tree):
            if isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name):
                value = statement.value
                if isinstance(value, ast.Call) and _function(value) == "fit" and isinstance(value.func, ast.Attribute):
                    model = value.func.value
                    if isinstance(model, ast.Name) and model.id in built:
                        model = built[model.id]
                    fitted[id(model)] = statement.targets[0].id
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _function(node)
            text = ast.get_source_segment(cell.source, node) or ""
            place = (index, node.lineno, node.col_offset)
            if name in FORMULA_CALLS and not _weighted(node):
                data = next((keyword.value for keyword in node.keywords if keyword.arg == "data"), node.args[1] if len(node.args) > 1 else None)
                frame = frame_of(data) if data is not None else None
                if frame:
                    found.append(Unweighted(cell.id, cell.label, frame, "model", fitted.get(id(node)), call=text, place=place))
            elif name in ARRAY_MODELS and isinstance(node.func, ast.Attribute) and not _weighted(node) and node.args:
                frame = frame_of(ast.Tuple(elts=list(node.args[:2]), ctx=ast.Load()))
                if frame:
                    found.append(Unweighted(cell.id, cell.label, frame, "model", fitted.get(id(node)), call=text, place=place))
            elif name == "fit" and len(node.args) >= 2 and not _weighted(node):
                frame = frame_of(ast.Tuple(elts=list(node.args[:2]), ctx=ast.Load()))
                if frame:
                    found.append(Unweighted(cell.id, cell.label, frame, "fit", outcome=_column_of(node.args[1]), call=text, place=place))
            elif name in TESTS and node.args and not _weighted(node):
                frame = frame_of(ast.Tuple(elts=list(node.args), ctx=ast.Load()))
                if frame:
                    outcome = _column_of(node.args[0])
                    # The groups that the test compares, as df[df["group"] == "a"] picks them.
                    by = next(iter(sorted(compared_in(text) - {outcome})), None)
                    found.append(Unweighted(cell.id, cell.label, frame, "test", outcome=outcome, by=by, call=text, place=place))
            elif _means(node):
                grouped = _grouped(node)
                if grouped is None or not isinstance(grouped.func, ast.Attribute):
                    continue
                frame = frame_of(grouped.func.value)
                if frame:
                    by = _key_of(grouped.args[0]) if grouped.args else None
                    found.append(Unweighted(cell.id, cell.label, frame, "means", outcome=_column_of(node.func), by=by, call=text, place=place))
    return found


@dataclass(frozen=True)
class Question:
    """A question of the rule, with its reason, the code that answers it, and the cell that leaves the design out, by its id and label."""

    text: str
    reason: str
    code: str
    cell: str
    label: str


def _held(design: Design) -> str:
    """The parts of a design, as the reason names them: "the survey weight _LLCPWT, the strata _STSTR and the PSUs _PSU"."""
    parts = [f"the survey weight {design.weight}"]
    if design.strata:
        parts.append(f"the strata {design.strata}")
    if design.psu:
        parts.append(f"the PSUs {design.psu}")
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def _what(found: Unweighted) -> str:
    if found.kind == "model":
        return f"fits {found.model}" if found.model else "fits a model"
    if found.kind == "fit":
        return "fits a model"
    if found.kind == "test":
        return "runs a test"
    return "takes means"


def code(design: Design, found: Unweighted) -> str | None:
    """The cell that answers the question, None when the cell names nothing that ``whybook.weighted`` can read."""
    arguments = [design.frame, codegen.literal(design.weight)]
    if design.strata:
        arguments.append(f"strata={codegen.literal(design.strata)}")
    if design.psu:
        arguments.append(f"psu={codegen.literal(design.psu)}")
    if found.kind == "model":
        if not found.model:
            return None
        arguments.append(f"model={found.model}")
    elif found.outcome:
        arguments.append(f"outcome={codegen.literal(found.outcome)}")
        if found.by and found.by != found.outcome:
            arguments.append(f"by={codegen.literal(found.by)}")
    else:
        return None
    return "\n".join([codegen.comment(text(design, found)), "import whybook", "", f"whybook.weighted({', '.join(arguments)})"])


def text(design: Design, found: Unweighted) -> str:
    if found.kind == "model" and found.model:
        return f"Does {as_code(found.model)} change with the survey weights of {as_data(design.frame)}?"
    return f"Does {found.label} change with the survey weights of {as_data(design.frame)}?"


def questions(cells: Iterable[_Cell], context: Context, alone: bool = WEIGHT_ALONE) -> list[Question]:
    """The questions of the rule, at most MAX_QUESTIONS: the newest models first, then fits and tests, then means."""
    cells = list(cells)
    designs = {frame: design for frame in context.frames if (design := design_of(frame, context, alone)) is not None}
    if not designs or uses_survey_package(cells):
        return []
    order = {"model": 0, "fit": 1, "test": 1, "means": 2}
    # Models first, then fits and tests, then means; of each, the newest cell first, and in a cell the first call first.
    found = sorted(unweighted(cells, designs), key=lambda item: (order[item.kind], -item.place[0], item.place[1], item.place[2]))
    asked: list[Question] = []
    seen: set[tuple[str, str | None]] = set()
    for item in found:
        design = designs[item.frame]
        answer = code(design, item)
        # A cell that has not run, "[ ]", or runs now, "[*]", has made no model to refit yet.
        if answer is None or (item.cell, item.model) in seen or item.label == "[ ]" or "*" in item.label:
            continue
        seen.add((item.cell, item.model))
        reason = f"{design.frame} holds {_held(design)}, and {item.label} {_what(item)} without {'it' if design.psu is None else 'them'}"
        asked.append(Question(text(design, item), reason, answer, item.cell, item.label))
        if len(asked) == MAX_QUESTIONS:
            break
    return asked
