"""The order rule (design iteration 1.164): a table of samples with many measures asks whether its main variation follows the order of the samples.

de Goffau et al. (2021) found a batch in the order of the samples of the
fetal gut table of Rackaityte et al. (2020), on the first principal
component against the place of each sample. No column held the batch, so
no question could come from a column. An ID that numbers the samples, such
as MouseID in the per-mouse data of Sharon et al. (2019), is an order too,
and measures nothing: "How does MouseID relate to MB_buried?" was offered.
"""

import pytest

from whybook.server.questions.cells import CellInfo, next_steps
from whybook.server.questions.marks import plain
from whybook.server.questions.models import Context

TEXT = "Does the main variation follow the order of the samples?"

SAMPLE_NAMES = [f"{1519 + index // 3}{'DJL'[index % 3]}" for index in range(210)]


def sheet(rows):
    """A sample sheet: a row per sample, a column that names it, and its type."""
    return {
        "rows": rows,
        "columns": {"sample": "text", "order": "int", "type": "cat", "reads": "int"},
        "stats": {"sample": {"unique": rows}, "order": {"unique": rows, "min": 1, "max": rows}, "type": {"unique": 7}, "reads": {"unique": rows}},
    }


def table(rows, samples, tag="num"):
    return {"rows": rows, "columns": {name: tag for name in samples}}


FETAL_GUT = {
    "otus": table(1102, SAMPLE_NAMES + [f"BUFFER{index}" for index in range(14)], "int"),
    "samples": sheet(224),
    "kept": sheet(210),
    "percent": table(1102, SAMPLE_NAMES),
}
FETAL_GUT_CELLS = [("load", ["otus"]), ("sheet", ["samples"]), ("percent", ["kept", "percent"])]


def cells_of(listed):
    return [CellInfo.from_json({"id": cell_id, "label": f"[{index + 1}]", "source": "", "defs": defs}) for index, (cell_id, defs) in enumerate(listed)]


def asked(frames, listed=(), **context):
    steps = next_steps(cells_of(listed), Context.from_json({"frames": frames, "asked": [], **context}), {}, set())
    return {plain(step.text): step for step in steps}


def test_a_table_of_otus_by_samples_with_a_sample_sheet_asks_about_the_order_of_its_samples():
    steps = asked(FETAL_GUT, FETAL_GUT_CELLS)
    assert TEXT in steps
    step = steps[TEXT]
    assert step.code.splitlines()[-1] == "whybook.sample_order(percent)"
    assert step.reasons[0] == "percent holds 210 samples as columns, listed in kept"
    assert step.type == "quality"


def test_the_newest_set_of_samples_is_asked_about_through_its_first_table():
    frames = {
        "samples": sheet(26),
        "fpkm": table(14744, SAMPLE_NAMES[:26]),
        "log_fpkm": table(14744, SAMPLE_NAMES[:26]),
        "by_lane": table(10309, SAMPLE_NAMES[:26]),
    }
    cells = [("sheet", ["samples"]), ("load", ["fpkm"]), ("log", ["log_fpkm"]), ("combat", ["by_lane"])]
    steps = asked(frames, cells)
    assert TEXT in steps
    assert steps[TEXT].code.splitlines()[-1] == "whybook.sample_order(fpkm)"


def test_a_wide_frame_of_numbers_without_a_sample_sheet_asks_nothing():
    # A frame of 1,000 loans by 47 columns of numbers, as in a public notebook of credit risk.
    frames = {"X": table(1000, [f"feature{name}" for name in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTU"])}
    assert TEXT not in asked(frames)


def test_samples_as_rows_with_more_measures_than_samples_ask_about_the_order_of_the_rows():
    frames = {"proteins": table(318, [f"protein{index}" for index in range(4812)])}
    steps = asked(frames, [("load", ["proteins"])])
    assert TEXT in steps
    step = steps[TEXT]
    assert step.code.splitlines()[-1] == 'whybook.sample_order(proteins, samples="rows")'
    assert step.reasons[0] == "proteins holds 318 samples as rows"


def test_a_frame_whose_columns_are_years_is_a_series_over_time_and_asks_nothing():
    frames = {"fertility": table(30, [str(year) for year in range(1960, 2014)])}
    assert TEXT not in asked(frames)


def mice(**stats):
    """The per-mouse data of Sharon et al.: 206 mice, MouseID from 1 to 75 in each round, 41 behaviours and the donor."""
    behaviours = [f"OFT_{name}" for name in "abcdefghij"] + [f"DSI_{name}" for name in "abcdefghijklmnopq"] + [f"SI_{name}" for name in "abcdefghijklmn"]
    columns = {"Round": "num", "MouseID": "num", "Gender": "cat", "Donor": "cat", "ASD_diagnosis": "cat", "MB_buried": "num", **{name: "num" for name in behaviours}}
    counts = {name: {"unique": 150} for name in behaviours}
    return {
        "mice": {
            "rows": 206,
            "columns": columns,
            "stats": {"Round": {"unique": 5, "min": 1, "max": 10}, "MouseID": {"unique": 75, "min": 1, "max": 75, **stats}, "MB_buried": {"unique": 20}, **counts},
        }
    }


MICE_CELLS = [("load", ["mice"])]


def test_mice_numbered_by_an_id_ask_about_their_order_and_not_how_the_id_relates_to_the_outcome():
    steps = asked(mice(), MICE_CELLS, outcome="MB_buried")
    assert "How does MouseID relate to MB_buried?" not in steps
    assert TEXT in steps
    step = steps[TEXT]
    assert step.code.splitlines()[-1] == 'whybook.sample_order(mice, samples="rows", label="MouseID", standardise=True)'
    assert step.reasons[0] == "mice numbers its 206 rows by MouseID, 1 to 75"


def test_an_id_that_names_each_row_once_orders_the_samples():
    steps = asked(mice(unique=206, max=206), MICE_CELLS)
    assert TEXT in steps
    assert steps[TEXT].code.splitlines()[-1] == (
        'whybook.sample_order(mice, samples="rows", label="MouseID", order="MouseID", standardise=True)'
    )


def test_an_id_whose_values_do_not_count_the_samples_is_no_order():
    # IDs from 233 to 25,061 for 206 rows, as the seqn of a survey: their order tells nothing.
    steps = asked(mice(min=233, max=25061), MICE_CELLS, outcome="MB_buried")
    assert TEXT not in steps
    assert "How does MouseID relate to MB_buried?" not in steps


def test_a_frame_with_few_measures_beside_its_id_asks_nothing():
    frames = {"kept": sheet(210)}
    assert TEXT not in asked(frames)


@pytest.mark.parametrize("name, named", [("MouseID", True), ("sample_id", True), ("ID", True), ("SubjectId", True), ("idle_time", False), ("paid", False), ("valid", False)])
def test_a_name_that_says_id(name, named):
    from whybook.server.questions import sample_order

    assert sample_order.is_id_name(name) is named
