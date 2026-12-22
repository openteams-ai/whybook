"""Count the rows that go into and come out of each step of a cell, while the cell runs.

The view runs this in each Python kernel after the plot hooks, before the first
cell. A step is a call or an index at the top level of a cell, such as
``samples.merge(diet)`` or ``visits[visits.age > 40]``. An IPython AST
transformer passes each table that a step takes, and the one that it gives, to
a recorder, and the step itself runs in the cell's own frame, as the cell
writes it. No function of a library is named here: narwhals reads the tables,
so a merge of pandas, a join of polars and a function of the notebook go
through the same code.

A step is kept when its rows changed in one of these ways:

- ``none``: no row is left;
- ``lost``: a step on two tables, such as an inner join, lost rows of the first;
- ``repeated``: some rows of the first table are there several times. A step
  that repeats every row as often, such as a melt, is not kept;
- ``unmatched``: a join, such as a left join, kept every row of the first
  table once, and some have no value in any column that it adds;
- ``fewer``: a call on one table gives some of its rows. The view shows it only
  with a decision of that call, such as the default of a call that leaves out
  the rows with a missing value.

An index such as ``visits[visits.age > 40]`` states its condition, so it is
kept only when no row is left. The counts of rows are kept, and no value of a
table.

``shell._whybook_row_counts["cells"]`` holds the steps of each cell's last run,
by the cell's ID, or by its code where the frontend sends no ID, with the code
that ran. ``analyze_cells.py`` reads them there. ``{"uninstall": true}`` removes
the transformer and the counts.

IPython triggers ``pre_run_cell`` for a cell and not for a silent request, as
the view's own programs are, and only the first tree after a ``pre_run_cell`` is
changed. So the statement that ``%timeit`` measures runs as it is written, and
so does the code of a cell under ``%%time``, whose rows are not counted.

The frontend bundle holds the text of this file and runs it in the kernel, so it
must not import the whybook package.
"""


def _whybook_row_counts(args):
    import ast
    import builtins
    import itertools
    import sys
    import threading
    import time

    from IPython import get_ipython
    from IPython.display import display

    result_mime = "application/vnd.whybook.result+json"
    version = 1
    max_passes = 20  # Passes of a loop whose steps are looked at.
    max_compared = 5  # Passes whose rows are compared: a comparison takes longer than a small join.
    max_seconds = 1.0  # Time for the comparisons of one run of a cell.
    max_rows = 5_000_000  # Rows of two tables that are compared.
    exact_rows = 50_000  # Rows of two tables that are compared in full, and not by a sample.
    sample_rows = 5_000  # Rows of a larger table that are followed.
    max_columns = 200  # Columns among which the key of the rows is looked for.
    max_steps = 20  # Steps kept for one cell.
    max_cells = 1_000  # Cells whose steps are kept.

    shell = get_ipython()
    state = getattr(shell, "_whybook_row_counts", None)
    if state is not None and (args.get("uninstall") or state["version"] != version):
        state["remove"]()
        state = None
    if args.get("uninstall") or state is not None:
        display({result_mime: {"version": version, "on": state is not None}}, raw=True)
        return

    def placed(node):
        return {"lineno": node.lineno, "col_offset": node.col_offset, "end_lineno": node.end_lineno, "end_col_offset": node.end_col_offset}

    shared_nodes = (ast.expr_context, ast.operator, ast.unaryop, ast.cmpop, ast.boolop)

    def copied(node):
        """A copy of code, without what others set on its nodes.

        Python makes one Load for all code, and the traceback of a cell sets
        its ``parent``: copy.deepcopy would copy the whole file of the error.
        """
        if isinstance(node, list):
            return [copied(item) for item in node]
        if not isinstance(node, ast.AST) or isinstance(node, shared_nodes):
            return node
        fields = {name: copied(value) for name, value in ast.iter_fields(node)}
        return ast.copy_location(type(node)(**fields), node)

    class Steps(ast.NodeTransformer):
        """Passes the operands and the result of each step of a cell to the recorder called ``name``.

        Each change leaves a tree that runs as the cell does, so one that
        stops halfway does no harm.
        """

        def __init__(self, name):
            self.name, self.steps, self.loops = name, [], 0
            # The operands that wait for their step where a node runs: the
            # recorder's list is that long. ``frames`` names those of the step around it.
            self.depth, self.frames = 0, []

        def leave(self, node):
            return node

        # The call of a function is a step, and the calls in its body are not.
        # An annotation is code that may be kept as text.
        visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = visit_Lambda = leave
        visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = visit_TypeAlias = leave

        def visit_AnnAssign(self, node):
            if node.value is not None:
                node.value = self.visit(node.value)
            return node

        def visit_Expr(self, node):
            # A value that is shown or thrown away is no step. pandas counts the
            # references of df["a"] in df["a"].fillna(0, inplace=True) to warn
            # that df does not change, so the recorder must not hold df["a"].
            if isinstance(node.value, (ast.Call, ast.Subscript)):
                self.generic_visit(node.value)
                return node
            return self.generic_visit(node)

        def loop(self, node):
            """After its first passes, a loop runs its body as it is written: calls of the recorder are slow in a tight loop."""
            plain, first = copied(node.body), node.body[0]
            self.loops += 1
            self.generic_visit(node)
            self.loops -= 1
            place, number = placed(first), len(self.steps)
            self.steps.append(None)
            counted = ast.Expr(self.hook("count", first, number), **place)
            # if recorder.first[number]: the first passes; else: the body as it is written
            first_passes = ast.Attribute(ast.Name(self.name, ast.Load(), **place), "first", ast.Load(), **place)
            test = ast.Subscript(first_passes, ast.Constant(number, **place), ast.Load(), **place)
            node.body = [ast.If(test, [counted, *node.body], plain, **place)]
            return node

        visit_For = visit_AsyncFor = visit_While = loop

        def hook(self, method, at, *numbers):
            """A call of a method of the recorder, at the place of a node, so that a traceback marks the code of the cell."""
            place = placed(at)
            func = ast.Attribute(ast.Name(self.name, ast.Load(), **place), method, ast.Load(), **place)
            return ast.Call(func, [ast.Constant(number, **place) for number in numbers], [], **place)

        def operand(self, node):
            if isinstance(node, ast.Starred):
                node.value = self.operand(node.value)
                return node
            frame = node.id if isinstance(node, ast.Name) else None
            node = self.visit(node)
            if isinstance(node, (ast.Constant, ast.Compare, ast.JoinedStr, ast.Lambda)):
                # No table.
                return node
            call = self.hook("take", node, self.depth)
            call.args.append(node)
            self.frames.append(frame)
            self.depth += 1
            return call

        def step(self, node, holders, index=False):
            """Pass the operands of a step, each a field of an object or an item of a list, and its result."""
            around, start = self.frames, self.depth
            self.frames = []
            for holder, key in holders:
                if isinstance(holder, list):
                    holder[key] = self.operand(holder[key])
                else:
                    setattr(holder, key, self.operand(getattr(holder, key)))
            if index:
                node.slice = self.visit(node.slice)
            frames, self.frames, self.depth = self.frames, around, start
            if not frames:
                return node
            self.steps.append({"end": [node.end_lineno, node.end_col_offset], "frames": frames, "loop": self.loops > 0, "index": index})
            call = self.hook("give", node, len(self.steps) - 1, start)
            call.args.append(node)
            return call

        def visit_Call(self, node):
            holders = []
            if isinstance(node.func, ast.Attribute):
                holders.append((node.func, "value"))
            else:
                node.func = self.visit(node.func)
            holders += [(node.args, place) for place in range(len(node.args))]
            holders += [(keyword, "value") for keyword in node.keywords]
            return self.step(node, holders)

        def visit_Subscript(self, node):
            if not isinstance(node.ctx, ast.Load):
                return self.generic_visit(node)
            # df.loc[rows] picks rows of df.
            owner = node.value if isinstance(node.value, ast.Attribute) else node
            return self.step(node, [(owner, "value")], index=True)

    def has_rows(value):
        """Whether a value is a table, a column or an array in memory, from its type alone."""
        if not hasattr(type(value), "shape"):
            return False
        numpy = sys.modules.get("numpy")
        if numpy is not None and isinstance(value, numpy.ndarray):
            return True
        from narwhals.dependencies import is_into_dataframe, is_into_series

        return bool(is_into_dataframe(value) or is_into_series(value))

    def table(value):
        """A data frame as narwhals reads it; None for anything else, and for a frame that names two columns alike."""
        if not hasattr(type(value), "columns"):
            return None
        import narwhals

        try:
            frame = narwhals.from_native(value, eager_only=True)
            return frame if frame.schema else None
        except Exception:
            return None

    def shared(before, after):
        kinds = dict(after.schema)
        return [name for name, kind in before.schema.items() if isinstance(name, str) and kinds.get(name) == kind]

    def fate(before, after):
        """What became of the rows of ``before``, and whether each row of ``after`` is one of them.

        It counts the rows that were followed, are gone and are repeated, and
        the fewest and most copies. A summary by group keeps one column of the
        table, which does not tell its rows apart, so its rows are other rows.
        """
        import narwhals as nw

        names = shared(before, after)
        head, values = before.select(names[:max_columns]).head(sample_rows), {}
        for name in head.columns:
            try:
                values[name] = head.get_column(name).n_unique()
            except Exception:
                # A column of lists, whose values cannot be compared.
                continue
        if not values or not len(before):
            return None
        # The columns with the most values, until they tell the rows apart.
        head, key = head.select(list(values)), []
        told = len(head.unique())
        for name in sorted(values, key=lambda name: -values[name]):
            key.append(name)
            if len(head.select(key).unique()) == told or len(key) == 8:
                break
        old, new = before.select(key), after.select(key)

        def tally(picked=None):
            """How often each different row is in both tables, or each row that equals a picked one."""
            pair = (old, new) if picked is None else [frame.join(picked, on=key, how="inner") for frame in (old, new)]
            marked = [frame.with_columns(nw.lit(1 - out).alias("_in"), nw.lit(out).alias("_out")) for out, frame in enumerate(pair)]
            groups = nw.concat(marked).group_by(key, drop_null_keys=False).agg(nw.col("_in").sum(), nw.col("_out").sum())
            return groups["_in"].to_numpy(), groups["_out"].to_numpy()

        def pick(frame):
            return frame.sample(min(sample_rows, len(frame)), seed=0).unique()

        large = len(old) + len(new) > exact_rows and len(old) > sample_rows
        was, now = tally(pick(old) if large else None)
        followed, gone = int(was.sum()), int((was - now).clip(min=0).sum())
        if large and gone == followed:
            # None of the picked rows is left. The step may have kept a few of many, so follow the rows that it gave.
            was, now = tally(pick(new))
            followed, gone = len(old), len(old) - int(was.clip(max=now).sum())
        if gone == followed:
            # No row is as it was: the step changed the values.
            return None
        several = (was > 0) & (now > was)
        times = now[several] / was[several]
        found = {"followed": followed, "gone": gone, "repeated": int(was[several].sum())}
        if len(times):
            found = {**found, "fewest": int(times.min()), "most": int(times.max())}
        apart = told == len(head) or len(names) == len(before.columns)
        return found, apart and not now[was == 0].any()

    def unmatched(tables, after):
        """The columns that a join adds to the first table, and the rows without a value in any of them."""
        # A column of both tables comes back under other names, such as k_x and k_y.
        added = [name for name in after.columns if name not in tables[0].columns and any(name in frame.columns for frame in tables[1:])]
        empty = None
        for name in added:
            missing = after.get_column(name).is_null()
            empty = missing if empty is None else empty & missing
            if not empty.any():
                return len(added), 0
        return len(added), 0 if empty is None else int(empty.sum())

    class Recorder:
        """What the changed code of one run of a cell calls."""

        def __init__(self):
            self.steps, self.kinds, self.found = [], {}, {}
            self.taken, self.spent = [], 0.0
            # The passes of each loop and the runs of each step, by number, and whether a loop is in its first passes.
            self.passes, self.first = [], []

        def count(self, number):
            self.passes[number] += 1
            self.first[number] = self.passes[number] < max_passes

        def take(self, place, value):
            # An operand of a step that raised may still be there.
            taken = self.taken
            del taken[place:]
            taken.append(value)
            return value

        def give(self, step, start, value):
            if self.counts(value) and self.open(step) and self.spent < max_seconds:
                begun = time.perf_counter()
                try:
                    self.look(step, self.taken[start:], value)
                except Exception as error:
                    # The cell goes on whatever happens here.
                    state["error"] = f"{type(error).__name__}: {error}"
                self.spent += time.perf_counter() - begun
            del self.taken[start:]
            return value

        def open(self, step):
            """Whether a step has nothing to show yet. After a pass of a loop with fewer rows, one with none counts more."""
            return step not in self.found or self.found[step]["kind"] == "fewer"

        def counts(self, value):
            kind = type(value)
            known = self.kinds.get(kind)
            if known is None:
                try:
                    known = has_rows(value)
                except Exception:
                    known = False
                self.kinds[kind] = known
            return known

        def rows(self, value):
            """The rows of a table, a column or an array; None for anything else."""
            shape = value.shape if self.counts(value) else ()
            return shape[0] if shape and isinstance(shape[0], int) else None

        def look(self, step, taken, value):
            given = self.rows(value)
            self.count(step)
            if given and step in self.found:
                return
            sources, sizes, frames = [], [], []
            for held, frame in zip(taken, self.steps[step]["frames"]):
                # The tables of a list count one by one.
                listed = type(held) in (list, tuple)
                if listed and (not held or self.rows(held[0]) is None):
                    continue
                for item in held if listed else (held,):
                    size = self.rows(item)
                    if size is not None and str(getattr(item, "dtype", "")).lower() not in ("bool", "boolean"):
                        sources.append(item)
                        sizes.append(size)
                        frames.append(None if listed else frame)
            # Tables put one below the other keep every row once. A join may
            # repeat as many rows as it loses, and give as many as it takes.
            if given is None or not sizes or given == sum(sizes) or (given == sizes[0] and len(sources) < 2):
                return
            found = {"kind": "none", "frame": frames[0], "rows": sizes[0], "out": given}
            if given:
                if self.passes[step] > max_compared:
                    return
                fewer, index = given < sizes[0], self.steps[step]["index"]
                if fewer and index and len(sources) < 2 or sizes[0] + given > max_rows or (after := table(value)) is None:
                    return
                tables = [frame for item in sources[:max_passes] if (frame := table(item)) is not None]
                joined = any(shared(frame, after) for frame in tables[1:])
                if not tables or not joined and (fewer and index or given == sizes[0]):
                    return
                fared, same = fate(tables[0], after) or (None, False)
                # A summary of one table gives rows that the table does not have.
                if fared is None or not (joined or same):
                    return
                if not fewer:
                    kind = "repeated"
                    kept = fared["repeated"] and (fared["repeated"] < fared["followed"] or fared["fewest"] != fared["most"])
                    if given == sizes[0] and not fared["repeated"]:
                        added, empty = unmatched(tables, after)
                        fared.update(added=added, empty=empty)
                        kind, kept = "unmatched", empty > 0
                else:
                    kind, kept = "lost" if joined else "fewer", True
                    if not fared["repeated"] and not (joined and fared["gone"]):
                        # Each row of the result is one row of the table, so no sample is needed to count the others.
                        fared.update(followed=sizes[0], gone=sizes[0] - given)
                if not kept:
                    return
                found = {**found, **fared, "kind": kind}
            if self.steps[step]["loop"]:
                found["pass"] = self.passes[step]
            self.found[step] = found

    # The runs of each thread, the innermost last: a cell may run another one, and a subshell runs cells in a thread of its own.
    runs, numbers = {}, itertools.count(1)
    cells = {}

    def started(info):
        runs.setdefault(threading.get_ident(), []).append({"info": info, "name": None, "recorder": None})

    class Transformer:
        def visit(self, tree):
            run = (runs.get(threading.get_ident()) or [None])[-1]
            debugger = getattr(getattr(shell, "kernel", None), "debugger", None)
            if run is None or run["name"] or getattr(debugger, "is_started", False):
                return tree
            # A builtin of this run: the notebook's own names stay as they are.
            run["name"], run["recorder"] = f"__whybook_rows_{next(numbers)}__", Recorder()
            steps, recorder = Steps(run["name"]), run["recorder"]
            setattr(builtins, run["name"], recorder)
            try:
                tree = steps.visit(tree)
            except Exception as error:
                state["error"] = f"{type(error).__name__}: {error}"
            recorder.steps = steps.steps
            recorder.passes, recorder.first = [0] * len(steps.steps), [True] * len(steps.steps)
            return tree

    def ended(result):
        waiting = runs.get(threading.get_ident())
        if not waiting:
            return
        run = waiting.pop()
        if run["recorder"] is None:
            return
        if hasattr(builtins, run["name"]):
            delattr(builtins, run["name"])
        info, recorder = run["info"], run["recorder"]
        found = [{"end": recorder.steps[step]["end"], **entry} for step, entry in recorder.found.items()]
        found.sort(key=lambda entry: entry["kind"] in ("fewer", "unmatched"))
        key = getattr(info, "cell_id", None) or info.raw_cell
        cells.pop(key, None)
        cells[key] = {"code": info.raw_cell, "steps": found[:max_steps], "seconds": recorder.spent}
        while len(cells) > max_cells:
            del cells[next(iter(cells))]

    transformer = Transformer()

    def remove():
        if transformer in shell.ast_transformers:
            shell.ast_transformers.remove(transformer)
        for event, callback in (("pre_run_cell", started), ("post_run_cell", ended)):
            try:
                shell.events.unregister(event, callback)
            except ValueError:
                pass
        del shell._whybook_row_counts

    state = {"version": version, "cells": cells, "remove": remove, "error": None}
    shell._whybook_row_counts = state
    shell.events.register("pre_run_cell", started)
    shell.events.register("post_run_cell", ended)
    shell.ast_transformers.append(transformer)
    display({result_mime: {"version": version, "on": True}}, raw=True)
