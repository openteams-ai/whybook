"""The rule of repeated units (design iteration 1.172): rows that repeat the same person, animal or sample, read by a test or a model as independent rows.

Sharon et al. (2019) tested 206 mice where each of 8 donors gave 16 to 37 of
them, and each donor had one diagnosis; Rackaityte et al. (2020) compared
samples of which each fetus gave up to seven; a run of data-to-paper joined
the intervals of each worker to the worker's infection, so that the outcome
repeats on 1 to 6 rows. With no model, Whybook raised none of these. The
kernel's listing now gives the columns whose values repeat over the rows of a
frame, and "Worth asking next" asks "Do the rows of mice repeat the same
Donor?", which ``whybook.unit_repeats`` answers.
"""

import ast
import json

import pandas as pd
import pytest

from whybook.server.questions import units
from whybook.server.questions.cells import CellInfo, next_steps
from whybook.server.questions.marks import plain
from whybook.server.questions.models import Context

from .kernel_call import KERNEL_CODE, run


def repeat(column, count, rows, fixed=(), over=(), missing=0):
    return {"column": column, "units": count, "rows": list(rows), "missing": missing, "fixed": list(fixed), "over": list(over)}


MICE_COLUMNS = {"MouseID": "num", "Donor": "cat", "ASD_diagnosis": "cat", "Gender": "cat", "MB_buried": "num"}
MICE_STATS = {"MouseID": {"unique": 75}, "Donor": {"unique": 8}, "ASD_diagnosis": {"unique": 2}, "Gender": {"unique": 2}, "MB_buried": {"unique": 20}}
MICE_REPEATS = [repeat("MouseID", 75, (1, 3, 5)), repeat("Donor", 8, (16, 24.5, 37), fixed=["ASD_diagnosis"])]
MICE = {
    "mice": {"rows": 206, "columns": MICE_COLUMNS, "stats": MICE_STATS, "repeats": MICE_REPEATS},
    "measured": {"rows": 206, "columns": MICE_COLUMNS, "stats": MICE_STATS, "repeats": MICE_REPEATS},
}
# The cells of the notebook of Sharon et al. that test the mice: Welch's t tests in a loop, and a model of marbles buried.
TESTS = """\
rows = []
for behaviour in BEHAVIOURS:
    measured = mice.dropna(subset=[behaviour])
    asd = measured.loc[measured['ASD_diagnosis'] == 'ASD', behaviour]
    nt = measured.loc[measured['ASD_diagnosis'] == 'NT', behaviour]
    rows.append({'behaviour': behaviour, 'p': ttest_ind(asd, nt, equal_var=False).pvalue})
"""
MICE_CELLS = [
    ("load", "mice = pd.read_csv('download/Fig1EFGH_subset8.csv', index_col=0)", ()),
    ("tests", TESTS, ()),
    ("model", "marbles = smf.ols('MB_buried ~ ASD_diagnosis + Gender', data=mice).fit()\nmarbles.summary().tables[1]", ("MB_buried ~ ASD_diagnosis + Gender",)),
]


def cells_of(spec):
    return [
        CellInfo.from_json({"id": cell_id, "label": f"[{index + 1}]", "source": source, "formulas": list(formulas)})
        for index, (cell_id, source, formulas) in enumerate(spec)
    ]


def context_of(frames, **extra):
    return Context.from_json({"asked": [], "frames": frames, **extra})


def asked(spec, frames, **extra):
    """The questions of the rule in "Worth asking next", by their text without marks."""
    steps = next_steps(cells_of(spec), context_of(frames, **extra), {}, set())
    return {plain(step.text): step for step in steps if "repeat the same" in plain(step.text)}


def test_asks_whether_the_rows_of_mice_repeat_the_donor_when_each_donor_has_one_diagnosis():
    # The view infers the outcome from the formula of [3] (src/model/inferred.ts).
    found = asked(MICE_CELLS, MICE, outcome="MB_buried")
    assert list(found) == ["Do the rows of mice repeat the same Donor?"]
    step = found["Do the rows of mice repeat the same Donor?"]
    assert step.reasons[:1] == ["8 Donors hold the 206 rows of mice, each with one ASD_diagnosis, and [2] and [3] compare ASD_diagnosis row by row"]
    assert step.code.splitlines()[-1] == 'whybook.unit_repeats(mice, "Donor", model=marbles)'
    assert (step.placement.kind, step.placement.cell) == ("new", "model")


def test_a_test_alone_compares_the_groups_of_its_rows_on_the_means_of_each_donor():
    step = asked(MICE_CELLS[:2], MICE, outcome="MB_buried")["Do the rows of mice repeat the same Donor?"]
    assert step.code.splitlines()[-1] == 'whybook.unit_repeats(mice, "Donor", "MB_buried", by="ASD_diagnosis", test="welch")'


def test_a_test_whose_outcome_no_cell_names_asks_nothing_without_an_outcome():
    assert asked(MICE_CELLS[:2], MICE) == {}


HANDLED = [
    "smf.mixedlm('MB_buried ~ ASD_diagnosis', mice, groups=mice['Donor']).fit()",
    "smf.gee('MB_buried ~ ASD_diagnosis', 'Donor', mice).fit()",
    "smf.ols('MB_buried ~ ASD_diagnosis', data=mice).fit(cov_type='cluster', cov_kwds={'groups': mice['Donor']})",
    "Lmer('MB_buried ~ ASD_diagnosis + (1|Donor)', data=mice).fit()",
    "smf.ols('MB_buried ~ ASD_diagnosis + C(Donor)', data=mice).fit()",
    "donors = mice.groupby(['ASD_diagnosis', 'Donor'])['MB_buried'].mean().reset_index()",
    "pg.rm_anova(data=mice, dv='MB_buried', within='Gender', subject='Donor')",
    "one = mice.drop_duplicates(subset=['Donor'])",
]


@pytest.mark.parametrize("source", HANDLED)
def test_a_notebook_that_handles_the_donor_asks_nothing(source):
    assert asked([*MICE_CELLS, ("handled", source, ())], MICE) == {}


def test_a_variance_of_each_donor_with_mice_independent_still_asks():
    # The authors' model names Donor for the weights of the residuals, and counts every mouse.
    authors = "variance = fit.resid.groupby(data['Donor']).var(ddof=0)\nweights = 1 / data['Donor'].map(variance).to_numpy()"
    assert list(asked([*MICE_CELLS, ("authors", authors, ())], MICE)) == ["Do the rows of mice repeat the same Donor?"]


def test_a_paired_test_asks_nothing():
    paired = "before = mice.loc[mice['Gender'] == 'M', 'MB_buried']\nafter = mice.loc[mice['Gender'] == 'F', 'MB_buried']\nttest_rel(before, after)"
    assert asked([MICE_CELLS[0], ("paired", paired, ())], MICE, outcome="MB_buried") == {}


def test_a_numbered_mouse_that_no_column_stays_the_same_within_is_no_unit_beside_the_donor():
    # MouseID starts again in each round: only its name says unit, and the donor goes first.
    questions = units.questions(cells_of(MICE_CELLS), context_of(MICE))
    assert [(question.frame, question.unit) for question in questions] == [("mice", "Donor")]


MERGED_COLUMNS = {"ID": "id", "age": "num", "patient_contact": "num", "symptom_number": "int", "group_N": "bool", "day_interval_start": "int"}
MERGED = {
    "merged_data": {
        "rows": 2947,
        "columns": MERGED_COLUMNS,
        "stats": {"ID": {"unique": 764}, "symptom_number": {"unique": 12}, "group_N": {"unique": 2}, "day_interval_start": {"unique": 104}},
        "repeats": [repeat("ID", 764, (1, 4, 6), fixed=["age", "symptom_number", "group_N"], over=["day_interval_start"])],
    }
}
FORMULA = "symptom_number ~ age + group_N + patient_contact"
MERGED_CELLS = [
    ("merge", "merged_data = pd.merge(time_to_infection_data, symptoms_data, how='inner', on=['ID', 'group', 'age', 'sex', 'BMI'])", ()),
    ("model", f"formula2 = '{FORMULA}'\nmodel2 = glm(formula2, data=merged_data, family=sm.families.Gaussian()).fit()", (FORMULA,)),
]


def test_asks_about_a_join_that_repeats_the_outcome_of_each_worker_on_every_row():
    step = asked(MERGED_CELLS, MERGED)["Do the rows of merged_data repeat the same ID?"]
    assert step.reasons[:1] == ["764 IDs hold the 2,947 rows of merged_data, each with one symptom_number, and [2] fits a model row by row"]
    assert step.code.splitlines()[-1] == 'whybook.unit_repeats(merged_data, "ID", model=model2)'


def test_a_model_of_one_row_per_worker_after_their_means_asks_nothing():
    means = ("per_worker", "per_worker = merged_data.groupby('ID').agg(months=('months_until_reinfection', 'first'))", ())
    assert asked([*MERGED_CELLS, means], MERGED) == {}


KEPT_COLUMNS = {"sample": "text", "order": "int", "fetus": "cat", "type": "cat", "control": "bool", "micrococcaceae": "num"}
KEPT_STATS = {"sample": {"unique": 210}, "fetus": {"unique": 50}, "type": {"unique": 7}, "control": {"unique": 2}}
KEPT = {
    "kept": {"rows": 210, "columns": KEPT_COLUMNS, "stats": KEPT_STATS, "repeats": [repeat("fetus", 50, (1, 3, 7), missing=14)]},
    "meconium": {"rows": 128, "columns": KEPT_COLUMNS, "repeats": [repeat("fetus", 49, (1, 3, 3))]},
    "controls": {"rows": 79, "columns": KEPT_COLUMNS, "repeats": [repeat("fetus", 19, (1, 4, 4), missing=11, over=["type"])]},
}
KEPT_CELLS = [
    ("kept", "kept = samples[samples['reads'] >= MIN_READS].copy()\nkept['micrococcaceae'] = percent.loc['OTU_10'].values", ()),
    (
        "test",
        "meconium = kept[kept['type'] == 'meconium']\ncontrols = kept[kept['control']]\ntest = mannwhitneyu(meconium['micrococcaceae'], controls['micrococcaceae'])",
        (),
    ),
]


def test_asks_about_the_samples_of_one_fetus_by_the_name_of_the_column():
    step = asked(KEPT_CELLS, KEPT)["Do the rows of kept repeat the same fetus?"]
    assert step.reasons[:1] == ["50 fetuses hold the 210 rows of kept, 1 to 7 rows each, and [2] compares control and type row by row"]
    assert step.code.splitlines()[-1] == 'whybook.unit_repeats({"meconium": meconium, "controls": controls}, "fetus", "micrococcaceae", test="mannwhitneyu")'


def test_a_column_of_groups_that_only_repeats_is_no_unit():
    frames = {
        name: {**frame, "columns": {**frame["columns"], "plate": "cat"}, "repeats": [repeat("plate", 7, (3, 16, 128))]}
        for name, frame in KEPT.items()
    }
    assert asked(KEPT_CELLS, frames) == {}
    # The evaluation's way that takes any repeated column asks about it.
    questions = units.questions(cells_of(KEPT_CELLS), context_of(frames), ways=(*units.WAYS, "repeats"))
    assert [(question.frame, question.unit) for question in questions] == [("kept", "plate")]


def test_a_column_whose_values_mostly_hold_one_row_each_is_no_unit():
    # PanSeer's checked notebook: the stage of each cancer as text holds 61 rows in 29 values, and one date code each.
    frames = {
        "in_2009": {
            "rows": 61,
            "columns": {"stage": "cat", "code": "cat", "score": "num"},
            "stats": {"stage": {"unique": 29}, "code": {"unique": 2}},
            "repeats": [repeat("stage", 29, (1, 1, 8), fixed=["code"])],
        }
    }
    cells = [("test", "a = in_2009.loc[in_2009['code'] == '180510', 'score']\nb = in_2009.loc[in_2009['code'] == '181205', 'score']\nmannwhitneyu(a, b)", ())]
    assert asked(cells, frames) == {}


QPCR = {
    "ct": {
        "rows": 72,
        "columns": {"Target Name": "cat", "Sample Name": "cat", "Group": "cat", "delta_ct": "num"},
        "stats": {"Target Name": {"unique": 12}, "Sample Name": {"unique": 6}, "Group": {"unique": 2}},
        "repeats": [repeat("Sample Name", 6, (12, 12, 12), fixed=["Group"], over=["Target Name"])],
    }
}
QPCR_TESTS = """\
for gene in candidate_genes:
    d = ct[ct['Target Name'] == gene]
    control, lps = d.loc[d['Group'] == 'Control', 'delta_ct'], d.loc[d['Group'] == 'LPS', 'delta_ct']
    rows.append({'gene': gene, 'p': ttest_ind(control, lps).pvalue})
"""


def test_a_test_of_one_gene_reads_one_row_of_each_sample_and_asks_nothing():
    assert asked([("ct", "ct = pd.read_csv('ct.csv')", ()), ("tests", QPCR_TESTS, ())], QPCR) == {}


def test_the_same_test_over_every_gene_asks_about_the_sample():
    pooled = "control = ct.loc[ct['Group'] == 'Control', 'delta_ct']\nlps = ct.loc[ct['Group'] == 'LPS', 'delta_ct']\nttest_ind(control, lps)"
    step = asked([("ct", "ct = pd.read_csv('ct.csv')", ()), ("tests", pooled, ())], QPCR)["Do the rows of ct repeat the same Sample Name?"]
    assert step.reasons[:1] == ["6 Sample Names hold the 72 rows of ct, each with one Group, and [2] compares Group row by row"]


VISITS = {
    "visits": {
        "rows": 1428,
        "columns": {"patient_id": "id", "week": "int", "arm": "cat", "pain_score": "num"},
        "stats": {"patient_id": {"unique": 318}, "week": {"unique": 12}, "arm": {"unique": 2}},
        "repeats": [repeat("patient_id", 318, (1, 4, 12), fixed=["arm"], over=["week"])],
    }
}


def test_a_long_table_over_weeks_says_that_each_patient_has_a_row_per_week():
    cells = [("model", "fit = smf.ols('pain_score ~ arm * week', data=visits).fit()", ("pain_score ~ arm * week",))]
    step = asked(cells, VISITS)["Do the rows of visits repeat the same patient_id?"]
    assert step.reasons[:1] == ["318 patients hold the 1,428 rows of visits, each with one arm, one per week, and [1] fits a model row by row"]


def test_a_mixed_model_of_the_long_table_asks_nothing():
    cells = [("model", "fit = smf.mixedlm('pain_score ~ arm * week', visits, groups='patient_id').fit()", ("pain_score ~ arm * week",))]
    assert asked(cells, VISITS) == {}


def test_a_cell_that_has_not_run_gives_no_model_to_refit():
    cells = cells_of(MERGED_CELLS)
    cells[1] = CellInfo.from_json({"id": "model", "label": "[ ]", "source": MERGED_CELLS[1][1], "formulas": [FORMULA]})
    assert units.questions(cells, context_of(MERGED)) == []


def test_the_context_keeps_the_repeats_of_the_columns_of_a_frame():
    context = context_of({**MICE, "other": {"rows": 3, "columns": {"a": "int"}, "repeats": [repeat("b", 3, (1, 1, 1))]}})
    donor = context.repeats["mice"]["Donor"]
    assert (donor.units, donor.lowest, donor.median, donor.highest, donor.fixed) == (8, 16, 24.5, 37, frozenset({"ASD_diagnosis"}))
    # A column that is not in the frame's columns is dropped.
    assert "other" not in context.repeats


def test_the_words_of_a_unit_are_those_of_the_kernels_listing():
    tree = ast.parse((KERNEL_CODE / "inspect_variables.py").read_text())

    def assigned(name):
        return set(ast.literal_eval(next(node.value for node in ast.walk(tree) if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == name)))

    assert assigned("unit_words") == units.UNIT_WORDS
    assert assigned("unit_labels_words") == units.LABEL_WORDS


@pytest.mark.parametrize(
    ("name", "named"),
    [
        ("MouseID", True),
        ("fetus", True),
        ("id.exposure", True),
        ("subject", True),
        ("Sample Name", True),
        ("patient_id", True),
        ("household_size", False),
        ("Gender", False),
        ("num_children", False),
        ("children", False),
    ],
)
def test_a_name_says_that_it_names_a_unit_when_its_words_name_a_unit_or_its_id(name, named):
    assert units.is_unit_name(name) is named


def test_a_measure_of_a_household_is_no_unit():
    # The coding agents' benchmark: household_size, 1 to 8 people, beside a model of the outcome on treatment.
    frames = {
        "df": {
            "rows": 2000,
            "columns": {"household_size": "int", "treatment": "int", "outcome": "num"},
            "stats": {"household_size": {"unique": 8}, "treatment": {"unique": 2}},
            "repeats": [repeat("household_size", 8, (9, 194.5, 634))],
        }
    }
    cells = [("model", "fit = smf.ols('outcome ~ treatment', data=df).fit()", ("outcome ~ treatment",))]
    assert asked(cells, frames) == {}


@pytest.fixture
def shell():
    from IPython.core.interactiveshell import InteractiveShell
    from traitlets.config import Config

    config = Config()
    config.HistoryManager.hist_file = ":memory:"
    shell = InteractiveShell.instance(config=config)
    before = dict(shell.user_ns)
    yield shell
    shell.user_ns.clear()
    shell.user_ns.update(before)


def listed(shell, **variables):
    shell.user_ns.update(variables)
    return {variable["name"]: variable for variable in run(shell, "inspect_variables", {})["variables"]}


def mice_frame():
    """8 donors of 2 diagnoses with 3 to 5 mice each, a mouse number that starts again for each donor, and the sex of each mouse."""
    rows = []
    for donor, (diagnosis, count) in enumerate([("ASD", 3), ("ASD", 4), ("ASD", 5), ("ASD", 3), ("ASD", 4), ("NT", 5), ("NT", 3), ("NT", 4)]):
        for mouse in range(count):
            rows.append({"MouseID": mouse + 1, "Donor": f"D{donor}", "ASD_diagnosis": diagnosis, "Gender": "MF"[(donor + mouse) % 2], "MB_buried": float(donor + mouse)})
    return pd.DataFrame(rows)


def test_the_listing_gives_the_rows_of_each_donor_and_the_diagnosis_that_stays_the_same_within_it(shell):
    found = listed(shell, mice=mice_frame())["mice"]["repeats"]
    assert found == [
        repeat("MouseID", 5, (2, 8, 8), over=["Donor"]),
        repeat("Donor", 8, (3, 4, 5), fixed=["ASD_diagnosis"], over=["MouseID"]),
    ]


def test_the_listing_gives_the_column_that_with_a_patient_names_each_row_once(shell):
    visits = pd.DataFrame({"patient_id": [p for p in range(10) for _ in range(4)], "week": list(range(4)) * 10, "arm": ["A", "B"] * 20, "pain": range(40)})
    visits["arm"] = visits["patient_id"].map(lambda patient: "AB"[patient % 2])
    assert listed(shell, visits=visits)["visits"]["repeats"] == [repeat("patient_id", 10, (4, 4, 4), fixed=["arm"], over=["week"])]


def test_an_id_that_names_each_row_once_repeats_nothing(shell):
    assert "repeats" not in listed(shell, people=pd.DataFrame({"person_id": range(30), "group": ["a", "b", "c"] * 10}))["people"]


def test_a_column_of_groups_that_nothing_stays_the_same_within_is_not_listed(shell):
    frame = pd.DataFrame({"tissue": ["liver", "brain", "heart"] * 10, "value": range(30)})
    assert "repeats" not in listed(shell, tissues=frame)["tissues"]


def test_the_listing_gives_no_value_of_a_frame(shell):
    frame = mice_frame()
    found = json.dumps(listed(shell, mice=frame)["mice"]["repeats"])
    for value in {*frame["Donor"], *frame["ASD_diagnosis"], *frame["Gender"]}:
        assert f'"{value}"' not in found
