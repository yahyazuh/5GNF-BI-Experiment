import csv
import json
import sqlite3
import subprocess
from pathlib import Path
from itertools import zip_longest
from datetime import datetime
from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "repro/runs" / datetime.now().strftime(
    "northwind_validation_%Y%m%d_%H%M%S_%f"
)
OUT.mkdir(parents=True, exist_ok=False)

info = json.loads(subprocess.check_output(
    ["docker", "inspect", "repro-neo4j-northwind"]
))[0]

auth = next(
    x.split("=", 1)[1]
    for x in info["Config"]["Env"]
    if x.startswith("NEO4J_AUTH=")
)

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=tuple(auth.split("/", 1))
)

source = sqlite3.connect(
    (ROOT / "data/northwind.db").as_uri() + "?mode=ro",
    uri=True
)

order_sql = """
SELECT OrderID, ShipCity, ShipCountry, ShipRegion
FROM Orders ORDER BY OrderID
"""

line_sql = """
SELECT rowid, OrderID, ProductID,
       UnitPrice, Quantity, Discount
FROM [Order Details] ORDER BY rowid
"""

order_queries = {
    "A": """
        MATCH (o:AOrder)
        RETURN o.OrderID, o.ShipCity,
               o.ShipCountry, o.ShipRegion
        ORDER BY o.OrderID
    """,
    "B": """
        MATCH (o:BOrder)
        OPTIONAL MATCH (o)-[:HAS_TRAIT]->
            (ci:BMetadataValue {category:'ShipCity'})
        OPTIONAL MATCH (o)-[:HAS_TRAIT]->
            (co:BMetadataValue {category:'ShipCountry'})
        OPTIONAL MATCH (o)-[:HAS_TRAIT]->
            (r:BMetadataValue {category:'ShipRegion'})
        RETURN o.OrderID, ci.value, co.value, r.value
        ORDER BY o.OrderID
    """,
    "C": """
        MATCH (o:COrder)
        OPTIONAL MATCH (o)-[:SHIPS_TO]->(ci:CCity)
            -[:IN_COUNTRY]->(co:CCountry)
            -[:IN_REGION]->(r:CRegion)
        RETURN o.OrderID, ci.name, co.name, r.name
        ORDER BY o.OrderID
    """
}

results = []

def validate(session, system, entity, sql, query):
    expected = source.execute(sql)
    actual = session.run(query)

    source_count = graph_count = mismatches = 0

    for p, q in zip_longest(expected, actual):
        source_count += int(p is not None)
        graph_count += int(q is not None)

        if p != (tuple(q.values()) if q is not None else None):
            mismatches += 1

    passed = source_count == graph_count and mismatches == 0

    results.append({
        "System": system,
        "Entity": entity,
        "SourceRecords": source_count,
        "GraphRecords": graph_count,
        "Mismatches": mismatches,
        "Passed": passed
    })

    print(results[-1], flush=True)

try:
    with driver.session(
        database="neo4j", default_access_mode="READ"
    ) as session:

        for system in "ABC":
            validate(
                session, system, "Orders",
                order_sql, order_queries[system]
            )

            validate(
                session, system, "OrderLines",
                line_sql,
                f"""
                MATCH (l:{system}OrderLine)
                OPTIONAL MATCH
                    (o:{system}Order)-[:HAS_LINE]->(l)
                RETURN l.LineID, o.OrderID, l.ProductID,
                       l.UnitPrice, l.Quantity, l.Discount
                ORDER BY l.LineID
                """
            )

    with (OUT / "northwind_reconstruction.csv").open(
        "w", newline="", encoding="utf-8"
    ) as f:
        writer = csv.DictWriter(
            f, fieldnames=results[0].keys()
        )
        writer.writeheader()
        writer.writerows(results)

    passed = all(r["Passed"] for r in results)

    print("Reconstruction:", "PASSED" if passed else "FAILED")
    print("Results:", OUT)

    if not passed:
        raise RuntimeError("Reconstruction validation failed")

finally:
    source.close()
    driver.close()