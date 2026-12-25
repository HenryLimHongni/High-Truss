#!/usr/bin/env python3
"""Recompute the fixed eight-protein experiment from bundled structures."""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.metadata
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from make_table import read_ids


PROJECT = Path(__file__).resolve().parent
PROTEINS = ("1A6M", "2CI2", "5PTI", "1YCC", "2RN2", "4ICB", "3GB1", "4CPV")


def check_inputs() -> None:
    data = PROJECT / "data"
    if tuple(read_ids(data / "proteins.txt")) != PROTEINS:
        raise ValueError("data/proteins.txt must contain the fixed eight proteins in order")
    expected_paths = {"proteins.txt", "expected_metrics.csv"} | {
        f"structures/{pdb.lower()}.cif" for pdb in PROTEINS
    }
    entries = {}
    for line in (data / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        if name in entries or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Invalid or duplicate input checksum")
        entries[name] = digest
    if set(entries) != expected_paths:
        raise ValueError("Input checksum manifest does not match the experiment inputs")
    if {f.name for f in (data / "structures").iterdir()} != {
        f"{pdb.lower()}.cif" for pdb in PROTEINS
    }:
        raise ValueError("data/structures must contain exactly the eight mmCIF files")
    for name, digest in entries.items():
        if hashlib.sha256((data / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Input checksum mismatch: {name}")


def check_environment(dssp: str) -> None:
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("Python 3.12 is required")
    for line in (PROJECT / "requirements.txt").read_text().splitlines():
        if not line.strip():
            continue
        name, version = line.strip().split("==")
        actual = importlib.metadata.version(name)
        if actual != version:
            raise RuntimeError(f"{name}: expected {version}, found {actual}")
    version = subprocess.check_output(
        [dssp, "--version"], text=True, stderr=subprocess.STDOUT, timeout=30
    ).strip()
    if not re.search(r"\b4\.5\.8\b", version):
        raise RuntimeError(f"DSSP 4.5.8 is required; found {version}")
    print(f"[OK] Input checksums and environment verified; {version}", flush=True)


def run(script: str, *args: str) -> None:
    subprocess.run(
        [sys.executable, "-B", str(PROJECT / script), *args],
        cwd=PROJECT,
        check=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"},
    )


def check_graphs(graphs: Path) -> None:
    if (graphs / "failed_entries.csv").exists():
        raise RuntimeError("Graph construction reported failed proteins")
    with (graphs / "graph_summary.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    keys = [(row["pdb_id"], float(row["cutoff"])) for row in rows]
    expected = {(pdb, cutoff) for pdb in PROTEINS for cutoff in (6.5, 7.0)}
    if len(keys) != 16 or set(keys) != expected:
        raise RuntimeError("Graph construction must produce all 16 protein/cutoff pairs")
    with (graphs / "labels.csv").open(newline="") as handle:
        labelled = {row["pdb_id"] for row in csv.DictReader(handle)}
    if labelled != set(PROTEINS):
        raise RuntimeError("Residue labels must cover all eight proteins")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dssp-exe", required=True)
    parser.add_argument("--out-dir", type=Path, default=PROJECT / "results")
    args = parser.parse_args()
    executable = shutil.which(args.dssp_exe)
    if executable is None:
        raise FileNotFoundError(f"Cannot find DSSP executable: {args.dssp_exe}")
    dssp = str(Path(executable).resolve())
    output = args.out_dir.resolve()
    protected = (PROJECT / "data", PROJECT / "tests", PROJECT / "tools")
    if output == PROJECT or any(output == p or p in output.parents for p in protected):
        raise ValueError("The result directory must be separate from source files and inputs")
    check_inputs()
    check_environment(dssp)
    protein_arg = ",".join(PROTEINS)

    with tempfile.TemporaryDirectory(prefix="protein_case_") as temporary:
        work = Path(temporary)
        graphs, metrics, final = work / "graphs", work / "metrics", work / "results"
        run(
            "build_graph_labels.py",
            "--dssp-exe", dssp,
            "--pdb-ids", protein_arg,
            "--cutoffs", "6.5,7.0",
            "--cache-dir", str(PROJECT / "data" / "structures"),
            "--out-dir", str(graphs),
            "--min-contact-seq-sep", "2",
            "--backbone-ca-max", "4.5",
            "--min-chain-len", "20",
            "--label-mode", "helix-core",
            "--min-helix-len", "7",
            "--helix-core-trim", "2",
            "--exclude-noncore-H",
            "--exclude-ss", "G,I",
        )
        check_graphs(graphs)
        run(
            "compute_roc_pr.py",
            "--data-dir", str(graphs),
            "--out-dir", str(metrics),
            "--pdb-ids", protein_arg,
            "--cutoffs", "6.5,7.0",
            "--cycle-lengths", "3,4,5,6",
            "--verify", "--no-checkpoint",
        )
        run(
            "make_table.py",
            "--results-dir", str(metrics),
            "--protein-file", str(PROJECT / "data" / "proteins.txt"),
            "--reference", str(PROJECT / "data" / "expected_metrics.csv"),
            "--out-dir", str(final),
        )
        for name in ("nodes.csv", "labels.csv", "graph_summary.csv", "edges_ca6p5.csv", "edges_ca7p0.csv"):
            shutil.copyfile(graphs / name, final / name)
        shutil.copyfile(metrics / "residue_scores_by_entry.csv", final / "residue_scores.csv")
        output.mkdir(parents=True, exist_ok=True)
        for source in sorted(final.iterdir()):
            # Publish each result only after every required comparison has passed.
            with tempfile.NamedTemporaryFile(dir=output, prefix=".result_", delete=False) as handle:
                pending = Path(handle.name)
            try:
                shutil.copyfile(source, pending)
                pending.chmod(0o644)
                os.replace(pending, output / source.name)
            finally:
                pending.unlink(missing_ok=True)
    print(f"[PASS] 8 proteins, 16 graphs, 64 integer counts and 128 AUC values verified. Results: {output}")


if __name__ == "__main__":
    main()
