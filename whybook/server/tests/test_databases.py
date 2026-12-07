"""SQLite files for the Databases panel, and the options for a dropped table, of a SQLite file or of a database of c.Whybook.databases."""

import os
import sqlite3
import threading
from contextlib import closing

import pytest

from whybook.server import databases
from whybook.server.questions.tables import TableDrop, sample_rows, table_options
from whybook.server.questions.marks import plain
from whybook.server.questions.models import InvalidRequest


def make_db(path, tables):
    with closing(sqlite3.connect(path)) as db:
        for name, (columns, rows) in tables.items():
            db.execute(f"CREATE TABLE {databases.quote(name)} ({', '.join(columns)})")
            db.executemany(f"INSERT INTO {databases.quote(name)} VALUES ({', '.join('?' * len(columns))})", rows)
        db.commit()


def test_discover_finds_sqlite_files_and_skips_the_rest(tmp_path):
    (tmp_path / "data" / "deep").mkdir(parents=True)
    make_db(tmp_path / "data" / "clinic.sqlite", {"visits": (["patient_id"], [("P1",)])})
    (tmp_path / "data" / "fake.db").write_text("not a database")
    (tmp_path / ".hidden").mkdir()
    make_db(tmp_path / ".hidden" / "secret.db", {"t": (["a"], [(1,)])})
    found = databases.discover(str(tmp_path))
    assert [d["path"] for d in found["databases"]] == ["data/clinic.sqlite"]
    assert found["complete"]


def test_describe_lists_tables_columns_and_rows(tmp_path):
    make_db(tmp_path / "c.db", {"visits": (["patient_id TEXT", "crp REAL"], [("P1", 1.0), ("P1", 2.0), ("P2", 3.0)]), 'odd "name"': (["x"], [])})
    described = databases.describe(str(tmp_path), "c.db")
    tables = {t["name"]: t for t in described["tables"]}
    assert tables["visits"]["rows"] == 3
    assert [c["name"] for c in tables["visits"]["columns"]] == ["patient_id", "crp"]
    assert tables['odd "name"']["rows"] == 0
    assert databases.distinct(str(tmp_path), "c.db", "visits", ["patient_id"]) == 2


def test_paths_stay_inside_the_root(tmp_path):
    (tmp_path / "root").mkdir()
    make_db(tmp_path / "outside.db", {"t": (["a"], [(1,)])})
    with pytest.raises(databases.OutsideRoot):
        databases.describe(str(tmp_path / "root"), "../outside.db")


def test_connections_are_read_only(tmp_path):
    make_db(tmp_path / "c.db", {"t": (["a"], [(1,)])})
    with closing(databases.connect(str(tmp_path / "c.db"))) as db, pytest.raises(sqlite3.OperationalError):
        db.execute("INSERT INTO t VALUES (2)")


def within(seconds, function, *args):
    """What ``function`` returned or raised, or "hangs" after ``seconds``: in a daemon thread, so that a hang fails the test and the run goes on."""
    found = []

    def call():
        try:
            found.append(function(*args))
        except Exception as error:  # noqa: BLE001  the test reads it
            found.append(error)

    thread = threading.Thread(target=call, daemon=True)
    thread.start()
    thread.join(seconds)
    return found[0] if found else "hangs"


def test_a_fifo_named_like_a_database_is_never_opened(tmp_path):
    # Opening a FIFO waits for a writer, and held a thread of the server until it was killed.
    make_db(tmp_path / "clinic.db", {"t": (["a"], [(1,)])})
    os.mkfifo(tmp_path / "pipe.db")
    found = within(5, databases.discover, str(tmp_path))
    assert found != "hangs" and [d["path"] for d in found["databases"]] == ["clinic.db"]
    assert isinstance(within(5, databases.describe, str(tmp_path), "pipe.db"), ValueError)
    assert isinstance(within(5, databases.distinct, str(tmp_path), "pipe.db", "t", ["a"]), ValueError)


def test_a_view_whose_rows_never_come_gives_no_sample(tmp_path):
    # A drop of this view onto a new notebook held a core of the server until it was killed.
    make_db(tmp_path / "c.db", {"t": (["a"], [(1,)])})
    with closing(sqlite3.connect(tmp_path / "c.db")) as db:
        db.execute("CREATE VIEW endless AS WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT max(x) AS x FROM c")
    assert within(10, sample_rows, str(tmp_path), "c.db", "endless") is None
    assert list(within(10, sample_rows, str(tmp_path), "c.db", "t")["a"]) == [1]


@pytest.mark.demo
def test_a_table_loads_and_joins_per_patient(demo, tmp_path):
    rows = [("P001", 1, 2.0), ("P001", 5, 4.0), ("P002", 2, 3.0)]
    make_db(tmp_path / "clinic.sqlite", {"visits": (["patient_id TEXT", "week INTEGER", "crp REAL"], rows)})
    body = {
        "source": {"kind": "table", "path": "clinic.sqlite", "kernel_path": str(tmp_path / "clinic.sqlite"), "table": "visits"},
        "target": {"cell": demo.cell("lmm")},
        "cells": demo.cells_json(),
        "context": demo.context(),
    }
    result = table_options(TableDrop.from_json(body), str(tmp_path))
    texts = [plain(option["text"]) for option in result["options"]]
    assert "Load visits as visits" in texts
    join = next(o for o in result["options"] if plain(o["text"]).startswith("Join"))
    # Two visits for P001: the join averages them first, and leaves week out.
    assert plain(join["text"]) == "Join the per-patient_id means of visits to model_data"
    for option in result["options"]:
        if option["code"]:
            demo.run(option["code"])
    joined = demo.shell.user_ns["model_data_visits"]
    assert len(joined) == len(demo.shell.user_ns["model_data"])
    assert joined.loc[joined["patient_id"] == "P001", "crp"].iloc[0] == 3.0
    assert "week_y" not in joined.columns


def drop_body(source, demo=None):
    return {
        "source": {"kind": "table", **source},
        "target": {"cell": demo.cell("lmm")} if demo else None,
        "cells": demo.cells_json() if demo else [],
        "context": demo.context() if demo else {},
    }


def test_a_table_needs_either_a_file_or_a_database():
    with pytest.raises(InvalidRequest):
        TableDrop.from_json(drop_body({"table": "visits"}))
    with pytest.raises(InvalidRequest):
        TableDrop.from_json(drop_body({"table": "visits", "path": "c.db", "connection": "clinic"}))


def test_a_count_that_takes_too_long_offers_a_sample_first(tmp_path):
    make_db(tmp_path / "c.db", {"t": (["a"], [(1,)])})
    with closing(sqlite3.connect(tmp_path / "c.db")) as db:
        db.execute("CREATE VIEW endless AS WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT max(x) AS x FROM c")
    result = within(10, table_options, TableDrop.from_json(drop_body({"path": "c.db", "table": "endless"})), str(tmp_path))
    first = result["options"][0]
    assert plain(first["text"]) == "Load the first 10,000 rows of endless"
    assert first["effect"] == "Too many rows to count quickly: a sample first"


def test_a_database_that_the_server_does_not_list_gives_a_note():
    result = table_options(TableDrop.from_json(drop_body({"connection": "warehouse", "table": "visits"})), None, {})
    assert result["options"] == []
    assert result["note"] == "Cannot read warehouse: the server lists no database named 'warehouse'"


@pytest.mark.demo
def test_a_table_of_a_database_on_a_server_loads_and_joins_per_patient(demo, tmp_path, monkeypatch):
    pytest.importorskip("sqlalchemy")
    rows = [("P001", 1, 2.0), ("P001", 5, 4.0), ("P002", 2, 3.0)]
    make_db(tmp_path / "clinic.sqlite", {"visits": (["patient_id TEXT", "week INTEGER", "crp REAL"], rows)})
    monkeypatch.setenv("CLINIC_URL", f"sqlite:///{tmp_path / 'clinic.sqlite'}")
    drop = TableDrop.from_json(drop_body({"connection": "clinic", "table": "visits"}, demo))
    result = table_options(drop, None, {"clinic": "CLINIC_URL"})
    texts = [plain(option["text"]) for option in result["options"]]
    assert result["title"] == "visits (clinic) onto [5]"
    assert "Load visits as visits" in texts
    assert "Join the per-patient_id means of visits to model_data" in texts
    for option in result["options"]:
        if option["code"]:
            # The notebook names the variable: the URL stays in the environment.
            assert 'os.environ["CLINIC_URL"]' in option["code"] and "sqlite:///" not in option["code"]
            demo.run(option["code"])
    joined = demo.shell.user_ns["model_data_visits"]
    assert joined.loc[joined["patient_id"] == "P001", "crp"].iloc[0] == 3.0


@pytest.mark.demo
def test_a_join_whose_rows_per_key_are_not_known_stops_where_the_key_repeats(demo, tmp_path, monkeypatch):
    # A database that takes no time limit, such as SQL Server, gives no count of distinct keys.
    monkeypatch.setattr(databases, "distinct", lambda *args, **kwargs: None)
    rows = [("P001", 1, 2.0), ("P001", 5, 4.0), ("P002", 2, 3.0)]
    make_db(tmp_path / "clinic.sqlite", {"visits": (["patient_id TEXT", "week INTEGER", "crp REAL"], rows)})
    drop = TableDrop.from_json(drop_body({"path": "clinic.sqlite", "kernel_path": str(tmp_path / "clinic.sqlite"), "table": "visits"}, demo))
    join = next(o for o in table_options(drop, str(tmp_path))["options"] if plain(o["text"]).startswith("Join"))
    assert join["effect"] == "Left join on the shared key; stops if patient_id repeats in visits"
    # Two visits of P001 would repeat its rows of model_data: the cell raises in place of a wrong frame.
    with pytest.raises(Exception, match="not a many-to-one merge"):
        demo.run(join["code"])
