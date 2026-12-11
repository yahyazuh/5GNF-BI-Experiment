import pandas as pd

df = pd.read_csv("results/tpch_reliability_details.csv")
results = []

for (system, scenario, budget), g in df.groupby(
    ["System", "Scenario", "Budget"]
):
    g = g[g.OfficialMode == True].copy()

    assert len(g) == 7
    assert g.Mode.is_unique

    expected = g.sort_values(
        ["ReferenceSales", "Mode"],
        ascending=[False, True]
    ).Mode.tolist()

    actual = g.sort_values(
        ["ActualSales", "Mode"],
        ascending=[False, True]
    ).Mode.tolist()

    optimal = g.loc[
        g.Mode.isin(expected[:3]), "ReferenceSales"
    ].sum()

    selected = g.loc[
        g.Mode.isin(actual[:3]), "ReferenceSales"
    ].sum()

    results.append({
        "System": system,
        "Scenario": scenario,
        "Budget": budget,
        "Top1Correct": int(expected[0] == actual[0]),
        "Top3Correct": int(
            set(expected[:3]) == set(actual[:3])
        ),
        "SelectionLossPercent":
            100 * (optimal-selected)/optimal
    })

out = pd.DataFrame(results)
assert len(out) == 63

out.to_csv(
    "results/tpch_decision_reliability_raw.csv",
    index=False
)

summary = out.groupby("System").agg(
    Scenarios=("Scenario", "count"),
    Top1Accuracy=("Top1Correct", "mean"),
    Top3Accuracy=("Top3Correct", "mean"),
    MeanSelectionLoss=("SelectionLossPercent", "mean"),
    MaxSelectionLoss=("SelectionLossPercent", "max")
)

summary[["Top1Accuracy", "Top3Accuracy"]] *= 100

summary.to_csv(
    "results/tpch_decision_reliability_summary.csv"
)

print(summary.round(6).to_string())