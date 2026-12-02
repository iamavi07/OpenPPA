"""Start, watch and stop flow runs in the background (used by the dashboard).

A launched run is a separate `python -m openppa run ...` process, so it keeps
going if the browser tab is closed. Its console output goes to
runs/.jobs/<run_id>.log, and its PID is recorded in run.json while it runs.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

from openppa.flow.runner import runs_root


def jobs_dir() -> Path:
    d = runs_root() / ".jobs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def launch(config_path: Path, run_id: str, backend: str | None = None) -> int:
    log = jobs_dir() / f"{run_id}.log"
    cmd = [sys.executable, "-u", "-m", "openppa", "run", str(config_path), "--run-id", run_id]
    if backend:
        cmd += ["--backend", backend]
    with open(log, "ab") as fh:
        proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True,
                                env=dict(os.environ))
    return proc.pid


def is_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, PermissionError, ValueError):
        return False
    try:  # reap our own finished child so it does not linger as a zombie
        done, _ = os.waitpid(int(pid), os.WNOHANG)
        return done != int(pid)
    except ChildProcessError:
        return True


def effective_status(rec: dict[str, Any]) -> str:
    """'interrupted' when run.json says running but its process is gone."""
    if rec.get("status") == "running" and not is_alive(rec.get("pid")):
        return "interrupted"
    return rec.get("status", "unknown")


def stop(rec: dict[str, Any]) -> bool:
    pid = rec.get("pid")
    if not is_alive(pid):
        return False
    os.kill(int(pid), signal.SIGTERM)  # the CLI cancels the running stage and kills its container
    return True


def job_log(run_id: str, lines: int = 30) -> str:
    p = jobs_dir() / f"{run_id}.log"
    if not p.is_file():
        return ""
    return "\n".join(p.read_text(errors="replace").splitlines()[-lines:])
