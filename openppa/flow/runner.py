"""Run one configuration through the flow, stage by stage, and record everything.

Run directory layout (runs/<run_id>/):
    run.json         status of every stage, metrics, tool versions (updated live)
    config.yaml      the resolved configuration of this run
    config.mk        ORFS design configuration generated from it
    constraint.sdc   timing constraints generated from it
    src/             copy of the RTL that was implemented
    console/         console output of each stage (one log per stage)
    logs/ reports/ results/ objects/   ORFS output tree
    openppa/         OpenPPA's timing extraction (summary.json, timing_paths.json)
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from openppa import PROJECT_ROOT
from openppa.config import ConfigError, FlowConfig, load_config, save_config
from openppa.flow.backend import Backend, run_process
from openppa.flow.orfs import write_orfs_inputs
from openppa.flow.stages import stages_for
from openppa.metrics import extract, orfs_dirs

RUNNING, COMPLETED, FAILED, TIMEOUT, CANCELLED = "running", "completed", "failed", "timeout", "cancelled"
PENDING, SKIPPED = "pending", "skipped"


def runs_root() -> Path:
    return Path(os.environ.get("OPENPPA_RUNS", PROJECT_ROOT / "runs"))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_run_id(cfg: FlowConfig, root: Path) -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = "-".join(x for x in (cfg.design_name, cfg.label, stamp) if x)
    run_id, n = base, 1
    while (root / run_id).exists():
        n += 1
        run_id = f"{base}-{n}"
    return run_id


def save_record(rec: dict[str, Any]) -> None:
    path = Path(rec["run_dir"]) / "run.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, indent=2, default=str))
    tmp.replace(path)


def load_run(run: str | Path, root: Path | None = None) -> dict[str, Any]:
    """Load a run by id or directory."""
    p = Path(run)
    if not (p / "run.json").is_file():
        p = (root or runs_root()) / str(run)
    f = p / "run.json"
    if not f.is_file():
        raise KeyError(f"run '{run}' not found")
    rec = json.loads(f.read_text())
    rec["run_dir"] = str(p.resolve())
    return rec


def list_runs(root: Path | None = None) -> list[dict[str, Any]]:
    root = root or runs_root()
    out = []
    for d in sorted(root.glob("*/run.json")) if root.is_dir() else []:
        try:
            out.append(load_run(d.parent))
        except (json.JSONDecodeError, KeyError):
            continue
    return sorted(out, key=lambda r: r.get("started_at") or "")


def _error_text(log: Path, limit: int = 12) -> str:
    try:
        lines = log.read_text(errors="replace").splitlines()
    except OSError:
        return ""
    hits = [ln for ln in lines if "[ERROR" in ln or re.search(r"\bError\b|ERROR:", ln)]
    return "\n".join((hits or lines)[-limit:])


def _yosys_version(run_dir: Path, cfg: FlowConfig) -> str | None:
    logs, _, _ = orfs_dirs(run_dir, cfg.platform, cfg.design_name)
    for name in ("1_2_yosys.log", "1_1_yosys_canonicalize.log", "1_synth.log"):
        t = (logs / name)
        if t.is_file():
            m = re.search(r"Yosys (\S+)", t.read_text(errors="replace")[:4000])
            if m:
                return m.group(1)
    return None


def _synth_cell_count(run_dir: Path, cfg: FlowConfig) -> int | None:
    logs, _, _ = orfs_dirs(run_dir, cfg.platform, cfg.design_name)
    try:
        d = json.loads((logs / "1_synth.json").read_text())
    except (OSError, json.JSONDecodeError):
        return None
    v = d.get("synth__design__instance__count__stdcell", d.get("synth__design__instance__count"))
    return int(v) if isinstance(v, (int, float)) else None


def execute(cfg: FlowConfig, backend: Backend, root: Path | None = None, run_id: str | None = None,
            cancel: threading.Event | None = None,
            on_update: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    root = Path(root or runs_root()).resolve()
    root.mkdir(parents=True, exist_ok=True)
    run_id = run_id or new_run_id(cfg, root)
    run_dir = root / run_id
    if (run_dir / "run.json").exists():
        raise ConfigError(f"run '{run_id}' already exists")
    run_dir.mkdir(parents=True, exist_ok=True)
    stages = stages_for(cfg.run_physical_design)
    rec: dict[str, Any] = {
        "run_id": run_id,
        "run_dir": str(run_dir),
        "design_name": cfg.design_name,
        "label": cfg.label,
        "top_module": cfg.top_module,
        "platform": cfg.platform,
        "clock_period_ns": cfg.clock_period,
        "config_file": str(cfg.source_file) if cfg.source_file else None,
        "config": cfg.to_dict(),
        "status": RUNNING,
        "pid": os.getpid(),
        "backend": backend.name,
        "tool_versions": {},
        "started_at": _now(),
        "finished_at": None,
        "runtime_s": None,
        "stages": [{"key": s.key, "label": s.label, "tool": s.tool, "description": s.description,
                    "status": PENDING, "started_at": None, "runtime_s": None,
                    "log": f"console/{i + 1}_{s.key}.log", "error": None} for i, s in enumerate(stages)],
        "metrics": {}, "metric_stage": None, "metric_sources": {}, "timing_paths": {}, "notes": [],
        "error": None,
    }

    def update() -> None:
        save_record(rec)
        if on_update:
            on_update(rec)

    update()
    t0 = time.monotonic()
    deadline = t0 + cfg.timeout_minutes * 60
    try:
        save_config(cfg, run_dir / "config.yaml")
        files = write_orfs_inputs(cfg, run_dir)
        problem = getattr(backend, "check_run_dir", lambda d: None)(run_dir)
        if problem:
            raise ConfigError(problem)
        rec["tool_versions"] = backend.tool_versions()
        _, _, results = orfs_dirs(run_dir, cfg.platform, cfg.design_name)
        for stage, srec in zip(stages, rec["stages"]):
            if cancel is not None and cancel.is_set():
                rec["status"] = CANCELLED
                break
            srec["status"], srec["started_at"] = RUNNING, _now()
            update()
            tag = f"{run_id}-{stage.key}"
            res = run_process(backend.stage_command(run_dir, files["config_mk"], stage.make_target, tag),
                              run_dir / srec["log"], max(1.0, deadline - time.monotonic()), cancel,
                              on_stop=lambda t=tag: backend.stop(t))
            srec["runtime_s"] = round(res.seconds, 1)
            ok = res.returncode == 0 and (results / stage.output).is_file()
            if stage.key == "synthesis":
                v = _yosys_version(run_dir, cfg)
                if v:
                    rec["tool_versions"]["yosys"] = v
                if ok and _synth_cell_count(run_dir, cfg) == 0:
                    ok = False
                    res.returncode = res.returncode or 1
                    (run_dir / srec["log"]).open("a").write(
                        "[ERROR OPENPPA-1] synthesis produced an empty netlist (0 cells). The top module "
                        "probably has no outputs, or all logic is unobservable and was optimised away.\n")
            if ok:
                srec["status"] = COMPLETED
                update()
                continue
            srec["status"] = TIMEOUT if res.timed_out else CANCELLED if res.cancelled else FAILED
            srec["error"] = ("flow exceeded timeout_minutes" if res.timed_out else "cancelled" if res.cancelled
                             else _error_text(run_dir / srec["log"]) or
                             f"make exited with {res.returncode} but {stage.output} is missing")
            rec["status"] = srec["status"]
            rec["error"] = f"{stage.label}: {srec['error']}"
            break
        else:
            rec["status"] = COMPLETED
        for srec in rec["stages"]:
            if srec["status"] == PENDING:
                srec["status"] = SKIPPED
        update()

        # Timing extraction runs even after a failure: the stages that finished
        # still give useful numbers (e.g. synthesis area and pre-layout timing).
        if rec["status"] != CANCELLED and (results / "1_synth.odb").is_file():
            xlog = run_dir / "console" / "extract.log"
            xr = run_process(backend.extract_command(run_dir, files["config_mk"], f"{run_id}-extract"), xlog,
                             max(120.0, deadline - time.monotonic()), cancel,
                             on_stop=lambda: backend.stop(f"{run_id}-extract"))
            if xr.returncode != 0:
                rec["notes"].append("timing extraction script failed; see console/extract.log")
        x = extract(run_dir, cfg.platform, cfg.design_name, cfg.clock_period)
        rec["metrics"], rec["metric_stage"], rec["metric_sources"] = x["metrics"], x["metric_stage"], x["sources"]
        rec["timing_paths"], rec["gds"] = x["timing_paths"], x["gds"]
        rec["notes"] += x["notes"]
    except ConfigError as e:
        rec["status"], rec["error"] = FAILED, str(e)
    except Exception as e:  # noqa: BLE001 - recorded on the run instead of lost
        rec["status"], rec["error"] = FAILED, f"{type(e).__name__}: {e}"
    rec["finished_at"] = _now()
    rec["runtime_s"] = round(time.monotonic() - t0, 1)
    rec["pid"] = None
    update()
    return rec


def run_config_file(path: str | Path, backend: Backend, root: Path | None = None, **kw) -> dict[str, Any]:
    return execute(load_config(path), backend, root, **kw)
