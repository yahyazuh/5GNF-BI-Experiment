import sys
import csv
import hashlib
from pathlib import Path
from datetime import datetime
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "repro/runs"
MODE = sys.argv[1]

checks = []

def record(name, status, evidence=""):
    checks.append({
        "Check": name,
        "Status": status,
        "Evidence": str(evidence)
    })
    print(name, status)

def verify(name, condition, evidence=""):
    record(
        name, "PASS" if condition else "FAIL", evidence
    )

def latest(prefix):
    paths = sorted(RUNS.glob(prefix + "*"))

    if not paths:
        raise RuntimeError(f"No execution evidence: {prefix}")

    return paths[-1]

def table_check(name, path, rows, columns):
    d = pd.read_csv(path)

    passed = len(d) == rows and all(
        d[c].astype(str).str.lower().eq("true").all()
        for c in columns
    )

    verify(name, passed, path)
    return d

if MODE == "archive":

    for manifest in [
        "results/final_file_manifest.csv",
        "extensions/results/extension_file_manifest.csv"
    ]:
        with (ROOT / manifest).open(
            encoding="utf-8-sig"
        ) as f:
            rows = list(csv.DictReader(f))

        for r in rows:
            name = r["File"].replace("\\", "/")
            path = ROOT / name

            if not path.is_file():
                record(
                    name,
                    "NOT_AVAILABLE"
                    if name.startswith("data/")
                    else "FAIL",
                    manifest
                )
                continue

            actual = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()

            verify(name, actual == r["SHA256"], manifest)

elif MODE == "reproduction":

    nw = latest("northwind_validation_")
    regional = latest("northwind_kpi_")
    cross = latest("northwind_cross_entity_")
    datasets = latest("dataset_preparation_")
    tpch = latest("tpch_reconstruction_")
    recalc = latest("archive_recalculation_")
    extension = latest("extension_run_")

    d = table_check(
        "Northwind reconstruction",
        nw / "northwind_reconstruction.csv",
        6, ["Passed"]
    )

    verify(
        "Northwind record-level comparison",
        d.Mismatches.eq(0).all()
        and d.SourceRecords.eq(d.GraphRecords).all(),
        nw
    )

    for name, path, rows, groups in [
        (
            "Regional KPIs",
            regional / "kpi_validation_summary.csv",
            7, 9
        ),
        (
            "Cross-entity KPIs",
            cross / "results/validation_summary.csv",
            7, 336
        ),
        (
            "TPC-H KPIs",
            tpch / "results/validation_summary.csv",
            6, 700
        )
    ]:
        d = pd.read_csv(path)
        verify(
            name,
            len(d) == rows
            and d.Groups.eq(groups).all()
            and d.MaxError.le(0.01).all()
            and d.Passed.all(),
            path
        )

    table_check(
        "Dataset preparation and FD validation",
        datasets / "results/dataset_validation.csv",
        23, ["Passed"]
    )

    for filename in [
        "tpch_reconstruction.csv",
        "tpch_reconstruction_c.csv"
    ]:
        d = table_check(
            filename,
            tpch / "results" / filename,
            3, ["Passed"]
        )

        verify(
            filename + " zero mismatches",
            d.Mismatches.eq(0).all()
            and d.SourceRecords.eq(d.GraphRecords).all()
        )

    d = table_check(
        "TPC-H metadata reuse",
        tpch / "results/tpch_metadata_comparison.csv",
        4, ["Passed"]
    )

    verify(
        "TPC-H metadata counts",
        d.InlineValues.sum() == 1366144
        and d["5GNFValues"].sum() == 21
        and d.DimensionalValues.sum() == 21
    )

    d = pd.read_csv(recalc / "recalculation_validation.csv")

    verify(
        "Archived-input recalculation",
        len(d) == 12 and d.Status.eq("MATCH").all(),
        recalc
    )

    table_check(
        "Reproduced Northwind scenarios",
        extension / "extensions/results/"
        "northwind_decision_input_validation.csv",
        270,
        ["HistoricalMetricsMatched", "TotalsPreserved"]
    )

    for filename in [
        "economic_decision_raw.csv",
        "economic_decision_allocations.csv",
        "economic_decision_primary_summary.csv",
        "economic_decision_sensitivity_summary.csv"
    ]:
        expected = pd.read_csv(
            ROOT / "extensions/results" / filename
        )
        actual = pd.read_csv(
            extension / "extensions/results" / filename
        )

        try:
            pd.testing.assert_frame_equal(
                expected, actual,
                check_dtype=False,
                check_exact=False,
                rtol=1e-9,
                atol=1e-7
            )
            verify(filename, True, extension)

        except AssertionError as error:
            verify(filename, False, str(error))

    for item in [
        "Fresh query runtime trials",
        "Fresh physical storage measurements",
        "Fresh scalability latency trials",
        "Fresh committed and rollback transaction trials",
        "Fresh TPC-H incomplete-update scenarios"
    ]:
        record(
            item, "NOT_RERUN",
            "Original measurements retained"
        )

else:
    raise RuntimeError("Use archive or reproduction")

OUT = RUNS / datetime.now().strftime(
    f"audit_{MODE}_%Y%m%d_%H%M%S_%f"
)
OUT.mkdir(parents=True, exist_ok=False)

df = pd.DataFrame(checks)
df.to_csv(OUT / "audit.csv", index=False)

print("\nAUDIT SUMMARY")
print(df.Status.value_counts().to_string())
print("Output:", OUT)

if df.Status.eq("FAIL").any():
    raise RuntimeError("Audit contains failed checks")

print("Audit: PASSED within the documented scope")