"""The rules of the agent's prompt (design iterations 1.76 and 1.84).

Each rule names what a tester met in an agent's cells.
The first pass: raw tuples and a describe() in scientific notation (pain 27,
energy 24), prices typed as constants next to the frame that held them
(energy 18), a check for impossible values that missed the zeros (energy
7), scratch values in the analyst's variables (pain 11, energy 5), a
trajectory with no plot (pain 3), and a table shown again (energy 24). The
second pass: the reshaped diary kept under a scratch name (pain, step 5), a
pooled model for repeated measures with arm B's mean at the floor of 0
(pain, step 14), planned ends of the diary counted as dropout (pain, step
22), a describe() left unrounded (pain), the effect of the switch of
tariff from the switchers alone (energy, step 17), and the tariffs table
shown again (energy, step 28). The tests check that each rule is in the
prompt, and that it reaches the model in a run whose model is a fake,
through the Claude Agent SDK and through Pydantic AI. No model runs, so no
test shows that a model follows a rule.
"""

import json
import sys

import pytest

from whybook.server import agent, solve
from whybook.server.config import Whybook

from .test_agent import claude_code_sdk, drive, request

# What each rule asks, in the prompt's words: the first pass.
RULES = {
    "labelled output": "values printed with a label each",
    "values from a frame": "Read values that a frame holds, such as prices, from that frame: do not type them in.",
    "both ends": "A check for impossible values looks at both ends, zeros and negatives included.",
    "trajectory": "When the question asks how a value changes over time, draw it: a line per unit and the mean.",
}
# The second pass, with the rules of the first pass that it made more precise.
RULES |= {
    "rounded, a describe() too": "Round every number shown, in a describe() too, and never show a bare tuple or scientific notation.",
    "a plain name for the result": "Give the frame or the value that answers the question a plain name that says what it holds, such as diary_long.",
    "scratch values": "Start the name of a helper that only one cell needs with an underscore",
    "no repeat": 'Never add a cell that only shows a frame of "variables" or a result that an earlier cell shows: cite that cell.',
    "mixed model": "For a measure that repeats within a unit, such as a patient's daily pain, fit a mixed model with a random effect per unit, or say in the answer why not.",
    "floor or ceiling": "Say when the values reach a floor or a ceiling, such as a mean at 0.",
    "comparison group": (
        "An effect after an event date, such as a switch of tariff, compares with units that had no event over the same calendar"
        " months; when the run cannot, offer that as a follow-up."
    ),
    "dropout": "A unit whose follow-up ends when planned has not dropped out: count only early stops.",
}
# The YRBS video: a bar chart of social media use with the codes 1 to 8 on its axis, and a
# causal diagram with grey nodes named as columns, no exposure or outcome marked, and the
# exposure and the outcome side by side in its middle (design iteration 1.108).
RULES |= {
    "codes by what they mean": 'In a figure or a table, show a coded column by what its codes mean, as a codebook gives them, such as "Several times a day" for 6, and name the axes in words.',
    "causal diagram": (
        "A causal diagram names its nodes in words, marks the exposure and the outcome, shows each measure that the analysis"
        " adjusts for, and puts each cause left of its effects."
    ),
}
# The NHEFS video: three tables of an agent's cells showed "p-value 0.0", rounded by
# .round(3) as the rule above asks, and a joint test printed "p = 0.000". How a small
# p-value is written depends on the field: "< 0.001" in most journals, e notation in
# genomics, where its size matters against thresholds such as 5e-8.
RULES |= {"p-values": 'Never round a p-value to 0: write a small one as its field does, such as "< 0.001", or 3.2e-12 in genomics.'}
# The real answers of GPT-6 Luna: a test of the month pattern on swept, the frame that the
# last pass of a sweep left at a base of 18 °C (research/model_access/real-answers.md).
RULES |= {
    "what a loop left": (
        'A variable with "loop" was left by a loop of the cell that "loop" names, and holds what the last pass made, such as'
        " the last value that a sweep tried. It is no setting of the analysis, and no data to analyse."
    )
}
# The real answers of GPT-6 Luna: six reported a difference of an effect between groups, or a
# curve, that the code of the data does not make. Two rested on one test with p of 0.021 and
# 0.048, two on a model without a random slope per unit, one on rows of days fitted as if
# independent, and one on an interaction that the same model also finds in data without it
# (research/model_access/real-answers.md).
RULES |= {
    "differences between groups": (
        "A difference of an effect between groups, such as arm B's effect by site, and a curve in a relation are tested in the"
        " model that the notebook fits, with its random effects. When the slope can differ between units, give it a random"
        " slope per unit; with rows that repeat within a unit and no mixed model, cluster the errors by unit. Report a single"
        " such test with p between 0.01 and 0.05 as weak evidence, not as a difference."
    )
}


def words(text):
    return " ".join(text.split())


# What a question with the notebook's cells adds (notebook_cells.py): with the code of one cell
# alone, an agent missed a fault that stood in another cell or that an output showed.
CELLS = [{"label": "[1]", "title": "Read the diary", "code": "diary = read()", "outputs": ["5,837 rows"]}]
CELL_RULES = {
    "what the cells hold": '"cells" holds the notebook around the question, in its order: the code of each cell, and what its outputs show.',
    "a cell by its label": 'The analyst does not see "position": name a cell by its label, or by its title when its label is [ ].',
    "a doubt, where it arose": "When the question asks whether something is wrong, the asked cell is where the doubt arose.",
    "a doubt, about the cells around": (
        "The question is then about the analysis around that cell: the steps that made what it shows, the cells beside it, and"
        " what is concluded from it further down."
    ),
    "a doubt, read first": 'Read all of "cells" before you add a cell.',
    "a doubt, checked": "Then check what is most likely wrong, with cells that you run.",
    "a doubt, in points": (
        'The answer is then at most 5 points, each on a line of its own that starts with "- ": its cell, what is wrong there,'
        " and what your check showed, or that you did not check it."
    ),
    "a doubt, in order": (
        "Order the points by how much each would change the result or the conclusion, not by how near its cell is to the asked one."
    ),
    "a doubt without a fault": "When nothing looks wrong, say so.",
}


@pytest.mark.parametrize("rule", sorted(RULES))
def test_the_prompt_has_the_rule(rule):
    assert RULES[rule] in words(request().system_prompt())


@pytest.mark.parametrize("rule", sorted(CELL_RULES))
def test_the_prompt_of_a_question_with_the_notebooks_cells_has_the_rule(rule):
    assert CELL_RULES[rule] in words(request(cells=CELLS).system_prompt())


@pytest.mark.parametrize("task", ["compare", "review"])
def test_the_prompt_of_another_task_has_no_rule_of_a_doubt(task):
    second = {"kernel": "xr", "display_name": "R 4.4.3 (xr)", "language": "R", "notebook": "pain.review.ipynb"}
    made = request(cells=["[1] Read the diary"], notebook={"name": "pain.ipynb", "cells": CELLS}, **{task: second})
    assert not [rule for rule in CELL_RULES if rule.startswith("a doubt") and CELL_RULES[rule] in words(made.system_prompt())]


def test_the_task_names_the_cell_as_the_place_of_the_question():
    # "The question is about the cell" narrows a doubt to that one cell, against the rules above.
    asked = request(cells=CELLS, cell_index=0, cell={"label": "[1]", "source": "diary = read()"})
    assert json.loads(asked.prompt())["task"].endswith('The question was asked at the cell in "cell" when there is one.')


def test_finish_takes_points_for_a_doubt():
    answer = request(cells=CELLS).tools()["finish"]["schema"]["properties"]["answer"]
    assert "When the question asks whether something is wrong: at most 5 points in place of the sentences" in answer["description"]


def test_a_one_cell_answer_shows_codes_by_what_they_mean_in_every_language():
    for language in ("python", "r"):
        assert RULES["codes by what they mean"] in words(solve.system_prompt(language))


def test_the_rules_keep_the_prompt_short():
    # Without the privacy part: 4,387 characters before these rules, 5,022 with those of
    # the first pass, and 5,083 with those of the second, which said the tools, the
    # branches and the modules in fewer words; 5,112 with the kernel's language
    # and how it loads a package (languages.py); 5,605 with the rows picked in
    # a plot, the units and a codebook (design iteration 1.95); 6,178 with how
    # IPython shows a table, text and a figure (design iteration 1.101). An R
    # kernel's prompt holds R's rules in their place, and has 5,968. Both have
    # 244 more with how to fix a cell that failed in place (design iteration 1.103),
    # and 6,428 became 6,765 with the codes in a figure and the causal diagram
    # (design iteration 1.108), 6,810 with the rule for a second notebook (1.113),
    # 6,920 with how to write a small p-value, and 6,953 with the number of cells
    # that most answers take, in place of the limit of 8 cells (1.127), 6,992 with
    # the "url_variable" of a table of a database on a server (1.161), 7,207 with
    # what a loop left (1.168), and 7,642 with how to test a difference of an
    # effect between groups (1.169).
    assert len(request().system_prompt()) < 7650


def test_the_rules_for_the_notebooks_cells_are_short():
    assert len(request(cells=CELLS).system_prompt()) - len(request().system_prompt()) < 930


async def test_the_rules_reach_the_model_through_the_claude_agent_sdk(monkeypatch):
    from .test_claude import ResultMessage

    sdk = claude_code_sdk(lambda SystemMessage: [ResultMessage(is_error=False, subtype="success", errors=[], total_cost_usd=0.01)])
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", sdk)
    await drive(agent.run_events(request(), Whybook(), agent.claude_driver), [])
    sent = words(sdk.options[-1].system_prompt)
    assert all(rule in sent for rule in RULES.values())


async def test_the_rules_reach_the_model_through_pydantic_ai(monkeypatch):
    pytest.importorskip("pydantic_ai")
    from pydantic_ai.messages import SystemPromptPart
    from pydantic_ai.models.function import DeltaToolCall, FunctionModel

    from whybook.server import model_client

    from .test_model_client import OLLAMA

    seen = []

    async def stream(messages, info):
        seen.extend(part.content for message in messages for part in message.parts if isinstance(part, SystemPromptPart))
        yield {1: DeltaToolCall(name="finish", json_args=json.dumps({"answer": "done", "cells": [], "follow_up": []}))}

    def reply(messages, info):
        raise AssertionError("the driver streams")

    monkeypatch.setattr(model_client, "build_model", lambda chosen, key: FunctionModel(reply, stream_function=stream, model_name="qwen3-coder"))
    driver = model_client.agent_driver(OLLAMA, None)
    found = await drive(agent.run_events(request(), Whybook(), driver), [])
    assert found[-1]["type"] == "result"
    sent = words(" ".join(seen))
    assert all(rule in sent for rule in RULES.values())
