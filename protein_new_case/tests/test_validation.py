#!/usr/bin/env python3
"""Exercise rejection of incomplete or inconsistent experiment output."""
from __future__ import annotations

import csv
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from make_table import COUNT_COLUMNS, METRIC_COLUMNS, REQUIRED_COLUMNS, compare_to_reference


class ValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.root = Path(self.workspace.name)
        self.source = self.root / "computed"
        self.source.mkdir()
        self.actual = self.source / "summary_wide.csv"
        self.reference = self.root / "expected.csv"
        self.proteins = self.root / "proteins.txt"
        self.output = self.root / "output"
        self.proteins.write_bytes((PROJECT / "data" / "proteins.txt").read_bytes())
        with (PROJECT / "data" / "expected_metrics.csv").open(newline="") as handle:
            self.rows = list(csv.DictReader(handle))
        self.write_rows(self.actual, self.rows)
        self.write_rows(self.reference, self.rows)

    def write_rows(self, path: Path, rows: list[dict[str, str]]) -> None:
        with path.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=REQUIRED_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)

    def run_cli(self, *options: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", str(PROJECT / "make_table.py"),
             "--results-dir", str(self.source), "--protein-file", str(self.proteins),
             "--reference", str(self.reference), "--out-dir", str(self.output), *options],
            capture_output=True, text=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, check=False,
        )

    def assert_rejected(self, *options: str) -> None:
        result = self.run_cli(*options)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("[VERIFIED]", result.stdout)
        self.assertFalse(self.output.exists(), "invalid input created an output directory")

    def test_complete_reference_produces_only_two_files(self) -> None:
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("16 rows, 64 exact counts and 128 AUCs", result.stdout)
        self.assertEqual({path.name for path in self.output.iterdir()},
                         {"metrics.csv", "helix_core_table.tex"})
        with (self.output / "metrics.csv").open(newline="") as handle:
            self.assertEqual(list(csv.DictReader(handle)), self.rows)

    def test_each_count_and_auc_column_is_checked(self) -> None:
        for column in (*COUNT_COLUMNS, *METRIC_COLUMNS):
            with self.subTest(column=column):
                rows = [dict(row) for row in self.rows]
                rows[0][column] = str(float(rows[0][column]) +
                                      (1 if column in COUNT_COLUMNS else 1e-6))
                self.write_rows(self.actual, rows)
                self.assert_rejected()

    def test_missing_duplicate_and_wrong_ids_in_either_csv(self) -> None:
        for path in (self.actual, self.reference):
            for defect in ("missing", "duplicate", "unknown_id", "malformed_id"):
                with self.subTest(source=path.name, defect=defect):
                    rows = [dict(row) for row in self.rows]
                    if defect == "missing":
                        rows.pop()
                    elif defect == "duplicate":
                        rows.append(dict(rows[0]))
                    else:
                        rows[0]["pdb_id"] = "1UBQ" if defect == "unknown_id" else "BAD"
                    self.write_rows(path, rows)
                    self.assert_rejected()
                    self.write_rows(path, self.rows)

    def test_nan_inf_invalid_cutoffs_and_fractional_counts(self) -> None:
        defects = [(column, value) for column in ("C3_ROC", "positive_n", "cutoff")
                   for value in ("nan", "inf", "-inf")]
        defects += [("positive_n", "4.0000000000000000001"),
                    ("positive_n", "-1"), ("cutoff", "6.6"), ("C3_PR", "1.1")]
        for path in (self.actual, self.reference):
            for column, value in defects:
                with self.subTest(source=path.name, column=column, value=value):
                    rows = [dict(row) for row in self.rows]
                    rows[0][column] = value
                    self.write_rows(path, rows)
                    self.assert_rejected()
                    self.write_rows(path, self.rows)

    def test_invalid_protein_file(self) -> None:
        ids = self.proteins.read_text().splitlines()
        for replacement in (ids[:-1], ids[:-1] + [ids[0]], ids[:-1] + ["1UBQ"]):
            with self.subTest(ids=replacement):
                self.proteins.write_text("\n".join(replacement) + "\n")
                self.assert_rejected()

    def test_invalid_tolerances(self) -> None:
        for value in ("nan", "inf", "-inf", "-1", "1e-11"):
            with self.subTest(tolerance=value):
                self.assert_rejected(f"--tolerance={value}")
                with self.assertRaises(ValueError):
                    compare_to_reference(self.rows, self.rows, float(value))

    def test_auc_tolerance_is_absolute_without_relative_slack(self) -> None:
        rows = [dict(row) for row in self.rows]
        value = float(rows[0]["C3_ROC"])
        rows[0]["C3_ROC"] = str(value + 5e-13)
        self.assertEqual(compare_to_reference(rows, self.rows), [])
        rows[0]["C3_ROC"] = str(value + 2e-12)
        self.assertEqual(len(compare_to_reference(rows, self.rows)), 1)

    def test_failure_does_not_replace_existing_outputs(self) -> None:
        self.output.mkdir()
        for name in ("metrics.csv", "helix_core_table.tex"):
            (self.output / name).write_text("existing output\n")
        self.write_rows(self.actual, self.rows[:-1])
        result = self.run_cli()
        self.assertNotEqual(result.returncode, 0)
        for path in self.output.iterdir():
            self.assertEqual(path.read_text(), "existing output\n")


if __name__ == "__main__":
    unittest.main()
