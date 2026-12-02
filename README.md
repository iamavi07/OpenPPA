<div align="center">

# OpenPPA

### Automated EDA Flow Execution, Regression Testing & PPA Reporting Framework

**Give it Verilog. It runs Yosys + OpenROAD, extracts area and timing, compares against a baseline, and tells you whether your change made the design better or worse.**

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Yosys](https://img.shields.io/badge/Synthesis-Yosys-6E4C9F)
![OpenROAD](https://img.shields.io/badge/Physical%20Design-OpenROAD-0B7285)
![Platform](https://img.shields.io/badge/PDK-Nangate45-2F9E44)
![Dashboard](https://img.shields.io/badge/UI-Streamlit-FF4B4B?logo=streamlit&logoColor=white)
![Tests](https://img.shields.io/badge/Tests-pytest-0A9EDC?logo=pytest&logoColor=white)
![Open Source](https://img.shields.io/badge/Tools-100%25%20open%20source-success)

</div>

---

## Table of contents

1. [Why this project exists](#why-this-project-exists)
2. [See it in action](#see-it-in-action)
3. [Real results](#real-results)
4. [How it works](#how-it-works)
5. [The five modules](#the-five-modules)
6. [Metrics extracted](#metrics-extracted)
7. [Regression detection](#regression-detection)
8. [Quick start](#quick-start)
9. [Usage](#usage)
10. [Configuration](#configuration)
11. [Dashboard](#dashboard)
12. [Testing and verification](#testing-and-verification)
13. [Project structure](#project-structure)
14. [Design decisions](#design-decisions)
15. [Scope](#scope)

---

## Why this project exists

Taking a digital design from Verilog to a placed-and-routed layout means running many stages (synthesis, floorplanning, placement, clock tree synthesis, routing and static timing analysis) and then reading several reports to answer simple questions:

- How much area does it use?
- Does it meet the target clock?
- **Did my last change make it better or worse?**

Doing that by hand is slow and error-prone. OpenPPA automates the whole loop.

> **OpenPPA is not an EDA tool.** It does not implement synthesis, placement, routing or timing analysis. Those come from established open-source tools: **Yosys**, **OpenROAD**, **OpenSTA** and **OpenROAD-flow-scripts (ORFS)**. OpenPPA is the automation, extraction, regression and reporting layer on top of them, written in Python.

---

## See it in action

### 1. Configure a run
Pick a design and flow settings. The configuration is validated live before any tool starts.

![Design input](docs/screenshots/01_design_input.png)

### 2. Watch the flow execute
Each stage (Yosys, floorplan, placement, CTS, routing, timing) reports its status, runtime and log.

![Flow execution](docs/screenshots/02_flow_execution.png)

### 3. Analyze PPA
Area, cell count, critical path, WNS, TNS, sequential cells, routing violations and a power estimate, with a check that the target clock is met.

![PPA metrics](docs/screenshots/03_ppa_metrics.png)

Synthesis-versus-implementation numbers show what the physical flow adds (clock buffers, timing-repair buffers, tap cells), and the timing table lists the worst paths.

![Synthesis versus final](docs/screenshots/04_ppa_synthesis_vs_final.png)

![Timing table](docs/screenshots/05_ppa_timing_table.png)

### 4. Detect regressions
Compare a new run against a stored baseline. Every metric gets a change, a result and a threshold, and the overall verdict is **PASS**, **REVIEW** or **FAIL**.

![Regression report](docs/screenshots/06_regression_report.png)

Self-contained HTML engineering reports for all three verdicts are in [`docs/examples/`](docs/examples):
[PASS](docs/examples/pass_fifo_modified.html) ·
[REVIEW](docs/examples/review_fifo_depth32.html) ·
[FAIL](docs/examples/fail_fifo_clk0p5.html) ·
[RISC-V benchmark](docs/examples/riscv_baseline.html)

> GitHub shows `.html` files as source. To view a report, download it and open it in a browser.

---

## Real results

The repository ships a 16 × 8 synchronous FIFO in two versions (see [`designs/fifo`](designs/fifo/README.md)). Both go through the full flow on the **Nangate45** platform with a **10 ns** clock.

| Metric | Baseline | Modified | Change |
|---|---|---|---|
| Cell area | 1,321 µm² | 1,296 µm² | −1.9 % (improved) |
| Cell count | 613 | 605 | −1.3 % (improved) |
| Sequential cells | 141 | 140 | −1 flip-flop |
| Critical path delay | 0.7261 ns | 0.6387 ns | −12.0 % (improved) |
| WNS | +7.274 ns | +7.361 ns | +0.087 ns (improved) |
| TNS | 0 ns | 0 ns | unchanged |
| Routing violations | 0 | 0 | unchanged |

**Automated verdict: PASS.** The new version is better on both area and timing.

Two further runs show the other outcomes:

| Scenario | Command | Verdict |
|---|---|---|
| Someone doubles the FIFO depth | `openppa check configs/fifo_modified.yaml --set top_parameters.DEPTH=32` | **REVIEW**: area, cell count and critical path all exceed their thresholds |
| Someone tightens the clock to 0.5 ns | `openppa check configs/fifo_modified.yaml --set clock_period=0.5` | **FAIL**: new timing violation (negative WNS and TNS) |

All numbers are extracted from real Yosys and OpenROAD runs. Small differences in the last digits can appear between machines if the ORFS Docker image version differs.

Optionally, a **32-bit single-cycle RISC-V core** ([`designs/riscv`](designs/riscv/README.md)) runs through the same flow as a larger benchmark: about 24,900 µm², 14,800 cells and 2,080 flip-flops at 10 ns on Nangate45.

---

## How it works

```mermaid
flowchart TD
    A["Verilog RTL + YAML configuration<br/>(optional SDC)"] --> B["Python flow manager<br/>config.py → config.mk + constraint.sdc"]
    B --> C["Yosys<br/>RTL synthesis"]
    C --> D["OpenROAD / ORFS<br/>Floorplan → Placement → CTS → Routing"]
    D --> E["OpenSTA<br/>Final timing + power"]
    E --> F["Metrics extraction<br/>metrics.py + openppa_extract.tcl → run.json"]
    F --> G["Regression engine<br/>baseline vs new, thresholds"]
    G --> H["PASS / REVIEW / FAIL"]
    G --> I["Streamlit dashboard"]
    G --> J["HTML engineering report"]
```

OpenPPA writes the ORFS `config.mk` and the SDC constraints, runs each flow stage as its own `make` target, records the status, runtime and log of every stage, and stops at the first failing stage. It then parses the tool output into a structured `run.json` with the source file of every value.

---

## The five modules

| # | Module | Code | What it does |
|---|---|---|---|
| 1 | **RTL input and configuration manager** | `openppa/config.py`, `configs/*.yaml` | Reads and validates one YAML file per experiment: Verilog files, top module, clock, platform, flow switches and floorplan settings. Catches missing files, an unknown top module, a missing clock port, out-of-range values and unknown keys before any tool runs. |
| 2 | **Automated EDA flow execution engine** | `openppa/flow/` | Generates the ORFS configuration and SDC, then runs synthesis, floorplan, placement, CTS, routing and final timing one stage at a time in Docker (or a native ORFS). Handles timeouts, cancellation and failures. |
| 3 | **PPA metrics extraction engine** | `openppa/metrics.py`, `openppa/flow/tcl/openppa_extract.tcl` | Reads the reports and returns metrics in fixed units, each tagged with its source file. |
| 4 | **Regression and design comparison engine** | `openppa/regression.py`, `configs/thresholds.yaml`, `baselines/` | Stores baselines, compares a run metric by metric, applies configurable thresholds and returns PASS, REVIEW or FAIL. |
| 5 | **Dashboard and report generator** | `openppa/dashboard.py`, `openppa/report.py` | Streamlit dashboard with four sections plus a single-file HTML engineering report. |

---

## Metrics extracted

| Metric | Meaning | Source |
|---|---|---|
| Cell area (µm²) | Total standard-cell area, filler cells excluded | OpenROAD `report_design_area` |
| Cell count | Standard-cell instances, filler cells excluded | OpenROAD report |
| Sequential cells | Flip-flops and latches | OpenSTA |
| Critical path delay (ns) | Data arrival time at the endpoint of the worst setup path | ORFS final report |
| **WNS** (ns) | Worst slack over all paths; negative means a timing violation | OpenSTA |
| **TNS** (ns) | Sum of negative slack over all violating endpoints; 0 if none | OpenSTA |
| Setup / hold violations | Number of endpoints with negative slack | OpenSTA |
| Clock period (ns) | Target clock constraint | Configuration |
| Routing violations | DRC violations left after detailed routing | TritonRoute |
| Power (mW), *estimate* | OpenSTA `report_power`, typical corner, default switching activity | OpenSTA |
| Area and cells after synthesis | Yosys netlist, before placement | Yosys stat |
| Flow completion status | Status of every stage | OpenPPA runner |

**WNS and TNS.** Slack is the required time minus the arrival time of a path. WNS is the most negative slack among the analyzed paths; a negative value means the design misses its clock. OpenPPA reports the signed worst slack, so a positive WNS shows how much margin is left (+7.27 ns for the FIFO at 10 ns). TNS adds up the negative slack of every violating endpoint, so it shows how widespread a violation is. Two designs with the same WNS can have very different TNS.

**Where timing comes from.** With `run_physical_design: false`, timing is from the synthesized netlist with ideal clocks and no wire parasitics, so it is optimistic. After the full flow it comes from the routed design with extracted parasitics (SPEF). Each run records this as `metric_stage` (`synthesis` or `final`), and the comparison warns if the two runs differ.

**Power** is an OpenSTA estimate with default switching activity, useful for comparing versions but not measured silicon power. It is marked as an estimate everywhere.

---

## Regression detection

A baseline is a stored snapshot of a run's metrics (`baselines/<name>.json`). A new run is compared against it metric by metric.

```yaml
# configs/thresholds.yaml
thresholds:
  cell_area_um2:      {max_increase_pct: 10}   # flag if area grows by more than 10 %
  cell_count:         {max_increase_pct: 10}
  critical_path_ns:   {max_increase_pct: 5}
  wns_ns:             {max_decrease: 0.05}     # ns, absolute
  tns_ns:             {max_decrease: 0.10}
  setup_violations:   {max_increase: 0}
  hold_violations:    {max_increase: 0}
  routing_violations: {max_increase: 0}
  power_mw:           {max_increase_pct: 15}
fail_on:
  flow_failure: true            # a stage failed or timed out
  new_timing_violations: true   # baseline met timing, new run does not
  new_routing_violations: true  # baseline was DRC-clean, new run is not
```

| Verdict | Meaning | Exit code |
|---|---|---|
| **PASS** | No threshold exceeded and no fail condition | `0` |
| **REVIEW** | At least one metric got worse than its threshold | `1` |
| **FAIL** | The flow failed, or a new timing or routing violation appeared | `2` |

Slack thresholds are absolute, because a percentage of a slack near zero is meaningless (0.01 ns → 0.02 ns would be "+100 %"). The comparison also warns when the two runs are not like-for-like: a different clock, platform, tool version, implementation settings or metric stage.

Because the verdict is an exit code, `openppa check` works as a **CI regression test**: see [`.github/workflows/tests.yml`](.github/workflows/tests.yml).

---

## Quick start

All tools are open source. OpenROAD has no native Windows or macOS build, so on every OS the flow runs in the official **`openroad/orfs` Docker image** (about 1.7 GB download, about 7 GB on disk).

| OS | Setup |
|---|---|
| **Windows** | Install WSL2 with Ubuntu (`wsl --install -d Ubuntu-24.04`). Clone the repo **inside the Linux file system** (`~/`), not under `/mnt/c`. Then run `./scripts/setup_linux.sh`. |
| **Ubuntu 24.04** | `./scripts/setup_linux.sh` (add `--native` to also build ORFS locally) |
| **macOS** | `./scripts/setup_macos.sh` (installs Yosys, Icarus Verilog, Colima as the Docker VM, pulls the ORFS image and creates `.venv`) |

```bash
git clone https://github.com/<your-username>/OpenPPA.git
cd OpenPPA
./scripts/setup_linux.sh        # on Windows, run this inside WSL2 Ubuntu
```

On a fresh Ubuntu or WSL2 install, the first run installs Docker and then asks you to log out and back in (or run `newgrp docker`). Run the script a second time to finish.

Check the installation:

```bash
source .venv/bin/activate
openppa doctor                  # should report: backend 'docker': ready
```

---

## Usage

```bash
# 1. Run the original design and save it as the baseline
openppa run configs/fifo_baseline.yaml --run-id fifo-baseline
openppa baseline set fifo-baseline --name fifo

# 2. Run the modified design and compare (the regression test)
openppa check configs/fifo_modified.yaml        # exit code 0 PASS, 1 REVIEW, 2 FAIL

# Compare any two finished runs and write the HTML report
openppa compare fifo fifo-modified --html reports/fifo_cmp.html

# History and details
openppa runs
openppa show fifo-modified
openppa report fifo-modified --baseline fifo

# Dashboard (http://127.0.0.1:8501)
openppa dashboard
```

`make demo` runs steps 1 and 2 in one go. Any setting can be overridden without editing the YAML:

```bash
openppa run configs/fifo_baseline.yaml --set clock_period=5
openppa run configs/fifo_baseline.yaml --set core_utilization=50
openppa run configs/fifo_baseline.yaml --set top_parameters.DEPTH=32
openppa run configs/fifo_baseline.yaml --set run_physical_design=false
```

A full FIFO run takes roughly 45 to 90 seconds depending on the machine. The RISC-V benchmark takes about 5 minutes.

---

## Configuration

One YAML file describes one experiment:

```yaml
design_name: fifo              # baselines are found by this name
label: modified                # version label, used in the run id
top_module: fifo_system_top
verilog_files:                 # relative to this file
  - ../designs/fifo/modified/rtl/sync_fifo.v
  - ../designs/fifo/modified/rtl/fifo_system_top.v
top_parameters: {WIDTH: 8, DEPTH: 16}
clock_port: clk                # "" for a combinational design (virtual clock)
clock_period: 10.0             # ns
platform: nangate45            # nangate45 (default), sky130hd, sky130hs, gf180, ihp-sg13g2, asap7
run_synthesis: true
run_physical_design: true      # false = synthesis and pre-layout timing only
implementation:
  core_utilization: 40         # percent
  place_density: 0.60
# optional: io_delay_fraction (0.2), sdc_file, include_dirs, verilog_defines,
#           orfs_vars (any other ORFS variable), timeout_minutes (60), description
```

Each run keeps its own resolved copy of the configuration, the generated `config.mk`, the SDC and the logs, so any result can be reproduced.

---

## Dashboard

`openppa dashboard` serves on `127.0.0.1:8501` (this machine only).

| Section | Function |
|---|---|
| **1 · Design Input** | Pick a configuration or start a new one, select or upload Verilog files, set top module, clock, platform and implementation settings. Live validation. **Run Flow** starts the run in the background. |
| **2 · Flow Execution** | Live status of each stage, runtimes, console output, errors, a Stop button, the generated `config.mk` and SDC, and the run history. |
| **3 · PPA Analysis** | Area, cell count, critical delay, WNS, TNS, sequential cells, clock, routing violations and power estimate. Synthesis-versus-final numbers, worst timing paths with a per-step delay chart, metric history and the HTML report download. |
| **4 · Regression Report** | Pick a baseline and a new run, adjust thresholds, see PASS / REVIEW / FAIL, the comparison table, baseline-versus-new charts, findings and warnings. Download the HTML report or JSON, or save the new run as a baseline. |

The **HTML report** is one self-contained file with no external assets. It contains design information, EDA flow stages, execution status, extracted PPA metrics, timing analysis, the baseline-versus-new comparison and regression warnings.

---

## Testing and verification

```bash
make test        # unit and integration tests, no EDA tools needed (seconds)
make test-eda    # also runs real synthesis in Docker and RTL simulation of both FIFOs
```

- The **parser tests** use trimmed copies of real tool output (`tests/fixtures`).
- The **runner and CLI tests** use a replay backend that plays those report files back stage by stage, including stage failures, timeouts and empty netlists.
- The **EDA tests** run real Yosys and OpenROAD in Docker.

[`docs/VERIFICATION.md`](docs/VERIFICATION.md) explains how to check that a run's numbers are right:

```bash
make verify RUN=<run_id> BASELINE=fifo   # cross-check metrics against the raw tool reports
scripts/sta_recheck.sh                   # re-time the routed design in a fresh OpenSTA session
scripts/gate_sim.sh                      # simulate the testbench on RTL, synthesized and routed netlists
```

---

## Project structure

```
OpenPPA/
├── openppa/              # the Python package
│   ├── cli.py            #   command line interface
│   ├── config.py         #   module 1: configuration and validation
│   ├── flow/             #   module 2: ORFS config, stages, Docker/local backend, runner, Tcl extractor
│   ├── metrics.py        #   module 3: report parsing
│   ├── regression.py     #   module 4: baselines, thresholds, verdicts
│   ├── dashboard.py      #   module 5: Streamlit app
│   ├── report.py         #   module 5: HTML report generator
│   ├── jobs.py           #   background run management
│   └── templates/        #   report template
├── configs/              # run configurations and thresholds.yaml
├── designs/
│   ├── fifo/             # baseline and modified FIFO, self-checking testbench
│   └── riscv/            # optional RV32I benchmark
├── baselines/            # reference results (committed)
├── scripts/              # setup scripts and verification tools
├── tests/                # pytest suite and fixtures from real tool runs
├── docs/                 # VERIFICATION.md, example HTML reports, screenshots
├── .github/workflows/    # CI: unit tests, then a real regression check
├── Makefile
└── pyproject.toml
```

Generated folders such as `runs/`, `reports/` and `.venv/` are not committed.

---

## Design decisions

- **Automate, don't reimplement.** Using ORFS, Yosys and OpenSTA keeps the results trustworthy and keeps the project focused on the engineering around the tools.
- **Docker as the common backend.** One image gives the same tool versions on Windows (WSL2), macOS and Linux. A native ORFS backend is also supported.
- **One make target per stage.** This gives per-stage status, runtime and logs, and a clear point of failure.
- **Every metric records its source.** Each value in `run.json` points at the file it came from, so numbers can be audited.
- **Absolute slack thresholds.** Percentage changes of a near-zero slack are meaningless.
- **Like-for-like warnings.** A comparison between runs with different clocks, platforms, tool versions or metric stages is flagged rather than silently trusted.
- **Exit codes for CI.** `0` PASS, `1` REVIEW and `2` FAIL let the tool gate a pipeline.
- **Honest power numbers.** Power is labeled as an estimate and kept optional.

---

## Scope

**Included:** automated Yosys synthesis, OpenROAD physical design through ORFS, Python flow management, log and report extraction, area and timing analysis, baseline-versus-modified comparison, regression detection with thresholds, a Streamlit dashboard, an HTML report and pytest validation.

**Not included:** custom synthesis, placement, routing or timing-analysis algorithms; machine-learning or multi-objective optimization; any replacement for commercial EDA software. The platforms are the open ones shipped with ORFS, and no proprietary foundry libraries are used.

---

<div align="center">

Built with Python, Yosys, OpenROAD, OpenSTA, OpenROAD-flow-scripts, Streamlit, Pandas, Plotly and Pytest.

</div>
