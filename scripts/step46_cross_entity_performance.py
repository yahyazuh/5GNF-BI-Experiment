import os
import ast
import time
import random
import pandas as pd
from pathlib import Path
from neo4j import GraphDatabase

# Reuse the validated queries from Step 41.
tree = ast.parse(
    Path("scripts/step41_cross_entity_kpi.py")
    .read_text(encoding="utf-8-sig")
)

config = {}

for node in tree.body:
    if isinstance(node, ast.Assign):
        for target in node.targets:
            if isinstance(target, ast.Name):
                if target.id in ["queries", "aggregation"]:
                    config[target.id] = ast.literal_eval(node.value)

queries = {
    k: v + config["aggregation"]
    for k, v in config["queries"].items()
}

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

ref = pd.read_csv("results/kpi_reference_cross_entity.csv")

expected = {
    (r.ShipCountry, r.SupplierCountry):
    (r.LineItems, r.NetSales)
    for r in ref.itertuples()
}

rng = random.Random(2026)
results = []

# Warm-up
for _ in range(5):
    for query in queries.values():
        driver.execute_query(query, database_="neo4j")

# Randomized benchmark
for trial in range(30):
    systems = list(queries)
    rng.shuffle(systems)

    for system in systems:
        start = time.perf_counter()

        records = driver.execute_query(
            queries[system], database_="neo4j"
        ).records

        elapsed = (time.perf_counter() - start) * 1000

        actual = {
            (r["ShipCountry"], r["SupplierCountry"]):
            (r["LineItems"], r["NetSales"])
            for r in records
        }

        assert len(records) == len(expected)
        assert actual.keys() == expected.keys()

        assert all(
            actual[k][0] == expected[k][0]
            and abs(actual[k][1]-expected[k][1]) <= 0.01
            for k in expected
        )

        results.append({
            "Trial": trial + 1,
            "System": system,
            "Time_ms": elapsed,
            "ResultRows": len(records)
        })

    print("Completed trial:", trial + 1)

driver.close()

df = pd.DataFrame(results)

df.to_csv(
    "results/cross_entity_performance_raw.csv",
    index=False
)

summary = df.groupby("System")["Time_ms"].agg(
    Runs="count",
    Mean="mean",
    Median="median",
    Std="std",
    Minimum="min",
    Maximum="max"
)

summary.to_csv(
    "results/cross_entity_performance_summary.csv"
)

print(summary.round(3).to_string())