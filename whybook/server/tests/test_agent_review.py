"""A review by an agent that runs code (design iteration 1.179): it works in a notebook of its own, and finish carries what its checks showed."""

import json

import pytest

from whybook.server import agent
from whybook.server.config import Whybook
from whybook.server.questions.models import InvalidRequest

from .test_agent import body, drive, request
from .test_cross_kernel import KERNELS, NOTEBOOK

REVIEW = {"kernel": "python3", "display_name": "Python 3 (ipykernel)", "language": "python"}
MADE = {"status": "ok", "notebook": "pain_diary_cohort.review.ipynb", "kernel": "Python 3 (ipykernel)", "language": "python", "sandboxed": False, "packages": ["pandas"]}
FINDING = {
    "question": "Does the effect of arm B hold with a random effect per patient?",
    "cell": "[5]",
    "choice": "each week counts as a patient",
    "other": "a random effect per patient",
    "estimate": "p-value of arm B",
    "first": {"cell": "[5]", "value": "0.003"},
    "first_in": "analyst",
    "second": {"cell": "[2]", "value": "0.21"},
    "verdict": "changes",
    "why": "The weeks of one patient are not independent.",
}
MAKE = ("new_notebook", {"kernel": "python3", "name": "pain_diary_cohort.review.ipynb"})


def review(**fields):
    return request(kernels=KERNELS, notebook=NOTEBOOK, review=REVIEW, **fields)


async def run(steps, results):
    """The tools that reach the view, and what each step of a review returned."""
    found = await drive(agent.run_events(review(), Whybook(), agent.scripted(steps)), results)
    return [event["name"] for event in found if event["type"] == "tool"], found[-1]


def test_a_review_needs_the_cells_of_the_notebook():
    with pytest.raises(InvalidRequest, match="needs the notebook's cells"):
        request(kernels=KERNELS, review=REVIEW)


def test_a_review_is_refused_while_the_data_is_kept_on_the_machine():
    with pytest.raises(InvalidRequest, match="stay on this machine"):
        review(keep_data_local=True)


def test_the_prompt_of_a_review_carries_the_cells_and_the_kernel():
    prompt = json.loads(review().prompt())
    assert prompt["task"] == agent.REVIEW_TASK
    assert prompt["notebook"]["cells"][0]["label"] == "[4]"
    assert prompt["review"] == REVIEW


def test_a_review_finishes_with_findings_and_writes_no_module():
    tools = review().tools()
    assert "write_file" not in tools
    assert tools["finish"]["schema"]["required"] == ["answer", "findings"]
    assert "comparison" not in tools["finish"]["schema"]["properties"]


def test_other_questions_keep_their_tools():
    assert request().tools() is agent.TOOLS


async def test_a_review_adds_no_cell_to_the_analysts_notebook():
    steps = [
        ("run_cell", {"code": "1", "title": "Before the notebook is made"}),
        MAKE,
        ("run_cell", {"code": "1", "title": "Without its name"}),
        ("explore", {"branches": [{"title": "a", "code": "1"}, {"title": "b", "code": "2"}]}),
        ("finish", {"answer": "done", "findings": []}),
    ]
    asked, last = await run(steps, [MADE])
    assert asked == ["new_notebook"]
    errors = [result["error"] for result in last["results"] if result["status"] == "refused"]
    assert "make it with new_notebook first" in errors[0]
    assert '"notebook": "pain_diary_cohort.review.ipynb"' in errors[1]
    assert len(errors) == 3


async def test_the_findings_reach_the_view():
    steps = [
        MAKE,
        ("run_cell", {"code": "fit", "title": "Random effect", "notebook": MADE["notebook"]}),
        ("finish", {"answer": "It does not hold, as Review [2] shows.", "findings": [FINDING, {"question": "No numbers"}]}),
    ]
    _, last = await run(steps, [MADE, {"status": "ok", "cell": "[2]", "outputs": []}])
    assert last["findings"] == [FINDING]


@pytest.mark.parametrize(
    ("cited", "linked"),
    [
        ("[Review 8]", "Review [8]"),
        ("[Review 1, Review 2b]", "(Review [1], Review [2b])"),
        ("[5, Review 4]", "([5], Review [4])"),
        ("[7, 9]", "[7, 9]"),
        ("Review [8]", "Review [8]"),
    ],
)
def test_the_answer_cites_a_cell_of_the_review_in_the_form_that_the_view_links(cited, linked):
    assert agent.answer_fields({"answer": f"It holds in {cited}."})["answer"] == f"It holds in {linked}."


@pytest.mark.parametrize(
    ("first", "second", "verdict", "refused"),
    [
        ("0 up, 51 down", "0 up, 26 down", "changes", True),
        ("51", "26", "changes", False),
        ("0.0648", "0.0648", "holds", False),
        ("none", "none", "changes", False),
    ],
)
async def test_a_finding_that_changes_a_result_shows_two_numbers(first, second, verdict, refused):
    finding = {**FINDING, "first": {"cell": "[5]", "value": first}, "second": {"cell": "[2]", "value": second}, "verdict": verdict}
    steps = [
        MAKE,
        ("run_cell", {"code": "counts", "title": "Genes per direction", "notebook": MADE["notebook"]}),
        ("finish", {"answer": "The counts depend on the scale, as Review [2] shows.", "findings": [finding]}),
    ]
    _, last = await run(steps, [MADE, {"status": "ok", "cell": "[2]", "outputs": []}])
    finished = last["results"][-1]
    assert (finished["status"] == "refused") is refused


@pytest.mark.parametrize(
    "answer",
    [
        {"answer": "It does not hold, as Review [1] shows.", "findings": []},
        {"answer": "It does not hold, as [Review 1] shows.", "findings": []},
        {"answer": "It does not hold.", "findings": [{**FINDING, "second": {"cell": "Review [1]", "value": "0.21"}}]},
    ],
)
async def test_a_review_that_cites_a_cell_that_failed_is_sent_back(answer):
    notebook = MADE["notebook"]
    steps = [
        MAKE,
        ("run_cell", {"code": "fit(", "title": "Random effect", "notebook": notebook}),
        ("run_cell", {"code": "fit", "title": "Random effect", "notebook": notebook, "fix": "[1]"}),
        ("finish", answer),
    ]
    _, last = await run(steps, [MADE, {"status": "error", "cell": "[1]", "error": "NameError: x"}, {"status": "ok", "cell": "[2]", "outputs": []}])
    refused = last["results"][-1]
    assert refused["status"] == "refused"
    assert "cites Review [1], a cell when it failed, and it is Review [2] since its fix" in refused["error"]
