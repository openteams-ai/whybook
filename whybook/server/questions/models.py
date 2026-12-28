"""The data exchanged between the frontend and the question engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Collection, Sequence

from .. import codegen, languages, privacy

KINDS = (
    "numeric",
    "binary",
    "categorical",
    "datetime",
    "text",
    "id",
    "dataframe",
    "array",
    "constant",
    "model",
    "other",
    # Dragged from the file browser or the Databases panel: not in the kernel yet.
    "file",
    "table",
)

# The question types of the Exploration panel.
TYPES = ("association", "causal", "quality", "model", "descriptive")

PLACEMENT_KINDS = ("edit", "new", "branch", "preview", "metadata")


class InvalidRequest(ValueError):
    """The request body does not describe a valid selection."""


def _optional_int(data: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        value = data.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int):
            raise InvalidRequest(f"{key} must be an integer")
        return value
    return None


def _scalar(value: Any) -> str | int | float | None:
    """A text or a number of the listing as it is; None for anything else."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    return value


def _library(data: dict[str, Any]) -> str | None:
    """polars for a polars frame or one of its columns; None for pandas and the rest."""
    if data.get("library") == "polars" or str(data.get("type") or "").startswith("polars."):
        return "polars"
    return None


@dataclass(frozen=True)
class Variable:
    """A variable in the kernel, or a column of a data frame.

    ``name`` is the expression that evaluates to it in the kernel, for example
    ``df['age']``. ``label`` is what the user sees, for example ``age``.
    """

    name: str
    label: str
    kind: str
    parent: str | None = None
    tag: str | None = None
    dtype: str | None = None
    rows: int | None = None
    missing: int | None = None
    unique: int | None = None
    n_columns: int | None = None
    value: str | None = None
    levels: tuple[str, ...] = ()
    # A file or a table's database: its path in the server's contents, and the
    # same file from the notebook's folder, where the kernel runs.
    path: str | None = None
    kernel_path: str | None = None
    table: str | None = None
    # A table of a database of c.Whybook.databases: the database's name, and the table's schema.
    connection: str | None = None
    schema: str | None = None
    # The library of the frame, or of the frame a column belongs to, when its
    # code is not pandas code: "polars". A frame names its type, a column its
    # library.
    library: str | None = None
    # The lowest and the highest value of a column of numbers or dates, as the
    # kernel's listing gives them: a date as "2025-02-10 00:00:00".
    minimum: str | int | float | None = None
    maximum: str | int | float | None = None
    # The label of the cell whose loop alone assigns the variable, such as
    # "[5b]" for the i of a bootstrap: it holds what the loop's last pass left.
    loop: str | None = None

    @property
    def missing_fraction(self) -> float:
        if not self.rows or not self.missing:
            return 0.0
        return self.missing / self.rows

    @property
    def is_column(self) -> bool:
        return self.parent is not None

    @classmethod
    def from_json(cls, data: Any) -> Variable:
        if not isinstance(data, dict):
            raise InvalidRequest("a variable must be an object")
        name = data.get("name")
        if not isinstance(name, str) or not name:
            raise InvalidRequest("a variable needs a name")
        kind = data.get("kind", "other")
        if kind not in KINDS:
            raise InvalidRequest(f"unknown kind {kind!r} for {name}")
        levels = data.get("levels") or ()
        return cls(
            name=name,
            # A column whose key in its frame is not a string, such as the
            # column 0 of pd.DataFrame(array): the code names it by its key.
            label=codegen.column_label(str(data.get("label") or name), data.get("key") if data.get("parent") else None),
            kind=kind,
            parent=data.get("parent"),
            tag=data.get("tag"),
            dtype=data.get("dtype"),
            rows=_optional_int(data, "rows"),
            missing=_optional_int(data, "missing", "n_missing"),
            unique=_optional_int(data, "unique", "n_unique"),
            n_columns=_optional_int(data, "n_columns"),
            # A key or a token goes to no model, and into no question: its name stands for it.
            value=None if data.get("secret") is True or privacy.looks_secret(name, data.get("value")) else data.get("value"),
            levels=tuple(str(level) for level in levels) if isinstance(levels, list) else (),
            path=str(data["path"]) if kind in ("file", "table") and data.get("path") else None,
            kernel_path=str(data["kernel_path"]) if kind in ("file", "table") and data.get("kernel_path") else None,
            table=str(data["table"]) if kind == "table" and data.get("table") else None,
            connection=str(data["connection"]) if kind == "table" and data.get("connection") else None,
            schema=str(data["schema"]) if kind == "table" and data.get("connection") and data.get("schema") else None,
            library=_library(data),
            minimum=_scalar(data.get("min")),
            maximum=_scalar(data.get("max")),
            loop=data["loop"] if isinstance(data.get("loop"), str) and data["loop"] else None,
        )

    def to_state(self) -> dict[str, Any]:
        """The summary sent to a ranking or generating model."""
        state: dict[str, Any] = {"name": self.label, "kind": self.kind}
        for key in ("parent", "tag", "rows", "missing", "unique", "n_columns", "value", "loop"):
            value = getattr(self, key)
            if value is not None:
                state[key] = value
        if self.levels:
            state["levels"] = list(self.levels)
        if self.kind in ("file", "table") and self.connection:
            state["database"] = self.connection
            if self.schema:
                state["schema"] = self.schema
            state["table"] = self.table
        elif self.kind in ("file", "table"):
            # The path that code in the kernel opens.
            state["path"] = self.kernel_path or self.path
            if self.table:
                state["table"] = self.table
        return state


@dataclass(frozen=True)
class Selection:
    """What the user picked: a source, and a target that may be the same variable."""

    source: Variable
    target: Variable | None = None

    @property
    def univariate(self) -> bool:
        return self.target is None or self.target.name == self.source.name

    @classmethod
    def from_json(cls, data: Any) -> Selection:
        if not isinstance(data, dict) or "source" not in data:
            raise InvalidRequest("the selection needs a source")
        target = data.get("target")
        return cls(
            source=Variable.from_json(data["source"]),
            target=Variable.from_json(target) if target is not None else None,
        )


@dataclass(frozen=True)
class AskedQuestion:
    id: str
    text: str
    type: str

    @classmethod
    def from_json(cls, data: Any) -> AskedQuestion:
        if not isinstance(data, dict):
            raise InvalidRequest("an asked question must be an object")
        values = [data.get("id"), data.get("text"), data.get("type", data.get("intent", ""))]
        if not all(isinstance(value, str) for value in values):
            raise InvalidRequest("an asked question needs string id, text and type")
        return cls(*values)


@dataclass(frozen=True)
class ColumnStats:
    """What the kernel's listing gives of a column beside its tag: how many values it holds, and its lowest and highest number."""

    unique: int | None = None
    minimum: str | int | float | None = None
    maximum: str | int | float | None = None

    @classmethod
    def from_json(cls, data: Any) -> ColumnStats:
        if not isinstance(data, dict):
            return cls()
        unique = data.get("unique")
        return cls(
            unique=unique if isinstance(unique, int) and not isinstance(unique, bool) else None,
            minimum=_scalar(data.get("min")),
            maximum=_scalar(data.get("max")),
        )


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


@dataclass(frozen=True)
class Repeat:
    """A column of a frame whose values repeat over its rows, as the kernel's listing gives it (design iteration 1.172).

    ``units`` counts its values, and ``lowest``, ``median`` and ``highest``
    the rows of one value. ``fixed`` names the other columns that stay the
    same within each value, as the diagnosis of a donor does, and ``over``
    those that with it name each row once, as the week of a patient does.
    Counts and labels only, never a value.
    """

    column: str
    units: int
    lowest: int
    median: float
    highest: int
    missing: int = 0
    fixed: frozenset[str] = frozenset()
    over: frozenset[str] = frozenset()

    @classmethod
    def from_json(cls, data: Any) -> Repeat | None:
        if not isinstance(data, dict) or not isinstance(data.get("column"), str):
            return None
        rows = data.get("rows")
        units = _count(data.get("units"))
        if units is None or not isinstance(rows, list) or len(rows) != 3:
            return None
        lowest, median, highest = rows
        if _count(lowest) is None or _count(highest) is None or isinstance(median, bool) or not isinstance(median, (int, float)):
            return None

        def labels(key: str) -> frozenset[str]:
            found = data.get(key)
            return frozenset(str(label) for label in found if isinstance(label, str)) if isinstance(found, list) else frozenset()

        return cls(data["column"], units, lowest, float(median), highest, _count(data.get("missing")) or 0, labels("fixed"), labels("over"))


@dataclass(frozen=True)
class IdCode:
    """A date inside IDs, as the kernel's listing gives it: its format, how many codes and IDs hold it, and never an ID or a code (design iteration 1.170).

    A sequence of IDs that the listing finds to be one of the groups of the
    analysis, lists of IDs of one form that share no ID, also names the
    groups and counts their codes and IDs together.
    """

    format: str
    digits: int
    codes: int
    ids: int
    groups: tuple[str, ...] = ()
    group_codes: int | None = None
    group_ids: int | None = None

    @classmethod
    def from_json(cls, data: Any) -> IdCode | None:
        if not isinstance(data, dict) or data.get("format") not in ("YYMMDD", "YYYYMMDD"):
            return None
        digits, codes, ids = _count(data.get("digits")), _count(data.get("codes")), _count(data.get("ids"))
        if digits is None or codes is None or ids is None:
            return None
        groups = data.get("groups") if isinstance(data.get("groups"), list) else []
        return cls(
            format=data["format"],
            digits=digits,
            codes=codes,
            ids=ids,
            groups=tuple(str(name) for name in groups if isinstance(name, str)),
            group_codes=_count(data.get("group_codes")),
            group_ids=_count(data.get("group_ids")),
        )


@dataclass(frozen=True)
class IdCodes:
    """The dates inside the IDs of one variable: a frame's index and its columns, or the items of a list, a tuple, a set or an array."""

    index: IdCode | None = None
    columns: dict[str, IdCode] = field(default_factory=dict)
    items: IdCode | None = None

    @classmethod
    def from_json(cls, data: Any) -> IdCodes:
        if not isinstance(data, dict):
            return cls()
        columns = data.get("columns") if isinstance(data.get("columns"), dict) else {}
        found = {str(label): IdCode.from_json(entry) for label, entry in columns.items()}
        return cls(
            index=IdCode.from_json(data.get("index")),
            columns={label: code for label, code in found.items() if code is not None},
            items=IdCode.from_json(data.get("items")),
        )


def _strings(data: dict[str, Any], key: str) -> list[str]:
    values = data.get(key) or []
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise InvalidRequest(f"{key} must be a list of strings")
    return values


# The titles of cells that a model reads with a question: up to the asked cell,
# after it, and how much of each. A notebook can have hundreds of cells.
TITLES_SO_FAR = 70
TITLES_AFTER = 30
TITLE_CHARS = 300


def asked_place(data: dict[str, Any]) -> dict[str, Any]:
    """Where among its ``cells`` a request is asked: the index of the asked cell, and the cells that make what it uses."""
    makers = data.get("makers") or []
    if not isinstance(makers, list) or not all(isinstance(index, int) for index in makers):
        raise InvalidRequest("makers must be a list of integers")
    return {"cell_index": _optional_int(data, "cell_index"), "makers": frozenset(makers)}


def titles_around(
    titles: Sequence[str],
    cell_index: int | None,
    makers: Collection[int] = (),
    so_far: int = TITLES_SO_FAR,
    after: int = TITLES_AFTER,
) -> dict[str, Any]:
    """The titles of the cells around the asked one, as the fields of a request to a model.

    ``analysis_so_far`` ends with the asked cell, whose index is -1 for a
    question above the first cell and None for one at the end of the notebook.
    ``cells_after`` holds the cells that come next, and ``cells_left_out``
    counts the cells in neither list; each is absent when it is empty. The
    ``makers``, the cells that make what the asked cell uses, stay however
    far above it they are.
    """
    last = len(titles) - 1
    asked = last if cell_index is None else min(max(cell_index, -1), last)
    above, below = asked + 1, last - asked
    # Room that one side does not use goes to the other.
    shown_after = min(below, max(after, so_far + after - above))
    shown_above = min(above, so_far + after - shown_after)
    stay = {asked, *makers}
    nearest = sorted(range(above), key=lambda index: (index not in stay, -index))
    left_out = len(titles) - shown_above - shown_after
    fields: dict[str, Any] = {"analysis_so_far": [titles[index][:TITLE_CHARS] for index in sorted(nearest[:shown_above])]}
    if shown_after:
        fields["cells_after"] = [title[:TITLE_CHARS] for title in titles[above : above + shown_after]]
    if left_out:
        fields["cells_left_out"] = left_out
    return fields


@dataclass(frozen=True)
class Context:
    """What the notebook already contains.

    ``asked`` holds the questions that cells already answer, ``used`` the
    variable names and labels that appear in code cells, and ``cells`` one
    summary per cell, oldest first. ``frames`` maps each frame in the kernel
    to its columns, as ``{label: tag}``, and ``frame_rows`` to its row count,
    so templates can plan joins.
    """

    asked: tuple[AskedQuestion, ...] = ()
    used: frozenset[str] = frozenset()
    cells: tuple[str, ...] = ()
    # Where among the cells a question is asked (``titles_around``).
    cell_index: int | None = None
    makers: frozenset[int] = frozenset()
    outcome: str | None = None
    unit: str | None = None
    mode: str = "wonder"
    # The type of the question asked last, in the order the analyst asked.
    last_type: str | None = None
    frames: dict[str, dict[str, str]] = field(default_factory=dict)
    frame_rows: dict[str, int] = field(default_factory=dict)
    # Every outcome and unit that the view knows, best first: the one that the
    # notebook's metadata sets by hand alone, or those that the rules and a
    # model inferred (design iteration 1.64). ``outcome`` and ``unit`` are the
    # first of each.
    outcomes: tuple[str, ...] = ()
    units: tuple[str, ...] = ()
    # The kernel's language_info.name, in lower case. In a kernel whose
    # language the templates do not write (languages.py), their questions go
    # without code, and a model writes the cell in that language.
    language: str = "python"
    # The count of values and the range of each column, by frame and label,
    # for the frames that the view sends them for: those of 400 columns or
    # fewer. The rules read them; no prompt to a model holds them.
    stats: dict[str, dict[str, ColumnStats]] = field(default_factory=dict)
    # The dates inside IDs, by variable: a frame's index and its columns, or the items of a sequence.
    ids: dict[str, IdCodes] = field(default_factory=dict)
    # The columns whose values repeat over the rows, by frame and label (design iteration 1.172).
    repeats: dict[str, dict[str, Repeat]] = field(default_factory=dict)

    def levels(self, frame: str, column: str) -> int | None:
        """How many values a column of ``frame`` holds, as the listing counts them; None where the view sent no count."""
        return self.stats.get(frame, {}).get(column, ColumnStats()).unique

    @property
    def templates(self) -> bool:
        """Whether the templates' code runs in the kernel."""
        return languages.language(self.language).templates

    def for_kernel(self, options: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The options as JSON, without the templates' code in a kernel of another language."""
        if self.templates:
            return options
        return [{**option, "code": None} for option in options]

    def outcome_in(self, frame: str | None) -> str | None:
        """The first outcome that ``frame`` holds: an analysis of that frame explains it."""
        columns = self.frames.get(frame or "", {})
        for outcome in dict.fromkeys([self.outcome, *self.outcomes]):
            if outcome and outcome in columns:
                return outcome
        return None

    def unit_frame(self) -> str | None:
        """The frame with one row per unit: the smallest frame that has the unit column, and rows.

        A frame with no rows, such as one that a loop leaves when its last pass
        matches no row, is no table of the units.
        """
        candidates = [name for name, columns in self.frames.items() if self.unit and self.unit in columns and self.frame_rows.get(name) != 0]
        if not candidates:
            return None
        return min(candidates, key=lambda name: self.frame_rows.get(name, 10**12))

    @property
    def asked_ids(self) -> frozenset[str]:
        return frozenset(question.id for question in self.asked)

    @property
    def asked_types(self) -> frozenset[str]:
        return frozenset(question.type for question in self.asked)

    def type_share(self, kind: str) -> float:
        if not self.asked:
            return 0.0
        return sum(1 for question in self.asked if question.type == kind) / len(self.asked)

    @classmethod
    def from_json(cls, data: Any) -> Context:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise InvalidRequest("the context must be an object")
        asked = data.get("asked") or []
        if not isinstance(asked, list):
            raise InvalidRequest("asked must be a list")
        frames = data.get("frames") or {}
        if not isinstance(frames, dict) or not all(isinstance(v, dict) for v in frames.values()):
            raise InvalidRequest("frames must map frame names to {rows, columns}")
        language = str(data.get("language") or "python").strip().lower() or "python"
        templates = languages.language(language).templates
        columns = {}
        rows = {}
        stats = {}
        repeats: dict[str, dict[str, Repeat]] = {}
        for name, frame in frames.items():
            # The templates write a frame by its name as it is, and a frame that a notebook keeps can have any text for its name.
            if templates and not codegen.is_name(name):
                continue
            listed = frame.get("columns", frame)
            if not isinstance(listed, dict):
                raise InvalidRequest("frame columns must map labels to tags")
            # The key of each column whose key is not a string, by its label.
            keys = frame["keys"] if "columns" in frame and isinstance(frame.get("keys"), dict) else {}
            columns[str(name)] = {codegen.column_label(str(c), keys.get(c)): str(t) for c, t in listed.items() if c != "rows" or "columns" in frame}
            if isinstance(frame.get("rows"), int):
                rows[str(name)] = frame["rows"]
            counted = frame.get("stats") if "columns" in frame else None
            if isinstance(counted, dict):
                stats[str(name)] = {str(label): ColumnStats.from_json(entry) for label, entry in counted.items() if str(label) in columns[str(name)]}
            listed_repeats = frame.get("repeats") if "columns" in frame else None
            if isinstance(listed_repeats, list):
                found_repeats = [Repeat.from_json(entry) for entry in listed_repeats]
                kept_repeats = {item.column: item for item in found_repeats if item is not None and item.column in columns[str(name)]}
                if kept_repeats:
                    repeats[str(name)] = kept_repeats
        # The keys of the columns of each label, None for a key that is the label.
        found: dict[str, set[str | None]] = {}
        for labels in columns.values():
            for column in labels:
                found.setdefault(column, set()).add(column.key if isinstance(column, codegen.Label) else None)

        def column_of(text: Any) -> Any:
            """An outcome or a unit as the label of its column: a Label when every frame that has it gives it one key."""
            given = found.get(text) if isinstance(text, str) else None
            return codegen.Label(text, next(iter(given))) if given and len(given) == 1 and None not in given else text

        mode = data.get("mode") or "wonder"
        if mode not in ("do", "report", "wonder"):
            raise InvalidRequest(f"unknown mode {mode!r}")
        last_type = data.get("last_type")
        if last_type is not None and last_type not in TYPES:
            raise InvalidRequest(f"unknown question type {last_type!r}")
        outcome, unit = data.get("outcome"), data.get("unit")
        outcomes, units = _strings(data, "outcomes"), _strings(data, "units")
        listed = data.get("ids") if isinstance(data.get("ids"), dict) else {}
        # The code of a question writes each variable by its name.
        ids = {str(name): IdCodes.from_json(entry) for name, entry in listed.items() if codegen.is_name(name)}
        return cls(
            asked=tuple(AskedQuestion.from_json(item) for item in asked),
            used=frozenset(_strings(data, "used")),
            cells=tuple(_strings(data, "cells")),
            **asked_place(data),
            outcome=column_of(outcome or (outcomes[0] if outcomes else None)),
            unit=column_of(unit or (units[0] if units else None)),
            mode=mode,
            last_type=last_type,
            frames=columns,
            frame_rows=rows,
            outcomes=tuple(column_of(text) for text in dict.fromkeys(outcomes)),
            units=tuple(column_of(text) for text in dict.fromkeys(units)),
            language=language,
            stats=stats,
            ids=ids,
            repeats=repeats,
        )


@dataclass
class Placement:
    """Where the result of an option goes.

    ``edit`` rewrites ``cell`` in place, ``new`` inserts a cell after
    ``cell``, ``branch`` inserts a branch of ``cell`` that runs in its own
    subshell, and ``preview`` shows the result in the sidebar without writing
    to the notebook.
    """

    kind: str
    cell: str | None = None
    label: str = ""
    why: str = ""
    confidence: float | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "cell": self.cell,
            "label": self.label,
            "why": self.why,
            "confidence": self.confidence,
        }


@dataclass
class Candidate:
    """A question the user could ask next, or an option offered after a drop.

    ``code`` is the cell source from the offline code templates. When it is
    None, answering the question needs Claude.
    """

    id: str
    text: str
    type: str
    origin: str
    variables: tuple[str, ...]
    prior: float
    template: str | None = None
    probability: float | None = None
    reasons: list[str] = field(default_factory=list)
    effect: str = ""
    placement: Placement | None = None
    code: str | None = None
    # The outcome and the unit that the question takes from the context, by
    # column: {"outcome": "kwh_import"}. The view shows where each came from.
    uses: dict[str, str] | None = None
    # The value that a what-if option tries, as code, which its text may give
    # in words: '"outer"' for "What if the merge with **patients** were an
    # outer join?".
    value: str | None = None

    def to_json(self) -> dict[str, Any]:
        data = {
            "id": self.id,
            "text": self.text,
            "type": self.type,
            "origin": self.origin,
            "template": self.template,
            "variables": list(self.variables),
            "probability": self.probability,
            "reasons": self.reasons,
            "effect": self.effect,
            "placement": self.placement.to_json() if self.placement else None,
            "code": self.code,
        }
        if self.uses:
            data["uses"] = dict(self.uses)
        if self.value is not None:
            data["value"] = self.value
        return data
