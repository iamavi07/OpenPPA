"""Module 1: RTL input and configuration manager.

A run is described by one YAML file:

    design_name: fifo
    top_module: fifo_system_top
    verilog_files: [../designs/fifo/baseline/rtl/sync_fifo.v, ...]
    clock_port: clk
    clock_period: 10.0            # ns
    platform: nangate45
    run_synthesis: true
    run_physical_design: true
    implementation:               # floorplan / placement settings passed to ORFS
      core_utilization: 40
      place_density: 0.60

`load_config` validates the file and returns a FlowConfig with absolute paths.
Every run stores its own resolved copy (config.yaml in the run directory), so
each experiment keeps a separate configuration.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from openppa import PROJECT_ROOT


class ConfigError(ValueError):
    """Invalid run configuration."""


@dataclass(frozen=True)
class Platform:
    name: str
    description: str
    time_unit_ns: float  # unit of the platform's Liberty/SDC timing values


# Open platforms shipped with OpenROAD-flow-scripts. Nangate45 is the default.
PLATFORMS: dict[str, Platform] = {
    "nangate45": Platform("nangate45", "Nangate 45 nm open cell library (FreePDK45)", 1.0),
    "sky130hd": Platform("sky130hd", "SkyWater 130 nm, high-density cells", 1.0),
    "sky130hs": Platform("sky130hs", "SkyWater 130 nm, high-speed cells", 1.0),
    "gf180": Platform("gf180", "GlobalFoundries 180 nm MCU", 1.0),
    "ihp-sg13g2": Platform("ihp-sg13g2", "IHP 130 nm SiGe BiCMOS", 1.0),
    "asap7": Platform("asap7", "ASAP7 7 nm predictive PDK (times in ps)", 0.001),
}

# Implementation settings OpenPPA exposes by name -> ORFS variable, (min, max).
IMPLEMENTATION_KEYS: dict[str, tuple[str, float, float]] = {
    "core_utilization": ("CORE_UTILIZATION", 5, 90),
    "core_aspect_ratio": ("CORE_ASPECT_RATIO", 0.2, 5),
    "core_margin": ("CORE_MARGIN", 0, 500),
    "place_density": ("PLACE_DENSITY", 0.1, 1.0),
}

VERILOG_SUFFIXES = (".v", ".sv", ".vh", ".svh")


@dataclass
class FlowConfig:
    design_name: str
    top_module: str
    verilog_files: list[Path]
    clock_period: float
    platform: str = "nangate45"
    clock_port: str = "clk"
    clock_name: str = "core_clock"
    io_delay_fraction: float = 0.2
    run_synthesis: bool = True
    run_physical_design: bool = True
    implementation: dict[str, float] = field(default_factory=dict)
    include_dirs: list[Path] = field(default_factory=list)
    verilog_defines: list[str] = field(default_factory=list)
    top_parameters: dict[str, Any] = field(default_factory=dict)
    sdc_file: Path | None = None
    orfs_vars: dict[str, str] = field(default_factory=dict)
    timeout_minutes: float = 60.0
    label: str = ""
    description: str = ""
    source_file: Path | None = None

    @property
    def time_unit_ns(self) -> float:
        return PLATFORMS[self.platform].time_unit_ns

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k in ("verilog_files", "include_dirs"):
            d[k] = [str(p) for p in d[k]]
        for k in ("sdc_file", "source_file"):
            d[k] = str(d[k]) if d[k] else None
        return d


def _bool(d: dict, key: str, default: bool) -> bool:
    v = d.get(key, default)
    if not isinstance(v, bool):
        raise ConfigError(f"'{key}' must be true or false, got {v!r}")
    return v


def _number(d: dict, key: str, default: float | None, lo: float, hi: float) -> float:
    v = d.get(key, default)
    if v is None:
        raise ConfigError(f"missing required key '{key}'")
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ConfigError(f"'{key}' must be a number, got {v!r}") from None
    if not lo <= f <= hi:
        raise ConfigError(f"'{key}'={f:g} is outside the allowed range [{lo:g}, {hi:g}]")
    return f


def _paths(items: Any, base: Path, key: str) -> list[Path]:
    if items is None:
        return []
    if isinstance(items, str):
        items = [items]
    if not isinstance(items, list):
        raise ConfigError(f"'{key}' must be a list of paths")
    return [(base / str(p)).resolve() for p in items]


def config_from_dict(d: dict[str, Any], base: Path, source_file: Path | None = None) -> FlowConfig:
    if not isinstance(d, dict):
        raise ConfigError("configuration must be a YAML mapping")
    known = {f for f in FlowConfig.__dataclass_fields__} - {"source_file"}
    unknown = sorted(set(d) - known)
    if unknown:
        raise ConfigError(f"unknown keys: {', '.join(unknown)}")
    for key in ("design_name", "top_module", "verilog_files", "clock_period"):
        if key not in d or d[key] in (None, "", []):
            raise ConfigError(f"missing required key '{key}'")
    name = str(d["design_name"])
    if not name.replace("_", "").replace("-", "").isalnum():
        raise ConfigError("'design_name' may contain only letters, digits, '_' and '-'")
    top = str(d["top_module"])
    if not top.replace("_", "").isalnum() or top[0].isdigit():
        raise ConfigError(f"'top_module' {top!r} is not a valid Verilog identifier")

    files = _paths(d["verilog_files"], base, "verilog_files")
    missing = [str(p) for p in files if not p.is_file()]
    if missing:
        raise ConfigError("Verilog files not found: " + ", ".join(missing))
    bad = [p.name for p in files if p.suffix.lower() not in VERILOG_SUFFIXES]
    if bad:
        raise ConfigError("not Verilog/SystemVerilog files: " + ", ".join(bad))
    names = [p.name for p in files]
    if len(set(names)) != len(names):
        raise ConfigError("two Verilog files share a file name; rename one")
    if not any(_declares_module(p, top) for p in files):
        raise ConfigError(f"no file declares 'module {top}'")

    platform = str(d.get("platform", "nangate45"))
    if platform not in PLATFORMS:
        raise ConfigError(f"unknown platform '{platform}'; choose one of {', '.join(PLATFORMS)}")

    impl_in = d.get("implementation") or {}
    if not isinstance(impl_in, dict):
        raise ConfigError("'implementation' must be a mapping")
    impl = {}
    for k, v in impl_in.items():
        if k not in IMPLEMENTATION_KEYS:
            raise ConfigError(f"unknown implementation setting '{k}'; known: {', '.join(IMPLEMENTATION_KEYS)} "
                              "(use 'orfs_vars' for any other ORFS variable)")
        _, lo, hi = IMPLEMENTATION_KEYS[k]
        impl[k] = _number(impl_in, k, None, lo, hi)

    run_synth = _bool(d, "run_synthesis", True)
    run_pd = _bool(d, "run_physical_design", True)
    if not run_synth:
        raise ConfigError("run_synthesis must be true: OpenROAD implements the netlist Yosys produces")

    sdc = (base / str(d["sdc_file"])).resolve() if d.get("sdc_file") else None
    if sdc and not sdc.is_file():
        raise ConfigError(f"sdc_file not found: {sdc}")
    clock_port = str(d.get("clock_port", "clk"))
    if not sdc and clock_port and not any(_mentions_port(p, clock_port) for p in files):
        raise ConfigError(f"clock_port '{clock_port}' does not appear in the Verilog files")

    orfs_vars = d.get("orfs_vars") or {}
    if not isinstance(orfs_vars, dict) or not all(str(k).isupper() for k in orfs_vars):
        raise ConfigError("'orfs_vars' must map upper-case ORFS variable names to values")
    params = d.get("top_parameters") or {}
    if not isinstance(params, dict):
        raise ConfigError("'top_parameters' must be a mapping")

    return FlowConfig(
        design_name=name,
        top_module=top,
        verilog_files=files,
        clock_period=_number(d, "clock_period", None, 0.01, 10000),
        platform=platform,
        clock_port=clock_port,
        clock_name=str(d.get("clock_name", "core_clock")),
        io_delay_fraction=_number(d, "io_delay_fraction", 0.2, 0.0, 0.9),
        run_synthesis=run_synth,
        run_physical_design=run_pd,
        implementation=impl,
        include_dirs=_paths(d.get("include_dirs"), base, "include_dirs"),
        verilog_defines=[str(x) for x in d.get("verilog_defines") or []],
        top_parameters={str(k): v for k, v in params.items()},
        sdc_file=sdc,
        orfs_vars={str(k): str(v) for k, v in orfs_vars.items()},
        timeout_minutes=_number(d, "timeout_minutes", 60, 1, 24 * 60),
        label=_label(d.get("label", "")),
        description=str(d.get("description", "")),
        source_file=source_file,
    )


def _label(v: Any) -> str:
    s = str(v or "")
    if s and not s.replace("_", "").replace("-", "").isalnum():
        raise ConfigError("'label' may contain only letters, digits, '_' and '-'")
    return s


def load_config(path: str | Path) -> FlowConfig:
    path = Path(path).resolve()
    try:
        data = yaml.safe_load(path.read_text())
    except FileNotFoundError:
        raise ConfigError(f"configuration file not found: {path}") from None
    except yaml.YAMLError as e:
        raise ConfigError(f"invalid YAML in {path.name}: {e}") from None
    return config_from_dict(data, path.parent, source_file=path)


def save_config(cfg: FlowConfig, path: Path, relative_to: Path | None = None) -> Path:
    """Write a config as YAML. Paths are written relative to the file's folder when possible."""
    path = Path(path)
    base = (relative_to or path.parent).resolve()

    def rel(p: Path) -> str:
        try:
            return str(Path(p).resolve().relative_to(base))
        except ValueError:
            import os

            return os.path.relpath(Path(p).resolve(), base)

    d = cfg.to_dict()
    d.pop("source_file", None)
    d["verilog_files"] = [rel(p) for p in cfg.verilog_files]
    d["include_dirs"] = [rel(p) for p in cfg.include_dirs]
    d["sdc_file"] = rel(cfg.sdc_file) if cfg.sdc_file else None
    d = {k: v for k, v in d.items() if v not in (None, [], {}, "")}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(d, sort_keys=False))
    return path


def list_configs(directory: Path | None = None) -> list[Path]:
    directory = directory or PROJECT_ROOT / "configs"
    return sorted(p for p in directory.glob("*.yaml") if p.name != "thresholds.yaml")


def _strip_comments(text: str) -> str:
    import re

    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", " ", text)


def _declares_module(path: Path, top: str) -> bool:
    import re

    return re.search(rf"\bmodule\s+{re.escape(top)}\b", _strip_comments(path.read_text(errors="replace"))) is not None


def _mentions_port(path: Path, port: str) -> bool:
    import re

    return re.search(rf"\b{re.escape(port)}\b", _strip_comments(path.read_text(errors="replace"))) is not None
