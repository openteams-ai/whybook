"""A long column name, from a data file or a frame of the kernel, does not stop the Jupyter server (reshape.py, routes.py).

Every column name of a dropped file and of the kernel's frames is tested for
a number at its end, such as pain_1, on the server's event loop.
"""

import json
import re
import threading
import time

import pytest

from whybook.server import routes
from whybook.server.questions import reshape

# The reference of each name's stub and number: a regular expression whose time grows with the square of a name's length.
OLD = re.compile(r"^(?P<stub>.*[A-Za-z].*?)_(?P<number>\d+)$")

NAMES = [
    "pain_1",
    "pain_12",
    "x_1_2",
    "_1",
    "a_",
    "é_3",
    "score_٣",
    "sleep_07",
    "q3_7",
    "visit_0",
    "patient_id",
    "week",
    "pain__2",
    "_a_1",
    "1_2",
    "a1_2",
    "Ω_1",
    "pain_1 ",
    "pain_1\n",
    "pain\n_1",
]


def test_a_name_of_200_000_letters_is_tested_at_once():
    started = time.perf_counter()
    reshape.stub_groups(["patient_id", "a" * 200_000, "pain"])
    assert time.perf_counter() - started < 0.5


@pytest.mark.parametrize("name", NAMES)
def test_a_name_gives_the_stub_and_the_number_of_the_old_expression(name):
    match = OLD.match(name)
    assert reshape.stub_number(name) == ((match["stub"], match["number"]) if match else None)


async def test_a_dropped_file_is_read_in_a_worker_thread(jp_fetch, jp_root_dir, monkeypatch):
    (jp_root_dir / "diary.csv").write_text("patient_id,week,pain_1,pain_2\nP001,1,3,4\nP002,1,5,2\n")
    threads = []
    read = routes.file_options

    def recorded(*args):
        threads.append(threading.get_ident())
        return read(*args)

    monkeypatch.setattr(routes, "file_options", recorded)
    body = {"source": {"kind": "file", "path": "diary.csv"}, "context": {}}
    response = await jp_fetch("whybook", "drop", method="POST", body=json.dumps(body))
    assert json.loads(response.body)["options"]
    # The test runs on the server's event loop.
    assert threads and threads[0] != threading.get_ident()
