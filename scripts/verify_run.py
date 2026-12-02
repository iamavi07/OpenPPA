#!/usr/bin/env python3
"""Check that OpenPPA's numbers are the numbers the EDA tools reported.

    python scripts/verify_run.py RUN                       # one run
    python scripts/verify_run.py RUN --baseline NAME|RUN   # also re-check the comparison

RUN is a run id (runs/<id>) or a run directory. The script reads the raw tool
reports with its own regular expressions (not OpenPPA's parsers) and compares
them with run.json. It also counts flip-flops directly in the routed netlist
and re-computes the regression percentages by hand.

Each check prints PASS, WARN (explainable or not applicable) or FAIL.
Exit code 1 if any check fails. See docs/VERIFICATION.md.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
# Flip-flop / latch cell names of the open platforms (nangate45: DFF*, SDFF*, DLH*, DLL*;
# sky130: *df*, *dl*).
SEQ_CELL = re.compile(r"^(S?DFF\w*|DL[HL]_\w+|\w*__(s?df|dl|ed)\w*)$")


class Checks:
    def __init__(self, title: str):
        self.title, self.rows = title, []

    def add(self, status: str, name: str, detail: str = "") -> None:
        self.rows.append((status, name, detail))

    def same(self, name: str, ours, raw, rel=1e-3, abs_tol=0.0, unit="") -> None:
        if ours is None or raw is None:
            self.add("WARN", name, f"not available (openppa={ours}, report={raw})")
            return
        ok = math.isclose(float(ours), float(raw), rel_tol=rel, abs_tol=abs_tol)
        self.add("PASS" if ok else "FAIL", name, f"openppa={float(ours):.6g}{unit}  report={float(raw):.6g}{unit}")

    def show(self) -> int:
        print(f"\n== {self.title}")
        for s, n, d in self.rows:
            print(f"  {s:4s}  {n:44s} {d}")
        fails = sum(s == "FAIL" for s, _, _ in self.rows)
        warns = sum(s == "WARN" for s, _, _ in self.rows)
        print(f"  -> {len(self.rows) - fails - warns} passed, {warns} warnings, {fails} failed")
        return fails


def read(p: Path) -> str:
    try:
        return p.read_text(errors="replace")
    except OSError:
        return ""


def section(text: str, title: str) -> str:
    m = re.search(rf"^{re.escape(title)}\s*\n-+\n(.*?)(?:\n=+|\Z)", text, flags=re.M | re.S)
    return m.group(1) if m else ""


def load(ref: str) -> dict:
    p = Path(ref)
    if not (p / "run.json").is_file():
        p = ROOT / "runs" / ref
    if (p / "run.json").is_file():
        rec = json.loads((p / "run.json").read_text())
        rec["run_dir"] = str(p.resolve())
        return rec
    b = ROOT / "baselines" / f"{ref}.json"
    if b.is_file():
        return json.loads(b.read_text())
    raise SystemExit(f"'{ref}' is neither a run nor a baseline")


def verify_run(rec: dict) -> int:
    run_dir = Path(rec["run_dir"])
    c = Checks(f"run {rec['run_id']}  ({rec['design_name']} {rec.get('label', '')}, {rec['platform']}, "
               f"{rec['clock_period_ns']} ns)")
    m = rec.get("metrics") or {}
    tu = 0.001 if rec["platform"] == "asap7" else 1.0
    tail = Path(rec["platform"]) / rec["design_name"] / "base"
    logs, reps, res = run_dir / "logs" / tail, run_dir / "reports" / tail, run_dir / "results" / tail
    full = (rec.get("config") or {}).get("run_physical_design", True)

    # ---------------------------------------------------------- flow status
    c.add("PASS" if rec["status"] == "completed" else "FAIL", "flow completed", rec["status"])
    for s in rec["stages"]:
        out = {"synthesis": "1_synth.odb", "floorplan": "2_floorplan.odb", "placement": "3_place.odb",
               "cts": "4_cts.odb", "routing": "5_route.odb", "finish": "6_final.gds"}[s["key"]]
        exists = (res / out).is_file() and (res / out).stat().st_size > 0
        if s["status"] == "completed":
            c.add("PASS" if exists else "FAIL", f"stage '{s['label']}' produced {out}", "" if exists else "missing")
    errors = []
    for f in sorted((run_dir / "console").glob("*.log")):
        errors += [ln for ln in read(f).splitlines() if ln.lstrip().startswith("[ERROR")]
    c.add("PASS" if not errors or rec["status"] != "completed" else "FAIL", "no [ERROR] lines in the tool output",
          f"{len(errors)} found" + (f": {errors[0][:80]}" if errors else ""))

    # --------------------------------------------------------- synthesis
    stat = read(reps / "synth_stat.txt")
    sm = re.search(rf"^\s*(\d+)\s+({NUM})(?:\s+\d+\s+{NUM})?\s+cells\s*$", stat, flags=re.M)
    c.same("synthesis cell count = Yosys stat", m.get("synth_cell_count"), int(sm.group(1)) if sm else None, rel=0)
    ca = re.search(rf"Chip area for (?:top )?module.*?:\s*({NUM})", stat)
    c.same("synthesis cell area = Yosys stat", m.get("synth_cell_area_um2"),
           float(ca.group(1)) if ca else (float(sm.group(2)) if sm else None), rel=1e-3, unit=" µm²")

    if full and rec["status"] == "completed":
        # ---------------------------------------------------- area, cells
        rlog = read(logs / "6_report.log")
        da = re.findall(rf"Design area ({NUM}) um\^2", rlog)
        c.same("cell area = report_design_area", m.get("cell_area_um2"), float(da[-1]) if da else None,
               rel=0, abs_tol=0.51, unit=" µm²")
        tot = re.search(r"^\s*Total\s+(\d+)\s+" + NUM, section(rlog, "") or rlog, flags=re.M)
        fill = re.search(r"^\s*Fill cell\s+(\d+)", rlog, flags=re.M)
        if tot:
            c.same("cell count = cell type report (total − fill)", m.get("cell_count"),
                   int(tot.group(1)) - (int(fill.group(1)) if fill else 0), rel=0)
        netlist = read(res / "6_final.v")
        masters = re.findall(r"^\s*([A-Za-z_][\w]*)\s+(?:\\\S+|[\w$\[\].]+)\s*\(", netlist, flags=re.M)
        seq = sum(1 for x in masters if SEQ_CELL.match(x))
        c.same("sequential cells = flip-flops in 6_final.v", m.get("sequential_cells"), seq if masters else None, rel=0)

        # --------------------------------------------------------- timing
        fin = read(reps / "6_finish.rpt")
        ws = re.search(rf"worst slack max ({NUM})", fin)
        c.same("WNS = 6_finish.rpt worst slack", m.get("wns_ns"), float(ws.group(1)) * tu if ws else None,
               rel=0, abs_tol=0.006, unit=" ns")
        tns = re.search(rf"tns max ({NUM})", fin)
        c.same("TNS = 6_finish.rpt tns", m.get("tns_ns"), min(float(tns.group(1)), 0) * tu if tns else None,
               rel=0.01, abs_tol=0.006, unit=" ns")
        cp = re.search(rf"^({NUM})", section(fin, "finish critical path delay"), flags=re.M)
        c.same("critical path delay = 6_finish.rpt", m.get("critical_path_ns"),
               float(cp.group(1)) * tu if cp else None, rel=1e-3, unit=" ns")
        pw = re.search(rf"^Total\s+{NUM}\s+{NUM}\s+{NUM}\s+({NUM})", fin, flags=re.M)
        c.same("power = report_power total", m.get("power_mw"), float(pw.group(1)) * 1e3 if pw else None,
               rel=0.01, unit=" mW")
        drc = read(reps / "5_route_drc.rpt")
        c.same("routing violations = 5_route_drc.rpt", m.get("routing_violations"),
               len(re.findall(r"violation type:", drc, flags=re.I)) if (reps / "5_route_drc.rpt").is_file() else None,
               rel=0)
        for step in ("4_rsz_lec_check", "6_final_lec_check"):
            t = read(logs / f"{step}.log")
            if not t:
                c.add("WARN", f"equivalence check {step}", "not run for this platform")
            else:
                ok = "Circuits are IDENTICAL" in t and "Found difference" not in t
                c.add("PASS" if ok else "FAIL", f"equivalence check {step}",
                      "Kepler-Formal: Circuits are IDENTICAL" if ok else "differences found")
        gds = res / "6_final.gds"
        c.add("PASS" if gds.is_file() and gds.stat().st_size > 1000 else "FAIL", "GDSII written",
              f"{gds.stat().st_size if gds.is_file() else 0} bytes")

    # ------------------------------------------------- internal consistency
    paths = (rec.get("timing_paths") or {}).get("setup") or []
    if paths and m.get("wns_ns") is not None:
        c.same("WNS = slack of the worst extracted path", m["wns_ns"], paths[0]["slack_ns"], rel=0, abs_tol=0.002, unit=" ns")
        c.same("critical path = arrival of that path", m.get("critical_path_ns"), paths[0]["arrival_ns"],
               rel=0, abs_tol=0.002, unit=" ns")
    if m.get("wns_ns") is not None and m.get("setup_violations") is not None:
        ok = (m["wns_ns"] < 0) == (m["setup_violations"] > 0)
        c.add("PASS" if ok else "FAIL", "WNS < 0 exactly when setup violations > 0",
              f"WNS={m['wns_ns']:.4g} ns, violations={m['setup_violations']}")
    if m.get("tns_ns") is not None and m.get("wns_ns") is not None:
        ok = m["tns_ns"] <= min(m["wns_ns"], 0) + 1e-6
        c.add("PASS" if ok else "FAIL", "TNS ≤ min(WNS, 0)", f"TNS={m['tns_ns']:.4g}, WNS={m['wns_ns']:.4g}")
    if m.get("cell_area_um2") and m.get("synth_cell_area_um2") and rec.get("metric_stage") == "final":
        g = m["cell_area_um2"] / m["synth_cell_area_um2"] - 1
        c.add("PASS" if -0.05 < g < 1.0 else "WARN", "final area vs synthesis area", f"{g * 100:+.1f}% (buffers, taps)")
    return c.show()


def verify_comparison(base: dict, new: dict) -> int:
    """Recompute the comparison by hand and check OpenPPA's verdict."""
    from openppa.regression import Thresholds, compare

    th = Thresholds.load()
    cmp = compare(base, new, th)
    c = Checks(f"comparison {base['run_id']} -> {new['run_id']}: OpenPPA says {cmp.status}")
    bm, nm = base["metrics"], new["metrics"]
    flagged = []
    for metric, lim in th.limits.items():
        b, n = bm.get(metric), nm.get(metric)
        ch = cmp.change(metric)
        if b is None or n is None:
            continue
        if metric not in ("wns_ns", "tns_ns") and b:
            c.same(f"{metric} change %", ch.delta_pct, (n - b) / abs(b) * 100, rel=1e-9, abs_tol=1e-9, unit=" %")
        worse = (n - b) if metric not in ("wns_ns", "tns_ns") else (b - n)
        over = (("max_increase_pct" in lim and b and worse / abs(b) * 100 > lim["max_increase_pct"] + 1e-9)
                or ("max_increase" in lim and worse > lim["max_increase"] + 1e-9)
                or ("max_decrease" in lim and worse > lim["max_decrease"] + 1e-9))
        if over:
            flagged.append(metric)
        c.add("PASS" if bool(over) == ch.regression else "FAIL", f"{metric} flagged = {bool(over)}",
              f"limit {lim}")
    fail = (new["status"] != "completed"
            or (bm.get("wns_ns", -1) >= 0 > nm.get("wns_ns", 0))
            or (bm.get("routing_violations") == 0 and (nm.get("routing_violations") or 0) > 0))
    expected = "FAIL" if fail else "REVIEW" if flagged else "PASS"
    c.add("PASS" if expected == cmp.status else "FAIL", "overall verdict", f"expected {expected}, got {cmp.status}")
    return c.show()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run")
    ap.add_argument("--baseline", help="baseline name or run id; also verify the comparison")
    a = ap.parse_args()
    rec = load(a.run)
    fails = verify_run(rec)
    if a.baseline:
        fails += verify_comparison(load(a.baseline), rec)
    print(f"\nOVERALL: {'FAIL' if fails else 'PASS'} ({fails} failed checks)")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
