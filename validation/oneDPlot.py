#!/usr/bin/env python3

"""
.. module:: oneDPlot
   :synopsis: Create 1D validation plots (r-values or ULs vs mass).

.. moduleauthor:: Andre Lessa <lessa.a.p@gmail.com>
"""

from __future__ import annotations

import argparse
import ast
import glob
import math
import os
import re
import sys
from copy import deepcopy
from typing import Any

import numpy as np

from smodels_utils.helper.prettyDescriptions import prettyTxname
from validationHelpers import prettyAxes, intifyAxesTitle
from plottingFuncs import getAxisRange, getDatasetDescription, getFigureUrl

logger = __import__("logging").getLogger(__name__)


def _min_gap(values: list[float]) -> float:
    """Return the smallest positive gap between sorted numeric values."""
    if len(values) < 2:
        return 0.0
    gaps = [b - a for a, b in zip(values, values[1:]) if b - a > 0.0]
    return min(gaps) if gaps else 0.0


def _ceil_y(value: float) -> float:
    """Cap very large y values to NaN so they do not distort the plot."""
    return float("nan") if value > 8.0 else value


def _plot_chunks(
    ax: Any,
    xvalues: list[float],
    yvalues: list[float],
    *,
    color: str,
    marker: str,
    label: str = "",
    linestyle: str = ":",
    max_gap: float | None = None,
) -> None:
    """Plot x/y values as contiguous chunks, skipping large x gaps.

    Large gaps usually indicate disconnected scan regions or category
    transitions; drawing a line across them is misleading. Points are sorted by
    x to avoid zig-zag connectors.
    """
    if not xvalues:
        return

    # Keep x/y paired and sorted by x; ignore non-finite x values.
    pairs = sorted(
        ((float(x), _ceil_y(float(y))) for x, y in zip(xvalues, yvalues) if math.isfinite(float(x))),
        key=lambda p: p[0],
    )
    if not pairs:
        return
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]

    if max_gap is None:
        min_dx = _min_gap(xs)
        # Break lines on gaps much larger than the typical grid spacing.
        max_gap = (min_dx * 2.5) if min_dx > 0.0 else float("inf")

    chunk_x = [xs[0]]
    chunk_y = [ys[0]]
    chunks: list[dict[str, list[float]]] = []

    for i in range(len(xs) - 1):
        dx = xs[i + 1] - xs[i]
        if dx <= max_gap:
            chunk_x.append(xs[i + 1])
            chunk_y.append(ys[i + 1])
        else:
            chunks.append({"x": chunk_x, "y": chunk_y})
            chunk_x = [xs[i + 1]]
            chunk_y = [ys[i + 1]]
    chunks.append({"x": chunk_x, "y": chunk_y})

    current_label = label
    for chunk in chunks:
        ax.plot(
            chunk["x"],
            chunk["y"],
            c=color,
            marker=marker,
            label=current_label,
            linestyle=linestyle,
        )
        current_label = ""


def _get_x_values(excl_line: list[Any] | dict[str, Any], xrange: list[float] | None = None) -> set[float]:
    """Extract x positions from an exclusion line (v2 list or v3 dict format)."""
    if isinstance(excl_line, dict):
        values = excl_line.get("x", [])
    else:
        values = []
        for segment in excl_line:
            for point in segment:
                values.append(point["x"])

    selected: set[float] = set()
    for value in values:
        if xrange is not None and (value < xrange[0] or value > xrange[1]):
            continue
        selected.add(float(value))
    return selected


def _append_point(values: dict[str, dict[str, list[float]]], label: str, point: dict[str, float]) -> None:
    """Append a point's coordinates to a named bucket."""
    for axis, value in point.items():
        values[label][axis].append(value)


def _clean_number_formatting(text: str) -> str:
    """Normalize numeric formatting for display (e.g. '1.0' -> '1')."""
    return re.sub(r"(?<![\w.])(\d+)\.0+(?!\d)", r"\1", text)


def _is_within_range(xrange: list[float] | None, value: float) -> bool:
    """Return True if value is inside xrange (or xrange is not set)."""
    if xrange is None:
        return True
    return xrange[0] <= value <= xrange[1]


def _draw_exclusion_markers(
    ax: Any,
    curves: list[dict[str, Any]],
    *,
    name_prefix: str,
    label: str,
    color: str,
    linestyle: str,
    yvalues: list[float],
    evalues: list[float],
    limits_on_xsecs: bool,
    xrange: list[float] | None,
) -> None:
    """Draw official exclusion markers as vertical lines at x positions.

    Only markers inside the selected/visible x-range are drawn, and the legend
    label is added once.
    """
    if not curves:
        return
    frac = 0.92

    # Use observed/expected value ranges to choose a sensible vertical span.
    legend_label = label
    for curve in curves:
        name = str(curve.get("name", ""))
        if not name.startswith(name_prefix):
            continue
        # Determine y-span from the relevant values.
        source = evalues if "expExclusion" in name else yvalues
        if not source:
            continue
        rmin, rmax = 0.7 * min(source), min(1.6, max(source))
        if limits_on_xsecs:
            if "expExclusion" in name:
                rmin, rmax = frac * min(source), max(source) / frac
            else:
                rmin, rmax = (frac ** 3) * min(source), max(source) / frac

        # +/-1 sigma expected exclusion markers (P1/M1) should be shorter.
        if "P1" in name or "M1" in name:
            ymid = math.sqrt(max(rmin, 1e-30) * max(rmax, 1e-30)) if rmin > 0 and rmax > 0 else (rmin + rmax) / 2.0
            yr = math.log(rmax / max(rmin, 1e-30)) if (rmin > 0 and rmax > 0) else (rmax - rmin)
            # shrink vertical extent around the middle (but keep them visible)
            span_factor = 0.68
            if rmin > 0 and rmax > 0:
                rmin_p = math.exp(math.log(max(ymid, 1e-30)) - 0.5 * yr * span_factor)
                rmax_p = math.exp(math.log(max(ymid, 1e-30)) + 0.5 * yr * span_factor)
            else:
                half = (rmax - rmin) * span_factor * 0.5
                rmin_p, rmax_p = ymid - half, ymid + half
        else:
            rmin_p, rmax_p = rmin, rmax

        for xval in sorted(_get_x_values(curve.get("points", []), xrange)):
            ax.plot([xval, xval], [rmin_p, rmax_p], c=color, linestyle=linestyle, label=legend_label)
            legend_label = ""


def _add_logo_inside_axes(ax: Any) -> None:
    """Place the SModelS logo inside the plot axes (bottom-left).

    The logo is drawn as an axes-anchored image so it stays within the frame.
    """
    logo_path = os.path.join(os.path.dirname(__file__), "smodels-transparent.png")
    if not os.path.exists(logo_path):
        return
    try:
        import matplotlib.image as mpimg
        from matplotlib.offsetbox import AnnotationBbox, OffsetImage

        image = mpimg.imread(logo_path)
        # zoom chosen to be visible but unobtrusive; inside axes
        image_box = OffsetImage(image, zoom=0.12)
        ab = AnnotationBbox(
            image_box,
            (0.02, 0.02),
            xycoords="axes fraction",
            frameon=False,
            box_alignment=(0.0, 0.0),
            zorder=10,
        )
        ax.add_artist(ab)
    except Exception as exc:
        logger.debug("Could not add SModelS logo to 1D plot: %s", exc)


def create1DPlot(
    validationPlot: Any,
    silentMode: bool = True,
    looseness: float = 1.2,
    options: dict[str, Any] | None = None,
) -> tuple[Any, Any] | tuple[None, None]:
    """Create a 1D validation plot from a ValidationPlot-like object.

    The function plots ``r = signal / UL`` (or ULs on cross sections) as a
    function of the mother mass, and overlays official observed/expected
    exclusion markers when available.

    :param validationPlot: Object providing ``data``, ``expRes``, ``txName``,
        ``axes``, ``officialCurves`` and ``expectedOfficialCurves``.
    :param silentMode: Kept for API compatibility; plotting backend visibility is
        controlled by the caller.
    :param looseness: Kept for API compatibility (unused).
    :param options: Plot options (e.g. ``plotInverse``, ``limitsOnXSecs``,
        ``xaxis`` range via ``style``, ``extraInfo``).
    :return: ``(figure, pyplot_module)`` or ``(None, None)`` on error.
    """
    options = options or {}
    _ = silentMode, looseness  # API compatibility

    inverse = bool(options.get("plotInverse", False))
    limits_on_xsecs = bool(options.get("limitsOnXSecs", False))
    xrange = getAxisRange(options, "xaxis")

    txname = str(getattr(validationPlot, "txName", ""))
    expid = str(getattr(getattr(validationPlot, "expRes", None), "globalInfo", None) and validationPlot.expRes.globalInfo.id)
    axes = str(getattr(validationPlot, "axes", ""))
    print(f"[oneDPlot] create 1d plot for {expid}, {txname}: {axes.replace(' ', '')}")

    data = getattr(validationPlot, "data", None)
    if not data:
        logger.error("Data for validation plot is not defined.")
        return (None, None)

    from matplotlib import pyplot as plt

    fig, ax = plt.subplots()
    # legacy attribute used by savePlot/show plumbing in some callers
    plt.dontplot = False

    xvs: list[float] = []
    yvs: list[float] = []
    eyvs: list[float] = []
    uls: list[float] = []
    euls: list[float] = []
    empties = {"x": [], "y": [], "ex": [], "ey": [], "ul": [], "eul": []}
    values: dict[str, dict[str, list[float]]] = {
        "excluded": deepcopy(empties),
        "signal": {"x": [], "y": []},
        "allowed": deepcopy(empties),
        "excluded_border": deepcopy(empties),
        "allowed_border": deepcopy(empties),
    }

    kfactor = None
    to_pb = 1000.0
    for point in data:
        if "kfactor" in point:
            point_kfactor = point["kfactor"]
            if kfactor is not None and point_kfactor is not None and point_kfactor != kfactor:
                logger.warning("k-factor changed from one point %s to the other %s", kfactor, point_kfactor)
            kfactor = point_kfactor

        axes_dict = point.get("axes")
        if not isinstance(axes_dict, dict) or "x" not in axes_dict:
            continue

        # skip non-1D-slice points (numeric axis constraints must match)
        fulfills_numericals = True
        for key, axis_value in axes_dict.items():
            try:
                numeric_axis = float(key)
            except (TypeError, ValueError):
                continue
            if numeric_axis != axis_value:
                fulfills_numericals = False
                break
        if not fulfills_numericals:
            continue

        xval = axes_dict["x"]
        if not _is_within_range(xrange, xval):
            continue

        yval = float("nan")
        eyval = float("nan")
        ulval = float("nan")
        eulval = float("nan")
        signal = float("nan")

        ul_point = point.get("UL")
        signal_point = point.get("signal")
        if signal_point is not None and ul_point is not None:
            yval = float(signal_point) / float(ul_point)
            ulval = float(ul_point) / to_pb
            if 0.2 * ulval < float(signal_point) / to_pb < ulval * 5:
                signal = float(signal_point) / to_pb
            eul_point = point.get("eUL")
            if eul_point is not None:
                if isinstance(eul_point, str):
                    eul_point = ast.literal_eval(eul_point)
                eyval = float(signal_point) / float(eul_point)
                eulval = float(eul_point) / to_pb

        if not math.isnan(xval) and not math.isnan(signal):
            _append_point(values, "signal", {"x": float(xval), "y": signal})
        if math.isfinite(yval):
            yvs.append(yval)
            xvs.append(float(xval))
        if math.isfinite(eyval):
            eyvs.append(eyval)
        if math.isfinite(ulval):
            uls.append(ulval)
        if math.isfinite(eulval):
            euls.append(eulval)

        obs_point = {"x": float(xval), "y": ulval if limits_on_xsecs else yval}
        exp_point = {"ex": float(xval), "ey": eulval if limits_on_xsecs else eyval}

        if 1.1 < yval < float("inf"):
            _append_point(values, "excluded", obs_point)
        if 1.1 < eyval < float("inf"):
            _append_point(values, "excluded", exp_point)
        if 0.8 < yval < 1.3:
            _append_point(values, "excluded_border", obs_point)
        if 0.8 < eyval < 1.3:
            _append_point(values, "excluded_border", exp_point)
        if 0.3 < yval < 1:
            _append_point(values, "allowed_border", obs_point)
        if 0.3 < eyval < 1:
            _append_point(values, "allowed_border", exp_point)
        if yval < 0.7:
            _append_point(values, "allowed", obs_point)
        if eyval < 0.7:
            _append_point(values, "allowed", exp_point)

    ylabel = r"$\mathrm{UL}_\mu$" if inverse else r"r = $\sigma_\mathrm{signal}$ / $\sigma_\mathrm{UL}$"
    if limits_on_xsecs:
        ylabel = r"$\sigma$ [pb]"
        ax.set_yscale("log")
    ax.set_ylabel(ylabel)
    ax.set_xlabel(r"m(mother) [GeV]", labelpad=4.0, loc="right")

    if limits_on_xsecs and values["signal"]["x"]:
        ax.plot(
            values["signal"]["x"],
            values["signal"]["y"],
            marker="",
            color="blue",
            label="signal",
            linestyle="-",
        )

    colors = {
        "excluded": "r",
        "excluded_border": "orange",
        "allowed_border": "g",
        "allowed": "lightgreen",
    }
    labels = {
        "excluded": "SModelS excluded",
        "excluded_border": "SModelS excluded (but close)",
        "allowed_border": "SModelS allowed (but close)",
        "allowed": "SModelS allowed",
    }
    # Use a shared x-gap threshold so dashed/solid category lines break at the
    # same discontinuities (prevents dashed segments from bridging into a
    # neighboring category region).
    category_order = ["excluded", "excluded_border", "allowed_border", "allowed"]
    all_scan_x = [x for x in xvs if math.isfinite(x)]
    if not all_scan_x:
        all_scan_x = [
            x
            for name in category_order
            for x in (values[name]["x"] + values[name]["ex"])
            if math.isfinite(x)
        ]
    min_dx = _min_gap(sorted(set(all_scan_x)))
    # Break when the gap is larger than one regular grid step.
    # This also prevents lines from bridging across category transitions.
    max_gap = (min_dx * 1.1 + 1e-6) if min_dx > 0.0 else None

    # Category boundaries: each category line must not extend beyond where the
    # next category begins (e.g. red ends at leftmost orange point).
    category_xmin: dict[str, float | None] = {}
    for name in category_order:
        xs_all = [x for x in values[name]["x"] + values[name]["ex"] if math.isfinite(x)]
        category_xmin[name] = min(xs_all) if xs_all else None

    def _clip_right(xs: list[float], ys: list[float], right_bound: float | None) -> tuple[list[float], list[float]]:
        if right_bound is None:
            return xs, ys
        out_x: list[float] = []
        out_y: list[float] = []
        for xval, yval in zip(xs, ys):
            if xval <= right_bound + 1e-6:
                out_x.append(xval)
                out_y.append(yval)
        return out_x, out_y

    for i, name in enumerate(category_order):
        right_bound = None
        for j in range(i + 1, len(category_order)):
            candidate = category_xmin.get(category_order[j])
            if candidate is not None:
                right_bound = candidate
                break

        xs = values[name]["x"]
        ys = values[name]["y"]
        exs = values[name]["ex"]
        eys = list(values[name]["ey"])
        if inverse:
            ys = [1.0 / y for y in ys]
            eys = [1.0 / e for e in eys]

        # Clip only dashed (expected) lines at category boundaries.
        # Solid (observed) lines keep their original extent.
        exs_plot, eys_plot = _clip_right(exs, eys, right_bound)

        _plot_chunks(
            ax, xs, ys,
            color=colors[name], marker="o", label=labels[name], linestyle="-", max_gap=max_gap
        )
        _plot_chunks(
            ax, exs_plot, eys_plot,
            color=colors[name], marker=".", label="", linestyle=":", max_gap=max_gap
        )

    p_name = prettyTxname(validationPlot.txName, outputtype="latex")
    p_axis = _clean_number_formatting(prettyAxes(validationPlot))
    ax.set_title(f"{validationPlot.expRes.globalInfo.id}: {p_name} \n {p_axis}")

    # Exclusion markers: only within visible/selected x-range and with one legend entry.
    if xrange is None and xvs:
        margin = (max(xvs) - min(xvs)) * 0.05 if max(xvs) != min(xvs) else 1.0
        xfilter: list[float] | None = [min(xvs) - margin, max(xvs) + margin]
    else:
        xfilter = xrange

    _draw_exclusion_markers(
        ax,
        list(getattr(validationPlot, "officialCurves", None) or []),
        name_prefix="obsExclusion",
        label="official observed exclusion",
        color="k",
        linestyle="-",
        yvalues=uls if limits_on_xsecs else yvs,
        evalues=euls if limits_on_xsecs else eyvs,
        limits_on_xsecs=limits_on_xsecs,
        xrange=xfilter,
    )
    _draw_exclusion_markers(
        ax,
        list(getattr(validationPlot, "expectedOfficialCurves", None) or []),
        name_prefix="expExclusion",
        label="dashed lines are expected values",
        color="k",
        linestyle=":",
        yvalues=uls if limits_on_xsecs else yvs,
        evalues=euls if limits_on_xsecs else eyvs,
        limits_on_xsecs=limits_on_xsecs,
        xrange=xfilter,
    )

    ax.legend(framealpha=0.5)

    if options.get("extraInfo"):
        import time

        timestamp = time.strftime("%b %d, %Y, %H:%M")
        # place timestamp only when we have a meaningful axis range
        if xvs:
            rmin = min(yvs) if yvs else 0.0
            rmax = max(yvs) if yvs else 1.0
            ypos = rmin + (rmax - rmin) * 0.6
            xpos = max(xvs) + (max(xvs) - min(xvs)) * 0.07
            ax.text(xpos, ypos, timestamp, c="grey", rotation="vertical")

    if kfactor is not None and abs(float(kfactor) - 1.0) > 1e-4:
        ax.text(0.93, 0.18, f"k-factor {float(kfactor):.2f}", c="gray", fontsize=10, rotation=90, transform=fig.transFigure)

    if options.get("addLogo", False):
        _add_logo_inside_axes(ax)
        # mark figure so validationObjsBase.savefig does not add an external logo
        setattr(fig, "_smodels_logo_inside", True)

    figure_url = getFigureUrl(validationPlot)
    subtitle = getDatasetDescription(validationPlot, maxLength=60)
    # Place metadata below the x-axis label with a bit more spacing.
    ax.text(-0.12, -0.13, subtitle, transform=ax.transAxes, c="grey", fontsize=8, va="top")
    if figure_url:
        url_text = str(figure_url)
        max_url_len = 70
        if len(url_text) > max_url_len:
            # Prefer breaking at a path separator near the middle.
            split_at = url_text.rfind("/", 0, max_url_len)
            if split_at < 30:
                split_at = max_url_len
            url_text = url_text[:split_at] + "\n" + url_text[split_at:]
        ax.text(-0.12, -0.18, url_text, fontsize=7, c="b", transform=ax.transAxes, va="top")

    if inverse and xvs:
        ax.plot([min(xvs), max(xvs)], [1.0, 1.0], c="k")

    # Leave room for x-label + metadata lines below the axes.
    url_lines = 1
    if figure_url:
        url_lines = 2 if len(str(figure_url)) > 70 else 1
    if figure_url and url_lines > 1:
        bottom = 0.21
    elif figure_url:
        bottom = 0.18
    else:
        bottom = 0.15
    fig.subplots_adjust(bottom=bottom)

    return fig, plt


def _build_arg_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for standalone 1D plotting."""
    parser = argparse.ArgumentParser(
        description="Create a 1D validation plot from a validation data file or database result."
    )
    parser.add_argument(
        "-d",
        "--databasepath",
        default="../../smodels-database",
        help="path to SModelS database (default: %(default)s)",
    )
    parser.add_argument("-a", "--analysis", required=True, help="analysis id (e.g. CMS-SUS-16-050-agg)")
    parser.add_argument("-t", "--txname", required=True, help="txname (e.g. T2tt)")
    parser.add_argument(
        "-A",
        "--axes",
        default=None,
        help="axes string/dict as used in validation (optional; auto-detected if unique)",
    )
    parser.add_argument("-v", "--validationfile", default=None, help="validation data .py file to plot (optional)")
    parser.add_argument("--validationFolder", default="validation", help="validation folder name (default: %(default)s)")
    parser.add_argument("-o", "--output", default=None, help="output file name (default: derived from input)")
    parser.add_argument("--plotInverse", action="store_true", default=False, help="plot UL(mu) instead of r")
    parser.add_argument(
        "--limitsOnXSecs",
        action="store_true",
        default=False,
        help="plot upper limits on cross sections instead of r",
    )
    parser.add_argument("--xrange", default=None, help='x range as "[min,max]"')
    parser.add_argument("--show", action="store_true", default=False, help="show plot interactively")
    parser.add_argument("--style", default="", help='style string (e.g. "xaxis:[200,3000]")')
    parser.add_argument(
        "--logo",
        action="store_true",
        dest="addLogo",
        default=False,
        help="add the SModelS logo inside the plot",
    )
    return parser


def _short_tx_name_for_match(txname: str) -> str:
    """Return a permissive short txname used for file matching."""
    try:
        from validation.validationHelpers import shortTxName
    except Exception:
        from validationHelpers import shortTxName  # type: ignore
    try:
        short = str(shortTxName([txname]))
    except Exception:
        short = str(txname)
    # Guard against shortTxName(string) style misuse returning odd results.
    if not short or (txname not in short and short not in txname):
        return str(txname)
    return short


def _normalize_axes_str(axes: Any) -> str:
    """Normalize axes to a comparable string representation."""
    if axes is None:
        return ""
    if isinstance(axes, str):
        s = axes.strip()
        try:
            return str(_parse_axes(s))
        except Exception:
            return s.replace(" ", "")
    return str(axes)


def _load_validation_file(
    expRes: Any,
    txname: str,
    validation_folder: str,
    validation_file: str | None,
    axes: Any = None,
) -> str:
    """Resolve and return the validation data file path."""
    if validation_file:
        return validation_file

    short = _short_tx_name_for_match(txname)
    folders = [validation_folder]
    # common fallbacks when a custom validation folder is missing/empty
    for fallback in ["validation", "validation_330", "validation_combined"]:
        if fallback not in folders:
            folders.append(fallback)

    patterns: list[str] = []
    files: list[str] = []
    for folder in folders:
        folder_patterns = [
            os.path.join(expRes.path, folder, f"{txname}*.py"),
            os.path.join(expRes.path, folder, f"{short}*.py"),
            os.path.join(expRes.path, folder, "*.py"),
        ]
        patterns.extend(folder_patterns)
        for pattern in folder_patterns:
            found = sorted(glob.glob(pattern))
            if found:
                files = found
                break
        if files:
            break
    if not files:
        tried = os.path.join(expRes.path, validation_folder, f"{txname}*.py")
        print(f"[oneDPlot] no validation file found matching {tried}")
        print(f"[oneDPlot] also tried folders: {', '.join(folders)}")
        sys.exit(1)

    # Prefer files whose name/content matches txname and (optionally) axes.
    wanted_axes = _normalize_axes_str(axes)
    scored: list[tuple[int, str]] = []
    for path in files:
        name = os.path.basename(path)
        score = 0
        if name.startswith(txname):
            score -= 20
        if txname in name:
            score -= 10
        if short and short in name:
            score -= 3
        if wanted_axes:
            try:
                # cheap content check; files are small enough
                with open(path) as f:
                    txt = f.read()
                if wanted_axes in _normalize_axes_str(txt):
                    score -= 30
                elif wanted_axes in txt.replace(" ", ""):
                    score -= 20
            except Exception:
                pass
        scored.append((score, path))
    scored.sort()
    best = [p for s, p in scored if s == scored[0][0]] or [scored[0][1]]

    if len(best) > 1:
        # If axes were given, try to disambiguate by parsing metadata.
        if wanted_axes:
            try:
                from validation.validationHelpers import getValidationFileContent
            except Exception:
                from validationHelpers import getValidationFileContent  # type: ignore
            matched: list[str] = []
            for path in best:
                try:
                    content = getValidationFileContent(path)
                except Exception:
                    continue
                if not isinstance(content, dict):
                    continue
                c_tx = str(content.get("txName", ""))
                c_axes = _normalize_axes_str(content.get("axes"))
                if c_tx == txname and c_axes == wanted_axes:
                    matched.append(path)
            if matched:
                best = matched
        if len(best) > 1:
            print(f"[oneDPlot] multiple validation files found, using {best[0]}")
    return best[0]


def _parse_axes(axes: Any) -> Any:
    """Parse axes from stored string/dict form when possible."""
    if not isinstance(axes, str):
        return axes
    try:
        return ast.literal_eval(axes)
    except Exception:
        try:
            from sympy import var

            x, y, z, w = var("x y z w")  # noqa: F841
            return eval(axes)  # noqa: S307 - trusted local validation metadata
        except Exception:
            return axes


def _flatten_curves(curves: Any) -> list[dict[str, Any]]:
    """Normalize curve containers to a flat list of curve dicts."""
    if not curves:
        return []
    if isinstance(curves, dict):
        flattened: list[dict[str, Any]] = []
        for value in curves.values():
            if isinstance(value, list):
                flattened.extend([v for v in value if isinstance(v, dict)])
            elif isinstance(value, dict):
                flattened.append(value)
        return flattened
    if isinstance(curves, list):
        return [c for c in curves if isinstance(c, dict)]
    return []


def main(argv: list[str] | None = None) -> None:
    """CLI entry point for oneDPlot."""
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    try:
        from validation.validationHelpers import getValidationFileContent
    except Exception:
        from validationHelpers import getValidationFileContent  # type: ignore
    try:
        from validation.plottingFuncs import getExclusionCurvesFor
    except Exception:
        from plottingFuncs import getExclusionCurvesFor  # type: ignore
    from smodels.experiment.databaseObj import Database

    dbpath = os.path.expanduser(args.databasepath)
    db = Database(dbpath)
    exp_res_list = db.getExpResults(
        analysisIDs=[args.analysis],
        txnames=[args.txname],
        dataTypes=["all"],
        useNonValidated=True,
    )
    if not exp_res_list:
        print(f"[oneDPlot] no result found for {args.analysis}:{args.txname}")
        sys.exit(1)
    exp_res = exp_res_list[0]

    validation_file = _load_validation_file(
        exp_res, args.txname, args.validationFolder, args.validationfile, axes=args.axes
    )
    content = getValidationFileContent(validation_file)
    if not content:
        print(f"[oneDPlot] could not read {validation_file}")
        sys.exit(1)

    class _ValidationPlot:
        """Minimal container compatible with create1DPlot."""

    vp = _ValidationPlot()
    vp.expRes = exp_res
    vp.txName = content.get("txName", args.txname)
    vp.axes = args.axes if args.axes else content.get("axes")
    vp.data = content.get("data", [])
    vp.validationType = content.get("validationType", "upperLimit")
    vp.dataset = content.get("dataset")
    vp.t0 = None
    vp.options = {}

    axes_eval = _parse_axes(vp.axes)
    vp.officialCurves = _flatten_curves(
        getExclusionCurvesFor(exp_res, txname=vp.txName, axes=axes_eval, get_all=False, expected=False)
    )
    vp.expectedOfficialCurves = _flatten_curves(
        getExclusionCurvesFor(exp_res, txname=vp.txName, axes=axes_eval, get_all=False, expected=True)
    )

    style = args.style or ""
    if args.xrange:
        style = f"{style};xaxis:{args.xrange}".strip(";")
    options: dict[str, Any] = {
        "plotInverse": args.plotInverse,
        "limitsOnXSecs": args.limitsOnXSecs,
        "extraInfo": False,
        "style": style,
        "addLogo": args.addLogo,
    }

    fig, plt = create1DPlot(vp, silentMode=not args.show, options=options)
    if fig is None:
        print("[oneDPlot] no plot produced")
        sys.exit(1)

    output = args.output
    if not output:
        base = os.path.splitext(os.path.basename(validation_file))[0]
        ## render integer-valued masses as integers, e.g. '695.0' -> '695'
        base = intifyAxesTitle ( base )
        output = os.path.join(os.path.dirname(validation_file) or ".", f"{base}_1d.png")

    fig.tight_layout(rect=[0.0, 0.06, 0.98, 1.0])
    fig.savefig(output, bbox_inches="tight")
    print(f"[oneDPlot] saved to {output}")
    if args.show:
        # use the same terminal viewer path as runValidation.py (timg first)
        from validationHelpers import showPlot

        showPlot(output)


if __name__ == "__main__":
    main()
