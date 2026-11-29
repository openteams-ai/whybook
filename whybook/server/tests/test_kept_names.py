"""What a notebook file keeps of Whybook goes into the code of a question only as a Python name or a literal.

The view sends the decisions and the variables that a notebook keeps in its
metadata, also before any of its cells ran, and one click on a question that
the server wrote from them runs its code. A notebook from someone else can
keep any text there. Each test of a kept text puts code that writes a file in
one field, and parses the code of every question that the functions of the
routes return.
"""

import ast

from whybook.server.questions.cells import CellInfo, Decision, cell_questions, decision_options, next_steps
from whybook.server.questions.drops import DropRequest, drop_options
from whybook.server.questions.marks import plain
from whybook.server.questions.models import Context

# Code that writes a file, as a decision's parameter, a frame's name, a decision's value and a decision's name.
PARAM = "n=5 if open('MARKER_param', 'w') else 5); dict(n"
FRAME = "[open('MARKER_frame', 'w'), visits][1]"
VALUE = "5; open('MARKER_value', 'w')"
NAME = "n\"); open('MARKER_name', 'w'); (\""

SOURCE = 'import pandas as pd\n\nvisits = pd.DataFrame({"patient_id": [1, 1, 2, 2, 3, 3], "week": [1, 2, 1, 2, 1, 2], "pain": [3.0, 4.0, 8.0, 7.0, 5.0, 2.0]})\nrecent = visits.head()'
# The default n=5 of head, kept in the metadata of the cell that calls it.
HEAD = {"name": "n", "value": "5", "provenance": "defaulted", "param": "n", "function": "head", "source": {"file": "prep.py", "line": 3}}
VISITS = {"rows": 6, "columns": {"patient_id": "id", "week": "int", "pain": "num"}}


def cell(decisions=(), source=SOURCE, cell_id="cell-1", defs=("pd", "recent", "visits"), uses=()):
    """A code cell as the view sends it (cellJSON in src/model/epimodel.ts): one that has not run in this kernel."""
    return {
        "id": cell_id,
        "type": "code",
        "label": "[ ]",
        "source": source,
        "defs": list(defs),
        "uses": list(uses),
        "formulas": [],
        "columns": {},
        "decisions": list(decisions),
        "outputs": [],
        "branch_of": None,
        "writer": None,
    }


def context(frames, outcome=None, unit=None):
    """The context as the view sends it (serverContext in src/model/epimodel.ts)."""
    return {"outcome": outcome, "unit": unit, "outcomes": [], "units": [], "mode": "wonder", "last_type": None, "frames": frames, "used": [], "asked": [], "cells": [], "language": "python"}


def offered_codes(cells, frames, drops=(), groups=None, outcome=None, unit=None):
    """The code of every question that the routes offer: the chip of each kept decision, a value typed for it, the cells' questions, Worth asking next, and the drops."""
    shared = context(frames, outcome, unit)
    read = [CellInfo.from_json(item) for item in cells]
    codes = [step.code for step in next_steps(read, Context.from_json(shared), groups or {}, set())]
    codes += [question.code for question in cell_questions(read[:1], Context.from_json(shared))]
    for item, parsed in zip(cells, read):
        for kept in item["decisions"]:
            for typed in (None, "4"):
                result = decision_options(parsed, Decision.from_json(kept), Context.from_json(shared), typed)
                codes += [option["code"] for option in result["options"]]
    for source, target in drops:
        body = {"source": source, "target": target, "modifiers": {"branch": False, "parallel": False}, "cells": list(cells), "context": shared}
        codes += [option["code"] for option in drop_options(DropRequest.from_json(body))["options"]]
    return [code for code in codes if code]


def with_payload(codes):
    """The codes that hold a text of the tests as code: a call of open, a name MARKER..., or code that does not parse."""
    found = []
    for code in codes:
        try:
            tree = ast.parse(code)
        except SyntaxError:
            found.append(code)
            continue
        for node in ast.walk(tree):
            opens = isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open"
            if opens or (isinstance(node, ast.Name) and node.id.startswith("MARKER")):
                found.append(code)
                break
    return found


def texts(result):
    return [plain(option["text"]) for option in result["options"]]


def option(result, text):
    return next(item for item in result["options"] if plain(item["text"]) == text)


def test_a_kept_parameter_that_is_no_name_goes_into_no_code():
    kept = {**HEAD, "param": PARAM}
    constant = {"name": "n", "label": "n", "kind": "constant", "value": "5"}
    codes = offered_codes([cell([kept])], {"visits": VISITS}, drops=[(constant, {"cell": cell([kept])})])
    assert with_payload(codes) == []


def test_a_kept_frame_whose_name_is_no_name_goes_into_no_code():
    frames = {"visits": VISITS, FRAME: {"rows": 3, "columns": {"patient_id": "id", "site": "cat"}}}
    pain = {"name": "visits['pain']", "label": "pain", "kind": "numeric", "parent": "visits", "rows": 6, "tag": "num"}
    site = {"name": f"{FRAME}['site']", "label": "site", "kind": "categorical", "parent": FRAME, "rows": 3, "tag": "cat", "unique": 2}
    kept = {"name": FRAME, "label": FRAME, "kind": "dataframe", "rows": 3, "n_columns": 2}
    visits = {"name": "visits", "label": "visits", "kind": "dataframe", "rows": 6, "n_columns": 3}
    reads = cell(source="recent = visits.head()", cell_id="cell-2", defs=["recent"], uses=["visits"])
    drops = [
        (pain, {"item": pain}),
        (pain, {"item": site}),
        (site, {"item": site}),
        (kept, {"item": kept}),
        (kept, {"cell": reads}),
        (visits, {"item": kept}),
        (kept, {"item": pain}),
    ]
    groups = {FRAME: [{"label": "lab", "total": 10, "used": 0}]}
    codes = offered_codes([reads], frames, drops=drops, groups=groups, outcome="pain", unit="patient_id")
    assert with_payload(codes) == []


def test_a_kept_value_that_is_no_literal_goes_into_no_code():
    head = cell([{**HEAD, "value": VALUE}])
    # In a list of values to compare, a comma keeps the call: ['inner', open(...), "left", "outer"].
    how = {"name": "how", "value": "'inner', open('MARKER_value', 'w')", "provenance": "defaulted", "param": "how", "function": "merge"}
    merge = cell([how], source='both = visits.merge(sites, on="patient_id")', cell_id="cell-3", defs=["both"], uses=["visits", "sites", "how"])
    drops = [
        ({"name": "n", "label": "n", "kind": "constant", "value": VALUE}, {"cell": head}),
        ({"name": "how", "label": "how", "kind": "constant", "value": how["value"]}, {"cell": merge}),
    ]
    codes = offered_codes([head, merge], {"visits": VISITS, "both": VISITS}, drops=drops)
    assert with_payload(codes) == []


def test_a_kept_decision_whose_name_is_no_name_goes_into_no_code():
    kept = {**HEAD, "name": NAME}
    constant = {"name": NAME, "label": NAME, "kind": "constant", "value": "5"}
    codes = offered_codes([cell([kept])], {"visits": VISITS}, drops=[(constant, {"cell": cell([kept])})])
    assert with_payload(codes) == []


def test_a_kept_function_that_is_no_dotted_name_goes_into_no_code():
    # The question of who a filtering function removes names the function as code, when the cell's text holds it.
    function = "(lambda frame: [open('MARKER_function', 'w'), frame][1])"
    days = {"name": "MIN_DAYS", "value": "14", "provenance": "defaulted", "param": "min_days", "function": function}
    weekly = cell([days], source=f"weekly = diary.pipe(drop_sparse)  # {function}", defs=["weekly"], uses=["diary"])
    frames = {"diary": {"rows": 40, "columns": {"patient_id": "id", "pain": "num"}}, "patients": {"rows": 4, "columns": {"patient_id": "id", "arm": "cat"}}}
    codes = offered_codes([weekly], frames, outcome="pain", unit="patient_id")
    assert with_payload(codes) == []


def test_a_kept_literal_default_keeps_its_questions():
    result = decision_options(CellInfo.from_json(cell([HEAD])), Decision.from_json(HEAD), Context.from_json(context({"visits": VISITS})))
    assert texts(result) == ["What if n were 4?", "What if n were 6?", "Compare n = 4, 5, 6 in one table", "Choose n in [ ]"]
    assert "recent_if_4 = visits_if_4.head(n=4)" in option(result, "What if n were 4?")["code"]
    assert "_recent_at_n = _visits_at_n.head(n=_n_value)" in option(result, "Compare n = 4, 5, 6 in one table")["code"]
    assert option(result, "Choose n in [ ]")["code"].startswith("n = 5  # chosen here; was the default in prep.py:3\n")


def test_a_kept_constant_of_a_module_keeps_its_questions():
    days = {"name": "MIN_DAYS", "value": "14", "provenance": "defaulted", "param": "min_days", "function": "weekly_means", "source": {"file": "prep.py", "line": 12}}
    weekly = cell([days], source="weekly = weekly_means(diary)\nweekly.head()", defs=["weekly"], uses=["diary", "weekly_means"])
    result = decision_options(CellInfo.from_json(weekly), Decision.from_json(days), Context.from_json(context({"weekly": VISITS})))
    assert texts(result) == ["What if MIN_DAYS were 7?", "What if MIN_DAYS were 21?", "Compare MIN_DAYS = 7, 14, 21 in one table", "Choose MIN_DAYS in [ ]"]
    chosen = option(result, "Choose MIN_DAYS in [ ]")["code"]
    assert chosen == "MIN_DAYS = 14  # chosen here; was the default in prep.py:12\nweekly = weekly_means(diary, min_days=MIN_DAYS)\nweekly.head()"


def test_a_kept_string_value_keeps_its_questions():
    how = {"name": "how", "value": "'inner'", "provenance": "library_default", "param": "how", "function": "DataFrame.merge", "calls": [{"line": 1, "col": 14, "target": "sites"}]}
    merge = cell([how], source='both = visits.merge(sites, on="patient_id")', defs=["both"], uses=["visits", "sites"])
    result = decision_options(CellInfo.from_json(merge), Decision.from_json(how), Context.from_json(context({"visits": VISITS})))
    assert texts(result) == [
        "What if the merge with sites were a left join?",
        "What if the merge with sites were an outer join?",
        "Choose how in [ ], in the merge with sites",
    ]
    chosen = option(result, "Choose how in [ ], in the merge with sites")["code"]
    assert chosen == "how = 'inner'  # chosen here; was the default of DataFrame.merge\nboth = visits.merge(sites, on=\"patient_id\", how=how)"
