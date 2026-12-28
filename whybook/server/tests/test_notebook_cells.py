"""The cells of the notebook that a model reads with a question, and the tool that opens the others."""

import json

import pytest

from whybook.server import agent, notebook_cells
from whybook.server.config import Whybook
from whybook.server.questions.models import InvalidRequest
from whybook.server.solve import SolveRequest

from .test_agent import drive

DOUBT = {"text": "Is there anything wrong here?", "type": "model"}


def code_cell(code="x = 1", title="Step", label="[ ]", outputs=()):
    return {"label": label, "title": title, "code": code, "outputs": list(outputs)}


def notebook(count, chars=1000):
    """Code cells of this many characters, which never ran: they share their label, and the code of each starts with its position."""
    return [code_cell(f"{number:03d} ".ljust(chars, "x"), title=f"Step {number}") for number in range(1, count + 1)]


def body(cells, cell_index=None, **extra):
    place = {} if cell_index is None else {"cell_index": cell_index}
    return {"question": DOUBT, "cells": cells, **place, **extra}


def sent(cells, cell_index=None, **extra):
    """The fields of the prompt for a question at this cell."""
    return json.loads(SolveRequest.from_json(body(cells, cell_index, **extra)).prompt())


def positions(prompt):
    return [cell["position"] for cell in prompt["cells"]]


def test_a_short_notebook_goes_whole_in_its_order():
    cells = [
        {"text": "# Pain by arm"},
        code_cell("visits = load()", "Load the visits", "[1]", ["1,022 rows"]),
        code_cell("fit = model(visits)", "Fit the model", "[2]"),
        {"text": "Arm B has less pain."},
        code_cell("plot(fit)", "Plot the fit", "[ ]"),
    ]
    assert sent(cells, 2)["cells"] == [
        {"position": 1, "text": "# Pain by arm"},
        {"position": 2, "label": "[1]", "title": "Load the visits", "code": "visits = load()", "output": "1,022 rows"},
        {"position": 3, "label": "[2]", "title": "Fit the model", "code": "fit = model(visits)"},
        {"position": 4, "text": "Arm B has less pain."},
        {"position": 5, "label": "[ ]", "title": "Plot the fit", "code": "plot(fit)"},
    ]


def test_a_short_notebook_leaves_no_cell_out():
    assert "cells_left_out" not in sent(notebook(5), 2)


@pytest.mark.parametrize(
    "cell_index, first, last",
    [
        pytest.param(0, 1, None, id="at the start"),
        pytest.param(499, None, 500, id="at the end"),
        pytest.param(None, None, 500, id="at no cell"),
    ],
)
def test_a_question_at_one_end_of_500_cells_brings_the_cells_of_that_end(cell_index, first, last):
    found = positions(sent(notebook(500), cell_index))
    assert (found[0] if first else None, found[-1] if last else None) == (first, last)
    # One block with no hole, as many cells of 1,000 characters as the limit holds.
    assert found == list(range(found[0], found[0] + len(found)))
    assert 80 < len(found) <= 100


def test_a_question_in_the_middle_of_500_cells_brings_two_cells_above_it_for_each_one_below():
    found = positions(sent(notebook(500), 249))
    above, below = 250 - found[0], found[-1] - 250
    assert found == list(range(found[0], found[-1] + 1))
    assert above in range(2 * below, 2 * below + 3)


def test_a_cell_far_above_that_makes_a_variable_goes_in():
    assert 3 in positions(sent(notebook(500), 400, makers=[2]))


def test_the_cells_stay_within_the_limit_as_the_prompt_writes_them():
    # A quote or a line break takes two characters in the JSON of a prompt, and a letter such as ż six.
    cells = [code_cell('print("żółw")\n' * 100, outputs=['"żółw"\n' * 100]) for _ in range(500)]
    written = json.dumps({"cells": sent(cells, 249)["cells"]}, indent=1)
    assert 90_000 < len(written) <= notebook_cells.MAX_CHARS


def test_the_asked_cell_goes_even_when_it_alone_passes_the_limit():
    cells = [code_cell("ż" * 20_000), *notebook(5)]
    assert positions(sent(cells, 0)) == [1]


def test_a_huge_cell_beside_the_asked_one_is_cut_and_the_others_still_go():
    cells = notebook(20)
    cells[9] = code_cell("load() " * 100_000, outputs=["9.1 " * 100_000])
    prompt = sent(cells, 10)
    assert positions(prompt) == list(range(1, 21))
    huge = prompt["cells"][9]
    assert (len(huge["code"]), len(huge["output"])) < (8_100, 4_100)


def test_the_asked_cell_keeps_more_of_its_code():
    code = "load() " * 2_000
    asked, other = sent([code_cell(code), code_cell(code)], 0)["cells"]
    assert asked["code"] == code
    assert len(other["code"]) < 8_100


def test_a_long_text_is_cut():
    [cell] = sent([{"text": "word " * 2_000}])["cells"]
    assert len(cell["text"]) < 3_100


def test_a_cut_text_ends_with_a_whole_word_and_a_mark():
    # The limit of 3,000 characters divides a key, which the masking would not find in part.
    [cell] = sent([{"text": "a" * 2_990 + " ghp_" + "b" * 36}])["cells"]
    assert cell["text"] == "a" * 2_990 + notebook_cells.CUT


def test_blank_output_longer_than_the_limit_is_cut():
    [cell] = sent([code_cell(outputs=["\n" * 5_000])])["cells"]
    assert len(cell["output"]) < 4_100


def test_the_cells_left_out_are_counted():
    prompt = sent(notebook(500), 249)
    left_out = prompt["cells_left_out"]
    assert (left_out["number"], left_out["of"]) == (500 - len(prompt["cells"]), 500)


def test_the_nearest_100_cells_left_out_go_by_title():
    prompt = sent(notebook(500), 499)
    first = positions(prompt)[0]
    assert prompt["cells_left_out"]["titles"] == [f"{number} [ ] Step {number}" for number in range(first - 100, first)]


def test_a_text_left_out_goes_by_its_first_line():
    cells = [{"text": "\n## Load the visits\n\nFrom the clinic."}, *notebook(150)]
    assert sent(cells, 150)["cells_left_out"]["titles"][0] == "1 ## Load the visits"


def test_the_asked_cell_is_named_by_its_position():
    prompt = sent(notebook(500), 249, cell={"label": "[ ]", "source": "250"})
    assert prompt["cell"]["position"] == 250


def test_a_cell_that_is_not_an_object_is_refused():
    with pytest.raises(InvalidRequest, match="must be an object"):
        sent([code_cell(), "[2] Fit"])


def asked(cells, cell_index=None, **extra):
    return agent.AgentRequest.from_json(body(cells, cell_index, **extra), Whybook())


async def read(request, *wanted):
    """What an agent gets from one call of read_cells, and the events of its run."""
    steps = [("read_cells", {"positions": list(wanted)}), ("finish", {"answer": "done"})]
    found = await drive(agent.run_events(request, Whybook(), agent.scripted(steps)), [])
    return found[-1]["results"][0], found


async def test_an_agent_opens_a_cell_that_was_left_out():
    cells = notebook(500)
    cells[11] = code_cell("visits = load()", "Load the visits", "[12]", ["1,022 rows"])
    result, _ = await read(asked(cells, 499), 12)
    assert result == {
        "status": "ok",
        "cells": [{"position": 12, "label": "[12]", "title": "Load the visits", "code": "visits = load()", "output": "1,022 rows"}],
    }


async def test_opening_a_cell_asks_nothing_of_the_page():
    _, events = await read(asked(notebook(500), 499), 12)
    assert "tool" not in [event["type"] for event in events]


async def test_the_strip_says_that_the_agent_opens_cells():
    _, events = await read(asked(notebook(500), 499), 12, 14)
    assert "The agent reads 2 more cells of the notebook" in [event.get("message") for event in events]


@pytest.mark.parametrize("position", [0, 501])
async def test_a_position_outside_the_notebook_is_refused(position):
    result, _ = await read(asked(notebook(500), 499), position)
    assert result == {"status": "refused", "error": f"no cell at position {position}: the positions of this notebook run from 1 to 500"}


async def test_a_position_that_is_not_a_number_is_refused():
    result, _ = await read(asked(notebook(500), 499), "[12]")
    assert result == {"status": "refused", "error": "read_cells.positions[0] is not a number"}


async def test_an_agent_opens_at_most_10_cells_in_one_call():
    result, _ = await read(asked(notebook(500), 499), *range(1, 12))
    assert result == {"status": "refused", "error": "read_cells takes 1 to 10 positions"}


def test_an_agent_can_open_cells_when_some_were_left_out():
    assert "read_cells" in asked(notebook(500), 499).tools()


def test_an_agent_has_no_tool_to_open_cells_when_none_was_left_out():
    assert "read_cells" not in asked(notebook(5), 4).tools()
