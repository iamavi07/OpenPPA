#!/usr/bin/env bash
# Re-time a finished run independently with OpenSTA in the ORFS image.
# Usage: scripts/sta_recheck.sh <run_id|run_dir>
set -euo pipefail
cd "$(dirname "$0")/.."
RUN="${1:?usage: $0 <run_id|run_dir>}"
[[ -d "$RUN" ]] || RUN="runs/$RUN"
RUN_DIR="$(cd "$RUN" && pwd)"
SCRIPTS="$PWD/scripts"
docker run --rm --platform linux/amd64 -u "$(id -u):$(id -g)" -e HOME=/tmp -e RUN_DIR="$RUN_DIR" \
  -v "$RUN_DIR:$RUN_DIR:ro" -v "$SCRIPTS:$SCRIPTS:ro" "${OPENPPA_ORFS_IMAGE:-openroad/orfs:latest}" \
  bash -c "source /OpenROAD-flow-scripts/env.sh >/dev/null 2>&1; openroad -no_splash -exit $SCRIPTS/sta_recheck.tcl"
