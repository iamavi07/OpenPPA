"""OpenPPA command line.

    openppa doctor                              check the tools
    openppa run CONFIG [--set key=value]        run the flow for one configuration
    openppa runs | show RUN                     run history / one run's metrics
    openppa baseline set RUN [--name N]         save a run as the reference result
    openppa baseline list
    openppa compare BASELINE NEW                compare two runs (baseline name or run id)
    openppa check CONFIG [--baseline N]         run + compare against the baseline (CI regression test)
    openppa report RUN [--baseline N]           write the HTML report
    openppa dashboard                           start the Streamlit dashboard

Exit codes of `compare` and `check`: 0 PASS, 1 REVIEW (threshold exceeded), 2 FAIL.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import yaml

from openppa import PROJECT_ROOT, __version__
from openppa.config import ConfigError, IMPLEMENTATION_KEYS, config_from_dict, load_config
from openppa.flow.backend import make_backend
from openppa.flow.runner import execute, list_runs, load_run, runs_root
from openppa.metrics import METRICS, PRIMARY, fmt_value
from openppa.regression import Thresholds, compare, list_baselines, load_baseline, save_baseline


def _reports_dir() -> Path:
    return PROJECT_ROOT / "reports"


def apply_overrides(path: Path, sets: list[str] | None):
    """Load a config, applying --set key=value (implementation keys may be given directly)."""
    if not sets:
        return load_config(path)
    data = yaml.safe_load(Path(path).read_text()) or {}
    for item in sets:
        key, sep, raw = item.partition("=")
        if not sep:
            raise ConfigError(f"--set expects key=value, got '{item}'")
        value = yaml.safe_load(raw)
        if key in IMPLEMENTATION_KEYS:
            data.setdefault("implementation", {})[key] = value
        elif key.startswith("top_parameters."):
            data.setdefault("top_parameters", {})[key.split(".", 1)[1]] = value
        else:
            data[key] = value
    return config_from_dict(data, Path(path).resolve().parent, source_file=Path(path).resolve())


def _resolve(ref: str) -> dict[str, Any]:
    """A baseline name or a run id."""
    try:
        return load_baseline(ref)
    except KeyError:
        pass
    try:
        return load_run(ref)
    except KeyError:
        raise KeyError(f"'{ref}' is neither a baseline name nor a run id") from None


def _fmt(v, unit=""):
    return fmt_value(v, unit)


def _print_metrics(rec: dict[str, Any]) -> None:
    m = rec.get("metrics") or {}
    print(f"\nMetrics ({rec.get('metric_stage')}):")
    for k in PRIMARY + [k for k in METRICS if k not in PRIMARY]:
        if k in m:
            print(f"  {METRICS[k].label:28s} {_fmt(m[k], METRICS[k].unit)}")
    for n in rec.get("notes") or []:
        print(f"  note: {n}")


def _run(cfg, args) -> dict[str, Any]:
    backend = make_backend(args.backend, extra_mounts=cfg.include_dirs)
    problems = backend.check()
    if problems:
        raise SystemExit("backend not ready:\n  - " + "\n  - ".join(problems))
    cancel = threading.Event()

    def _stop(*_):
        print("\nstopping: cancelling the running stage...", flush=True)
        cancel.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    seen: dict[str, str] = {}

    def progress(rec):
        for s in rec["stages"]:
            if seen.get(s["key"]) != s["status"] and s["status"] != "pending":
                seen[s["key"]] = s["status"]
                rt = f" ({s['runtime_s']:.0f} s)" if s.get("runtime_s") is not None else ""
                print(f"  {s['label']:26s} {s['status']}{rt}", flush=True)

    print(f"run {getattr(args, 'run_id', None) or '(new)'}: {cfg.design_name} {cfg.label} top={cfg.top_module} "
          f"platform={cfg.platform} clock={cfg.clock_period:g} ns backend={backend.name}", flush=True)
    rec = execute(cfg, backend, runs_root(), run_id=getattr(args, "run_id", None), cancel=cancel, on_update=progress)
    print(f"\n{rec['run_id']}: {rec['status']} in {rec['runtime_s']:.0f} s  ->  {rec['run_dir']}")
    if rec.get("error"):
        print(f"error: {rec['error']}", file=sys.stderr)
    _print_metrics(rec)
    return rec


def _print_comparison(c) -> None:
    print(f"\nComparison: baseline {c.baseline_id}  ->  new {c.new_id}")
    print(f"  {'Metric':28s} {'Baseline':>14s} {'New':>14s} {'Change':>10s}  Result")
    for ch in c.changes:
        if ch.direction == "n/a" and ch.metric not in PRIMARY:
            continue
        chg = (f"{ch.delta_pct:+.1f}%" if ch.delta_pct is not None
               else f"{ch.delta:+.4g}" if ch.delta is not None else "–")
        flag = "  REGRESSION" if ch.regression else ""
        print(f"  {ch.label:28s} {_fmt(ch.baseline, ch.unit):>14s} {_fmt(ch.new, ch.unit):>14s} {chg:>10s}  "
              f"{ch.direction}{flag}")
    print("\nFindings:")
    for f in c.findings:
        print(f"  - {f}")
    for f in c.failures:
        print(f"  FAIL: {f}")
    for r in c.regressions:
        print(f"  REVIEW: {r}")
    for w in c.warnings:
        print(f"  warning: {w}")
    print(f"\nRESULT: {c.status}")


# ------------------------------------------------------------------ commands
def cmd_doctor(args) -> int:
    print(f"OpenPPA {__version__}, Python {sys.version.split()[0]}")
    for tool in ("docker", "colima", "yosys", "iverilog", "git"):
        print(f"  {tool:9s} {shutil.which(tool) or 'not found'}")
    b = make_backend(args.backend)
    problems = b.check()
    print(f"\nbackend '{b.name}': {'ready' if not problems else 'NOT ready'}")
    for p in problems:
        print(f"  - {p}")
    if not problems:
        print(f"  {b.tool_versions()}")
    return 0 if not problems else 1


def cmd_run(args) -> int:
    rec = _run(apply_overrides(Path(args.config), args.set), args)
    if args.html:
        from openppa import report

        print(f"report: {report.write(rec, Path(args.html))}")
    return 0 if rec["status"] == "completed" else 1


def cmd_runs(args) -> int:
    runs = [r for r in list_runs() if not args.design or r["design_name"] == args.design]
    if not runs:
        print("no runs yet")
        return 0
    print(f"{'run id':40s} {'status':10s} {'clock':>7s} {'area µm²':>10s} {'cells':>6s} {'crit ns':>8s} {'WNS ns':>8s} {'TNS ns':>8s}")
    for r in runs:
        m = r.get("metrics") or {}
        print(f"{r['run_id']:40s} {r['status']:10s} {r.get('clock_period_ns', 0):>7g} "
              f"{_fmt(m.get('cell_area_um2')):>10s} {_fmt(m.get('cell_count')):>6s} "
              f"{_fmt(m.get('critical_path_ns')):>8s} {_fmt(m.get('wns_ns')):>8s} {_fmt(m.get('tns_ns')):>8s}")
    return 0


def cmd_show(args) -> int:
    rec = load_run(args.run)
    print(f"{rec['run_id']}: {rec['status']} ({rec['design_name']} {rec.get('label', '')}, {rec['platform']}, "
          f"clock {rec['clock_period_ns']} ns)")
    for s in rec["stages"]:
        print(f"  {s['label']:26s} {s['status']:10s} {_fmt(s.get('runtime_s'), 's')}")
    if rec.get("error"):
        print(f"error: {rec['error']}")
    _print_metrics(rec)
    if args.json:
        print(json.dumps(rec["metrics"], indent=2))
    return 0


def cmd_baseline(args) -> int:
    if args.action == "set":
        rec = load_run(args.run)
        if rec["status"] != "completed" and not args.force:
            raise SystemExit(f"run {rec['run_id']} is '{rec['status']}'; use --force to save it as a baseline anyway")
        path = save_baseline(rec, args.name)
        print(f"baseline '{args.name or rec['design_name']}' = {rec['run_id']}  ({path})")
    elif args.action == "list":
        bls = list_baselines()
        if not bls:
            print("no baselines yet (openppa baseline set <run_id>)")
        for b in bls:
            m = b.get("metrics") or {}
            print(f"{b['baseline_name']:16s} run={b['run_id']:36s} area={_fmt(m.get('cell_area_um2'), 'µm²')} "
                  f"crit={_fmt(m.get('critical_path_ns'), 'ns')} WNS={_fmt(m.get('wns_ns'), 'ns')} "
                  f"saved {b['baseline_saved_at']}")
    elif args.action == "show":
        b = load_baseline(args.run)
        print(json.dumps({k: b[k] for k in ("baseline_name", "run_id", "status", "clock_period_ns", "metrics")}, indent=2))
    return 0


def _thresholds(args) -> Thresholds:
    return Thresholds.load(args.thresholds) if args.thresholds else Thresholds.load()


def _write_reports(rec, cmp, base, args) -> None:
    from openppa import report

    out = Path(args.html) if getattr(args, "html", None) else _reports_dir() / f"{rec['run_id']}_vs_{cmp.baseline_id}.html"
    print(f"report: {report.write(rec, out, cmp, base)}")
    if getattr(args, "json", None):
        Path(args.json).write_text(json.dumps(cmp.to_dict(), indent=2, default=str))
        print(f"json:   {args.json}")


def cmd_compare(args) -> int:
    base, new = _resolve(args.baseline), _resolve(args.new)
    c = compare(base, new, _thresholds(args))
    _print_comparison(c)
    _write_reports(new, c, base, args)
    return c.exit_code


def cmd_check(args) -> int:
    cfg = apply_overrides(Path(args.config), args.set)
    name = args.baseline or cfg.design_name
    base = load_baseline(name)  # fail early, before running the flow
    th = _thresholds(args)
    rec = _run(cfg, args)
    c = compare(base, rec, th)
    _print_comparison(c)
    _write_reports(rec, c, base, args)
    return c.exit_code


def cmd_report(args) -> int:
    from openppa import report

    rec = load_run(args.run)
    cmp = base = None
    if args.baseline:
        base = _resolve(args.baseline)
        cmp = compare(base, rec, _thresholds(args))
    out = Path(args.out) if args.out else _reports_dir() / (
        f"{rec['run_id']}_vs_{cmp.baseline_id}.html" if cmp else f"{rec['run_id']}.html")
    print(report.write(rec, out, cmp, base))
    return 0


def cmd_dashboard(args) -> int:
    app = Path(__file__).parent / "dashboard.py"
    print(f"OpenPPA dashboard: http://{args.host}:{args.port}")
    return subprocess.call([sys.executable, "-m", "streamlit", "run", str(app), "--server.address", args.host,
                            "--server.port", str(args.port), "--server.headless", "true",
                            "--browser.gatherUsageStats", "false"], env=dict(os.environ))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="openppa", description="Automated EDA flow execution, regression testing "
                                                            "and PPA reporting (Yosys + OpenROAD)")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("doctor", help="check that the EDA tools are available")
    s.add_argument("--backend", choices=["docker", "local"])
    s.set_defaults(fn=cmd_doctor)

    def run_opts(s):
        s.add_argument("config", help="configuration YAML (see configs/)")
        s.add_argument("--set", action="append", metavar="KEY=VALUE",
                       help="override a setting, e.g. clock_period=5 or core_utilization=50")
        s.add_argument("--backend", choices=["docker", "local"])
        s.add_argument("--run-id")

    s = sub.add_parser("run", help="run the EDA flow for one configuration")
    run_opts(s)
    s.add_argument("--html", help="also write the HTML report to this path")
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("runs", help="list previous runs")
    s.add_argument("--design")
    s.set_defaults(fn=cmd_runs)

    s = sub.add_parser("show", help="show one run")
    s.add_argument("run")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_show)

    s = sub.add_parser("baseline", help="manage baselines")
    s.add_argument("action", choices=["set", "list", "show"])
    s.add_argument("run", nargs="?", help="run id (set) or baseline name (show)")
    s.add_argument("--name", help="baseline name (default: the design name)")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_baseline)

    s = sub.add_parser("compare", help="compare a new run with a baseline")
    s.add_argument("baseline", help="baseline name or run id")
    s.add_argument("new", help="run id (or baseline name)")
    s.add_argument("--thresholds", help="thresholds YAML (default configs/thresholds.yaml)")
    s.add_argument("--html", help="HTML report path")
    s.add_argument("--json", help="write the comparison as JSON")
    s.set_defaults(fn=cmd_compare)

    s = sub.add_parser("check", help="run a configuration and compare it with its baseline")
    run_opts(s)
    s.add_argument("--baseline", help="baseline name (default: the config's design_name)")
    s.add_argument("--thresholds")
    s.add_argument("--html")
    s.add_argument("--json")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("report", help="write the HTML report of a run")
    s.add_argument("run")
    s.add_argument("--baseline", help="baseline name or run id to compare against")
    s.add_argument("--thresholds")
    s.add_argument("--out")
    s.set_defaults(fn=cmd_report)

    s = sub.add_parser("dashboard", help="start the Streamlit dashboard")
    s.add_argument("--host", default="127.0.0.1", help="bind address (default: this machine only)")
    s.add_argument("--port", type=int, default=8501)
    s.set_defaults(fn=cmd_dashboard)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.fn(args) or 0)
    except (ConfigError, KeyError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
