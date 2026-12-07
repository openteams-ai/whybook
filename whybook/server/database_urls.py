"""Databases on a server, such as PostgreSQL, for the Databases panel.

An administrator lists each database in ``c.Whybook.databases``: a name, and
the environment variable that holds its SQLAlchemy URL. The server reads the
URL from its environment. A kernel starts with the server's environment, so
the code written into a notebook reads the same variable: the notebook holds
the variable's name, and no password. The browser names a database by its
name only, so it cannot make the server open any other URL.

The server only reads, in a read-only transaction on PostgreSQL. Its own
queries, such as a row count, stop after a time limit on PostgreSQL, MySQL,
MariaDB and SQLite, and are skipped on other databases. The functions block,
so the handlers run them in a thread.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from . import codegen

# The catalogues of the databases themselves, which hold none of the analyst's data.
SYSTEM_SCHEMAS = frozenset(
    {
        "information_schema",
        "pg_catalog",
        "pg_toast",
        "mysql",
        "performance_schema",
        "sys",
        "guest",
        "db_accessadmin",
        "db_backupoperator",
        "db_datareader",
        "db_datawriter",
        "db_ddladmin",
        "db_denydatareader",
        "db_denydatawriter",
        "db_owner",
        "db_securityadmin",
    }
)
# An unreachable host would hold the thread for the minutes of a TCP timeout.
CONNECT_TIMEOUT = 5
# Databases in a file, whose path the server and the kernel read from different folders.
FILE_DIALECTS = ("sqlite", "duckdb")
# Columns are read for this many tables at a time, so that the time limit of a listing holds between batches.
BATCH = 50
# The drivers that take a time limit for connecting, by the name of their argument.
TIMEOUT_ARGUMENTS = {"psycopg": "connect_timeout", "psycopg2": "connect_timeout", "pymysql": "connect_timeout", "mysqldb": "connect_timeout", "mariadbconnector": "connect_timeout"}


class UnknownDatabase(KeyError):
    """A name that ``c.Whybook.databases`` does not list."""

    def __str__(self) -> str:
        return f"the server lists no database named {self.args[0]!r}"


class DatabaseError(ValueError):
    """A database that cannot be read, with a message that holds no password."""


def _variable(databases: Mapping[str, str], name: str) -> str:
    if name not in databases:
        raise UnknownDatabase(name)
    return databases[name]


def _url(variable: str) -> Any:
    """The SQLAlchemy URL in the variable."""
    text = os.environ.get(variable, "").strip()
    if not text:
        raise DatabaseError(f"{variable} is not set in the server's environment")
    try:
        from sqlalchemy.engine import make_url
        from sqlalchemy.exc import ArgumentError
    except ImportError:
        raise DatabaseError("SQLAlchemy is not installed in the server's environment") from None
    try:
        url = make_url(text)
    except (ArgumentError, ValueError):
        raise DatabaseError(f"{variable} does not hold a SQLAlchemy URL, such as postgresql://user@host/database") from None
    try:
        url.get_dialect()
    except (ArgumentError, ImportError):
        raise DatabaseError(f"SQLAlchemy has no dialect {url.drivername}: its package is not installed in the server's environment") from None
    if url.get_backend_name() in FILE_DIALECTS:
        _check_file(variable, url.database or "")
    return url


def _check_file(variable: str, path: str) -> None:
    """Refuses a file that the kernel would not find, and one that SQLite would create."""
    if path.startswith("md:"):
        # MotherDuck: a database in DuckDB's cloud, named in place of a file.
        return
    if not path or path == ":memory:":
        raise DatabaseError(f"{variable} names a database in memory, which is empty in every process: give the path of a file")
    if not os.path.isabs(path):
        raise DatabaseError(f"{variable} names its file by a relative path, which a kernel reads from its notebook's folder: give the absolute path")
    if not os.path.isfile(path):
        raise DatabaseError(f"{variable} names {path}, which is not a file")


def _label(url: Any) -> str:
    """The database and its host, as the panel shows them: no user name and no password."""
    database = url.database or ""
    if url.get_backend_name() == "sqlite":
        return os.path.basename(database) or "in memory"
    if database and url.host:
        return f"{database} on {url.host}"
    return database or url.host or url.get_backend_name()


def listing(databases: Mapping[str, str]) -> list[dict[str, Any]]:
    """The databases of the setting, in its order, without opening a connection to any of them."""
    found = []
    for name, variable in databases.items():
        entry: dict[str, Any] = {"name": name, "variable": variable, "dialect": None, "label": None, "error": None}
        try:
            url = _url(variable)
            entry["dialect"] = url.get_backend_name()
            entry["label"] = _label(url)
        except DatabaseError as error:
            entry["error"] = str(error)
        found.append(entry)
    return found


def _problem(error: BaseException, url: Any) -> DatabaseError:
    """The driver's message, without the password."""
    message = str(getattr(error, "orig", None) or error).strip()
    password = str(url.password or "")
    # A short password such as "pass" is also a part of words: masking it there would give it away.
    if len(password) >= 4:
        message = re.sub(rf"(?<!\w){re.escape(password)}(?!\w)", "***", message)
    return DatabaseError(message[:500] or type(error).__name__)


def _engine(url: Any) -> Any:
    import sqlalchemy as sa
    from sqlalchemy.pool import NullPool

    argument = TIMEOUT_ARGUMENTS.get(url.get_driver_name())
    try:
        # NullPool: each connection closes when its query ends, so no idle connection stays open on the database.
        return sa.create_engine(url, poolclass=NullPool, connect_args={argument: CONNECT_TIMEOUT} if argument else {})
    except ModuleNotFoundError as error:
        raise DatabaseError(f"The driver of {url.drivername}, {error.name}, is not installed in the server's environment") from None
    except ImportError as error:
        raise DatabaseError(f"The driver of {url.drivername} does not load in the server's environment: {error}") from None


@contextmanager
def _transaction(connection: Any, budget: float | None) -> Iterator[bool]:
    """A transaction, read-only on PostgreSQL; True when its queries stop after ``budget`` seconds."""
    from sqlalchemy.exc import DBAPIError

    name = connection.dialect.name
    milliseconds = max(1, round(budget * 1000)) if budget is not None else None
    raw = None
    with connection.begin():
        limited = False
        if name == "postgresql":
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            if milliseconds is not None:
                connection.exec_driver_sql(f"SET LOCAL statement_timeout = {milliseconds}")
                limited = True
        elif name in ("mysql", "mariadb") and milliseconds is not None:
            mariadb = getattr(connection.dialect, "is_mariadb", False)
            try:
                connection.exec_driver_sql(f"SET SESSION max_statement_time = {milliseconds / 1000}" if mariadb else f"SET SESSION max_execution_time = {milliseconds}")
                limited = True
            except DBAPIError:
                # MySQL before 5.7.8 has no such variable: the queries then run without a limit.
                pass
        elif name == "sqlite" and budget is not None:
            raw = connection.connection.dbapi_connection
            deadline = time.monotonic() + budget
            raw.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10000)
            limited = True
        try:
            yield limited
        finally:
            if raw is not None:
                raw.set_progress_handler(None, 0)


def _type(column_type: Any, dialect: Any) -> str:
    try:
        return str(column_type.compile(dialect=dialect))
    except Exception:  # noqa: BLE001  a type that the dialect cannot write out still has a name
        return type(column_type).__name__


def _system(schema: str) -> bool:
    lower = schema.lower()
    return lower in SYSTEM_SCHEMAS or lower.startswith(("pg_temp", "pg_toast_temp"))


def stored(dialect: Any, name: str | None) -> str | None:
    """A name as the database stores it: Oracle and Snowflake keep VISITS for SQLAlchemy's visits, and visits only for "visits"."""
    return dialect.denormalize_name(name) if name is not None and dialect.requires_name_normalize else name


def _reflected(dialect: Any, name: str | None) -> Any:
    """A stored name as SQLAlchemy takes it, so that VISITS is written unquoted and visits in quotes."""
    return dialect.normalize_name(name) if name is not None and dialect.requires_name_normalize else name


def _partitions(connection: Any, schema: str | None) -> set[str]:
    """The partitions of PostgreSQL's partitioned tables in a schema: the panel lists the table, and not each partition."""
    import sqlalchemy as sa

    query = sa.text(
        "SELECT c.relname FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace"
        " WHERE c.relispartition AND n.nspname = coalesce(:schema, current_schema())"
    )
    return {row[0] for row in connection.execute(query, {"schema": schema})}


def _names(inspector: Any, connection: Any, schema: str | None) -> list[tuple[str, str]]:
    """The tables and views of a schema, by their names, with their kinds."""
    kinds = {name: "table" for name in inspector.get_table_names(schema=schema)}
    if connection.dialect.name == "postgresql":
        for name in _partitions(connection, schema):
            kinds.pop(name, None)
        kinds.update((name, "table") for name in inspector.get_foreign_table_names(schema=schema))
    views = list(inspector.get_view_names(schema=schema))
    try:
        views += inspector.get_materialized_view_names(schema=schema)
    except NotImplementedError:
        pass
    kinds.update((name, "view") for name in views if name not in kinds)
    return sorted(kinds.items(), key=lambda item: str(item[0]))


def describe(databases: Mapping[str, str], name: str, budget: float = 3.0, limit: int = 200) -> dict[str, Any]:
    """The tables and views of a database, with their columns, the first ``limit`` of them.

    The tables of the default schema come first, by their names; the others
    carry their schema. MySQL's schemas are the server's databases, so there
    the listing keeps to the database of the URL. The listing stops after
    ``budget`` seconds. Row counts are left out (None): one count of a large
    table can take minutes.
    """
    url = _url(_variable(databases, name))
    from sqlalchemy import inspect
    from sqlalchemy.engine.reflection import ObjectKind
    from sqlalchemy.exc import SQLAlchemyError

    engine = _engine(url)
    deadline = time.monotonic() + budget
    tables: list[dict[str, Any]] = []
    complete = True
    try:
        with engine.connect() as connection, _transaction(connection, budget):
            dialect = connection.dialect
            inspector = inspect(connection)
            default = inspector.default_schema_name
            if dialect.name in ("mysql", "mariadb") and default:
                ordered = [default]
            else:
                schemas = [schema for schema in inspector.get_schema_names() if not _system(schema)]
                ordered = ([default] if default in schemas else []) + sorted(schema for schema in schemas if schema != default)
            for schema in ordered:
                own = None if schema == default else schema
                names = _names(inspector, connection, own)
                room = limit - len(tables)
                if len(names) > room:
                    names, complete = names[:room], False
                for first in range(0, len(names), BATCH):
                    if time.monotonic() > deadline:
                        complete = False
                        break
                    batch = names[first : first + BATCH]
                    found = inspector.get_multi_columns(schema=own, filter_names=[table for table, _ in batch], kind=ObjectKind.ANY)
                    columns_of = {table: columns for (_, table), columns in found.items()}
                    for table, kind in batch:
                        tables.append(
                            {
                                "name": stored(dialect, table),
                                "schema": stored(dialect, own),
                                "kind": kind,
                                "columns": [{"name": column["name"], "type": _type(column["type"], dialect)} for column in columns_of.get(table, [])],
                                "rows": None,
                            }
                        )
                if not complete:
                    break
    except SQLAlchemyError as error:
        raise _problem(error, url) from None
    finally:
        engine.dispose()
    return {"connection": name, "name": _label(url), "dialect": url.get_backend_name(), "tables": tables, "complete": complete}


def _selectable(dialect: Any, table: str, schema: str | None) -> Any:
    """The table of its stored names."""
    import sqlalchemy as sa

    return sa.table(_reflected(dialect, table), schema=_reflected(dialect, schema))


def select_sql(dialect: Any, table: str, schema: str | None = None, limit: int | None = None) -> str:
    """The statement that reads a table of these stored names, in the dialect's SQL: ``SELECT TOP 10 * FROM visits`` on SQL Server."""
    import sqlalchemy as sa

    statement = sa.select(sa.literal_column("*")).select_from(_selectable(dialect, table, schema))
    if limit is not None:
        statement = statement.limit(limit)
    text = str(statement.compile(dialect=dialect, compile_kwargs={"literal_binds": True}))
    return re.sub(r"[ \t]*\n[ \t]*", " ", text).strip()


def read_lines(variable: str, sql: str) -> list[str]:
    """Lines that run ``sql`` on the database whose URL the variable holds, into ``_frame``."""
    return [
        "import os",
        "",
        "import pandas as pd",
        "",
        f"_frame = pd.read_sql_query({codegen.literal(sql)}, os.environ[{codegen.literal(variable)}])",
    ]


class Table:
    """One table of a database on a server, by its stored names, as a dropped table reads it: its columns, its rows, and the code that loads it."""

    def __init__(self, databases: Mapping[str, str], name: str, table: str, schema: str | None = None):
        self.name = name
        self.table = table
        self.schema = schema
        self.variable = _variable(databases, name)
        self.url = _url(self.variable)
        self.dialect = self.url.get_dialect()()
        self._engine: Any = None

    def select(self, limit: int | None = None) -> str:
        return select_sql(self.dialect, self.table, self.schema, limit)

    def lines(self, sql: str) -> list[str]:
        return read_lines(self.variable, sql)

    def _selectable(self) -> Any:
        return _selectable(self.dialect, self.table, self.schema)

    @contextmanager
    def _connection(self) -> Iterator[Any]:
        """A connection of its own for each query: one engine, so the dialect's first queries on a new engine run once."""
        from sqlalchemy.exc import SQLAlchemyError

        if self._engine is None:
            self._engine = _engine(self.url)
        try:
            with self._engine.connect() as connection:
                yield connection
        except SQLAlchemyError as error:
            raise _problem(error, self.url) from None

    def describe(self, budget: float = 3.0, count_budget: float = 0.3) -> dict[str, Any] | None:
        """The table's columns and its row count, or None when the database has no such table. A count that takes longer than ``count_budget`` seconds is None."""
        import sqlalchemy as sa
        from sqlalchemy.exc import NoSuchTableError

        with self._connection() as connection:
            try:
                with _transaction(connection, budget):
                    columns = sa.inspect(connection).get_columns(_reflected(self.dialect, self.table), schema=_reflected(self.dialect, self.schema))
            except NoSuchTableError:
                return None
            rows = self._scalar(connection, sa.select(sa.func.count()).select_from(self._selectable()), count_budget)
            return {
                "name": self.table,
                "schema": self.schema,
                "columns": [{"name": column["name"], "type": _type(column["type"], connection.dialect)} for column in columns],
                "rows": rows,
            }

    @staticmethod
    def _scalar(connection: Any, statement: Any, budget: float) -> int | None:
        """The value of a query of the server's own, or None where the database sets no time limit or the query takes longer."""
        from sqlalchemy.exc import SQLAlchemyError

        try:
            with _transaction(connection, budget) as limited:
                return int(connection.execute(statement).scalar_one()) if limited else None
        except SQLAlchemyError:
            return None

    def distinct(self, columns: list[str], budget: float = 0.3) -> int | None:
        """How many distinct combinations of ``columns`` the table has, or None."""
        import sqlalchemy as sa

        keys = sa.select(*(sa.column(column) for column in columns)).distinct().select_from(self._selectable()).subquery()
        try:
            with self._connection() as connection:
                return self._scalar(connection, sa.select(sa.func.count()).select_from(keys), budget)
        except DatabaseError:
            return None

    def sample(self, rows: int, budget: float = 1.0) -> Any:
        """The first rows as a pandas frame, or None when they do not come within ``budget`` seconds, or the server has no pandas."""
        try:
            import pandas as pd
            import sqlalchemy as sa
            from sqlalchemy.exc import SQLAlchemyError
        except ImportError:
            return None
        statement = sa.select(sa.literal_column("*")).select_from(self._selectable()).limit(rows)
        try:
            with self._connection() as connection, _transaction(connection, budget) as limited:
                return pd.read_sql_query(statement, connection) if limited else None
        except (DatabaseError, SQLAlchemyError, pd.errors.DatabaseError):
            return None
