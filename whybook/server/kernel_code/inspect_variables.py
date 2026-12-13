"""List the user's variables with what the Variables and Contents sections show.

The frontend bundle holds the text of this file (scripts/embed-kernel-code.mjs)
and runs it in the kernel, preferably in a subshell, so it must not import the
whybook package. It uses narwhals for data frames and series, and skips them
when narwhals is not installed. The result goes out as display data with a
MIME type that output areas do not render.

``args["known"]`` maps variable names to the fingerprint the frontend already
holds. A frame whose fingerprint has not changed is sent as a stub, which keeps
a 4 812-column panel from being summarised again after every cell.
"""


def _whybook_inspect_variables(args):
    import datetime
    import importlib.machinery
    import importlib.metadata
    import importlib.util
    import math
    import numbers
    import os
    import random
    import re
    import sys
    import types

    from IPython import get_ipython
    from IPython.display import display

    def installed(name):
        """The module ``name``: from sys.modules, else imported as installed.

        The kernel finds modules in the working folder before the installed
        ones, and the notebook's folder can come from someone else. When the
        folder holds a module of that name, the import runs with the folder
        off sys.path; only then, since a cell that runs in the main shell at
        the same time imports from the folder too.
        """
        top = name.partition(".")[0]
        folder = os.path.realpath(os.getcwd())
        here = [entry for entry in sys.path if isinstance(entry, str) and os.path.realpath(entry) == folder]
        if top in sys.modules or not here or importlib.machinery.PathFinder.find_spec(top, here) is None:
            return importlib.import_module(name)
        kept = sys.path[:]
        sys.path[:] = [entry for entry in kept if entry not in here]
        try:
            return importlib.import_module(name)
        finally:
            sys.path[:] = kept

    try:
        nw = installed("narwhals")
    except ImportError:
        nw = None

    known = args.get("known") or {}
    max_columns = args.get("max_columns", 20000)
    # Above this many values, distinct counts and ranges are skipped.
    detail_limit = args.get("detail_limit", 20_000_000)

    skipped_types = (types.ModuleType, types.FunctionType, types.BuiltinFunctionType, types.MethodType, type)
    packages_to_report = (
        ("pandas", "pandas"),
        ("polars", "polars"),
        ("pyarrow", "pyarrow"),
        ("narwhals", "narwhals"),
        ("numpy", "numpy"),
        ("scipy", "scipy"),
        ("statsmodels", "statsmodels"),
        ("sklearn", "scikit-learn"),
        ("pingouin", "pingouin"),
        ("matplotlib", "matplotlib"),
        ("seaborn", "seaborn"),
        ("altair", "altair"),
        ("plotly", "plotly"),
        ("whybook", "whybook"),
    )
    cwd = os.path.realpath(os.getcwd())

    # A key, a token or a password in a variable is listed with its length and
    # "secret": true, never its text: the view keeps the listing in the
    # notebook and sends it with every request to a model. The server, this
    # file, analyze_cells.py and the view hold the same rule (privacy.py says
    # it in full, tests/data/secret_names.json holds its cases): only a string
    # is a secret, when a part of its name says so, as the "token" of HF_TOKEN,
    # or its text holds a known prefix of a key or a long run of letters and digits.
    secret_words = {"token", "secret", "secrets", "password", "passwords", "passwd", "pwd", "credential", "credentials", "bearer", "apikey", "auth"}
    secret_endings = ("token", "secret", "password", "passwd", "apikey")
    secret_pairs = {("api", "key"), ("access", "key"), ("private", "key"), ("secret", "key")}
    secret_prefix = re.compile(
        r"(?<![A-Za-z0-9])(?:sk-|sk_live_|sk_test_|hf_|ghp_|gho_|ghu_|ghs_|ghr_|github_pat_|glpat-|xox[abpr]-|xapp-"
        r"|AKIA|ASIA|AIza|ya29\.|eyJ|npm_|pypi-)[A-Za-z0-9_.=-]{16,}"
    )
    name_parts = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
    long_run = re.compile(r"[A-Za-z0-9]{20,}")
    # A password in a URL, as a connection string holds it, and a query parameter named as a secret.
    url_password = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s/?#@:]*:[^\s/?#@]+@")
    query_name = re.compile(r"[?&]([A-Za-z0-9_.-]+)=[^&#\s]")

    def secret_name(name):
        parts = [part.lower() for part in name_parts.findall(name)]
        if any(part in secret_words or part.endswith(secret_endings) for part in parts):
            return True
        return any(pair in secret_pairs for pair in zip(parts, parts[1:]))

    def secret_string(name, text):
        if secret_name(name):
            return True
        # The text of a string of up to 10,000 characters: a longer one is listed by its length alone.
        if len(text) > 10_000:
            return False
        if secret_prefix.search(text) or url_password.search(text):
            return True
        if any(secret_name(key) for key in query_name.findall(text)):
            return True
        return any(
            len(run) >= 32 or (re.search("[A-Z]", run) and re.search("[a-z]", run) and re.search("[0-9]", run))
            for run in long_run.findall(text)
        )

    # A date inside sample IDs, such as 180513 in TSH-PL180513004, can mark the
    # batch that processed the samples (design iteration 1.170). The listing
    # gives where the date sits and how many values it has, and never an ID or
    # a code: the view sends the listing with every request to a model.
    # whybook/design.py finds the date by the same rule, and
    # tests/data/id_codes.json holds the cases that both pass.
    id_run = re.compile(r"\d+")
    id_letters = re.compile(r"[A-Za-z]+")
    id_six_digits = re.compile(r"\d{6}")
    # The most IDs that the listing reads in a frame, and in a sequence, which
    # it reads again at each listing: 100,000 IDs with a date add about 210 ms.
    id_limit = 100_000
    id_sequence_limit = 20_000
    id_most_codes = 50
    # Of more IDs than twice this, a sample is read first, since most IDs hold
    # no date: 100,000 IDs without one then add about 20 ms in place of 200.
    id_sample = 1_000

    # Columns whose values repeat over the rows, as a donor repeats over its
    # mice and a patient over the weeks of a long table (design iteration
    # 1.172): how many rows each value holds, the other columns that stay the
    # same within each value, and those that with it name each row once. The
    # listing gives counts and column labels, and never a value. A column
    # counts when its name says that it names a unit, as MouseID and
    # id.exposure do and household_size does not, or when it holds
    # categories; the server's rule (questions/units.py) holds the same words.
    unit_words = {
        "subject", "subj", "patient", "participant", "person", "individual", "respondent", "donor", "mouse",
        "animal", "rat", "fetus", "foetus", "embryo", "infant", "child", "baby", "worker", "employee",
        "student", "pupil", "user", "customer", "client", "household", "family", "litter", "dam", "cage",
        "sample", "specimen",
    }
    unit_labels_words = {"key", "code", "name", "label"}
    unit_parts = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
    # The most columns that the listing reads as units in a frame, the most
    # labels it gives for each, and the largest frame that it reads them in.
    unit_most = 4
    unit_labels = 50
    unit_rows = 200_000
    unit_cells = 2_000_000

    def unit_named(label):
        """Whether a column's name says that it names a unit: MouseID, fetus, id.exposure, Sample Name; not household_size."""
        found = [part.lower() for part in unit_parts.findall(str(label)) if not part.isdigit()]
        if "id" in found or "ids" in found:
            return True
        return bool(found) and all(part in unit_words or part in unit_labels_words for part in found) and any(part in unit_words for part in found)

    def frame_units(native, labels, columns, rows):
        """The columns of a pandas frame whose values repeat over its rows, with how the other columns go with them; [] for none."""
        np = installed("numpy")
        pd = installed("pandas")
        named, others = [], []
        for at, column in enumerate(columns):
            unique = column.get("unique")
            present = rows - column.get("missing", 0)
            # A value on two rows or more: at most nine values for every ten rows.
            if unique is None or unique < 3 or 10 * unique > 9 * present:
                continue
            tag = column.get("tag")
            if unit_named(labels[at]) and tag in ("id", "cat", "ord", "text", "int", "num"):
                named.append(at)
            elif tag in ("cat", "ord", "text"):
                others.append(at)
        # Of the columns of categories, those of more values first: a unit has more values than the groups it sits in.
        others.sort(key=lambda at: -columns[at]["unique"])
        codes = {}

        def codes_of(at):
            if at not in codes:
                try:
                    codes[at] = pd.factorize(native.iloc[:, at], use_na_sentinel=True)[0]
                except TypeError:  # unhashable values, such as lists
                    codes[at] = None
            return codes[at]

        found = []
        for at in (named + others)[:unit_most]:
            if columns[at].get("tag") == "num":
                values = native.iloc[:, at].dropna()
                # A number names units only when it is whole: MouseID reads as 1.0 in a column with a missing value.
                if not bool((values % 1 == 0).all()):
                    continue
            unit = codes_of(at)
            if unit is None:
                continue
            present = unit >= 0
            held = unit[present]
            sizes = np.bincount(held)
            sizes = sizes[sizes > 0]
            if len(sizes) < 3 or sizes.max() < 2:
                continue
            order = np.argsort(held, kind="stable")
            same = held[order][1:] == held[order][:-1]
            fixed, over = [], []
            for other, column in enumerate(columns):
                unique = column.get("unique")
                if other == at or unique is None or unique < 2:
                    continue
                if unique <= len(sizes) and len(fixed) < unit_labels:
                    values = codes_of(other)
                    if values is not None:
                        ordered = values[present][order]
                        if not np.any((ordered[1:] != ordered[:-1]) & same):
                            fixed.append(str(labels[other]))
                            continue
                # A column of levels that repeat too, and with the unit name each row once: the weeks of a patient.
                if column.get("tag") != "num" and unique >= sizes.max() and 2 * unique <= rows and len(over) < unit_labels:
                    values = codes_of(other)
                    if values is not None:
                        pairs = held.astype(np.int64) * (int(values.max()) + 2) + values[present] + 1
                        if np.unique(pairs).size == pairs.size:
                            over.append(str(labels[other]))
            # A column of categories that no other column stays the same within is a group, as a tissue is, more than a unit.
            if not fixed and at not in named:
                continue
            found.append(
                {
                    "column": str(labels[at]),
                    "units": int(len(sizes)),
                    "rows": [int(sizes.min()), clean(float(np.median(sizes))), int(sizes.max())],
                    "missing": int((~present).sum()),
                    "fixed": fixed,
                    "over": over,
                }
            )
        return found

    def id_is_date(text, digits):
        try:
            if digits == 8:
                year = int(text[:4])
                if not 1900 <= year <= 2099:
                    return False
                datetime.date(year, int(text[4:6]), int(text[6:8]))
            else:
                datetime.date(2000 + int(text[:2]), int(text[2:4]), int(text[4:6]))
        except ValueError:
            return False
        return True

    def id_date(texts, fewest):
        """Where a date sits in most of the IDs, as (the IDs that hold it, their codes, the listing's field, the form); None without one.

        The IDs of one form, with punctuation as it is, any run of letters and
        any run of digits, hold at least half of the texts: CTRL_180513_01
        and CASE_180601_02 are of one form, and BC_Lung_ND1 is of another. In
        one run of digits of that form, the first 8 digits of every ID read
        as YYYYMMDD, or the first 6 as YYMMDD, and the date is only a part of
        the ID: 180513 of TSH-PL180513004, but not a column of dates written
        as 20180513.
        """
        if not fewest <= len(texts) <= id_limit or not any(id_six_digits.search(text) for text in texts[:200]):
            return None
        if len(texts) > 2 * id_sample:
            # Every form of the sample counts, since the form of half of the
            # IDs can hold less than half of the sample.
            forms = {}
            for text in random.Random(0).sample(texts, id_sample):
                forms.setdefault(id_letters.sub("A", id_run.sub("#", text)), []).append(text)
            if not any(id_where(held, shape, False) for shape, held in forms.items()):
                return None
        shapes = [id_letters.sub("A", id_run.sub("#", text)) for text in texts]
        counted = {}
        for shape in shapes:
            counted[shape] = counted.get(shape, 0) + 1
        shape = max(counted, key=counted.get)
        if counted[shape] < fewest or counted[shape] * 2 < len(texts):
            return None
        held = [text for text, form in zip(texts, shapes) if form == shape]
        found = id_where(held, shape, True)
        if found is None:
            return None
        run, name, digits, codes = found
        field = {"format": name, "digits": digits, "run": run, "codes": len(set(codes)), "ids": len(held), "of": len(texts)}
        return held, codes, field, (shape, run, digits)

    def id_where(held, shape, whole):
        """The first run of digits of IDs of one form whose first 8 or 6 digits read as a date in every ID, as (the run, the format, its digits, the codes); None without one.

        Of a sample (``whole`` False), the run may hold only the date, as
        180513, while the run of the whole IDs holds the date and a serial.
        """
        runs = [id_run.findall(text) for text in held]
        for run in range(shape.count("#")):
            parts = [found[run] for found in runs]
            shortest = min(len(part) for part in parts)
            for name, digits in (("YYYYMMDD", 8), ("YYMMDD", 6)):
                if shortest < digits or (whole and shape == "#" and max(len(part) for part in parts) == digits):
                    continue
                codes = [part[:digits] for part in parts]
                distinct = set(codes)
                if len(distinct) <= id_most_codes and all(id_is_date(code, digits) for code in distinct):
                    return run, name, digits, codes
        return None

    def id_texts(values):
        """The texts of a sequence of IDs, None when an item is no text."""
        texts = []
        # A pandas index of 100,000 texts takes 60 ms to walk, and its list 7 ms.
        for value in values.tolist() if hasattr(values, "tolist") else values:
            if not isinstance(value, str):
                return None
            texts.append(value)
        return texts

    def type_name(value):
        cls = type(value)
        return f"{cls.__module__}.{cls.__qualname__}"

    def clean(value):
        if value is None:
            return None
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return value
        try:
            as_float = float(value)
        except (TypeError, ValueError):
            return str(value)
        if math.isnan(as_float):
            return None
        # Six significant figures: a fixed number of decimals made 1e-7 and 4e-5 read 0.
        # The view formats a number for display (src/model/numbers.ts).
        short = float(f"{as_float:.6g}")
        return int(short) if short.is_integer() and abs(short) < 2**53 else short

    def is_ordered(series):
        # A pandas categorical marked ordered, and a polars Enum.
        try:
            return bool(nw.is_ordered_categorical(series))
        except Exception:
            return False

    def column_tag(label, dtype, n_unique, rows, ordered):
        lowered = str(label).lower()
        if isinstance(dtype, nw.Boolean):
            return "bool"
        if lowered == "id" or lowered.endswith("_id"):
            return "id"
        if dtype.is_integer():
            return "int"
        if dtype.is_numeric():
            return "num"
        if dtype.is_temporal():
            return "date"
        if isinstance(dtype, (nw.String, nw.Categorical, nw.Enum)):
            if ordered:
                return "ord"
            if n_unique is not None and rows and n_unique > 50 and n_unique > 0.5 * rows:
                return "text"
            return "cat"
        return "other"

    def column_kind(tag, n_unique):
        if tag == "bool" or (n_unique == 2 and tag in ("int", "num", "cat", "ord")):
            return "binary"
        return {
            "int": "numeric",
            "num": "numeric",
            "date": "datetime",
            "cat": "categorical",
            "ord": "categorical",
            "id": "id",
            "text": "text",
        }.get(tag, "other")

    def column_key(label):
        """A column's key in its frame when it is not a string, as JSON from which the view and the server write it in code.

        0 for the first column of pd.DataFrame(array), 0.5, True, and a list
        for the tuple that names a column under two headers or more:
        ["pain", "mean"]. None for a string, and for a key that JSON does not
        give back exactly, such as a date.
        """

        def part(value):
            if isinstance(value, bool):
                return value
            if isinstance(value, numbers.Integral):
                return int(value) if abs(int(value)) < 2**53 else None
            if isinstance(value, numbers.Real) and math.isfinite(float(value)):
                return float(value)
            return None

        if isinstance(label, str):
            return None
        if isinstance(label, tuple):
            parts = [item if isinstance(item, str) else part(item) for item in label]
            return parts if parts and None not in parts else None
        return part(label)

    def column_entry(label, dtype, stats):
        """One column of the Contents list, from precomputed statistics."""
        entry = {"label": str(label), "dtype": str(dtype), "missing": stats.get("missing", 0)}
        n_unique = stats.get("unique")
        tag = column_tag(label, dtype, n_unique, stats.get("rows"), stats.get("ordered", False))
        entry["tag"] = tag
        entry["kind"] = column_kind(tag, n_unique)
        if n_unique is not None:
            entry["unique"] = n_unique
        for key in ("min", "max", "levels"):
            if stats.get(key) is not None:
                entry[key] = stats[key]
        if entry["tag"] not in ("int", "num", "date"):
            entry.pop("min", None)
            entry.pop("max", None)
        return entry

    def describe_series(label, series, detailed):
        rows = len(series)
        stats = {"rows": rows, "missing": int(series.null_count()), "ordered": is_ordered(series)}
        if detailed:
            try:
                # n_unique counts a missing value as one more level.
                stats["unique"] = int(series.n_unique()) - (1 if stats["missing"] else 0)
            except Exception:  # unhashable values, such as lists
                pass
            try:
                if series.dtype.is_numeric() or series.dtype.is_temporal():
                    stats["min"], stats["max"] = clean(series.min()), clean(series.max())
            except Exception:
                pass
            if stats.get("unique") is not None and stats["unique"] <= 6:
                stats["levels"] = levels_of(nw.to_native(series), series)
        return column_entry(label, series.dtype, stats)

    def levels_of(native, series):
        try:
            categories = getattr(getattr(native, "cat", None), "categories", None)
            if categories is not None:
                return [str(v) for v in list(categories)][:6]
            return [str(v) for v in sorted(series.drop_nulls().unique().to_list(), key=str)][:6]
        except Exception:
            return None

    def pandas_stats(native, labels, detailed):
        """Column statistics for a pandas frame, with one vectorised call per statistic.

        narwhals builds one expression per column, which takes seconds on a
        frame with thousands of columns.
        """
        np = installed("numpy")
        pd = installed("pandas")

        frame = native[labels]
        rows = len(frame)
        missing = frame.isna().sum()
        stats = {label: {"rows": rows, "missing": int(missing[label])} for label in labels}
        dtypes = frame.dtypes
        for label in labels:
            stats[label]["ordered"] = bool(getattr(dtypes[label], "ordered", False))
        if not detailed:
            return stats
        numeric = [
            label for label in labels
            if pd.api.types.is_numeric_dtype(dtypes[label]) and not pd.api.types.is_bool_dtype(dtypes[label])
        ]
        if numeric:
            values = frame[numeric].to_numpy(dtype=float, na_value=np.nan)
            ordered_values = np.sort(values, axis=0)
            valid = ~np.isnan(ordered_values)
            changes = (np.diff(ordered_values, axis=0) != 0) & valid[1:]
            distinct = changes.sum(axis=0) + valid.any(axis=0)
            with np.errstate(all="ignore"):
                lows = np.nanmin(np.where(valid.any(axis=0), values, 0), axis=0) if rows else []
                highs = np.nanmax(np.where(valid.any(axis=0), values, 0), axis=0) if rows else []
            for index, label in enumerate(numeric):
                stats[label]["unique"] = int(distinct[index])
                if valid[:, index].any():
                    stats[label]["min"] = clean(lows[index])
                    stats[label]["max"] = clean(highs[index])
        for label in labels:
            if label in numeric:
                continue
            series = frame[label]
            try:
                stats[label]["unique"] = int(series.nunique(dropna=True))
            except TypeError:  # unhashable values, such as lists
                continue
            if pd.api.types.is_datetime64_any_dtype(series):
                stats[label]["min"], stats[label]["max"] = clean(series.min()), clean(series.max())
            if stats[label]["unique"] <= 6:
                categories = getattr(getattr(series, "cat", None), "categories", None)
                values = list(categories) if categories is not None else sorted(series.dropna().unique().tolist(), key=str)
                stats[label]["levels"] = [str(v) for v in values][:6]
        return stats

    def narwhals_stats(frame, labels, detailed):
        stats = {}
        for label in labels:
            series = frame.get_column(label)
            entry = {"rows": len(series), "missing": int(series.null_count()), "ordered": is_ordered(series)}
            if detailed:
                try:
                    entry["unique"] = int(series.n_unique()) - (1 if entry["missing"] else 0)
                except Exception:
                    pass
                try:
                    if series.dtype.is_numeric() or series.dtype.is_temporal():
                        entry["min"], entry["max"] = clean(series.min()), clean(series.max())
                except Exception:
                    pass
                if entry.get("unique") is not None and entry["unique"] <= 6:
                    entry["levels"] = levels_of(nw.to_native(series), series)
            stats[label] = entry
        return stats

    def text_of(value):
        """A text of a frame's attrs, cut to 1,000 characters; None for a value that is no text.

        A data file brings the attrs of its frame, as a parquet file does, and
        the view draws these values as texts.
        """
        return value[:1000] if isinstance(value, str) else None

    def frame_metadata(value, columns):
        attrs = getattr(value, "attrs", None)
        meta = attrs.get("whybook") if isinstance(attrs, dict) else None
        if not isinstance(meta, dict):
            return None, None, None
        present = set(map(str, columns))
        groups = []
        for label, names in (meta.get("groups") or {}).items():
            kept = [str(n) for n in names if str(n) in present]
            if kept:
                groups.append({"label": str(label), "columns": kept})
        selection = meta.get("selection")
        parts = {}
        if isinstance(selection, dict):
            for key in ("of", "where"):
                found = text_of(selection.get(key))
                if found is not None:
                    parts[key] = found
        return groups or None, text_of(meta.get("grouped_by")), parts or None

    def missing_counts(value, frame):
        """The missing values of each column, as bytes, over at most 16 million cells at a time."""
        if hasattr(value, "isna") and hasattr(value, "iloc"):
            rows, width = value.shape
            step = max(1, 16_000_000 // max(rows, 1))
            if width <= step:
                return value.isna().to_numpy().sum(axis=0).tobytes()
            return b"".join(value.iloc[:, start : start + step].isna().to_numpy().sum(axis=0).tobytes() for start in range(0, width, step))
        return repr(frame.null_count().row(0)).encode()

    def fingerprint(value, frame, shape):
        """The frame's id, shape, column names, column types and missing counts.

        A column filled or recoded in place leaves the id, the shape and the
        names as they were: its missing count or its type tells the change.
        On 29 September 2026 the fingerprint of the later demo's olink, 318
        rows and 4,813 columns, took 6 ms, where the names alone took 3 ms,
        and that of the home energy readings, 129,058 rows, 5 ms.
        """
        parts = [str(id(value)), str(shape)]
        columns = getattr(value, "columns", None)
        try:
            parts.append(str(hash(tuple(map(str, columns))) if columns is not None else 0))
        except Exception:
            parts.append("0")
        try:
            # The dtype objects themselves: a str() of each takes 84 ms on olink.
            parts.append(str(hash(tuple(value.dtypes))))
        except Exception:
            try:
                parts.append(str(hash(tuple(map(str, frame.schema.values())))))
            except Exception:
                parts.append("0")
        try:
            parts.append(str(hash(missing_counts(value, frame))))
        except Exception:
            parts.append("0")
        return ":".join(parts)

    def describe_frame(name, frame, value):
        rows, n_columns = frame.shape
        labels = list(frame.columns)[:max_columns]
        detailed = rows * len(labels) <= detail_limit
        native = nw.to_native(frame)
        try:
            pd = installed("pandas")
            is_pandas = isinstance(native, pd.DataFrame)
        except ImportError:
            is_pandas = False
        stats = pandas_stats(native, labels, detailed) if is_pandas else narwhals_stats(frame, labels, detailed)
        schema = frame.schema
        columns = []
        for label in labels:
            try:
                columns.append(column_entry(label, schema[label], stats[label]))
            except Exception as error:
                columns.append({"label": str(label), "tag": "other", "kind": "other", "error": repr(error)})
            key = column_key(label)
            if key is not None:
                columns[-1]["key"] = key
        index_code = None
        if detailed and rows <= id_limit:
            # The IDs of the rows: a pandas frame's index, and columns of text of
            # many values. Each ID counts once, since a long table repeats a
            # sample on many rows, and a date of each sample is then no batch.
            if is_pandas and not isinstance(native.index, pd.RangeIndex):
                found = id_date(id_texts(native.index.drop_duplicates()) or [], 10)
                index_code = found[2] if found else None
            texts = [at for at, column in enumerate(columns) if column.get("tag") in ("text", "id", "cat") and column.get("unique", 0) >= 10]
            for at in texts[:10]:
                try:
                    if is_pandas:
                        values = native[labels[at]].dropna().drop_duplicates().tolist()
                    else:
                        values = frame.get_column(labels[at]).drop_nulls().unique(maintain_order=True).to_list()
                except Exception:
                    continue
                found = id_date(id_texts(values) or [], 10)
                if found:
                    columns[at]["id_code"] = found[2]
        repeats = []
        if is_pandas and detailed and rows <= unit_rows and rows * len(labels) <= unit_cells:
            try:
                repeats = frame_units(native, labels, columns, rows)
            except Exception:
                repeats = []
        groups, grouped_by, selection = frame_metadata(value, labels)
        entry = {
            "name": name,
            "label": name,
            "kind": "dataframe",
            "type": type_name(value),
            "rows": rows,
            "n_columns": n_columns,
            "columns": columns,
        }
        if groups:
            entry["groups"] = groups
            entry["grouped_by"] = grouped_by
        if selection:
            entry["selection"] = selection
        if index_code:
            entry["id_code"] = index_code
        if repeats:
            entry["repeats"] = repeats
        return entry

    def describe_model(name, value):
        entry = {"name": name, "label": name, "kind": "model", "type": type_name(value)}
        model = getattr(value, "model", None)
        entry["model_class"] = type(model).__name__ if model is not None else None
        formula = getattr(model, "formula", None)
        if isinstance(formula, str):
            entry["formula"] = formula
        try:
            entry["nobs"] = int(getattr(value, "nobs"))
        except Exception:
            pass
        converged = getattr(value, "converged", None)
        if isinstance(converged, bool):
            entry["converged"] = converged
        try:
            params = value.params
            ci = value.conf_int()
            pvalues = getattr(value, "pvalues", None)
            # A model fitted on arrays keeps its parameters in arrays: its terms take the names that the model gives as many
            # of as it has parameters, a time series model's param_names, else the names of its columns.
            named = hasattr(params, "index")
            if named:
                names = list(params.index)
            else:
                lists = [getattr(model, "param_names", None), getattr(model, "exog_names", None)]
                names = next((list(found) for found in lists if found is not None and len(found) == len(params)), [f"x{i}" for i in range(len(params))])
            terms = []
            for position, term in enumerate(names[:40]):
                row = {"term": str(term), "coef": clean(params[term] if named else params[position])}
                try:
                    bounds = ci.loc[term].iloc if hasattr(ci, "loc") else ci[position]
                    row["lo"] = clean(bounds[0])
                    row["hi"] = clean(bounds[1])
                except Exception:
                    pass
                if pvalues is not None:
                    try:
                        row["p"] = clean(pvalues[term] if hasattr(pvalues, "index") else pvalues[position])
                    except Exception:
                        pass
                terms.append(row)
            entry["terms"] = terms
        except Exception as error:
            entry["error"] = repr(error)
        return entry

    user_modules = []
    for module in list(sys.modules.values()):
        path = getattr(module, "__file__", None)
        if not path or "site-packages" in path:
            continue
        path = os.path.realpath(path)
        if path.startswith(cwd + os.sep) and path.endswith(".py"):
            user_modules.append((module, path))

    def constant_source(name, value):
        for module, path in user_modules:
            namespace = vars(module)
            if name in namespace and type(namespace[name]) is type(value) and namespace[name] == value:
                line = None
                try:
                    with open(path, encoding="utf-8") as handle:
                        for number, text in enumerate(handle, start=1):
                            if re.match(rf"\s*{re.escape(name)}\s*(:[^=]*)?=", text):
                                line = number
                                break
                except OSError:
                    pass
                return {"file": os.path.relpath(path, cwd), "line": line, "module": module.__name__}
        return None

    def describe(name, value):
        type_ = type_name(value)
        shape = getattr(value, "shape", None)
        if nw is not None:
            try:
                wrapped = nw.from_native(value, eager_only=True, allow_series=True)
            except TypeError:
                wrapped = None
            if isinstance(wrapped, nw.DataFrame):
                print_ = fingerprint(value, wrapped, shape)
                if known.get(name) == print_:
                    return {"name": name, "unchanged": True, "fingerprint": print_}
                entry = describe_frame(name, wrapped, value)
                entry["fingerprint"] = print_
                return entry
            if isinstance(wrapped, nw.Series):
                entry = describe_series(name, wrapped, len(wrapped) <= detail_limit)
                entry.update({"name": name, "label": name, "type": type_, "rows": len(wrapped)})
                return entry
        if hasattr(value, "params") and hasattr(value, "conf_int"):
            return describe_model(name, value)
        if isinstance(value, str) and secret_string(name, value):
            return {"name": name, "label": name, "kind": "constant", "type": type_, "secret": True, "length": len(value)}
        if isinstance(value, str):
            is_scalar = len(value) <= 58
        else:
            is_scalar = isinstance(value, (bool, int, float, complex)) or shape == ()
        if is_scalar:
            text = repr(value)
            if len(text) <= 60:
                entry = {"name": name, "label": name, "kind": "constant", "type": type_, "value": text}
                source = constant_source(name, value)
                if source:
                    entry["defined_in"] = source
                return entry
        if isinstance(shape, tuple):
            entry = {
                "name": name,
                "label": name,
                "kind": "array",
                "type": type_,
                "shape": list(shape),
                "dtype": str(getattr(value, "dtype", "")),
            }
        else:
            entry = {"name": name, "label": name, "kind": "other", "type": type_}
            try:
                entry["length"] = len(value)
            except Exception:
                pass
        # A list, a tuple, a set, an index or an array of IDs.
        sequence = isinstance(value, (list, tuple, set, frozenset)) or (isinstance(shape, tuple) and len(shape) == 1)
        found = None
        if sequence:
            try:
                size = shape[0] if isinstance(shape, tuple) else len(value)
                if 5 <= size <= id_sequence_limit:
                    found = id_date(id_texts(value) or [], 5)
            except Exception:
                # An array of unknown length, or whose items cannot be read, still gets its entry.
                found = None
        if found:
            held, codes, entry["id_code"], form = found
            id_lists[name] = (form, set(held), set(codes))
        return entry

    shell = get_ipython()
    hidden = set(getattr(shell, "user_ns_hidden", {}))
    variables = []
    # The sequences of IDs with a date inside: their form, their IDs and their codes, by name.
    id_lists = {}
    # list() takes a snapshot: the main shell may add names while a subshell runs this.
    for name, value in list(shell.user_ns.items()):
        if name.startswith("_") or name in hidden or isinstance(value, skipped_types):
            continue
        try:
            variables.append(describe(name, value))
        except Exception as error:
            variables.append({"name": name, "label": name, "kind": "other", "type": type_name(value), "error": repr(error)})

    # Sequences of IDs of one form that share no ID are the groups that the
    # analysis compares, as healthy_samples and pre_diagnosis_samples are:
    # the largest first, and none that holds every ID of its form.
    entries = {entry["name"]: entry for entry in variables}
    families = {}
    for name, (form, _, _) in id_lists.items():
        families.setdefault(form, []).append(name)
    for names in families.values():
        every = set().union(*(id_lists[name][1] for name in names))
        picked, taken = [], set()
        for name in sorted(names, key=lambda name: -len(id_lists[name][1])):
            held = id_lists[name][1]
            if held != every and held.isdisjoint(taken):
                picked.append(name)
                taken |= held
        if len(picked) < 2 or len(taken) * 2 < len(every):
            continue
        codes = set().union(*(id_lists[name][2] for name in picked))
        for name in picked:
            entries[name]["id_code"].update({"groups": picked, "group_codes": len(codes), "group_ids": len(taken)})

    packages = {}
    for module, distribution in packages_to_report:
        if module in sys.modules or importlib.util.find_spec(module) is not None:
            try:
                packages[module] = importlib.metadata.version(distribution)
            except importlib.metadata.PackageNotFoundError:
                packages[module] = None

    display(
        {
            "application/vnd.whybook.result+json": {
                "variables": variables,
                "packages": packages,
                "python": sys.version.split()[0],
                "cwd": cwd,
            }
        },
        raw=True,
    )
