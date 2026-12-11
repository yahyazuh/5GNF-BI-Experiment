import os
import duckdb
import pandas as pd
from collections import Counter
from neo4j import GraphDatabase

c = duckdb.connect(
    "data/tpch_sf01.duckdb", read_only=True
)

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

configs = [
    (
        "BCustomer",
        "customer",
        ["c_custkey"],
        ["CustomerID"],
        ["c_mktsegment"],
        ["MarketSegment"]
    ),
    (
        "BOrder",
        "orders",
        ["o_orderkey"],
        ["OrderID"],
        ["o_orderpriority"],
        ["OrderPriority"]
    ),
    (
        "BOrderLine",
        "lineitem",
        ["l_orderkey", "l_linenumber"],
        ["OrderID", "LineNumber"],
        ["l_shipmode", "l_shipinstruct"],
        ["ShipMode", "ShipInstruction"]
    )
]

results = []

for label, table, source_keys, keys, fields, categories in configs:

    cursor = c.execute(
        "SELECT " + ",".join(source_keys + fields)
        + " FROM " + table
    )

    key_pattern = ",".join(
        f"{k}:row.{k}" for k in keys
    )

    query = f"""
        UNWIND $rows AS row
        MATCH (n:{label} {{{key_pattern}}})
        OPTIONAL MATCH (n)-[:HAS_TRAIT]->(t)
        RETURN [{','.join('n.'+k for k in keys)}] AS ids,
               collect([t.category,t.value]) AS traits
    """

    total = 0
    errors = 0

    while batch := cursor.fetchmany(2000):

        expected = {
            tuple(r[:len(keys)]):
            Counter(zip(categories, r[len(keys):]))
            for r in batch
        }

        rows = [dict(zip(keys, k)) for k in expected]

        actual = {
            tuple(r["ids"]):
            Counter(tuple(t) for t in r["traits"])
            for r in driver.execute_query(
                query, rows=rows
            ).records
        }

        errors += sum(
            expected.get(k) != actual.get(k)
            for k in expected.keys() | actual.keys()
        )

        total += len(batch)

    graph_count = driver.execute_query(
        f"MATCH (n:{label}) RETURN count(n) AS n"
    ).records[0]["n"]

    results.append({
        "Entity": label,
        "SourceRecords": total,
        "GraphRecords": graph_count,
        "Mismatches": errors,
        "Passed": errors == 0 and graph_count == total
    })

driver.close()
c.close()

df = pd.DataFrame(results)
df.to_csv("results/tpch_reconstruction.csv", index=False)

print(df.to_string(index=False))
print("Reconstruction:",
      "PASSED" if df.Passed.all() else "FAILED")