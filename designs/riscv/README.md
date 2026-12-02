# RISC-V second benchmark (optional)

The single-cycle RV32I core from `~/Documents/RISC-V-main`, copied unchanged
except for one edit to `rtl/top_riscv.v`.

**The edit.** The original `top_riscv` has only `clk` and `reset` ports. With no
outputs, nothing in the core is observable, and synthesis removes all of it:
the first attempt produced a 0-cell netlist, and OpenROAD then stopped at
floorplanning with `IFP-0065 No rows created`. OpenPPA now rejects an empty
netlist at the synthesis stage. The copy here adds two outputs:

```verilog
output [31:0] pc_out,     // assign pc_out    = pc;
output [31:0] instr_out   // assign instr_out = instruction_out;
```

Everything that can change the PC stays in the netlist: the register file, ALU,
data memory, branch comparator and instruction ROM. Running the original
testbench (`tb/top_tb.v`) gives the same simulation output before and after
the edit.

The register file (32 × 32), data memory (32 × 32) and instruction ROM are
flip-flop arrays, so this design is several times larger than the FIFO and
takes a few minutes per run. Run it with:

```bash
openppa run configs/riscv_baseline.yaml
```
