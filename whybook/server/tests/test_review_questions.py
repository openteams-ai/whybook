"""What a reviewer would ask about the whole notebook: the route of the Check-up section's question (design iteration 1.67).

The view asks it when the analyst presses Ask, with the code cells, what the
rules found, and the notebook's context. No test calls a model: each fakes
the call and reads the prompt that would have gone.
"""

import asyncio
import hashlib
import json
import sys

import pytest
from tornado.httpclient import HTTPClientError

from whybook.server import claude, local_models
from whybook.server.config import Whybook
from whybook.server.guard import review as guard_review
from whybook.server.questions import review

from .test_claude import ResultMessage, fake_sdk

CELLS = [
    {
        "id": "c1",
        "label": "[1]",
        "title": "Load the visits",
        "code": "visits = pd.read_csv('visits.csv')",
        "outputs": [],
        "text": "",
    },
    {
        "id": "c2",
        "label": "[2]",
        "title": "Mixed model",
        "code": "fit = smf.mixedlm('pain ~ arm * week', visits, groups='patient').fit()\nfit.summary()",
        "outputs": ["table", "log"],
        "text": "arm[T.B]  -0.857  0.160",
    },
]
FINDINGS = ["[2] fits fit, a mixed model, and no cell reads its residuals."]
CONTEXT = {
    "mode": "report",
    "outcome": "pain",
    "unit": "patient",
    "frames": {"visits": {"columns": {"pain": "num", "arm": "cat", "week": "int", "patient": "id"}, "rows": 5837}},
    "asked": [{"id": "q1", "text": "Does pain fall with week?", "type": "association"}],
}
ANSWER = {
    "questions": [
        {"text": "Is the arm effect the same without the patients who left early?", "type": "causal", "cell": "[2]", "why": "Dropout can differ by arm."},
        {"text": "Does pain fall with week?", "type": "association", "cell": "[2]", "why": "Asked before."},
        {"text": "Are the visits of each patient evenly spaced?", "type": "quality", "cell": "[9]", "why": "A label the notebook lacks."},
    ]
}
DEPTHS = ["quick", "thorough", "max"]


@pytest.fixture
def prompts(monkeypatch):
    """The prompts that would go to the connected model, which answers with ANSWER."""
    seen = []

    async def structured_call(prompt, *, schema, system_prompt, config, effort, images=None):
        seen.append({"prompt": json.loads(prompt), "characters": len(prompt), "system": system_prompt, "schema": schema, "effort": effort, "config": config})
        yield {"type": "progress", "stage": "thinking", "elapsed": 0.1}
        yield {"type": "result", "output": ANSWER, "model": "fake-model", "cost_usd": 0.004, "elapsed": 0.3}

    monkeypatch.setattr(claude, "structured_call", structured_call)
    monkeypatch.setattr(claude, "readiness", lambda config: {"available": True, "cli": "claude", "credential": "ANTHROPIC_API_KEY", "reason": None, "setup": None})
    return seen


async def post(jp_fetch, body):
    response = await jp_fetch("whybook", "questions", "review", method="POST", body=json.dumps(body))
    return [json.loads(line) for line in response.body.decode().splitlines()]


async def ask(config, **body):
    """The events of the question as a server with this config streams them."""
    request = review.request_from_json({"model": "remote", "cells": CELLS, "findings": [], "context": {}, **body})
    return [event async for event in review.generate(request, config)]


def notebook(count, **cell):
    """The first code cell this many times, each with a label of its own."""
    return [{**CELLS[0], "id": f"c{n}", "label": f"[{n}]", **cell} for n in range(1, count + 1)]


async def test_the_model_reads_the_cells_and_the_rules_findings_and_asks_about_cells(jp_fetch, prompts):
    events = await post(jp_fetch, {"model": "remote", "cells": CELLS, "findings": FINDINGS, "context": CONTEXT})
    sent = prompts[0]["prompt"]
    assert [cell["label"] for cell in sent["cells"]] == ["[1]", "[2]"]
    assert sent["cells"][1]["title"] == "Mixed model"
    assert sent["cells"][1]["code"].startswith("fit = smf.mixedlm(")
    assert sent["cells"][1]["outputs"] == ["table", "log"]
    assert sent["cells"][1]["prints"] == "arm[T.B]  -0.857  0.160"
    # A cell that prints nothing has no text to read.
    assert "prints" not in sent["cells"][0]
    assert sent["findings"] == FINDINGS
    assert sent["frames"]["visits"]["rows"] == 5837
    assert sent["outcome"] == "pain" and sent["unit"] == "patient"
    assert sent["already_asked"] == ["Does pain fall with week?"]
    assert "do not repeat them" in prompts[0]["system"]
    # A survey's design that the analysis leaves out, which no rule finds where the data hold no weight (design iteration 1.171).
    assert "a survey with a sampling design (weights, strata, clusters)" in " ".join(prompts[0]["system"].split())
    assert events[0]["type"] == "progress"
    result = events[-1]
    assert result["type"] == "result" and result["cost_usd"] == 0.004
    # A question asked before is left out, and a label that the notebook lacks names no cell.
    assert [(question["text"], question["cell"]) for question in result["questions"]] == [
        ("Is the arm effect the same without the patients who left early?", "[2]"),
        ("Are the visits of each patient evenly spaced?", None),
    ]
    assert {question["origin"] for question in result["questions"]} == {"claude"}
    assert all(question["id"].startswith("review:") for question in result["questions"])


@pytest.mark.parametrize("depth", DEPTHS)
async def test_with_the_data_kept_here_the_model_reads_no_output_text(jp_fetch, prompts, depth):
    await post(jp_fetch, {"model": "remote", "cells": CELLS, "findings": FINDINGS, "context": CONTEXT, "depth": depth, "keep_data_local": True})
    sent = prompts[0]["prompt"]
    assert all("prints" not in cell for cell in sent["cells"])
    # The code and the kinds of the outputs still go: they are what the model reviews.
    assert sent["cells"][1]["code"].startswith("fit = smf.mixedlm(")
    assert sent["cells"][1]["outputs"] == ["table", "log"]


async def test_the_model_reads_the_steps_that_changed_the_rows_with_their_cell(jp_fetch, prompts):
    line = "merge on line 2: 218 → 390 rows. 155 of the 218 rows of visits are there 2 to 3 times."
    cells = [CELLS[0], {**CELLS[1], "rows": [line]}]
    await post(jp_fetch, {"model": "remote", "cells": cells, "findings": [], "context": CONTEXT})
    assert [cell.get("rows") for cell in prompts[0]["prompt"]["cells"]] == [None, [line]]
    assert '"rows" of a cell lists the steps' in prompts[0]["system"]


async def test_the_model_reads_the_first_of_many_steps_cut_to_their_start(jp_fetch, prompts):
    cells = [{**CELLS[0], "rows": [f"{n} " + "x" * 1000 for n in range(50)]}]
    await post(jp_fetch, {"model": "remote", "cells": cells, "findings": [], "context": {}})
    rows = prompts[0]["prompt"]["cells"][0]["rows"]
    assert (len(rows), len(rows[0])) == (review.MAX_ROW_LINES, review.ROW_LINE_CHARS)


@pytest.mark.parametrize(("depth", "most"), [("quick", 5), ("thorough", 15), ("max", 15)])
async def test_the_depth_sets_how_many_of_the_first_questions_come(jp_fetch, prompts, monkeypatch, depth, most):
    texts = [f"Question {n} about the model?" for n in range(20)]
    many = {"questions": [{"text": text, "type": "model", "cell": "[2]", "why": "why"} for text in texts]}

    async def structured_call(prompt, *, schema, system_prompt, config, effort, images=None):
        yield {"type": "result", "output": many, "model": "fake-model", "elapsed": 0.1}

    monkeypatch.setattr(claude, "structured_call", structured_call)
    events = await post(jp_fetch, {"model": "remote", "cells": CELLS, "findings": [], "context": {}, "depth": depth})
    assert [question["text"] for question in events[-1]["questions"]] == texts[:most]


@pytest.mark.parametrize(("depth", "effort"), [("quick", "low"), ("thorough", "high"), ("max", "max")])
async def test_the_depth_sets_the_effort_in_place_of_the_server_s_setting(prompts, depth, effort):
    await ask(Whybook(question_effort="medium"), depth=depth)
    assert prompts[0]["effort"] == effort


async def test_a_question_without_a_depth_is_thorough(jp_fetch, prompts):
    await post(jp_fetch, {"model": "remote", "cells": CELLS, "findings": [], "context": {}})
    assert (prompts[0]["effort"], prompts[0]["system"]) == ("high", review.DEPTHS["thorough"].system_prompt)


@pytest.mark.parametrize("depth", ["thorough", "max"])
async def test_a_deeper_review_asks_the_model_for_fifteen_questions(prompts, depth):
    await ask(Whybook(), depth=depth)
    assert "Ask at most 15 questions that a reviewer would ask" in prompts[0]["system"]


@pytest.mark.parametrize("depth", ["thorough", "max"])
async def test_a_deeper_review_asks_for_the_questions_in_the_order_of_importance(prompts, depth):
    await ask(Whybook(), depth=depth)
    assert "in the order of their importance for the main result, the most important first" in " ".join(prompts[0]["system"].split())


# SHA-256 of the instructions as they were measured. A change of a word needs a new measurement, then a new digest here.
@pytest.mark.parametrize(("depth", "digest"), [("quick", "daf7fc3ead68b939"), ("thorough", "dd2818d69b605793"), ("max", "dd2818d69b605793")])
def test_the_instructions_are_the_measured_ones_word_for_word(depth, digest):
    assert hashlib.sha256(review.DEPTHS[depth].system_prompt.encode()).hexdigest()[:16] == digest


@pytest.mark.parametrize("depth", DEPTHS)
async def test_every_code_cell_of_a_long_notebook_goes(prompts, depth):
    cells = notebook(150)
    await ask(Whybook(), cells=cells, depth=depth)
    assert [cell["label"] for cell in prompts[0]["prompt"]["cells"]] == [cell["label"] for cell in cells]


async def test_the_first_20_000_characters_of_a_cell_s_code_go(prompts):
    code = "".join(f"x{n} = {n}\n" for n in range(3_000))
    await ask(Whybook(), cells=notebook(1, code=code))
    assert prompts[0]["prompt"]["cells"][0]["code"] == code[:20_000]


@pytest.mark.parametrize(("depth", "characters"), [("quick", 4_000), ("thorough", 4_000), ("max", 20_000)])
async def test_the_depth_sets_how_much_of_an_output_goes(prompts, depth, characters):
    text = "".join(f"{n}\n" for n in range(6_000))
    await ask(Whybook(), cells=notebook(1, text=text), depth=depth)
    assert prompts[0]["prompt"]["cells"][0]["prints"] == text[:characters]


async def test_a_notebook_over_the_longest_prompt_is_cut_to_just_under_it(prompts):
    await ask(Whybook(), cells=notebook(60, code="x = 1\n" * 4_000, text="1\n" * 10_000), depth="max")
    assert 300_000 < prompts[0]["characters"] <= 400_000


async def test_a_cut_leaves_out_no_cell(prompts):
    await ask(Whybook(), cells=notebook(60, code="x = 1\n" * 4_000, text="1\n" * 10_000), depth="max")
    assert len(prompts[0]["prompt"]["cells"]) == 60


@pytest.mark.parametrize(("settings", "cap"), [({}, 3.0), ({"review_budget_usd": 1.25}, 1.25)], ids=["by default", "as an administrator sets it"])
async def test_the_call_has_a_cost_cap_of_its_own(prompts, settings, cap):
    await ask(Whybook(**settings))
    assert prompts[0]["config"].call_budget_usd == cap


async def test_the_other_calls_of_the_server_keep_their_cost_cap(prompts):
    config = Whybook(claude_budget_usd=0.4)
    await ask(config)
    assert config.call_budget_usd == 0.4


async def test_pings_go_while_the_model_is_silent(prompts, monkeypatch):
    async def structured_call(prompt, *, schema, system_prompt, config, effort, images=None):
        await asyncio.sleep(0.2)
        yield {"type": "result", "output": ANSWER, "model": "fake-model", "elapsed": 0.2}

    monkeypatch.setattr(claude, "structured_call", structured_call)
    monkeypatch.setattr(guard_review, "PING_SECONDS", 0.02)
    events = await ask(Whybook())
    assert events[0] == {"type": "ping"}
    assert events[-1]["type"] == "result"


async def test_a_page_that_closes_stops_a_silent_call(prompts, monkeypatch):
    stopped = asyncio.Event()

    async def structured_call(prompt, *, schema, system_prompt, config, effort, images=None):
        try:
            await asyncio.sleep(60)
            yield {"type": "error", "message": "the call went on"}
        finally:
            stopped.set()

    monkeypatch.setattr(claude, "structured_call", structured_call)
    monkeypatch.setattr(guard_review, "PING_SECONDS", 0.02)
    events = review.generate(review.request_from_json({"model": "remote", "cells": CELLS}), Whybook())
    await asyncio.wait_for(anext(events), 1)
    await events.aclose()
    await asyncio.wait_for(stopped.wait(), 1)


async def test_an_answer_that_breaks_the_schema_is_an_error(jp_fetch, prompts, monkeypatch):
    async def structured_call(prompt, *, schema, system_prompt, config, effort, images=None):
        yield {"type": "result", "output": {"questions": [{"text": "Why?"}]}, "model": "fake-model", "elapsed": 0.1}

    monkeypatch.setattr(claude, "structured_call", structured_call)
    events = await post(jp_fetch, {"model": "remote", "cells": CELLS, "findings": [], "context": {}})
    assert events[-1]["type"] == "error"
    assert "did not come in the form asked for" in events[-1]["message"]


async def test_an_answer_in_words_says_that_ask_tries_again(monkeypatch):
    # The CLI ends such a call with the subtype "success" and no structured output.
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", fake_sdk([ResultMessage(result="The analysis looks sound to me.")]))
    monkeypatch.setattr(claude, "readiness", lambda config: {"available": True, "cli": "claude", "credential": "ANTHROPIC_API_KEY", "reason": None, "setup": None})
    events = await ask(Whybook())
    assert (events[-1]["type"], events[-1]["message"]) == ("error", "it answered in words, and gave no list of questions. Press Ask to try again.")


@pytest.mark.parametrize(
    "body",
    [
        {"model": "remote", "cells": [], "context": {}},
        {"model": "remote", "context": {}},
        {"model": "remote", "cells": [{"label": "[1]"}], "context": {}},
        {"model": "somewhere", "cells": CELLS, "context": {}},
        {"model": "remote", "cells": CELLS, "context": {}, "depth": "deepest"},
        {"model": "remote", "cells": CELLS, "context": {}, "depth": None},
        {"model": "remote", "cells": CELLS, "context": {}, "depth": ["max"]},
    ],
)
async def test_bad_requests_are_refused(jp_fetch, prompts, body):
    with pytest.raises(HTTPClientError) as error:
        await post(jp_fetch, body)
    assert error.value.code == 400
    assert prompts == []


async def test_a_local_model_reads_the_last_cells_shorter_under_a_grammar_of_the_labels(jp_fetch, monkeypatch):
    seen = {}

    async def ask_json(model_id, system, user, schema, max_tokens, threads, stage, check="fast"):
        seen.update(model=model_id, user=user, schema=schema, check=check)
        output = {"questions": [{"text": "Does the arm effect hold without age", "type": "model", "cell": "[2]", "why": "age differs by arm"}]}
        yield {"type": "result", "output": output, "model": "Gemma 4 E2B", "cost_usd": 0.0, "elapsed": 2.0}

    monkeypatch.setattr(local_models, "ask_json", ask_json)
    monkeypatch.setattr(local_models, "model_of", lambda model_id, spec=None: type("Model", (), {"id": model_id})())
    cells = [{**CELLS[1], "id": f"c{n}", "label": f"[{n}]", "code": "x = 1\n" * 200} for n in range(1, 42)]
    # It has no depth, whatever the page sends.
    events = await post(jp_fetch, {"model": "gemma-4-e2b", "cells": cells, "findings": [], "context": CONTEXT, "json_check": "standard", "depth": "max"})
    assert seen["model"] == "gemma-4-e2b" and seen["check"] == "standard"
    assert seen["schema"]["properties"]["questions"]["maxItems"] == 5
    assert [cell["label"] for cell in seen["user"]["cells"]] == [f"[{n}]" for n in range(30, 42)]
    assert all(len(cell["code"]) == review.LOCAL_CODE_CHARS for cell in seen["user"]["cells"])
    # A local model reads the text of the outputs: the data stays on this machine.
    assert seen["user"]["cells"][0]["prints"] == "arm[T.B]  -0.857  0.160"
    assert seen["schema"]["properties"]["questions"]["items"]["properties"]["cell"]["enum"] == sorted(f"[{n}]" for n in range(2, 42))
    assert events[-1]["questions"][0]["origin"] == "local"
    assert events[-1]["questions"][0]["cell"] == "[2]"
