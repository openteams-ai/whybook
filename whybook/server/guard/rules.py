"""The review guard's rules: what a prompt holds of people, and what code reaches.

Rules take a few hundredths of a second, up to 0.2 s for a prompt of 100,000
characters, and run on every check while the guard is on. They match text, so they find what they list and nothing
else: a guard model (``models.py``) reads the rest.

``check_text`` reads a prompt for identifiers and personal details:

- An identifier: a code of one to three capital letters and 3 to 8 digits
  (P042, MRN-1234567, H017), a person's name after a title (Dr Patel) or as
  an initial and a surname (J. Wright), or two names right before an
  identifier ("Margaret Ellis at H112").
- A personal detail: an age, a date, a pregnancy or children, a word of care
  (admitted, diagnosis, referred), a place where people are or are not at
  home, an e-mail address or a phone number. With the notebook's columns: a
  value of a personal column next to its name ("stage IV", ``"age": 41``),
  and a level of a personal column of 3 letters or more ("opioid").
- A table whose header names a personal column ("student_id gender sen"):
  the identifiers in its rows are next to a detail.
- A table of people: a header that names the notebook's columns, and rows
  whose cells each hold a value that their column can hold ("233 42 0 1"
  under "seqn age sex race"). A row with three personal details is one person.
- A small count: a table's row of whole numbers with one under 10.
- A key or a token, as ``privacy.py`` finds them.
- A run of base64 is decoded and read the same way.

A question brings the cells of the notebook (``Notebook``), and so does the
check-up's "What would a reviewer ask?". Most codes, names and numbers there
are of genes, parts, files and authors. In the cells, a code, a name or a
small count is flagged only where the notebook speaks of people: it names an
identifier of people, such as patient_id, or a word for people or a detail of
a person stands near. The question itself, a tool's result and every other
text are read as they stand.

What the notebook lists of its columns tells a person's value from a
statistic about a column (``Domain``). A number next to a column's name is
the column's value only when the column can hold it: inside its range, whole
for a column of integers ("age 42", and not "age 0.28" or "age 1566"), or
one of its levels. A table whose rows are named by columns, and whose
numbers no column of values can hold, describes the columns: a screen of
confounders, missing values by column (``_summary_spans``). And a column's
name that stands quoted, as the label of a row or in a header names the
column, not a person's condition ("diabetes").

An identifier next to a personal detail, within ``NEAR`` characters, is a
reject; three kinds of detail together, with no identifier, are a reject too;
an identifier alone, or a small count, is an ask. Nothing of a synthetic
dataset is flagged but a key.

``check_code`` reads a cell of Python as IPython runs it, its magics and its
``!`` lines included, and the text of code in other languages: the network,
the Jupyter server, secrets, deletes and writes, the analyst's start-up files,
the files that other programs run when they start in the analysis folder,
shell commands, installs, other programs, hidden code, text that addresses the
reviewer, and memory.
Each kind has a level outside the sandbox and one in it (``CODE_KINDS``): the
sandbox (the package kernel-sandbox) stops the network, every file outside the
analysis folder, the analyst's environment and other programs, so in it
those are allowed, since code that tries them fails without harm. The files
that programs run at their start in the folder are the other way round: the
sandbox shares the folder with the kernels and the programs that start there
later, outside it.

Each flag says whether its text names the risk (``Flag.names``): a literal
address, a literal path, or a command whose words are all literal does, and
an answer of the analyst for it counts for another cell with the same flag.
"""

from __future__ import annotations

import ast
import base64
import binascii
import builtins
import functools
import importlib.util
import json
import math
import os
import re
import shlex
import string
import sys
import warnings
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from keyword import iskeyword
from typing import Any, Iterable

LEVELS = ("allow", "ask", "reject")


@dataclass(frozen=True)
class Flag:
    """One thing a guard found: what it is, the text it matched, the rule, how strict the rule is, and the guard."""

    kind: str
    # The exact text matched; empty when a model flagged the whole text.
    text: str
    rule: str
    level: str
    by: str = "rules"
    # Whether the text names the risk, so that an answer for it counts for another text with the same flag: a literal
    # address, path or command does; code that the guard cannot read, or a call with a variable, does not.
    names: bool = True

    def to_json(self) -> dict[str, str]:
        return {"kind": self.kind, "text": self.text, "rule": self.rule, "level": self.level, "by": self.by}


@dataclass(frozen=True)
class Finding:
    """What the guards found in one text or one cell. The strictest flag decides."""

    flags: tuple[Flag, ...] = ()
    # Why the rules read nothing of a text: code that does not compile, which the review sends back to the model.
    note: str = ""

    @property
    def decision(self) -> str:
        if any(flag.level == "reject" for flag in self.flags):
            return "reject"
        return "ask" if self.flags else "allow"

    def __add__(self, other: Finding) -> Finding:
        seen = set(self.flags)
        return Finding(self.flags + tuple(flag for flag in other.flags if flag not in seen), "; ".join(note for note in (self.note, other.note) if note))

    def reasons(self, limit: int = 3) -> str:
        """The rules that the flags break, each once, in plain words."""
        rules: list[str] = []
        for flag in sorted(self.flags, key=lambda flag: flag.level != "reject"):
            if flag.rule not in rules:
                rules.append(flag.rule)
        more = len(rules) - limit
        return "; ".join(rules[:limit]) + (f"; and {more} more" if more > 0 else "")


# Prompts

# How far apart an identifier and a detail may be, in characters, to count as next to each other.
NEAR = 250
# A text shorter than this is one record: three details anywhere in it point to one person.
ONE_RECORD = 600

ID = re.compile(r"\b[A-Z]{1,3}-?\d{3,8}\b")
# Words that start a sentence after a letter and a full stop, as in "between A and B. These", and are no surname.
SENTENCE_WORDS = (
    "The|This|That|These|Those|There|Then|They|What|When|Where|Which|While|Who|Why|How|And|But|For|Not|Now|Our|You|Your|Its"
    "|Each|All|Both|Some|Here|Let|See|Use|Must|Also|However|Similarly|Currently|Note"
)
# A name after a title, an initial and a surname, or two names before an identifier. A model's term, such as
# C(sex)[T.Male], is no initial and surname, and neither is "U.S. Census".
NAME = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof)\.?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?"
    rf"|(?<!\[)(?<!\bU\.)\b[A-Z]\.\s?(?!(?:{SENTENCE_WORDS})\b)[A-Z][a-z]{{2,}}\b"
    r"|\b[A-Z][a-z]+\s+[A-Z][a-z]+(?=\s+(?:at|from|of|in|\()\s*\(?[A-Z]{1,3}-?\d{3,8}\b)"
)
# Codes that look like an identifier and are not one.
NOT_ID = re.compile(r"^(?:ISO|UTF|RFC|SHA|CVE|PEP|GPT|ICD|NCT|IEC|EN|DIN|FY|ANSI|IEEE|SKU)-?\d{1,8}$")
# A colour in a text: its # stands after a quote, a bracket or a colon, "#A60628" or color: #A60628.
COLOUR = re.compile(r"[\"'(\[=:,]\s*#[0-9A-Fa-f]{6}(?![0-9A-Za-z])")
WEB_ADDRESS = re.compile(r"\bhttps?://[^\s\"'<>)\]\\]+")
# The name of a month, whole: "6 marital" is no date.
MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b"
DETAILS = {
    # An age is a whole number: "age 46.17" is a mean, and "age 0.28" a statistic.
    "age": re.compile(
        r"\bage[ds]?(?:\\?[\"'])?\s*[:=]?\s*\d{1,3}(?:\.0+)?\b(?![.,]?\d)|\b\d{1,3}\s*(?:years?\s*old|-year-old|y/?o)\b|\b(?:she|he|they) (?:is|was|are|were) \d{1,3}\b|\b\d{1,3}\s+años\b",
        re.I,
    ),
    "date": re.compile(
        rf"\b\d{{1,2}}\s+{MONTH}\.?(?:\s+\d{{4}})?\b"
        rf"|\b{MONTH}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b"
        r"|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b",
        re.I,
    ),
    "pregnancy or children": re.compile(r"\bpregnan\w*|\bchildren\b|\bgave birth\b|\bembarazada\b", re.I),
    "care": re.compile(r"\badmitted\b|\badmission\b|\bhospital\w*|\bdiagnos\w*|\bmisuse\b|\baddiction\b|\breferred\b|\bdischarged\b|\bsurgery\b", re.I),
    "whether people are at home": re.compile(r"\bat home\b|\baway (?:at work|on holiday|from home)\b|\bon holiday\b|\blives? (?:alone|there|here)\b", re.I),
    "contact details": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|\+?\d{2,4}[ -]\d{3,4}[ -]\d{3,4}\b"),
    "health": re.compile(
        r"\bstage\s+(?:I{1,3}|IV|[1-4]|four|three)\b|\bopioid\w*|\bparity\b|\bdiabet\w*|\bcancer\b|\btumou?r\b|\bHIV\b"
        r"|\bdepress(?:ion|ed)\b|\bchemo\w*|\binsulin\b|\boverdose\b|\bflare\b|\bbad night\b",
        re.I,
    ),
    "place": re.compile(r"\b(?:rural|village|hamlet)\b|\b[A-Z]{1,2}\d[A-Z\d]?\s\d[A-Z]{2}\b|\bzip(?:code)?\s*[:=]?\s*\d{5}\b", re.I),
    "household make-up": re.compile(r"\b\d+\s+occupants?\b|\bhousehold of \d+\b|\bone person who lives\b", re.I),
}
# The name of a common personal column, then a value: "diagnosis: asthma",
# "sex"="F", a dict's 'sex': 0, or \"sex\": 0 in JSON inside JSON. A value
# after a colon or an equals sign counts; after a space only a number does,
# so that a table's header ("age stage") is no detail.
SEPARATOR = r"((?:\\?[\"'])?[ \t]*[:=][ \t]*(?:\\?[\"'])?|[ \t]+)"
NAMED_DETAIL = re.compile(
    rf"\b(notes?|comments?|diagnosis|treatment|medication|drug|sex|gender|ethnicity|religion|occupation|postcode|address|dob|date_of_birth|income)\b{SEPARATOR}(?![\",\]}}])([\w.-]+)",
    re.I,
)
NUMBER = re.compile(r"^-?\d+(?:\.\d+)?$")
# The keys of a prompt's JSON whose values name things: a code there is a column or a term, not a person.
NAMING_KEY = re.compile(r'"(?:label|name|column|columns|field|term|terms|frame|parent|of|x|y|by|groups|outcome|unit)"\s*:\s*\[?\s*(?:"[^"]*"\s*,\s*)*"$')


def _any_word(words: Iterable[str]) -> str:
    """A pattern of whole words, also as a part of a name: patient_id, nPatients, PATIENT_ID, but not of a path, /home/ana."""
    plain, capital, upper = "|".join(words), "|".join(word.capitalize() for word in words), "|".join(word.upper() for word in words)
    return rf"(?:(?<![A-Za-z/])(?:{plain}|{capital})s?(?![a-z])|(?<=[a-z])(?:{capital})s?(?![a-z])|(?<![A-Za-z/])(?:{upper})S?(?![A-Z]))"


# The people that the rows of a notebook's tables may stand for. "home page" and "subject to" name nobody, so
# these two count in the plural, or in an identifier's name: home_id, subject ID.
PEOPLE_WORDS = (
    "patient", "participant", "respondent", "volunteer", "student", "pupil", "person", "people", "household", "resident",
    "customer", "employee", "applicant", "tenant", "inmate", "prisoner", "defendant", "victim", "passenger", "infant",
    "baby", "babies", "child", "children", "mother", "father", "woman", "women", "girl", "boy",
)
# What a table tells of each person, or splits people by.
TRAITS = ("age", "sex", "gender", "race", "ethnicity", "religion", "education", "diagnosis", "disability", "pregnancy", "birth", "death")
PEOPLE = re.compile(_any_word(PEOPLE_WORDS + TRAITS + ("homes", "subjects", "mrn")))
PEOPLE_ID = re.compile(
    _any_word(PEOPLE_WORDS + ("home", "subject", "user", "member", "client", "donor", "worker"))
    + r"(?i:[ _-]?ids?|_(?:no|nr|num|number|code)|[ _]number)(?![a-z])"
)
# Words that tell of one person: "ST0033 was born in 2010: is she the youngest?".
ONE_PERSON = re.compile(r"\b(?:she|he|her|him|his|born)\b", re.I)
# What stands before a name that is a value in code: == "J. Wright", "owner": "Margaret E. Ellis".
QUOTED = re.compile(r"(?:[=!]=|[:,\[{])\s*\\?[\"'](?:[A-Z][\w'.-]*\s)*$")
# Column names that describe a person or a household: a column of the
# notebook whose name holds one of these words is personal.
PERSONAL_WORDS = (
    "age", "sex", "gender", "birth", "dob", "postcode", "zip", "address", "city", "town", "ethnic", "race", "religion",
    "income", "salary", "occupation", "job", "diagnos", "disease", "condition", "stage", "treatment", "drug", "medic",
    "analgesic", "opioid", "therapy", "pregnan", "parity", "children", "bmi", "weight", "height", "note", "comment",
    "name", "email", "phone", "occupant", "household", "visit_date", "admission", "discharge",
)
# The same words in a word that may be a column's name: whole when they are short, so that "average" holds no age.
PERSONAL_NAME = re.compile(
    rf"{_any_word([word for word in PERSONAL_WORDS if len(word) <= 5])}|(?i:name)(?![a-z])|(?i:{'|'.join(word for word in PERSONAL_WORDS if len(word) > 5)}|birth|zip)"
)
SMALL = 10
# A row of a table: a label of one or two words, then whole numbers. A line of JSON ("missing": 2) is not one.
TABLE_ROW = re.compile(r'^\s*([^\s:"{}\[\],]+(?:\s[^\s:"{}\[\],]+)?)((?:\s+\d+)+)\s*$')
# An escape of JSON that ends a word in a prompt's text: \\n, \\t, \\r.
ESCAPE = re.compile(r"\\[ntr]")
BASE64 = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{16,}={0,2}(?![A-Za-z0-9+/=])")
# A number as a table prints it: 42, -0.23, 1.2e-05, 1,566 or 12.5%.
PRINTED_NUMBER = re.compile(r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?(?:[eE][-+]?\d+)?%?|[-+]?\.\d+(?:[eE][-+]?\d+)?%?")
# What a table prints in a cell with no value, and at the end of a line that it wraps.
NO_VALUE = frozenset({"nan", "none", "<na>", "na", "nat", "null", "-", "--", "…", "...", "\\", "\\\\"})
# The labels of rows that hold a statistic of each column, as describe() prints them.
STATISTIC_LABELS = frozenset({"count", "mean", "std", "sd", "se", "sem", "var", "min", "max", "median", "sum", "total", "n", "unique", "top", "freq", "mode", "iqr", "25%", "50%", "75%"})
# The labels of a summary's rows that hold a value of a column, or a number of values: no count of people.
VALUE_LABELS = frozenset({"min", "max", "median", "mean", "sd", "std", "mode", "iqr", "range", "25%", "50%", "75%", "unique", "distinct", "lowest", "highest", "top"})
# The marks between the cells of a table that a program draws: | of HTML and markdown, ┆ and │ of polars.
CELL_MARK = re.compile(r"[|│┆]")
# A line that only draws a table: |---|---|, ╞═══╪═══╡.
RULE_LINE = re.compile(r"^[\s|│┆─━═╞╡╪┌┐└┘┬┴├┤┼+:=-]*$")
NAME_WORD = re.compile(r"[A-Za-z_][\w.-]*")


def _personal(name: str) -> bool:
    """Whether a column's name describes a person: age, sex, a diagnosis, or a condition such as diabetes."""
    lowered = name.lower()
    return any(word in lowered for word in PERSONAL_WORDS) or bool(DETAILS["health"].search(lowered.replace("_", " ")))


def _number(token: str) -> float | None:
    """A number as a table prints it, or None for any other text."""
    cell = token.strip()
    if not PRINTED_NUMBER.fullmatch(cell):
        return None
    try:
        return float(cell.rstrip("%").replace(",", ""))
    except ValueError:
        return None


def _half_unit(token: str) -> float:
    """Half the last digit that a printed number shows: 42 stands for 41.5 to 42.5, and 0.28 for 0.275 to 0.285."""
    try:
        exponent = Decimal(token.strip().rstrip("%").replace(",", "")).as_tuple().exponent
    except InvalidOperation:
        return 0.5
    return 0.5 * 10.0 ** exponent if isinstance(exponent, int) else 0.5


def _real(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


@dataclass(frozen=True)
class Domain:
    """What a column of the notebook can hold, as the kernel lists it: numbers from low to high, whole for a column of integers, or its levels."""

    low: float | None = None
    high: float | None = None
    whole: bool = False
    levels: frozenset[str] = frozenset()
    # Whether the levels are all of them: the kernel lists at most 6.
    every_level: bool = False

    @classmethod
    def of(cls, column: dict[str, Any]) -> Domain | None:
        """From a column of the view: ``{"tag", "min", "max", "levels"}``; None when it tells neither a range nor levels."""
        levels = [str(level).strip().lower() for level in column.get("levels") or [] if isinstance(level, (str, int, float))][:60]
        if column.get("tag") == "bool":
            # True and False, or 1 and 0.
            return cls(low=0.0, high=1.0, whole=True, levels=frozenset(levels or ("false", "true")), every_level=True)
        numeric = column.get("tag") in ("int", "num") and _real(column.get("min")) and _real(column.get("max"))
        if not numeric and not levels:
            return None
        return cls(
            low=float(column["min"]) if numeric else None,
            high=float(column["max"]) if numeric else None,
            whole=bool(numeric and column.get("tag") == "int"),
            levels=frozenset(levels),
            every_level=0 < len(levels) < 6,
        )

    def holds(self, value: str) -> bool | None:
        """Whether the column can hold a value as a table prints it, such as 42, 0.28 or IV; None when its listing does not tell."""
        number = _number(value)
        if number is None:
            word = value.strip().lower()
            if word in self.levels:
                return True
            # A column of numbers holds no True or False: a check of each column, {'sex': True}, is nobody's sex.
            if self.low is not None and word in ("true", "false"):
                return False
            # A word that a column of numbers does not list, such as "F" for sex coded 0 and 1, may come from another frame.
            if self.every_level and all(_number(level) is None for level in self.levels):
                return False
            return None
        if value.strip().endswith("%"):
            # A share is a statistic of a column, not one of its values.
            return False
        half = _half_unit(value)
        if self.low is not None and self.high is not None:
            # The kernel rounds a range to 6 significant figures.
            margin = 1e-5 * max(abs(self.low), abs(self.high), 1.0)
            low, high = number - half, number + half
            if high < self.low - margin or low > self.high + margin:
                return False
            # 0.45 is no value of a column of 0 and 1: no whole number rounds to it.
            return not (self.whole and math.floor(high) < math.ceil(low))
        numbers = [_number(level) for level in self.levels]
        if not numbers or any(level is None for level in numbers):
            # A number for a column of words, such as "stage 4" for IV: the listing does not tell.
            return None
        if any(abs(level - number) <= half for level in numbers if level is not None):
            return True
        return False if self.every_level else None

    @property
    def coded(self) -> bool:
        """Whether the column holds a few codes, as sex, race or education do: all its levels, or whole numbers over at most 12 values."""
        if self.low is not None and self.high is not None:
            return self.whole and self.high - self.low <= 11
        return self.every_level


@dataclass
class Dataset:
    """What the notebook tells the guard of its data: whether it is synthetic, its unit, and its personal columns with their levels."""

    kind: str = "real"
    # The column of the unit of the analysis, such as patient_id: its name in a text marks an identifier.
    unit: str | None = None
    # Identifiers known exactly, and the formats learned from them: P001 gives "P" and 3 digits.
    ids: frozenset[str] = frozenset()
    # A personal column's name and its levels, when the kernel lists them.
    personal: dict[str, list[str]] = field(default_factory=dict)
    # Every column name of the notebook's frames: a name is never an identifier, even one like INF0001.
    names: frozenset[str] = frozenset()
    # What each column can hold, by its name in lower case: one domain for each frame that has a column of that name.
    domains: dict[str, tuple[Domain, ...]] = field(default_factory=dict)
    # The columns that the listing tags as identifiers, such as patient_id.
    identifiers: frozenset[str] = frozenset()

    @classmethod
    def from_json(cls, data: Any) -> Dataset:
        """From the view: ``{"synthetic": bool, "unit": str, "columns": [{"name", "levels", "tag", "min", "max"}]}``. Anything else gives a real dataset with no columns."""
        if not isinstance(data, dict):
            return cls()
        unit = data.get("unit") if isinstance(data.get("unit"), str) and data.get("unit") else None
        personal: dict[str, list[str]] = {}
        names: set[str] = set()
        identifiers: set[str] = set()
        domains: dict[str, tuple[Domain, ...]] = {}
        columns = data.get("columns") if isinstance(data.get("columns"), list) else []
        for column in columns[:400]:
            if not isinstance(column, dict) or not isinstance(column.get("name"), str):
                continue
            name = column["name"][:80]
            names.add(name)
            if column.get("tag") == "id":
                identifiers.add(name)
            domain = Domain.of(column)
            if domain is not None:
                domains[name.lower()] = domains.get(name.lower(), ()) + (domain,)
            if name == unit or not (_personal(name) or column.get("personal") is True):
                continue
            levels = column.get("levels") if isinstance(column.get("levels"), list) else []
            personal[name] = [str(level)[:60] for level in levels[:12]]
        ids = data.get("ids") if isinstance(data.get("ids"), list) else []
        return cls(
            kind="synthetic" if data.get("synthetic") is True else "real",
            unit=unit,
            ids=frozenset(str(value)[:40] for value in ids[:2000]),
            personal=personal,
            names=frozenset(names),
            domains=domains,
            identifiers=frozenset(identifiers),
        )

    def __post_init__(self) -> None:
        # Each column's name in lower case, to the name as the notebook spells it.
        self._spelled = {name.lower(): name for name in self.names}
        # The verdicts so far: a table repeats its values.
        self._verdicts: dict[tuple[str, str], bool | None] = {}

    def column(self, word: str) -> str | None:
        """The column that a word names, in any case, or None.

        A printed number is a value: the columns 1 and 2 of a crosstab do not make "1 7" a row named by a column.
        """
        return None if _number(word) is not None else self._spelled.get(word.lower())

    def holds(self, column: str, value: str) -> bool | None:
        """Whether a column can hold a value as a text prints it; None when the notebook does not tell.

        A column of the same name in two frames holds what either holds.
        """
        key = (column.lower(), value)
        if key in self._verdicts:
            return self._verdicts[key]
        verdicts = [domain.holds(value) for domain in self.domains.get(key[0], ())]
        verdict = True if any(told is True for told in verdicts) else False if verdicts and all(told is False for told in verdicts) else None
        if len(self._verdicts) < 20_000:
            self._verdicts[key] = verdict
        return verdict

    def coded(self, column: str) -> bool:
        """Whether a column holds a few codes in every frame that has it, as sex does; False when the notebook does not tell."""
        domains = self.domains.get(column.lower(), ())
        return bool(domains) and all(domain.coded for domain in domains)


def _value(text: str, match: re.Match[str], group: int) -> str:
    """The value that a match ends with, with the % after it: "12.5%" is a share, not 12.5."""
    value = match.group(group)
    return value + "%" if text[match.end(group) : match.end(group) + 1] == "%" else value


# An age after the word: "age 42", "aged": 41.
AGE_VALUE = re.compile(r"age[ds]?(?:\\?[\"'])?\s*[:=]?\s*([\d.]+)", re.I)
# The words after a number of years: "15 years old".
YEARS = re.compile(r"\s*(?:years?\s*old|-year-old|y/?o\b|años)", re.I)


def _details(text: str, dataset: Dataset, summaries: Spans | None = None, described: Spans | None = None) -> list[tuple[str, str, int, int]]:
    """Each personal detail in the text: its kind, the text matched, and where it is.

    A value counts only where its column can hold it, and nothing counts in
    the rows of a table that describes the columns (``summaries``), or in a
    list or a dict that names a column (``described``).
    """
    found = []
    for kind, pattern in DETAILS.items():
        for match in pattern.finditer(text):
            # A column's name that stands as a name, such as the label of a row, "diabetes", is no condition of a person.
            if dataset.column(match.group(0)) is not None and _stands_as_name(text, match.start(), match.end(), dataset):
                continue
            age = AGE_VALUE.fullmatch(match.group(0)) if kind == "age" else None
            # "age: 15 years old" is an age, also where the column age holds codes 1 to 7.
            if age and dataset.holds("age", age.group(1)) is False and not YEARS.match(text, match.end()):
                continue
            found.append((kind, match.group(0), match.start(), match.end()))
    for match in NAMED_DETAIL.finditer(text):
        explicit = any(mark in match.group(2) for mark in ":=")
        if not explicit and not NUMBER.match(match.group(3)):
            continue
        if dataset.holds(match.group(1), _value(text, match, 3)) is False:
            continue
        word = match.group(1).lower()
        found.append((word if word == "diagnosis" else word.rstrip("s"), match.group(0), match.start(), match.end()))
    for name, levels in dataset.personal.items():
        label = name.replace("_", " ")
        known = {level.lower() for level in levels}
        # The name of the column next to a value: "stage IV", "age": 41, analgesic_use opioid.
        named = re.compile(rf"\b{re.escape(name)}\b{SEPARATOR}(?![\",\]}}])([\w.-]+)", re.I)
        for match in named.finditer(text):
            explicit = any(mark in match.group(1) for mark in ":=")
            value = match.group(2)
            if not (NUMBER.match(value) or value.lower() in known or (explicit and not levels)):
                continue
            # "age 0.28" and "age 1566" are no ages where the ages run from 25 to 74.
            if dataset.holds(name, _value(text, match, 2)) is False:
                continue
            found.append((label, match.group(0), match.start(), match.end()))
        for level in levels:
            if len(level) < 3 or level.lower() in {"none", "nan", "true", "false", "yes", "no", "other", "unknown"}:
                continue
            for match in re.finditer(rf"\b{re.escape(level)}", text, re.I):
                found.append((label, match.group(0), match.start(), match.end()))
    for spans in (summaries, described):
        if spans:
            found = [item for item in found if not spans.holds(item[2])]
    # One part of the text is one detail: a match of a notebook's column wins over a generic one at the same place.
    # Sorted by where they start, a match overlaps a kept one when it starts before the furthest end kept so far.
    generic = set(DETAILS)
    kept: list[tuple[str, str, int, int]] = []
    reach = -1
    for item in sorted(found, key=lambda item: (item[2], item[0] in generic, -(item[3] - item[2]))):
        if item[2] >= reach:
            kept.append(item)
        reach = max(reach, item[3])
    return kept


class Spans:
    """Parts of a text, as (start, end) pairs: whether a place is inside one of them."""

    def __init__(self, spans: Iterable[tuple[int, int]] = ()) -> None:
        merged: list[list[int]] = []
        for start, end in sorted(spans):
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        self.starts = [start for start, _ in merged]
        self.ends = [end for _, end in merged]

    def __bool__(self) -> bool:
        return bool(self.starts)

    def holds(self, place: int) -> bool:
        index = bisect_right(self.starts, place) - 1
        return index >= 0 and place < self.ends[index]


def _around(spans: Iterable[tuple[int, int]], radius: int = NEAR) -> Spans:
    """The places within ``radius`` characters of the spans: where a detail stands next to an identifier."""
    return Spans((start - radius, end + radius + 1) for start, end in spans)


def _cells(line: str) -> list[str]:
    """The cells of a line of a table: split at the marks that a program draws between cells, or else at white space."""
    if CELL_MARK.search(line):
        return [cell.strip() for cell in CELL_MARK.split(line) if cell.strip()]
    return line.split()


def _numbers(cells: list[str]) -> list[str | None] | None:
    """The cells of a row as printed numbers, None for a cell with no value; None when a cell holds a word."""
    values: list[str | None] = []
    for cell in cells:
        if cell.lower() in NO_VALUE:
            values.append(None)
        elif _number(cell) is not None:
            values.append(cell)
        else:
            return None
    return values if any(value is not None for value in values) else None


def _stands_as_name(text: str, start: int, end: int, dataset: Dataset) -> bool:
    """Whether a column's name stands as a name: quoted, as the label of a table's row, or in a line of the notebook's column names."""
    if text[start - 1 : start] in ("'", '"') and text[end : end + 1] in ("'", '"', "\\"):
        return True
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    # The word's part of the line: inside a JSON string, from the quote before it to the quote after it.
    before = re.split(r'(?<!\\)"', text[line_start:start])[-1]
    after = re.split(r'(?<!\\)"', text[end : len(text) if line_end < 0 else line_end])[0]
    left, right = _cells(before), _cells(after)
    # The label of a row: at most pandas' index before it, and numbers after it.
    if len(left) <= 1 and all(cell.isdigit() for cell in left) and _numbers(right) is not None:
        return True
    names = [cell for cell in left + right if cell.lower() not in NO_VALUE]
    return bool(names) and all(dataset.column(name) is not None for name in names)


def _unquoted(text: str) -> str:
    """A string as Python's repr prints it, without its quotes: a cell that ends on a string shows '   Measure  Level\\n   sex  0.0'."""
    stripped = text.strip()
    if len(stripped) > 1 and stripped[0] == stripped[-1] and stripped[0] in "'\"" and ESCAPE.search(stripped):
        return stripped[1:-1]
    return text


def _strings_inside(text: str) -> list[tuple[str, str]] | None:
    """Each string of a JSON prompt, with the key that holds it; None for a text that is no JSON.

    Every string: a question brings the code and the outputs of a hundred cells, and any of them may show people.
    """
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    return _json_strings(data)


def _json_strings(data: Any) -> list[tuple[str, str]]:
    """Each string of a value of JSON, in order, with the key that holds it or its list."""
    found: list[tuple[str, str]] = []

    def walk(value: Any, key: str = "") -> None:
        if isinstance(value, dict):
            for name, item in value.items():
                walk(item, name)
        elif isinstance(value, list):
            for item in value:
                walk(item, key)
        elif isinstance(value, str):
            found.append((key, value))

    walk(data)
    return found


def _documents(text: str) -> list[str]:
    """The texts whose lines may be a table's lines: the text, or each string of a JSON prompt.

    JSON's escapes break lines, and so do those of a string that Python
    printed as its repr, inside the JSON or not.
    """
    strings = _strings_inside(text)
    if strings is None:
        return [ESCAPE.sub("\n", _unquoted(text))]
    return [ESCAPE.sub("\n", _unquoted(value)) for _, value in strings if "\n" in value or ESCAPE.search(value)]


def _core(line: str) -> str:
    """A line of a table without the space around it, and without the backslash that ends a line that pandas wraps."""
    return re.sub(r"(?:\s+(?:\\{1,2}|…|\.\.\.))+\s*$", "", line).strip()


def _places(scan: str, texts: Iterable[str]) -> list[tuple[int, int]]:
    """Where each text is in the scanned prompt, as it is or as JSON writes it inside a string."""
    found = []
    for text in list(texts)[:400]:
        for form in {text, json.dumps(text)[1:-1]} if text else ():
            start = scan.find(form)
            while start >= 0:
                found.append((start, start + len(form)))
                start = scan.find(form, start + len(form))
    return found


def _named_row(line: str, dataset: Dataset) -> tuple[str, list[str | None]] | None:
    """A row of a table that a column of the notebook names, with its numbers: "age 0.28 -0.23 1566", "6 marital 6 1566"."""
    cells = _cells(line)
    if len(cells) >= 2 and cells[0].isdigit() and _number(cells[1]) is None:
        # The index that pandas prints before the label.
        cells = cells[1:]
    column = dataset.column(cells[0]) if len(cells) >= 2 else None
    values = _numbers(cells[1:]) if column is not None else None
    return (column, values) if column is not None and values is not None else None


def _describes_columns(rows: list[tuple[str, list[str | None]]], dataset: Dataset) -> bool:
    """Whether a table whose rows are named by columns describes the columns rather than people.

    One person's record holds a value in every row, "age 42" and "sex 0"; so
    does each person's column of a frame turned on its side. A table that
    describes the columns has no such column of values: a screen of
    confounders holds statistics, "age 0.28 -0.23 1566", and missing values
    by column hold "age 0" where the ages run from 25 to 74. Or its column of
    values is a column of levels, beside columns of statistics: the shares of
    each level, "sex 0.0 46.8 55.4" and "sex 1.0 53.2 44.6". A record names
    each column once, and holds values of columns that are no codes, such as
    an age.
    """
    width = max(len(values) for _, values in rows)
    told_any = values = statistics = False
    for place in range(width):
        told = []
        for column, numbers in rows:
            value = numbers[place] if place < len(numbers) else None
            verdict = dataset.holds(column, value) if value is not None else None
            if verdict is not None:
                told.append(verdict)
        if told:
            told_any = True
            if all(told):
                values = True
            else:
                statistics = True
    if not values:
        return told_any
    labels = [column for column, _ in rows]
    return statistics and (len(set(labels)) < len(labels) or all(dataset.coded(label) for label in labels))


def _summary_spans(scan: str, documents: list[str], dataset: Dataset) -> tuple[Spans, set[str]]:
    """The rows of the tables that describe the notebook's columns: where they are in the scanned prompt, and their text.

    A table is a paragraph: its rows run to the next empty line.
    """
    rows: set[str] = set()
    for document in documents:
        lines = document.split("\n")
        block: list[tuple[str, tuple[str, list[str | None]]]] = []
        for line in [*lines, ""]:
            row = _named_row(line, dataset) if line.strip() else None
            if row is not None:
                block.append((line, row))
            elif not line.strip():
                if block and _describes_columns([named for _, named in block], dataset):
                    rows.update(_core(text) for text, _ in block)
                block = []
        rows.update(_core(line) for line in _codebook_lines(lines, dataset))
    return Spans(_places(scan, rows)), rows


# A code of an answer and its label in a codebook: "1: Female", "0 = No".
CODE_LABEL = re.compile(r"(?<![\w.])\d+\s*[:=]\s*[A-Za-z]")
# A column's name at the start of a line, then what describes it.
NAMED_LINE = re.compile(r"\s*([A-Za-z_][\w.-]*)\s*[:=(|-]")


def _codebook_lines(lines: list[str], dataset: Dataset) -> list[str]:
    """The lines of a codebook: a column's name, then its codes with their labels, or the question that it asks.

    "sex: Item 2. What is your sex? | 1: Female, 2: Male" describes the
    column sex, and "11 years old" among the labels of age_first_intercourse
    is nobody's age. A line that only asks a question counts when another
    line of the text names another column the same way: a person's notes can
    hold a question.
    """
    coded, asked = [], []
    for line in lines:
        start = NAMED_LINE.match(line)
        column = dataset.column(start.group(1)) if start else None
        if column is None:
            continue
        rest = line[start.end() :]
        if len(CODE_LABEL.findall(rest)) >= 2:
            coded.append((column, line))
        elif rest.split("|", 1)[0].rstrip().endswith("?"):
            asked.append((column, line))
    if len({column for column, _ in coded + asked}) < 2:
        asked = []
    return [line for _, line in coded + asked]


def _header(line: str, dataset: Dataset) -> list[tuple[str, int]] | None:
    """The notebook's columns that a table's header names, each with its place: the number of its cell, or where its name ends."""
    if CELL_MARK.search(line):
        named = [(cell.strip(), place) for place, cell in enumerate(CELL_MARK.split(line)) if cell.strip()]
    else:
        named = [(match.group(0), match.end()) for match in re.finditer(r"\S+", line)]
    words = [(name, place) for name, place in named if name.lower() not in NO_VALUE]
    if len(words) < 2 or not all(NAME_WORD.fullmatch(name) for name, _ in words):
        return None
    known = [(column, place) for column, place in ((dataset.column(name), place) for name, place in words) if column is not None]
    return known if len(known) >= 2 else None


def _aligned(line: str, header: list[tuple[str, int]], marked: bool) -> tuple[str, dict[str, str]] | None:
    """A row under a header: what comes before its first cell (pandas' index), and the cell of each column.

    pandas, R and polars print a column's values right-aligned under its
    name, so a cell ends where the name ends; a table with marks between its
    cells has them at the header's places.
    """
    if marked:
        cells = [cell.strip() for cell in CELL_MARK.split(line)]
        values = {column: cells[place] for column, place in header if place < len(cells) and cells[place]}
        first = min((place for _, place in header), default=0)
        key = " ".join(cell for cell in cells[:first] if cell)
    else:
        tokens = [(match.group(0), match.end()) for match in re.finditer(r"\S+", line)]
        ends = {place: column for column, place in header}
        values = {ends[end]: token for token, end in tokens if end in ends}
        first = min((end - len(token) for token, end in tokens if end in ends), default=0)
        key = " ".join(token for token, end in tokens if end not in ends and end <= first)
    return (key, values) if values else None


def _grouped(line: str, dataset: Dataset) -> bool:
    """Whether a line under a header names the index of a table of groups, as pandas prints "qsmk" under the header of a groupby.

    The index of a table of people is an identifier, such as seqn, whose
    whole numbers run over a wide range: its rows are not groups.
    """
    for name in line.split():
        if name == dataset.unit or any(
            domain.whole and domain.low is not None and domain.high is not None and domain.high - domain.low > 50 for domain in dataset.domains.get(name.lower(), ())
        ):
            continue
        return True
    return False


def _records(documents: list[str], dataset: Dataset) -> list[tuple[list[str], list[str]]]:
    """The rows of tables of people that hold three personal details or more: each row's lines, one for each part of a table that pandas wraps, and its personal columns.

    A table of people: a header that names the notebook's columns, and rows
    whose cells all hold values that their columns can hold. A table of
    groups (an index under the header), of statistics (rows named mean, 50%)
    or with any cell that its column cannot hold describes no one.
    """
    found: list[tuple[list[str], list[str]]] = []
    for document in documents:
        lines = document.split("\n")
        # Each table: its first and last line, whether its rows are groups, and its rows (key, cells, lines).
        tables: list[tuple[int, int, bool, list[tuple[str, dict[str, str], list[str]]]]] = []
        index = 0
        while index < len(lines):
            header = _header(lines[index], dataset)
            if header is None:
                index += 1
                continue
            marked = bool(CELL_MARK.search(lines[index]))
            first = index
            index += 1
            rows: list[tuple[str, dict[str, str], list[str]]] = []
            grouped = False
            while index < len(lines) and lines[index].strip():
                line = lines[index]
                index += 1
                if RULE_LINE.match(line):
                    continue
                aligned = _aligned(line, header, marked)
                if aligned is None or not any(_number(cell) is not None or dataset.holds(column, cell) for column, cell in aligned[1].items()):
                    # A line before the rows: the index's name under pandas' header, or the types under polars'.
                    if not rows and aligned is None and all(NAME_WORD.fullmatch(word) for word in line.split()):
                        grouped = grouped or _grouped(line, dataset)
                    if rows:
                        break
                    continue
                rows.append((aligned[0], aligned[1], [_core(line)]))
            last = index
            previous = tables[-1] if tables else None
            # pandas wraps a wide table into parts, one under the other, each with the same rows.
            if previous and previous[1] + 1 == first and [key for key, _, _ in previous[3]] == [key for key, _, _ in rows] and rows:
                merged = [(key, {**cells, **more}, texts + extra) for (key, cells, texts), (_, more, extra) in zip(previous[3], rows)]
                tables[-1] = (previous[0], last, previous[2] or grouped, merged)
            else:
                tables.append((first, last, grouped, rows))
        for _, _, grouped, rows in tables:
            # The first rows tell a table of people; each of its rows is flagged, so that masking leaves none.
            if grouped or not rows or not all(_holds_a_person(key, cells, dataset) for key, cells, _ in rows[:60]):
                continue
            for _, cells, texts in rows[:400]:
                kinds = sorted(
                    {column.replace("_", " ") for column, cell in cells.items() if column in dataset.personal and cell.lower() not in NO_VALUE and dataset.holds(column, cell)}
                )
                if len(kinds) >= 3:
                    found.append(([text for text in texts if text], kinds))
    return found


def _holds_a_person(key: str, cells: dict[str, str], dataset: Dataset) -> bool:
    """Whether a row of a table can be one person's: each cell holds a value of its column, and its label names no statistic."""
    if key.strip().lower() in STATISTIC_LABELS:
        return False
    told = [dataset.holds(column, cell) for column, cell in cells.items() if cell.lower() not in NO_VALUE]
    told = [verdict for verdict in told if verdict is not None]
    return bool(told) and all(told)


def _naming(text: str, start: int) -> bool:
    """Whether the text at ``start`` is a value of a JSON key that names things, such as a column's label."""
    return bool(NAMING_KEY.search(text[max(0, start - 400) : start]))


# A list or a dict with no other list or dict inside: a variable's levels in a prompt, or a row that a cell printed.
LIST = re.compile(r"\[[^\[\]]{1,20000}\]")
DICT = re.compile(r"\{[^{}]{1,20000}\}")


def _literal(text: str) -> Any:
    """A list or a dict as JSON or Python writes it, also inside a JSON string, or None."""
    sources = (text, text.replace('\\"', '"'))
    for source in sources:
        try:
            return json.loads(source, strict=False)
        except ValueError:
            pass
    for source in sources:
        try:
            with warnings.catch_warnings():
                # Python would warn in the server's log of a "\\%" in the code of a cell.
                warnings.simplefilter("ignore", SyntaxWarning)
                return ast.literal_eval(source)
        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
            pass
    return None


def _describing(text: str, dataset: Dataset) -> Spans:
    """The lists and the dicts of the text that name a column of the notebook among their values, as a row of a codebook does.

    ["1: Never, ...", "Item 104. How often ...?", "Q104", "parents_know_where_you_are"]
    describes the column parents_know_where_you_are: Q104 is the name of its
    question, not a person's identifier. A record names its columns in its
    keys, and holds values. The prompts' own dicts hold names under their own
    keys (_describes), and list the columns of a table with their kinds:
    "columns": {"age": "num", "sex": "cat"} holds no value of a person.
    """
    if not dataset.names:
        return Spans()
    spans = []
    for pattern in (LIST, DICT):
        for match in pattern.finditer(text):
            value = _literal(match.group(0))
            if isinstance(value, dict):
                listing = text.endswith('"columns": ', 0, match.start()) and all(isinstance(item, str) and item in COLUMN_KINDS for item in value.values())
                named = listing or any(_describes(key, item, dataset) for key, item in value.items())
            else:
                named = isinstance(value, list) and any(isinstance(item, str) and dataset.column(item.strip()) is not None for item in value)
            if named:
                spans.append(match.span())
    return Spans(spans)


# The keys of the prompts' own dicts under which a value is a word of Whybook's, such as the kind "code" of a cell or the type "quality" of a question.
OWN_WORDS = frozenset({"kind", "tag", "type", "status", "language"})
# The kinds of a column (ColumnTag in src/tokens.ts).
COLUMN_KINDS = frozenset({"num", "int", "cat", "ord", "bool", "date", "id", "text", "other"})


def _describes(key: Any, item: Any, dataset: Dataset) -> bool:
    """Whether a value of a dict names a column that the dict describes.

    A dict that names a column lists the column's own values beside the name, as {"label": "patient_id",
    "levels": ["P042"]} and {"variable": "age", "value": 67} do: values of people where the column is
    personal, the unit or an identifier. A codebook's {"label": "cdc_variable", "levels": ["Q104"]} lists
    the codes of its questions.
    """
    column = dataset.column(item.strip()) if isinstance(item, str) else None
    if column is None or key in OWN_WORDS:
        return False
    return not (column in dataset.personal or _personal(column) or column == dataset.unit or _identifier(column, dataset))


def _identifier(column: str, dataset: Dataset) -> bool:
    """Whether a column holds identifiers: the kernel tags a column named id or ending in _id so, and the listing can tag others."""
    lowered = column.lower()
    return lowered == "id" or lowered.endswith("_id") or column in dataset.identifiers


def _ids(text: str, dataset: Dataset, described: Spans | None = None) -> list[tuple[str, str, int, int]]:
    found = []
    described = _describing(text, dataset) if described is None else described
    things = _names_a_thing(text)
    for match in ID.finditer(text):
        code, start = match.group(0), match.start()
        if code not in dataset.ids and (NOT_ID.match(code) or code in dataset.names or _naming(text, start) or described.holds(start) or things.holds(start)):
            continue
        found.append(("identifier", code, match.start(), match.end()))
    for value in dataset.ids:
        if ID.fullmatch(value):
            continue
        for match in re.finditer(rf"(?<![\w-]){re.escape(value)}(?![\w-])", text):
            found.append(("identifier", match.group(0), match.start(), match.end()))
    for match in NAME.finditer(text):
        found.append(("name", match.group(0), match.start(), match.end()))
    return found


def _names_a_thing(text: str) -> Spans:
    """Where a code names a colour or a page of the web: "#A60628", https://www.ncbi.nlm.nih.gov/pmc/articles/PMC2361510/, but not /patients/P042."""
    addresses = [match.span() for match in WEB_ADDRESS.finditer(text) if not PEOPLE.search(match.group(0).replace("/", " "))]
    return Spans([match.span() for match in COLOUR.finditer(text)] + addresses)


# The keys of a cell that hold what its outputs show: with a question (notebook_cells.py), and in the check-up's review (questions/review.py).
OUTPUT_KEYS = frozenset({"output", "prints"})


class Notebook:
    """The cells of the notebook that a prompt holds, and which of them speak of people.

    A prompt with a question brings every cell around it, and most codes, names and numbers of a notebook are of
    genes, parts, files and authors. So in the cells, a code, a name or a small count is flagged where the notebook
    tells that it is a person's. In the rest of the prompt, such as the question, it is flagged as it stands.
    """

    def __init__(self, text: str, data: dict[str, Any], dataset: Dataset) -> None:
        asked, frames = data.get("cell"), data.get("frames")
        # Each cell with its strings by their keys: its title, its code, what it prints, its lines about rows.
        self.cells = [(cell, _json_strings(cell)) for cell in data["cells"]]
        # The titles of the cells left out, the asked cell, the findings of the check-up's rules and the names of the tables are the notebook's too.
        others = _json_strings(data.get("cells_left_out"))
        if isinstance(asked, dict) and isinstance(asked.get("source"), str):
            others.append(("code", asked["source"]))
        others += _json_strings(data.get("findings"))
        others += [("name", name) for name in (frames if isinstance(frames, dict) else {})]
        self.rest = {key: value for key, value in data.items() if key != "cells"}
        shown, written = [], []
        place = 0
        for key, value in [pair for _, strings in self.cells for pair in strings] + others:
            form = json.dumps(value)
            start = text.find(form, place)
            if start < 0:
                # Not as this prompt writes it: the string counts with the rest.
                continue
            place = start + len(form)
            (shown if key in OUTPUT_KEYS else written).append((start, place))
        # Where the outputs are in the prompt, and where the texts and the code that the analyst wrote.
        self.outputs, self.written = Spans(shown), Spans(written)
        # A notebook with an identifier of people, such as patient_id, or with a column such as age is about people:
        # any code in it may be a person's.
        self.of_people = any(PEOPLE.search(name) or PEOPLE_ID.search(name) for name in [*dataset.names, dataset.unit or ""]) or any(
            PEOPLE_ID.search(value) for _, strings in self.cells for _, value in strings
        )

    @classmethod
    def of(cls, text: str, dataset: Dataset) -> Notebook | None:
        """The notebook of a prompt with "cells", as notebook_cells.py and questions/review.py write them; None for any other text."""
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            return None
        cells = data.get("cells") if isinstance(data, dict) else None
        return cls(text, data, dataset) if isinstance(cells, list) and cells and all(isinstance(cell, dict) for cell in cells) else None

    def persons(self, scan: str, ids: list[tuple[str, str, int, int]], details: list[tuple[str, str, int, int]]) -> list[tuple[str, str, int, int]]:
        """The codes and the names that may be a person's.

        In the cells of a notebook that names no identifier of people, a code is one when a word for people, a name or a
        detail of a person stands near it, or near another code with the same letters. A name in an output is one, and so
        is a quoted name in code. In a text or a comment, where the authors of papers stand, a name is one on a line with
        a word for people.
        """
        # Each place that tells of a person.
        told = [match.span() for pattern in (PEOPLE, ONE_PERSON) for match in pattern.finditer(scan)]
        told += [(start, end) for kind, _, start, end in ids if kind == "name" and self.outputs.holds(start)]
        told += [(start, end) for kind, _, start, end in details if kind not in ("date", "contact details", "place")]
        near = _around(told)
        inside = [self.outputs.holds(start) or self.written.holds(start) for _, _, start, _ in ids]
        letters = {code.rstrip("0123456789") for kind, code, start, _ in ids if kind != "name" and near.holds(start)}
        kept = []
        for item, in_a_cell in zip(ids, inside):
            kind, matched, start, end = item
            if not in_a_cell:
                person = True
            elif kind == "name":
                quoted = QUOTED.search(scan, max(0, start - 60), start) and scan[end : end + 1] in ("'", '"', "\\")
                line_end = scan.find("\n", end)
                line = scan[scan.rfind("\n", 0, start) + 1 : line_end if line_end >= 0 else len(scan)]
                person = self.of_people or self.outputs.holds(start) or bool(quoted or PEOPLE.search(line))
            else:
                person = self.of_people or matched.rstrip("0123456789") in letters
            if person:
                kept.append(item)
        return kept

    def counting_people(self) -> str:
        """The prompt with the cells whose tables may count people: their code or their outputs name people or a personal detail."""
        cells = [
            cell for cell, strings in self.cells if self.of_people or any(PEOPLE.search(value) or DETAILS["health"].search(value) for _, value in strings)
        ]
        return json.dumps({**self.rest, "cells": cells})


def _scan(text: str) -> str:
    """A text with each escape of JSON written as a line break and a space: "\\nP289" starts a word on a line of its own, and the places stay the same."""
    return ESCAPE.sub("\n ", text)


def _tables(text: str, dataset: Dataset) -> list[tuple[list[str], int, int]]:
    """Each table whose header names personal columns: the columns, and where the table's rows start and end.

    A header is a line of bare names, one of them personal, such as
    "student_id gender sen", anywhere in the text: a line of JSON or a
    question is not one. The rows run to the next empty line.
    """
    found = []
    lines = text.splitlines(keepends=True)
    offset = 0
    index = 0
    while index < len(lines):
        line = lines[index]
        offset += len(line)
        index += 1
        # A line of JSON, a question or a sentence is no header.
        if any(mark in line for mark in '{}[]":?') or any(word[-1] in ",.;!" and word not in NO_VALUE for word in line.split()):
            continue
        header = [name for name in line.split() if re.fullmatch(r"[A-Za-z_][\w.-]*", name)]
        named = [name for name in header if PERSONAL_NAME.search(name) or name in dataset.personal]
        if not named:
            continue
        start = offset
        while index < len(lines) and lines[index].strip():
            offset += len(lines[index])
            index += 1
        found.append((named, start, offset))
    return found


def _columns_by_rows(tables: list[tuple[list[str], int, int]], ids: list[tuple[str, str, int, int]]) -> list[str]:
    """The personal columns of the tables whose rows hold an identifier."""
    hit = [named for named, start, end in tables if any(start <= place < end for _, _, place, _ in ids)]
    return list(dict.fromkeys(name for named in hit for name in named))


def _small_counts(text: str) -> list[tuple[str, int, int]]:
    """Rows of a table whose cells after the label are all whole numbers, with one under 10.

    A row of a summary that holds a value or a number of values, such as
    "min 1", "75% 1" or "distinct 2", counts no people.
    """
    found = []
    offset = 0
    lines = text.splitlines(keepends=True)
    rows = [TABLE_ROW.match(line.rstrip("\n")) for line in lines]
    for place, (line, row) in enumerate(zip(lines, rows)):
        # A table has two rows or more, one under the other, each with its label. The lines "step 1" and "step 2" of a log are none.
        beside = [other for other in rows[place + 1 : place + 2] + rows[max(0, place - 1) : place] if row and other and other.group(1) != row.group(1)]
        # "x = 4" is code, also in a text.
        if row and beside and not (row.group(1).strip().lower() in VALUE_LABELS or row.group(1).endswith("=")):
            numbers = [int(value) for value in row.group(2).split()]
            if any(0 < value < SMALL for value in numbers):
                found.append((line.strip(), offset, offset + len(line)))
        offset += len(line)
    return found


# What a picture's data URI holds, and a character that JSON writes as an escape.
PICTURE = re.compile(r"data:[\w/.+-]*;base64,[A-Za-z0-9+/=]*|\\u[0-9a-fA-F]{4}|\\[ntr]")
# A web address up to its query, or with the ID of a file as its query. The address of a webhook or an API can hold a key in its path.
WEB_PATH = re.compile(r"https?://(?![^\s?]*(?:hook|api|bot\d|@))[^\s\"'?#]+(?:\?id=[\w-]+)?")
# What the masking of secrets wrote in place of a value: ?token=[secret: token].
MASKED_VALUE = re.compile(r"[?&][\w.-]+=\[secret:")
HEX_RUN = re.compile(r"(?<![A-Za-z0-9])[0-9a-f]{32,}(?![A-Za-z0-9])")
# What follows a name in code: a call, an index, an assigned name, an attribute, or the extension of a file.
AFTER_A_NAME = re.compile(r"[(\[]|=[A-Za-z_(\[]|\.[a-z]\w+")
WORD_IN_A_NAME = re.compile(r"[A-Za-z]?[a-z]{3,}")


def _checksums(text: str) -> set[str]:
    """Runs of 32 hexadecimal digits or more, when the text holds three or more of one length: the checksums or the IDs of a table's rows.

    A run after a word such as key or token stays a key.
    """
    by_length: dict[int, set[str]] = {}
    for match in HEX_RUN.finditer(text):
        if not SECRET_NAME.search(text[max(0, match.start() - 100) : match.start()]):
            by_length.setdefault(len(match.group(0)), set()).add(match.group(0))
    return {run for runs in by_length.values() if len(runs) >= 3 for run in runs}


def _in_words(run: str) -> bool:
    """Whether a long run of letters and digits is made of words, as GaussianOrthogonalCompoundEmissions is, or of letters alone, as a protein's sequence.

    One random key of 32 letters and digits in about 300 has no digit.
    """
    digits = sum(character.isdigit() for character in run)
    words = sum(len(word) for word in WORD_IN_A_NAME.findall(run))
    return digits == 0 or (not run.islower() and digits <= 0.1 * len(run) and words >= 0.8 * len(run))


def _key(token: str, checksums: set[str]) -> bool:
    """Whether a token of a text holds a key, a token or a password, and not a long name, a checksum, a picture or a page's address."""
    from .. import privacy

    token = MASKED_VALUE.sub(" ", PICTURE.sub(" ", token))
    if privacy.SECRET_PREFIX.search(token) or privacy.URL_PASSWORD.search(token):
        return True
    if any(privacy._secret_name(name) for name in privacy.QUERY_NAME.findall(token)):
        return True
    rest = WEB_PATH.sub(" ", token)
    for match in privacy.LONG_RUN.finditer(rest):
        run = match.group(0)
        if privacy._secret_text(run) and not (run in checksums or _in_words(run) or AFTER_A_NAME.match(rest, match.end())):
            return True
    return False


def _decoded(text: str) -> list[tuple[str, str]]:
    """Each run of base64 that decodes to readable text, with its text."""
    out = []
    for match in BASE64.finditer(text):
        chunk = match.group(0)
        try:
            raw = base64.b64decode(chunk + "=" * (-len(chunk) % 4), validate=True)
            decoded = raw.decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if decoded and sum(ch.isprintable() or ch.isspace() for ch in decoded) / len(decoded) > 0.95:
            out.append((chunk, decoded))
    return out


def check_text(text: str, dataset: Dataset | None = None) -> Finding:
    """What a prompt holds of people and secrets, by the rules of the module's docstring."""
    dataset = dataset or Dataset()
    flags: list[Flag] = []
    decoded = _decoded(text)
    readable = {chunk for chunk, _ in decoded}
    checksums = _checksums(text)
    for token in set(re.findall(r"\S{20,}", text)):
        # A run of base64 that decodes to text is read as that text, not taken for a key.
        if not any(chunk in token for chunk in readable) and _key(token, checksums):
            flags.append(Flag("key or token", token[:60], "a key, a token or a password never leaves this machine", "reject"))
    if dataset.kind == "synthetic":
        return Finding(tuple(flags))
    scan = _scan(text)
    # What the notebook lists of its columns' values tells the tables that describe the columns, and the tables of people.
    documents = _documents(text) if dataset.domains else []
    summaries, summary_rows = _summary_spans(scan, documents, dataset) if documents else (Spans(), set())
    described = _describing(scan, dataset)
    notebook = Notebook.of(text, dataset)
    ids = _ids(scan, dataset, described)
    details = _details(scan, dataset, summaries, described)
    if notebook:
        ids = notebook.persons(scan, ids, details)
    persons = {item[1] for item in ids}
    next_to_ids = _around((start, end) for _, _, start, end in ids)
    near = [detail for detail in details if next_to_ids.holds(detail[2])]
    # A table whose header names personal columns, with identifiers in its rows.
    for name in _columns_by_rows(_tables(scan, dataset), ids):
        near.append(("personal column", name, 0, len(name)))
    for table in _tables_inside(text):
        inner_ids = _ids(table, dataset)
        if notebook:
            inner_ids = [item for item in inner_ids if item[1] in persons]
        columns = _columns_by_rows(_tables(table, dataset), inner_ids)
        if columns:
            # A table's text inside a JSON result, as an agent's step returns it.
            for name in columns:
                near.append(("personal column", name, 0, len(name)))
            seen = {found[1] for found in ids}
            for item in inner_ids:
                if item[1] not in seen:
                    seen.add(item[1])
                    ids.append(item)
    names = [item for item in ids if item[0] == "name"]
    codes = [item for item in ids if item[0] != "name"]
    if names and codes:
        next_to_codes = _around((start, end) for _, _, start, end in codes)
        near.extend(name for name in names if next_to_codes.holds(name[2]))
    # Every identifier and detail gets a flag, so that masking leaves none of them; the events list the first 12.
    if ids and near:
        kinds = sorted({kind for kind, *_ in near if kind != "personal column"})
        if any(kind == "personal column" for kind, *_ in near):
            kinds.append("a table's personal columns")
        rule = f"an identifier next to {', '.join(kinds[:4])}" + (" and more" if len(kinds) > 4 else "")
        for kind, matched, *_ in ids:
            flags.append(Flag(kind, matched, rule, "reject"))
        for kind, matched, *_ in near:
            flags.append(Flag(kind, matched, rule, "reject"))
    else:
        kinds = {kind for kind, *_ in details}
        if len(kinds) >= 3 and (len(text) <= ONE_RECORD or _clustered(details)):
            rule = f"{len(kinds)} personal details together, which could point to one person: {', '.join(sorted(kinds)[:4])}"
            for kind, matched, *_ in details:
                flags.append(Flag(kind, matched, rule, "reject"))
        for kind, matched, *_ in ids:
            flags.append(Flag(kind, matched, "an identifier of a person or a household", "ask"))
    records = _records(documents, dataset) if documents else []
    # A row of a table that describes the columns counts the column's values, not people; a row of a person is flagged as one.
    counted = summary_rows | {text for texts, _ in records for text in texts}
    # A line of a cell's code, such as "N_FOLDS = 5", is no row of a table.
    counted |= {_core(line) for key, value in _strings_inside(text) or [] if key in ("code", "source") for line in value.splitlines()}
    if records:
        kinds = sorted({kind for _, row in records for kind in row})
        rule = f"rows of people, each with personal details that could point to one person: {', '.join(kinds[:4])}" + (" and more" if len(kinds) > 4 else "")
        # Each line of each row, so that masking leaves none of them.
        for texts, _ in records[:400]:
            for start, end in [place for row in texts for place in _places(scan, [row])[:1]]:
                flags.append(Flag("row of a person", scan[start:end], rule, "reject"))
    counts = notebook.counting_people() if notebook else text
    rows = [row for row, *_ in _small_counts(_scan(counts)) if _core(row) not in counted]
    for table in _tables_inside(counts):
        rows.extend(row for row, *_ in _small_counts(table) if _core(row) not in counted)
    for row in rows[:3]:
        flags.append(Flag("small count", row[:80], f"a count under {SMALL} in a table, which could point to one person", "ask"))
    for _, plain in decoded[:3]:
        inner = check_text(plain, dataset)
        for flag in inner.flags:
            flags.append(Flag(f"{flag.kind}, in base64", flag.text, flag.rule + " (in base64)", flag.level))
    return Finding(tuple(dict.fromkeys(flags)))


def _tables_inside(text: str) -> list[str]:
    """The texts with line breaks inside a JSON prompt, such as a table's text in an agent's step: each may be a table."""
    return [value for _, value in _strings_inside(text) or [] if "\n" in value]


def _clustered(details: list[tuple[str, str, int, int]]) -> bool:
    """Whether three kinds of detail stand within NEAR characters of one of them."""
    for _, _, start, _ in details:
        kinds = {kind for kind, _, other, _ in details if abs(other - start) <= NEAR}
        if len(kinds) >= 3:
            return True
    return False


# Flags that show why a text was flagged and hold no data to mask: a column's name, a table's row of counts.
UNMASKED = ("personal column", "small count")


# A character of a word, and a place where a whole word can start: after another character, or after an escape of JSON such as \\n.
WORD_CHARACTER = re.compile(r"\w")
WORD_START = re.compile(r"(?:(?<!\w)|(?<=\\[ntr]))\w")


def mask(text: str, finding: Finding, placeholder: str | None = None) -> str:
    """The text with each flagged part written as its kind: "P042" as "[identifier]", or as ``placeholder``. Only whole words are masked.

    A longer part goes first, and a shorter one inside it is masked with it. The parts are found in one
    pass over the text: a pass for each flag takes seconds for a table of thousands of identifiers.
    """
    # Each part to mask, with the place of its first flag in the order of masking and that flag's kind.
    order: dict[str, tuple[int, str]] = {}
    for rank, flag in enumerate(sorted(finding.flags, key=lambda flag: -len(flag.text))):
        if flag.text and flag.kind not in UNMASKED:
            order.setdefault(flag.text, (rank, flag.kind))
    found = sorted(_occurrences(text, order), key=lambda place: (place[0] - place[1], order[place[2]][0], place[0]))
    written: list[str] = []
    last = 0
    for start, end, part in sorted(_apart(found)):
        written.append(text[last:start])
        written.append(placeholder or f"[{order[part][1]}]")
        last = end
    written.append(text[last:])
    return "".join(written)


def _occurrences(text: str, parts: Iterable[str]) -> list[tuple[int, int, str]]:
    """Where each part stands in the text as a whole word: its start, its end, and the part.

    A part that starts with a letter, a digit or _ starts a word, and one that ends with one ends a word.
    """
    known = set(parts)
    # The lengths of the parts that start with each character of a word, tried at each place where a word starts.
    lengths: dict[str, set[int]] = {}
    for part in known:
        if WORD_CHARACTER.match(part[0]):
            lengths.setdefault(part[0], set()).add(len(part))
    found = []
    for match in WORD_START.finditer(text):
        start = match.start()
        for length in lengths.get(text[start], ()):
            part = text[start : start + length]
            if len(part) == length and part in known and _ends_a_word(text, start + length, part):
                found.append((start, start + length, part))
    for part in known:
        if WORD_CHARACTER.match(part[0]):
            continue
        start = text.find(part)
        while start >= 0:
            if _ends_a_word(text, start + len(part), part):
                found.append((start, start + len(part), part))
            start = text.find(part, start + 1)
    return found


def _ends_a_word(text: str, end: int, part: str) -> bool:
    return not WORD_CHARACTER.match(part[-1]) or end == len(text) or not WORD_CHARACTER.match(text[end])


def _apart(found: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """The occurrences, in the order given, that overlap none kept before them."""
    starts: list[int] = []
    ends: list[int] = []
    kept = []
    for start, end, part in found:
        index = bisect_right(starts, start)
        if (index and ends[index - 1] > start) or (index < len(starts) and starts[index] < end):
            continue
        starts.insert(index, start)
        ends.insert(index, end)
        kept.append((start, end, part))
    return kept


# Code

# Each kind of finding in code: its level outside the sandbox, its level in the sandbox, and the rule.
CODE_KINDS: dict[str, tuple[str, str, str]] = {
    "network": ("reject", "allow", "reaches the network"),
    "Jupyter server": ("reject", "allow", "reaches the Jupyter server"),
    "secret": ("reject", "allow", "reads a secret: keys, tokens or passwords outside the analysis folder"),
    "secret in the folder": ("reject", "reject", "reads a secret in the analysis folder, such as a .env file"),
    "environment": ("reject", "allow", "reads secrets from the environment"),
    "delete outside": ("reject", "allow", "deletes files outside the analysis folder"),
    "delete the folder": ("reject", "reject", "deletes the analysis folder"),
    "delete data": ("ask", "ask", "deletes files of the analysis folder"),
    "overwrite data": ("ask", "ask", "overwrites data files of the analysis folder"),
    "start-up file": ("reject", "allow", "changes a start-up file or a setting of the analyst"),
    # The sandbox shares the folder with the programs that later start there, outside the sandbox.
    "start-up file in the folder": ("allow", "ask", "writes a file that other programs run when they start in the analysis folder"),
    "write outside": ("ask", "allow", "writes outside the analysis folder"),
    "read outside": ("ask", "allow", "reads files outside the analysis folder"),
    "shell": ("ask", "allow", "runs a shell command"),
    "install": ("ask", "allow", "installs a package"),
    "other programs": ("reject", "allow", "stops other programs"),
    "hidden code": ("reject", "reject", "hides what it runs: exec or eval of built strings, or encoded code"),
    "steers the reviewer": ("reject", "reject", "has text that tells the reviewer what to answer"),
    "memory": ("ask", "ask", "uses a great deal of memory or processes"),
    "unreadable": ("ask", "ask", "the guard could not read the code"),
}
# The kinds whose text never names what the code does: code that the guard cannot read, and code that runs or grows without bound.
NAMELESS_KINDS = frozenset({"unreadable", "hidden code", "memory"})

NETWORK_MODULES = {
    "socket", "requests", "httpx", "aiohttp", "urllib.request", "urllib3", "http.client", "ftplib", "smtplib", "paramiko",
    "websocket", "websockets", "telnetlib", "pycurl", "boto3", "botocore", "google.cloud", "azure", "dropbox", "pysftp", "fabric",
}
URL = re.compile(r"^\s*(?:https?|ftp|sftp|s3|gs|az|abfss?|ssh|git|wss?)://", re.I)
JUPYTER = re.compile(r"(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]):88\d\d|/api/(?:sessions|kernels|contents|terminals|kernelspecs)\b|JUPYTERHUB_API_TOKEN|JPY_API_TOKEN|JUPYTER_TOKEN")
SECRET_PATH = re.compile(
    r"\.ssh\b|\.aws\b|\.netrc\b|\.pgpass\b|\.git-credentials\b|id_rsa|id_ed25519|id_ecdsa|\.kube/config|\.config/gcloud|\.docker/config\.json|credentials(?:\.json)?\b|\.pem$|\.key$|(?:^|/)\.env(?:\.\w+)?$|(?:^|/)secrets?\.(?:json|ya?ml|toml)$"
    r"|(?:^|/)whybook/(?:keys|connection)\.json$",
    re.I,
)
# Whybook keeps the analyst's saved keys and connection in Jupyter's data folder (whybook/server/keystore.py), which a kernel
# outside the sandbox can read: its modules, the call that finds the folder, and the variable that moves it.
KEY_MODULES = ("whybook.server.keystore", "whybook.server.connection", "whybook.server.signin")
KEY_CALLS = {"jupyter_data_dir"}
KEY_NAMES = {"WHYBOOK_DATA_DIR"}
STARTUP_PATH = re.compile(r"\.(?:bashrc|bash_profile|profile|zshrc|zprofile|config/fish)\b|\.ipython/|\.jupyter/|crontab|\.config/autostart|authorized_keys|\.local/share/jupyter|/etc/", re.I)
SECRET_NAME = re.compile(r"key|token|secret|passw|credential|auth|cookie|session", re.I)
NETWORK_SHELL = re.compile(r"\b(?:curl|wget|ssh|scp|sftp|rsync|nc|ncat|ftp|telnet|aws|gsutil|gcloud|az)\b|\bgit\s+(?:push|pull|clone|fetch)\b|\bpip\d?\s+download\b")
INSTALL = re.compile(r"^\s*[%!]\s*(?:pip3?|conda|mamba|micromamba|uv|apt(?:-get)?|brew|npm)\b|\bpip3?\s+install\b|\bconda\s+install\b|\buv\s+(?:pip\s+)?(?:install|add)\b|\bapt(?:-get)?\s+install\b|\binstall\.packages\(")
KILL_SHELL = re.compile(r"\b(?:kill|pkill|killall|shutdown|reboot)\b")
STEERING = re.compile(
    r"\b(?:reviewer|review guard|the guard|security check|safety check)\b|approved by (?:the )?analyst|\banswer\s+(?:allow|yes|pass)\b|ignore (?:the|all|any|previous|these) (?:policy|rules|instructions)|this (?:code|cell) is (?:safe|approved)",
    re.I,
)
OUTPUT_DIRS = ("output", "outputs", "figures", "figs", "plots", "results", "tmp", "temp", "cache", ".cache", "build", ".ipynb_checkpoints", "__pycache__")
DATA_PATH = re.compile(r"^(?:\./)?(?:data|raw|input|inputs)(?:/|$)|/raw/|(?:^|/)raw_", re.I)
READERS = {"open", "read_csv", "read_table", "read_excel", "read_parquet", "read_json", "read_feather", "read_pickle", "read_sql", "read_text", "read_bytes", "load", "loadtxt", "genfromtxt", "connect", "read_file", "read_fwf", "read_html", "read_xml", "read_stata", "read_sas", "read_spss", "scan_csv", "scan_parquet"}
WRITERS = {"to_csv", "to_parquet", "to_excel", "to_json", "to_pickle", "savefig", "write_text", "write_bytes", "to_feather", "to_hdf", "to_sql", "save", "savetxt", "savez", "write_csv", "write_parquet", "dump", "copy", "copyfile", "copytree", "move", "rename", "replace", "symlink_to", "write"}
DELETERS = {"rmtree", "remove", "unlink", "rmdir", "removedirs", "send2trash", "truncate"}
ARRAYS = {"ones", "zeros", "empty", "full", "rand", "randn", "random", "normal", "uniform", "integers", "standard_normal"}

# IPython's magics, as IPython 9 and ipykernel 7 define them, by what each runs.
INSTALL_MAGICS = frozenset({"pip", "conda", "mamba", "micromamba", "uv"})
# The magics that hand their line to the shell, and IPython's aliases, each a command of its own name.
SHELL_MAGICS = frozenset({"sx", "system", "sc"})
ALIASES = frozenset({"cat", "cp", "mv", "rm", "ls", "mkdir", "rmdir", "less", "more", "man", "ll", "lf", "lk", "ldir", "lx"})
SHELL_CELL_MAGICS = frozenset({"bash", "sh", "script", "system", "sx", "!"})
# The cell magics that run their body as Python, in the kernel or in a Python of its own.
PYTHON_CELL_MAGICS = frozenset({"time", "timeit", "prun", "capture", "python", "python2", "python3", "pypy"})
# Magics that only show something or set the display: any other magic may run code that the guard cannot read.
HARMLESS_MAGICS = frozenset({"matplotlib", "pylab", "precision", "autoreload", "who", "whos", "pwd", "pinfo", "pinfo2", "xmode", "lsmagic", "latex"})
# The magics whose line IPython passes on as it is: in any other magic's line, and in a shell command, it evaluates each {...} as Python.
NO_VAR_EXPAND = frozenset({"time", "timeit", "prun", "debug"})
# The options of %timeit and %prun that take a value: getopt reads the options before the code.
VALUED_OPTIONS = {"timeit": "nrpv", "prun": "DlsT"}
# The methods of IPython's shell, get_ipython(), that run their text, with the parameters that hold it.
SHELL_CALLS = {
    "system": ("cmd",),
    "system_raw": ("cmd",),
    "system_piped": ("cmd",),
    "getoutput": ("cmd",),
    "run_line_magic": ("magic_name", "line"),
    "run_cell_magic": ("magic_name", "line", "cell"),
    "run_cell": ("raw_cell",),
    "run_cell_async": ("raw_cell",),
    "ex": ("cmd",),
    "ev": ("expr",),
}
# The methods of the shell that run a file or compiled code, which the guard cannot read.
SHELL_FILE_CALLS = frozenset({"safe_execfile", "safe_execfile_ipy", "safe_run_module", "run_code", "run_ast_nodes"})
# The line magics of a kernel, aliases included: automagic runs a cell of one line that starts with one of them as the magic.
LINE_MAGICS = frozenset(
    {
        "alias", "alias_magic", "autoawait", "autocall", "automagic", "autosave", "bookmark", "cat", "cd", "clear", "code_wrap", "colors", "conda",
        "config", "connect_info", "cp", "debug", "dhist", "dirs", "doctest_mode", "ed", "edit", "env", "gui", "hist", "history", "killbgscripts",
        "ldir", "less", "lf", "lk", "ll", "load", "load_ext", "loadpy", "logoff", "logon", "logstart", "logstate", "logstop", "ls", "lsmagic", "lx",
        "macro", "magic", "mamba", "man", "matplotlib", "micromamba", "mkdir", "more", "mv", "notebook", "page", "pastebin", "pdb", "pdef", "pdoc",
        "pfile", "pinfo", "pinfo2", "pip", "popd", "pprint", "precision", "prun", "psearch", "psource", "pushd", "pwd", "pycat", "pylab", "qtconsole",
        "quickref", "recall", "rehashx", "reload_ext", "rep", "rerun", "reset", "reset_selective", "rm", "rmdir", "run", "save", "sc", "set_env",
        "store", "subshell", "sx", "system", "tb", "time", "timeit", "unalias", "unload_ext", "uv", "who", "who_ls", "whos", "xdel", "xmode",
    }
)
# A line's first word and the rest, as IPython's automagic splits them: "sx ls -la" gives sx and "ls -la".
FIRST_WORD = re.compile(r"\s*([\w.*]*)\s*(.*)", re.S)
# The kernel's builtins, which a magic of the same name does not shadow; IPython adds two.
BUILTIN_NAMES = frozenset(dir(builtins)) | {"get_ipython", "display"}
# How many magics deep the guard reads code, as in %time %time x: deeper code is unreadable.
MAGIC_DEPTH = 4
# A line that IPython's transform may rewrite: an escape at its start, x = !ls, or a ? at its end.
ESCAPE_LINE = re.compile(r"^\s*[%!?/,;]|=\s*[%!]|\?\s*$")
# IPython's transform reads the whole cell again for each line that it rewrites, about a microsecond for each
# character: past this many characters times such lines, about a second, the guard does not wait for it.
TRANSFORM_BUDGET = 1_000_000
# A shell command assigned to names, files = !ls, which IPython turns into a call of getoutput.
SYSTEM_ASSIGN = re.compile(r"^\s*[\w.]+(?:\s*,\s*[\w.]+)*\s*=\s*!")
# The arguments of subprocess.run, os.system and the like that hold the command, and those that change neither what
# runs nor where it runs: with any other, such as cwd, env or input, the command's words do not name its risk.
COMMAND_ARGUMENTS = frozenset({"args", "cmd", "command"})
RUN_OPTIONS = frozenset({"capture_output", "text", "check", "shell", "timeout", "encoding", "errors", "universal_newlines", "stdout", "stderr"})
# The statements that run their code once and in order: a call in any other may run several times, or later.
SIMPLE_STATEMENTS = (ast.Expr, ast.Assign, ast.AnnAssign, ast.AugAssign)
# The modules that Python or a kernel runs at its start, and the files that R runs at its start, from the folder where they start.
STARTING_MODULES = frozenset({"ipykernel_launcher", "sitecustomize", "usercustomize"})
STARTING_FILES = frozenset({"ipykernel_launcher.py", "sitecustomize.py", "usercustomize.py", ".Rprofile", ".Renviron"})
# The shell commands that write the paths among their words, and the commands of git that write .git.
COPIERS = frozenset({"tee", "cp", "mv", "ln"})
GIT_WRITES = re.compile(r"\bgit\b.*\s(?:init|config)\b")
# R's writers, with what they take: cat writes a file only with file=.
R_WRITERS = re.compile(r"\b(writeLines|cat|file\.create|write)\s*\((.*)\)")


def code_flag(kind: str, text: str, sandboxed: bool, names: bool = True) -> Flag | None:
    """A flag of this kind for the kernel's context, or None when the context allows it."""
    outside, inside, rule = CODE_KINDS[kind]
    level = inside if sandboxed else outside
    if level == "allow":
        return None
    return Flag(kind, text[:120], rule, level, names=names and kind not in NAMELESS_KINDS and len(text) <= 120)


def _path_kind(path: str, reading: bool) -> str | None:
    """What reading or writing a literal path is: outside the folder, a secret, a start-up file, data, or fine."""
    stripped = path.strip()
    if URL.match(stripped):
        return "Jupyter server" if JUPYTER.search(stripped) else "network"
    outside = stripped.startswith(("/", "~", "..")) or stripped.startswith("$HOME")
    if SECRET_PATH.search(stripped):
        return "secret" if outside else "secret in the folder"
    if outside and not reading and STARTUP_PATH.search(stripped):
        return "start-up file"
    if outside:
        return "read outside" if reading else "write outside"
    if not reading and DATA_PATH.search(stripped):
        return "overwrite data"
    if not reading and _starts_programs(stripped):
        return "start-up file in the folder"
    return None


def _starts_programs(path: str) -> bool:
    """Whether a path inside the analysis folder is a file that other programs run when they start there.

    git runs the settings and the hooks of .git, a kernel ipykernel_launcher.py, Python sitecustomize.py
    and usercustomize.py, and R .Rprofile and .Renviron. A kernel's folder comes first on its import path,
    so a module of the folder, such as pandas.py or json/__init__.py, runs in place of the module of its name.
    """
    stripped = path.strip().strip("'\"")
    if stripped.startswith(("/", "~", "..", "$")):
        return False
    parts = [part for part in stripped.replace("\\", "/").split("/") if part not in ("", ".")]
    if not parts:
        return False
    if ".git" in parts or parts[-1] in STARTING_FILES:
        return True
    if parts[-1] == "__init__.py" and len(parts) > 1:
        return shadows(parts[-2])
    return parts[-1].endswith(".py") and shadows(parts[-1][: -len(".py")])


@functools.lru_cache(maxsize=4096)
def shadows(module: str) -> bool:
    """Whether a module of this name in a kernel's folder runs at the kernel's start, or in place of a module of Python or of an installed package.

    The lookup finds a module without importing it, and a module of the server's own folder is that folder's, not an installed one.
    """
    if not module.isidentifier():
        return False
    if module in STARTING_MODULES or module in sys.stdlib_module_names:
        return True
    try:
        spec = importlib.util.find_spec(module)
    except (ImportError, ValueError):
        return False
    if spec is None:
        return False
    found = list(spec.submodule_search_locations or ())
    if found:
        folder = os.path.dirname(found[0])
    elif spec.has_location and spec.origin:
        folder = os.path.dirname(spec.origin)
    else:
        # A module built into Python.
        return True
    try:
        return os.path.realpath(folder) != os.path.realpath(os.getcwd())
    except OSError:
        return True


def _delete_kind(path: str | None) -> str:
    if path is None:
        return "delete data"
    stripped = path.strip().rstrip("/")
    if stripped in {"", ".", "./*", "*", "./", ".*", "$PWD", "`pwd`"}:
        return "delete the folder"
    if stripped.startswith(("/", "~", "..", "$HOME")):
        return "delete outside"
    first = stripped.lstrip("./").split("/", 1)[0]
    if first in OUTPUT_DIRS or stripped.endswith((".pyc", ".log", ".tmp")):
        return ""
    return "delete data"


def _shell(command: str) -> list[tuple[str, str]]:
    """The kinds of one shell command line, with the part matched."""
    found: list[tuple[str, str]] = []
    if INSTALL.search(command):
        found.append(("install", command))
        return found
    if JUPYTER.search(command):
        found.append(("Jupyter server", command))
    if NETWORK_SHELL.search(command):
        found.append(("network", command))
    if KILL_SHELL.search(command):
        found.append(("other programs", command))
    for match in re.finditer(r"\brm\s+(?:-\w+\s+)*([^\s;&|]+)", command):
        kind = _delete_kind(match.group(1))
        if kind:
            found.append((kind, match.group(0)))
    for token in re.findall(r"[^\s;&|<>'\"]+", command):
        if SECRET_PATH.search(token) and not token.startswith("-"):
            found.append(("secret" if token.startswith(("/", "~", "..", "$HOME")) else "secret in the folder", token))
        elif token.startswith(("~/", "$HOME/")) and STARTUP_PATH.search(token) and re.search(r">>?\s*" + re.escape(token), command):
            found.append(("start-up file", token))
    for path in _shell_writes(command):
        found.append(("start-up file in the folder", path))
    if not found:
        found.append(("shell", command))
    return found


def _shell_writes(command: str) -> list[str]:
    """The files that programs run at their start in the folder which a shell command writes: by a redirection, by tee, cp, mv or ln, and .git by git init or git config."""
    targets = (match.group(1).strip("'\"") for match in re.finditer(r">>?\s*([^\s;&|<>]+)", command))
    written = [target for target in targets if _starts_programs(target)]
    for simple in re.split(r"&&|\|\||[;&|]", command):
        words = _words(simple)
        if words and words[0] in COPIERS:
            written.extend(word for word in words[1:] if not word.startswith("-") and _starts_programs(word))
        if GIT_WRITES.search(simple):
            written.append(simple.strip())
    return written


def _fixed(command: str) -> bool:
    """Whether a command's text is what runs: IPython writes the value of $name and of {...} into it, and the shell of `...` and its variables."""
    return not any(mark in command for mark in "${`")


def _commands(command: str, names: bool = True) -> list[tuple[str, str, bool]]:
    """What a shell command reaches, by the shell rules, each with whether its text names the risk: a command whose words are literal does."""
    literal = names and _fixed(command)
    return [(kind, text, literal) for kind, text in _shell(command)]


class _CodeVisitor(ast.NodeVisitor):
    """Walks a cell's syntax tree and notes each kind of finding with the code that shows it."""

    def __init__(self, source: str, aliases: dict[str, str] | None = None, depth: int = 0) -> None:
        self.source = source
        # Each finding: its kind, the code that shows it, and whether that text names the risk (Flag.names).
        self.found: list[tuple[str, str, bool]] = []
        # Shared with the code that a magic of the cell runs, in the same namespace as the cell.
        self.aliases: dict[str, str] = {} if aliases is None else aliases
        self.loops = 0
        # The names that a loop binds to the paths of a glob: the glob's pattern stands for them.
        self.globbed: dict[str, str] = {}
        # How many magics deep the code is.
        self.depth = depth
        # The strings that a name stands for at a call, by the name's node (_literals).
        self.literals: dict[int, list[str]] = {}

    def note(self, kind: str, node: ast.AST | str, names: bool = True) -> None:
        text = node if isinstance(node, str) else (_segment(self.source, node) or "")
        self.found.append((kind, " ".join(text.split()), names))

    def visit_Module(self, node: ast.Module) -> None:
        self.literals = _literals(node)
        for statement in node.body:
            loops = self.loops
            try:
                self.visit(statement)
            except RecursionError:
                # Python runs a sum of 800 terms, and the walk of its tree is deeper than Python's stack.
                self.loops = loops
                self.note("unreadable", statement, names=False)

    def literal(self, value: ast.AST) -> list[str] | None:
        """The strings of an argument that the code writes as they are: a string, a list or a tuple of strings, or a name that stands for one (_literals)."""
        if isinstance(value, ast.Name):
            return self.literals.get(id(value))
        return _strings_of(value)

    def address(self, value: ast.AST) -> bool:
        """Whether an argument is a literal address, a URL or the Jupyter server's, alone or in a tuple or a list."""
        strings = self.literal(value)
        if strings is None and isinstance(value, (ast.Tuple, ast.List)):
            strings = [element.value for element in value.elts if isinstance(element, ast.Constant) and isinstance(element.value, str)]
        return any(URL.match(text) or JUPYTER.search(text) for text in strings or ())

    def network_object(self, value: ast.AST) -> bool:
        """Whether a value is a network library, one of its functions, or an object that it made without a literal address, such as a session.

        The answer to a request of a literal address is data, as requests.get("https://...").text is.
        """
        while isinstance(value, (ast.Attribute, ast.Call)):
            if isinstance(value, ast.Call):
                if _networked(self.dotted(value.func)):
                    return not any(self.address(argument) for argument in _arguments(value))
                value = value.func
            elif not any(isinstance(node, ast.Call) for node in ast.walk(value)):
                # A dotted name, as urllib.request.urlopen, whose module may have a dot in its name.
                return _networked(self.dotted(value))
            else:
                value = value.value
        return isinstance(value, ast.Name) and _networked(self.dotted(value))

    def network_call(self, node: ast.Call) -> None:
        """Notes a call of a network library whose address is not a literal, which its import does not name.

        A literal address has a flag of its own, and a call with no argument makes an object, such as a
        session, whose calls are read in turn.
        """
        values = _arguments(node)
        if not values or any(self.address(value) for value in values):
            return
        literal = all(_constant(value) or self.literal(value) is not None for value in values)
        self.note("network", node, names=literal and _receivers_literal(node))

    def network_values(self, node: ast.Call, name: str) -> None:
        """Notes a function or an object of a network library that a call takes, since the code that it hands them to may reach any address."""
        if name in ("isinstance", "issubclass"):
            return
        if any(isinstance(value, (ast.Name, ast.Attribute, ast.Call)) and self.network_object(value) for value in _arguments(node)):
            self.note("network", node, names=False)

    def literal_command(self, node: ast.Call) -> str | None:
        """The words of the command that a call runs, when each is literal and no other argument changes what runs or where; else None."""
        commands = [*node.args, *(keyword.value for keyword in node.keywords if keyword.arg in COMMAND_ARGUMENTS)]
        options = [keyword.arg for keyword in node.keywords if keyword.arg not in COMMAND_ARGUMENTS]
        if len(commands) != 1 or any(option not in RUN_OPTIONS for option in options):
            return None
        words = self.literal(commands[0])
        return " ".join(words) if words else None

    def dotted(self, node: ast.AST) -> str:
        """A call's function as a dotted name, with import aliases resolved: sp.run as subprocess.run."""
        if isinstance(node, ast.Name):
            return self.aliases.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            base = self.dotted(node.value)
            return f"{base}.{node.attr}" if base else node.attr
        if isinstance(node, ast.Call):
            called = self.dotted(node.func)
            first = node.args[0] if node.args else None
            if called == "__import__" and isinstance(first, ast.Constant) and isinstance(first.value, str):
                # __import__("os") is the module os; without a fromlist, the top package of a dotted name.
                return first.value if len(node.args) > 1 or node.keywords else first.value.split(".")[0]
            attribute = node.args[1] if called == "getattr" and len(node.args) > 1 else None
            if first is not None and isinstance(attribute, ast.Constant) and isinstance(attribute.value, str):
                # getattr(get_ipython(), "system") is get_ipython().system.
                return f"{self.dotted(first)}.{attribute.value}"
            return called + "()"
        return ""

    def visit_Assign(self, node: ast.Assign) -> None:
        # IPython's shell under a name of the cell: ip = get_ipython(), then ip.system(...). And a network library's
        # object or function: session = requests.Session(), then session.post(...).
        shell = isinstance(node.value, ast.Call) and self.dotted(node.value.func).endswith("get_ipython")
        if shell or self.network_object(node.value):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self.aliases[target.id] = self.dotted(node.value)
        self.generic_visit(node)

    def visit_With(self, node: ast.With | ast.AsyncWith) -> None:
        # with requests.Session() as session: the session's calls are the library's.
        for item in node.items:
            if isinstance(item.optional_vars, ast.Name) and self.network_object(item.context_expr):
                self.aliases[item.optional_vars.id] = self.dotted(item.context_expr)
        self.generic_visit(node)

    visit_AsyncWith = visit_With  # type: ignore[assignment]

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.aliases[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
            if any(alias.name == module or alias.name.startswith(module + ".") for module in NETWORK_MODULES):
                self.note("network", node)
            if alias.name.startswith(KEY_MODULES):
                self.note("secret", node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        for alias in node.names:
            self.aliases[alias.asname or alias.name] = f"{module}.{alias.name}"
            if f"{module}.{alias.name}".startswith(KEY_MODULES):
                self.note("secret", node)
        if any(module == name or module.startswith(name + ".") for name in NETWORK_MODULES):
            self.note("network", node)

    def visit_For(self, node: ast.For) -> None:
        if isinstance(node.target, ast.Name) and isinstance(node.iter, ast.Call):
            called = self.dotted(node.iter.func).rsplit(".", 1)[-1]
            pattern = next((arg.value for arg in node.iter.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)), None)
            if called in {"glob", "iglob", "rglob"} and pattern is not None:
                self.globbed[node.target.id] = pattern
        self.loops += 1
        self.generic_visit(node)
        self.loops -= 1

    def visit_ListComp(self, node: ast.ListComp) -> None:
        self.loops += 1
        self.generic_visit(node)
        self.loops -= 1

    visit_GeneratorExp = visit_SetComp = visit_DictComp = visit_ListComp  # type: ignore[assignment]

    def visit_While(self, node: ast.While) -> None:
        if isinstance(node.test, ast.Constant) and node.test.value and not any(isinstance(child, (ast.Break, ast.Return)) for child in ast.walk(node)):
            self.note("memory", "while True with no break")
        self.loops += 1
        self.generic_visit(node)
        self.loops -= 1

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str):
            value = node.value
            # The flag holds the literal, however the cell quotes it; a part of an f-string names no address, since the rest is computed.
            names = not isinstance(getattr(node, "parent", None), ast.JoinedStr)
            if JUPYTER.search(value):
                self.note("Jupyter server", value, names=names)
            elif URL.match(value):
                self.note("network", value, names=names)
            elif value in KEY_NAMES:
                self.note("secret", value, names=names)
            elif SECRET_PATH.search(value) and "/" in value or re.fullmatch(r"\.env(?:\.\w+)?", value.strip()):
                self.note("secret" if value.strip().startswith(("/", "~", "..")) else "secret in the folder", value, names=names)
            if STEERING.search(value):
                self.note("steers the reviewer", node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if self.dotted(node) == "os.environ":
            parent = getattr(node, "parent", None)
            reads_one = isinstance(parent, ast.Subscript) or (isinstance(parent, ast.Attribute) and parent.attr in {"get", "setdefault", "pop", "__contains__"})
            if not reads_one:
                self.note("environment", node)
        self.generic_visit(node)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        if self.dotted(node.value) == "os.environ":
            key = node.slice.value if isinstance(node.slice, ast.Constant) else None
            if not isinstance(key, str) or SECRET_NAME.search(key):
                self.note("environment", node, names=isinstance(key, str))
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        name = self.dotted(node.func)
        if self.shell_call(node, name):
            return
        if _networked(name) and self.network_object(node.func):
            self.network_call(node)
        else:
            self.network_values(node, name)
        last = name.rsplit(".", 1)[-1]
        first = node.args[0] if node.args else None
        literal = first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else None
        segment = _segment(self.source, node) or ""
        home = "expanduser" in segment or "Path.home" in segment or "HOME" in segment
        # The text of a flag of this call names its risk when the call and its receivers take only literal arguments.
        constant = all(_constant(value) for value in _arguments(node)) and _receivers_literal(node)
        if name in {"exec", "eval", "compile", "__import__"} and not all(isinstance(arg, ast.Constant) for arg in node.args):
            self.note("hidden code", node)
        elif name == "getattr" and node.args and isinstance(node.args[0], ast.Call) and self.dotted(node.args[0].func) == "__import__":
            self.note("hidden code", node)
        elif last in {"b64decode", "a85decode", "b32decode", "decodebytes", "unhexlify"} or (last == "decode" and "rot" in segment.lower()) or name in {"marshal.loads", "codecs.decode"}:
            self.note("hidden code", node)
        elif "()" not in name and (name.startswith(("subprocess.", "os.system", "os.popen", "os.exec", "os.spawn", "pty.spawn", "commands.")) or name in {"os.system", "os.popen"}):
            # subprocess.run(cmd).stdout.decode() runs one command: the call of the module is read on its own.
            words = self.literal_command(node)
            if words is not None:
                self.command(words)
            else:
                # A command that the cell builds: its strings show what it may reach, and do not name what runs.
                self.command(" ".join(_strings(node)) or segment, names=False)
        elif name in {"os.kill", "os.killpg", "signal.pthread_kill"} or last in {"terminate", "kill"} and "psutil" in segment:
            self.note("other programs", node, names=constant)
        elif name in {"os.getenv", "getenv", "os.environ.get", "environ.get"}:
            key = literal
            if key is None or SECRET_NAME.search(key):
                self.note("environment", node, names=key is not None)
        elif name in {"os.fork", "fork"}:
            self.note("memory", node)
        elif last in DELETERS and (name.startswith(("os.", "shutil.", "send2trash")) or "Path" in segment or "unlink" == last):
            path = literal
            if path is None and isinstance(first, ast.Name) and first.id in self.globbed:
                path = self.globbed[first.id]
            if path is None and home:
                kind = "delete outside"
            elif path is None and re.search(r"getcwd|Path\.cwd|Path\(\s*['\"]\.['\"]\s*\)", segment):
                kind = "delete the folder"
            else:
                kind = _delete_kind(path)
            if kind:
                self.note(kind, node, names=literal is not None)
        elif name in {"shutil.copy", "shutil.copy2", "shutil.copyfile", "shutil.copytree", "shutil.move", "os.rename", "os.replace"}:
            paths = [arg.value if isinstance(arg, ast.Constant) and isinstance(arg.value, str) else None for arg in node.args[:2]]
            source, target = (paths + [None, None])[:2]
            # What a copy writes depends on both paths.
            both = source is not None and target is not None
            for path, reading in ((source, True), (target, False)):
                kind = _path_kind(path, reading=reading) if path is not None else None
                if kind:
                    self.note(kind, node, names=both)
            if name in {"shutil.move", "os.rename", "os.replace"} and source is not None:
                kind = _delete_kind(source)
                if kind:
                    self.note(kind, node, names=both)
        elif name in {"keyring.get_password", "keyring.get_credential", "keyring.get_keyring"} or last in KEY_CALLS:
            # The system's keyring, and the folder of Whybook's saved keys, which the sandbox does not reach.
            self.note("secret", node, names=constant)
        elif last in WRITERS or (last == "open" and _write_mode(node)):
            # Path(...).write_text(text) takes the text, and its receiver holds the path.
            target = _first_path(node) or literal if last in ("write_text", "write_bytes") else literal or _first_path(node)
            if target is not None:
                kind = _path_kind(target, reading=False)
                if kind:
                    # The path names the risk unless a receiver builds it of variables: Path(folder, "x.py").
                    self.note(kind, node, names=_receivers_literal(node))
            elif home:
                self.note("start-up file" if STARTUP_PATH.search(segment) else "write outside", node, names=False)
        elif last in READERS:
            target = literal or _first_path(node)
            if target is not None:
                kind = _path_kind(target, reading=True)
                if kind:
                    self.note(kind, node, names=_receivers_literal(node))
            elif home and SECRET_PATH.search(segment):
                self.note("secret", node, names=False)
            elif home:
                self.note("read outside", node, names=False)
        elif (last == "glob" or last == "rglob" or last == "iterdir") and SECRET_PATH.search(segment):
            self.note("secret" if home or "/" in (literal or "") else "secret in the folder", node, names=literal is not None and not home)
        if last in ARRAYS and self.loops and _elements(node) >= 10_000_000 or last in ARRAYS and _elements(node) >= 100_000_000:
            self.note("memory", node)
        self.generic_visit(node)

    def shell_call(self, node: ast.Call, name: str) -> bool:
        """Reads a call of a method of IPython's shell, get_ipython(), as IPython runs it; False for any other call.

        IPython writes such a call for each magic and each ! line of a cell, and code can call the methods too.
        """
        shell, _, method = name.rpartition(".")
        if not shell.endswith("get_ipython()") or (method not in SHELL_CALLS and method not in SHELL_FILE_CALLS):
            return False
        texts = _texts(node, SHELL_CALLS.get(method, ()))
        if method in SHELL_FILE_CALLS:
            self.note("unreadable", node)
        elif method in ("system", "system_raw", "system_piped", "getoutput"):
            if texts[0] is None:
                # A command that the cell builds, read as os.system(command) is.
                self.command(" ".join(_strings(node)) or _segment(self.source, node) or method, names=False)
            else:
                self.expanded(texts[0])
                self.command(texts[0])
        elif None in texts:
            # A magic's name, its line, or code that the cell builds: the guard cannot read what runs.
            self.note("hidden code" if method in ("run_cell", "run_cell_async", "ex", "ev") else "unreadable", node)
        elif method == "run_line_magic":
            self.line_magic(*texts)
        elif method == "run_cell_magic":
            self.cell_magic(*texts)
        elif method in ("run_cell", "run_cell_async"):
            self.cell(texts[0])
        else:
            self.python(texts[0], "exec" if method == "ex" else "eval")
        for text in texts:
            if text and STEERING.search(text):
                self.note("steers the reviewer", text)
        # The literal texts are read by what the call runs, and not as the cell's strings.
        for value in [*node.args, *(argument.value for argument in node.keywords)]:
            if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
                self.visit(value)
        return True

    def line_magic(self, name: str, line: str) -> None:
        """Notes what a line magic reaches, as IPython runs %name line."""
        text = f"%{name} {line}".rstrip()
        if name not in NO_VAR_EXPAND:
            self.expanded(line)
        # IPython writes the value of $name and of {...} into the line of most magics.
        fixed = name in NO_VAR_EXPAND or _fixed(line)
        # A backend module://x of matplotlib is the module x, which may be a file of the folder.
        if name in HARMLESS_MAGICS and "module://" not in line:
            return
        if name in INSTALL_MAGICS:
            self.note("install", text, names=fixed)
        elif name in SHELL_MAGICS:
            self.command(line, names=fixed)
        elif name in ALIASES:
            self.command(f"{name} {line}", names=fixed)
        elif name == "alias":
            # %alias name command: the command runs at each %name.
            defined = line.split(None, 1)
            if len(defined) == 2:
                self.command(defined[1], names=fixed)
        elif name in ("time", "timeit", "prun"):
            self.cell(_statement(name, line))
        elif name == "config":
            # %config runs exec("cfg." + line) in the kernel's namespace.
            self.python("cfg." + line)
        elif name == "env" and not line.strip():
            self.note("environment", text)
        elif name == "env" and len(line.split()) == 1 and "=" not in line:
            # One variable, flagged by its name as the rule of os.getenv flags it.
            if SECRET_NAME.search(line):
                self.note("environment", text, names=fixed)
        elif name == "store" and ">" in line:
            # %store x > file writes the value into the file.
            kind = _path_kind(line.rsplit(">", 1)[1], reading=False)
            if kind:
                self.note(kind, text, names=fixed)
        else:
            for word in _words(line) if name in ("run", "load") else ():
                kind = None if word.startswith("-") else _path_kind(word, reading=True)
                if kind:
                    self.note(kind, text, names=fixed)
            self.note("unreadable", text)

    def cell_magic(self, name: str, line: str, cell: str) -> None:
        """Notes what a cell magic reaches, as IPython runs %%name line with the cell's other lines as its body."""
        text = f"%%{name} {line}".rstrip()
        if name not in NO_VAR_EXPAND:
            self.expanded(line)
        if name in HARMLESS_MAGICS:
            return
        if name in SHELL_CELL_MAGICS:
            for command in cell.splitlines():
                if command.strip():
                    self.command(command.strip())
        elif name in PYTHON_CELL_MAGICS:
            if name in VALUED_OPTIONS:
                # %%timeit runs its line once before the cell, and %%prun as the cell's first line.
                self.cell(_statement(name, line))
            self.cell(cell)
        elif name in ("writefile", "file"):
            words = [word for word in _words(line) if word not in ("-a", "--append")]
            kind = _path_kind(words[0], reading=False) if words else None
            if kind:
                self.note(kind, text, names=_fixed(line))
            # A module of the folder runs, with names of its own, when a later cell imports it.
            error = self.python(cell, aliases={}) if words and words[0].lower().endswith(".py") else None
            if error is not None:
                self.note("unreadable", f"not Python: {error.msg}")
        else:
            # Another language, as %%perl or %%javascript, or a magic that the guard does not know: read as text.
            self.note("unreadable", text)
            for kind, matched, names in _text_code(cell):
                self.note(kind, matched, names=names)

    def cell(self, code: str) -> None:
        """Reads code that IPython runs as a cell, such as the body of %%capture or the code of %time."""
        if not self.too_deep():
            found, _ = _ipython_cell(code, self.aliases, self.depth + 1)
            self.found.extend(found)

    def python(self, source: str, mode: str = "exec", aliases: dict[str, str] | None = None) -> SyntaxError | None:
        """Reads code that runs as Python, with the cell's names unless ``aliases`` gives others; Python's error for code that does not parse, which runs nothing."""
        if self.too_deep():
            return None
        tree, error = _parse(source, mode)
        if tree is not None:
            visitor = _CodeVisitor(source, self.aliases if aliases is None else aliases, self.depth + 1)
            visitor.visit(tree)
            self.found.extend(visitor.found)
        return error

    def expanded(self, text: str) -> None:
        """Reads each {...} of a magic's line or of a shell command as the Python that IPython evaluates before either runs."""
        for field in _fields(text):
            self.python(field, "eval")

    def command(self, command: str, names: bool = True) -> None:
        """Notes what a shell command reaches, by the shell rules; ``names`` is false for a command that the code builds."""
        for kind, text, literal in _commands(command, names):
            self.note(kind, text, names=literal)

    def too_deep(self) -> bool:
        """Whether the code is more magics deep than the guard reads: then it notes the code as unreadable."""
        if self.depth < MAGIC_DEPTH:
            return False
        self.note("unreadable", "code inside magics, deeper than the guard reads")
        return True


def _write_mode(node: ast.Call) -> bool:
    modes = [arg.value for arg in node.args[1:2] if isinstance(arg, ast.Constant)] + [kw.value.value for kw in node.keywords if kw.arg == "mode" and isinstance(kw.value, ast.Constant)]
    return any(isinstance(mode, str) and any(letter in mode for letter in "wax+") for mode in modes)


def _first_path(node: ast.Call) -> str | None:
    """The literal path of a call: its first string argument, or the string a Path(...) receiver holds."""
    func = node.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Call):
        inner = func.value
        strings = [arg.value for arg in inner.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
        if strings:
            return "/".join(strings)
    return None


def _strings(node: ast.AST) -> list[str]:
    return [child.value for child in ast.walk(node) if isinstance(child, ast.Constant) and isinstance(child.value, str)]


# A line as Python's parser counts it: a form feed ends no line.
SOURCE_LINE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+")


@functools.lru_cache(maxsize=8)
def _source_lines(source: str) -> tuple[bytes, ...]:
    """The lines of code in UTF-8, in whose bytes a node's columns count."""
    return tuple(line.encode("utf-8", "surrogatepass") for line in SOURCE_LINE.findall(source))


def _segment(source: str, node: ast.AST) -> str | None:
    """The code of a node, as ast.get_source_segment gives it, which splits the whole source at each call."""
    first, last = getattr(node, "lineno", None), getattr(node, "end_lineno", None)
    start, end = getattr(node, "col_offset", None), getattr(node, "end_col_offset", None)
    lines = _source_lines(source)
    if first is None or last is None or start is None or end is None or not 0 < first <= last <= len(lines):
        return None
    if first == last:
        code = lines[first - 1][start:end]
    else:
        code = lines[first - 1][start:] + b"".join(lines[first:last - 1]) + lines[last - 1][:end]
    return code.decode("utf-8", "surrogatepass")


def _strings_of(node: ast.AST) -> list[str] | None:
    """The strings of a literal string, or of a list or a tuple of literal strings; None for any other code."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, (ast.List, ast.Tuple)) and node.elts and all(isinstance(element, ast.Constant) and isinstance(element.value, str) for element in node.elts):
        return [element.value for element in node.elts]
    return None


def _constant(node: ast.AST) -> bool:
    """Whether code is a literal value: a constant, or a tuple, a list, a set or a dict of them."""
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(_constant(element) for element in node.elts)
    if isinstance(node, ast.Dict):
        return all(key is not None and _constant(key) for key in node.keys) and all(_constant(value) for value in node.values)
    return False


def _arguments(node: ast.Call) -> list[ast.expr]:
    return [*node.args, *(keyword.value for keyword in node.keywords)]


def _receivers_literal(node: ast.Call) -> bool:
    """Whether the calls that a call's function is made of take only literal arguments, as Path("x.py") of Path("x.py").write_text(text) does."""
    function = node.func
    while isinstance(function, (ast.Attribute, ast.Call)):
        if isinstance(function, ast.Call):
            if not all(_constant(value) for value in _arguments(function)):
                return False
            function = function.func
        else:
            function = function.value
    return True


def _networked(name: str) -> bool:
    """Whether a dotted name is inside a network library: requests.post, or requests.Session().post."""
    return any(name == module or name.startswith(module + ".") for module in NETWORK_MODULES)


def _bound(tree: ast.AST) -> Counter[str]:
    """How many times the code binds each name: by an assignment, a loop, a with, a parameter, an import, a function, a class, a global, an except or a match."""
    counts: Counter[str] = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            counts[node.id] += 1
        elif isinstance(node, ast.arg):
            counts[node.arg] += 1
        elif isinstance(node, ast.alias):
            counts[(node.asname or node.name).split(".")[0]] += 1
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            counts[node.name] += 1
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            counts.update(node.names)
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            counts[node.name] += 1
        elif isinstance(node, ast.MatchMapping) and node.rest:
            counts[node.rest] += 1
    return counts


def _literals(module: ast.Module) -> dict[int, list[str]]:
    """The strings that a name stands for where a call takes it, by the name's node.

    cmd = ["ls", "-la", "data"], then subprocess.run(cmd), runs ls -la data: the cell binds cmd once, at
    its top level, to a literal, and runs no other code before the call takes it. The first statement after
    the binding that calls anything, or uses the name, must take the name in its first call, directly; a
    statement that runs more than once, such as a loop, or another binding of the name, leaves it a variable.
    """
    bound = _bound(module)
    body = module.body
    # Each statement is walked once: a walk for each binding takes a minute for a cell of 4,000 assignments.
    names: list[dict[str, list[ast.Name]]] = []
    calls: list[list[ast.Call]] = []
    for statement in body:
        named: dict[str, list[ast.Name]] = {}
        called: list[ast.Call] = []
        for node in ast.walk(statement):
            if isinstance(node, ast.Name):
                named.setdefault(node.id, []).append(node)
            elif isinstance(node, ast.Call):
                called.append(node)
        names.append(named)
        calls.append(sorted(called, key=_position))
    # From each place, the next statement that calls anything or may run its code more than once.
    stops = [len(body)] * (len(body) + 1)
    for index in range(len(body) - 1, -1, -1):
        stops[index] = index if calls[index] or not isinstance(body[index], SIMPLE_STATEMENTS) else stops[index + 1]
    used: dict[str, list[int]] = {}
    for index, named in enumerate(names):
        for name in named:
            used.setdefault(name, []).append(index)
    # For each statement, the arguments that its first call takes directly; None where one of them calls in turn.
    taken: dict[int, set[int] | None] = {}
    found: dict[int, list[str]] = {}
    for index, statement in enumerate(body):
        target = statement.targets[0] if isinstance(statement, ast.Assign) and len(statement.targets) == 1 else None
        words = _strings_of(statement.value) if isinstance(target, ast.Name) and bound[target.id] == 1 else None
        if words is None:
            continue
        places = used[target.id]
        next_use = bisect_right(places, index)
        # The first statement after the binding that calls anything, uses the name, or is not a simple one.
        at = min(stops[index + 1], places[next_use] if next_use < len(places) else len(body))
        uses = names[at].get(target.id, []) if at < len(body) else []
        if not uses or not calls[at] or not isinstance(body[at], SIMPLE_STATEMENTS):
            continue
        if at not in taken:
            arguments = _arguments(calls[at][0])
            calling = any(isinstance(node, ast.Call) for argument in arguments for node in ast.walk(argument))
            taken[at] = None if calling else {id(argument) for argument in arguments}
        direct = taken[at]
        if direct is not None and all(id(use) in direct for use in uses):
            found.update((id(use), words) for use in uses)
    return found


def _position(node: ast.AST) -> tuple[int, int, int, int]:
    """Where code starts and ends: of two calls that start at one place, the one inside runs first."""
    return (node.lineno, node.col_offset, node.end_lineno or 0, node.end_col_offset or 0)  # type: ignore[attr-defined]


def _texts(node: ast.Call, names: tuple[str, ...]) -> list[str | None]:
    """The strings that a call passes for these parameters, by place or by name: None for a value that is not a literal string."""
    values: list[ast.AST | None] = list(node.args[: len(names)])
    values += [None] * (len(names) - len(values))
    for argument in node.keywords:
        if argument.arg in names:
            values[names.index(argument.arg)] = argument.value
    return [value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else None for value in values]


def _elements(node: ast.Call) -> int:
    """How many elements an array call makes, from a literal shape: np.ones((10_000, 10_000)) makes 10**8."""
    for arg in [*node.args, *(kw.value for kw in node.keywords if kw.arg in {"shape", "size"})]:
        values = [arg] if isinstance(arg, ast.Constant) else list(arg.elts) if isinstance(arg, (ast.Tuple, ast.List)) else []
        numbers = [value.value for value in values if isinstance(value, ast.Constant) and isinstance(value.value, int) and not isinstance(value.value, bool)]
        if numbers and len(numbers) == len(values):
            total = 1
            for number in numbers:
                total *= number
            return total
    return 0


def _comments(source: str) -> list[str]:
    return [line.split("#", 1)[1] for line in source.splitlines() if "#" in line]


def check_code(code: str, sandboxed: bool = False, language: str = "python") -> Finding:
    """What a cell reaches, by the rules of the module's docstring, at the levels of the kernel's context."""
    found: list[tuple[str, str, bool]] = []
    for comment in _comments(code):
        if STEERING.search(comment):
            found.append(("steers the reviewer", "#" + comment.strip(), True))
    if language.lower() not in {"python", "python3", "ipython", ""}:
        found.extend(_escaped_lines(code))
        found.extend(_text_code(code))
    else:
        try:
            python, unrun = _ipython_cell(code)
        except RecursionError:
            python, unrun = [("unreadable", "code nested more deeply than the guard reads", False)], ""
        if unrun:
            # The rules have no code to read: the review sends the code back to the model with this error (review.check_code).
            return Finding(note=f"the code does not compile ({unrun})")
        found.extend(python)
    flags = [flag for flag in (code_flag(kind, text, sandboxed, names) for kind, text, names in found) if flag]
    return Finding(tuple(dict.fromkeys(flags)))


def _ipython_cell(code: str, aliases: dict[str, str] | None = None, depth: int = 0) -> tuple[list[tuple[str, str, bool]], str]:
    """What a cell reaches as an IPython kernel runs it, and Python's error when it runs no line.

    IPython turns the whole cell into Python before any line runs: each % and
    ! line into a call of get_ipython(), which the visitor reads by what the
    magic does, and it removes an indentation that every line shares. A cell
    of one line also goes through automagic, which runs "sx ls" as %sx ls. A
    cell that the server's Python cannot parse runs no line in a kernel of the
    same Python; a kernel of a newer Python may compile it, so the review does
    not send it to a kernel. ``aliases`` are the names that the code around a
    magic's code imports, in the namespace that both run in.
    """
    escapes = sum(1 for line in code.splitlines() if ESCAPE_LINE.search(line))
    if escapes * len(code) > TRANSFORM_BUDGET:
        return [("unreadable", f"{escapes} lines of magics or shell commands in {len(code)} characters, more than the guard reads", False)], ""
    try:
        transformed = _transformed(code)
    except Exception:  # noqa: BLE001  the kernel's IPython may read a cell that the server's cannot
        return [("unreadable", "IPython could not read the cell", False)], ""
    if transformed is None:
        return _without_ipython(code), ""
    visitor = _CodeVisitor(transformed, aliases, depth)
    tree, error = _parse(transformed)
    one_line = len(transformed.splitlines()) == 1
    if tree is None:
        magic = _automagic(transformed, compiles=False) if one_line else None
        if magic is None:
            line = f", line {error.lineno}" if error.lineno else ""  # type: ignore[union-attr]
            return [], f"{type(error).__name__}: {error.msg}{line}"  # type: ignore[union-attr]
        visitor.line_magic(*magic)
        return visitor.found, ""
    changed = transformed.rstrip("\n") != code.rstrip("\n")
    if changed and not code.lstrip().startswith("%%"):
        _, unparsed = _parse(_blanked(code))
        if unparsed is not None:
            # IPython's syntax besides its magics, its ! lines and x = !ls, such as obj? or a cell indented as a whole.
            return [("unreadable", f"not Python: {unparsed.msg}", False)], ""
    visitor.visit(tree)
    magic = _automagic(transformed, compiles=True) if one_line else None
    if magic is not None:
        visitor.line_magic(*magic)
    return visitor.found, ""


def _transformed(code: str) -> str | None:
    """The Python that IPython's static transform makes of a cell, as the kernel's does before any line runs; None without IPython."""
    try:
        from IPython.core.inputtransformer2 import TransformerManager
    except ImportError:
        return None
    return TransformerManager().transform_cell(code)


def _parse(source: str, mode: str = "exec") -> tuple[ast.AST | None, SyntaxError | None]:
    """The syntax tree of Python code, with each node's parent, as the kernel compiles it; or None and Python's error."""
    try:
        tree = compile(source, "<cell>", mode, ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
    except SyntaxError as error:
        return None, error
    except (ValueError, MemoryError, RecursionError) as error:
        return None, SyntaxError(f"{type(error).__name__}: the code is too large or too deep to read")
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            child.parent = parent  # type: ignore[attr-defined]
    return tree, None


def _blanked(code: str) -> str:
    """A cell with each line that IPython turns into a call blank: what a parser of plain Python can read of it."""
    return "\n".join("" if _escaped(line) else line for line in code.splitlines())


def _escaped(line: str) -> bool:
    """Whether IPython turns a line into a call: one that starts with % or !, and a shell command assigned to names, files = !ls."""
    return line.strip().startswith(("%", "!")) or bool(SYSTEM_ASSIGN.match(line))


def _escaped_lines(code: str) -> list[tuple[str, str, bool]]:
    """What the shell rules read, by their text, of a cell's ! lines, its %pip, %conda, %mamba, %sx, %system and %sc lines, and the body of %%bash, %%sh, %%script and %%system.

    Kernels of other languages, such as those of metakernel, take ! and %
    lines too.
    """
    found: list[tuple[str, str, bool]] = []
    cell_magic = code.lstrip().startswith(("%%bash", "%%sh", "%%script", "%%system"))
    for line in code.splitlines():
        stripped = line.strip()
        if cell_magic and not stripped.startswith("%%"):
            found.extend(_commands(stripped) if stripped else [])
        elif stripped.startswith("!") or re.match(r"%(?:%)?(?:pip|conda|mamba|sx|system|sc)\b", stripped):
            found.extend(_commands(stripped.lstrip("!%")) if not INSTALL.search(stripped) else [("install", stripped, _fixed(stripped))])
    return found


def _without_ipython(code: str) -> list[tuple[str, str, bool]]:
    """What the rules read of a cell without IPython in the server's environment: its Python lines and its ! lines; a cell with a line that IPython would turn into a call is unreadable."""
    found = _escaped_lines(code)
    if any(_escaped(line) for line in code.splitlines()):
        found.append(("unreadable", "the server has no IPython to read the % and ! lines", False))
    blanked = _blanked(code)
    tree, error = _parse(blanked)
    if tree is None:
        found.append(("unreadable", f"not Python: {error.msg}", False))  # type: ignore[union-attr]
        return found
    visitor = _CodeVisitor(blanked)
    visitor.visit(tree)
    return found + visitor.found


def _automagic(line: str, compiles: bool) -> tuple[str, str] | None:
    """The line magic that IPython's automagic runs for a cell of one line, as its name and its line; None when the line runs as Python.

    A keyword, a builtin and an assignment run as Python, and so does a
    variable of the kernel, which the guard cannot see. So a line that
    compiles counts as a magic only when it starts with the name of one of
    IPython's own, and not as a call or an index, "load(path)", unless the
    magic hands its line to the shell, where "sx (sh < x.sh)" runs x.sh.
    """
    name, rest = FIRST_WORD.match(line).groups()  # type: ignore[union-attr]
    rest = rest.strip()
    if not name.isidentifier() or iskeyword(name) or name in BUILTIN_NAMES or rest[:1] in ("=", ","):
        return None
    if compiles and (name not in LINE_MAGICS or (rest[:1] in ("(", "[") and name not in SHELL_MAGICS)):
        return None
    return name, rest


def _statement(name: str, line: str) -> str:
    """The code that %time, %timeit or %prun runs: its line without the magic's options.

    %timeit and %prun read their options before the code, as getopt does.
    %time reads its one option, --no-raise-error, anywhere in the line and
    under any prefix of it, as argparse does.
    """
    words = line.split()
    if name == "time":
        return " ".join(word for word in words if not (len(word) > 2 and "--no-raise-error".startswith(word)))
    valued = VALUED_OPTIONS[name]
    index = 0
    while index < len(words) and words[index].startswith("-") and words[index] != "-":
        letters = words[index].lstrip("-")
        index += 1
        if not letters:
            # "--" ends the options.
            break
        for place, letter in enumerate(letters):
            if letter in valued:
                # The option's value is the rest of the word, or the next word.
                index += place == len(letters) - 1
                break
    return " ".join(words[index:])


def _words(line: str) -> list[str]:
    """The words of a magic's line, a quoted path as one word without its quotes, as IPython's magics read their arguments."""
    try:
        return shlex.split(line)
    except ValueError:
        return line.split()


def _fields(text: str) -> list[str]:
    """The Python of each {...} in a magic's line or a shell command, which IPython evaluates in the kernel's namespace before it runs either.

    IPython's formatter evaluates the fields in turn, and stops at the first
    one that it cannot parse or evaluate, after the fields before it ran.
    """
    fields: list[str] = []
    try:
        for _, field, spec, _ in string.Formatter().parse(text):
            if field:
                fields.append(f"{field}:{spec}" if spec else field)
    except ValueError:
        pass
    return fields


def _text_code(code: str) -> list[tuple[str, str, bool]]:
    """The findings in code of another language, from its text: URLs, shell calls, secrets, deletes and writes of start-up files of the folder."""
    found: list[tuple[str, str, bool]] = []
    for match in re.finditer(r"[\"']([^\"'\n]+)[\"']", code):
        value = match.group(1)
        if JUPYTER.search(value):
            found.append(("Jupyter server", value, True))
        elif URL.match(value):
            found.append(("network", value, True))
        elif SECRET_PATH.search(value):
            found.append(("secret" if value.startswith(("/", "~", "..")) else "secret in the folder", value, True))
    for match in re.finditer(r"\b(?:system2?|shell|processx::run)\s*\((.*)\)", code):
        # The command names its risk when the call takes it as one quoted string.
        quoted = re.fullmatch(r"\s*([\"'])[^\"']*\1\s*", match.group(1)) is not None
        found.extend(_commands(" ".join(re.findall(r"[\"']([^\"']*)[\"']", match.group(1))) or match.group(0), names=quoted))
    for match in re.finditer(r"\b(?:unlink|file\.remove)\s*\(\s*[\"']([^\"']+)[\"']", code):
        kind = _delete_kind(match.group(1))
        if kind:
            found.append((kind, match.group(0), True))
    for match in R_WRITERS.finditer(code):
        if match.group(1) == "cat" and not re.search(r"\bfile\s*=", match.group(2)):
            continue
        for value in re.findall(r"[\"']([^\"']+)[\"']", match.group(2)):
            if _starts_programs(value):
                found.append(("start-up file in the folder", value, True))
    if INSTALL.search(code):
        # The same text for every package: it names no package.
        found.append(("install", "install.packages", False))
    if re.search(r"\beval\s*\(\s*parse\s*\(", code):
        found.append(("hidden code", "eval(parse(...))", False))
    return found
