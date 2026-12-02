"""Module 5: OpenPPA Streamlit dashboard.

Four sections:
  1. Design Input       select RTL and configuration, start a run
  2. Flow Execution     synthesis and physical-design status, logs
  3. PPA Analysis       area, timing and other metrics of a run
  4. Regression Report  baseline versus new run, regression warnings

Start with `openppa dashboard`. Every value shown is read from the reports
of real runs (runs/<run_id>/run.json, written by the flow runner).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yaml

from openppa import PROJECT_ROOT, jobs, report
from openppa.config import IMPLEMENTATION_KEYS, PLATFORMS, ConfigError, config_from_dict, list_configs, save_config
from openppa.flow.backend import make_backend
from openppa.flow.runner import list_runs, load_run, new_run_id, runs_root
from openppa.metrics import METRICS, label
from openppa.regression import Thresholds, compare, list_baselines, load_baseline, save_baseline

st.set_page_config(page_title="OpenPPA", page_icon="🔧", layout="wide")

SECTIONS = ["1 · Design Input", "2 · Flow Execution", "3 · PPA Analysis", "4 · Regression Report"]
ICON = {"completed": "✅", "running": "🔄", "failed": "❌", "timeout": "⏱️", "cancelled": "⛔",
        "pending": "⏳", "skipped": "➖", "interrupted": "⚠️"}
CONFIG_DIRS = [PROJECT_ROOT / "configs", PROJECT_ROOT / "configs" / "ui"]
UPLOADS = PROJECT_ROOT / "designs" / "uploads"


def fmt(v, unit=""):
    return report.fmt(v, unit)


@st.cache_data(ttl=30)
def backend_problems() -> list[str]:
    return make_backend().check()


def runs_with_status() -> list[dict]:
    out = []
    for r in list_runs():
        r["display_status"] = jobs.effective_status(r)
        out.append(r)
    return out


def run_label(r: dict) -> str:
    return f"{ICON.get(r.get('display_status', r['status']), '')} {r['run_id']}"


# ------------------------------------------------------------------ sidebar
st.sidebar.title("OpenPPA")
st.sidebar.caption("Automated EDA flow execution, regression testing & PPA reporting")
if "_goto" in st.session_state:  # set by "Run Flow"; applied before the radio is drawn
    st.session_state.section = st.session_state.pop("_goto")
if "section" not in st.session_state:
    q = st.query_params.get("section", "1")  # e.g. http://127.0.0.1:8501/?section=4
    st.session_state.section = SECTIONS[int(q) - 1] if q in ("1", "2", "3", "4") else SECTIONS[0]
section = st.sidebar.radio("Section", SECTIONS, key="section")
problems = backend_problems()
if problems:
    st.sidebar.error("EDA backend not ready:\n\n" + "\n\n".join(problems))
else:
    st.sidebar.success("EDA backend ready (Docker, OpenROAD-flow-scripts)")
all_runs = runs_with_status()
st.sidebar.caption(f"{len(all_runs)} runs · {len(list_baselines())} baselines\n\nRuns: `{runs_root()}`")


def select_run(key: str, runs: list[dict], default_id: str | None = None, label_text: str = "Run"):
    if not runs:
        st.info("No runs yet. Start one in **Design Input**.")
        st.stop()
    ids = [r["run_id"] for r in runs][::-1]
    default_id = default_id or st.session_state.get("current_run")
    idx = ids.index(default_id) if default_id in ids else 0
    by_id = {r["run_id"]: r for r in runs}
    rid = st.selectbox(label_text, ids, index=idx, key=key, format_func=lambda i: run_label(by_id[i]))
    return by_id[rid]


# ============================================================ 1. Design Input
def page_design_input() -> None:
    st.header("1 · Design Input")
    st.write("Select the RTL and the flow configuration, then run the flow.")
    configs = [p for d in CONFIG_DIRS for p in list_configs(d)]
    names = ["(new configuration)"] + [str(p.relative_to(PROJECT_ROOT)) for p in configs]
    choice = st.selectbox("Start from configuration", names, index=1 if len(names) > 1 else 0)
    base: dict = {}
    base_dir = PROJECT_ROOT / "configs"
    if choice != names[0]:
        path = PROJECT_ROOT / choice
        base = yaml.safe_load(path.read_text()) or {}
        base_dir = path.parent

    with st.expander("Upload Verilog files (optional)"):
        up_name = st.text_input("Design folder for uploads", value=base.get("design_name", "my_design"))
        files = st.file_uploader("Verilog / SystemVerilog", type=["v", "sv", "vh", "svh"], accept_multiple_files=True)
        if files and st.button("Save uploaded files"):
            dest = UPLOADS / up_name.replace("/", "_")
            dest.mkdir(parents=True, exist_ok=True)
            for f in files:
                (dest / Path(f.name).name).write_bytes(f.getvalue())
            st.success(f"saved {len(files)} file(s) to {dest.relative_to(PROJECT_ROOT)}")

    rtl_choices = sorted(str(p.relative_to(PROJECT_ROOT)) for p in (PROJECT_ROOT / "designs").rglob("*")
                         if p.suffix in (".v", ".sv") and "/tb/" not in str(p))
    current = []
    for f in base.get("verilog_files", []):
        p = (base_dir / f).resolve()
        try:
            current.append(str(p.relative_to(PROJECT_ROOT)))
        except ValueError:
            current.append(str(p))
    for c in current:
        if c not in rtl_choices:
            rtl_choices.append(c)

    with st.form("design_input"):
        c1, c2, c3 = st.columns(3)
        design_name = c1.text_input("Design name", base.get("design_name", "fifo"))
        version = c2.text_input("Version label", base.get("label", ""), help="e.g. baseline, modified, v2")
        top = c3.text_input("Top-level module", base.get("top_module", ""))
        rtl = st.multiselect("Verilog source files", rtl_choices, default=current)
        c1, c2, c3, c4 = st.columns(4)
        clock_port = c1.text_input("Clock port", base.get("clock_port", "clk"))
        clock_period = c2.number_input("Target clock period (ns)", 0.05, 1000.0,
                                       float(base.get("clock_period", 10.0)), step=0.5)
        plats = list(PLATFORMS)
        platform = c3.selectbox("Technology platform", plats, index=plats.index(base.get("platform", "nangate45")))
        io = c4.number_input("IO delay (fraction of period)", 0.0, 0.9, float(base.get("io_delay_fraction", 0.2)), 0.05)
        params_text = st.text_input("Top-level parameters (NAME=value, comma separated)",
                                    ", ".join(f"{k}={v}" for k, v in (base.get("top_parameters") or {}).items()))
        st.markdown("**Implementation configuration**")
        impl = base.get("implementation") or {}
        c1, c2, c3, c4 = st.columns(4)
        run_synth = c1.checkbox("Run synthesis (Yosys)", True, disabled=True)
        run_pd = c2.checkbox("Run physical design (OpenROAD)", bool(base.get("run_physical_design", True)))
        util = c3.slider("Core utilization (%)", 10, 80, int(impl.get("core_utilization", 40)))
        dens = c4.slider("Placement density", 0.2, 0.95, float(impl.get("place_density", 0.6)), 0.05)
        timeout = st.number_input("Timeout (minutes)", 1, 1440, int(base.get("timeout_minutes", 60)))
        save_name = st.text_input("Save configuration as", f"{design_name}_{version or 'run'}")
        b1, b2 = st.columns(2)
        do_save = b1.form_submit_button("💾 Save configuration")
        do_run = b2.form_submit_button("▶ Run Flow", type="primary")

    params = {}
    for part in [p.strip() for p in params_text.split(",") if p.strip()]:
        k, _, v = part.partition("=")
        params[k.strip()] = yaml.safe_load(v.strip()) if v.strip() else ""
    data = {
        "design_name": design_name, "label": version, "top_module": top,
        "verilog_files": [str((PROJECT_ROOT / f).resolve()) if not Path(f).is_absolute() else f for f in rtl],
        "clock_port": clock_port, "clock_period": clock_period, "platform": platform, "io_delay_fraction": io,
        "run_synthesis": run_synth, "run_physical_design": run_pd,
        "implementation": {"core_utilization": util, "place_density": dens}, "timeout_minutes": timeout,
    }
    if params:
        data["top_parameters"] = params
    if base.get("description"):
        data["description"] = base["description"]
    if base.get("orfs_vars"):
        data["orfs_vars"] = base["orfs_vars"]
    try:
        cfg = config_from_dict(data, PROJECT_ROOT)
        st.success(f"Configuration is valid: {len(cfg.verilog_files)} Verilog file(s), top `{cfg.top_module}`, "
                   f"{cfg.clock_period:g} ns on {cfg.platform}.")
    except ConfigError as e:
        cfg = None
        st.error(f"Configuration problem: {e}")
    if (do_save or do_run) and cfg:
        path = save_config(cfg, PROJECT_ROOT / "configs" / "ui" / f"{save_name}.yaml")
        st.toast(f"saved {path.relative_to(PROJECT_ROOT)}")
        if do_run:
            if problems:
                st.error("Cannot run: " + "; ".join(problems))
            else:
                rid = new_run_id(cfg, runs_root())
                jobs.launch(path, rid)
                st.session_state.current_run = rid
                st.session_state["_goto"] = SECTIONS[1]
                st.rerun()
    if cfg:
        with st.expander("Configuration YAML"):
            st.code(yaml.safe_dump({k: v for k, v in data.items()}, sort_keys=False), language="yaml")


# ========================================================== 2. Flow Execution
def page_flow_execution() -> None:
    st.header("2 · Flow Execution")
    rec = select_run("flow_run", all_runs)
    st.session_state.current_run = rec["run_id"]

    @st.fragment(run_every=3)
    def live() -> None:
        try:
            r = load_run(rec["run_id"])
        except KeyError:
            st.info("starting...")
            return
        status = jobs.effective_status(r)
        done = sum(s["status"] == "completed" for s in r["stages"])
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Status", f"{ICON.get(status, '')} {status}")
        c2.metric("Stages completed", f"{done} / {len(r['stages'])}")
        started = datetime.fromisoformat(r["started_at"])
        elapsed = r.get("runtime_s") or (datetime.now(started.tzinfo) - started).total_seconds()
        c3.metric("Runtime", f"{elapsed:.0f} s")
        c4.metric("Platform / clock", f"{r['platform']} / {r['clock_period_ns']:g} ns")
        st.progress(done / max(1, len(r["stages"])))
        rows = [{"": ICON.get(s["status"], ""), "Stage": s["label"], "Tool": s["tool"], "Status": s["status"],
                 "Runtime (s)": s.get("runtime_s"), "What happens": s["description"]} for s in r["stages"]]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        if r.get("error"):
            st.error(r["error"])
        if status == "interrupted":
            st.warning("The run's process is no longer alive (it was killed or the machine restarted).")
        cur = next((s for s in r["stages"] if s["status"] == "running"), None) or \
            next((s for s in r["stages"][::-1] if s["status"] not in ("pending", "skipped")), None)
        if cur:
            log = Path(r["run_dir"]) / cur["log"]
            if log.is_file():
                with st.expander(f"Console output: {cur['label']}", expanded=status == "running"):
                    st.code("\n".join(log.read_text(errors="replace").splitlines()[-40:]), language="text")
        if status == "running" and st.button("■ Stop run"):
            jobs.stop(r)
            st.warning("Stop requested; the running stage is being cancelled.")

    live()
    run_dir = Path(rec["run_dir"])
    with st.expander("Generated flow inputs (config.mk, constraint.sdc, config.yaml)"):
        for f, lang in (("config.mk", "makefile"), ("constraint.sdc", "tcl"), ("config.yaml", "yaml")):
            if (run_dir / f).is_file():
                st.caption(f)
                st.code((run_dir / f).read_text(), language=lang)
    st.subheader("Run history")
    hist = [{"run": r["run_id"], "status": r["display_status"], "design": r["design_name"],
             "version": r.get("label", ""), "clock (ns)": r.get("clock_period_ns"),
             "cell area (µm²)": (r.get("metrics") or {}).get("cell_area_um2"),
             "WNS (ns)": (r.get("metrics") or {}).get("wns_ns"), "started": r.get("started_at"),
             "runtime (s)": r.get("runtime_s")} for r in all_runs[::-1]]
    st.dataframe(pd.DataFrame(hist), hide_index=True, width="stretch")


# ============================================================ 3. PPA Analysis
def page_ppa() -> None:
    st.header("3 · PPA Analysis")
    rec = select_run("ppa_run", [r for r in all_runs if r.get("metrics")])
    m = rec["metrics"]
    st.caption(f"{rec['design_name']} {rec.get('label', '')} · top `{rec['top_module']}` · {rec['platform']} · "
               f"metrics from: **{rec.get('metric_stage')}** · status {rec['status']}")
    cards = [("cell_area_um2", "µm²"), ("cell_count", "instances"), ("critical_path_ns", "ns"), ("wns_ns", "ns")]
    for col, (k, unit) in zip(st.columns(4), cards):
        col.metric(METRICS[k].label, fmt(m.get(k)), help=METRICS[k].description)
        col.caption(unit)
    more = ["tns_ns", "sequential_cells", "clock_period_ns", "routing_violations", "power_mw"]
    for col, k in zip(st.columns(5), more):
        col.metric(METRICS[k].label, fmt(m.get(k), METRICS[k].unit), help=METRICS[k].description)
    timing_met = m.get("wns_ns") is not None and m["wns_ns"] >= 0
    if m.get("wns_ns") is not None:
        (st.success if timing_met else st.error)(
            f"Target clock {rec['clock_period_ns']:g} ns is {'met' if timing_met else 'NOT met'} "
            f"(WNS {fmt(m['wns_ns'], 'ns')}, {m.get('setup_violations', 0)} setup / "
            f"{m.get('hold_violations', 0)} hold violating endpoints).")
    for n in rec.get("notes") or []:
        st.info(n)

    st.subheader("Synthesis vs implementation")
    rows = [{"Metric": "Cell area (µm²)", "After synthesis": m.get("synth_cell_area_um2"),
             "Final": m.get("cell_area_um2") if rec.get("metric_stage") == "final" else None},
            {"Metric": "Cell count", "After synthesis": m.get("synth_cell_count"),
             "Final": m.get("cell_count") if rec.get("metric_stage") == "final" else None}]
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    st.caption("Implementation adds clock buffers, timing-repair buffers and tap cells to the synthesized netlist.")

    st.subheader("Timing analysis")
    paths = (rec.get("timing_paths") or {}).get("setup") or []
    if paths:
        st.dataframe(pd.DataFrame([{"startpoint": p["startpoint"], "endpoint": p["endpoint"],
                                    "arrival (ns)": p["arrival_ns"], "slack (ns)": p["slack_ns"]} for p in paths]),
                     hide_index=True, width="stretch")
        i = st.selectbox("Path detail", range(len(paths)),
                         format_func=lambda j: f"{j + 1}: {paths[j]['startpoint']} → {paths[j]['endpoint']}")
        pts = [p for p in paths[i]["points"] if p["arrival_ns"] is not None]
        if len(pts) > 1:
            steps = [{"pin": b["pin"], "cell": b["cell"], "delay (ns)": round(b["arrival_ns"] - a["arrival_ns"], 4),
                      "arrival (ns)": b["arrival_ns"]} for a, b in zip(pts, pts[1:])]
            fig = go.Figure(go.Bar(x=[s["pin"] for s in steps], y=[s["delay (ns)"] for s in steps],
                                   text=[s["cell"] for s in steps], hovertemplate="%{x}<br>%{text}<br>%{y:.4f} ns"))
            fig.update_layout(title=f"Delay per step (path starts at {pts[0]['arrival_ns']:.3f} ns)",
                              yaxis_title="ns", height=360, xaxis_tickangle=-40)
            st.plotly_chart(fig, width="stretch")
            st.dataframe(pd.DataFrame(steps), hide_index=True, width="stretch")
    else:
        st.caption("no timing paths extracted")

    same = [r for r in all_runs if r["design_name"] == rec["design_name"] and r.get("metrics")]
    if len(same) > 1:
        st.subheader(f"History of '{rec['design_name']}'")
        k = st.selectbox("Metric", [k for k in METRICS if any(k in r["metrics"] for r in same)],
                         format_func=lambda x: label(x))
        df = pd.DataFrame([{"run": r["run_id"], "value": r["metrics"].get(k), "version": r.get("label") or "-",
                            "clock": r.get("clock_period_ns")} for r in same])
        fig = go.Figure(go.Scatter(x=df["run"], y=df["value"], mode="lines+markers", text=df["version"],
                                   hovertemplate="%{x}<br>%{text}<br>%{y}"))
        fig.update_layout(yaxis_title=label(k), height=340, xaxis_tickangle=-30)
        st.plotly_chart(fig, width="stretch")
    st.download_button("⬇ Download HTML report", report.render(rec), file_name=f"{rec['run_id']}.html",
                       mime="text/html")


# ======================================================= 4. Regression Report
def page_regression() -> None:
    st.header("4 · Regression Report")
    done = [r for r in all_runs if r["display_status"] not in ("running",)]
    baselines = list_baselines()
    c1, c2 = st.columns(2)
    options = [f"baseline: {b['baseline_name']}" for b in baselines] + [f"run: {r['run_id']}" for r in done[::-1]]
    if not options or len(done) < 1:
        st.info("Run at least two designs (or one run plus a saved baseline) to compare them.")
        st.stop()
    bchoice = c1.selectbox("Baseline", options)
    base = load_baseline(bchoice.split(": ", 1)[1]) if bchoice.startswith("baseline:") \
        else load_run(bchoice.split(": ", 1)[1])
    news = [r for r in done[::-1] if r["run_id"] != base["run_id"]]
    if not news:
        st.info("No other run to compare with the baseline yet.")
        st.stop()
    by_id = {r["run_id"]: r for r in news}
    nid = c2.selectbox("New version", list(by_id), format_func=lambda i: run_label(by_id[i]))
    new = load_run(nid)

    th = Thresholds.load()
    with st.expander("Regression thresholds (flag a metric when it gets worse by more than this)"):
        cols = st.columns(3)
        for i, (k, lim) in enumerate(th.limits.items()):
            kind, val = next(iter(lim.items()))
            unit = "%" if kind.endswith("pct") else METRICS[k].unit
            th.limits[k] = {kind: cols[i % 3].number_input(f"{METRICS[k].label} ({unit or 'count'})", 0.0, 1e6,
                                                           float(val), key=f"th_{k}")}
        a, b, c = st.columns(3)
        th.fail_on_flow_failure = a.checkbox("FAIL if the new run did not complete", th.fail_on_flow_failure)
        th.fail_on_new_timing_violations = b.checkbox("FAIL on new timing violations", th.fail_on_new_timing_violations)
        th.fail_on_new_routing_violations = c.checkbox("FAIL on new routing violations",
                                                       th.fail_on_new_routing_violations)
    cmp = compare(base, new, th)
    color = {"PASS": st.success, "REVIEW": st.warning, "FAIL": st.error}[cmp.status]
    color(f"**{cmp.status}** — new `{cmp.new_id}` vs baseline `{cmp.baseline_id}`"
          + ("" if cmp.status == "PASS" else f" · {len(cmp.failures)} failure(s), {len(cmp.regressions)} regression(s)"))

    rows = []
    for c in cmp.changes:
        if c.direction == "n/a" and c.metric not in ("cell_area_um2", "cell_count", "critical_path_ns", "wns_ns", "tns_ns"):
            continue
        change = f"{c.delta_pct:+.1f}%" if c.delta_pct is not None else (f"{c.delta:+.4g} {c.unit}" if c.delta is not None else "–")
        rows.append({"Metric": c.label, "Baseline": fmt(c.baseline, c.unit), "New version": fmt(c.new, c.unit),
                     "Change": change, "Result": c.direction + ("  ⚠ REGRESSION" if c.regression else ""),
                     "Threshold": c.limit or "–"})
    df = pd.DataFrame(rows)

    def tint(row):
        r = row["Result"]
        bg = "#fde4e4" if "REGRESSION" in r or r == "degraded" else "#e3f6e8" if r == "improved" else ""
        return [f"background-color: {bg}" if bg else ""] * len(row)

    st.dataframe(df.style.apply(tint, axis=1), hide_index=True, width="stretch")

    charts = [k for k in ("cell_area_um2", "cell_count", "critical_path_ns", "wns_ns")
              if cmp.change(k) and cmp.change(k).baseline is not None and cmp.change(k).new is not None]
    for col, k in zip(st.columns(len(charts) or 1), charts):
        ch = cmp.change(k)
        fig = go.Figure(go.Bar(x=["Baseline", "New"], y=[ch.baseline, ch.new], marker_color=["#90a4ae", "#42a5f5"],
                               text=[fmt(ch.baseline), fmt(ch.new)], textposition="auto"))
        fig.update_layout(title=label(k), height=300, margin=dict(t=40, b=20, l=10, r=10))
        col.plotly_chart(fig, width="stretch")

    st.subheader("Automated findings")
    for f in cmp.findings:
        st.markdown(f"- {f}")
    if cmp.failures or cmp.regressions or cmp.warnings:
        st.subheader("Regression warnings")
    for f in cmp.failures:
        st.error(f)
    for r in cmp.regressions:
        st.warning(f"Flagged for review: {r}")
    for w in cmp.warnings:
        st.info(w)

    c1, c2, c3 = st.columns(3)
    c1.download_button("⬇ HTML report", report.render(new, cmp, base),
                       file_name=f"{new['run_id']}_vs_{base['run_id']}.html", mime="text/html")
    c2.download_button("⬇ Comparison JSON", json.dumps(cmp.to_dict(), indent=2, default=str),
                       file_name=f"{new['run_id']}_vs_{base['run_id']}.json", mime="application/json")
    with c3.popover("Save new run as baseline"):
        name = st.text_input("Baseline name", new["design_name"])
        if st.button("Save baseline", disabled=new["status"] != "completed"):
            save_baseline(new, name)
            st.success(f"baseline '{name}' = {new['run_id']}")


{SECTIONS[0]: page_design_input, SECTIONS[1]: page_flow_execution,
 SECTIONS[2]: page_ppa, SECTIONS[3]: page_regression}[section]()
