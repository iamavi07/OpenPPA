"""Module 3: PPA metrics extraction engine.

Reads the reports a run produced and returns the metrics below, all in fixed
units (area µm², time ns, power mW). Values come from, in order of preference:

  1. ORFS metric JSON files (logs/<platform>/<design>/base/*.json), which
     OpenROAD/OpenSTA/Yosys write at the end of every step.
  2. OpenPPA's extraction (openppa/summary.json, openppa/timing_paths.json),
     an OpenSTA query on the latest design database. This is what gives
     timing numbers for synthesis-only and partially completed runs.
  3. Text reports (6_finish.rpt, synth_stat.txt, 5_route_drc.rpt).

`metric_stage` records where the headline numbers come from:
"final" (after routing and parasitic extraction), "synthesis" (pre-layout,
no wire parasitics), or the last stage a failed run reached.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openppa.config import PLATFORMS


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    unit: str
    better: str | None   # "lower" | "higher" | None (informational)
    description: str


METRICS: dict[str, Metric] = {m.key: m for m in [
    Metric("cell_area_um2", "Cell area", "µm²", "lower",
           "Total standard-cell area (OpenROAD report_design_area; filler cells excluded)"),
    Metric("cell_count", "Cell count", "", "lower", "Standard-cell instances (filler cells excluded)"),
    Metric("sequential_cells", "Sequential cells", "", None, "Flip-flops and latches"),
    Metric("critical_path_ns", "Critical path delay", "ns", "lower",
           "Data arrival time at the endpoint of the worst setup path"),
    Metric("wns_ns", "WNS", "ns", "higher",
           "Worst setup slack over all paths; negative means a timing violation"),
    Metric("tns_ns", "TNS", "ns", "higher", "Sum of negative setup slack over violating endpoints (0 if none)"),
    Metric("setup_violations", "Setup violations", "", "lower", "Endpoints with negative setup slack"),
    Metric("hold_violations", "Hold violations", "", "lower", "Endpoints with negative hold slack"),
    Metric("clock_period_ns", "Clock period", "ns", None, "Target clock constraint"),
    Metric("routing_violations", "Routing violations", "", "lower",
           "DRC violations left after detailed routing (TritonRoute)"),
    Metric("power_mw", "Power (estimate)", "mW", "lower",
           "OpenSTA report_power, typical corner, default switching activity. An estimate, not measured power"),
    Metric("synth_cell_area_um2", "Cell area after synthesis", "µm²", "lower", "Yosys netlist area"),
    Metric("synth_cell_count", "Cell count after synthesis", "", "lower", "Yosys netlist instances"),
]}

# Metrics the PDF asks to prioritise, in display order.
PRIMARY = ["cell_area_um2", "cell_count", "critical_path_ns", "wns_ns", "tns_ns"]


def fmt_value(v: Any, unit: str = "") -> str:
    """Human-readable number: 1,321 / 140.5 / 0.7255 / n/a."""
    if v is None:
        return "n/a"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        a = abs(v)
        s = (f"{v:,.0f}" if a >= 1000 or (float(v).is_integer() and a >= 1)
             else f"{v:.1f}" if a >= 100 else f"{v:.4g}")
    else:
        s = str(v)
    return f"{s} {unit}".strip()


def label(key: str, unit: bool = True) -> str:
    m = METRICS.get(key)
    if not m:
        return key
    return f"{m.label} ({m.unit})" if unit and m.unit else m.label


def _num(x: Any) -> float | None:
    """Float, or None for missing values. OpenSTA reports "no constrained path" as
    +/-1e30 (its infinity); that is not a slack, so it is treated as missing too."""
    if isinstance(x, bool):
        v = float(x)
    elif isinstance(x, (int, float)):
        v = float(x)
    else:
        try:
            s = str(x).strip()
            if s.upper() in ("", "N/A", "ERR", "INF", "-INF", "NAN"):
                return None
            v = float(s)
        except (TypeError, ValueError):
            return None
    return None if v != v or abs(v) >= 1e20 else v


def _read(p: Path) -> str | None:
    try:
        return p.read_text(errors="replace")
    except OSError:
        return None


def _json(p: Path) -> Any:
    t = _read(p)
    if t is None:
        return None
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        return None


def orfs_dirs(run_dir: Path, platform: str, design: str) -> tuple[Path, Path, Path]:
    tail = Path(platform) / design / "base"
    return run_dir / "logs" / tail, run_dir / "reports" / tail, run_dir / "results" / tail


def merge_orfs_json(log_dir: Path) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for p in sorted(Path(log_dir).glob("[0-9]_*.json")):
        d = _json(p)
        if isinstance(d, dict):
            merged.update(d)
    return merged


def parse_yosys_stat(text: str) -> dict[str, Any]:
    """Cell count, area and per-type counts from Yosys `stat -liberty` output."""
    num = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
    out: dict[str, Any] = {"cells_by_type": {}}
    block = re.split(r"^=== .* ===\s*$", text, flags=re.M)[-1]
    m = re.search(rf"^\s*(\d+)\s+({num}|-)(?:\s+\d+\s+(?:{num}|-))?\s+cells\s*$", block, flags=re.M)
    if m:
        out["cell_count"] = int(m.group(1))
        if m.group(2) != "-":
            out["area_um2"] = float(m.group(2))
        for cm in re.finditer(rf"^\s*(\d+)\s+{num}(?:\s+\d+\s+{num})?\s+(\S+)\s*$", block, flags=re.M):
            if cm.group(2) != "cells":
                out["cells_by_type"][cm.group(2)] = int(cm.group(1))
    else:
        m = re.search(r"Number of cells:\s+(\d+)", block)
        if m:
            out["cell_count"] = int(m.group(1))
        for cm in re.finditer(r"^\s{5,}(\S+)\s+(\d+)\s*$", block, flags=re.M):
            out["cells_by_type"][cm.group(1)] = int(cm.group(2))
    a = re.search(rf"Chip area for (?:top )?module.*?:\s*({num})", text)
    if a:
        out["area_um2"] = float(a.group(1))
    return out


def parse_finish_report(text: str) -> dict[str, float]:
    """Numbers ORFS prints in 6_finish.rpt (platform time unit)."""
    out: dict[str, float] = {}
    for key, title in (("critical_path_delay", "finish critical path delay"),
                       ("critical_path_slack", "finish critical path slack")):
        m = re.search(rf"^{re.escape(title)}\s*\n-+\n\s*(\S+)", text, flags=re.M)
        if m and _num(m.group(1)) is not None:
            out[key] = float(m.group(1))
    return out


def count_drc(text: str) -> int:
    return len(re.findall(r"^\s*violation type:", text, flags=re.M | re.I))


def _first(m: dict[str, Any], keys: list[str]) -> float | None:
    for k in keys:
        v = _num(m.get(k))
        if v is not None:
            return v
    return None


def extract(run_dir: Path, platform: str, design: str, clock_period_ns: float | None = None) -> dict[str, Any]:
    """Return {"metrics": {...}, "metric_stage": str, "sources": {...}, "timing_paths": {...}, "notes": [...]}"""
    run_dir = Path(run_dir)
    logs, reports, results = orfs_dirs(run_dir, platform, design)
    tu = PLATFORMS[platform].time_unit_ns
    orfs = merge_orfs_json(logs) if logs.is_dir() else {}
    summary = _json(run_dir / "openppa" / "summary.json") or {}
    paths = _json(run_dir / "openppa" / "timing_paths.json") or {}
    m: dict[str, Any] = {}
    src: dict[str, str] = {}
    notes: list[str] = []
    final = "finish__timing__setup__ws" in orfs

    def put(key: str, value: float | None, source: str, as_int: bool = False) -> None:
        if value is not None and key not in m:
            m[key] = int(round(value)) if as_int else value
            src[key] = source

    if clock_period_ns is not None:
        put("clock_period_ns", float(clock_period_ns), "configuration")

    # ---- area and cell counts
    put("synth_cell_area_um2", _first(orfs, ["synth__design__instance__area__stdcell", "synth__design__instance__area"]),
        "1_synth.json")
    put("synth_cell_count", _first(orfs, ["synth__design__instance__count__stdcell", "synth__design__instance__count"]),
        "1_synth.json", as_int=True)
    stat = _read(reports / "synth_stat.txt")
    if stat:
        ys = parse_yosys_stat(stat)
        put("synth_cell_area_um2", ys.get("area_um2"), "synth_stat.txt")
        put("synth_cell_count", ys.get("cell_count"), "synth_stat.txt", as_int=True)
    if final:
        put("cell_area_um2", _first(orfs, ["finish__design__instance__area__stdcell"]), "6_report.json")
        put("cell_count", _first(orfs, ["finish__design__instance__count__stdcell"]), "6_report.json", as_int=True)
        put("sequential_cells", _first(orfs, ["finish__design__instance__count__class:sequential_cell"]),
            "6_report.json", as_int=True)
    else:
        put("cell_area_um2", m.get("synth_cell_area_um2"), "1_synth.json")
        put("cell_count", m.get("synth_cell_count"), "1_synth.json", as_int=True)
    put("sequential_cells", _num(summary.get("register_count")), "openppa/summary.json", as_int=True)

    # ---- timing
    if final:
        ws = _first(orfs, ["finish__timing__setup__ws"])
        put("wns_ns", ws * tu if ws is not None else None, "6_report.json")
        tns = _first(orfs, ["finish__timing__setup__tns"])
        put("tns_ns", min(tns, 0.0) * tu if tns is not None else None, "6_report.json")
        put("setup_violations", _first(orfs, ["finish__timing__drv__setup_violation_count"]), "6_report.json", True)
        put("hold_violations", _first(orfs, ["finish__timing__drv__hold_violation_count"]), "6_report.json", True)
        fin = _read(reports / "6_finish.rpt")
        if fin:
            cpd = parse_finish_report(fin).get("critical_path_delay")
            put("critical_path_ns", cpd * tu if cpd and cpd > 0 else None, "6_finish.rpt")
    ws = _num(summary.get("worst_setup_slack_s"))
    put("wns_ns", ws * 1e9 if ws is not None else None, "openppa/summary.json")
    tns = _num(summary.get("tns_s"))
    put("tns_ns", min(tns, 0.0) * 1e9 if tns is not None else None, "openppa/summary.json")
    put("setup_violations", _num(summary.get("setup_violations")), "openppa/summary.json", True)
    put("hold_violations", _num(summary.get("hold_violations")), "openppa/summary.json", True)
    unit_ns = (_num(paths.get("time_unit_s")) or 1e-9) * 1e9
    setup_paths = [_path_ns(p, unit_ns) for p in paths.get("max") or []]
    hold_paths = [_path_ns(p, unit_ns) for p in paths.get("min") or []]
    if setup_paths:
        put("critical_path_ns", setup_paths[0]["arrival_ns"], "openppa/timing_paths.json")

    # ---- routing and power (implementation only)
    put("routing_violations", _first(orfs, ["detailedroute__route__drc_errors"]), "5_2_route.json", True)
    drc = _read(reports / "5_route_drc.rpt")
    if drc is not None:
        put("routing_violations", count_drc(drc), "5_route_drc.rpt", True)
    pw = _first(orfs, ["finish__power__total"])
    put("power_mw", pw * 1e3 if pw is not None else None, "6_report.json")

    # ---- where the numbers come from
    stage = "final" if final else (summary.get("stage") or ("synthesis" if orfs else None))
    if stage and stage != "final":
        stage = "synthesis" if str(stage).startswith("1_") else str(stage)
    if stage == "synthesis":
        notes.append("Timing is from the synthesized netlist: ideal clocks and no wire parasitics, "
                     "so it is optimistic compared with post-route timing.")
    if "power_mw" in m:
        notes.append("Power is an OpenSTA estimate at the typical corner with default switching activity; "
                     "it is not measured silicon power.")
    return {
        "metrics": m,
        "metric_stage": stage,
        "sources": src,
        "timing_paths": {"setup": setup_paths, "hold": hold_paths, "parasitics": paths.get("parasitics")},
        "gds": str(results / "6_final.gds") if (results / "6_final.gds").is_file() else None,
        "notes": notes,
    }


def _path_ns(p: dict[str, Any], unit_ns: float) -> dict[str, Any]:
    def ns(v):
        v = _num(v)
        return round(v * unit_ns, 6) if v is not None else None

    return {
        "startpoint": p.get("startpoint"),
        "endpoint": p.get("endpoint"),
        "slack_ns": ns(p.get("slack")),
        "arrival_ns": ns(p.get("arrival")),
        "points": [{"pin": q.get("pin"), "cell": q.get("cell"), "arrival_ns": ns(q.get("arrival"))}
                   for q in p.get("points") or []],
    }
