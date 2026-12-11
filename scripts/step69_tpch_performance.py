import os
import time
import random
import itertools
import numpy as np
import pandas as pd
from scipy.stats import wilcoxon
from neo4j import GraphDatabase

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

queries = {
    "A": """
        MATCH (c:ACustomer)<-[:PLACED_BY]-(o:AOrder)
        -[:HAS_LINE]->(l:AOrderLine)
        RETURN c.MarketSegment AS MarketSegment,
               o.OrderPriority AS OrderPriority,
               l.ShipMode AS ShipMode,
               l.ShipInstruction AS ShipInstruction,
    """,
    "B": """
        MATCH (c:BCustomer)<-[:PLACED_BY]-(o:BOrder)
        -[:HAS_LINE]->(l:BOrderLine)
        MATCH (c)-[:HAS_TRAIT]->
              (s:BMetadataValue {category:'MarketSegment'})
        MATCH (o)-[:HAS_TRAIT]->
              (p:BMetadataValue {category:'OrderPriority'})
        MATCH (l)-[:HAS_TRAIT]->
              (m:BMetadataValue {category:'ShipMode'})
        MATCH (l)-[:HAS_TRAIT]->
              (i:BMetadataValue {category:'ShipInstruction'})
        RETURN s.value AS MarketSegment,
               p.value AS OrderPriority,
               m.value AS ShipMode,
               i.value AS ShipInstruction,
    """,
    "C": """
        MATCH (c:CCustomer)<-[:PLACED_BY]-(o:COrder)
        -[:HAS_LINE]->(l:COrderLine)
        MATCH (c)-[:IN_SEGMENT]->(s:CMarketSegment)
        MATCH (o)-[:HAS_PRIORITY]->(p:COrderPriority)
        MATCH (l)-[:HAS_SHIP_MODE]->(m:CShipMode)
        MATCH (l)-[:HAS_SHIP_INSTRUCTION]->(i:CShipInstruction)
        RETURN s.name AS MarketSegment,
               p.name AS OrderPriority,
               m.name AS ShipMode,
               i.name AS ShipInstruction,
    """
}

aggregation = """
    count(l) AS LineItems,
    sum(l.ExtendedPrice*(1.0-l.Discount)) AS NetSales
"""

queries = {
    k: v + aggregation for k, v in queries.items()
}

keys = [
    "MarketSegment", "OrderPriority",
    "ShipMode", "ShipInstruction"
]

ref = pd.read_csv("results/tpch_kpi_reference.csv")

expected = {
    tuple(r[k] for k in keys):
    (r.LineItems, r.NetSales)
    for _, r in ref.iterrows()
}

assert len(expected) == 700

# Warm-up
for _ in range(5):
    for query in queries.values():
        driver.execute_query(query, database_="neo4j")

# Balanced randomized execution order
rng = random.Random(2026)
schedule = list(itertools.permutations(queries)) * 5
rng.shuffle(schedule)

results = []

for trial, systems in enumerate(schedule, 1):

    for system in systems:

        start = time.perf_counter()

        records = driver.execute_query(
            queries[system], database_="neo4j"
        ).records

        elapsed = (time.perf_counter()-start)*1000

        actual = {
            tuple(r[k] for k in keys):
            (r["LineItems"], r["NetSales"])
            for r in records
        }

        assert len(records) == 700
        assert actual.keys() == expected.keys()

        assert all(
            actual[k][0] == expected[k][0]
            and abs(actual[k][1]-expected[k][1]) <= 0.01
            for k in expected
        )

        results.append({
            "Trial": trial,
            "System": system,
            "Time_ms": elapsed,
            "ResultRows": len(records)
        })

    print("Completed trial:", trial)

driver.close()

df = pd.DataFrame(results)
df.to_csv("results/tpch_performance_raw.csv", index=False)

summary = df.groupby("System").Time_ms.agg(
    Runs="count",
    Mean="mean",
    Median="median",
    Std="std",
    Minimum="min",
    Maximum="max"
)

summary.to_csv("results/tpch_performance_summary.csv")

print("\nPERFORMANCE RESULTS")
print(summary.round(3).to_string())

# Statistical comparison
p = df.pivot(
    index="Trial", columns="System", values="Time_ms"
)

assert p.shape == (30, 3)

rng = np.random.default_rng(2026)
stats = []

for baseline in ["A", "C"]:

    diff = (p["B"]-p[baseline]).to_numpy()

    samples = rng.choice(
        diff, size=(10000, len(diff)), replace=True
    )

    ci = np.percentile(
        np.median(samples, axis=1), [2.5, 97.5]
    )

    raw_p = wilcoxon(diff).pvalue if np.any(diff) else 1.0
    adjusted_p = min(raw_p*2, 1.0)

    stats.append({
        "Comparison": f"B vs {baseline}",
        "MedianDifference_ms": np.median(diff),
        "CI_Lower": ci[0],
        "CI_Upper": ci[1],
        "P_Value": raw_p,
        "Adjusted_P": adjusted_p,
        "Significant": adjusted_p < 0.05
    })

out = pd.DataFrame(stats)

out.to_csv(
    "results/tpch_performance_statistics.csv",
    index=False
)

print("\nSTATISTICAL RESULTS")
print(out.to_string(index=False))