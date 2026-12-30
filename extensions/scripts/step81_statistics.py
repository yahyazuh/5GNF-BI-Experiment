from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import wilcoxon, binomtest

OUT = Path("extensions/results")

STATS = OUT / "extension_statistical_comparisons.csv"
SENS = OUT / "economic_sensitivity_ranges.csv"

assert not STATS.exists()
assert not SENS.exists()

rng = np.random.default_rng(2026)
results = []


def compare(frame, groups, metric, family,
            method, estimator="mean", scale=1):

    for key, g in frame.groupby(groups):

        if not isinstance(key, tuple):
            key = (key,)

        # Keep repeated budgets together within each target.
        p = g.groupby(
            ["Scenario", "System"]
        )[metric].mean().unstack()

        assert set(p.columns) == {"A", "B", "C"}
        assert not p.isna().any().any()

        for baseline in ["A", "C"]:

            diff = (p["B"] - p[baseline]).to_numpy() * scale
            diff[np.abs(diff) < 1e-8] = 0

            statistic = (
                np.mean if estimator == "mean"
                else np.median
            )

            boot = rng.choice(
                diff, size=(10000, len(diff)), replace=True
            )

            values = statistic(boot, axis=1)
            lower, upper = np.quantile(values, [0.025, 0.975])

            nonzero = diff[diff != 0]

            if len(nonzero) == 0:

                p_value = 1.0

            elif method == "Wilcoxon":

                p_value = wilcoxon(
                    diff, alternative="two-sided",
                    method="auto"
                ).pvalue

            else:

                p_value = binomtest(
                    int((nonzero > 0).sum()),
                    len(nonzero),
                    p=0.5
                ).pvalue

            results.append({
                **dict(zip(groups, key)),
                "Family": family,
                "Metric": metric,
                "Comparison": f"B vs {baseline}",
                "Targets": len(diff),
                "NonzeroPairs": len(nonzero),
                "Estimator": estimator,
                "Difference": statistic(diff),
                "BootstrapLower": lower,
                "BootstrapUpper": upper,
                "Test": method,
                "P_Value": p_value
            })


economic = pd.read_csv(
    OUT / "economic_decision_raw.csv"
)

assert len(economic) == 4293

primary = economic[
    (economic.Alpha == 1) &
    (economic.Capacity == 0.40)
]

assert len(primary) == 477

groups = ["Dataset", "Operation", "ReportingPolicy"]

compare(
    primary, groups, "RegretPercent",
    "Economic regret", "Sign test"
)

compare(
    primary, groups, "Top3Correct",
    "Decision accuracy", "Sign test", scale=100
)

frames = []

for dataset, prefix, count in [
    ("Northwind", "northwind", 90),
    ("TPC-H", "tpch", 42)
]:

    for transaction in ["commit", "rollback"]:

        f = pd.read_csv(
            OUT / f"{prefix}_atomic_{transaction}_raw.csv"
        )

        assert len(f) == count
        assert f.Validation.all()

        f["Dataset"] = dataset
        f["Transaction"] = transaction

        frames.append(f)

timings = pd.concat(frames, ignore_index=True)

compare(
    timings,
    ["Dataset", "Operation", "Transaction"],
    "Total_ms",
    "Transaction latency",
    "Wilcoxon",
    estimator="median"
)

nw = pd.read_csv(
    OUT / "northwind_committed_partial_raw.csv"
)

tpch = pd.read_csv(
    OUT / "tpch_atomic_partial_raw.csv"
)

assert len(nw) == 90
assert len(tpch) == 21

# Independently compare committed TPC-H partial updates
# against the original simulated-update results.

old = pd.read_csv("results/tpch_reliability_raw.csv")

old = old[old.Budget == 1000].rename(
    columns={"ShipMode": "Scenario"}
)

check = old.merge(
    tpch,
    on=["System", "Scenario"],
    validate="one_to_one"
)

assert len(check) == 21

assert (
    check.WAPE - check.WAPE_Percent
).abs().le(1e-6).all()

nw["Dataset"] = "Northwind"
tpch["Dataset"] = "TPC-H"

partial = pd.concat([nw, tpch], ignore_index=True)

compare(
    partial,
    ["Dataset", "Operation"],
    "WAPE_Percent",
    "Committed partial-update error",
    "Sign test"
)

stats = pd.DataFrame(results)

# Holm correction separately for each test family.

stats["Adjusted_P"] = 1.0

for family, g in stats.groupby("Family"):

    ordered = g.sort_values("P_Value")
    m = len(ordered)

    adjusted = np.maximum.accumulate(
        ordered.P_Value.to_numpy()
        * np.arange(m, 0, -1)
    )

    stats.loc[ordered.index, "Adjusted_P"] = np.minimum(
        adjusted, 1
    )

stats["Significant"] = stats.Adjusted_P < 0.05

parameter_summary = economic.groupby([
    "Dataset", "Operation", "ReportingPolicy",
    "System", "Alpha", "Capacity"
]).agg(
    MeanRegret=("RegretPercent", "mean"),
    MeanReallocation=("ReallocationUnits", "mean")
).reset_index()

sensitivity = parameter_summary.groupby([
    "Dataset", "Operation", "ReportingPolicy", "System"
]).agg(
    MinMeanRegret=("MeanRegret", "min"),
    MaxMeanRegret=("MeanRegret", "max"),
    MinReallocation=("MeanReallocation", "min"),
    MaxReallocation=("MeanReallocation", "max")
).reset_index()

stats.to_csv(STATS, index=False, mode="x")
sensitivity.to_csv(SENS, index=False, mode="x")

print("\nSTATISTICAL COMPARISONS")
print(stats[[
    "Dataset", "Operation", "Family", "Comparison",
    "Targets", "Difference", "Adjusted_P", "Significant"
]].round(6).to_string(index=False))

print("\nECONOMIC SENSITIVITY")
print(sensitivity.round(4).to_string(index=False))

print("\nTPC-H historical comparison: PASSED")
print("Statistical analysis: PASSED")