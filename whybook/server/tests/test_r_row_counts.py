"""The counts of rows of whybook/server/kernel_code/r/row_counts.R, in an R kernel as the view runs them.

The kernel gets the program, then runs small cells, and the tests read the
steps that the analysis lists for each cell, and what a cell shows with the
program and without it. The tests skip without an R kernelspec, and those of
a package skip where R does not have it.
"""

from __future__ import annotations

import json
import queue
import re

import pytest
from jupyter_client.manager import start_new_kernel

from .test_r_analysis import MIME, R_KERNEL, Kernel, call

pytestmark = pytest.mark.skipif(R_KERNEL is None, reason="no R kernelspec: TESTING.md has the commands for xeus-r")

SETUP = """a <- data.frame(k = c(1, 2, 3, 4), v = c(1, 2, 3, NA))
b <- data.frame(k = c(1, 1, 2, 9), w = c(5, 6, 7, 8))
"""


@pytest.fixture(scope="module")
def kernel(tmp_path_factory):
    folder = tmp_path_factory.mktemp("r-rows")
    manager, client = start_new_kernel(kernel_name=R_KERNEL, cwd=str(folder))
    try:
        yield Kernel(client, folder)
    finally:
        client.stop_channels()
        manager.shutdown_kernel(now=True)


@pytest.fixture
def r(kernel):
    """The kernel with the counter, and with the tables a and b alone."""
    kernel.run("rm(list = ls(all.names = TRUE), envir = globalenv())")
    install(kernel)
    kernel.run(SETUP)
    return kernel


def install(kernel, **args) -> dict:
    results, errors = kernel.execute(call("row_counts", args), silent=True)
    assert errors == []
    assert "error" not in results[0], results[0].get("error")
    return results[0]


def last_error(kernel) -> str | None:
    """The last error of the counter, which never reaches the cell."""
    code = f"""local({{
  silent <- ".whybook_"
  kept <- get("kept", envir = environment(asNamespace("evaluate")$parse_all.character))
  error <- if (is.null(kept$error)) NA else kept$error
  kept$error <- NULL
  IRdisplay::publish_mimebundle(list("{MIME}" = list(error = error)))
}})"""
    results, errors = kernel.execute(code)
    assert errors == []
    return results[0].get("error")


def steps(kernel, code: str) -> list[dict]:
    """The steps that the analysis lists for a cell that ran without an error, without their places."""
    kernel.run(code)
    assert last_error(kernel) is None
    return [{key: value for key, value in step.items() if key not in ("line", "col")} for step in kernel.one(code).get("rows", [])]


def kinds(kernel, code: str) -> list[tuple]:
    return [(step["code"], step["kind"], step["rows"], step["out"]) for step in steps(kernel, code)]


def needs(kernel, *packages: str) -> None:
    """Skip the test where R lacks a package, or attach them all."""
    for package in packages:
        results, _ = kernel.execute(f'IRdisplay::publish_mimebundle(list("{MIME}" = list(has = requireNamespace("{package}", quietly = TRUE))))')
        if not results[0]["has"]:
            pytest.skip(f"R has no {package}")
        kernel.run(f"suppressPackageStartupMessages(library({package}))")


# What a step did to the rows.


def test_a_join_that_repeats_some_rows_counts_them_and_their_copies(r):
    assert steps(r, "m <- merge(a, b, by = 'k', all.x = TRUE)") == [
        {"code": "merge", "kind": "repeated", "frame": "a", "rows": 4, "out": 5, "followed": 4, "gone": 0, "repeated": 1, "fewest": 2, "most": 2}
    ]


def test_a_join_that_loses_rows_counts_the_ones_that_are_gone(r):
    r.run("one <- b[b$w > 5, ]")
    assert steps(r, "m <- merge(a, one, by = 'k')") == [{"code": "merge", "kind": "lost", "frame": "a", "rows": 4, "out": 2, "followed": 4, "gone": 2, "repeated": 0}]


def test_a_join_that_repeats_as_many_rows_as_it_loses_counts(r):
    # Three rows of c have the key 1, one has 2, and none has 3 or 4.
    r.run("c <- data.frame(k = c(1, 1, 1, 2), w = 5:8)")
    assert steps(r, "m <- merge(a, c, by = 'k')") == [
        {"code": "merge", "kind": "repeated", "frame": "a", "rows": 4, "out": 4, "followed": 4, "gone": 2, "repeated": 1, "fewest": 3, "most": 3}
    ]


@pytest.mark.parametrize("partner", ["one", "b[b$w > 5, ]"], ids=["a variable", "an index"])
def test_a_left_join_counts_the_rows_that_find_no_partner(r, partner):
    r.run("one <- b[b$w > 5, ]")
    assert steps(r, f"m <- merge(a, {partner}, by = 'k', all.x = TRUE)") == [
        {"code": "merge", "kind": "unmatched", "frame": "a", "rows": 4, "out": 4, "followed": 4, "gone": 0, "repeated": 0, "added": 1, "empty": 2}
    ]


def test_a_call_on_one_table_that_leaves_out_rows_counts_them(r):
    assert steps(r, "m <- na.omit(a)") == [{"code": "na.omit", "kind": "fewer", "frame": "a", "rows": 4, "out": 3, "followed": 4, "gone": 1, "repeated": 0}]


def test_an_index_that_leaves_no_row_counts(r):
    assert steps(r, "m <- a[a$k > 100, ]") == [{"code": "a[a$k > 100, ]", "kind": "none", "frame": "a", "rows": 4, "out": 0}]


def test_an_index_that_leaves_rows_does_not_count(r):
    assert steps(r, "m <- a[a$k > 2, ]") == []


@pytest.mark.parametrize(
    "code",
    [
        "m <- rbind(a, a, a)",
        "m <- a[order(-a$k), ]",
        "m <- cbind(a, z = b$w)",
        "m <- transform(a, z = c(1, NA, NA, 2)[k], u = mean(1))",
        "m <- aggregate(w ~ k, data = b, FUN = sum)",
        "m <- stack(a)",
        "m <- summary(a)",
        "m <- a |> split(a$k) |> lapply(nrow)",
        "both <- function(x, y) x$k\nm <- both(a, b)",
    ],
    ids=["tables below each other", "order", "columns side by side", "a computed column", "groups", "long form", "summary", "a list of tables", "no table"],
)
def test_other_rows_than_the_tables_own_do_not_count(r, code):
    assert steps(r, code) == []


def test_a_large_table_is_followed_by_a_sample(r):
    r.run("left <- data.frame(i = 1:200000); right <- data.frame(i = seq(1, 200000, by = 2))")
    [step] = steps(r, "m <- merge(left, right, by = 'i')")
    assert (step["kind"], step["rows"], step["out"]) == ("lost", 200_000, 100_000)
    assert 4_900 < step["followed"] <= 5_000
    assert 0.45 < step["gone"] / step["followed"] < 0.55


def test_a_join_that_keeps_a_few_rows_of_a_large_table_counts_them(r):
    """No row of the sample is among the 9 rows that are left."""
    r.run("left <- data.frame(i = 1:200000); few <- data.frame(i = c(1:9, 1L))")
    [step] = steps(r, "m <- merge(left, few, by = 'i')")
    assert (step["kind"], step["out"], step["followed"], step["gone"], step["repeated"]) == ("lost", 10, 200_000, 199_991, 1)


@pytest.mark.parametrize(("left", "right"), [("1:4", "c(1, 1, 2)"), ("factor(1:4)", "c('1', '1', '2')")], ids=["whole numbers and decimals", "a factor and text"])
def test_a_join_of_two_types_of_key_counts(r, left, right):
    r.run(f"d <- data.frame(k = {left}, v = 1); e <- data.frame(k = {right})")
    assert kinds(r, "m <- merge(d, e, by = 'k')") == [("merge", "lost", 4, 3)]


def test_the_count_leaves_the_random_numbers_of_the_notebook_as_they_are(r):
    r.run("left <- data.frame(i = 1:200000); few <- data.frame(i = 1:9); set.seed(1); first <- runif(1)")
    assert kinds(r, "set.seed(1); m <- merge(left, few); same <- identical(first, runif(1))") == [("merge", "lost", 200_000, 9)]
    r.run("stopifnot(same)")


def test_a_column_of_lists_does_not_stop_the_count(r):
    r.run("a$items <- list(1, 2:3, 4, 5)")
    assert kinds(r, "m <- merge(a, b, by = 'k', all.x = TRUE)") == [("merge", "repeated", 4, 5)]


# Which code is a step.


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("m <- a |> merge(b, by = 'k', all.x = TRUE) |> subset(v > 100)", [("merge", "repeated", 4, 5), ("subset", "none", 5, 0)]),
        ("m <- subset(merge(a, b, by = 'k', all.x = TRUE), v > 100)", [("subset", "none", 5, 0), ("merge", "repeated", 4, 5)]),
        ("m <- b |> merge(x = a, y = _, by = 'k', all.x = TRUE)", [("merge", "repeated", 4, 5)]),
        ("m <- base::merge(a, b, by = 'k', all.x = TRUE)", [("merge", "repeated", 4, 5)]),
        ("merge(a, b, by = 'k', all.x = TRUE) -> m", [("merge", "repeated", 4, 5)]),
        ("m = if (TRUE) merge(a, b, by = 'k', all.x = TRUE) else a", [("merge", "repeated", 4, 5)]),
        ("n <- nrow(merge(a, b, by = 'k', all.x = TRUE))", [("merge", "repeated", 4, 5)]),
        ("both <- function(x, y) merge(x, y, by = 'k', all.x = TRUE)\nm <- both(a, b)", [("both", "repeated", 4, 5)]),
        ("both <- function(x, y) merge(x, y, by = 'k', all.x = TRUE)\nm <- a |> both(b) |> subset(v > 100)", [("subset", "none", 5, 0)]),
        ("merge(a, b, by = 'k', all.x = TRUE)", []),
    ],
    ids=["pipe", "nested", "placeholder", "package", "right assignment", "condition", "in a call", "own function", "after an own function", "a value that is shown"],
)
def test_the_steps_of_a_cell(r, code, expected):
    assert kinds(r, code) == expected


def test_a_step_in_the_body_of_a_function_does_not_count(r):
    assert steps(r, "count <- function() { m <- merge(a, b, by = 'k'); nrow(m) }\nn <- count()") == []


def test_a_table_that_the_cell_replaces_counts_as_it_was(r):
    r.run("clean <- function(d) d[0, ]")
    assert kinds(r, "a <- clean(a)") == [("clean", "none", 4, 0)]


def test_an_assignment_that_fails_leaves_no_step(r):
    r.run("m <- a[0, ]; clean <- function(d) stop('no')")
    r.execute("m <- clean(a)")
    assert "rows" not in r.one("m <- clean(a)")


def test_the_joins_and_the_filters_of_dplyr_count(r):
    needs(r, "dplyr")
    assert kinds(r, "m <- a |> left_join(b, by = 'k') |> filter(v > 100)") == [("left_join", "repeated", 4, 5), ("filter", "none", 5, 0)]


def test_the_steps_of_a_magrittr_pipe_count(r):
    needs(r, "dplyr", "magrittr")
    code = "m <- a %>% dplyr::left_join(b %>% distinct(k, .keep_all = TRUE), by = 'k') %>% na.omit"
    assert kinds(r, code) == [("left_join", "unmatched", 4, 4), ("distinct", "fewer", 4, 3), ("na.omit", "fewer", 4, 2)]


def test_the_rows_of_a_join_of_data_table_are_those_of_the_table_in_the_brackets(r):
    needs(r, "data.table")
    r.run("d <- as.data.table(a); e <- as.data.table(b)")
    assert [(step["frame"], step["kind"], step["rows"], step["out"]) for step in steps(r, "m <- e[d, on = 'k', nomatch = NULL]")] == [("d", "lost", 4, 3)]


# Where and when the steps count.


def test_the_analysis_gives_a_step_the_place_of_its_call(r):
    code = "\nm <- a |>\n\tmerge(b, by = 'k', all.x = TRUE)"
    r.run(code)
    listed = r.one(code)
    assert [(step["line"], step["col"]) for step in listed["rows"]] == [(3, 1)]
    joined = next(decision for decision in listed["decisions"] if decision["name"] == "all.x")
    assert [(place["line"], place["col"]) for place in joined["calls"]] == [(3, 1)]


def test_the_code_of_a_step_is_read_after_a_character_of_several_bytes(r):
    code = "group <- '\N{GREATER-THAN OR EQUAL TO}85'; m <- merge(a, b[b$w > 5, ], by = 'k', all.x = TRUE)"
    r.run(code)
    assert last_error(r) is None
    assert [(step["kind"], step["col"]) for step in r.one(code)["rows"]] == [("unmatched", code.encode().index(b"merge"))]


def test_a_loop_gives_the_pass_of_the_step(r):
    assert steps(r, "for (low in c(1, 2, 100)) {\n  m <- subset(a, k > low)\n}") == [{"code": "subset", "kind": "none", "frame": "a", "rows": 4, "out": 0, "pass": 3}]


def test_a_loop_compares_the_rows_of_its_first_passes_only(r):
    r.run("once <- data.frame(k = a$k, w = 1)")
    assert steps(r, "for (i in 1:8) m <- merge(a, if (i > 5) b else once, by = 'k', all.x = TRUE)") == []


def test_another_execution_of_the_cell_replaces_its_steps(r):
    r.run("low <- 100")
    assert len(steps(r, "m <- a[a$k > low, ]")) == 1
    r.run("low <- 0")
    assert steps(r, "m <- a[a$k > low, ]") == []


def test_the_analysis_lists_no_steps_of_other_code(r):
    r.run("m <- a[a$k > 100, ]")
    assert "rows" not in r.one("m <- a[a$k > 99, ]")


def test_a_silent_request_keeps_no_steps(r):
    r.execute("silent_m <- a[a$k > 100, ]", silent=True)
    assert "rows" not in r.one("silent_m <- a[a$k > 100, ]")


def test_a_cell_that_fails_keeps_the_steps_before_the_error(r):
    code = "m <- merge(a, b, by = 'k', all.x = TRUE)\nstop('no')"
    r.execute(code)
    assert [step["kind"] for step in r.one(code)["rows"]] == ["repeated"]


# The cell runs as it is written.


def shown(kernel, code: str) -> list:
    """What a cell shows: its text, its values, and its errors with their tracebacks."""
    msg_id, found = kernel.client.execute(code, store_history=False), []
    while True:
        try:
            msg = kernel.client.get_iopub_msg(timeout=120)
        except queue.Empty:
            raise AssertionError("the R kernel did not answer in 120 s") from None
        if msg["parent_header"].get("msg_id") != msg_id:
            continue
        kind, content = msg["msg_type"], msg["content"]
        if kind == "status" and content["execution_state"] == "idle":
            return found
        if kind not in ("status", "execute_input"):
            content.pop("execution_count", None)
            found.append((kind, re.sub(r"bytecode: 0x\w+", "", json.dumps(content))))


@pytest.mark.parametrize(
    "code",
    [
        "odd <- function(d) { warning('odd rows'); d }\nm <- a |> subset(k > 1) |> odd()",
        "last <- function(d) stop('no rows')\nm <- a |> subset(k > 1) |> last()",
        "m <- a |> merge(b, by = 'nope') |> subset(k > 1)",
        "m <- base::no_such(a)",
        "m <- nopackage::merge(a, b)",
        "fit <- a |> subset(k < 4) |> lm(v ~ k, data = _)\nfit",
        "m <- merge(a, b)\n.Last.value",
        "m <- merge(a, b)\nsearch()",
        "for (i in 1:3) {\n  if (i == 2) next\n  m <- merge(a, b)\n  print(nrow(m))\n}",
        "a |> subset(k > 1)",
        "x <- (",
    ],
    ids=["warning", "traceback of a pipe", "error in a pipe", "no such function", "no such package", "a call that is kept", "last value", "search path", "loop", "a value", "syntax error"],
)
def test_a_cell_shows_the_same_with_the_counts(r, code):
    counted = shown(r, code)
    install(r, uninstall=True)
    assert counted == shown(r, code)


def test_the_notebooks_own_names_do_not_reach_the_counter(r):
    code = "c <- function(...) stop('mine'); unique <- match <- lapply <- c\nm <- merge(a, b, by = 'k', all.x = TRUE)\nrm(c, unique, match, lapply)"
    assert kinds(r, code) == [("merge", "repeated", 4, 5)]


def test_the_notebook_and_the_search_path_get_no_name(r):
    assert len(steps(r, "before <- c(ls(all.names = TRUE), search())\nm <- merge(a, b)\nafter <- c(ls(all.names = TRUE), search())")) == 1
    r.run("stopifnot(setequal(after, c(before, 'before', 'm')))")


def test_a_second_install_keeps_the_steps(r):
    steps(r, "m <- a[a$k > 100, ]")
    assert install(r) == {"version": 1, "on": True}
    assert len(r.one("m <- a[a$k > 100, ]")["rows"]) == 1


def test_the_values_of_a_table_are_not_kept(r):
    r.run("secret <- data.frame(name = c('Ada', 'Ada'), k = c(1, 2))")
    assert "Ada" not in str(steps(r, "m <- merge(secret, b, by = 'k')"))
