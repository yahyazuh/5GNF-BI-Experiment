import os
import time
import random
import pandas as pd
from neo4j import GraphDatabase

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

aggregation = (
    "count(DISTINCT o) AS Orders, "
    "count(l) AS LineItems, "
    "sum(l.UnitPrice*l.Quantity*(1.0-l.Discount)) AS NetSales "
    "ORDER BY Region"
)

queries = {
    "A": (
        "MATCH (o:AOrder)-[:HAS_LINE]->(l:AOrderLine) "
        "RETURN o.ShipRegion AS Region, " + aggregation
    ),
    "B": (
        "MATCH (t:BMetadataValue {category:'ShipRegion'})"
        "<-[:HAS_TRAIT]-(o:BOrder)-[:HAS_LINE]->(l:BOrderLine) "
        "RETURN t.value AS Region, " + aggregation
    ),
    "C": (
        "MATCH (r:CRegion)<-[:IN_REGION]-(:CCountry)"
        "<-[:IN_COUNTRY]-(:CCity)<-[:SHIPS_TO]-(o:COrder)"
        "-[:HAS_LINE]->(l:COrderLine) "
        "RETURN r.name AS Region, " + aggregation
    )
}

rng = random.Random(2026)
results = []

# Warm-up
for _ in range(5):
    for query in queries.values():
        driver.execute_query(query, database_="neo4j")

# Randomized paired benchmark
for trial in range(30):
    systems = list(queries)
    rng.shuffle(systems)

    for system in systems:
        start = time.perf_counter()

        records = driver.execute_query(
            queries[system], database_="neo4j"
        ).records

        elapsed = (time.perf_counter() - start) * 1000

        results.append({
            "Trial": trial + 1,
            "System": system,
            "Time_ms": elapsed,
            "ResultRows": len(records)
        })

    print("Completed trial:", trial + 1)

driver.close()

df = pd.DataFrame(results)
df.to_csv("results/query_performance_raw.csv", index=False)

summary = df.groupby("System")["Time_ms"].agg(
    Runs="count",
    Mean="mean",
    Median="median",
    Std="std",
    Minimum="min",
    Maximum="max"
)

summary.to_csv("results/query_performance_summary.csv")
print(summary.round(3).to_string())