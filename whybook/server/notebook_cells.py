"""The cells of the notebook that a model reads with a question.

The page sends every cell of the notebook, in order (``sentCell`` in
src/model/agent.ts), with the index of the cell that the question is asked at
and those of the cells that make its variables. A notebook can be longer than
a model should read for one question, so the cells go in by how near they are
to the question, up to ``MAX_CHARS`` characters. The model reads them in the
order of the notebook, with the titles of the next ones, and an agent opens a
cell that was left out with ``read_cells``.

A position counts the cells of the notebook from 1, texts included. A label
does not tell cells apart: those that never ran share ``[ ]``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import cached_property
from itertools import islice
from typing import Any, Collection, Iterator

from .questions.models import TITLE_CHARS, InvalidRequest

# The characters of all the cells that go with a question, as the prompt writes them.
MAX_CHARS = 100_000
# The characters of one cell: its code, the code of the asked cell, its output, and the text of a text cell.
MAX_CODE = 8_000
MAX_ASKED_CODE = 20_000
MAX_OUTPUT = 4_000
MAX_TEXT = 3_000
# The cells left out that go by title, and those that one call of read_cells opens.
MAX_TITLES = 100
MAX_OPENED = 10
# Without a mark, a cell that stops in the middle reads as a mistake of the analyst.
CUT = "\n[cut here: the rest is only in the notebook]"

# The tool of an agent whose prompt leaves cells out.
READ_CELLS: dict[str, Any] = {
    "description": (
        "Read cells of the notebook that are not in \"cells\", such as those that \"cells_left_out\""
        " names: the code of each, and what its outputs show. It adds no cell, and runs none."
    ),
    "schema": {
        "type": "object",
        "properties": {
            "positions": {
                "type": "array",
                "items": {"type": "integer"},
                "minItems": 1,
                "maxItems": MAX_OPENED,
                "description": (
                    f"The positions of up to {MAX_OPENED} cells, such as [12, 14]. Each title in \"cells_left_out\""
                    " starts with the position of its cell. The cells without a title there have a position too: they"
                    " are numbered in order, from 1 to its \"of\"."
                ),
            },
        },
        "required": ["positions"],
    },
}


def cut(text: str, limit: int) -> str:
    """The text up to a limit, with a mark where it stops: before a word that the limit divides, since the masking of secrets does not find half of a key."""
    if len(text) <= limit:
        return text
    return re.sub(r"\s\S*\Z", "", text[:limit]) + CUT


def _size(entry: dict[str, Any]) -> int:
    """The most characters that a cell takes in a prompt, with its indentation."""
    return len(json.dumps({"cells": [entry]}, indent=1))


@dataclass(frozen=True)
class NotebookCells:
    """The cells of a notebook, and where among them a question is asked."""

    cells: tuple[dict[str, Any], ...]
    # The index of the cell that the question is asked at, or None at the end of the notebook.
    asked: int | None = None
    # The indexes of the cells that go in right after it, such as those that make its variables.
    needed: frozenset[int] = frozenset()
    # The text of an output holds values: with the data kept here, only the number of outputs goes.
    keep_local: bool = False

    @classmethod
    def from_json(cls, cells: list[Any], cell_index: int | None = None, makers: Collection[int] = ()) -> NotebookCells | None:
        """The cells of a request, or None for a request that gives their titles alone."""
        if not cells or isinstance(cells[0], str):
            return None
        if not all(isinstance(cell, dict) for cell in cells):
            raise InvalidRequest("each cell of the notebook must be an object")
        last = len(cells) - 1
        return cls(
            cells=tuple(cells),
            asked=None if cell_index is None else min(max(cell_index, 0), last),
            needed=frozenset(index for index in makers if 0 <= index <= last),
        )

    def _order(self) -> Iterator[int]:
        """The cells by how much the question needs them: the asked one, those that make its variables, then the nearest, two above for each one below."""
        asked = len(self.cells) if self.asked is None else self.asked
        first = [] if self.asked is None else [asked]
        first += sorted(self.needed - {asked}, key=lambda index: abs(asked - index))
        yield from first
        above = (index for index in reversed(range(asked)) if index not in first)
        below = (index for index in range(asked + 1, len(self.cells)) if index not in first)
        # A side that runs out leaves its room to the other.
        while near := [*islice(above, 2), *islice(below, 1)]:
            yield from near

    @cached_property
    def _split(self) -> tuple[list[int], list[int]]:
        """The cells that go to the model, and those left out, the nearest first."""
        order = list(self._order())
        room = MAX_CHARS
        for count, index in enumerate(order):
            room -= _size(self.read(index))
            # The first cell goes whatever its size.
            if room < 0 and count:
                return order[:count], order[count:]
        return order, []

    @property
    def left_out(self) -> list[int]:
        """The cells that the prompt does not hold, the nearest first."""
        return self._split[1]

    def read(self, index: int) -> dict[str, Any]:
        """One cell as a model reads it: its position, and its text, or its code and what its outputs show."""
        cell = self.cells[index]
        entry: dict[str, Any] = {"position": index + 1}
        if isinstance(cell.get("text"), str):
            return {**entry, "text": cut(cell["text"], MAX_TEXT)}
        entry["label"] = str(cell.get("label") or "")[:20]
        entry["title"] = str(cell.get("title") or "")[:TITLE_CHARS]
        entry["code"] = cut(str(cell.get("code") or ""), MAX_ASKED_CODE if index == self.asked else MAX_CODE)
        outputs = [text for text in cell.get("outputs") or [] if isinstance(text, str) and text]
        if outputs and self.keep_local:
            entry["outputs_kept_here"] = len(outputs)
        elif outputs:
            entry["output"] = cut("\n".join(outputs), MAX_OUTPUT)
        return entry

    def _title(self, index: int) -> str:
        """The name of a cell left out: its position, label and title, or its position and the first line of its text."""
        cell = self.cells[index]
        if isinstance(cell.get("text"), str):
            name = cell["text"].strip().partition("\n")[0]
        else:
            name = f"{cell.get('label') or ''} {cell.get('title') or ''}"
        return f"{index + 1} {name}"[:TITLE_CHARS]

    def fields(self) -> dict[str, Any]:
        """The fields of a prompt: the cells, in the order of the notebook, and the titles of the nearest ones left out."""
        picked, left_out = self._split
        fields: dict[str, Any] = {"cells": [self.read(index) for index in sorted(picked)]}
        if left_out:
            fields["cells_left_out"] = {
                "number": len(left_out),
                "of": len(self.cells),
                "titles": [self._title(index) for index in sorted(left_out[:MAX_TITLES])],
            }
        return fields

    def open(self, positions: list[int]) -> dict[str, Any]:
        """What read_cells returns: the cells at these positions, or why it is refused."""
        if not 1 <= len(positions) <= MAX_OPENED:
            return {"status": "refused", "error": f"read_cells takes 1 to {MAX_OPENED} positions"}
        wrong = next((position for position in positions if not 1 <= position <= len(self.cells)), None)
        if wrong is not None:
            return {"status": "refused", "error": f"no cell at position {wrong}: the positions of this notebook run from 1 to {len(self.cells)}"}
        return {"status": "ok", "cells": [self.read(int(position) - 1) for position in positions]}
