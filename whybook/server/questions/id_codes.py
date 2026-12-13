"""The rule of a date inside sample IDs, crossed with the groups that the analysis compares (design iteration 1.170).

In PanSeer (Chen et al. 2020), every sample ID holds six digits that read as
a date, as 180513 of TSH-PL180513004, and no pre-diagnosis sample shares a
code with a healthy sample. No column held the code, so the batch rule
(1.163) had nothing to ask about. The kernel's listing finds a date inside
the IDs of a frame's index, of a column of text, and of a list, a tuple, a
set or an array (``id_date`` in kernel_code/inspect_variables.py). It also
names the lists of IDs of one form that share no ID, the largest first: the
groups, as healthy_samples, post_diagnosis_samples and pre_diagnosis_samples
are. "Is the date code in the sample IDs confounded with the groups?" asks
about those lists, and "Is the date code in the IDs of info confounded with
Sample Type?" about the IDs of a frame beside a column that the cells
compare, as the batch rule finds it. ``whybook.code_in_ids`` answers both
with no model.

A code of one value, or of one value for each ID, marks no batch: the rule
asks when 2 to 50 codes hold 2 IDs or more each on average. When each list
holds one code of its own, the code is the group's label, and the rule asks
nothing. The listing gives where the date sits and how many values it has,
and never an ID or a code.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Protocol

from .. import codegen
from . import batches
from .marks import as_data
from .models import Context
from .templates import MAX_GROUP_LEVELS

# A batch has 2 to this many codes, each held by 2 IDs or more on average, in 10 IDs or more.
MOST_CODES = 50
FEWEST_IDS = 10
# The rule offers at most this many questions to "Worth asking next".
MAX_QUESTIONS = 2

LISTS_TEXT = "Is the date code in the sample IDs confounded with the groups?"


class _Cell(Protocol):
    source: str
    formulas: tuple[str, ...]


@dataclass(frozen=True)
class Question:
    """A question of the rule, with its reason, the code that answers it, and the names that tell it from another."""

    text: str
    reason: str
    code: str
    names: tuple[str, ...]


def batch_like(codes: int, ids: int) -> bool:
    """Whether a code can mark a batch: 2 to 50 values, each held by 2 IDs or more on average."""
    return ids >= FEWEST_IDS and 2 <= codes <= MOST_CODES and 2 * codes <= ids


def _listed(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def labels(names: Iterable[str]) -> list[str]:
    """The groups as the answer names them: the lists' names without a word that they all share at an end.

    ``["healthy", "post_diagnosis", "pre_diagnosis"]`` for healthy_samples,
    post_diagnosis_samples and pre_diagnosis_samples. The names as they are
    when two would read the same, or one would be empty.
    """
    names = list(names)
    found = [batches.words(name) for name in names]
    cut = list(names)
    for at in (-1, 0):
        if all(len(words) > 1 for words in found) and len({words[at] for words in found}) == 1:
            word = found[0][at]
            cut = [_without(name, word, at) for name in cut]
            found = [words[:-1] if at == -1 else words[1:] for words in found]
    return cut if all(cut) and len(set(cut)) == len(cut) else names


def _without(name: str, word: str, at: int) -> str:
    """``name`` without ``word`` at its end (``at`` -1) or its start (0), and the underscores beside it: healthy for healthy_samples."""
    lowered = name.lower()
    if at == -1 and lowered.endswith(word):
        return name[: -len(word)].rstrip("_")
    if at == 0 and lowered.startswith(word):
        return name[len(word) :].lstrip("_")
    return name


def of_lists(context: Context) -> list[Question]:
    """The lists of IDs that the listing finds to be groups, when their IDs hold a date that can mark a batch."""
    found = []
    seen: set[tuple[str, ...]] = set()
    for codes in context.ids.values():
        item = codes.items
        if item is None or len(item.groups) < 2 or item.groups in seen:
            continue
        seen.add(item.groups)
        members = [context.ids[name].items if name in context.ids else None for name in item.groups]
        if any(member is None for member in members) or item.group_codes is None or item.group_ids is None:
            continue
        if not batch_like(item.group_codes, item.group_ids):
            continue
        # One code of its own for each list: the code names the group.
        if item.group_codes == len(members) and all(member is not None and member.codes == 1 for member in members):
            continue
        groups = list(item.groups)
        mapping = ", ".join(f"{codegen.literal(label)}: {name}" for label, name in zip(labels(groups), groups))
        reason = f"the {item.group_ids:,} IDs of {_listed(groups)} hold {item.group_codes} dates of {item.digits} digits"
        found.append(Question(LISTS_TEXT, reason, _code(LISTS_TEXT, f"{{{mapping}}}"), tuple(groups)))
    return found


def of_frames(cells: Iterable[_Cell], context: Context) -> list[Question]:
    """The IDs of a frame, its index or a column, that hold a date, each with the column of groups that most cells compare."""
    compared = batches.compared_columns(cells)
    found: list[tuple[tuple[int, bool, int], Question]] = []
    for frame, codes in context.ids.items():
        columns = context.frames.get(frame)
        if not columns:
            continue
        held = [(None, codes.index)] if codes.index else []
        held += [(label, code) for label, code in codes.columns.items() if label in columns]
        for column, code in held:
            if code is None or not batch_like(code.codes, code.ids):
                continue
            best: tuple[tuple[int, bool, int], str] | None = None
            for group, count in compared.items():
                if group == column or group not in columns or not batches.group_column(frame, group, context):
                    continue
                rank = (count, columns[group] in batches.NAMED_TAGS, -(context.levels(frame, group) or MAX_GROUP_LEVELS))
                if best is None or rank > best[0]:
                    best = (rank, group)
            if best is None:
                continue
            group = best[1]
            if column is None:
                text = f"Is the date code in the IDs of {as_data(frame)} confounded with {as_data(group)}?"
                where = f"the {code.ids:,} IDs of {frame}"
                call = f"{frame}, {codegen.literal(group)}"
            else:
                text = f"Is the date code in {as_data(column)} confounded with {as_data(group)}?"
                where = f"the {code.ids:,} values of {column}"
                call = f"{frame}, {codegen.literal(group)}, ids={codegen.literal(column)}"
            reason = f"{where} hold {code.codes} dates of {code.digits} digits, and the analysis compares {group}"
            found.append((best[0], Question(text, reason, _code(text, call), (frame, column or "", group))))
    found.sort(key=lambda pair: pair[0], reverse=True)
    return [question for _, question in found]


def _code(text: str, arguments: str) -> str:
    """The cell that answers the question: ``whybook.code_in_ids`` on the groups and their IDs."""
    return "\n".join([codegen.comment(text), "import whybook", "", f"whybook.code_in_ids({arguments})"])


def questions(cells: Iterable[_Cell], context: Context) -> list[Question]:
    """The questions of the rule, at most MAX_QUESTIONS: those of lists of IDs first, then those of frames."""
    cells = list(cells)
    return (of_lists(context) + of_frames(cells, context))[:MAX_QUESTIONS]
