from pathlib import Path
import hashlib
import platform
import subprocess
import sys
import os

import numpy as np
import pandas as pd

OUT = Path("extensions/results")

AUDIT = OUT / "extension_final_audit.csv"
MANIFEST = OUT / "extension_file_manifest.csv"
ENV = OUT / "extension_environment.txt"

assert not any(p.exists() for p in [AUDIT, MANIFEST, ENV])

checks = []


def check(name, passed):

    passed = bool(passed)

    checks.append({
        "Check": name,
        "Passed": passed
    })

    print(name, "PASS" if passed else "FAIL")


def load(name):

    return pd.read_csv(OUT / f"{name}.csv")


# 1. Original experiment integrity.

original = pd.read_csv(
    "results/final_file_manifest.csv"
)

bad = []

for _, row in original.iterrows():

    p = Path(row.File)

    if not p.is_file():
        bad.append(row.File)
        continue

    checksum = hashlib.sha256(
        p.read_bytes()
    ).hexdigest()

    if checksum != row.SHA256:
        bad.append(row.File)

check(
    "Original 111 files unchanged",
    len(original) == 111 and not bad
)

# 2. Northwind scenario reconstruction.

nw = load("northwind_decision_input_validation")

check(
    "Northwind historical scenario validation",
    len(nw) == 270
    and nw.HistoricalMetricsMatched.all()
    and nw.TotalsPreserved.all()
)

details = load("northwind_decision_inputs")

check("Northwind detailed KPI rows", len(details) == 2453)

# 3. Economic decision model.

economic = load("economic_decision_raw")

primary = economic[
    (economic.Alpha == 1) &
    (economic.Capacity == 0.40)
]

check("Economic sensitivity evaluations", len(economic) == 4293)
check("Primary economic evaluations", len(primary) == 477)

check(
    "Economic scenario completeness",
    len(economic.drop_duplicates([
        "Dataset", "Operation", "Scenario",
        "Budget", "System"
    ])) == 333
)

check(
    "Economic regret nonnegative",
    economic.RegretPercent.ge(0).all()
)

check(
    "Oracle utility dominance",
    (
        economic.AchievedUtility
        <= economic.OracleUtility + 1e-10
    ).all()
)

allocations = load("economic_decision_allocations")

budget = allocations.groupby([
    "Dataset", "Operation", "Scenario",
    "Budget", "System", "ReportingPolicy"
])[[
    "OptimalBudgetUnits", "SelectedBudgetUnits"
]].sum()

check(
    "Budget conservation",
    np.allclose(budget.to_numpy(), 100000, atol=0.01, rtol=0)
)

check(
    "Budget capacity constraints",
    allocations[[
        "OptimalBudgetUnits", "SelectedBudgetUnits"
    ]].ge(-1e-8).all().all()
    and allocations[[
        "OptimalBudgetUnits", "SelectedBudgetUnits"
    ]].le(40000.01).all().all()
)

aliases = economic[
    economic.ReportingPolicy == "AliasReconciled"
]

check(
    "Alias reconciliation control",
    aliases.RegretPercent.abs().le(1e-8).all()
)

# 4. Atomic commits and failure recovery.

for dataset, count in [
    ("northwind", 90),
    ("tpch", 42)
]:

    for mode in ["commit", "rollback"]:

        df = load(f"{dataset}_atomic_{mode}_raw")

        valid = (
            len(df) == count
            and df.Validation.all()
            and df.MaxKPIError.le(0.01).all()
        )

        if dataset == "northwind":

            valid = (
                valid
                and df.FDViolations.eq(0).all()
                and df.MetadataMismatches.eq(0).all()
            )

        else:

            valid = (
                valid
                and df.InvalidAssignments.eq(0).all()
            )

            if mode == "rollback":

                valid = (
                    valid
                    and df.FaultCode.fillna("")
                    .str.contains("Constraint").all()
                )

        check(f"{dataset} {mode}", valid)

# 5. Committed partial-update experiments.

partial = load("northwind_committed_partial_raw")

check(
    "Northwind committed batches",
    len(partial) == 90
    and partial.BatchCommitted.all()
    and partial.BusinessUpdateComplete.eq(
        partial.StaleOrders.eq(0)
    ).all()
)

partial = load("tpch_atomic_partial_raw")

check(
    "TPC-H committed batches",
    len(partial) == 21
    and partial.Validation.all()
    and partial.InvalidAssignments.eq(0).all()
    and partial.MaxKPIError.le(0.01).all()
)

# 6. Statistics and sensitivity.

stats = load("extension_statistical_comparisons")

check(
    "Statistical comparisons",
    len(stats) == 42
    and stats.Adjusted_P.between(0, 1).all()
    and (
        stats.Adjusted_P + 1e-12 >= stats.P_Value
    ).all()
    and stats.Significant.eq(
        stats.Adjusted_P < 0.05
    ).all()
)

check(
    "Sensitivity summary",
    len(load("economic_sensitivity_ranges")) == 15
)

# 7. Figure files.

for figure in [
    "economic_decision_impact",
    "transaction_comparison"
]:

    for extension in ["pdf", "png"]:

        path = Path("extensions/figures") / (
            f"{figure}.{extension}"
        )

        check(
            f"Figure {figure}.{extension}",
            path.is_file() and path.stat().st_size > 1000
        )

audit = pd.DataFrame(checks)

print("\nChecks passed:", audit.Passed.sum(), "/", len(audit))

assert audit.Passed.all(), "Audit failed"

audit.to_csv(AUDIT, index=False, mode="x")

# 8. Record environment.

def command(args):

    try:
        return subprocess.check_output(
            args, text=True, timeout=30
        ).strip()
    except Exception:
        return "Unavailable"


with ENV.open("x", encoding="utf-8") as f:

    f.write(platform.platform() + "\n")
    f.write(sys.version + "\n")
    f.write(f"Logical processors: {os.cpu_count()}\n")
    f.write(command(["docker", "--version"]) + "\n")
    f.write("Neo4j: 5.26.35 Community Edition\n")
    f.write(command([
        "docker", "info", "--format",
        "Docker CPUs: {{.NCPU}}; Memory: {{.MemTotal}}"
    ]) + "\n")
    f.write(command([
        sys.executable, "-m", "pip", "freeze"
    ]) + "\n")

# 9. Extension file checksum manifest.

manifest = []

for folder in [
    "extensions/scripts",
    "extensions/results",
    "extensions/figures"
]:

    for path in sorted(Path(folder).rglob("*")):

        if not path.is_file():
            continue

        if "__pycache__" in path.parts:
            continue

        if path.suffix not in [
            ".py", ".csv", ".txt", ".pdf", ".png"
        ]:
            continue

        manifest.append({
            "File": path.as_posix(),
            "Bytes": path.stat().st_size,
            "SHA256": hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
        })

pd.DataFrame(manifest).to_csv(
    MANIFEST, index=False, mode="x"
)

print("Extension files recorded:", len(manifest))
print("FINAL EXTENSION AUDIT: PASSED")