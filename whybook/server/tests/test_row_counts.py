"""The counts of rows of whybook/server/kernel_code/row_counts.py, run as the view runs it.

An in-process IPython shell gets the program, then runs small cells, and the
tests read the steps that it kept of each cell and what the cell shows with
the program and without it.
"""

import ast
import builtins
import re

import pytest

from .kernel_call import run as run_program

SETUP = """
import warnings
import numpy as np
import pandas as pd
a = pd.DataFrame({"k": [1, 2, 3, 4], "v": [1.0, 2.0, 3.0, None]})
b = pd.DataFrame({"k": [1, 1, 2, 9], "w": [5, 6, 7, 8]})
"""


@pytest.fixture
def shell():
    from IPython.core.interactiveshell import InteractiveShell
    from traitlets.config import Config

    # History in memory, as for the demo's shell: the file is the user's.
    config = Config()
    config.HistoryManager.hist_file = ":memory:"
    shell = InteractiveShell.instance(config=config)
    before = set(shell.user_ns)
    shell.run_cell(SETUP)
    run_program(shell, "row_counts", {})
    yield shell
    run_program(shell, "row_counts", {"uninstall": True})
    for name in set(shell.user_ns) - before:
        del shell.user_ns[name]


def steps(shell, code):
    """The steps that changed the rows in a cell that ran without an error, without their places."""
    result = shell.run_cell(code, cell_id="cell")
    assert result.success, result.error_in_exec or result.error_before_exec
    state = shell._whybook_row_counts
    assert state["error"] is None
    return [{key: value for key, value in step.items() if key != "end"} for step in state["cells"]["cell"]["steps"]]


def kinds(shell, code):
    return [(step["kind"], step["rows"], step["out"]) for step in steps(shell, code)]


# What a step did to the rows.


def test_a_join_that_repeats_some_rows_counts_them_and_their_copies(shell):
    assert steps(shell, "m = a.merge(b, on='k', how='left')") == [
        {"kind": "repeated", "frame": "a", "rows": 4, "out": 5, "followed": 4, "gone": 0, "repeated": 1, "fewest": 2, "most": 2}
    ]


def test_a_join_that_loses_rows_counts_the_ones_that_are_gone(shell):
    assert steps(shell, "m = a.merge(b.query('w > 5'), on='k')")[0] == {
        "kind": "lost",
        "frame": "a",
        "rows": 4,
        "out": 2,
        "followed": 4,
        "gone": 2,
        "repeated": 0,
    }


def test_a_join_that_repeats_as_many_rows_as_it_loses_counts(shell):
    # Three rows of c have the key 1, one has 2, and none has 3 or 4.
    code = "c = pd.DataFrame({'k': [1, 1, 1, 2], 'w': [5, 6, 7, 8]})\nm = a.merge(c, on='k')"
    assert steps(shell, code) == [
        {"kind": "repeated", "frame": "a", "rows": 4, "out": 4, "followed": 4, "gone": 2, "repeated": 1, "fewest": 3, "most": 3}
    ]


@pytest.mark.parametrize(
    "code",
    ["m = a.merge(a.rename(columns={'v': 'u'}).fillna(0), on='k', how='left')", "m = pd.concat([a, b], axis=1)", "m = a.combine_first(b)", "m = a.assign(w=b['w'])"],
)
def test_tables_side_by_side_with_every_row_once_do_not_count(shell, code):
    assert [step for step in steps(shell, code) if step["kind"] != "fewer"] == []


def test_a_left_join_counts_the_rows_that_find_no_partner(shell):
    assert steps(shell, "m = a.merge(b[1:], on='k', how='left')") == [
        {"kind": "unmatched", "frame": "a", "rows": 4, "out": 4, "followed": 4, "gone": 0, "repeated": 0, "added": 1, "empty": 2}
    ]


def test_a_column_of_both_tables_counts_as_no_added_one(shell):
    # v comes back as v_x, which has values in every row, and v_y.
    code = "c = b[1:].assign(v=1.0)\nm = a.merge(c, on='k', how='left')"
    assert steps(shell, code)[-1]["empty"] == 2


def test_a_left_join_of_polars_counts_the_rows_that_find_no_partner(shell):
    pytest.importorskip("polars")
    code = "import polars as pl\np, q = pl.DataFrame({'k': [1, 2, 3], 'v': [1, 2, 3]}), pl.DataFrame({'k': [1, 7], 'w': [5, 6]})\nm = p.join(q, on='k', how='left')"
    assert [(step["kind"], step["empty"]) for step in steps(shell, code)] == [("unmatched", 2)]


def test_a_join_of_polars_counts_as_a_merge_of_pandas_does(shell):
    pytest.importorskip("polars")
    code = "import polars as pl\nm = pl.from_pandas(a).join(pl.from_pandas(b), on='k', how='left')"
    assert kinds(shell, code) == [("repeated", 4, 5)]


def test_a_function_of_the_notebook_counts_as_one_step(shell):
    assert kinds(shell, "def both(x, y):\n    return x.merge(y, on='k', how='left')\nm = both(a, b)") == [("repeated", 4, 5)]


def test_an_index_that_leaves_no_row_counts(shell):
    assert steps(shell, "m = a[a.v > 100]") == [{"kind": "none", "frame": "a", "rows": 4, "out": 0}]


def test_an_index_that_leaves_rows_does_not_count(shell):
    assert steps(shell, "m = a[a.v > 2]") == []


def test_a_call_on_one_table_that_leaves_out_rows_counts_them(shell):
    assert steps(shell, "m = a.dropna()") == [{"kind": "fewer", "frame": "a", "rows": 4, "out": 3, "followed": 4, "gone": 1, "repeated": 0}]


@pytest.mark.parametrize(
    "code",
    [
        "m = pd.concat([a, a, a])",
        "m = a.assign(z=1).melt(id_vars='k')",
        "m = a.sort_values('v')",
        "m = pd.DataFrame(np.random.default_rng(0).random((50, 3)), columns=list('xyz')).corr()",
        "m = a[['v']].describe()",
        "m = b.groupby('k', as_index=False).sum()",
        "def by_key(x):\n    return x.groupby('k', as_index=False).agg(n=('w', 'size'))\nm = by_key(b)",
    ],
    ids=["tables below each other", "melt", "order", "correlations", "summary", "groups", "a function that groups"],
)
def test_other_rows_than_the_tables_own_do_not_count(shell, code):
    assert steps(shell, code) == []


def test_a_large_table_is_followed_by_a_sample(shell):
    """The rows that the join loses are every other row, so a sample of every 40th row would miss them."""
    shell.run_cell("left = pd.DataFrame({'i': range(200_000)})\nright = pd.DataFrame({'i': range(0, 200_000, 2)})")
    [step] = steps(shell, "m = left.merge(right, on='i')")
    assert (step["kind"], step["rows"], step["out"], step["followed"]) == ("lost", 200_000, 100_000, 5_000)
    assert 0.45 < step["gone"] / step["followed"] < 0.55


def test_a_join_that_loses_few_rows_of_a_large_table_counts_them(shell):
    shell.run_cell("left = pd.DataFrame({'i': range(200_000)})")
    [step] = steps(shell, "m = left.merge(left[left.i != 77], on='i')")
    assert (step["kind"], step["gone"], step["followed"]) == ("lost", 1, 200_000)


def test_a_join_that_keeps_a_few_rows_of_a_large_table_counts_them(shell):
    """No row of the sample is among the 9 rows that are left."""
    shell.run_cell("left = pd.DataFrame({'i': range(200_000)})\nfew = pd.DataFrame({'i': [*range(9), 0]})")
    [step] = steps(shell, "m = left.merge(few, on='i')")
    assert (step["kind"], step["out"], step["followed"], step["gone"], step["repeated"]) == ("lost", 10, 200_000, 199_991, 1)


def test_a_step_that_gives_other_values_than_a_large_table_does_not_count(shell):
    shell.run_cell("left = pd.DataFrame({'i': range(200_000)})")
    assert steps(shell, "m = left.pipe(lambda d: -d[:9] - 1)") == []


def test_the_sample_leaves_the_random_numbers_of_the_notebook_as_they_are(shell):
    shell.run_cell("left = pd.DataFrame({'i': range(200_000)})\nnp.random.seed(1)\nfirst = np.random.random()")
    steps(shell, "np.random.seed(1)\nm = left.merge(left[left.i > 9], on='i')\nsecond = np.random.random()")
    assert shell.user_ns["first"] == shell.user_ns["second"]


def test_a_column_of_lists_does_not_stop_the_count(shell):
    assert kinds(shell, "m = a.assign(items=[[1], [2], [3], [4]]).merge(b, on='k', how='left')") == [("repeated", 4, 5)]


# Where and when the steps count.


def test_each_step_of_a_chain_has_its_place(shell):
    shell.run_cell("m = (a\n    .merge(b, on='k', how='left')\n    .query('v > 100'))", cell_id="cell")
    kept = shell._whybook_row_counts["cells"]["cell"]["steps"]
    assert [(step["kind"], step["end"]) for step in kept] == [("repeated", [2, 33]), ("none", [3, 21])]


def test_a_loop_gives_the_pass_of_the_step(shell):
    assert steps(shell, "for low in (0, 1, 100):\n    m = a[a.v > low]") == [{"kind": "none", "frame": "a", "rows": 4, "out": 0, "pass": 3}]


def test_a_pass_that_leaves_no_row_counts_more_than_one_with_fewer(shell):
    assert kinds(shell, "for low in (0, 1, 100):\n    m = a.query(f'v > {low}')") == [("none", 4, 0)]


def test_a_loop_compares_the_rows_of_its_first_passes_only(shell):
    """A comparison takes longer than a small join, so a loop of many joins would take twice as long."""
    shell.run_cell("once = a.assign(w=1)[['k', 'w']]")
    assert kinds(shell, "for i in range(8):\n    m = a.merge(b if i > 5 else once, on='k', how='left')") == []


def test_a_loop_counts_after_the_traceback_of_another_cell(shell, monkeypatch):
    """The traceback sets the parent of the one Load that Python makes for all code: a node of the file of the error, here a deep one."""
    load = ast.parse("a").body[0].value.ctx
    monkeypatch.setattr(load, "parent", ast.parse(" + ".join(["a"] * 900)), raising=False)
    assert kinds(shell, "for low in (0, 100):\n    m = a[a.v > low]") == [("none", 4, 0)]


def test_a_step_that_raises_does_not_mix_with_the_next(shell):
    code = "try:\n    m = a.merge(5, on='k')\nexcept Exception:\n    pass\nn = a.merge(b, on='k', how='left')"
    assert kinds(shell, code) == [("repeated", 4, 5)]


def test_another_execution_of_the_cell_replaces_its_steps(shell):
    assert len(steps(shell, "m = a[a.v > 100]")) == 1
    assert steps(shell, "m = a[a.v > 0]") == []


def test_a_silent_request_keeps_no_steps(shell):
    shell.run_cell("m = a[a.v > 100]", silent=True)
    assert shell._whybook_row_counts["cells"] == {}


# The cell runs as it is written.


def shown(shell, capsys, code):
    """What a cell prints, with its warnings and its traceback, without the numbers that change between executions."""
    shell.run_cell(code)
    text = "\n".join(capsys.readouterr())
    return re.sub(r"0x[0-9a-f]+|<ipython-input-\d+-\w+>|ipykernel_\d+/\d+|(?:Out|In|Cell In) ?\[\d+\]", "#", text)


@pytest.mark.parametrize(
    "code",
    [
        "warnings.simplefilter('always')\ndf = a.copy()\ndf['v'].fillna(0, inplace=True)\nprint(df)",
        "m = (a[a.k > 1]\n    .merge(b, on='nope')\n    .query('v > 1'))",
        "for i in range(3):\n    y = 1 / (2 - i)",
        "low = 2\nprint(len(a.query('k > @low')))",
        "rows: list[int] = [1]\nrows[0] += 1\nprint(rows, a.merge(b, on='k').shape)",
        "%%capture out\nprint(a)",
        "x = (",
    ],
    ids=["warning", "traceback of a chain", "traceback of a loop", "local name", "annotation", "magic", "syntax error"],
)
def test_a_cell_shows_the_same_with_the_counts(shell, capsys, code):
    counted = shown(shell, capsys, code)
    run_program(shell, "row_counts", {"uninstall": True})
    assert counted == shown(shell, capsys, code)


def test_the_notebook_and_the_builtins_get_no_name(shell):
    names = set(shell.user_ns)
    steps(shell, "m = a.merge(b, on='k')")
    assert {name for name in set(shell.user_ns) - names if not name.startswith("_i")} <= {"m"}
    assert [name for name in dir(builtins) if "whybook" in name] == []


def test_a_second_install_keeps_the_steps(shell):
    steps(shell, "m = a[a.v > 100]")
    run_program(shell, "row_counts", {})
    assert len(shell.ast_transformers) == 1
    assert len(shell._whybook_row_counts["cells"]["cell"]["steps"]) == 1


def test_the_values_of_a_table_are_not_kept(shell):
    shell.run_cell("secret = pd.DataFrame({'name': ['Ada', 'Ada'], 'k': [1, 2]})")
    steps(shell, "m = secret.merge(b, on='k')")
    assert "Ada" not in str(shell._whybook_row_counts["cells"]["cell"])


# The steps in the analysis of a cell.


def rows_of(shell, code, cell_id="cell", ran=None):
    """The steps that the analysis lists for a cell with ``code``, after the cell ran with that code, or with ``ran``."""
    shell.run_cell(ran or code, cell_id="cell")
    return run_program(shell, "analyze_cells", {"cells": [{"id": cell_id, "source": code}]})["cells"][cell_id].get("rows")


def test_the_analysis_gives_a_step_the_place_of_its_call(shell):
    code = "\nm = (a\n    .merge(b, on='k', how='left'))"
    [step] = rows_of(shell, code)
    assert (step["line"], step["col"], step["code"], step["kind"]) == (3, 5, "merge", "repeated")
    listed = run_program(shell, "analyze_cells", {"cells": [{"id": "cell", "source": code}]})["cells"]["cell"]
    how = next(decision for decision in listed["decisions"] if decision["name"] == "how")
    assert [(call["line"], call["col"]) for call in how["calls"]] == [(3, 5)]


def test_the_analysis_names_an_index_by_its_code(shell):
    assert [step["code"] for step in rows_of(shell, "m = a[a.v > 100]")] == ["a[a.v > 100]"]


def test_the_analysis_lists_no_steps_of_other_code(shell):
    assert rows_of(shell, "m = a[a.v > 99]", ran="m = a[a.v > 100]") is None


def test_the_analysis_finds_the_steps_by_the_code_where_the_cell_had_no_id(shell):
    shell.run_cell("m = a[a.v > 100]")
    listed = run_program(shell, "analyze_cells", {"cells": [{"id": "other", "source": "m = a[a.v > 100]"}]})
    assert len(listed["cells"]["other"]["rows"]) == 1
