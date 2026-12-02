"""Module 4: regression and design comparison engine.

    baseline run  ─┐
                   ├─> compare() -> per-metric change, direction, threshold check
    new run       ─┘               -> findings in plain words -> PASS / REVIEW / FAIL

* PASS    - nothing got worse beyond its threshold.
* REVIEW  - at least one metric regressed beyond its threshold (flagged for review).
* FAIL    - the new run did not complete, or it introduced timing or routing
            violations the baseline did not have (see `fail_on` in thresholds.yaml).

Baselines are snapshots of a run's run.json kept in baselines/<name>.json,
so they survive deleting the run directory and can be committed to git as
the reference ("golden") results.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from openppa import PROJECT_ROOT
from openppa.metrics import METRICS, fmt_value

PASS, REVIEW, FAIL = "PASS", "REVIEW", "FAIL"
EXIT_CODES = {PASS: 0, REVIEW: 1, FAIL: 2}

COMPARED = ["cell_area_um2", "cell_count", "sequential_cells", "critical_path_ns", "wns_ns", "tns_ns",
            "setup_violations", "hold_violations", "routing_violations", "power_mw",
            "synth_cell_area_um2", "synth_cell_count", "clock_period_ns"]

DEFAULT_THRESHOLDS_FILE = PROJECT_ROOT / "configs" / "thresholds.yaml"


# ------------------------------------------------------------------ thresholds
@dataclass
class Thresholds:
    limits: dict[str, dict[str, float]] = field(default_factory=dict)
    fail_on_flow_failure: bool = True
    fail_on_new_timing_violations: bool = True
    fail_on_new_routing_violations: bool = True

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Thresholds":
        limits = {}
        for metric, spec in (d.get("thresholds") or {}).items():
            if metric not in METRICS:
                raise ValueError(f"thresholds: unknown metric '{metric}'")
            if not isinstance(spec, dict) or not spec:
                raise ValueError(f"thresholds: '{metric}' needs max_increase_pct, max_increase or max_decrease")
            for k, v in spec.items():
                if k not in ("max_increase_pct", "max_increase", "max_decrease"):
                    raise ValueError(f"thresholds: '{metric}': unknown limit '{k}'")
                if float(v) < 0:
                    raise ValueError(f"thresholds: '{metric}': {k} must be >= 0")
            limits[metric] = {k: float(v) for k, v in spec.items()}
        f = d.get("fail_on") or {}
        return cls(limits, bool(f.get("flow_failure", True)), bool(f.get("new_timing_violations", True)),
                   bool(f.get("new_routing_violations", True)))

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Thresholds":
        path = Path(path or DEFAULT_THRESHOLDS_FILE)
        return cls.from_dict(yaml.safe_load(path.read_text()) or {})

    def describe(self, metric: str) -> str:
        lim = self.limits.get(metric) or {}
        unit = METRICS[metric].unit
        parts = []
        if "max_increase_pct" in lim:
            parts.append(f"+{lim['max_increase_pct']:g}%")
        if "max_increase" in lim:
            parts.append(f"+{lim['max_increase']:g}{(' ' + unit) if unit else ''}")
        if "max_decrease" in lim:
            parts.append(f"−{lim['max_decrease']:g}{(' ' + unit) if unit else ''}")
        return " / ".join(parts)


# ------------------------------------------------------------------ comparison
@dataclass
class MetricChange:
    metric: str
    label: str
    unit: str
    baseline: float | None
    new: float | None
    delta: float | None
    delta_pct: float | None
    direction: str          # improved | degraded | unchanged | changed | n/a
    regression: bool
    limit: str
    note: str = ""


@dataclass
class Comparison:
    baseline_id: str
    new_id: str
    status: str
    changes: list[MetricChange]
    findings: list[str]
    regressions: list[str]
    failures: list[str]
    warnings: list[str]
    baseline_status: str
    new_status: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def exit_code(self) -> int:
        return EXIT_CODES[self.status]

    def change(self, metric: str) -> MetricChange | None:
        return next((c for c in self.changes if c.metric == metric), None)


def _is_close(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 + 1e-6 * max(abs(a), abs(b))


def _compare_metric(metric: str, base: float | None, new: float | None, th: Thresholds) -> MetricChange:
    md = METRICS[metric]
    limit = th.describe(metric)
    if base is None or new is None:
        return MetricChange(metric, md.label, md.unit, base, new, None, None, "n/a", False, limit,
                            "not available in " + ("both runs" if base is None and new is None
                                                   else "the baseline" if base is None else "the new run"))
    delta = new - base
    pct = (delta / abs(base) * 100.0) if base != 0 else None
    if metric in ("wns_ns", "tns_ns"):
        pct = None  # percent of a slack is not meaningful
    if _is_close(base, new):
        direction = "unchanged"
    elif md.better is None:
        direction = "changed"
    else:
        worse = delta > 0 if md.better == "lower" else delta < 0
        direction = "degraded" if worse else "improved"
    regression = False
    lim = th.limits.get(metric) or {}
    if direction == "degraded":
        if "max_increase_pct" in lim and pct is not None and pct > lim["max_increase_pct"] + 1e-9:
            regression = True
        if "max_increase_pct" in lim and base == 0 and delta > 0:
            regression = True
        if "max_increase" in lim and delta > lim["max_increase"] + 1e-9:
            regression = True
        if "max_decrease" in lim and -delta > lim["max_decrease"] + 1e-9:
            regression = True
    return MetricChange(metric, md.label, md.unit, base, new, delta, pct, direction, regression, limit)


def _fmt(v: float | None, unit: str) -> str:
    return fmt_value(v, unit)


def _timing_verdict(by: dict[str, MetricChange]) -> str | None:
    """'improved' / 'degraded' / None for the overall timing of the new run.

    Meeting the constraint comes first: a run that newly violates timing is worse
    whatever its critical path delay. With different clock targets the delays are
    not comparable (the tools optimise harder for a tighter clock), so no verdict.
    """
    wns = by["wns_ns"]
    if wns.baseline is not None and wns.new is not None:
        if wns.baseline >= 0 > wns.new:
            return "degraded"
        if wns.new >= 0 > wns.baseline:
            return "improved"
    if by["clock_period_ns"].direction == "changed":
        return None
    for k in ("critical_path_ns", "wns_ns"):
        if by[k].direction in ("improved", "degraded"):
            return by[k].direction
    return None


def compare(baseline: dict[str, Any], new: dict[str, Any], thresholds: Thresholds | None = None) -> Comparison:
    th = thresholds or Thresholds.load()
    bm, nm = baseline.get("metrics") or {}, new.get("metrics") or {}
    changes = [_compare_metric(k, bm.get(k), nm.get(k), th) for k in COMPARED]
    by = {c.metric: c for c in changes}
    findings: list[str] = []
    warnings: list[str] = []
    failures: list[str] = []
    bstat, nstat = baseline.get("status", "unknown"), new.get("status", "unknown")

    # --- like-for-like checks
    for key, what in (("platform", "technology platform"), ("top_module", "top module")):
        if baseline.get(key) != new.get(key):
            warnings.append(f"Different {what}: {baseline.get(key)} vs {new.get(key)}.")
    if not _is_close(float(baseline.get("clock_period_ns") or 0), float(new.get("clock_period_ns") or 0)):
        warnings.append(f"Different clock constraint: {baseline.get('clock_period_ns')} ns vs "
                        f"{new.get('clock_period_ns')} ns. Timing (and power) are not like-for-like.")
    if baseline.get("metric_stage") != new.get("metric_stage"):
        warnings.append(f"Metrics come from different stages: baseline '{baseline.get('metric_stage')}', "
                        f"new '{new.get('metric_stage')}'.")
    bt, nt = baseline.get("tool_versions") or {}, new.get("tool_versions") or {}
    for k in sorted(set(bt) & set(nt)):
        if bt[k] != nt[k]:
            warnings.append(f"Different tool version ({k}): {bt[k]} vs {nt[k]}; differences may come from the tools.")
    bimpl = (baseline.get("config") or {}).get("implementation") or {}
    nimpl = (new.get("config") or {}).get("implementation") or {}
    if bimpl != nimpl:
        warnings.append(f"Different implementation settings: {bimpl} vs {nimpl}.")

    # --- hard failures
    if nstat != "completed" and th.fail_on_flow_failure:
        stage = next((s["label"] for s in new.get("stages", []) if s["status"] not in ("completed", "skipped")), "?")
        failures.append(f"The new run did not complete (status {nstat}, stopped at {stage}).")
    if bstat != "completed":
        warnings.append(f"The baseline run did not complete (status {bstat}).")
    wns = by["wns_ns"]
    if th.fail_on_new_timing_violations and wns.baseline is not None and wns.new is not None \
            and wns.baseline >= 0 > wns.new:
        failures.append(f"New timing violation: WNS went from {_fmt(wns.baseline, 'ns')} to {_fmt(wns.new, 'ns')}.")
    drc = by["routing_violations"]
    if th.fail_on_new_routing_violations and drc.baseline == 0 and (drc.new or 0) > 0:
        failures.append(f"New routing violations: {int(drc.new)} DRC errors after routing (baseline 0).")

    # --- findings in plain words
    for c in changes:
        if c.direction in ("n/a", "unchanged") or c.metric in ("clock_period_ns",):
            continue
        if c.metric.startswith("synth_") and by[c.metric.replace("synth_", "")].direction != "n/a":
            continue  # the final numbers already tell the story
        verb = {"lower": ("increased" if c.delta > 0 else "decreased"),
                "higher": ("increased" if c.delta > 0 else "decreased"),
                None: ("increased" if c.delta > 0 else "decreased")}[METRICS[c.metric].better]
        if c.metric in ("wns_ns", "tns_ns"):
            text = (f"{c.label} {'improved' if c.direction == 'improved' else 'worsened'} from "
                    f"{_fmt(c.baseline, c.unit)} to {_fmt(c.new, c.unit)}.")
        elif c.delta_pct is not None:
            quality = {"improved": " (improved)", "degraded": " (worse)", "changed": ""}[c.direction]
            if c.metric == "critical_path_ns":
                text = (f"Critical path delay {'improved' if c.direction == 'improved' else 'degraded'} by "
                        f"{abs(c.delta_pct):.1f}% ({_fmt(c.baseline, c.unit)} → {_fmt(c.new, c.unit)}).")
            else:
                text = f"{c.label} {verb} by {abs(c.delta_pct):.1f}%{quality}: {_fmt(c.baseline, c.unit)} → {_fmt(c.new, c.unit)}."
        else:
            text = f"{c.label} {verb} from {_fmt(c.baseline, c.unit)} to {_fmt(c.new, c.unit)}."
        if c.regression:
            text += f" Exceeds the {c.limit} threshold."
        findings.append(text)
    tv_b = (by["setup_violations"].baseline or 0) + (by["hold_violations"].baseline or 0)
    tv_n = (by["setup_violations"].new or 0) + (by["hold_violations"].new or 0)
    if by["setup_violations"].new is not None and tv_b != tv_n:
        findings.append(f"Timing violations {'reduced' if tv_n < tv_b else 'increased'}: "
                        f"{int(tv_b)} → {int(tv_n)} violating endpoints.")
    moved = ("improved", "degraded")
    area = next((by[k] for k in ("cell_area_um2", "cell_count") if by[k].direction in moved), by["cell_area_um2"])
    timing_dir = _timing_verdict(by)
    if timing_dir is None and by["clock_period_ns"].direction == "changed":
        findings.append("The clock constraints differ, so there is no overall area/timing verdict.")
    if area.direction in moved and timing_dir in moved:
        if area.direction == "degraded" and timing_dir == "improved":
            findings.append("Trade-off: the new version uses more area but achieves better timing.")
        elif area.direction == "improved" and timing_dir == "degraded":
            findings.append("Trade-off: the new version is smaller but its timing is worse.")
        elif area.direction == "improved":
            findings.append("The new version is better on both area and timing.")
        else:
            findings.append("The new version is worse on both area and timing.")
    if not findings:
        findings.append("No metric changed.")
    findings.append(f"Implementation status: baseline {bstat}, new run {nstat}.")

    regressions = [f"{c.label}: {_fmt(c.baseline, c.unit)} → {_fmt(c.new, c.unit)} "
                   f"({'%+.1f%%' % c.delta_pct if c.delta_pct is not None else ('%+.4g %s' % (c.delta, c.unit)).strip()}), "
                   f"threshold {c.limit}" for c in changes if c.regression]
    status = FAIL if failures else REVIEW if regressions else PASS
    return Comparison(baseline.get("run_id", "?"), new.get("run_id", "?"), status, changes, findings,
                      regressions, failures, warnings, bstat, nstat)


# ------------------------------------------------------------------ baselines
def baselines_dir() -> Path:
    return Path(os.environ.get("OPENPPA_BASELINES", PROJECT_ROOT / "baselines"))


def save_baseline(run: dict[str, Any], name: str | None = None, directory: Path | None = None) -> Path:
    name = name or run["design_name"]
    if not name.replace("_", "").replace("-", "").isalnum():
        raise ValueError("baseline name may contain only letters, digits, '_' and '-'")
    d = directory or baselines_dir()
    d.mkdir(parents=True, exist_ok=True)
    snap = {k: v for k, v in run.items() if k not in ("pid",)}
    snap["baseline_name"] = name
    snap["baseline_saved_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    path = d / f"{name}.json"
    path.write_text(json.dumps(snap, indent=2, default=str))
    return path


def load_baseline(name: str, directory: Path | None = None) -> dict[str, Any]:
    path = (directory or baselines_dir()) / f"{name}.json"
    if not path.is_file():
        raise KeyError(f"baseline '{name}' not found (create it with: openppa baseline set <run_id> --name {name})")
    return json.loads(path.read_text())


def list_baselines(directory: Path | None = None) -> list[dict[str, Any]]:
    d = directory or baselines_dir()
    return [json.loads(p.read_text()) for p in sorted(d.glob("*.json"))] if d.is_dir() else []
