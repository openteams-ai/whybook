"""The batch rule (design iteration 1.163): a column named as a batch, beside a column of groups that the cells compare.

In the ENCODE comparison of human and mouse tissues (Lin et al. 2014), 4 of
the 5 lanes of the sequencer held one species only, and in the fetal gut
table of Rackaityte et al. (2020) the first batch held meconium only. In
Whybook, the cross table that shows each was one click away, and no
question proposed it. "Worth asking next" now asks "Is lane confounded with
species?", and so does a lane dropped onto the species, first.
"""

import pandas as pd
import pytest

from whybook.server.questions.cells import CellInfo, next_steps
from whybook.server.questions.drops import DropRequest, drop_options
from whybook.server.questions.marks import plain
from whybook.server.questions.models import Context

# The cells of the ENCODE notebook that compare the species and the lane.
NEAREST = """\
def nearest(matrix):
    values = matrix.values.copy()
    np.fill_diagonal(values, -np.inf)
    best = values.argmax(axis=1)
    table = samples[['sample', 'species', 'tissue']].copy()
    table['nearest'] = samples['sample'].values[best]
    table['same_species'] = samples['species'].values[best] == samples['species'].values
    table['same_tissue'] = samples['tissue'].values[best] == samples['tissue'].values
    return table

before = nearest(corr)
before[['same_species', 'same_tissue']].mean()
"""
ENCODE_CELLS = [
    ("load", "samples = pd.read_csv(DATA + 'Stanford_datasets.txt', sep='\\t', header=None, names=['sample', 'lane', 'species', 'tissue'])"),
    ("nearest", NEAREST),
    ("lanes", "pd.crosstab(samples['lane'], samples['species'])"),
    ("human", "human = samples['species'].eq('human').values"),
]
ENCODE_FRAMES = {
    "samples": {
        "rows": 26,
        "columns": {"sample": "cat", "lane": "cat", "species": "cat", "tissue": "cat"},
        "stats": {"sample": {"unique": 26}, "lane": {"unique": 5}, "species": {"unique": 2}, "tissue": {"unique": 13}},
    },
}

# The cells of the fetal gut notebook that compare the type, the controls and the batch.
FETAL_GUT_CELLS = [
    ("test", "meconium = kept[kept['type'] == 'meconium']\ncontrols = kept[kept['control']]\ntest = mannwhitneyu(meconium['micrococcaceae'], controls['micrococcaceae'])"),
    ("pca", "for kind, rows in kept.groupby('control'):\n    ax.scatter(rows['order'], rows['PC1'])"),
    ("batch", "kept['batch'] = np.where(kept['order'] <= LAST_OF_FIRST_BATCH, 'first', 'second')\npd.crosstab(kept['type'], kept['batch'])"),
    (
        "inside",
        "second = kept[kept['batch'] == 'second']\n"
        "a = second.loc[second['type'] == 'meconium', 'micrococcaceae']\n"
        "b = second.loc[second['control'], 'micrococcaceae']",
    ),
]
KEPT = {"sample": "text", "order": "int", "fetus": "cat", "type": "cat", "control": "bool", "reads": "int", "micrococcaceae": "num", "batch": "cat"}


def kept_frame(rows, batches_held, types, controls):
    return {
        "rows": rows,
        "columns": KEPT,
        "stats": {
            "sample": {"unique": rows},
            "order": {"unique": rows, "min": 1, "max": 224},
            "fetus": {"unique": 50},
            "type": {"unique": types},
            "control": {"unique": controls},
            "batch": {"unique": batches_held},
        },
    }


FETAL_GUT_FRAMES = {
    "kept": kept_frame(210, 2, 7, 2),
    "second": kept_frame(131, 1, 7, 2),
    "meconium": kept_frame(128, 2, 1, 1),
}


def cells_of(listed):
    return [CellInfo.from_json({"id": cell_id, "label": f"[{index + 1}]", "source": source}) for index, (cell_id, source) in enumerate(listed)]


def asked(listed, frames, **context):
    steps = next_steps(cells_of(listed), Context.from_json({"frames": frames, "asked": [], **context}), {}, set())
    return {plain(step.text): step for step in steps}


def test_a_lane_beside_the_species_that_the_cells_compare_asks_whether_they_are_confounded():
    steps = asked(ENCODE_CELLS, ENCODE_FRAMES)
    assert "Is lane confounded with species?" in steps
    step = steps["Is lane confounded with species?"]
    assert step.code.splitlines()[-1] == 'whybook.confounded(samples, "lane", "species")'
    assert step.reasons[0] == "lane names a batch, and the analysis compares species"
    assert step.type == "quality"


def test_the_batch_that_the_analyst_made_is_asked_about_the_type_that_the_cells_compare_in_the_frame_that_holds_both_batches():
    steps = asked(FETAL_GUT_CELLS, FETAL_GUT_FRAMES)
    confounding = [text for text in steps if "confounded" in text]
    assert confounding == ["Is batch confounded with type?"]
    assert steps["Is batch confounded with type?"].code.splitlines()[-1] == 'whybook.confounded(kept, "batch", "type")'


def test_the_answer_runs_on_the_frame_and_names_the_lanes(capsys):
    steps = asked(ENCODE_CELLS, ENCODE_FRAMES)
    assert "Is lane confounded with species?" in steps
    step = steps["Is lane confounded with species?"]
    samples = pd.DataFrame({"lane": ["L1"] * 5 + ["L2"] * 6 + ["L3"] * 4, "species": ["human"] * 5 + ["mouse"] * 6 + ["human", "human", "mouse", "mouse"]})
    exec(step.code, {"samples": samples})  # noqa: S102  the view runs the same code in the kernel
    assert capsys.readouterr().out.splitlines() == [
        "2 of 3 levels of lane hold one species only: L1 holds human only; L2 holds mouse only.",
        "lane L3 holds both human and mouse: compare the groups inside it.",
    ]


def test_the_answer_counts_each_unit_once_in_a_frame_that_holds_the_unit():
    frames = {
        "visits": {
            "rows": 600,
            "columns": {"patient_id": "id", "site": "cat", "treatment_arm": "cat", "pain_score": "num"},
            "stats": {"patient_id": {"unique": 60}, "site": {"unique": 4}, "treatment_arm": {"unique": 2}},
        }
    }
    cells = [("arms", "visits.groupby('treatment_arm')['pain_score'].mean()")]
    steps = asked(cells, frames, unit="patient_id")
    assert "Is site confounded with treatment_arm?" in steps
    assert steps["Is site confounded with treatment_arm?"].code.splitlines()[-1] == 'whybook.confounded(visits, "site", "treatment_arm", unit="patient_id")'


def test_a_frame_without_a_column_named_as_a_batch_asks_nothing_about_a_batch():
    frames = {"samples": {**ENCODE_FRAMES["samples"], "columns": {"sample": "cat", "letter": "cat", "species": "cat", "tissue": "cat"}}}
    cells = [(cell_id, source.replace("'lane'", "'letter'")) for cell_id, source in ENCODE_CELLS]
    assert not [text for text in asked(cells, frames) if "confounded" in text]


def test_a_batch_column_that_is_the_outcome_asks_nothing():
    frames = {"runs": {"rows": 60, "columns": {"run": "cat", "arm": "cat"}, "stats": {"run": {"unique": 3}, "arm": {"unique": 2}}}}
    cells = [("fit", "runs.groupby('arm')['run'].value_counts()")]
    assert not [text for text in asked(cells, frames, outcome="run") if "confounded" in text]
    assert "Is run confounded with arm?" in asked(cells, frames)


def test_a_batch_beside_columns_that_no_cell_compares_asks_nothing():
    cells = [("load", ENCODE_CELLS[0][1]), ("look", "samples.head()")]
    assert not [text for text in asked(cells, ENCODE_FRAMES) if "confounded" in text]


@pytest.mark.parametrize("name", ["lane", "Lane", "flowcell", "flowcellID", "flow_cell", "FlowCell", "run_id", "seq_run", "plate", "plate_no", "batch", "extraction_batch", "processing_date", "ScanDate", "site", "Centre", "sequencer", "kit_lot"])
def test_a_name_whose_whole_words_name_a_batch(name):
    from whybook.server.questions import batches

    assert batches.is_batch(name)


@pytest.mark.parametrize("name", ["runtime", "running_total", "lanes", "platelet", "sitemap", "website", "processing", "scan", "date", "species", "arrays"])
def test_a_name_without_such_a_whole_word_names_no_batch(name):
    from whybook.server.questions import batches

    assert not batches.is_batch(name)


@pytest.mark.parametrize(
    "source, compared",
    [
        ("df.groupby('arm').mean()", {"arm"}),
        ("df.groupby(['arm', 'sex'])['y'].mean()", {"arm", "sex"}),
        ("df.groupby(df['arm'])['y'].mean()", {"arm"}),
        ("sns.boxplot(data=df, x='dose', y='y', hue='arm')", {"arm"}),
        ("pd.crosstab(df['lane'], df['species'])", {"lane", "species"}),
        ("df.pivot_table(index='site', columns='arm', values='y')", {"site", "arm"}),
        ("a = df[df['arm'] == 'A']\nb = df[df.arm != 'B']", {"arm"}),
        ("df[df['type'].isin(['D', 'J'])]", {"type"}),
        ("df['species'].eq('human')", {"species"}),
        ("df[~df['control']]", {"control"}),
        ("df.loc[df['control'], 'y']", {"control"}),
        ("same = df['species'].values[best] == df['species'].values", {"species"}),
        ("df.sort_values(by='age')", set()),
        ("df['species'].value_counts()", set()),
        ("df.drop(columns=['arm'])", set()),
    ],
)
def test_the_columns_that_a_cell_compares(source, compared):
    from whybook.server.questions import batches

    assert batches.compared_in(source) == compared


def test_the_terms_of_a_formula_are_compared():
    from whybook.server.questions import batches

    assert batches.compared_in("fit = smf.ols(f, data=mice).fit()", ["MB_buried ~ C(ASD_diagnosis) * Gender + np.log(age)"]) == {"MB_buried", "ASD_diagnosis", "Gender"}


# A lane dropped or clicked onto the species.

DROP_CONTEXT = {"frames": ENCODE_FRAMES, "used": [], "asked": []}


def column(label, kind, unique):
    return {"name": f"samples['{label}']", "label": label, "kind": kind, "parent": "samples", "rows": 26, "unique": unique}


def options(source, target, context=DROP_CONTEXT):
    return drop_options(DropRequest.from_json({"source": source, "target": {"item": target}, "cells": [], "context": context}))["options"]


def test_a_lane_dropped_onto_the_species_asks_first_whether_they_are_confounded():
    first = options(column("lane", "categorical", 5), column("species", "binary", 2))[0]
    assert plain(first["text"]) == "Is lane confounded with species?"
    assert first["code"].splitlines()[-1] == 'whybook.confounded(samples, "lane", "species")'


def test_the_species_dropped_onto_a_lane_asks_the_same_first():
    first = options(column("species", "binary", 2), column("lane", "categorical", 5))[0]
    assert plain(first["text"]) == "Is lane confounded with species?"


def test_two_columns_of_groups_with_no_batch_get_no_such_question():
    listed = options(column("tissue", "categorical", 13), column("species", "binary", 2))
    assert not [option for option in listed if "confounded" in option["text"]]


def test_a_lane_dropped_onto_a_column_of_one_value_per_row_gets_no_such_question():
    listed = options(column("lane", "categorical", 5), column("sample", "text", 26))
    assert not [option for option in listed if "confounded" in option["text"]]
