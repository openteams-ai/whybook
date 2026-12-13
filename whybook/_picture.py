"""A PNG picture of a plot of the ``whybook`` helpers, drawn from its payload.

Whybook draws the plot from the payload, and its renderer outranks the
picture. Other tools, such as GitHub, nbviewer, VS Code, nbconvert and
JupyterLab without Whybook, show the picture. It needs matplotlib in the
kernel's environment; without it, those tools show the ``text/plain`` line.
"""

from __future__ import annotations

import base64
import io
import logging
import threading
import warnings
from typing import Any

import numpy as np

# The view's series colours: the brand, warn, accent, error and info colours
# of JupyterLab's light theme, in the order of PALETTE in src/ui/plot.tsx.
PALETTE = ("#1976d2", "#f57c00", "#388e3c", "#d32f2f", "#0097a7")
UNIT_LINE = "#616161"
# Inches at 100 dots per inch: a picture of 640 by 360 pixels.
SIZE = (6.4, 3.6)
DPI = 100
# A label longer than this lays the bars across, as barsAcross does in the view.
ACROSS = 8

# Branches run in subshell threads, and matplotlib is not thread-safe.
_LOCK = threading.Lock()


def png(payload: dict[str, Any]) -> str | None:
    """The picture of ``payload`` as base64 PNG; None without matplotlib, or when it cannot be drawn."""
    with _LOCK:
        logger = logging.getLogger("matplotlib")
        level = logger.level
        # A first import builds the font cache and logs that it does: the cell's output is no place for it.
        logger.setLevel(logging.ERROR)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                try:
                    # The Figure alone, without pyplot, joins no list of open figures that the inline backend shows.
                    from matplotlib.figure import Figure
                except ImportError:
                    return None
                figure = Figure(figsize=SIZE, dpi=DPI, layout="constrained")
                _draw(figure.add_subplot(), payload)
                buffer = io.BytesIO()
                figure.savefig(buffer, format="png", dpi=DPI)
        except Exception:
            # The picture is for other tools: the plot shows in Whybook without it.
            return None
        finally:
            logger.setLevel(level)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _values(points: list[dict[str, Any]], key: str, axis: dict[str, Any] | None) -> np.ndarray:
    """The ``key`` of each point; on an axis of dates, as dates from the milliseconds of the payload."""
    values = [point.get(key) for point in points]
    if axis and axis.get("type") == "date":
        return np.array([np.datetime64("NaT") if value is None else np.datetime64(int(value), "ms") for value in values])
    if all(value is None or isinstance(value, (int, float)) for value in values):
        return np.array([np.nan if value is None else value for value in values], dtype=float)
    # Levels as text: matplotlib draws them in their order, as categories.
    return np.array([str(value) for value in values], dtype=object)


def _draw(axes: Any, payload: dict[str, Any]) -> None:
    kind = payload["kind"]
    x_axis, y_axis = payload.get("x"), payload.get("y")
    axes.set_title(payload.get("title") or "", fontsize=11, loc="left")
    axes.spines[["top", "right"]].set_visible(False)
    if kind == "ribbon":
        _ribbon(axes, payload, x_axis, y_axis)
    elif kind == "scatter":
        _scatter(axes, payload, x_axis, y_axis)
    elif kind == "hist":
        _hist(axes, payload, x_axis)
    elif kind == "bars":
        _bars(axes, payload, x_axis, y_axis)
        return
    else:
        raise ValueError(f"no picture for a plot of kind {kind}")
    axes.set_xlabel(x_axis["label"] if x_axis else "")
    axes.set_ylabel(y_axis["label"] if y_axis else "rows")
    from matplotlib import dates

    for axis, info in ((axes.xaxis, x_axis), (axes.yaxis, y_axis)):
        if info and info.get("type") == "date":
            locator = dates.AutoDateLocator()
            axis.set_major_locator(locator)
            # Full dates on every tick overlap at this width.
            axis.set_major_formatter(dates.ConciseDateFormatter(locator))


def _ribbon(axes: Any, payload: dict[str, Any], x_axis: Any, y_axis: Any) -> None:
    for line in payload.get("lines") or []:
        points = line["points"]
        axes.plot(_values(points, "x", x_axis), _values(points, "y", y_axis), color=UNIT_LINE, linewidth=0.8, alpha=0.35)
    series = payload.get("series") or []
    for index, part in enumerate(series):
        points = part["points"]
        colour = PALETTE[index % len(PALETTE)]
        xs = _values(points, "x", x_axis)
        lo = _values(points, "lo", y_axis)
        hi = _values(points, "hi", y_axis)
        axes.fill_between(xs, lo, hi, color=colour, alpha=0.15, linewidth=0)
        axes.plot(xs, _values(points, "y", y_axis), color=colour, linewidth=2, linestyle="--" if index % 2 else "-", label=part["name"])
    if len(series) > 1:
        axes.legend(frameon=False, fontsize=9)


def _scatter(axes: Any, payload: dict[str, Any], x_axis: Any, y_axis: Any) -> None:
    points = payload.get("points") or []
    groups = payload.get("groups")
    for index, group in enumerate(groups or [None]):
        mine = [point for point in points if not groups or point.get("g") == group]
        colour = PALETTE[index % len(PALETTE)]
        axes.scatter(_values(mine, "x", x_axis), _values(mine, "y", y_axis), s=8, color=colour, alpha=0.55, linewidths=0, label=group)
    if groups:
        axes.legend(frameon=False, fontsize=9, markerscale=2)


def _hist(axes: Any, payload: dict[str, Any], x_axis: Any) -> None:
    bins = payload.get("bins") or []
    starts = _values(bins, "x0", x_axis)
    ends = _values(bins, "x1", x_axis)
    axes.bar(starts, [item["n"] for item in bins], width=ends - starts, align="edge", color=PALETTE[0], alpha=0.75, edgecolor="white", linewidth=1)


def _bars(axes: Any, payload: dict[str, Any], x_axis: Any, y_axis: Any) -> None:
    bars = payload.get("bars") or []
    labels = [item["x"] for item in bars]
    heights = [np.nan if item.get("y") is None else item["y"] for item in bars]
    low = [height - item["lo"] if item.get("lo") is not None else 0 for height, item in zip(heights, bars)]
    high = [item["hi"] - height if item.get("hi") is not None else 0 for height, item in zip(heights, bars)]
    errors = [low, high] if any(low) or any(high) else None
    value = y_axis["label"] if y_axis else "rows"
    positions = np.arange(len(bars))
    if any(len(label) > ACROSS for label in labels):
        axes.barh(positions, heights, xerr=errors, color=PALETTE[0], alpha=0.75, ecolor="#424242", capsize=2)
        axes.set_yticks(positions, labels)
        axes.invert_yaxis()
        axes.set_xlabel(value)
        axes.set_ylabel(x_axis["label"] if x_axis else "")
    else:
        axes.bar(positions, heights, yerr=errors, color=PALETTE[0], alpha=0.75, ecolor="#424242", capsize=2)
        axes.set_xticks(positions, labels)
        axes.set_xlabel(x_axis["label"] if x_axis else "")
        axes.set_ylabel(value)
