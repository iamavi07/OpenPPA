"""Where the EDA tools run.

* DockerBackend - the official `openroad/orfs` image (macOS, Linux, Windows/WSL2).
* LocalBackend  - a native OpenROAD-flow-scripts build on Linux ($ORFS_ROOT).

Both run the same ORFS make targets with the same generated config.mk, so the
results do not depend on the backend (only on the ORFS/tool versions).
"""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from openppa import PACKAGE_DIR

TCL_DIR = PACKAGE_DIR / "flow" / "tcl"
ORFS_IN_IMAGE = "/OpenROAD-flow-scripts"
DEFAULT_IMAGE = os.environ.get("OPENPPA_ORFS_IMAGE", "openroad/orfs:latest")


@dataclass
class ProcessResult:
    returncode: int
    seconds: float
    timed_out: bool = False
    cancelled: bool = False


def run_process(cmd: list[str], log_path: Path, timeout_s: float | None = None,
                cancel: threading.Event | None = None, on_stop=None) -> ProcessResult:
    """Run a command, append its output to log_path, and enforce timeout / cancellation."""
    start = time.monotonic()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "ab") as log:
        log.write(("$ " + shlex.join(cmd) + "\n").encode())
        log.flush()
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        timed_out = cancelled = False
        while True:
            try:
                proc.wait(timeout=1.0)
                break
            except subprocess.TimeoutExpired:
                timed_out = timeout_s is not None and time.monotonic() - start > timeout_s
                cancelled = cancel is not None and cancel.is_set()
                if timed_out or cancelled:
                    if on_stop:
                        on_stop()
                    try:
                        os.killpg(proc.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    try:
                        proc.wait(timeout=20)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait()
                    break
        reason = "timeout" if timed_out else "cancelled" if cancelled else f"exit code {proc.returncode}"
        log.write(f"[OpenPPA] finished: {reason}\n".encode())
    return ProcessResult(proc.returncode, time.monotonic() - start, timed_out, cancelled)


def _make(flow_dir: str, run_dir: Path, config_mk: Path, cores: int, *targets: str) -> list[str]:
    return ["make", "-C", flow_dir, f"DESIGN_CONFIG={config_mk}", f"WORK_HOME={run_dir}",
            "FLOW_VARIANT=base", f"NUM_CORES={cores}", *targets]


@dataclass
class Backend:
    name: str = "base"
    cores: int = field(default_factory=lambda: max(1, min(8, os.cpu_count() or 4)))

    def check(self) -> list[str]:
        """Problems that prevent running the flow (empty list = ready)."""
        return []

    def check_run_dir(self, run_dir: Path) -> str | None:
        """Problem with using run_dir (e.g. not visible to the tools), or None."""
        return None

    def stage_command(self, run_dir: Path, config_mk: Path, target: str, tag: str) -> list[str]:
        raise NotImplementedError

    def extract_command(self, run_dir: Path, config_mk: Path, tag: str) -> list[str]:
        raise NotImplementedError

    def stop(self, tag: str) -> None:
        pass

    def tool_versions(self) -> dict[str, str]:
        return {}


@dataclass
class DockerBackend(Backend):
    name: str = "docker"
    image: str = DEFAULT_IMAGE
    extra_mounts: list[Path] = field(default_factory=list)

    def check(self) -> list[str]:
        if shutil.which("docker") is None:
            return ["docker CLI not found (macOS: brew install colima docker; Linux: install Docker Engine)"]
        if subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
            return ["Docker is not running (macOS: `colima start`; Linux: `sudo systemctl start docker`)"]
        if subprocess.run(["docker", "image", "inspect", self.image], capture_output=True).returncode != 0:
            return [f"image {self.image} not pulled: docker pull --platform linux/amd64 {self.image}"]
        return []

    def check_run_dir(self, run_dir: Path) -> str | None:
        d = str(Path(run_dir).resolve())
        r = subprocess.run(["docker", "run", "--rm", "--platform", "linux/amd64", "-v", f"{d}:{d}", self.image,
                            "test", "-f", f"{d}/config.mk"], capture_output=True, text=True)
        if r.returncode != 0:
            return (f"the run directory {d} is not visible inside Docker. Keep the project under a folder "
                    "shared with the Docker VM (Colima shares your home folder; add others with "
                    "`colima start --mount <dir>:w`).")
        return None

    @staticmethod
    def container_name(tag: str) -> str:
        return "openppa-" + "".join(c if c.isalnum() or c in "-_" else "-" for c in tag)[-60:]

    def _docker(self, run_dir: Path, inner: list[str], tag: str) -> list[str]:
        cmd = ["docker", "run", "--rm", "--platform", "linux/amd64", "--name", self.container_name(tag)]
        if hasattr(os, "getuid"):
            cmd += ["-u", f"{os.getuid()}:{os.getgid()}"]
        cmd += ["-e", "HOME=/tmp"]
        mounts = {Path(run_dir).resolve(), TCL_DIR.resolve(), *(Path(m).resolve() for m in self.extra_mounts)}
        for m in sorted(mounts):
            cmd += ["-v", f"{m}:{m}"]
        cmd += ["-w", str(run_dir), self.image, "bash", "-c",
                f"source {ORFS_IN_IMAGE}/env.sh >/dev/null 2>&1; " + shlex.join(inner)]
        return cmd

    def stage_command(self, run_dir, config_mk, target, tag):
        return self._docker(run_dir, _make(f"{ORFS_IN_IMAGE}/flow", run_dir, config_mk, self.cores, target), tag)

    def extract_command(self, run_dir, config_mk, tag):
        inner = _make(f"{ORFS_IN_IMAGE}/flow", run_dir, config_mk, self.cores, "run",
                      f"RUN_SCRIPT={TCL_DIR / 'openppa_extract.tcl'}", "RUN_LOG_NAME_STEM=openppa_extract",
                      f"OPENPPA_OUT={Path(run_dir) / 'openppa'}")
        return self._docker(run_dir, inner, tag)

    def stop(self, tag: str) -> None:
        subprocess.run(["docker", "kill", self.container_name(tag)], capture_output=True)

    def tool_versions(self) -> dict[str, str]:
        r = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", self.image],
                           capture_output=True, text=True)
        return {"orfs_image": self.image, "orfs_image_id": r.stdout.strip()[:19]}


@dataclass
class LocalBackend(Backend):
    name: str = "local"
    orfs_root: Path = field(default_factory=lambda: Path(os.environ.get("ORFS_ROOT", "")))

    def check(self) -> list[str]:
        if not str(self.orfs_root) or not (self.orfs_root / "flow" / "Makefile").is_file():
            return ["ORFS_ROOT does not point at an OpenROAD-flow-scripts checkout"]
        if not (self.orfs_root / "env.sh").is_file():
            return [f"{self.orfs_root}/env.sh missing: build ORFS first (./build_openroad.sh --local)"]
        return []

    def _wrap(self, inner: list[str]) -> list[str]:
        env_sh = shlex.quote(str(self.orfs_root / "env.sh"))
        return ["bash", "-c", f"source {env_sh} >/dev/null 2>&1; " + shlex.join(inner)]

    def stage_command(self, run_dir, config_mk, target, tag):
        return self._wrap(_make(str(self.orfs_root / "flow"), run_dir, config_mk, self.cores, target))

    def extract_command(self, run_dir, config_mk, tag):
        return self._wrap(_make(str(self.orfs_root / "flow"), run_dir, config_mk, self.cores, "run",
                                f"RUN_SCRIPT={TCL_DIR / 'openppa_extract.tcl'}", "RUN_LOG_NAME_STEM=openppa_extract",
                                f"OPENPPA_OUT={Path(run_dir) / 'openppa'}"))

    def tool_versions(self) -> dict[str, str]:
        r = subprocess.run(["git", "-C", str(self.orfs_root), "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True)
        return {"orfs_root": str(self.orfs_root), "orfs_commit": r.stdout.strip()}


def make_backend(name: str | None = None, extra_mounts: list[Path] | None = None) -> Backend:
    name = name or os.environ.get("OPENPPA_BACKEND", "docker")
    if name == "docker":
        return DockerBackend(extra_mounts=list(extra_mounts or []))
    if name == "local":
        return LocalBackend()
    raise ValueError(f"unknown backend '{name}' (docker or local)")
