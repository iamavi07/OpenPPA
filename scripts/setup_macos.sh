#!/usr/bin/env bash
# OpenPPA setup on macOS (Apple Silicon or Intel).
#
# OpenROAD has no native macOS build, so the flow runs in the official
# openroad/orfs Docker image inside a small Linux VM (Colima). Yosys and
# Icarus Verilog are installed natively for the verification scripts.
set -euo pipefail
cd "$(dirname "$0")/.."
command -v brew >/dev/null || { echo "Install Homebrew first: https://brew.sh"; exit 1; }

echo "==> Homebrew packages"
brew install python@3.11 git yosys icarus-verilog colima docker

echo "==> Linux VM for Docker (Colima)"
if ! colima status >/dev/null 2>&1; then
  ARGS=(--cpu "${OPENPPA_VM_CPUS:-8}" --memory "${OPENPPA_VM_MEM_GB:-16}" --disk "${OPENPPA_VM_DISK_GB:-60}"
        --mount "$PWD:w" --mount "$HOME:w")
  [[ "$(uname -m)" == "arm64" ]] && ARGS+=(--vm-type vz --vz-rosetta)
  colima start "${ARGS[@]}"
fi
docker info >/dev/null

echo "==> OpenROAD-flow-scripts image (~1.7 GB download, ~7 GB on disk)"
docker pull --platform linux/amd64 "${OPENPPA_ORFS_IMAGE:-openroad/orfs:latest}"

echo "==> Python environment (.venv)"
"$(brew --prefix python@3.11)/bin/python3.11" -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -e ".[dev]"
.venv/bin/openppa doctor

cat <<'EOF'

Ready. Next:
  source .venv/bin/activate
  make demo        # baseline + modified FIFO through the full flow, regression report
  make dashboard   # http://127.0.0.1:8501
EOF
