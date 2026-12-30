from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

OUT = Path("extensions/results")
FIG = Path("extensions/figures")
FIG.mkdir(parents=True, exist_ok=True)

plt.rcParams.update({
    "font.size": 9,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "pdf.fonttype": 42
})

systems = ["A", "B", "C"]
colors = ["#777777", "#0072B2", "#D55E00"]

economic = pd.read_csv(
    OUT / "economic_decision_primary_summary.csv"
)

sensitivity = pd.read_csv(
    OUT / "economic_sensitivity_ranges.csv"
)

keys = [
    "Dataset", "Operation",
    "ReportingPolicy", "System"
]

economic = economic.merge(
    sensitivity, on=keys, validate="one_to_one"
)

conditions = [
    ("Northwind", "Rename", "StrictOfficial"),
    ("TPC-H", "Rename", "StrictOfficial"),
    ("Northwind", "Reclassification", "StrictOfficial"),
    ("Northwind", "Rename", "AliasReconciled"),
    ("TPC-H", "Rename", "AliasReconciled")
]

labels = [
    "NW rename\nstrict",
    "TPC-H rename\nstrict",
    "NW reclass.",
    "NW rename\nalias",
    "TPC-H rename\nalias"
]

width = 0.24
x = np.arange(len(conditions))

fig, axes = plt.subplots(1, 2, figsize=(9, 3.5))

for j, system in enumerate(systems):

    rows = []

    for dataset, operation, policy in conditions:

        g = economic[
            (economic.Dataset == dataset) &
            (economic.Operation == operation) &
            (economic.ReportingPolicy == policy) &
            (economic.System == system)
        ]

        assert len(g) == 1
        rows.append(g.iloc[0])

    g = pd.DataFrame(rows)
    position = x + (j - 1) * width

    regret = g.MeanRegretPercent.to_numpy()

    lower = np.maximum(
        0, regret - g.MinMeanRegret.to_numpy()
    )

    upper = np.maximum(
        0, g.MaxMeanRegret.to_numpy() - regret
    )

    axes[0].bar(
        position, regret, width,
        label=f"System {system}",
        color=colors[j],
        yerr=[lower, upper],
        capsize=2
    )

    axes[1].bar(
        position,
        g.MeanReallocationPercent,
        width,
        color=colors[j]
    )

    for ax, values in [
        (axes[0], regret),
        (axes[1], g.MeanReallocationPercent)
    ]:
        for px, value in zip(position, values):
            if abs(value) < 1e-8:
                ax.plot(
                    px, 0, "_",
                    color=colors[j],
                    clip_on=False
                )

axes[0].set_ylabel("Mean decision regret (%)")
axes[0].set_title("(a) Simulated utility loss")

axes[1].set_ylabel("Budget reallocation (%)")
axes[1].set_title("(b) Simulated allocation displacement")

for ax in axes:
    ax.set_xticks(x, labels, fontsize=8)
    ax.grid(axis="y", alpha=0.2)
    ax.set_axisbelow(True)

fig.legend(
    *axes[0].get_legend_handles_labels(),
    loc="upper center", ncol=3, frameon=False
)

fig.tight_layout(rect=(0, 0, 1, 0.88))

for extension in ["pdf", "png"]:
    path = FIG / f"economic_decision_impact.{extension}"
    assert not path.exists()
    fig.savefig(path, dpi=300, bbox_inches="tight")

plt.close(fig)

# Figure 2: Transaction latency and partial-update error.

nw = pd.read_csv(
    OUT / "northwind_atomic_commit_raw.csv"
)
nw["Dataset"] = "Northwind"

tpch = pd.read_csv(
    OUT / "tpch_atomic_commit_raw.csv"
)
tpch["Dataset"] = "TPC-H"

timing = pd.concat([nw, tpch]).groupby(
    ["Dataset", "Operation", "System"]
).Total_ms.median()

nw_partial = pd.read_csv(
    OUT / "northwind_committed_partial_raw.csv"
)
nw_partial["Dataset"] = "Northwind"

tpch_partial = pd.read_csv(
    OUT / "tpch_atomic_partial_raw.csv"
)
tpch_partial["Dataset"] = "TPC-H"

partial = pd.concat([nw_partial, tpch_partial]).groupby(
    ["Dataset", "Operation", "System"]
).WAPE_Percent.mean()

timing_cases = [
    ("Northwind", "Rename"),
    ("Northwind", "Reclassification"),
    ("TPC-H", "Rename"),
    ("TPC-H", "Correction")
]

partial_cases = [
    ("Northwind", "Rename"),
    ("Northwind", "Reclassification"),
    ("TPC-H", "Rename")
]

fig, axes = plt.subplots(1, 2, figsize=(8.5, 3.4))

for j, system in enumerate(systems):

    values = [
        timing.loc[(dataset, operation, system)]
        for dataset, operation in timing_cases
    ]

    axes[0].bar(
        np.arange(4) + (j - 1) * width,
        values, width,
        color=colors[j],
        label=f"System {system}"
    )

    values = [
        partial.loc[(dataset, operation, system)]
        for dataset, operation in partial_cases
    ]

    axes[1].bar(
        np.arange(3) + (j - 1) * width,
        values, width,
        color=colors[j]
    )

axes[0].set_yscale("log")
axes[0].set_ylabel("Median transaction time (ms)")
axes[0].set_title("(a) Complete atomic updates")

axes[0].set_xticks(
    np.arange(4),
    ["NW\nrename", "NW\nreclass.",
     "TPC-H\nrename", "TPC-H\ncorrection"]
)

axes[1].set_ylabel("Mean WAPE (%)")
axes[1].set_title("(b) Committed partial updates")

axes[1].set_xticks(
    np.arange(3),
    ["NW\nrename", "NW\nreclass.", "TPC-H\nrename"]
)

for ax in axes:
    ax.grid(axis="y", alpha=0.2)
    ax.set_axisbelow(True)

fig.legend(
    *axes[0].get_legend_handles_labels(),
    loc="upper center", ncol=3, frameon=False
)

fig.tight_layout(rect=(0, 0, 1, 0.88))

for extension in ["pdf", "png"]:
    path = FIG / f"transaction_comparison.{extension}"
    assert not path.exists()
    fig.savefig(path, dpi=300, bbox_inches="tight")

plt.close(fig)

print("Economic decision figure: CREATED")
print("Transaction comparison figure: CREATED")
print("Figure generation: PASSED")