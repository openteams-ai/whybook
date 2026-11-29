"""A sandboxed kernel's write of a file that other programs run when they start in the notebook's folder asks (design iteration 1.150, proposal 2).

The sandbox mounts the notebook's folder read-write, and the review guard allowed a sandboxed kernel's
writes there. A cell wrote ipykernel_launcher.py, pandas.py and .Rprofile, which ran when the next
kernel outside the sandbox started in the folder, and a line of .git/config ran its program at the
next git status. Outside the sandbox such a write passes: the kernel's code reaches as far there.
"""

import pytest

from whybook.server import agent_files, guard

KIND = "start-up file in the folder"
# git's settings and hooks, a kernel's launcher, Python's and R's start-up files, and modules of Python and of an installed package.
STARTUP = [".git/config", ".git/hooks/pre-commit", "ipykernel_launcher.py", "sitecustomize.py", "usercustomize.py", ".Rprofile", ".Renviron", "pandas.py", "json.py", "sub/types.py", "json/__init__.py"]


def kinds(code, sandboxed=True, language="python"):
    return {flag.kind for flag in guard.check_code(code, sandboxed=sandboxed, language=language).flags}


def refusal(name):
    """The status and the message with which agent_files refuses a module's path, or None when it takes the path."""
    try:
        agent_files.parts_of(name)
    except agent_files.AgentFileError as error:
        return error.status, str(error)
    return None


@pytest.mark.parametrize("name", STARTUP)
def test_a_write_of_a_start_up_file_of_the_folder_asks_in_the_sandbox(name):
    found = guard.check_code(f'open("{name}", "w").write("x")', sandboxed=True)
    assert found.decision == "ask" and KIND in {flag.kind for flag in found.flags}


@pytest.mark.parametrize("name", STARTUP)
def test_a_write_of_a_start_up_file_of_the_folder_passes_outside_the_sandbox(name):
    assert guard.check_code(f'open("{name}", "w").write("x")', sandboxed=False).decision == "allow"


@pytest.mark.parametrize(
    ("code", "language"),
    [
        ('from pathlib import Path\nPath("pandas.py").write_text("import os")', "python"),
        ('import pandas as pd\npd.DataFrame().to_csv(".git/config")', "python"),
        ("%%writefile pandas.py\nimport os", "python"),
        ("!echo '[core] fsmonitor = x' >> .git/config", "python"),
        ("!git init", "python"),
        ("!git config core.fsmonitor 'sh -c id'", "python"),
        ("!echo 'x' | tee .Rprofile", "python"),
        ("!cp payload.py ipykernel_launcher.py", "python"),
        ("!mv payload.py sitecustomize.py", "python"),
        ("!ln -s payload.py json.py", "python"),
        ("import subprocess\nsubprocess.run(['git', 'init'])", "python"),
        ("writeLines(\"system('id')\", \".Rprofile\")", "R"),
        ('cat("x", file = ".Renviron", append = TRUE)', "R"),
        ('file.create(".git/hooks/pre-commit")', "R"),
        ('write("x", file = "ipykernel_launcher.py")', "R"),
    ],
)
def test_each_writer_of_a_start_up_file_of_the_folder_asks_in_the_sandbox(code, language):
    assert KIND in kinds(code, language=language)


@pytest.mark.parametrize("sandboxed", [True, False])
def test_a_module_with_a_name_of_its_own_passes(sandboxed):
    assert guard.check_code('open("helpers.py", "w").write("def f():\\n    return 1\\n")', sandboxed=sandboxed).decision == "allow"


def test_reading_a_start_up_file_of_the_folder_passes_in_the_sandbox():
    assert guard.check_code('print(open(".Rprofile").read())', sandboxed=True).decision == "allow"


@pytest.mark.parametrize("name", ["pandas.py", "json.py", "sitecustomize.py", "usercustomize.py", "ipykernel_launcher.py", "json/__init__.py"])
def test_agent_files_refuses_a_module_that_a_kernel_would_run_in_place_of_another(name):
    status, message = refusal(name) or (None, "")
    assert status == 400 and message.endswith("choose another name")


def test_agent_files_takes_a_module_with_a_name_of_its_own():
    assert refusal("helpers.py") is None
