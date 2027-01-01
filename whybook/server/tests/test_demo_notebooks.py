"""The demo notebooks in examples/pain_diary, as make_notebook.py --execute and make_later.py write them.

Both keep the outputs of a run, which GitHub and Binder show before anything
runs. Both run from their own folder, where they import prep.
"""

import sys
from pathlib import Path

import nbformat
import pytest

DEMO = Path(__file__).resolve().parents[3] / "examples" / "pain_diary"
sys.path.insert(0, str(DEMO.parents[1] / "scripts" / "examples"))

from kept_state import fingerprint  # noqa: E402

NOTEBOOKS = ["pain_diary_cohort.ipynb", "pain_diary_cohort_6h.ipynb"]


@pytest.mark.parametrize("name", NOTEBOOKS)
def test_the_demo_keeps_a_run_without_an_error(name):
    code = [cell for cell in nbformat.read(DEMO / name, 4).cells if cell.cell_type == "code"]
    assert [cell.id for cell in code if not cell.execution_count] == []
    assert [cell.id for cell in code for output in cell.outputs if output.output_type == "error"] == []


def test_the_demo_keeps_the_library_defaults_that_show_with_no_model():
    """The view uses them only for the code that they were kept with, so a cell changed without its analysis has none."""
    cells = {cell.id: cell for cell in nbformat.read(DEMO / "pain_diary_cohort.ipynb", 4).cells if cell.cell_type == "code"}
    kept = {name: cell.metadata["whybook"]["analysis"] for name, cell in cells.items()}
    assert {name for name, cell in cells.items() if kept[name]["source"] != fingerprint(cell.source)} == set()
    defaults = {name: [(d["name"], d["value"]) for d in analysis["decisions"] if d["provenance"] == "library_default"] for name, analysis in kept.items()}
    assert defaults["weekly"] == [("how", "'inner'")]
    assert defaults["lmm"] == [("reml", "True")]


@pytest.mark.demo
@pytest.mark.parametrize("name", NOTEBOOKS)
def test_the_demo_runs_from_its_folder(name, tmp_path, monkeypatch):
    """Run all, as the README asks: a kernel in the notebook's folder runs every cell. Each notebook takes 10 to 20 s.

    The first notebook runs in a folder that `python -m whybook.demo` writes,
    so the files that the command copies are enough to run it. The later one
    runs in examples/pain_diary.
    """
    for module in ("nbclient", "ipykernel", "numpy", "pandas", "scipy", "statsmodels"):
        pytest.importorskip(module)
    from nbclient import NotebookClient

    from whybook import demo

    # IPython's history in a folder of the test's own: the history file in the
    # home folder is shared with the user's kernels.
    monkeypatch.setenv("IPYTHONDIR", str(tmp_path / "ipython"))
    folder = DEMO
    if name == demo.NOTEBOOK:
        folder = tmp_path / "pain_diary"
        assert demo.main([str(folder)]) == 0
    notebook = nbformat.read(folder / name, 4)
    # execute() raises CellExecutionError at the first cell that fails.
    NotebookClient(notebook, timeout=600, kernel_name="python3", resources={"metadata": {"path": str(folder)}}).execute()
    assert all(cell.execution_count for cell in notebook.cells if cell.cell_type == "code")
