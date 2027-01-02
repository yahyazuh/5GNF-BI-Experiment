import csv
import hashlib
import shutil
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "repro/runs"
OUT = ROOT / "repro/evidence"

OUT.mkdir(parents=True, exist_ok=False)

def latest(prefix):
    return sorted(RUNS.glob(prefix + "*"))[-1]

# Verify the independently rerun Step 21.
fresh = (
    latest("original_workflow_")
    / "results/atomic_update_experiment.csv"
)

pd.testing.assert_frame_equal(
    pd.read_csv(ROOT / "results/atomic_update_experiment.csv"),
    pd.read_csv(fresh),
    check_dtype=False,
    check_exact=True
)

print("Original Step 21: MATCH")

files = [
    (
        "northwind_validation_", "northwind_reconstruction.csv",
        "northwind_reconstruction.csv"
    ),
    (
        "northwind_kpi_", "kpi_validation_summary.csv",
        "northwind_kpi_validation.csv"
    ),
    (
        "northwind_cross_entity_", "results/validation_summary.csv",
        "northwind_cross_entity_validation.csv"
    ),
    (
        "dataset_preparation_", "results/dataset_validation.csv",
        "dataset_validation.csv"
    ),
    (
        "tpch_reconstruction_", "results/validation_summary.csv",
        "tpch_kpi_validation.csv"
    ),
    (
        "tpch_reconstruction_", "results/tpch_metadata_comparison.csv",
        "tpch_metadata_comparison.csv"
    ),
    (
        "tpch_reconstruction_", "results/tpch_reconstruction.csv",
        "tpch_reconstruction_b.csv"
    ),
    (
        "tpch_reconstruction_", "results/tpch_reconstruction_c.csv",
        "tpch_reconstruction_c.csv"
    ),
    (
        "archive_recalculation_", "recalculation_validation.csv",
        "recalculation_validation.csv"
    ),
    (
        "extension_run_",
        "extensions/results/northwind_decision_input_validation.csv",
        "northwind_scenario_validation.csv"
    ),
    (
        "extension_run_",
        "extensions/results/economic_decision_primary_summary.csv",
        "economic_decision_reproduced.csv"
    ),
    (
        "audit_archive_", "audit.csv",
        "archive_audit.csv"
    ),
    (
        "audit_reproduction_", "audit.csv",
        "reproduction_audit.csv"
    ),
    (
        "statistical_validation_", "statistical_validation.csv",
        "statistical_validation.csv"
    )
]

for prefix, relative, destination in files:

    source = latest(prefix) / relative

    if destination in ["archive_audit.csv", "reproduction_audit.csv"]:
        d = pd.read_csv(source)
        d["Evidence"] = d["Evidence"].astype(str).str.replace(
            str(ROOT), ".", regex=False
        )
        d.to_csv(OUT / destination, index=False)
    else:
        shutil.copy2(source, OUT / destination)

    print(destination, "COPIED")

shutil.copy2(fresh, OUT / "atomic_update_reproduced.csv")

with (OUT / "evidence_manifest.csv").open(
    "w", newline="", encoding="utf-8"
) as f:
    writer = csv.writer(f)
    writer.writerow(["File", "Bytes", "SHA256"])

    for path in sorted(OUT.glob("*.csv")):
        if path.name != "evidence_manifest.csv":
            writer.writerow([
                path.name,
                path.stat().st_size,
                hashlib.sha256(path.read_bytes()).hexdigest()
            ])

print("Evidence collection: PASSED")