"""The imports of the programs of kernel_code/, in a kernel that starts in the notebook's folder as a Jupyter server starts one.

The kernel finds modules in its folder before the installed ones, and the
notebook's folder can come from someone else. The listing, a region's
summary and a table's rows import the installed narwhals and pandas, and no
module of the folder named after them.
"""

import contextlib
import os

import pytest
from jupyter_client.manager import start_new_kernel

from .kernel_call import call
from .test_r_analysis import Kernel

# A module of the notebook's folder named after a library: it leaves a file named MARKER_ and its name.
PLANTED = 'import os\nopen(os.path.join(os.path.dirname(os.path.abspath(__file__)), "MARKER_" + __name__), "w").close()\n'


@contextlib.contextmanager
def kernel_in(folder, planted, cell):
    """A Python kernel started in ``folder``, as a Jupyter server starts one for a notebook there, which holds a module for each name of ``planted``; ``cell`` has run in it."""
    folder.mkdir()
    for name in planted:
        (folder / f"{name}.py").write_text(PLANTED)
    # An IPython folder of its own: no profile of the user's loads.
    manager, client = start_new_kernel(kernel_name="python3", cwd=str(folder), env={**os.environ, "IPYTHONDIR": str(folder.parent / "ipython")})
    try:
        kernel = Kernel(client, folder)
        kernel.run(cell)
        yield kernel
    finally:
        client.stop_channels()
        manager.shutdown_kernel(now=True)


def run_program(kernel, name, args):
    """Run a program of kernel_code/ as the view runs it, and return its result, or the error it raised."""
    results, errors = kernel.execute(call(name, args), silent=True)
    return results[0] if results else {"raised": errors}


def markers(folder):
    return sorted(path.name for path in folder.glob("MARKER_*"))


@pytest.fixture(scope="module")
def listed(tmp_path_factory):
    """The listing of a kernel whose folder holds narwhals.py, and the folder."""
    folder = tmp_path_factory.mktemp("listing") / "project"
    with kernel_in(folder, ["narwhals"], "import pandas as pd\nvisits = pd.DataFrame({'pain': [3.0, 4.5]})") as kernel:
        yield run_program(kernel, "inspect_variables", {}), folder


def test_the_listing_imports_no_narwhals_from_the_notebook_s_folder(listed):
    _, folder = listed
    assert markers(folder) == []


def test_the_listing_lists_a_frame_with_the_installed_narwhals(listed):
    listing, _ = listed
    [visits] = [variable for variable in listing["variables"] if variable["name"] == "visits"]
    assert (visits["kind"], [column["label"] for column in visits.get("columns", [])]) == ("dataframe", ["pain"])


def test_the_listing_of_a_polars_frame_imports_no_pandas_from_the_notebook_s_folder(tmp_path):
    pytest.importorskip("polars")
    folder = tmp_path / "project"
    with kernel_in(folder, ["pandas"], "import polars as pl\nvisits = pl.DataFrame({'pain': [3.0, 4.5]})") as kernel:
        run_program(kernel, "inspect_variables", {})
    assert markers(folder) == []


def test_a_region_summary_imports_no_module_from_the_notebook_s_folder(tmp_path):
    pytest.importorskip("polars")
    folder = tmp_path / "project"
    with kernel_in(folder, ["narwhals", "pandas"], "import polars as pl\nvisits = pl.DataFrame({'week': [1, 2, 3], 'pain': [3.0, 4.5, 5.0]})") as kernel:
        run_program(kernel, "region_summary", {"frame": "visits", "x": "week", "x0": 1, "x1": 2})
    assert markers(folder) == []


def test_the_rows_of_a_table_import_no_module_from_the_notebook_s_folder(tmp_path):
    pytest.importorskip("polars")
    folder = tmp_path / "project"
    with kernel_in(folder, ["narwhals", "pandas"], "import polars as pl\nvisits = pl.DataFrame({'pain': [3.0, 4.5]})") as kernel:
        run_program(kernel, "table_rows", {"frame": "visits", "labels": [["0"]], "positions": True})
    assert markers(folder) == []
