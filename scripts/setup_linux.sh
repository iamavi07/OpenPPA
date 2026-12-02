#!/usr/bin/env bash
# OpenPPA setup on Ubuntu 24.04 (native or under WSL2 on Windows).
#
#   ./scripts/setup_linux.sh            Docker backend (recommended)
#   ./scripts/setup_linux.sh --native   also build OpenROAD-flow-scripts locally
#                                        (1-2 h compile, ~15 GB) and use `--backend local`
#
# Windows: install WSL2 + Ubuntu 24.04 from an admin PowerShell
#   wsl --install -d Ubuntu-24.04
# then run this script inside Ubuntu, with the project in the Linux file system
# (~/OpenPPA, not /mnt/c/...): the flow writes many small files.
set -euo pipefail
cd "$(dirname "$0")/.."
NATIVE=0; [[ "${1:-}" == "--native" ]] && NATIVE=1

sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip git make curl yosys iverilog

if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER"
  echo "Docker installed. Log out and back in (or run 'newgrp docker'), then re-run this script."
  exit 0
fi
docker pull "${OPENPPA_ORFS_IMAGE:-openroad/orfs:latest}"

if [[ $NATIVE == 1 ]]; then
  mkdir -p third_party
  [[ -d third_party/OpenROAD-flow-scripts ]] || \
    git clone --recursive https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts third_party/OpenROAD-flow-scripts
  (cd third_party/OpenROAD-flow-scripts && sudo ./setup.sh && ./build_openroad.sh --local)
  echo "export ORFS_ROOT=$PWD/third_party/OpenROAD-flow-scripts" >> ~/.bashrc
  echo "Added ORFS_ROOT to ~/.bashrc. Use: openppa run <config> --backend local"
fi

python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -e ".[dev]"
.venv/bin/openppa doctor
