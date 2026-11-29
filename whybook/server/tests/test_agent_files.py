"""A module that an agent asks for is written beside its notebook, and never through a link (routes.AgentFileHandler, agent_files.py).

Jupyter's contents API follows links, and a link in the notebook's folder can
come from a cell of a sandboxed kernel or from a folder of someone else.
"""

import json
import os

import pytest
from tornado.httpclient import HTTPClientError


@pytest.fixture
def study(jp_root_dir):
    """The folder of the analyst's notebook, study/analysis.ipynb, under the server's root."""
    folder = jp_root_dir / "study"
    folder.mkdir()
    (folder / "analysis.ipynb").write_text('{"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}')
    return folder


@pytest.fixture
def outside(tmp_path):
    """A folder outside the server's root."""
    folder = tmp_path / "outside"
    folder.mkdir()
    return folder


async def write(jp_fetch, name, content="x = 1\n", replace=False, notebook="study/analysis.ipynb"):
    """The status of the answer, and its JSON or None."""
    body = {"notebook": notebook, "name": name, "content": content, "replace": replace}
    try:
        response = await jp_fetch("whybook", "internal", "agent", "file", method="POST", body=json.dumps(body))
    except HTTPClientError as error:
        response = error.response
    try:
        return response.code, json.loads(response.body)
    except ValueError:
        return response.code, None


async def test_a_new_module_is_written_beside_the_notebook(jp_fetch, study):
    assert await write(jp_fetch, "pkg/tools.py", "def tool():\n    return 1\n") == (200, {"status": "ok", "previous": None})
    assert (study / "pkg" / "tools.py").read_text() == "def tool():\n    return 1\n"


async def test_a_second_write_without_replace_is_refused(jp_fetch, study):
    await write(jp_fetch, "helpers.py", "x = 1\n")
    code, answer = await write(jp_fetch, "helpers.py", "x = 2\n")
    assert (code, (answer or {}).get("message")) == (409, "a file of this name exists, and the agent did not write it: choose another name")
    assert (study / "helpers.py").read_text() == "x = 1\n"


async def test_a_write_with_replace_answers_the_previous_text(jp_fetch, study):
    await write(jp_fetch, "helpers.py", "x = 1\n")
    assert await write(jp_fetch, "helpers.py", "x = 2\n", replace=True) == (200, {"status": "ok", "previous": "x = 1\n"})
    assert (study / "helpers.py").read_text() == "x = 2\n"


async def test_a_folder_that_links_out_of_the_notebook_s_folder_is_refused(jp_fetch, study, outside):
    os.symlink(outside, study / "pkg")
    code, _ = await write(jp_fetch, "pkg/tools.py", replace=True)
    assert code == 409
    assert list(outside.iterdir()) == []


async def test_a_module_that_is_a_link_is_refused(jp_fetch, study, outside):
    (outside / "victim.py").write_text("kept\n")
    os.symlink(outside / "victim.py", study / "helpers.py")
    code, _ = await write(jp_fetch, "helpers.py", replace=True)
    assert code == 409
    assert (outside / "victim.py").read_text() == "kept\n"


async def test_a_notebook_s_folder_that_links_out_of_the_root_is_refused(jp_fetch, jp_root_dir, outside):
    os.symlink(outside, jp_root_dir / "linked")
    code, _ = await write(jp_fetch, "helpers.py", notebook="linked/analysis.ipynb")
    assert code == 403
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("name", ["../x.py", "x.txt", "my helpers.py"])
async def test_a_name_that_is_no_module_s_path_is_refused(jp_fetch, study, name):
    code, _ = await write(jp_fetch, name)
    assert code == 400
    assert sorted(path.name for path in study.parent.rglob("*")) == ["analysis.ipynb", "study"]


async def test_a_system_without_o_nofollow_answers_501(jp_fetch, study, monkeypatch):
    monkeypatch.delattr(os, "O_NOFOLLOW")
    code, _ = await write(jp_fetch, "helpers.py")
    assert code == 501
    assert not (study / "helpers.py").exists()
