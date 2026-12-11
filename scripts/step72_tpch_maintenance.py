import os
import time
import random
import subprocess
import duckdb
import pandas as pd
from neo4j import GraphDatabase

original = "neo4j-bi-tpch"

containers = pd.read_csv(
    "results/tpch_storage_comparison.csv"
).set_index("System").Container.to_dict()

ref = pd.read_csv("results/tpch_kpi_reference.csv")

reference = ref.groupby("ShipMode")[
    ["LineItems", "NetSales"]
].sum()

modes = sorted(reference.index)

c = duckdb.connect(
    "data/tpch_sf01.duckdb", read_only=True
)

samples = c.execute("""
    SELECT l_shipmode AS Mode,
           l_orderkey AS OrderID,
           l_linenumber AS LineNumber,
           l_extendedprice*(1-l_discount) AS Revenue
    FROM lineitem
    QUALIFY row_number() OVER (
        PARTITION BY l_shipmode
        ORDER BY l_orderkey,l_linenumber
    ) = 1
""").fetchdf().set_index("Mode")

c.close()

rename = {
    "A": """
        MATCH (l:AOrderLine {ShipMode:$old})
        SET l.ShipMode=$new
        RETURN count(l) AS Changed
    """,
    "B": """
        MATCH (t:BMetadataValue
        {category:'ShipMode',value:$old})
        SET t.value=$new
        RETURN count(t) AS Changed
    """,
    "C": """
        MATCH (t:CShipMode {name:$old})
        SET t.name=$new
        RETURN count(t) AS Changed
    """
}

correct = {
    "A": """
        MATCH (l:AOrderLine {
            OrderID:$oid,LineNumber:$line
        })
        WHERE l.ShipMode=$old
        SET l.ShipMode=$new
        RETURN count(l) AS Changed
    """,
    "B": """
        MATCH (l:BOrderLine {
            OrderID:$oid,LineNumber:$line
        })-[r:HAS_TRAIT]->(src:BMetadataValue {
            category:'ShipMode',value:$old
        })
        MATCH (tgt:BMetadataValue {
            category:'ShipMode',value:$new
        })
        DELETE r
        CREATE (l)-[:HAS_TRAIT]->(tgt)
        RETURN count(l) AS Changed
    """,
    "C": """
        MATCH (l:COrderLine {
            OrderID:$oid,LineNumber:$line
        })-[r:HAS_SHIP_MODE]->(src:CShipMode {
            name:$old
        })
        MATCH (tgt:CShipMode {name:$new})
        DELETE r
        CREATE (l)-[:HAS_SHIP_MODE]->(tgt)
        RETURN count(l) AS Changed
    """
}

queries = {
    "A": """
        MATCH (l:AOrderLine)
        RETURN l.ShipMode AS Mode,
    """,
    "B": """
        MATCH (l:BOrderLine)-[:HAS_TRAIT]->
        (t:BMetadataValue {category:'ShipMode'})
        RETURN t.value AS Mode,
    """,
    "C": """
        MATCH (l:COrderLine)-[:HAS_SHIP_MODE]->
        (t:CShipMode)
        RETURN t.name AS Mode,
    """
}

agg = """
    count(l) AS LineItems,
    sum(l.ExtendedPrice*(1.0-l.Discount)) AS NetSales
"""

def docker(*args):
    subprocess.run(["docker", *args], check=True)

def connect():
    for _ in range(90):
        d = GraphDatabase.driver(
            "bolt://127.0.0.1:7687",
            auth=("neo4j", os.environ["NEO4J_PASSWORD"])
        )
        try:
            d.verify_connectivity()
            return d
        except Exception:
            d.close()
            time.sleep(2)

    raise RuntimeError("Neo4j startup failed")

def validate(d, system, expected):

    actual = pd.DataFrame([
        r.data() for r in d.execute_query(
            queries[system] + agg
        ).records
    ]).set_index("Mode")

    assert actual.index.is_unique
    assert set(actual.index) == set(expected.index)

    actual = actual.reindex(expected.index)

    assert (
        actual.LineItems == expected.LineItems
    ).all()

    assert (
        (actual.NetSales-expected.NetSales).abs()
        <= 0.01
    ).all()

def execute(d, query, params, expected_changes):

    with d.session(database="neo4j") as session:

        start = time.perf_counter()

        with session.begin_transaction() as tx:

            result = tx.run(query, **params)

            changed = result.single(strict=True)["Changed"]
            counters = result.consume().counters

            assert changed == expected_changes

            tx.commit()

        elapsed = (time.perf_counter()-start)*1000

    return {
        "Time_ms": elapsed,
        "PropertiesSet": counters.properties_set,
        "RelationshipsCreated":
            counters.relationships_created,
        "RelationshipsDeleted":
            counters.relationships_deleted
    }

results = []

schedule = [
    (trial, operation, mode)
    for trial in range(1, 4)
    for operation in ["Rename", "Correction"]
    for mode in modes
]

random.Random(2026).shuffle(schedule)

active = None

docker("stop", "-t", "120", original)

try:
    for system in ["B", "A", "C"]:

        active = containers[system]

        docker("start", active)
        d = connect()

        try:
            # Give inline modelling an indexed lookup.
            if system == "A":
                d.execute_query("""
                    CREATE INDEX a_maintenance_shipmode
                    IF NOT EXISTS
                    FOR (l:AOrderLine) ON (l.ShipMode)
                """)

                d.execute_query(
                    "CALL db.awaitIndexes(300)"
                )

            validate(d, system, reference)

            # Trial zero is an unmeasured warm-up.
            tests = [
                (0, "Rename", modes[0]),
                (0, "Correction", modes[0])
            ] + schedule

            for trial, operation, old in tests:

                expected = reference.copy()

                if operation == "Rename":

                    new = old + " Updated"
                    query = rename[system]

                    expected = expected.rename(
                        index={old:new}
                    )

                    affected = int(
                        reference.loc[old, "LineItems"]
                    )

                    changes = (
                        affected if system == "A" else 1
                    )

                    params = {"old":old, "new":new}

                else:

                    new = modes[
                        (modes.index(old)+1) % len(modes)
                    ]

                    query = correct[system]
                    sample = samples.loc[old]
                    revenue = float(sample.Revenue)

                    expected.loc[old, "LineItems"] -= 1
                    expected.loc[new, "LineItems"] += 1
                    expected.loc[old, "NetSales"] -= revenue
                    expected.loc[new, "NetSales"] += revenue

                    affected = changes = 1

                    params = {
                        "old":old,
                        "new":new,
                        "oid":int(sample.OrderID),
                        "line":int(sample.LineNumber)
                    }

                metrics = execute(
                    d, query, params, changes
                )

                try:
                    validate(d, system, expected)
                finally:
                    # Restore original metadata.
                    reverse = dict(
                        params, old=new, new=old
                    )

                    execute(
                        d, query, reverse, changes
                    )

                if trial > 0:

                    results.append({
                        "System": system,
                        "Trial": trial,
                        "Operation": operation,
                        "ShipMode": old,
                        "AffectedRecords": affected,
                        **metrics,
                        "KPIValidation": True
                    })

                    pd.DataFrame(results).to_csv(
                        "results/tpch_maintenance_raw.csv",
                        index=False
                    )

                    print(
                        system, operation, old,
                        trial, round(metrics["Time_ms"], 3),
                        flush=True
                    )

            validate(d, system, reference)

        finally:
            if system == "A":
                d.execute_query("""
                    DROP INDEX a_maintenance_shipmode
                    IF EXISTS
                """)

            d.close()

        docker("stop", "-t", "120", active)
        active = None

finally:
    if active:
        docker("stop", "-t", "120", active)

    docker("start", original)

df = pd.DataFrame(results)

assert len(df) == 126

summary = df.groupby(
    ["Operation", "System"]
).agg(
    Runs=("Time_ms", "count"),
    Median_ms=("Time_ms", "median"),
    Mean_ms=("Time_ms", "mean"),
    Std_ms=("Time_ms", "std"),
    MeanProperties=("PropertiesSet", "mean"),
    MeanEdgesCreated=("RelationshipsCreated", "mean"),
    MeanEdgesDeleted=("RelationshipsDeleted", "mean")
)

summary.to_csv(
    "results/tpch_maintenance_summary.csv"
)

print("\nMAINTENANCE RESULTS")
print(summary.round(3).to_string())
print("\nValidation: PASSED")