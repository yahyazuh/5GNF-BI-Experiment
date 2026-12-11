import os
import pandas as pd
from neo4j import GraphDatabase

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

configs = [
    ("Customer", "MarketSegment", "CMarketSegment", "IN_SEGMENT", 15000, 5),
    ("Order", "OrderPriority", "COrderPriority", "HAS_PRIORITY", 150000, 5),
    ("OrderLine", "ShipMode", "CShipMode", "HAS_SHIP_MODE", 600572, 7),
    ("OrderLine", "ShipInstruction", "CShipInstruction", "HAS_SHIP_INSTRUCTION", 600572, 4)
]

results = []

for entity, prop, label, rel, expected, distinct in configs:

    a = driver.execute_query(f"""
        MATCH (n:A{entity})
        RETURN count(n.{prop}) AS Assignments,
               count(DISTINCT n.{prop}) AS DistinctValues
    """).records[0]

    b = driver.execute_query(f"""
        MATCH (t:BMetadataValue {{category:$category}})
        OPTIONAL MATCH (n:B{entity})-[r:HAS_TRAIT]->(t)
        RETURN count(DISTINCT t) AS Values,
               count(r) AS Assignments
    """, category=prop).records[0]

    c = driver.execute_query(f"""
        MATCH (t:{label})
        OPTIONAL MATCH (n:C{entity})-[r:{rel}]->(t)
        RETURN count(DISTINCT t) AS Values,
               count(r) AS Assignments
    """).records[0]

    passed = (
        a["Assignments"] == b["Assignments"]
        == c["Assignments"] == expected
        and a["DistinctValues"] == b["Values"]
        == c["Values"] == distinct
    )

    results.append({
        "Category": prop,
        "InlineValues": a["Assignments"],
        "5GNFValues": b["Values"],
        "DimensionalValues": c["Values"],
        "5GNFRelationships": b["Assignments"],
        "DimensionalRelationships": c["Assignments"],
        "Passed": passed
    })

driver.close()

df = pd.DataFrame(results)
df.to_csv("results/tpch_metadata_comparison.csv", index=False)

print(df.to_string(index=False))

a = df.InlineValues.sum()
b = df["5GNFValues"].sum()
c = df.DimensionalValues.sum()

print("Total inline values:", a)
print("Total 5GNF values:", b)
print("Total dimensional values:", c)
print("5GNF value reduction:", 100 * (1-b/a))
print("Reuse ratio:", a/b)
print("Validation:", "PASSED" if df.Passed.all() else "FAILED")