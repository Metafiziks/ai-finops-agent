#!/usr/bin/env bash
# Run the comparison against the deployments made by setup.sh. Extra arguments go to `finops run`.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -e .finops.env ] || { echo "Run scripts/setup.sh first (or: python3 -m finops run --simulate)." >&2; exit 1; }
set -a
# shellcheck disable=SC1091
source .finops.env
set +a
exec python3 -m finops run "$@"
