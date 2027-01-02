from pathlib import Path
from datetime import datetime
import numpy as np
import pandas as pd
from scipy.stats import wilcoxon

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "repro/runs" / datetime.now().strftime(
    "statistical_validation_%Y%m%d_%H%M%S_%f"
)
OUT.mkdir(parents=True, exist_ok=False)

checks = []

def verify(family, comparison, raw, adjusted, archived):
    passed = (
        np.isclose(raw, archived.P_Value,
                   rtol=0, atol=1e-12)
        and np.isclose(adjusted, archived.Adjusted_P,
                       rtol=0, atol=1e-12)
        and (adjusted < 0.05) == archived.Significant
    )

    checks.append({
        "Family": family,
        "Comparison": comparison,
        "RecalculatedP": raw,
        "RecalculatedAdjustedP": adjusted,
        "ArchivedAdjustedP": archived.Adjusted_P,
        "Passed": passed
    })

# Independently recompute the original paired tests.
for workload in [
    "query_performance",
    "cross_entity_performance",
    "tpch_performance"
]:
    raw = pd.read_csv(
        ROOT / "results" / f"{workload}_raw.csv"
    )

    archived = pd.read_csv(
        ROOT / "results" / f"{workload}_statistics.csv"
    )

    paired = raw.pivot(
        index="Trial", columns="System", values="Time_ms"
    )

    if len(paired) != 30 or paired.isna().any().any():
        raise RuntimeError("Incomplete paired measurements")

    for baseline in ["A", "C"]:
        diff = paired["B"] - paired[baseline]

        p = wilcoxon(diff).pvalue if np.any(diff) else 1.0

        adjusted = min(2 * p, 1.0)

        label = f"B vs {baseline}"

        row = archived[
            archived.Comparison.eq(label)
        ].iloc[0]

        verify(workload, label, p, adjusted, row)

# Verify the recalculated extension p-values and
# independently implement Holm adjustment.
archived = pd.read_csv(
    ROOT / "extensions/results/"
    "extension_statistical_comparisons.csv"
)

run = sorted(
    (ROOT / "repro/runs").glob("archive_recalculation_*")
)[-1]

recalculated = pd.read_csv(
    run / "extensions/results/"
    "extension_statistical_comparisons.csv"
)

pd.testing.assert_frame_equal(
    archived, recalculated,
    check_dtype=False,
    check_exact=False,
    rtol=1e-10,
    atol=1e-8
)

for family, group in recalculated.groupby("Family"):

    p = group.P_Value.to_numpy()
    order = np.argsort(p)
    n = len(p)

    adjusted_sorted = np.minimum(
        np.maximum.accumulate(
            p[order] * (n - np.arange(n))
        ),
        1.0
    )

    adjusted = np.empty(n)
    adjusted[order] = adjusted_sorted

    print(family, "comparisons:", n)

    for position, (idx, row) in enumerate(group.iterrows()):
        verify(
            family,
            row.Comparison,
            row.P_Value,
            adjusted[position],
            archived.loc[idx]
        )

result = pd.DataFrame(checks)
result.to_csv(
    OUT / "statistical_validation.csv", index=False
)

print("\nSTATISTICAL VALIDATION")
print("Comparisons:", len(result))
print("Passed:", result.Passed.sum())

if len(result) != 48 or not result.Passed.all():
    raise RuntimeError("Statistical inconsistency")

print("Statistical consistency: PASSED")
print("Output:", OUT)