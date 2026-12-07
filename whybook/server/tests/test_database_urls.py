"""Databases on a server, named in c.Whybook.databases: listing them, their tables, and the code that reads a table.

SQLite through SQLAlchemy stands in for a database on a server. The tests
marked postgres run on a PostgreSQL server whose URL is in
WHYBOOK_TEST_POSTGRES_URL, as the CI's service gives it.
"""

import json
import os
import sqlite3
import sys
import threading
from contextlib import closing

import pytest
from tornado.httpclient import HTTPClientError

sa = pytest.importorskip("sqlalchemy")

from whybook.server import database_urls  # noqa: E402
from whybook.server.config import Whybook  # noqa: E402
from whybook.server.guard.rules import check_code  # noqa: E402

POSTGRES = os.environ.get("WHYBOOK_TEST_POSTGRES_URL")
postgres = pytest.mark.skipif(not POSTGRES, reason="WHYBOOK_TEST_POSTGRES_URL is not set")


def make_db(path):
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE visits (patient_id TEXT, week INTEGER, crp REAL)")
        db.executemany("INSERT INTO visits VALUES (?, ?, ?)", [("P1", 1, 2.0), ("P1", 5, 4.0), ("P2", 2, 3.0)])
        db.execute("CREATE TABLE sites (site_id TEXT)")
        db.execute("CREATE VIEW endless AS WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT max(x) AS x FROM c")
        db.commit()


@pytest.fixture
def clinic(tmp_path, monkeypatch):
    make_db(tmp_path / "clinic.sqlite")
    monkeypatch.setenv("CLINIC_URL", f"sqlite:///{tmp_path / 'clinic.sqlite'}")
    return {"clinic": "CLINIC_URL"}


def within(seconds, function, *args):
    """What ``function`` returned, or "hangs" after ``seconds``: in a daemon thread, so that a hang fails the test and the run goes on."""
    found = []
    thread = threading.Thread(target=lambda: found.append(function(*args)), daemon=True)
    thread.start()
    thread.join(seconds)
    return found[0] if found else "hangs"


def test_the_setting_takes_names_of_environment_variables():
    assert Whybook(databases={"warehouse": "WAREHOUSE_URL"}).databases == {"warehouse": "WAREHOUSE_URL"}
    with pytest.raises(Exception, match="no name of an environment variable"):
        Whybook(databases={"warehouse": "postgresql://me:pw@db/clinic"})


def test_the_listing_shows_the_database_and_its_host_without_the_password(monkeypatch):
    monkeypatch.setenv("WAREHOUSE_URL", "postgresql://analyst:s3cret-pw@db.example.org:5432/clinic")
    monkeypatch.delenv("MISSING_URL", raising=False)
    monkeypatch.setenv("BROKEN_URL", "not a url s3cret-pw")
    found = database_urls.listing({"warehouse": "WAREHOUSE_URL", "missing": "MISSING_URL", "broken": "BROKEN_URL"})
    assert found[0] == {"name": "warehouse", "variable": "WAREHOUSE_URL", "dialect": "postgresql", "label": "clinic on db.example.org", "error": None}
    assert found[1]["error"] == "MISSING_URL is not set in the server's environment"
    assert found[2]["error"].startswith("BROKEN_URL does not hold a SQLAlchemy URL")
    assert "s3cret" not in json.dumps(found) and "analyst" not in json.dumps(found)


def test_a_dialect_that_sqlalchemy_does_not_have_is_named(monkeypatch):
    monkeypatch.setenv("LAKE_URL", "nosuchdialect://host/lake")
    assert database_urls.listing({"lake": "LAKE_URL"})[0]["error"].startswith("SQLAlchemy has no dialect nosuchdialect")


def test_describe_lists_the_tables_and_views_with_their_columns(clinic):
    described = database_urls.describe(clinic, "clinic")
    tables = {t["name"]: t for t in described["tables"]}
    assert list(tables) == ["endless", "sites", "visits"]
    assert [c["name"] for c in tables["visits"]["columns"]] == ["patient_id", "week", "crp"]
    assert tables["visits"]["kind"] == "table" and tables["endless"]["kind"] == "view"
    # The default schema's tables are named without it, as the generated SQL names them.
    assert tables["visits"]["schema"] is None and tables["visits"]["rows"] is None
    assert described["complete"] and described["name"] == "clinic.sqlite"


def test_describe_stops_at_the_limit(clinic):
    described = database_urls.describe(clinic, "clinic", limit=2)
    assert len(described["tables"]) == 2 and not described["complete"]


def test_describe_reads_the_columns_of_the_listed_tables_only(tmp_path, monkeypatch):
    # 300 tables, of which the panel lists 10: reading the columns of all 300 took one statement each.
    with closing(sqlite3.connect(tmp_path / "many.sqlite")) as db:
        for index in range(300):
            db.execute(f"CREATE TABLE t{index:03d} (a INTEGER)")
        db.commit()
    monkeypatch.setenv("MANY_URL", f"sqlite:///{tmp_path / 'many.sqlite'}")
    statements = []
    listener = lambda *args: statements.append(args[2])  # noqa: E731
    sa.event.listen(sa.engine.Engine, "before_cursor_execute", listener)
    try:
        described = database_urls.describe({"many": "MANY_URL"}, "many", limit=10)
    finally:
        sa.event.remove(sa.engine.Engine, "before_cursor_execute", listener)
    assert [t["name"] for t in described["tables"]] == [f"t{index:03d}" for index in range(10)]
    assert not described["complete"] and len(statements) < 40


def test_a_name_that_the_setting_does_not_list_is_refused(clinic):
    with pytest.raises(database_urls.UnknownDatabase):
        database_urls.describe(clinic, "other")
    with pytest.raises(database_urls.UnknownDatabase):
        database_urls.Table(clinic, "other", "visits")


def test_a_file_that_is_no_database_gives_the_drivers_message(tmp_path, monkeypatch):
    (tmp_path / "notes.sqlite").write_text("not a database, but long enough to have a header " * 4)
    monkeypatch.setenv("NOTES_URL", f"sqlite:///{tmp_path / 'notes.sqlite'}")
    with pytest.raises(database_urls.DatabaseError, match="file is not a database"):
        database_urls.describe({"notes": "NOTES_URL"}, "notes")


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        # The panel would read data/clinic.sqlite from the server's folder, and the kernel from the notebook's.
        ("sqlite:///data/clinic.sqlite", "names its file by a relative path"),
        ("sqlite://", "names a database in memory"),
        ("sqlite:///{missing}", "which is not a file"),
    ],
)
def test_a_file_that_the_kernel_would_not_find_is_refused(tmp_path, monkeypatch, url, reason):
    missing = tmp_path / "clinc.sqlite"
    monkeypatch.setenv("FILE_URL", url.format(missing=missing))
    assert reason in database_urls.listing({"file": "FILE_URL"})[0]["error"]
    with pytest.raises(database_urls.DatabaseError, match=reason):
        database_urls.describe({"file": "FILE_URL"}, "file")
    # SQLite creates a file that a URL names and that does not exist.
    assert not missing.exists()


def test_a_driver_that_does_not_load_is_named(monkeypatch):
    from sqlalchemy.dialects.postgresql.psycopg import PGDialect_psycopg

    def no_wrapper():
        raise ImportError("no pq wrapper available")

    monkeypatch.setattr(PGDialect_psycopg, "import_dbapi", staticmethod(no_wrapper))
    monkeypatch.setenv("WAREHOUSE_URL", "postgresql+psycopg://analyst@db.example.org/clinic")
    with pytest.raises(database_urls.DatabaseError, match="does not load in the server's environment: no pq wrapper available"):
        database_urls.describe({"warehouse": "WAREHOUSE_URL"}, "warehouse")


def test_the_password_is_masked_only_where_it_stands_as_itself():
    from sqlalchemy.engine import make_url

    error = Exception('password authentication failed for user "analyst" with s3cret-pw at db')
    assert str(database_urls._problem(error, make_url("postgresql://analyst:s3cret-pw@db/clinic"))) == 'password authentication failed for user "analyst" with *** at db'
    # "pass" is also a part of "password": masking it there would show the password.
    assert str(database_urls._problem(error, make_url("postgresql://analyst:pass@db/clinic"))).startswith("password authentication")


def test_a_table_gives_its_columns_and_its_row_count(clinic):
    table = database_urls.Table(clinic, "clinic", "visits").describe()
    assert table["rows"] == 3 and [c["name"] for c in table["columns"]] == ["patient_id", "week", "crp"]
    assert database_urls.Table(clinic, "clinic", "gone").describe() is None
    assert database_urls.Table(clinic, "clinic", "visits").distinct(["patient_id"]) == 2


def test_a_count_that_takes_too_long_is_left_out(clinic):
    endless = database_urls.Table(clinic, "clinic", "endless")
    table = within(10, endless.describe)
    assert table != "hangs" and table["rows"] is None
    assert within(10, endless.sample, 10) is None


def test_a_server_without_pandas_gives_no_sample(clinic, monkeypatch):
    monkeypatch.setitem(sys.modules, "pandas", None)
    assert database_urls.Table(clinic, "clinic", "visits").sample(10) is None


@pytest.mark.parametrize(
    ("dialect", "schema", "limit", "sql"),
    [
        ("postgresql", None, None, "SELECT * FROM visits"),
        ("postgresql", "sales", 10, "SELECT * FROM sales.visits LIMIT 10"),
        ("mssql", "sales", 10, "SELECT TOP 10 * FROM sales.visits"),
        # Oracle stores visits as VISITS, and a name created in quotes as it was written.
        ("oracle", None, 10, "SELECT * FROM visits FETCH FIRST 10 ROWS ONLY"),
        ("oracle", None, None, "SELECT * FROM visits"),
        ("mysql", None, 10, "SELECT * FROM visits LIMIT 10"),
    ],
)
def test_the_statement_is_in_the_databases_own_sql(dialect, schema, limit, sql):
    from sqlalchemy.dialects import registry

    loaded = registry.load(dialect)()
    stored = database_urls.stored(loaded, "visits")
    assert database_urls.select_sql(loaded, stored, database_urls.stored(loaded, schema), limit) == sql


def test_an_oracle_table_created_in_lower_case_keeps_its_quotes(monkeypatch):
    from sqlalchemy.dialects import oracle

    assert database_urls.stored(oracle.dialect(), "visits") == "VISITS"
    monkeypatch.setenv("ORACLE_URL", "oracle+oracledb://analyst@db.example.org/clinic")
    assert database_urls.Table({"o": "ORACLE_URL"}, "o", "VISITS", "SALES").select() == "SELECT * FROM sales.visits"
    assert database_urls.Table({"o": "ORACLE_URL"}, "o", "visits", "SALES").select() == 'SELECT * FROM sales."visits"'


def test_names_that_need_quotes_get_the_dialects_quotes():
    from sqlalchemy.dialects import mysql, postgresql

    assert database_urls.select_sql(postgresql.dialect(), "Visits 2024", "Sales") == 'SELECT * FROM "Sales"."Visits 2024"'
    assert database_urls.select_sql(mysql.dialect(), "Visits 2024") == "SELECT * FROM `Visits 2024`"


def test_the_code_reads_the_url_from_the_kernels_environment(clinic):
    table = database_urls.Table(clinic, "clinic", "visits")
    code = "\n".join(table.lines(table.select()))
    assert 'os.environ["CLINIC_URL"]' in code and "sqlite:///" not in code
    namespace = {}
    exec(code, namespace)
    assert list(namespace["_frame"]["patient_id"]) == ["P1", "P1", "P2"]


def test_the_review_guard_lets_the_code_run():
    code = "\n".join(database_urls.read_lines("WAREHOUSE_URL", "SELECT * FROM visits"))
    assert not check_code(code).flags


@pytest.fixture
def jp_server_config(jp_server_config, tmp_path_factory, monkeypatch):
    folder = tmp_path_factory.mktemp("databases")
    make_db(folder / "clinic.sqlite")
    monkeypatch.setenv("WHYBOOK_TEST_CLINIC_URL", f"sqlite:///{folder / 'clinic.sqlite'}")
    return {**jp_server_config, "Whybook": {"databases": {"clinic": "WHYBOOK_TEST_CLINIC_URL"}}}


async def test_the_panel_lists_the_databases_of_the_setting(jp_fetch):
    listed = json.loads((await jp_fetch("whybook", "databases")).body)
    assert [(c["name"], c["dialect"], c["error"]) for c in listed["connections"]] == [("clinic", "sqlite", None)]
    response = await jp_fetch("whybook", "databases", "tables", params={"connection": "clinic"})
    assert [t["name"] for t in json.loads(response.body)["tables"]] == ["endless", "sites", "visits"]


async def test_the_panel_reaches_no_database_that_the_setting_does_not_list(jp_fetch):
    with pytest.raises(HTTPClientError) as error:
        await jp_fetch("whybook", "databases", "tables", params={"connection": "other"})
    assert error.value.code == 404


@postgres
def test_postgresql_tables_of_every_schema_and_their_counts(monkeypatch):
    engine = sa.create_engine(POSTGRES)
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP SCHEMA IF EXISTS whybook_sales CASCADE")
        connection.exec_driver_sql("CREATE SCHEMA whybook_sales")
        connection.exec_driver_sql('CREATE TABLE whybook_sales."Orders" (order_id integer, total numeric)')
        connection.exec_driver_sql('INSERT INTO whybook_sales."Orders" VALUES (1, 2.5), (2, 3.5)')
        connection.exec_driver_sql("CREATE VIEW whybook_sales.slow AS SELECT 1 AS x FROM pg_sleep(5)")
        connection.exec_driver_sql("CREATE TABLE whybook_sales.readings (day date, kwh numeric) PARTITION BY RANGE (day)")
        connection.exec_driver_sql("CREATE TABLE whybook_sales.readings_2026 PARTITION OF whybook_sales.readings FOR VALUES FROM ('2026-01-01') TO ('2027-01-01')")
    engine.dispose()
    monkeypatch.setenv("WHYBOOK_TEST_PG_URL", POSTGRES)
    setting = {"pg": "WHYBOOK_TEST_PG_URL"}
    tables = {(t["schema"], t["name"]): t for t in database_urls.describe(setting, "pg")["tables"]}
    assert tables[("whybook_sales", "Orders")]["kind"] == "table" and tables[("whybook_sales", "slow")]["kind"] == "view"
    # The partitioned table, and not each of its partitions.
    assert ("whybook_sales", "readings") in tables and ("whybook_sales", "readings_2026") not in tables
    orders = database_urls.Table(setting, "pg", "Orders", "whybook_sales")
    assert orders.describe()["rows"] == 2
    assert orders.select(10) == 'SELECT * FROM whybook_sales."Orders" LIMIT 10'
    namespace = {}
    exec("\n".join(orders.lines(orders.select())), namespace)
    assert sorted(namespace["_frame"]["order_id"]) == [1, 2]
    # A count of the slow view stops at the time limit, so the drop answers in about a second.
    assert within(10, database_urls.Table(setting, "pg", "slow", "whybook_sales").describe)["rows"] is None


@postgres
def test_postgresql_reads_in_a_read_only_transaction():
    engine = sa.create_engine(POSTGRES)
    try:
        with engine.connect() as connection, database_urls._transaction(connection, 1.0):
            assert connection.exec_driver_sql("SHOW transaction_read_only").scalar_one() == "on"
    finally:
        engine.dispose()
