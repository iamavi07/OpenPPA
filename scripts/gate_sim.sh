#!/usr/bin/env bash
# Functional check of a run: simulate a self-checking testbench against
#   1. the RTL the run used           (runs/<id>/src)
#   2. the synthesized netlist        (1_2_yosys.v, Yosys)
#   3. the final routed netlist       (6_final.v, OpenROAD)
# Cell behaviour comes from the platform's Liberty file (converted to Verilog
# by Yosys), so this checks logic function, not timing.
#
# Usage: scripts/gate_sim.sh <run_id|run_dir> <testbench.v> [extra iverilog args, e.g. -Pfifo_tb.DEPTH=32]
#   scripts/gate_sim.sh fifo-modified designs/fifo/tb/fifo_tb.v
set -euo pipefail
cd "$(dirname "$0")/.."
RUN="${1:?usage: $0 <run_id|run_dir> <testbench.v> [iverilog args]}"; TB="${2:?testbench required}"; shift 2
[[ -d "$RUN" ]] || RUN="runs/$RUN"
RES=$(ls -d "$RUN"/results/*/*/base | head -1)
PLATFORM=$(basename "$(dirname "$(dirname "$RES")")")
case "$PLATFORM" in
  nangate45) LIB=platforms/nangate45/lib/NangateOpenCellLibrary_typical.lib ;;
  sky130hd)  LIB=platforms/sky130hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib ;;
  sky130hs)  LIB=platforms/sky130hs/lib/sky130_fd_sc_hs__tt_025C_1v80.lib ;;
  *) echo "no Liberty mapping for platform $PLATFORM"; exit 2 ;;
esac
WORK="$RUN/openppa/gatesim"; mkdir -p "$WORK"
if [[ ! -s "$WORK/cells.v" ]]; then
  docker run --rm --platform linux/amd64 "${OPENPPA_ORFS_IMAGE:-openroad/orfs:latest}" cat "/OpenROAD-flow-scripts/flow/$LIB" > "$WORK/cells.lib"
  yosys -q -p "read_liberty -ignore_miss_func -ignore_miss_dir $WORK/cells.lib; write_verilog -noattr $WORK/cells.v"
fi
TOP_PARAMS=$(python3 -c "import json,sys; p=json.load(open(sys.argv[1]))['config'].get('top_parameters') or {}; print(' '.join(f'-Pfifo_tb.{k}={v}' for k,v in p.items() if k in ('WIDTH','DEPTH')))" "$RUN/run.json" 2>/dev/null || true)

status=0
sim() {  # name, files...
  local name=$1; shift
  iverilog -g2012 $TOP_PARAMS "$@" -o "$WORK/$name.vvp" "$TB" ${FILES[@]+"${FILES[@]}"} 2>&1 | grep -v "warning" || true
  local out; out=$(vvp -n "$WORK/$name.vvp" | grep -E "^(PASS|FAIL)" | tail -1)
  printf "  %-24s %s\n" "$name" "$out"
  [[ "$out" == PASS* ]] || status=1
}
echo "Functional simulation of $(basename "$RUN") with $TB"
FILES=("$RUN"/src/*.v); sim rtl -DRTL "$@"
FILES=("$RES/1_2_yosys.v" "$WORK/cells.v"); sim synthesized_netlist "$@"
FILES=("$RES/6_final.v" "$WORK/cells.v"); sim final_routed_netlist "$@"
exit $status
