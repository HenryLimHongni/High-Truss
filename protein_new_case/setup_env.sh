#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CACHE_ROOT="${XDG_CACHE_HOME:-${HOME}/.cache}/protein_case"
ENV_PREFIX="${ENV_PREFIX:-${CACHE_ROOT}/env}"
PACKAGE_CACHE="${PACKAGE_CACHE:-${CACHE_ROOT}/packages}"
export MAMBA_ROOT_PREFIX="${MAMBA_ROOT_PREFIX:-${CACHE_ROOT}/micromamba}"
export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1

STRUCTURE="${SCRIPT_DIR}/data/structures/5pti.cif"
if [[ ! -s "${STRUCTURE}" ]]; then
  echo "[ERROR] Missing bundled structure: ${STRUCTURE}" >&2
  exit 1
fi
SMOKE_OUTPUT="$(mktemp "${TMPDIR:-/tmp}/protein_dssp_smoke.XXXXXX")"
trap 'rm -f "${SMOKE_OUTPUT}"' EXIT

validate_environment() {
  [[ -x "${ENV_PREFIX}/bin/python" && -x "${ENV_PREFIX}/bin/mkdssp" ]] || return 1
  "${ENV_PREFIX}/bin/python" - <<'CHECK' || return 1
import importlib.metadata as metadata
import sys
expected = {
    "biopython": "1.88", "numpy": "2.5.2", "pandas": "3.0.5",
    "requests": "2.34.2", "scikit-learn": "1.9.0", "tqdm": "4.70.0",
}
actual = {name: metadata.version(name) for name in expected}
if sys.version_info[:2] != (3, 12) or actual != expected:
    raise SystemExit(f"Environment mismatch: Python {sys.version_info[:2]}, {actual}")
import Bio, numpy, pandas, requests, sklearn, tqdm
CHECK
  local dssp_version
  dssp_version="$(DSSP_ENV_PREFIX="${ENV_PREFIX}" "${SCRIPT_DIR}/mkdssp_wrapper.sh" --version)" || return 1
  if [[ "${dssp_version}" != "mkdssp version 4.5.8" ]]; then
    echo "[ERROR] Expected DSSP 4.5.8, found: ${dssp_version}" >&2
    return 1
  fi
  DSSP_ENV_PREFIX="${ENV_PREFIX}" "${SCRIPT_DIR}/mkdssp_wrapper.sh" \
    --output-format=dssp "${STRUCTURE}" > "${SMOKE_OUTPUT}" || return 1
  [[ -s "${SMOKE_OUTPUT}" ]] && grep -q "Secondary Structure Definition" "${SMOKE_OUTPUT}"
}

if validate_environment; then
  echo "[SETUP] Verified existing Python 3.12 / DSSP 4.5.8 environment: ${ENV_PREFIX}"
  exit 0
fi

echo "[SETUP] Installing isolated Python 3.12 / DSSP 4.5.8 environment"
if command -v conda >/dev/null 2>&1; then
  ENV_TOOL="conda"
  ENV_TOOL_KIND="conda"
elif [[ "$(uname -s)" == "Darwin" && "$(uname -m)" == "arm64" && \
        -x "${SCRIPT_DIR}/tools/micromamba-darwin-arm64" ]]; then
  ENV_TOOL="${SCRIPT_DIR}/tools/micromamba-darwin-arm64"
  ENV_TOOL_KIND="micromamba"
else
  echo "[ERROR] Install conda, or supply PYTHON_BIN and DSSP_EXE to run_all.sh." >&2
  exit 1
fi

mkdir -p "${PACKAGE_CACHE}" "${MAMBA_ROOT_PREFIX}"
ENV_ACTION="create"
if [[ -d "${ENV_PREFIX}/conda-meta" ]]; then
  ENV_ACTION="install"
fi
PACKAGES=(python=3.12 dssp=4.5.8 libmcfp pip biopython=1.88 numpy=2.5.2
          pandas=3.0.5 requests=2.34.2 scikit-learn=1.9.0 tqdm=4.70.0)
if [[ "${ENV_TOOL_KIND}" == "conda" ]]; then
  CONDA_PKGS_DIRS="${PACKAGE_CACHE}" "${ENV_TOOL}" "${ENV_ACTION}" \
    --prefix "${ENV_PREFIX}" --override-channels --channel conda-forge \
    "${PACKAGES[@]}" --yes
else
  CONDA_PKGS_DIRS="${PACKAGE_CACHE}" "${ENV_TOOL}" --no-rc "${ENV_ACTION}" \
    --prefix "${ENV_PREFIX}" --override-channels --channel conda-forge \
    "${PACKAGES[@]}" --yes
fi

if ! validate_environment; then
  echo "[ERROR] Environment failed package-version, DSSP-version, or mmCIF validation." >&2
  exit 1
fi
echo "[SETUP] Environment ready: ${ENV_PREFIX}"
