"""The rule of a date inside sample IDs (design iteration 1.170): a code inside the IDs, crossed with the groups.

In PanSeer (Chen et al. 2020), the six digits after TSH-PL in every sample
ID read as a date, and no pre-diagnosis sample shares a code with a healthy
sample. The groups are lists of IDs, healthy_samples, post_diagnosis_samples
and pre_diagnosis_samples, and no column holds the code, so the batch rule
had nothing to ask about. The kernel's listing now finds the date, and
"Worth asking next" asks "Is the date code in the sample IDs confounded with
the groups?", which ``whybook.code_in_ids`` answers with no model.
"""

import json
from pathlib import Path

import pandas as pd
import pytest

from whybook.server.questions import id_codes
from whybook.server.questions.cells import CellInfo, next_steps
from whybook.server.questions.marks import plain
from whybook.server.questions.models import Context

from .kernel_call import run

CASES = json.loads((Path(__file__).parent / "data" / "id_codes.json").read_text())

# The codes of PanSeer's groups and their counts of samples, from the authors' sample lists.
PANSEER = {
    "healthy_samples": {"180309": 2, "180316": 48, "180323": 37, "180410": 21, "180417": 31, "180424": 17, "180703": 10, "180706": 13, "181128": 93, "181205": 142},
    "post_diagnosis_samples": {"171221": 11, "180504": 68, "180508": 51, "180510": 83, "181205": 10},
    "pre_diagnosis_samples": {"180123": 24, "180513": 109, "180516": 58},
}


def panseer_lists():
    """Lists of IDs with PanSeer's codes and counts: TSH-PL, the code, and a serial of three digits that each code numbers on."""
    serials: dict[str, int] = {}
    lists = {}
    for name, codes in PANSEER.items():
        ids = []
        for code, count in codes.items():
            for _ in range(count):
                serials[code] = serials.get(code, 0) + 1
                ids.append(f"TSH-PL{code}{serials[code]:03d}")
        lists[name] = ids
    return lists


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


def context_of(listing, **extra):
    """The context that the view sends: the dates inside IDs by variable (src/model/idcodes.ts)."""
    ids = {}
    for name, variable in listing.items():
        entry = {}
        if "id_code" in variable:
            entry["index" if variable["kind"] == "dataframe" else "items"] = variable["id_code"]
        columns = {column["label"]: column["id_code"] for column in variable.get("columns", []) if "id_code" in column}
        if columns:
            entry["columns"] = columns
        if entry:
            ids[name] = entry
    return Context.from_json({"asked": [], **extra, "ids": ids})


def asked(listed_cells, context):
    cells = [CellInfo.from_json({"id": cell_id, "label": f"[{index + 1}]", "source": source}) for index, (cell_id, source) in enumerate(listed_cells)]
    return {plain(step.text): step for step in next_steps(cells, context, {}, set())}


def lines(capsys):
    return capsys.readouterr().out.strip().splitlines()


# Where the date sits: the listing keeps the rule of whybook.design.id_date, which test_design.py checks on the same cases.


@pytest.mark.parametrize("case", CASES, ids=[case["case"] for case in CASES])
def test_the_listing_finds_the_date_inside_the_ids_of_each_case(shell, case):
    found = listed(shell, ids=case["ids"])["ids"].get("id_code")
    expected = case["found"]
    assert ({key: found[key] for key in expected} if found else None) == expected


def test_the_listing_finds_the_date_in_the_index_of_a_frame_and_in_a_column_of_ids(shell):
    ids = [item for items in panseer_lists().values() for item in items]
    info = pd.DataFrame({"Sample Type": ["Healthy"] * 414 + ["Post-Diagnosis"] * 223 + ["Pre-Diagnosis"] * 191}, index=ids)
    found = listed(shell, info=info, sheet=info.reset_index(names="sample"))
    expected = {"format": "YYMMDD", "digits": 6, "run": 0, "codes": 17, "ids": 828, "of": 828}
    assert found["info"]["id_code"] == expected
    assert [column.get("id_code") for column in found["sheet"]["columns"]] == [expected, None]


def test_the_listing_names_the_lists_of_ids_that_share_no_id_as_groups(shell):
    lists = panseer_lists()
    healthy = lists["healthy_samples"]
    found = listed(shell, **lists, negative_leavein=healthy[:207], negative_leaveout=healthy[207:], every_sample=sum(lists.values(), []))
    groups = ["healthy_samples", "post_diagnosis_samples", "pre_diagnosis_samples"]
    for name in groups:
        assert found[name]["id_code"]["groups"] == groups
        assert (found[name]["id_code"]["group_codes"], found[name]["id_code"]["group_ids"]) == (17, 828)
    # Halves of one group, and a list of every ID, are no groups.
    assert all("groups" not in found[name]["id_code"] for name in ("negative_leavein", "negative_leaveout", "every_sample"))


def test_the_listing_reads_no_list_of_more_than_20000_ids(shell):
    days = pd.date_range("2018-01-01", periods=40).strftime("%y%m%d")
    found = listed(shell, ids=[f"S{days[n % 40]}{n:05d}" for n in range(20_001)], fewer=[f"S{days[n % 40]}{n:05d}" for n in range(20_000)])
    assert "id_code" not in found["ids"]
    assert found["fewer"]["id_code"]["codes"] == 40


def test_the_listing_counts_a_sample_on_many_rows_of_a_long_table_once(shell):
    days = pd.date_range("2018-01-01", periods=20).strftime("%y%m%d")
    long = pd.DataFrame({"sample": [f"S{day}001" for day in days] * 50, "value": range(1000)})
    found = listed(shell, long=long)["long"]["columns"][0]["id_code"]
    assert (found["codes"], found["ids"], found["of"]) == (20, 20, 20)


def test_the_listing_finds_the_date_in_many_ids_beside_ids_of_another_form(shell):
    dated = [f"TSH-PL18{month:02d}{day:02d}{serial:03d}" for month in (3, 6, 9, 12) for day in (5, 12, 19) for serial in range(500)]
    tissues = [f"BC_Lung_ND{n}" for n in range(5000)]
    found = listed(shell, info=pd.DataFrame({"x": range(11_000)}, index=dated + tissues))["info"]["id_code"]
    assert found == {"format": "YYMMDD", "digits": 6, "run": 0, "codes": 12, "ids": 6000, "of": 11_000}


class Unread:
    """An array that has not been computed: its length is not known, and its items cannot be read."""

    dtype = "object"

    def __init__(self, length):
        self.shape = (length,)

    def __iter__(self):
        raise RuntimeError("not computed")


@pytest.mark.parametrize("length", [None, 10])
def test_an_array_whose_ids_cannot_be_read_keeps_its_entry(shell, length):
    found = listed(shell, lazy=Unread(length))["lazy"]
    assert (found["kind"], "error" in found) == ("array", False)


def test_the_listing_finds_no_date_in_many_ids_of_genes(shell):
    genes = [f"ENSG{n:011d}" for n in range(100_000, 106_000)]
    assert "id_code" not in listed(shell, expression=pd.DataFrame({"x": range(6000)}, index=genes))["expression"]


def test_the_listing_gives_no_id_and_no_code(shell):
    found = listed(shell, **panseer_lists())
    text = json.dumps([found[name] for name in PANSEER])
    assert "TSH" not in text and "181205" not in text and "180513" not in text


# The question in Worth asking next.

PANSEER_CELLS = [
    ("lists", "healthy_samples = [...]\npost_diagnosis_samples = [...]\npre_diagnosis_samples = [...]"),
    ("split", "negative_leavein = list(healthy_samples[:207])"),
]


def test_lists_of_ids_whose_codes_split_the_groups_ask_whether_the_date_code_is_confounded_with_them(shell):
    steps = asked(PANSEER_CELLS, context_of(listed(shell, **panseer_lists())))
    step = steps["Is the date code in the sample IDs confounded with the groups?"]
    assert step.reasons[0] == "the 828 IDs of healthy_samples, post_diagnosis_samples and pre_diagnosis_samples hold 17 dates of 6 digits"
    assert step.code.splitlines()[-1] == (
        'whybook.code_in_ids({"healthy": healthy_samples, "post_diagnosis": post_diagnosis_samples, "pre_diagnosis": pre_diagnosis_samples})'
    )
    assert step.type == "quality"


def test_the_answer_says_which_groups_share_no_code(shell, capsys):
    lists = panseer_lists()
    step = asked(PANSEER_CELLS, context_of(listed(shell, **lists)))["Is the date code in the sample IDs confounded with the groups?"]
    exec(step.code, dict(lists))  # noqa: S102  the view runs the same code in the kernel
    assert lines(capsys) == [
        "In the 828 IDs, the first 6 of the 9 digits after TSH-PL read as a date, YYMMDD: 17 codes from 2017-12-21 to 2018-12-05.",
        "16 of 17 codes hold one group only.",
        "10 post_diagnosis samples share code 181205 with 142 healthy samples.",
        "No pre_diagnosis sample shares a code with any healthy sample.",
        "No pre_diagnosis sample shares a code with any post_diagnosis sample.",
    ]


def test_lists_whose_ids_spell_their_group_before_a_date_are_groups_of_one_form(shell, capsys):
    lists = {
        "control_ids": [f"CTRL_{day}_{n:02d}" for day in ("180513", "180601") for n in range(1, 7)],
        "case_ids": [f"CASE_{day}_{n:02d}" for day in ("180601", "180715") for n in range(1, 7)],
    }
    step = asked(PANSEER_CELLS, context_of(listed(shell, **lists)))["Is the date code in the sample IDs confounded with the groups?"]
    exec(step.code, dict(lists))  # noqa: S102  the view runs the same code in the kernel
    assert lines(capsys)[-1] == "6 case samples share code 180601 with 6 control samples."


def test_lists_that_each_hold_one_code_of_their_own_ask_nothing_since_the_code_names_the_group(shell):
    found = listed(shell, cases=[f"S180513{n:03d}" for n in range(20)], controls=[f"S180514{n:03d}" for n in range(20)])
    assert found["cases"]["id_code"]["groups"] == ["cases", "controls"]
    assert not [text for text in asked(PANSEER_CELLS, context_of(found)) if "date code" in text]


def test_lists_whose_ids_hold_one_code_ask_nothing(shell):
    found = listed(shell, cases=[f"S180513{n:03d}" for n in range(20)], controls=[f"S180513{n:03d}" for n in range(20, 40)])
    assert not [text for text in asked(PANSEER_CELLS, context_of(found)) if "date code" in text]


def test_lists_whose_ids_each_hold_their_own_date_ask_nothing(shell):
    days = pd.date_range("2018-01-01", periods=40).strftime("%y%m%d")
    found = listed(shell, cases=[f"S{day}001" for day in days[:20]], controls=[f"S{day}001" for day in days[20:]])
    assert not [text for text in asked(PANSEER_CELLS, context_of(found)) if "date code" in text]


def test_a_long_table_whose_samples_each_hold_their_own_date_asks_nothing(shell):
    days = pd.date_range("2018-01-01", periods=20).strftime("%y%m%d")
    long = pd.DataFrame({"sample": [f"S{day}001" for day in days] * 50, "group": (["case"] * 10 + ["control"] * 10) * 50})
    found = listed(shell, long=long)
    frames = {"long": {"rows": 1000, "columns": {"sample": "text", "group": "cat"}, "stats": {"sample": {"unique": 20}, "group": {"unique": 2}}}}
    cells = [("rates", "long[long['group'] == 'case']")]
    assert not [text for text in asked(cells, context_of(found, frames=frames)) if "date code" in text]


def test_a_frame_whose_ids_hold_a_date_asks_about_the_groups_that_a_cell_compares(shell):
    ids = [item for items in panseer_lists().values() for item in items]
    info = pd.DataFrame({"Sample Type": ["Healthy"] * 414 + ["Post-Diagnosis"] * 223 + ["Pre-Diagnosis"] * 191}, index=ids)
    found = listed(shell, info=info)
    frames = {"info": {"rows": 828, "columns": {"Sample Type": "cat"}, "stats": {"Sample Type": {"unique": 3}}}}
    cells = [("load", "info = pd.read_csv('info.csv', index_col=0)"), ("rates", "info.groupby('Sample Type').size()")]
    step = asked(cells, context_of(found, frames=frames))["Is the date code in the IDs of info confounded with Sample Type?"]
    assert step.reasons[0] == "the 828 IDs of info hold 17 dates of 6 digits, and the analysis compares Sample Type"
    assert step.code.splitlines()[-1] == 'whybook.code_in_ids(info, "Sample Type")'


def test_a_column_of_ids_asks_with_the_column_named(shell):
    ids = [item for items in panseer_lists().values() for item in items]
    sheet = pd.DataFrame({"sample": ids, "group": ["Healthy"] * 414 + ["Post"] * 223 + ["Pre"] * 191})
    found = listed(shell, sheet=sheet)
    frames = {"sheet": {"rows": 828, "columns": {"sample": "text", "group": "cat"}, "stats": {"sample": {"unique": 828}, "group": {"unique": 3}}}}
    cells = [("rates", "sheet[sheet['group'] == 'Pre']")]
    step = asked(cells, context_of(found, frames=frames))["Is the date code in sample confounded with group?"]
    assert step.code.splitlines()[-1] == 'whybook.code_in_ids(sheet, "group", ids="sample")'


def test_a_frame_whose_ids_hold_a_date_asks_nothing_when_no_cell_compares_its_columns(shell):
    ids = [item for items in panseer_lists().values() for item in items]
    found = listed(shell, info=pd.DataFrame({"Sample Type": ["Healthy"] * 414 + ["Post"] * 223 + ["Pre"] * 191}, index=ids))
    frames = {"info": {"rows": 828, "columns": {"Sample Type": "cat"}, "stats": {"Sample Type": {"unique": 3}}}}
    assert not [text for text in asked([("look", "info.head()")], context_of(found, frames=frames)) if "date code" in text]


def test_the_groups_are_named_without_the_word_that_every_list_ends_with():
    assert id_codes.labels(["healthy_samples", "post_diagnosis_samples", "pre_diagnosis_samples"]) == ["healthy", "post_diagnosis", "pre_diagnosis"]
    assert id_codes.labels(["casesIds", "controlsIds"]) == ["cases", "controls"]
    assert id_codes.labels(["ids_case", "ids_control"]) == ["case", "control"]
    assert id_codes.labels(["train", "test"]) == ["train", "test"]
