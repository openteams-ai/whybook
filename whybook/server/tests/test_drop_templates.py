"""Template answers that must fit the data: the kinds of two columns, and a cell whose frame lacks the outcome.

On the demo, 88 of the 192 first answers that ran from a template once
failed (research/local_predictors/usability.py): a
correlation of two categories, a model of the outcome fitted on the raw
diary before its reshape, and a screen of a frame that holds the outcome.
Each test runs the code it gets, on small frames.
"""

import numpy as np
import pandas as pd

from whybook.server.questions.drops import DropRequest, drop_options
from whybook.server.questions.marks import plain

FRAMES = {
    "visits": {"rows": 60, "columns": {"patient_id": "id", "week": "num", "pain": "num", "sleep": "num", "arm": "cat", "site": "cat"}},
    "raw": {"rows": 20, "columns": {"patient_id": "id", "pain_1": "num", "pain_2": "num"}},
    "weekly": {"rows": 30, "columns": {"patient_id": "id", "week": "num", "pain": "num"}},
}
CONTEXT = {"frames": FRAMES, "outcome": "pain", "unit": "patient_id", "used": [], "asked": []}


def data():
    rng = np.random.default_rng(3)
    visits = pd.DataFrame(
        {
            "patient_id": np.repeat(np.arange(10), 6),
            "week": np.tile(np.arange(6), 10),
            "pain": rng.normal(5, 1, 60),
            "sleep": rng.normal(7, 1, 60),
            "arm": pd.Categorical(np.repeat(["A", "B"], 30)),
            "site": pd.Categorical(np.tile(["north", "south", "east"], 20)),
        }
    )
    weekly = visits.groupby(["patient_id", "week"], as_index=False)["pain"].mean()
    return {"visits": visits, "weekly": weekly, "raw": visits[["patient_id"]].drop_duplicates()}


def column(label, kind, frame="visits"):
    return {"name": f"{frame}['{label}']", "label": label, "kind": kind, "parent": frame, "rows": FRAMES[frame]["rows"]}


def frame(name):
    return {"name": name, "label": name, "kind": "dataframe", "rows": FRAMES[name]["rows"], "n_columns": len(FRAMES[name]["columns"])}


def cell(cell_id, defines):
    return {"id": cell_id, "label": f"[{cell_id[-1]}]", "source": f"{defines} = load()", "defs": [defines], "uses": ["load"]}


def options(source, target, cells=()):
    return drop_options(DropRequest.from_json({"source": source, "target": target, "cells": list(cells), "context": CONTEXT}))["options"]


def run(code):
    namespace = data()
    exec(code, namespace)  # noqa: S102  the view runs the same code in the kernel
    return namespace


def test_two_numbers_are_correlated_within_and_between_patients():
    [pair] = [o for o in options(column("sleep", "numeric"), {"item": column("pain", "numeric")}) if o["type"] == "association"]
    assert plain(pair["text"]) == "Are sleep and pain associated, within or between patients?"
    assert "whybook.within_between(" in pair["code"]
    run(pair["code"])


def test_a_number_and_a_category_compare_the_number_across_the_levels(capsys):
    [pair] = [o for o in options(column("arm", "categorical"), {"item": column("pain", "numeric")}) if o["type"] == "association"]
    assert plain(pair["text"]) == "Does pain differ between the levels of arm?"
    # A line with the result first (design iteration 1.75), and each patient once: arm stays the same within a patient.
    assert 'whybook.compare_levels(visits, "pain", "arm", unit="patient_id")' in pair["code"]
    run(pair["code"])
    assert "over the 2 levels of arm, one mean per patient.\nOne-way analysis of variance: F = " in capsys.readouterr().out


def test_a_number_and_a_column_of_more_than_20_levels_are_not_asked_about_its_levels():
    # AverageTemperature dropped onto dt, 3,239 dates stored as text in
    # Berkeley Earth's temperatures of Germany, offered "Does
    # AverageTemperature differ between the levels of dt?" (design iteration 1.140).
    for kind, levels in (("text", 3239), ("categorical", 27), ("categorical", 21)):
        site = {**column("site", kind), "unique": levels}
        for source, target in ((column("pain", "numeric"), site), (site, column("pain", "numeric"))):
            texts = [plain(o["text"]) for o in options(source, {"item": target})]
            assert not [text for text in texts if "differ between the levels" in text], (kind, levels, texts)
            # The quick look at both stays, and so do the questions that need AI.
            assert "Summarise pain and site: distribution and missingness" in texts or "Summarise site and pain: distribution and missingness" in texts
            assert "Is the spread of pain similar across the levels of site?" in texts or kind == "text"
    # 20 levels and fewer, or a count that the listing does not give: the question, with its code.
    for levels in (20, None):
        site = {**column("site", "categorical"), "unique": levels}
        [pair] = [o for o in options(column("pain", "numeric"), {"item": site}) if o["type"] == "association"]
        assert plain(pair["text"]) == "Does pain differ between the levels of site?"
        assert 'whybook.compare_levels(visits, "pain", "site"' in pair["code"]


def test_two_categories_show_a_table_of_their_levels():
    [pair] = [o for o in options(column("arm", "categorical"), {"item": column("site", "categorical")}) if o["type"] == "association"]
    assert plain(pair["text"]) == "Are arm and site independent?"
    # Counts with a chi-square test (design iteration 1.85); site changes within a patient, so the rows count.
    assert 'whybook.cross_table(visits, "arm", "site", unit="patient_id")' in pair["code"]
    run(pair["code"])


def test_a_cell_whose_frame_lacks_the_outcome_is_not_asked_about_the_outcome():
    raw_cell, visits_cell = cell("c2", "raw"), cell("c3", "visits")
    texts = [plain(o["text"]) for o in options(column("sleep", "numeric"), {"cell": raw_cell}, [raw_cell, visits_cell])]
    assert not any("pain" in text for text in texts), texts
    texts = [plain(o["text"]) for o in options(column("sleep", "numeric"), {"cell": visits_cell}, [raw_cell, visits_cell])]
    assert "Is sleep associated with pain here, adjusting for site?" in texts


def test_a_frame_that_holds_the_outcome_is_screened_against_its_own_column():
    weekly_cell = cell("c4", "weekly")
    [screen] = [o for o in options(frame("visits"), {"cell": weekly_cell}, [weekly_cell]) if plain(o["text"]).startswith("Screen every column")]
    assert 'whybook.screen(visits, "pain")' in screen["code"]
    assert "visits_hits" in run(screen["code"])


# A frame dropped on a cell, used as the cell's input (critique 4, the app).
# The cell below names no column: its helper reads them, as to_long reads the
# columns of diary_raw in the demo, and "Use diary as the input to [3]" wrote
# diary_diary = to_long(diary), which raised KeyError.


def test_a_frame_without_the_columns_of_a_cells_input_gets_no_template_to_replace_it():
    reshape = {"id": "c3", "label": "[3]", "source": "long = to_long(raw)", "defs": ["long"], "uses": ["raw", "to_long"]}
    [swap] = [o for o in options(frame("weekly"), {"cell": reshape}, [reshape]) if plain(o["text"]) == "Use weekly as the input to [3]"]
    assert swap["code"] is None


def test_a_frame_with_every_column_of_a_cells_input_replaces_it_in_a_branch():
    summary = {"id": "c5", "label": "[5]", "source": "table = summarise(weekly)", "defs": ["table"], "uses": ["weekly", "summarise"]}
    [swap] = [o for o in options(frame("visits"), {"cell": summary}, [summary]) if plain(o["text"]) == "Use visits as the input to [5]"]
    assert "table_visits = summarise(visits)" in swap["code"]


def test_two_categories_answer_whether_one_is_nested_in_the_other_with_no_model(capsys):
    found = {o["template"]: o for o in options(column("arm", "categorical"), {"item": column("site", "categorical")})}
    nesting = found["nesting"]
    assert plain(nesting["text"]) == "Is arm nested within site, or are they crossed?"
    assert nesting["code"].splitlines()[-1] == 'whybook.nesting(visits, "arm", "site")'
    run(nesting["code"])
    assert capsys.readouterr().out == "arm and site are crossed: each level of arm has all 3 levels of site.\n"


def test_two_categories_answer_whether_all_their_combinations_are_observed_with_no_model(capsys):
    found = {o["template"]: o for o in options(column("arm", "categorical"), {"item": column("site", "categorical")})}
    combinations = found["empty_cells"]
    assert plain(combinations["text"]) == "Are all combinations of arm and site observed?"
    assert combinations["code"].splitlines()[-1] == 'whybook.combinations(visits, "arm", "site")'
    run(combinations["code"])
    assert capsys.readouterr().out == "Every one of the 6 combinations of arm and site holds rows: 10 rows each.\n"


def test_a_constant_made_explicit_goes_only_into_the_calls_that_leave_it():
    source = "kept = visits.pipe(drop_sparse)\nstrict = weekly.pipe(drop_sparse, 7)"
    min_days = {"name": "MIN_DAYS", "value": "14", "provenance": "defaulted", "param": "min_days", "function": "drop_sparse", "calls": [{"line": 1, "col": 19}]}
    target = {"cell": {"id": "c1", "label": "[1]", "source": source, "defs": ["kept", "strict"], "uses": ["visits", "weekly", "drop_sparse"], "decisions": [min_days]}}
    [explicit] = [o for o in options({"name": "MIN_DAYS", "label": "MIN_DAYS", "kind": "constant", "value": "14"}, target) if plain(o["text"]).startswith("Make MIN_DAYS")]
    assert explicit["code"].endswith("kept = visits.pipe(drop_sparse, min_days=MIN_DAYS)\nstrict = weekly.pipe(drop_sparse, 7)")
