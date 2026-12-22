"""The privacy guard marks every identifier and detail, and reads the levels of the columns that a prompt lists (design iteration 1.153).

The rules made flags for the first four identifiers and the first six details of a prompt, and reject
mode masked those and sent the rest: a table of eight patients left with the last four as they were.
And a dict of a prompt that held a column's name counted as a description of the column, so the
listing of a small frame, {"label": "patient_id", "tag": "id", "levels": ["P042"]}, left unread.
"""

import json
import time
from pathlib import Path

import pytest

from whybook.server import guard

PEOPLE = [("P041", 67, "diabetes"), ("P042", 71, "COPD"), ("P043", 58, "asthma"), ("P044", 80, "stroke"), ("P045", 49, "cancer"), ("P046", 77, "dementia"), ("P047", 63, "epilepsy"), ("P048", 55, "HIV")]
NOTES = "\n".join(f"patient {pid}, aged {age}, diagnosis {diagnosis}" for pid, age, diagnosis in PEOPLE)
# A token of no documented format, so that only the guard's rule for keys finds it: 80 letters and digits.
TOKEN = "A8f3kLm9Qx2Zp7Rt5Vw1Yb4Nc6Hd0Jg" * 2 + "Zz9Yy8Xx7Ww6Vv5Uu4"
# One patient's row as a frame of the kernel, as the view lists it: the kernel lists the levels of a column of up to 6 values.
COLUMNS = [
    {"label": "patient_id", "tag": "id", "levels": ["P042"], "missing": 0},
    {"label": "age", "tag": "int", "min": 67, "max": 67, "levels": ["67"], "missing": 0},
    {"label": "diagnosis", "tag": "cat", "levels": ["diabetes"], "missing": 0},
    {"label": "treatment", "tag": "cat", "levels": ["opioid"], "missing": 0},
]
LISTED = guard.Dataset.from_json({"columns": [{"name": column["label"], "tag": column["tag"], "levels": column["levels"]} for column in COLUMNS]})
YRBS = guard.Dataset.from_json(json.loads((Path(__file__).parent / "data" / "guard_takes.json").read_text())["yrbs"]["dataset"])


async def held_event(text, session):
    """The guard's event and outcome for a prompt in reject mode."""
    events = []
    outcome = await guard.check_prompt(text, guard.Settings(mode="reject", session=session), events.append, to="OpenRouter: x")
    return events[-1], outcome


def test_every_patient_of_a_list_of_eight_is_masked():
    masked = guard.mask(NOTES, guard.check_text(NOTES))
    assert [part for pid, age, _ in PEOPLE for part in (pid, f"aged {age}") if part in masked] == []


async def test_reject_mode_sends_the_list_of_eight_with_none_of_them():
    event, outcome = await held_event(NOTES, "marks-eight")
    assert (outcome.go, event["masked"]) == (True, True)
    assert [pid for pid, _, _ in PEOPLE if pid in outcome.text] == []


async def test_a_masked_prompt_that_still_holds_a_reject_is_held_back():
    # The rule for keys keeps the first 60 characters of the token, which masking does not find as a whole word.
    event, outcome = await held_event(f"patient P042, aged 67, with diabetes\nsession {TOKEN}", "marks-key")
    assert (outcome.go, event["masked"]) == (False, False)


async def test_a_question_about_a_prompt_that_masking_cannot_clean_offers_no_masked_send():
    questions = []

    def emit(event):
        if event["type"] == "guard":
            questions.append(event)
            assert guard.answer(event["id"], "stop", None)

    await guard.check_prompt(f"patient P042, aged 67, with diabetes\nsession {TOKEN}", guard.Settings(mode="ask", session="marks-key-ask"), emit, to="x")
    assert (questions[0]["choices"], questions[0]["masked"]) == (["send", "stop"], None)


@pytest.mark.parametrize("text", [NOTES, "Why does P187 have so much more pain than the others in week 3?"], ids=["eight patients", "one identifier"])
async def test_a_held_event_counts_the_flags_that_its_list_leaves_out(text):
    event, _ = await held_event(text, f"marks-more-{len(text)}")
    flags = guard.check_text(text).flags
    assert (len(event["flags"]), event.get("flags_more")) == (min(len(flags), 12), max(0, len(flags) - 12))


async def test_a_question_counts_the_flags_that_its_list_leaves_out():
    questions = []

    def emit(event):
        if event["type"] == "guard":
            questions.append(event)
            assert guard.answer(event["id"], "stop", None)

    await guard.check_prompt(NOTES, guard.Settings(mode="ask", session="marks-more-ask"), emit, to="x")
    assert questions[0].get("flags_more") == len(guard.check_text(NOTES).flags) - 12


def test_the_listed_levels_of_a_frame_of_one_patient_are_read():
    # As a one-cell answer's prompt holds the frame among its variables.
    prompt = json.dumps({"task": "t", "question": {"text": "What next for this patient?", "type": "descriptive"}, "variables": [{"name": "patient", "kind": "dataframe", "rows": 1, "columns": COLUMNS}]}, indent=1)
    found = guard.check_text(prompt, LISTED)
    assert found.decision != "allow" and "P042" in {flag.text for flag in found.flags}


@pytest.mark.parametrize(
    ("column", "prompt"),
    [
        # A selected column, as the ranking's prompt writes it.
        ("patient_id", {"selected": [{"name": "patient_id", "kind": "id", "parent": "outliers", "levels": ["P042", "P043", "P044"]}], "mode": "do"}),
        # The question of a one-cell answer, when a column has the name of the question's type.
        ("quality", {"task": "t", "question": {"text": "Why did patient P042, aged 67, with diabetes stop the opioid on 2025-03-14?", "type": "quality"}}),
        # A line that a cell printed, in an agent's step, when a column is named text.
        ("text", {"status": "ok", "cell": "[2]", "outputs": [{"kind": "text", "lines": 1, "text": "patient P042, aged 67, with diabetes, stopped the opioid on 2025-03-14"}]}),
        # The source of a code cell, when a column is named code.
        ("code", {"task": "t", "cell": {"label": "[1]", "kind": "code", "source": "# patient P042, aged 67, with diabetes, stopped the opioid on 2025-03-14\nvisits.head()"}}),
    ],
)
def test_a_column_named_as_a_word_of_the_prompt_hides_nothing(column, prompt):
    found = guard.check_text(json.dumps(prompt, indent=1), guard.Dataset.from_json({"columns": [{"name": column}]}))
    assert found.decision != "allow"


LONG_FORM = guard.Dataset.from_json(
    {
        "unit": "patient_id",
        "columns": [
            {"name": "patient_id", "tag": "id"},
            {"name": "age", "tag": "num", "min": 18, "max": 90, "personal": True},
            {"name": "diagnosis", "tag": "cat", "levels": ["diabetes", "asthma"], "personal": True},
            {"name": "cdc_variable", "tag": "cat"},
        ],
    }
)


@pytest.mark.parametrize(
    "prompt",
    [
        # A table of people in long form, as melt gives it: each record names a column under "variable".
        [{"patient_id": "P042", "variable": "age", "value": 67}, {"patient_id": "P042", "variable": "diagnosis", "value": "diabetes"}],
        # The values of a column under a key of the code's own.
        {"column": "patient_id", "values": ["P042", "P043"], "note": "aged 67, with diabetes"},
    ],
)
def test_a_record_that_names_a_column_of_people_under_any_key_is_read(prompt):
    found = guard.check_text(json.dumps(prompt), LONG_FORM)
    assert found.decision != "allow" and "P042" in {flag.text for flag in found.flags}


def test_a_record_that_names_a_column_of_codes_under_any_key_describes_it():
    assert guard.check_text(json.dumps({"variable": "cdc_variable", "codes": ["Q104", "Q105"]}), LONG_FORM).decision == "allow"


def test_the_listed_codes_of_a_codebook_stay_unflagged():
    # Q104 is the code of a question of the survey, which the codebook's column cdc_variable holds.
    prompt = json.dumps({"variables": [{"name": "codebook", "kind": "dataframe", "columns": [{"label": "cdc_variable", "tag": "cat", "levels": ["Q104"]}]}]})
    assert guard.check_text(prompt, YRBS).decision == "allow"


def patients(count):
    """A table of patients, as a cell prints it, each with an identifier."""
    diagnoses = ("diabetes", "COPD", "asthma", "stroke", "cancer", "dementia")
    return "patient_id  age diagnosis\n" + "\n".join(f"P{index:05d}  {40 + index % 50}  {diagnoses[index % 6]}" for index in range(count))


def test_each_of_5000_identifiers_is_masked():
    table = patients(5000)
    masked = guard.mask(table, guard.check_text(table))
    assert [index for index in range(5000) if f"P{index:05d}" in masked] == []


def test_the_time_to_mask_identifiers_grows_in_proportion_to_their_number():
    def seconds(count):
        table = patients(count)
        took = []
        for _ in range(3):
            start = time.perf_counter()
            guard.mask(table, guard.check_text(table))
            took.append(time.perf_counter() - start)
        return min(took)

    # The first check imports the rules for keys.
    guard.check_text("P042 is 41")
    # Four times the identifiers take four times as long, and 16 times when each one is compared with the others.
    assert seconds(8000) < 7 * seconds(2000)
