from __future__ import annotations

import json
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures"
B = "nangate45/fifo/base"

# Real runs of the FIFO on nangate45 at 10 ns, trimmed to the files OpenPPA reads:
#   fifo_final           baseline FIFO, full RTL-to-GDSII flow
#   fifo_modified_final  modified FIFO, full flow
#   fifo_synth           baseline FIFO, synthesis only
FIXTURE_RUNS = ["fifo_final", "fifo_modified_final", "fifo_synth"]


@pytest.fixture
def env_dirs(tmp_path, monkeypatch):
    """Isolated runs/ and baselines/ directories, pre-filled with the fixture runs."""
    runs = tmp_path / "runs"
    runs.mkdir()
    for name in FIXTURE_RUNS:
        shutil.copytree(FIXTURES / name, runs / name)
    monkeypatch.setenv("OPENPPA_RUNS", str(runs))
    monkeypatch.setenv("OPENPPA_BASELINES", str(tmp_path / "baselines"))
    return runs


@pytest.fixture
def fixture_run(tmp_path) -> Path:
    dst = tmp_path / "fifo_final"
    shutil.copytree(FIXTURES / "fifo_final", dst)
    return dst


def load_fixture(name: str) -> dict:
    rec = json.loads((FIXTURES / name / "run.json").read_text())
    rec["run_dir"] = str(FIXTURES / name)
    return rec


STAGE_PREFIX = {"synth": "1_", "floorplan": "2_", "place": "3_", "cts": "4_", "route": "5_", "finish": "6_"}
STAGE_OUTPUT = {"synth": "1_synth.odb", "floorplan": "2_floorplan.odb", "place": "3_place.odb",
                "cts": "4_cts.odb", "route": "5_route.odb", "finish": "6_final.gds"}


@dataclass
class ReplayBackend:
    """Stands in for Docker/ORFS: each stage copies that stage's real report files from a fixture run.

    fail_at: make target that fails (prints an ORFS-style error and exits 1).
    hang_at: make target that never finishes (for timeout tests).
    """

    name: str = "replay"
    source: str = "fifo_final"
    fail_at: str | None = None
    hang_at: str | None = None

    def check(self):
        return []

    def tool_versions(self):
        return {"orfs_image": "replay"}

    def stop(self, tag):
        pass

    def stage_command(self, run_dir, config_mk, target, tag):
        if target == self.hang_at:
            return [sys.executable, "-c", "import time; time.sleep(60)"]
        if target == self.fail_at:
            return [sys.executable, "-c", "print('[ERROR GPL-0302] Use a higher -density or re-floorplan "
                                          "with a larger core area.'); raise SystemExit(2)"]
        script = f"""
import glob, os, shutil
src, dst, B = {str(FIXTURES / self.source)!r}, {str(run_dir)!r}, {B!r}
for sub in ("logs", "reports", "results"):
    os.makedirs(os.path.join(dst, sub, B), exist_ok=True)
for f in glob.glob(os.path.join(src, "logs", B, {STAGE_PREFIX[target]!r} + "*")):
    shutil.copy(f, os.path.join(dst, "logs", B))
if {target!r} == "synth":
    shutil.copy(os.path.join(src, "reports", B, "synth_stat.txt"), os.path.join(dst, "reports", B))
if {target!r} == "route" and os.path.exists(os.path.join(src, "reports", B, "5_route_drc.rpt")):
    shutil.copy(os.path.join(src, "reports", B, "5_route_drc.rpt"), os.path.join(dst, "reports", B))
if {target!r} == "finish":
    shutil.copy(os.path.join(src, "reports", B, "6_finish.rpt"), os.path.join(dst, "reports", B))
open(os.path.join(dst, "results", B, {STAGE_OUTPUT[target]!r}), "w").close()
print("make {target}: done")
"""
        return [sys.executable, "-c", script]

    def extract_command(self, run_dir, config_mk, tag):
        script = f"""
import glob, os, shutil
src = {str(FIXTURES / self.source / 'openppa')!r}
os.makedirs({str(run_dir / 'openppa')!r}, exist_ok=True)
for f in glob.glob(os.path.join(src, "*.json")):
    shutil.copy(f, {str(run_dir / 'openppa')!r})
"""
        return [sys.executable, "-c", script]
