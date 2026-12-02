"""The implementation stages OpenPPA runs, in order.

Each stage is one OpenROAD-flow-scripts make target. A stage counts as
completed only when make exits with 0 and the stage's result file exists.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Stage:
    key: str
    label: str
    make_target: str
    output: str          # file in results/<platform>/<design>/base that proves completion
    tool: str
    description: str
    physical: bool       # False only for synthesis


STAGES: list[Stage] = [
    Stage("synthesis", "Synthesis", "synth", "1_synth.odb", "Yosys",
          "RTL elaboration, logic synthesis and technology mapping to a gate-level netlist", False),
    Stage("floorplan", "Floorplanning", "floorplan", "2_floorplan.odb", "OpenROAD",
          "Core and die size from the target utilization, IO pins, tap cells, power grid", True),
    Stage("placement", "Placement", "place", "3_place.odb", "OpenROAD",
          "Global and detailed placement of the standard cells, timing-driven resizing", True),
    Stage("cts", "CTS", "cts", "4_cts.odb", "OpenROAD",
          "Clock tree synthesis and post-CTS timing repair", True),
    Stage("routing", "Routing", "route", "5_route.odb", "OpenROAD",
          "Global and detailed routing (TritonRoute), router DRC check", True),
    Stage("finish", "Timing analysis & GDSII", "finish", "6_final.gds", "OpenROAD / OpenSTA",
          "Parasitic extraction, final static timing analysis and power report, GDSII", True),
]

STAGE_KEYS = [s.key for s in STAGES]


def stages_for(run_physical_design: bool) -> list[Stage]:
    return STAGES if run_physical_design else [s for s in STAGES if not s.physical]
