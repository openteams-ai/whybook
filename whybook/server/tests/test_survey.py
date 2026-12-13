"""The survey rule (design iteration 1.171): a frame that carries a survey design, and a cell that leaves the design out.

The runs of data-to-paper fitted BRFSS 2015 with no weights, and with the
weights and the clusters the interaction that a paper reported went from
p = 1.9e-7 to p = 0.069. A frame that holds a survey weight, beside strata
or primary sampling units, now asks "Does model2 change with the survey
weights of df?" about a cell that fits a model on it without them, and
``whybook.weighted`` answers with no model. A body weight, such as
``Weight_kg``, asks nothing.
"""

import pytest

from whybook.server.questions import survey
from whybook.server.questions.cells import CellInfo, next_steps
from whybook.server.questions.marks import plain
from whybook.server.questions.models import Context

BRFSS = {"Diabetes_binary": "num", "PhysActivity": "num", "BMI": "num", "Age": "num", "_LLCPWT": "num", "_STSTR": "num", "_PSU": "num"}
BRFSS_STATS = {
    "Diabetes_binary": {"unique": 2, "min": 0, "max": 1},
    "BMI": {"unique": 84, "min": 12, "max": 98},
    "_LLCPWT": {"unique": 200000, "min": 1.181, "max": 30479.7},
    "_STSTR": {"unique": 2251, "min": 11011, "max": 722019},
    "_PSU": {"unique": 200000, "min": 2015000001, "max": 2015023000},
}

# The cells of run A1 of data-to-paper, on a table with the weights.
A1 = [
    ("load", 'df = pd.read_csv("brfss.csv")'),
    ("table0", "df0 = df.groupby('Diabetes_binary')['PhysActivity'].agg(['mean', 'std'])"),
    ("model2", 'model2 = smf.logit("Diabetes_binary ~ PhysActivity*BMI + Age", data=df).fit()'),
]
# The cells of run A4, a model on arrays made from a cleaned frame.
A4 = [
    ("clean", "df_cleaned = df[df.lt(90).all(axis=1)]"),
    (
        "fit",
        "y = df_cleaned['Diabetes_binary']\n"
        "X = df_cleaned[['PhysActivity', 'BMI', 'Age']]\n"
        "X['PhysActivity_BMI'] = df_cleaned['PhysActivity'] * df_cleaned['BMI']\n"
        "X = sm.add_constant(X)\n"
        "logit_model = sm.Logit(y, X)\n"
        "result = logit_model.fit()",
    ),
]


def context(frames=None, **extra):
    frames = frames or {"df": {"rows": 253680, "columns": BRFSS, "stats": BRFSS_STATS}}
    return Context.from_json({"frames": frames, "asked": [], **extra})


def asked(listed, found=None):
    cells = [CellInfo.from_json({"id": cell_id, "label": f"[{index + 1}]", "source": source}) for index, (cell_id, source) in enumerate(listed)]
    return {plain(step.text): step for step in next_steps(cells, found or context(), {}, set())}


def survey_questions(steps):
    return [text for text in steps if "survey weights" in text]


def test_a_model_fitted_on_a_frame_of_a_survey_without_its_weights_asks_whether_they_change_it():
    steps = asked(A1)
    step = steps["Does model2 change with the survey weights of df?"]
    assert step.reasons[0] == "df holds the survey weight _LLCPWT, the strata _STSTR and the PSUs _PSU, and [3] fits model2 without them"
    assert step.code.splitlines()[-1] == 'whybook.weighted(df, "_LLCPWT", strata="_STSTR", psu="_PSU", model=model2)'
    assert (step.placement.kind, step.placement.cell, step.type) == ("new", "model2", "quality")


def test_a_cell_that_has_not_run_asks_nothing_since_its_model_is_not_made_yet():
    cells = [CellInfo.from_json({"id": cell_id, "label": label, "source": source}) for (cell_id, source), label in zip(A1, ["[1]", "[2]", "[ ]"])]
    steps = {plain(step.text) for step in next_steps(cells, context(), {}, set())}
    assert "Does model2 change with the survey weights of df?" not in steps


def test_the_means_of_groups_ask_after_the_model_with_the_outcome_and_its_groups():
    steps = asked(A1)
    assert survey_questions(steps) == ["Does model2 change with the survey weights of df?", "Does [2] change with the survey weights of df?"]
    assert steps["Does [2] change with the survey weights of df?"].code.splitlines()[-1] == (
        'whybook.weighted(df, "_LLCPWT", strata="_STSTR", psu="_PSU", outcome="PhysActivity", by="Diabetes_binary")'
    )


def test_a_model_on_arrays_made_from_a_frame_of_the_survey_asks_about_the_fitted_model():
    frames = {name: {"rows": 253680, "columns": BRFSS, "stats": BRFSS_STATS} for name in ("df", "df_cleaned")}
    step = asked(A1[:1] + A4, context(frames))["Does result change with the survey weights of df_cleaned?"]
    assert step.code.splitlines()[-1] == 'whybook.weighted(df_cleaned, "_LLCPWT", strata="_STSTR", psu="_PSU", model=result)'


def test_of_several_models_in_one_cell_the_first_asks_first():
    cell = (
        "for label, data in variants.items():\n"
        "    a1 = smf.logit(A1_TABLE_3, data=df).fit(disp=0)\n"
        "    a1_main = smf.logit(A1_TABLE_2, data=df).fit(disp=0)\n"
        "    a4 = smf.logit(A4_TABLE_2, data=df[df['BMI'] < 90]).fit(disp=0)"
    )
    assert survey_questions(asked([A1[0], ("variants", cell)])) == [
        "Does a1 change with the survey weights of df?",
        "Does a1_main change with the survey weights of df?",
    ]


@pytest.mark.parametrize(
    "fit",
    [
        'model2 = smf.glm("Diabetes_binary ~ BMI", data=df, family=sm.families.Binomial(), var_weights=df["_LLCPWT"]).fit()',
        'model2 = smf.wls("Diabetes_binary ~ BMI", data=df, weights=df["_LLCPWT"]).fit()',
        'model2 = LogisticRegression().fit(df[["BMI"]], df["Diabetes_binary"], sample_weight=df["_LLCPWT"])',
    ],
)
def test_a_fit_that_passes_the_weights_asks_nothing(fit):
    assert not survey_questions(asked([A1[0], ("fit", fit)]))


def test_a_notebook_that_imports_a_survey_package_asks_nothing():
    assert not survey_questions(asked([("import", "from samplics.estimation import TaylorEstimator"), *A1]))


@pytest.mark.parametrize(
    "fit, call",
    [
        ("clf = LogisticRegression().fit(df[['BMI', 'Age']], df['Diabetes_binary'])", 'outcome="Diabetes_binary")'),
        ("test = stats.ttest_ind(df[df['PhysActivity'] == 1]['BMI'], df[df['PhysActivity'] == 0]['BMI'])", 'outcome="BMI", by="PhysActivity")'),
    ],
)
def test_a_fit_of_scikit_learn_and_a_test_of_scipy_ask_about_their_outcome(fit, call):
    steps = asked([A1[0], ("fit", fit)])
    (text,) = survey_questions(steps)
    assert text == "Does [2] change with the survey weights of df?"
    assert steps[text].code.splitlines()[-1].endswith(call)


def test_a_frame_with_strata_and_psus_but_a_body_weight_asks_nothing():
    columns = {"Weight_kg": "num", "SDMVSTRA": "int", "SDMVPSU": "int", "BMI": "num"}
    stats = {"Weight_kg": {"unique": 900, "min": 3.2, "max": 242.1}}
    frames = {"df": {"rows": 9000, "columns": columns, "stats": stats}}
    assert not survey_questions(asked([("fit", 'model2 = smf.ols("BMI ~ Weight_kg", data=df).fit()')], context(frames)))


@pytest.mark.parametrize("name, low, high", [("weight", 40.1, 151.2), ("wt", 3.2, 242.1), ("Weight", 88.0, 410.0)])
def test_a_body_weight_alone_asks_nothing(name, low, high):
    frames = {"df": {"rows": 400, "columns": {name: "num", "height": "num"}, "stats": {name: {"unique": 300, "min": low, "max": high}}}}
    assert not survey_questions(asked([("fit", f'model2 = smf.ols("height ~ {name}", data=df).fit()')], context(frames)))


def test_the_survey_weight_beside_a_body_weight_is_the_one_whose_values_span_orders_of_magnitude():
    columns = {"BMXWT": "num", "WTMEC2YR": "num", "SDMVSTRA": "int", "SDMVPSU": "int", "BPXSY1": "num"}
    stats = {"BMXWT": {"unique": 900, "min": 3.2, "max": 242.1}, "WTMEC2YR": {"unique": 9000, "min": 0, "max": 242386.7}}
    assert survey.design_of("nhanes", context({"nhanes": {"rows": 9000, "columns": columns, "stats": stats}})) == survey.Design(
        "nhanes", "WTMEC2YR", "SDMVSTRA", "SDMVPSU"
    )


def test_a_model_on_a_frame_with_a_weight_alone_asks_with_the_weight_named():
    columns = {"boy": "int", "agepreg": "num", "finalwgt": "num"}
    stats = {"finalwgt": {"unique": 7000, "min": 118.7, "max": 261879.9}}
    found = context({"live": {"rows": 8782, "columns": columns, "stats": stats}})
    step = asked([("fit", 'results = smf.logit("boy ~ agepreg", data=live).fit()')], found)["Does results change with the survey weights of live?"]
    assert step.reasons[0] == "live holds the survey weight finalwgt, and [1] fits results without it"
    assert step.code.splitlines()[-1] == 'whybook.weighted(live, "finalwgt", model=results)'


def test_a_weight_alone_counts_when_its_values_span_orders_of_magnitude():
    columns = {"y": "num", "x": "num", "finalwgt": "num"}
    stats = {"finalwgt": {"unique": 7000, "min": 118.7, "max": 261879.9}}
    found = context({"live": {"rows": 9000, "columns": columns, "stats": stats}})
    assert survey.design_of("live", found) == survey.Design("live", "finalwgt")
    assert survey.design_of("live", found, alone=False) is None


def test_a_weight_beside_psus_and_their_strata_counts_with_both():
    columns = {"y": "num", "WTFA": "num", "PSTRAT": "int", "PPSU": "int"}
    stats = {"WTFA": {"unique": 25000, "min": 212.4, "max": 71409.2}}
    assert survey.design_of("nhis", context({"nhis": {"rows": 30000, "columns": columns, "stats": stats}})) == survey.Design("nhis", "WTFA", "PSTRAT", "PPSU")


def test_a_weight_named_column_without_its_values_asks_nothing_as_in_a_frame_of_more_than_400_columns():
    columns = {"y": "num", "WTFA": "num", "PSTRAT": "int", "PPSU": "int"}
    assert survey.design_of("nhis", context({"nhis": {"rows": 30000, "columns": columns}})) is None


def test_strata_count_only_beside_psus_and_the_final_weight_comes_first():
    # The pregnancies of NSFG 2002: trimestr is a question of the survey, and finalwgt its analysis weight.
    columns = {"birthwgt_lb": "num", "trimestr": "num", "basewgt": "num", "adj_mod_basewgt": "num", "finalwgt": "num", "sest": "num"}
    stats = {
        "birthwgt_lb": {"unique": 15, "min": 0, "max": 15},
        "basewgt": {"unique": 2400, "min": 64.6, "max": 99707.8},
        "adj_mod_basewgt": {"unique": 2400, "min": 71.2, "max": 131488.1},
        "finalwgt": {"unique": 2400, "min": 118.7, "max": 261879.9},
    }
    found = context({"preg": {"rows": 13593, "columns": columns, "stats": stats}})
    assert survey.design_of("preg", found) == survey.Design("preg", "finalwgt")


def test_a_column_of_a_wild_type_sample_counts_only_beside_psus():
    # A matrix of RNA counts names a sample of the wild type WT_Ctl-No-IR_1, with counts from 0 to 141,000.
    columns = {"WT_Ctl-No-IR_1": "int", "KO_Ctl-No-IR_1": "int"}
    stats = {"WT_Ctl-No-IR_1": {"unique": 5000, "min": 0, "max": 141000}}
    assert survey.design_of("counts", context({"counts": {"rows": 30000, "columns": columns, "stats": stats}})) is None


@pytest.mark.parametrize("name", ["_LLCPWT", "WTMEC2YR", "WTFA", "finalwgt", "pspwght", "wtssall", "perwt", "weight", "sampling_weight"])
def test_a_name_whose_parts_name_a_weight(name):
    assert survey.is_weight_name(name)


@pytest.mark.parametrize("name", ["Weight_kg", "totalwgt_lb", "birthwgt_oz", "body_weight", "height", "waist", "newt_count"])
def test_a_name_of_a_body_weight_or_of_no_weight(name):
    assert not survey.is_weight_name(name)


@pytest.mark.parametrize("name", ["_STSTR", "SDMVSTRA", "PSTRAT", "VARSTR", "stratum", "strata"])
def test_a_name_of_strata(name):
    assert survey.is_strata_name(name)


@pytest.mark.parametrize("name", ["_PSU", "SDMVPSU", "PPSU", "VARPSU", "psu"])
def test_a_name_of_primary_sampling_units(name):
    assert survey.is_psu_name(name)


@pytest.mark.parametrize("name", ["street", "string_col", "strength", "pseudo", "cluster"])
def test_a_name_of_no_part_of_a_design(name):
    assert not survey.is_strata_name(name) and not survey.is_psu_name(name)


@pytest.mark.parametrize(
    "low, high, kind",
    [(1.181, 30479.7, "raw"), (0, 242386.7, "raw"), (0.03, 4.0, "normalised"), (40.1, 151.2, None), (3.2, 242.1, None), (500, 5000, None), (0.001, 0.2, None)],
)
def test_the_values_of_a_survey_weight(low, high, kind):
    assert survey.weight_values(low, high) == kind
