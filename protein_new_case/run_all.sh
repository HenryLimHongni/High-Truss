#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONDONTWRITEBYTECODE=1
export PYTHONNOUSERSITE=1

if [[ -n "${PYTHON_BIN:-}" || -n "${DSSP_EXE:-}" ]]; then
  if [[ -z "${PYTHON_BIN:-}" || -z "${DSSP_EXE:-}" ]]; then
    echo "Set both PYTHON_BIN and DSSP_EXE, or set ENV_PREFIX." >&2
    exit 1
  fi
else
  export ENV_PREFIX="${ENV_PREFIX:-${XDG_CACHE_HOME:-${HOME}/.cache}/protein_case/env}"
  bash "${SCRIPT_DIR}/setup_env.sh"
  PYTHON_BIN="${ENV_PREFIX}/bin/python"
  DSSP_EXE="${SCRIPT_DIR}/mkdssp_wrapper.sh"
  export DSSP_ENV_PREFIX="${ENV_PREFIX}"
fi

exec "${PYTHON_BIN}" -B "${SCRIPT_DIR}/reproduce.py" --dssp-exe "${DSSP_EXE}" "$@"
