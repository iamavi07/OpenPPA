"""Module 5 (part): HTML engineering report.

One self-contained HTML file (no JavaScript, no external assets) with:
design information, EDA flow stages, execution status, extracted PPA metrics,
timing analysis, and - when a baseline is given - the baseline-versus-new
comparison and regression warnings.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from openppa import PACKAGE_DIR, __version__
from openppa.metrics import METRICS, fmt_value
from openppa.regression import Comparison

TEMPLATES = PACKAGE_DIR / "templates"
REPORT_METRICS = ["cell_area_um2", "cell_count", "sequential_cells", "critical_path_ns", "wns_ns", "tns_ns",
                  "setup_violations", "hold_violations", "clock_period_ns", "routing_violations", "power_mw",
                  "synth_cell_area_um2", "synth_cell_count"]


def fmt(v: Any, unit: str = "") -> str:
    return fmt_value(v, unit)


def render(run: dict[str, Any], comparison: Comparison | None = None,
           baseline: dict[str, Any] | None = None) -> str:
    env = Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=select_autoescape(["html", "j2"]))
    env.filters["fmt"] = fmt
    bars = []
    if comparison:
        for key in ("cell_area_um2", "cell_count", "critical_path_ns", "power_mw"):
            c = comparison.change(key)
            if c and c.baseline is not None and c.new is not None and max(c.baseline, c.new) > 0:
                top = max(c.baseline, c.new)
                bars.append({"label": c.label, "unit": c.unit, "b": c.baseline, "n": c.new,
                             "bw": 100 * c.baseline / top, "nw": 100 * c.new / top, "direction": c.direction})
    return env.get_template("report.html.j2").render(
        run=run, cmp=comparison, baseline=baseline, metrics=METRICS, report_metrics=REPORT_METRICS,
        bars=bars, version=__version__,
        generated=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))


def write(run: dict[str, Any], out: Path, comparison: Comparison | None = None,
          baseline: dict[str, Any] | None = None) -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(run, comparison, baseline))
    return out
