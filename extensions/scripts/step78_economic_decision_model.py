from pathlib import Path
import itertools
import numpy as np
import pandas as pd
from scipy.stats import kendalltau

OUT = Path("extensions/results")
ORIGINAL = Path("results")

BUDGET = 100000
ALPHAS = [0.25, 1.0, 4.0]
CAPS = [0.30, 0.40, 0.50]

files = [
    OUT / "economic_decision_raw.csv",
    OUT / "economic_decision_allocations.csv",
    OUT / "economic_decision_primary_summary.csv",
    OUT / "economic_decision_sensitivity_summary.csv"
]

assert not any(f.exists() for f in files), "Output already exists"

n = pd.read_csv(OUT / "northwind_decision_inputs.csv")
n = n.rename(columns={
    "OldRegion": "OldGroup",
    "NewRegion": "NewGroup"
})

audit = pd.read_csv(
    OUT / "northwind_decision_input_validation.csv"
)

assert len(audit) == 270
assert audit.HistoricalMetricsMatched.all()
assert audit.TotalsPreserved.all()

t = pd.read_csv(
    ORIGINAL / "tpch_reliability_details.csv"
)

t = t.rename(columns={
    "Mode": "Group",
    "OfficialMode": "OfficialGroup"
})

t["Dataset"] = "TPC-H"
t["Operation"] = "Rename"
t["OldGroup"] = t["Scenario"]
t["NewGroup"] = t["Scenario"] + " Updated"

d = pd.concat([n, t], ignore_index=True)

keys = ["Dataset", "Operation", "Scenario", "Budget"]

assert not d.duplicated(keys + ["System", "Group"]).any()
assert len(d.drop_duplicates(keys + ["System"])) == 333

d["OfficialGroup"] = (
    d.OfficialGroup.astype(str).str.lower().eq("true")
)

assert np.isfinite(d[["ReferenceSales", "ActualSales"]]).all().all()
assert (d[["ReferenceSales", "ActualSales"]] >= 0).all().all()


def weights(sales):
    sales = np.asarray(sales, dtype=float)
    assert sales.sum() > 0
    return sales / sales.sum()


def optimize(w, alpha, cap):
    scale = alpha / len(w)

    assert np.count_nonzero(w > 0) * cap >= 1 - 1e-12

    low = 0.0
    high = w.max() / scale + 1

    for _ in range(120):
        lam = (low + high) / 2
        x = np.clip(w / lam - scale, 0, cap)

        if x.sum() > 1:
            low = lam
        else:
            high = lam

    lam = (low + high) / 2
    x = np.clip(w / lam - scale, 0, cap)

    assert abs(x.sum() - 1) < 1e-10
    assert (x >= 0).all()
    assert (x <= cap + 1e-10).all()

    marginal = w / (scale + x)

    zero = x < 1e-9
    capped = x > cap - 1e-9
    interior = ~(zero | capped)

    assert (marginal[zero] <= lam + 1e-7).all()
    assert (marginal[capped] >= lam - 1e-7).all()
    assert (np.abs(marginal[interior] - lam) <= 1e-7).all()

    return x


def utility(x, w, alpha):
    return float(
        np.dot(w, np.log1p(x / (alpha / len(w))))
    )


def ranking(x):
    return np.argsort(-x, kind="stable")


results = []
allocations = []

for key, block in d.groupby(keys):

    dataset, operation, scenario, budget = key

    assert set(block.System) == {"A", "B", "C"}

    common_ref = None
    common_groups = None

    for system, g in block.groupby("System"):

        assert abs(
            g.ReferenceSales.sum() -
            g.ActualSales.sum()
        ) <= 0.01

        official = g[g.OfficialGroup].sort_values("Group")
        names = official.Group.tolist()

        expected_groups = 9 if dataset == "Northwind" else 7
        assert len(names) == expected_groups

        assert (
            g.loc[~g.OfficialGroup, "ReferenceSales"]
            .abs().le(0.01).all()
        )

        ref = official.ReferenceSales.to_numpy(dtype=float)
        reported = official.ActualSales.to_numpy(dtype=float)

        if common_ref is None:
            common_ref = ref.copy()
            common_groups = names
        else:
            assert names == common_groups
            assert np.allclose(
                ref, common_ref, atol=0.01, rtol=0
            )

        ref = common_ref
        w = weights(ref)

        excluded = g.loc[
            ~g.OfficialGroup, "ActualSales"
        ].sum()

        policies = {"StrictOfficial": reported.copy()}

        if operation == "Rename":

            old = g.OldGroup.iloc[0]
            new = g.NewGroup.iloc[0]

            assert old not in names and new in names

            assert set(
                g.loc[~g.OfficialGroup, "Group"]
            ).issubset({old})

            reconciled = reported.copy()
            reconciled[names.index(new)] += excluded

            policies["AliasReconciled"] = reconciled

        else:
            assert g.OfficialGroup.all()

        for policy, observed in policies.items():

            w_hat = weights(observed)

            expected_rank = ranking(ref)
            actual_rank = ranking(observed)

            top1 = int(
                expected_rank[0] == actual_rank[0]
            )

            top3 = int(
                set(expected_rank[:3]) ==
                set(actual_rank[:3])
            )

            optimal_sales = ref[expected_rank[:3]].sum()
            selected_sales = ref[actual_rank[:3]].sum()

            selection_loss = 100 * max(
                0, optimal_sales - selected_sales
            ) / optimal_sales

            tau = kendalltau(ref, observed).statistic

            for alpha, cap in itertools.product(ALPHAS, CAPS):

                optimal = optimize(w, alpha, cap)
                selected = optimize(w_hat, alpha, cap)

                optimal_value = utility(optimal, w, alpha)
                actual_value = utility(selected, w, alpha)

                assert actual_value <= optimal_value + 1e-10

                regret = 100 * max(
                    0, optimal_value - actual_value
                ) / optimal_value

                shift = 0.5 * np.abs(
                    optimal - selected
                ).sum()

                if regret < 1e-10:
                    regret = 0.0

                if shift < 1e-10:
                    shift = 0.0

                row = {
                    "Dataset": dataset,
                    "Operation": operation,
                    "Scenario": scenario,
                    "Budget": budget,
                    "System": system,
                    "ReportingPolicy": policy,
                    "Alpha": alpha,
                    "Capacity": cap,
                    "BudgetUnits": BUDGET
                }

                results.append({
                    **row,
                    "Top1Correct": top1,
                    "Top3Correct": top3,
                    "KendallTauB": tau,
                    "SelectionLossPercent": selection_loss,
                    "OracleUtility": optimal_value,
                    "AchievedUtility": actual_value,
                    "RegretPercent": regret,
                    "ReallocationPercent": 100 * shift,
                    "ReallocationUnits": BUDGET * shift
                })

                if alpha == 1 and cap == 0.40:

                    for i, name in enumerate(names):

                        allocations.append({
                            **row,
                            "Group": name,
                            "ReferenceSales": ref[i],
                            "ReportedSales": observed[i],
                            "OptimalBudgetUnits": (
                                optimal[i] * BUDGET
                            ),
                            "SelectedBudgetUnits": (
                                selected[i] * BUDGET
                            )
                        })

raw = pd.DataFrame(results)
allocation = pd.DataFrame(allocations)

primary = raw[
    (raw.Alpha == 1) &
    (raw.Capacity == 0.40)
]

assert len(raw) == 4293
assert len(primary) == 477

strict = primary[
    primary.ReportingPolicy == "StrictOfficial"
]

for dataset, operation, filename, scenario_col in [
    (
        "Northwind",
        "Rename",
        "decision_reliability_raw.csv",
        "Region"
    ),
    (
        "Northwind",
        "Reclassification",
        "reclassification_generalization_raw.csv",
        "Country"
    ),
    (
        "TPC-H",
        "Rename",
        "tpch_decision_reliability_raw.csv",
        "Scenario"
    )
]:

    historical = pd.read_csv(ORIGINAL / filename)
    historical = historical.rename(
        columns={scenario_col: "Scenario"}
    )

    actual = strict[
        (strict.Dataset == dataset) &
        (strict.Operation == operation)
    ]

    check = historical.merge(
        actual,
        on=["System", "Scenario", "Budget"],
        suffixes=("_Old", "_New"),
        how="outer",
        validate="one_to_one",
        indicator=True
    )

    assert check["_merge"].eq("both").all()
    assert check.Top3Correct_Old.eq(
        check.Top3Correct_New
    ).all()

    if "Top1Correct_Old" in check:

        assert check.Top1Correct_Old.eq(
            check.Top1Correct_New
        ).all()

    if dataset == "TPC-H":

        assert np.allclose(
            check.SelectionLossPercent_Old,
            check.SelectionLossPercent_New,
            rtol=0,
            atol=1e-8
        )


def summarize(frame, groups):

    summary = frame.groupby(groups).agg(
        Scenarios=("Scenario", "size"),
        Top1Accuracy=("Top1Correct", "mean"),
        Top3Accuracy=("Top3Correct", "mean"),
        MeanSelectionLoss=("SelectionLossPercent", "mean"),
        MeanRegretPercent=("RegretPercent", "mean"),
        MaxRegretPercent=("RegretPercent", "max"),
        MeanReallocationPercent=("ReallocationPercent", "mean"),
        MeanReallocationUnits=("ReallocationUnits", "mean")
    ).reset_index()

    summary[["Top1Accuracy", "Top3Accuracy"]] *= 100

    return summary


groups = [
    "Dataset",
    "Operation",
    "ReportingPolicy",
    "System"
]

summary = summarize(primary, groups)

sensitivity = summarize(
    raw,
    groups + ["Alpha", "Capacity"]
)

assert len(summary) == 15
assert len(sensitivity) == 135

for path, frame in zip(
    files,
    [raw, allocation, summary, sensitivity]
):
    frame.to_csv(path, index=False, mode="x")

print("\nECONOMIC DECISION RESULTS")
print(summary.round(5).to_string(index=False))

print("\nOriginal scenarios:", 333)
print("Primary evaluations:", len(primary))
print("Sensitivity evaluations:", len(raw))
print("Validation: PASSED")
print("All economic consequences are simulated.")