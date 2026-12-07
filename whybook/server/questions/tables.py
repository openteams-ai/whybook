"""Options for a table dragged from the Databases panel onto the view.

As with a file, a table starts an analysis: load it, profile it, or join it to
a frame that a cell uses. The table is in a SQLite file under the server's
root, or in a database of ``c.Whybook.databases`` (database_urls.py). The
notebook holds no credentials either way: the generated code opens a SQLite
file read-only by its path from the notebook's folder, and reads the URL of
any other database from an environment variable.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote as url_quote

from .. import codegen, database_urls, databases
from . import starts
from .cells import CellInfo, question_id
from .marks import as_data
from .models import Candidate, Context, InvalidRequest, Placement
from .rankers import score_candidate

# Above this many rows, loading a sample comes first.
LARGE = 200_000
SAMPLE = 10_000
# The seconds that the server's read of a dropped table's first rows may take.
SAMPLE_BUDGET = 1.0


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


@dataclass(frozen=True)
class TableDrop:
    table: str
    target_cell: CellInfo | None
    cells: tuple[CellInfo, ...]
    context: Context
    # A SQLite file: its path in the server's contents, and the same file
    # relative to the notebook's folder, which is the kernel's working directory.
    path: str | None = None
    kernel_path: str | None = None
    # A database of c.Whybook.databases: its name, and the table's schema
    # when it is not the database's default schema.
    connection: str | None = None
    schema: str | None = None

    @classmethod
    def from_json(cls, data: Any) -> TableDrop:
        if not isinstance(data, dict) or not isinstance(data.get("source"), dict):
            raise InvalidRequest("the body needs a source")
        source = data["source"]
        path, connection = _text(source.get("path")), _text(source.get("connection"))
        if not isinstance(source.get("table"), str) or (path is None) == (connection is None):
            raise InvalidRequest("a table needs its name, and either the path of its SQLite file or the name of its database")
        target = data.get("target") or {}
        return cls(
            path=path,
            kernel_path=str(source.get("kernel_path") or path) if path else None,
            connection=connection,
            schema=_text(source.get("schema")) if connection else None,
            table=source["table"],
            target_cell=CellInfo.from_json(target["cell"]) if target.get("cell") else None,
            cells=tuple(CellInfo.from_json(c) for c in data.get("cells") or ()),
            context=Context.from_json(data.get("context")),
        )

    @property
    def database(self) -> str:
        """What the analyst calls the database: the SQLite file's name, or the name of the setting."""
        return self.path.rsplit("/", 1)[-1] if self.path else str(self.connection)

    @property
    def label(self) -> str:
        """The table's name, with its schema when it has one: sales.orders."""
        return f"{self.schema}.{self.table}" if self.schema else self.table

    @property
    def where(self) -> str:
        return self.path or f"{self.connection}::{self.schema or ''}"


class SqliteTable:
    """A table of a SQLite file under the server's root, read as database_urls.Table reads a table of a database on a server."""

    def __init__(self, root: str | None, path: str, kernel_path: str, table: str):
        self.root, self.path, self.kernel_path, self.table = root, path, kernel_path, table

    def describe(self) -> dict[str, Any] | None:
        described = databases.describe(self.root, self.path) if self.root else None
        return next((t for t in (described or {}).get("tables", []) if t["name"] == self.table), None)

    def select(self, limit: int | None = None) -> str:
        everything = f"SELECT * FROM {databases.quote(self.table)}"
        return everything if limit is None else f"{everything} LIMIT {limit}"

    def lines(self, sql: str) -> list[str]:
        return read_lines(self.kernel_path, sql)

    def distinct(self, columns: list[str]) -> int | None:
        return databases.distinct(self.root, self.path, self.table, columns) if self.root else None

    def sample(self, rows: int) -> Any:
        return sample_rows(self.root, self.path, self.table, rows)


def table_source(
    root: str | None, connections: dict[str, str] | None, table: str, path: str | None = None, kernel_path: str | None = None, connection: str | None = None, schema: str | None = None
) -> SqliteTable | database_urls.Table:
    """What reads a table: of the database ``connection`` of c.Whybook.databases, else of the SQLite file at ``path``.

    Raises database_urls.UnknownDatabase, or DatabaseError for a database whose URL cannot be read.
    """
    if connection:
        return database_urls.Table(connections or {}, connection, table, schema)
    return SqliteTable(root, str(path), kernel_path or str(path), table)


def _option(text: str, kind: str, prior: float, placement: Placement, code: str | None, effect: str, drop: TableDrop) -> Candidate:
    return Candidate(
        id=question_id(text, drop.where, drop.table),
        text=text,
        type=kind,
        origin="template",
        variables=(f"{drop.where}:{drop.table}",),
        prior=prior,
        effect=effect,
        placement=placement,
        code=code,
    )


def read_lines(kernel_path: str, sql: str) -> list[str]:
    """Lines that open the database at ``kernel_path`` read-only and run ``sql`` into ``_frame``."""
    uri = f"file:{url_quote(kernel_path)}?mode=ro"
    return [
        "import sqlite3",
        "from contextlib import closing",
        "",
        "import pandas as pd",
        "",
        f"with closing(sqlite3.connect({codegen.literal(uri)}, uri=True)) as _db:",
        f"    _frame = pd.read_sql_query({codegen.literal(sql)}, _db)",
    ]


def sample_rows(root: str | None, path: str, table: str, rows: int = starts.SAMPLE) -> Any:
    """The first rows of a table as a pandas frame, or None: they show which columns hold numbers or few levels."""
    if not root:
        return None
    try:
        import pandas as pd

        db = databases.connect(databases.resolve(root, path))
        try:
            # A view whose rows take longer gives no sample, as a slow count gives no number.
            databases.time_limit(db, SAMPLE_BUDGET)
            return pd.read_sql_query(f"SELECT * FROM {databases.quote(table)} LIMIT {rows}", db)
        finally:
            db.close()
    except Exception:
        return None


def table_options(drop: TableDrop, root: str | None, connections: dict[str, str] | None = None) -> dict[str, Any]:
    cell, context = drop.target_cell, drop.context
    database, shown = drop.database, drop.label
    title = f"{shown} ({database}) onto {cell.label}" if cell else f"{shown} ({database}) into the notebook"
    note = None
    options: list[Candidate] = []
    try:
        source = table_source(root, connections, drop.table, drop.path, drop.kernel_path, drop.connection, drop.schema)
        table = source.describe()
    except (databases.OutsideRoot, ValueError, sqlite3.Error, database_urls.UnknownDatabase) as error:
        return {"title": title, "note": f"Cannot read {database}: {error}", "mode": "auto", "options": [], "placements": [], "preselected": []}
    columns = [c["name"] for c in table["columns"]] if table else []
    rows = table["rows"] if table else None
    taken = set(context.frames) | {name for c in drop.cells for name in c.defs}
    name = codegen.identifier(drop.table)
    if name in taken:
        name = f"{name}_table"
    last = drop.cells[-1] if drop.cells else None
    if cell is not None:
        home = Placement("new", cell.id, f"new cell after {cell.label}", "Next to the cell it was dropped on", None)
    elif last is not None:
        home = Placement("new", last.id, "a new cell at the end", "Where the analysis continues", None)
    else:
        home = Placement("new", None, "the first cell", "The notebook has no cells yet", None)
    preview = Placement("preview", None, "a preview in the sidebar", "Nothing is written to the notebook unless you keep it", None)
    everything = source.select()
    # A count that did not finish in time is of a table too large to load first.
    large = rows > LARGE if rows is not None else table is not None
    load = source.lines(everything) + [f"{name} = _frame", "del _frame", f"{name}.head()"]
    size = f"{rows:,} rows" if rows is not None else "all its rows"
    options.append(_option(f"Load {as_data(shown)} as {as_data(name)}", "descriptive", 0.55 if large else 0.7, home, "\n".join(load), f"A data frame with {size}", drop))
    if large:
        sample = source.lines(source.select(SAMPLE)) + [f"{name}_sample = _frame", "del _frame", f"{name}_sample.head()"]
        in_all = f"{rows:,} rows in all" if rows is not None else "Too many rows to count quickly"
        options.append(_option(f"Load the first {SAMPLE:,} rows of {as_data(shown)}", "descriptive", 0.72, home, "\n".join(sample), f"{in_all}: a sample first", drop))
    profile = source.lines(source.select(100_000)) + ["", "import whybook", "", "whybook.profile(_frame)"]
    options.append(_option(f"Profile {as_data(shown)} before loading it", "quality", 0.6, preview, "\n".join(profile), f"Types, missing values and duplicates · {starts.UNLESS_KEPT}", drop))
    # The frames that the cell loads or reads (design iteration 1.87): a cell that loads
    # sites shares its key with the visits dropped on it, though it reads no frame.
    frames = starts.cell_frames(cell, context)
    link, linked, joined_frame = None, None, None
    for frame in frames if columns else []:
        link = starts.find_link(name, columns, lambda key: (rows, source.distinct([key])), frame, context)
        if link is not None:
            linked = frame
            break
    if cell is not None and columns:
        table_columns = {c: "" for c in columns}
        for frame in frames:
            # The first key is the unit when the table has it: time columns
            # of two sources rarely line up, so the join is per unit.
            key = codegen.join_keys(table_columns, context.frames[frame], context.unit)[:1]
            values = [c for c in columns if c not in key and c not in context.frames[frame]]
            if not key or not values:
                continue
            joined = codegen.identifier(f"{frame}_{name}")
            per_key = source.distinct(key)
            repeated = per_key is not None and rows is not None and per_key < rows
            lines = source.lines(everything)
            if repeated:
                # Several rows per key: a plain join would repeat the frame's rows.
                lines.append(f"_frame = _frame.groupby({codegen.literals(key)}, as_index=False)[{codegen.literals(values)}].mean(numeric_only=True)")
            else:
                lines.append(f"_frame = _frame[{codegen.literals(key + values)}]")
            # Rows per key not known, as on a database with no time limit for a count: the join stops if the key repeats.
            unknown = per_key is None or rows is None
            check = ', validate="many_to_one"' if unknown else ""
            lines.append(f"{joined} = {frame}.merge(_frame, on={codegen.literals(key)}, how=\"left\"{check})")
            if not repeated:
                # A column only the table has: after the join it is empty where no row matched.
                share = f'format({joined}[{codegen.literal(values[0])}].notna().mean(), ".0%")'
                lines.append(f"print({share}, {codegen.literal(f'of {frame} rows found a match in {shown}')})")
            lines += ["del _frame", f"{joined}.head()"]
            text = f"Join the per-{as_data(key[0])} means of {as_data(shown)} to {as_data(frame)}" if repeated else f"Join {as_data(shown)} to {as_data(frame)} on {as_data(key[0])}"
            if repeated:
                effect = f"{rows / per_key:.1f} rows per {key[0]} in {shown}, averaged first"
            else:
                effect = f"Left join on the shared key; stops if {key[0]} repeats in {shown}" if unknown else "Left join on the shared key"
            options.append(
                _option(text, "descriptive", 0.68, Placement("new", cell.id, f"new cell after {cell.label}", "The cell uses the frame it joins to", None), "\n".join(lines), effect, drop)
            )
            joined_frame = frame
            break
    if table is None:
        note = f"{shown} is not in {database} any more."

    def make(text: str, kind: str, prior: float, placement: Placement, code: str | None, effect: str) -> Candidate:
        return _option(text, kind, prior, placement, code, effect, drop)

    if link is not None and cell is not None:
        here = Placement("new", cell.id, f"new cell after {cell.label}", "The cell holds the frame it is compared with", None)
        load = source.lines(everything) + [f"{name} = _frame", "del _frame"]
        options += starts.combined_options(link, load, make, here, joined_before=joined_frame == linked)
    elif table is not None and starts.begun(drop.cells):
        # No analysis yet: what is in the table, which needs no model (design iteration 1.87).
        sample = source.sample(starts.SAMPLE)
        shape = starts.shape_of(sample) if sample is not None else None
        options += starts.start_options(
            shown, name, lambda variable: source.lines(everything) + [f"{variable} = _frame", "del _frame"], starts.unit_of(columns, context.unit), shape, make, preview
        )
    else:
        options.append(_option(f"What could {as_data(shown)} add to this analysis?", "descriptive", 0.45, home, None, "AI reads the table's columns and the notebook", drop))
    for option in options:
        score_candidate(option, [], context)
    options.sort(key=lambda option: option.probability or 0.0, reverse=True)
    return {"title": title, "note": note, "mode": "auto", "options": [option.to_json() for option in options], "placements": [], "preselected": []}
