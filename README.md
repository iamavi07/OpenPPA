# OpenPPA

A Python tool that runs an open-source chip implementation flow (Yosys and OpenROAD) on a Verilog design, pulls out area and timing numbers, and tells you whether a change to the RTL made the design better or worse than before.

I built it to avoid the manual part of design iteration: run the tools, open several reports, copy numbers into a spreadsheet, compare by eye. OpenPPA does that loop automatically and gives a PASS, REVIEW or FAIL verdict that can also gate a CI job.

It does not implement synthesis, placement, routing or timing analysis. Those come from Yosys, OpenROAD, OpenSTA and OpenROAD-flow-scripts (ORFS). The project is the automation, parsing, comparison and reporting around them.

<img src="docs/screenshots/Regression%20Report.png" alt="Regression report comparing a new run to the baseline" width="900">

## What it does

1. Reads a YAML file describing a run: Verilog files, top module, clock, platform and flow settings.
2. Checks the configuration before any tool starts (missing files, unknown top module, bad clock port, out-of-range values).
3. Generates the ORFS `config.mk` and SDC, then runs synthesis, floorplan, placement, clock tree synthesis, routing and final timing one stage at a time, recording status, runtime and log for each.
4. Extracts cell area, cell count, sequential cells, critical path delay, WNS, TNS, setup/hold violations, routing violations and a power estimate, along with the file each number came from.
5. Compares a run to a stored baseline using configurable thresholds and returns PASS, REVIEW or FAIL.
6. Shows everything in a Streamlit dashboard and writes a single-file HTML report.

```
Verilog + YAML config
        |
  Python flow manager  -->  config.mk + SDC
        |
  Yosys  ->  Floorplan  ->  Placement  ->  CTS  ->  Routing  ->  OpenSTA
        |
  Metrics extraction  -->  run.json
        |
  Regression engine (baseline vs new run, thresholds)
        |
  PASS / REVIEW / FAIL  +  dashboard  +  HTML report
```

## Results

The repo includes a 16 x 8 synchronous FIFO in two versions. The modified version uses wrap-bit pointers and registered full/empty flags instead of a fill-level counter. Both ran through the full flow on Nangate45 with a 10 ns clock.

| Metric | Baseline | Modified | Change |
|---|---|---|---|
| Cell area | 1,321 µm² | 1,296 µm² | -1.9% |
| Cell count | 613 | 605 | -1.3% |
| Sequential cells | 141 | 140 | -1 |
| Critical path delay | 0.7261 ns | 0.6387 ns | -12.0% |
| WNS | +7.274 ns | +7.361 ns | +0.087 ns |
| TNS | 0 ns | 0 ns | unchanged |
| Routing violations | 0 | 0 | unchanged |

Verdict: PASS. The modified FIFO is smaller and faster.

Two more runs exercise the other verdicts:

- Doubling the depth (`--set top_parameters.DEPTH=32`) gives REVIEW. Area, cell count and critical path all go past their thresholds.
- Tightening the clock to 0.5 ns (`--set clock_period=0.5`) gives FAIL. A new timing violation appears with negative WNS and TNS.

The WNS here is large and positive because 10 ns is a loose clock for a design this small. Last-digit differences between machines are possible if the ORFS Docker image version differs.

## Screenshots

**Configuring a run.** The configuration is validated live.

<img src="docs/screenshots/Design%20Input.png" alt="Design input page" width="900">

**Flow execution.** Each stage shows its tool, status and runtime. This run finished all six stages in 47 seconds.

<img src="docs/screenshots/Flow%20Execution.png" alt="Flow execution page" width="900">

**PPA metrics.**

<img src="docs/screenshots/PPA%20metrics.png" alt="PPA metrics" width="900">

**Synthesis versus final.** The physical flow adds clock buffers, timing-repair buffers and tap cells, so area and cell count go up after implementation.

<img src="docs/screenshots/PPA%20synthesis-versus-final%20table.png" alt="Synthesis versus final table" width="900">

**Worst timing paths.**

<img src="docs/screenshots/PPA%20timing%20table.png" alt="Timing table" width="900">

Example HTML reports for each verdict are in [`docs/examples`](docs/examples): `pass_fifo_modified.html`, `review_fifo_depth32.html`, `fail_fifo_clk0p5.html` and `riscv_baseline.html`. GitHub shows HTML as source, so download one and open it in a browser.

## Metrics

| Metric | Meaning | Source |
|---|---|---|
| Cell area | Standard-cell area, fillers excluded | OpenROAD `report_design_area` |
| Cell count | Standard-cell instances, fillers excluded | OpenROAD report |
| Sequential cells | Flip-flops and latches | OpenSTA |
| Critical path delay | Arrival time at the end of the worst setup path | ORFS final report |
| WNS | Worst setup slack; negative means the clock is missed | OpenSTA |
| TNS | Sum of negative slack over violating endpoints | OpenSTA |
| Routing violations | DRC violations after detailed routing | TritonRoute |
| Power | OpenSTA estimate, typical corner, default activity | OpenSTA |

Slack is required time minus arrival time. WNS is the single worst path. TNS adds up all the negative slack, so it shows how widespread a violation is: two designs can have the same WNS and very different TNS.

Critical path delay is the arrival time at the endpoint, so it includes clock-to-Q delay and the input delay from the SDC (20% of the clock period by default).

With `run_physical_design: false`, timing comes from the synthesized netlist with ideal clocks and no wire parasitics, which is optimistic. After the full flow it comes from the routed design with extracted parasitics. Each run records which one it used, and the comparison warns if the two runs differ.

Power is an estimate and is labeled that way everywhere. It is not measured silicon power.

## Regression thresholds

`configs/thresholds.yaml` sets how much worse a metric can get before it is flagged:

```yaml
thresholds:
  cell_area_um2:      {max_increase_pct: 10}
  cell_count:         {max_increase_pct: 10}
  critical_path_ns:   {max_increase_pct: 5}
  wns_ns:             {max_decrease: 0.05}
  tns_ns:             {max_decrease: 0.10}
  setup_violations:   {max_increase: 0}
  hold_violations:    {max_increase: 0}
  routing_violations: {max_increase: 0}
  power_mw:           {max_increase_pct: 15}
fail_on:
  flow_failure: true
  new_timing_violations: true
  new_routing_violations: true
```

- FAIL: a stage failed, or a timing or routing violation appeared that the baseline did not have.
- REVIEW: any threshold was exceeded.
- PASS: otherwise.

Slack thresholds are absolute because a percentage of a slack near zero means nothing (0.01 ns to 0.02 ns would read as +100%). The comparison also warns when the two runs are not like for like: different clock, platform, tool version, settings or metric stage.

`openppa check` exits with 0, 1 or 2 for PASS, REVIEW or FAIL, so it works as a CI step. `.github/workflows/tests.yml` runs the unit tests and then a real regression check against `baselines/fifo.json`.

## Getting started

OpenROAD has no native Windows or macOS build, so the flow runs inside the official `openroad/orfs` Docker image (about 1.7 GB to download, 7 GB on disk).

```bash
git clone https://github.com/iamavi07/OpenPPA.git
cd OpenPPA
./scripts/setup_linux.sh      # Ubuntu 24.04, or Ubuntu under WSL2 on Windows
```

- **Windows:** install WSL2 with Ubuntu, and keep the project in the Linux file system (`~/`), not under `/mnt/c`.
- **macOS:** run `./scripts/setup_macos.sh` instead. It sets up Colima as the Docker VM.
- On a fresh Ubuntu install the first run installs Docker and asks you to log out and back in. Run the script again afterwards.

Then check the install:

```bash
source .venv/bin/activate
openppa doctor
```

## Usage

```bash
# run the original design and save it as the baseline
openppa run configs/fifo_baseline.yaml --run-id fifo-baseline
openppa baseline set fifo-baseline --name fifo

# run the modified design and compare it (exit code 0 / 1 / 2)
openppa check configs/fifo_modified.yaml

# compare two finished runs and write an HTML report
openppa compare fifo fifo-modified --html reports/fifo_cmp.html

# history, details, dashboard
openppa runs
openppa show fifo-modified
openppa dashboard             # http://127.0.0.1:8501
```

`make demo` runs the first two steps together. Settings can be overridden without editing the YAML, for example `--set clock_period=5` or `--set run_physical_design=false`. A full FIFO run takes roughly 45 to 90 seconds depending on the machine.

A run configuration looks like this:

```yaml
design_name: fifo
label: modified
top_module: fifo_system_top
verilog_files:
  - ../designs/fifo/modified/rtl/sync_fifo.v
  - ../designs/fifo/modified/rtl/fifo_system_top.v
top_parameters: {WIDTH: 8, DEPTH: 16}
clock_port: clk
clock_period: 10.0            # ns
platform: nangate45
run_physical_design: true
implementation:
  core_utilization: 40
  place_density: 0.60
```

Other ORFS platforms (sky130hd, sky130hs, gf180, ihp-sg13g2, asap7) can be selected with the `platform` field. I only ran Nangate45.

## Testing

```bash
make test        # unit and integration tests, no EDA tools needed
make test-eda    # also runs real synthesis in Docker and RTL simulation
```

The parser tests use trimmed copies of real tool output (`tests/fixtures`). The runner and CLI tests use a replay backend that plays those files back stage by stage, including failures, timeouts and empty netlists, so the control flow can be tested without running the tools.

To check that the numbers themselves are right, `docs/VERIFICATION.md` describes three independent checks: `scripts/verify_run.py` re-parses the raw reports with a separate parser, `scripts/sta_recheck.sh` re-times the design in a fresh OpenSTA session, and `scripts/gate_sim.sh` simulates the same testbench on the RTL, the synthesized netlist and the routed netlist.

## Project layout

```
openppa/
  cli.py          command line
  config.py       configuration loading and validation
  flow/           ORFS config generation, stage runner, Docker/local backends, Tcl extractor
  metrics.py      report parsing
  regression.py   baselines, thresholds, verdicts
  dashboard.py    Streamlit app
  report.py       HTML report
  jobs.py         background runs
configs/          run configs and thresholds.yaml
designs/          FIFO (baseline and modified) and an optional RV32I core
baselines/        stored reference results
scripts/          setup and verification scripts
tests/            pytest suite and fixtures from real runs
docs/             verification notes, screenshots, example reports
```

## Limitations

- Only the Nangate45 platform has been run and checked.
- The FIFO is a small design, so the timing margins are large. The RISC-V core in `designs/riscv` (about 14,800 cells at 10 ns) is a better stress test, and it needed output ports added because synthesis otherwise removed the whole core.
- Power is a default-activity estimate, not a measured or vector-based number.
- The Docker image tag is `latest`, so results can shift slightly when the image changes. Baselines should be regenerated when the tool version changes, and the comparison warns about it.
- There is no custom synthesis, placement, routing or timing engine, and no optimization or ML. That is deliberate.

## Tools

Python, Yosys, OpenROAD, OpenSTA, OpenROAD-flow-scripts, Docker, Streamlit, Pandas, Plotly, PyYAML, Jinja2, pytest, GitHub Actions.
