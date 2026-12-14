"""A column goes against the outcome only from a frame whose rows match the outcome's rows, and once.

The R notebook that an agent made for "Would I get the same results in R?"
offered "How does Variance relate to wt82_71?". Variance is a column of
core_estimates_R, the table of the model's estimates that a cell printed:
its two rows are two ways to compute a variance, not two people. A table of
results holds neither the outcome nor a key of the outcome's frame, so no
row of it matches a row of the data.

The Brazil fires notebook (research/paper_reproductions/case-fires-brazil.md)
checks its panel ``d`` against the sources in loops of [2], which leave
``sub``, ``match`` and ``q`` with the panel's columns. Worth asking next
listed "How does post2021_cobertura_metodologia relate to hosp?" once for
each frame. Asked, the question fitted ``match``, which has no row, and
failed with "ValueError: zero-size array to reduction operation maximum
which has no identity", where [5] models ``d``.
"""

from whybook.server.questions.cells import CellInfo, next_steps
from whybook.server.questions.models import Context
from whybook.server.questions.marks import plain

ESTIMATES = ("Variance", "Adjusted difference (kg)", "95% CI lower", "p-value")
PANEL = {"state": "cat", "year": "int", "hosp": "int", "pop": "int", "fires": "int", "post2021_cobertura_metodologia": "int"}
# The frames of the fires notebook after Run all, in the order of the kernel's listing: the last row that [2] checks
# against the panel is DATASUS's "Total", which matches no state, so match has no row.
FIRES = {
    "frames": {
        "d": {"rows": 324, "columns": PANEL},
        "match": {"rows": 0, "columns": PANEL},
        "sub": {"rows": 243, "columns": {**PANEL, "fire_k": "num"}},
        "q": {"rows": 1, "columns": PANEL},
    },
    "outcome": "hosp",
    "used": ["d", "match", "sub", "q", "state", "year", "hosp", "pop", "fires", "fire_k"],
}
FIRES_CELLS = [
    CellInfo(
        "c2",
        "[2]",
        "for row in rows[1:]:\n    match = d[d.state.map(norm) == norm(row[0])]\n    if match.empty:\n        continue",
        defs=("match", "q", "row", "sub"),
        uses=("d", "norm", "rows"),
    ),
    CellInfo(
        "c5",
        "[5]",
        "for label, sub, formula in [(str(i + 1), d, f) for i, f in enumerate(forms)]:\n"
        "    model = smf.negativebinomial(formula, sub, offset=np.log(sub['pop']))\n    m = model.fit(method='bfgs', maxiter=3000, disp=False)",
        defs=("formula", "label", "m", "model", "sub"),
        uses=("d", "forms", "np", "smf", "sub"),
        formulas=("hosp ~ fire_k + C(state)", "hosp ~ fire_k + C(state)+C(year)"),
    ),
]


def offered(context):
    cells = [CellInfo("c5", "[5]", "fit_R <- lm(wt82_71 ~ qsmk + age, data=analysis_R)")]
    return {plain(step.text) for step in next_steps(cells, Context.from_json(context), {}, set())}


def test_a_table_of_estimates_offers_none_of_its_columns_against_the_outcome():
    texts = offered(
        {
            "frames": {
                "analysis_R": {"rows": 1566, "columns": {"qsmk": "int", "wt82_71": "num", "age": "int", "sbp": "num"}},
                "core_estimates_R": {"rows": 2, "columns": {"Variance": "cat", "Adjusted difference (kg)": "num", "95% CI lower": "num", "p-value": "num"}},
            },
            "outcome": "wt82_71",
            "used": ["qsmk", "age"],
            "language": "r",
        }
    )
    assert "How does sbp relate to wt82_71?" in texts
    assert not texts & {f"How does {column} relate to wt82_71?" for column in ESTIMATES}


def test_a_frame_with_the_unit_offers_its_columns_and_a_table_of_results_does_not():
    texts = offered(
        {
            "frames": {
                "nhefs": {"rows": 1629, "columns": {"seqn": "id", "wt82_71": "num", "qsmk": "int"}},
                "visits": {"rows": 3000, "columns": {"seqn": "id", "bmi": "num"}},
                "result": {"rows": 1, "columns": {"Estimate": "num", "95% CI lower": "num"}},
            },
            "outcome": "wt82_71",
            "unit": "seqn",
        }
    )
    assert {"How does qsmk relate to wt82_71?", "How does bmi relate to wt82_71?"} <= texts
    assert not texts & {"How does Estimate relate to wt82_71?", "How does 95% CI lower relate to wt82_71?"}


def test_a_column_that_several_frames_hold_gives_one_question():
    texts = [plain(step.text) for step in next_steps(FIRES_CELLS, Context.from_json(FIRES), {}, set())]
    assert texts.count("How does post2021_cobertura_metodologia relate to hosp?") == 1


def relate(cells, context, column):
    """The question of how ``column`` relates to the outcome, from Worth asking next."""
    text = f"How does {column} relate to {context['outcome']}?"
    [step] = [step for step in next_steps(cells, Context.from_json(context), {}, set()) if plain(step.text) == text]
    return step


def test_the_answer_fits_the_frame_that_the_analysis_models():
    code = relate(FIRES_CELLS, FIRES, "post2021_cobertura_metodologia").code
    assert 'smf.ols("hosp ~ post2021_cobertura_metodologia", data=d).fit()' in code


def test_the_answer_fits_the_data_of_the_model_before_a_smaller_frame():
    cells = [CellInfo("c3", "[3]", 'fit = smf.ols("y ~ x", data=panel).fit()', defs=("fit",), uses=("panel", "smf"), formulas=("y ~ x",))]
    context = {
        "frames": {"panel": {"rows": 300, "columns": {"y": "num", "x": "num", "z": "num"}}, "means": {"rows": 30, "columns": {"y": "num", "z": "num"}}},
        "outcome": "y",
        "used": ["x"],
    }
    assert 'smf.ols("y ~ z", data=panel).fit()' in relate(cells, context, "z").code


def test_a_column_that_the_data_of_the_model_cannot_join_goes_on_the_frame_it_comes_from():
    # The CXCL13 case: the Cox model reads d_os, outcome columns of df with no key, and the patients' table joins onto df.
    cells = [
        CellInfo(
            "c9",
            "[9]",
            "d_os = df.dropna(subset=cols)[cols]\nfit = smf.phreg('OS_time60 ~ CXCL13_group + Sex', d_os, status=d_os.OS_event60.values).fit()",
            defs=("d_os", "fit"),
            uses=("cols", "df", "smf"),
            formulas=("OS_time60 ~ CXCL13_group + Sex",),
        )
    ]
    held = {"OS_time60": "num", "OS_event60": "int", "CXCL13_group": "cat", "Sex": "cat"}
    context = {
        "frames": {
            "df": {"rows": 411, "columns": {"Patient_ID": "id", **held}},
            "pat": {"rows": 411, "columns": {"Patient_ID": "id", "Buffa_Hypoxia_Score": "num"}},
            "d_os": {"rows": 404, "columns": held},
        },
        "outcome": "OS_time60",
        "used": ["OS_event60", "CXCL13_group", "Sex"],
    }
    steps = {plain(step.text): step.code for step in next_steps(cells, Context.from_json(context), {}, set())}
    assert "_buffa_hypoxia_score_vs_os_time60_data = df\n" in (steps.get("How does Buffa_Hypoxia_Score relate to OS_time60?") or "")


def test_without_a_model_the_answer_fits_the_smallest_frame_with_rows():
    context = {
        "frames": {"visits": {"rows": 120, "columns": {"y": "num", "x": "num"}}, "left": {"rows": 0, "columns": {"y": "num", "x": "num"}}},
        "outcome": "y",
    }
    assert 'smf.ols("y ~ x", data=visits).fit()' in relate([], context, "x").code


def test_a_column_of_a_frame_with_no_rows_alone_gets_no_question():
    context = {
        "frames": {"visits": {"rows": 120, "columns": {"y": "num", "x": "num"}}, "left": {"rows": 0, "columns": {"y": "num", "x": "num", "z": "num"}}},
        "outcome": "y",
    }
    texts = {plain(step.text) for step in next_steps([], Context.from_json(context), {}, set())}
    assert "How does z relate to y?" not in texts


def test_a_column_that_the_fitted_frame_lacks_joins_from_a_frame_with_rows():
    context = {
        "frames": {
            "left": {"rows": 0, "columns": {"id": "id", "bmi": "num"}},
            "visits": {"rows": 400, "columns": {"id": "id", "y": "num"}},
            "people": {"rows": 40, "columns": {"id": "id", "bmi": "num"}},
        },
        "outcome": "y",
        "unit": "id",
    }
    code = relate([], context, "bmi").code
    assert '.merge(people.groupby("id", as_index=False, observed=True)["bmi"].mean(), on="id", how="left")' in code
