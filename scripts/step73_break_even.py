import math
import pandas as pd

q = pd.read_csv("results/tpch_scalability_raw.csv")
m = pd.read_csv("results/tpch_maintenance_raw.csv")

q = q[q.ScaleFactor == 0.1]

query = q.groupby("System").Time_ms.mean()

maintenance = m.groupby(
    ["Operation", "System"]
).Time_ms.mean()

rename = maintenance.loc["Rename"]
correction = maintenance.loc["Correction"]

results = []

for system, baseline in [
    ("B", "A"),
    ("B", "C"),
    ("C", "A")
]:

    query_penalty = query[system] - query[baseline]

    rename_saving = rename[baseline] - rename[system]

    correction_penalty = (
        correction[system] - correction[baseline]
    )

    for corrections in [0, 100, 1000]:

        queries = 1000

        overhead = (
            queries * query_penalty
            + corrections * correction_penalty
        )

        if rename_saving > 0:
            required = max(
                0, math.ceil(overhead / rename_saving)
            )
        elif overhead > 0:
            required = "No break-even"
        else:
            required = 0

        results.append({
            "Comparison": f"{system} vs {baseline}",
            "Queries": queries,
            "Corrections": corrections,
            "QueryPenalty_ms": query_penalty,
            "RenameSaving_ms": rename_saving,
            "CorrectionPenalty_ms": correction_penalty,
            "RequiredRenames": required
        })

df = pd.DataFrame(results)

df.to_csv(
    "results/tpch_break_even.csv", index=False
)

print(df.round(3).to_string(index=False))