"""The values that show after the other chips of their cell (design iteration 1.165).

In the three published analyses that the owner opened in Whybook, chips
such as ``nrows 2``, ``ncols 1`` and ``sharex True`` of ``plt.subplots``,
``divide ignore`` of ``np.errstate``, ``item Taxonomy`` of ``pop`` and
``return_sorted False`` of lowess stood beside, and before, the values that
change a result, such as ``MIN_READS 100``. They stay, after the others,
and under the cap of six chips a cell they give way to the others. A value
of a class names the class, as a default of a class does: ``errstate``, not
``__init__``.
"""

import pytest

from .kernel_call import run

ABSENT = object()


@pytest.fixture
def shell():
    """An IPython shell with numpy, pandas, matplotlib and statsmodels' lowess, and a small table."""
    from IPython.core.interactiveshell import InteractiveShell
    from traitlets.config import Config

    config = Config()
    config.HistoryManager.hist_file = ":memory:"
    shell = InteractiveShell.instance(config=config)
    # IPython's one instance, which the demo's state of conftest.py runs in too.
    before = dict(shell.user_ns)
    signatures = vars(shell).pop("_whybook_signatures", ABSENT)
    result = shell.run_cell(
        "\n".join(
            [
                "import matplotlib",
                "matplotlib.use('Agg')",
                "import matplotlib.pyplot as plt",
                "import numpy as np",
                "import pandas as pd",
                "from statsmodels.nonparametric.smoothers_lowess import lowess",
                # The table after its cell popped the column Taxonomy, as the kernel holds it when the analysis runs.
                "table = pd.DataFrame({'S1': [1, 2]}, index=['OTU_1', 'total'])",
                "values = np.array([1.0, 2.0, 0.0])",
                "xs = np.array([0.0, 1.0, 2.0])",
            ]
        ),
        silent=True,
    )
    assert result.success, result.error_in_exec
    yield shell
    shell.run_cell("plt.close('all')", silent=True)
    shell.user_ns.clear()
    shell.user_ns.update(before)
    if signatures is not ABSENT:
        shell._whybook_signatures = signatures


def chips(shell, source):
    analysis = run(shell, "analyze_cells", {"cells": [{"id": "x", "source": source}]})["cells"]["x"]
    return [(decision["name"], decision["value"]) for decision in analysis["decisions"]]


def test_the_layout_of_a_figure_comes_after_the_other_values_of_its_cell(shell):
    source = "fig, axes = plt.subplots(2, 1, figsize=(9, 5), sharex=True)\nMIN_READS = 100"
    assert chips(shell, source) == [("MIN_READS", "100"), ("nrows", "2"), ("ncols", "1"), ("sharex", "True")]


def test_the_options_that_silence_warnings_come_after_the_other_values(shell):
    source = "with np.errstate(divide='ignore', invalid='ignore'):\n    ratio = np.quantile(values, 0.75) / values"
    assert chips(shell, source) == [("q", "0.75"), ("divide", "'ignore'"), ("invalid", "'ignore'")]


def test_a_value_of_a_class_names_the_class(shell):
    analysis = run(shell, "analyze_cells", {"cells": [{"id": "x", "source": "with np.errstate(divide='ignore'):\n    ratio = 1 / values"}]})
    (divide,) = analysis["cells"]["x"]["decisions"]
    assert (divide["function"], divide["param"]) == ("errstate", "divide")


def test_the_values_that_name_what_a_call_works_on_come_after_the_other_values(shell):
    source = "\n".join(
        [
            "taxonomy = table.pop('Taxonomy')",
            "otus = table[table.index.str.startswith('OTU_')]",
            "MIN_READS = 100",
        ]
    )
    assert chips(shell, source) == [("MIN_READS", "100"), ("item", "'Taxonomy'"), ("pat", "'OTU_'")]


def test_the_order_of_lowess_s_result_comes_after_its_span(shell):
    source = "fitted = lowess(values, xs, return_sorted=False, frac=0.75)"
    assert chips(shell, source) == [("frac", "0.75"), ("return_sorted", "False")]


def test_under_the_cap_of_six_chips_the_layout_gives_way_to_the_other_values(shell):
    source = "fig, ax = plt.subplots(1, 2, sharey=True)\n" + "\n".join(f"{name} = {value}" for value, name in enumerate("ABCDEF", start=1))
    assert chips(shell, source) == [("A", "1"), ("B", "2"), ("C", "3"), ("D", "4"), ("E", "5"), ("F", "6")]


def test_another_value_of_a_class_goes_into_the_call_of_the_class(shell):
    # Named __init__, the value of a class matched no call of the cell, and a value typed for it gave no question.
    from whybook.server.questions.cells import CellInfo, Decision, decision_options
    from whybook.server.questions.models import Context

    source = "with np.errstate(divide='ignore'):\n    ratio = 1 / values"
    analysis = run(shell, "analyze_cells", {"cells": [{"id": "x", "source": source}]})
    (divide,) = analysis["cells"]["x"]["decisions"]
    cell = CellInfo.from_json({"id": "x", "label": "[1]", "source": source})
    options = decision_options(cell, Decision.from_json(divide), Context(), value="'warn'")["options"]
    assert [option["code"].splitlines()[-2] for option in options] == ["with np.errstate(divide='warn'):"]
