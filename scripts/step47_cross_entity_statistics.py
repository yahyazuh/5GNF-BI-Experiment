import pandas as pd
import numpy as np
from scipy.stats import wilcoxon

df = pd.read_csv("results/cross_entity_performance_raw.csv")

p = df.pivot(
    index="Trial",
    columns="System",
    values="Time_ms"
)

assert p.shape == (30, 3)
assert not p.isna().any().any()
assert df.ResultRows.eq(336).all()

rng = np.random.default_rng(2026)
results = []

for baseline in ["A", "C"]:
    diff = (p["B"] - p[baseline]).to_numpy()

    samples = rng.choice(
        diff, size=(10000, len(diff)), replace=True
    )

    ci = np.percentile(
        np.median(samples, axis=1), [2.5, 97.5]
    )

    test = wilcoxon(diff) if np.any(diff) else None
    raw_p = test.pvalue if test else 1.0
    adjusted_p = min(raw_p * 2, 1.0)

    results.append({
        "Comparison": f"B vs {baseline}",
        "MedianDifference_ms": np.median(diff),
        "CI_Lower": ci[0],
        "CI_Upper": ci[1],
        "P_Value": raw_p,
        "Adjusted_P": adjusted_p,
        "Significant": adjusted_p < 0.05
    })

out = pd.DataFrame(results)
out.to_csv(
    "results/cross_entity_performance_statistics.csv",
    index=False
)

print(out.to_string(index=False))