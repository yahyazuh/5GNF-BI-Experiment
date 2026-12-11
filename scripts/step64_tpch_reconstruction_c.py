import os
import duckdb
import pandas as pd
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
        "CCustomer",
        "SELECT c_custkey,c_mktsegment FROM customer",
        ["CustomerID"],
        [("IN_SEGMENT", "CMarketSegment")]
    ),
    (
        "COrder",
        "SELECT o_orderkey,o_orderpriority FROM orders",
        ["OrderID"],
        [("HAS_PRIORITY", "COrderPriority")]
    ),
    (
        "COrderLine",
        """SELECT l_orderkey,l_linenumber,
                  l_shipmode,l_shipinstruct FROM lineitem""",
        ["OrderID", "LineNumber"],
        [
            ("HAS_SHIP_MODE", "CShipMode"),
            ("HAS_SHIP_INSTRUCTION", "CShipInstruction")
        ]
    )
]

results = []

for label, sql, keys, dimensions in configs:

    cursor = c.execute(sql)

    pattern = ",".join(
        f"{k}:row.{k}" for k in keys
    )

    values = ",".join(
        f"[(n)-[:{rel}]->(t:{target}) | t.name]"
        for rel, target in dimensions
    )

    query = f"""
        UNWIND $rows AS row
        MATCH (n:{label} {{{pattern}}})
        RETURN [{','.join('n.'+k for k in keys)}] AS ids,
               [{values}] AS metadata
    """

    total = 0
    errors = 0

    while batch := cursor.fetchmany(2000):

        expected = {
            tuple(r[:len(keys)]):
            [[v] for v in r[len(keys):]]
            for r in batch
        }

        rows = [dict(zip(keys, k)) for k in expected]

        actual = {
            tuple(r["ids"]): r["metadata"]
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
df.to_csv(
    "results/tpch_reconstruction_c.csv", index=False
)

print(df.to_string(index=False))
print("Reconstruction:",
      "PASSED" if df.Passed.all() else "FAILED")