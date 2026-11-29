"""How long the execution guard reads a long cell: the time grows in proportion to the cell.

The guard reads a model's cell on the server's event loop, before the cell runs. A cell of thousands of
lines, such as a table written out as assignments, must not hold the server for a minute.
"""

import ast
import time

import pytest

from whybook.server.guard import rules


def seconds(code):
    started = time.perf_counter()
    rules.check_code(code)
    return time.perf_counter() - started


def test_a_cell_of_2000_literal_assignments_is_read_in_under_two_seconds():
    assert seconds("\n".join(f'a{index} = "x{index}"' for index in range(2000))) < 2


def test_a_cell_of_2000_literal_lists_and_one_command_is_read_in_under_two_seconds():
    code = "\n".join(f'a{index} = ["ls", "{index}"]' for index in range(2000)) + "\nimport subprocess\nsubprocess.run(a0)"
    assert seconds(code) < 2


def test_a_cell_of_4000_calls_is_read_in_under_two_seconds():
    assert seconds("import requests\n" + "\n".join(f'requests.get("https://example.org/{index}")' for index in range(4000))) < 2


def test_a_call_that_takes_2000_names_of_literals_is_read_in_under_two_seconds():
    names = [f"a{index}" for index in range(2000)]
    code = "\n".join(f'{name} = "x"' for name in names) + f"\nprint({', '.join(names)})"
    assert seconds(code) < 2


SOURCES = [
    'import subprocess\nsubprocess.run(["ls", "-la",\n    "data"], check=True)\n',
    # Columns count bytes of UTF-8, not characters.
    'label = "\N{GREEK SMALL LETTER ALPHA}\N{GREEK SMALL LETTER BETA}"; print(label, open("donn\N{LATIN SMALL LETTER E WITH ACUTE}es.csv").read())',
    # The parser ends a line at a carriage return, alone or before a line feed, and not at a form feed.
    "x = 1\r\ny = f(x,\r\n      2)\rz = g(y)\n",
    "x = 1\n\x0cy = [1,\n 2]\nprint(x, y)",
    's = "a\x0cb"\nprint(s,\n      len(s))',
    "def f(a, b):\n    return a(b)(\n        1,\n    )\n\nf(len, 'x')",
]


@pytest.mark.parametrize("source", SOURCES)
def test_the_code_of_a_node_is_what_python_gives_for_it(source):
    for node in ast.walk(ast.parse(source)):
        assert rules._segment(source, node) == ast.get_source_segment(source, node)
