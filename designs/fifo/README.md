# FIFO test design

A parameterized synchronous FIFO (`WIDTH` bits × `DEPTH` entries), in two
versions with identical ports and identical cycle-by-cycle behaviour.

| | `baseline/` (Design A) | `modified/` (Design B) |
|---|---|---|
| Full / empty | compared from a fill-level counter `level` | registered flags, computed from the next pointer values |
| Pointers | `AW` bits each | `AW+1` bits each (extra wrap bit) |
| `count` output | the `level` register | `wr_ptr − rd_ptr` |
| Flip-flops (16 × 8) | 128 + 4 + 4 + 5 = 141 | 128 + 5 + 5 + 1 + 1 = 140 |

Top module for implementation: `fifo_system_top` (`rtl/fifo_system_top.v`), a
wrapper that instantiates `sync_fifo`. Read is show-ahead: `dout` is the oldest
entry whenever `empty` is low, and `rd_en` pops it.

`tb/fifo_tb.v` is a self-checking testbench. A reference queue model runs next
to the design. Every cycle the testbench checks `empty`, `full`, `count` and
`dout` under random traffic, including writes when the FIFO is full and reads
when it is empty. It uses only top-level ports, so the same testbench also runs
on the gate-level netlists the flow writes (`scripts/gate_sim.sh`).

```bash
# RTL simulation of either version (any DEPTH that is a power of two)
iverilog -g2012 -DRTL -Pfifo_tb.DEPTH=16 -o /tmp/f.vvp designs/fifo/tb/fifo_tb.v designs/fifo/modified/rtl/*.v
vvp -n /tmp/f.vvp      # PASS 4000 cycles (1330 writes, 1314 reads)
```

If you have your own FIFO, put its files in a new folder (for example
`designs/fifo/mine/rtl/`), copy `configs/fifo_baseline.yaml`, and point
`verilog_files` and `top_module` at your design.
