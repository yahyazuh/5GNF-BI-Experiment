import sys
import json
import random
import subprocess
import time
from pathlib import Path

import duckdb
import pandas as pd
from neo4j import GraphDatabase
from neo4j.exceptions import Neo4jError

MODE = sys.argv[1]
assert MODE in ["commit", "rollback", "partial"]

OUT = Path("extensions/results")
RAW = OUT / f"tpch_atomic_{MODE}_raw.csv"
SUMMARY = OUT / f"tpch_atomic_{MODE}_summary.csv"

assert not RAW.exists()
assert not SUMMARY.exists()

BATCH = 1000

info = json.loads(subprocess.check_output([
    "docker", "inspect", "dss-neo4j-tpch"
]))[0]

assert info["State"]["Running"]

assert any(
    m.get("Name") == "dss_bi_tpch_data"
    and m["Destination"] == "/data"
    for m in info["Mounts"]
)

auth = next(
    x.split("=", 1)[1]
    for x in info["Config"]["Env"]
    if x.startswith("NEO4J_AUTH=")
)

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=tuple(auth.split("/", 1))
)

driver.verify_connectivity()

KEYS = [
    "MarketSegment",
    "OrderPriority",
    "ShipMode",
    "ShipInstruction"
]

conn = duckdb.connect(
    "data/tpch_sf01.duckdb", read_only=True
)

base = conn.execute("""
    SELECT c_mktsegment AS MarketSegment,
           o_orderpriority AS OrderPriority,
           l_shipmode AS ShipMode,
           l_shipinstruct AS ShipInstruction,
           COUNT(*) AS LineItems,
           SUM(l_extendedprice*(1-l_discount)) AS NetSales
    FROM lineitem
    JOIN orders ON l_orderkey=o_orderkey
    JOIN customer ON o_custkey=c_custkey
    GROUP BY 1,2,3,4
""").fetchdf().set_index(KEYS).sort_index()

samples = conn.execute("""
    SELECT l_orderkey AS OrderID,
           l_linenumber AS LineNumber,
           c_mktsegment AS MarketSegment,
           o_orderpriority AS OrderPriority,
           l_shipmode AS ShipMode,
           l_shipinstruct AS ShipInstruction,
           l_extendedprice*(1-l_discount) AS Revenue
    FROM lineitem
    JOIN orders ON l_orderkey=o_orderkey
    JOIN customer ON o_custkey=c_custkey
    QUALIFY row_number() OVER (
        PARTITION BY l_shipmode
        ORDER BY l_orderkey,l_linenumber
    ) <= 1000
    ORDER BY ShipMode,OrderID,LineNumber
""").fetchdf()

conn.close()

archive = pd.read_csv(
    "results/tpch_kpi_reference.csv"
).set_index(KEYS).sort_index()

assert len(base) == 700
assert base.LineItems.sum() == 600572
assert base.index.equals(archive.index)

assert base.LineItems.eq(archive.LineItems).all()
assert (
    base.NetSales - archive.NetSales
).abs().le(0.01).all()

modes = sorted(
    base.index.get_level_values("ShipMode").unique()
)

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

partial_A = """
    MATCH (l:AOrderLine {ShipMode:$old})
    WITH l ORDER BY l.OrderID,l.LineNumber LIMIT $budget
    SET l.ShipMode=$new
    RETURN count(l) AS Changed
"""

correct = {
    "A": """
        MATCH (l:AOrderLine
              {OrderID:$oid,LineNumber:$line})
        WHERE l.ShipMode=$old
        SET l.ShipMode=$new
        RETURN count(l) AS Changed
    """,
    "B": """
        MATCH (l:BOrderLine
              {OrderID:$oid,LineNumber:$line})
              -[r:HAS_TRAIT]->(:BMetadataValue
              {category:'ShipMode',value:$old})
        MATCH (t:BMetadataValue
              {category:'ShipMode',value:$new})
        DELETE r
        CREATE (l)-[:HAS_TRAIT]->(t)
        RETURN count(l) AS Changed
    """,
    "C": """
        MATCH (l:COrderLine
              {OrderID:$oid,LineNumber:$line})
              -[r:HAS_SHIP_MODE]->(:CShipMode {name:$old})
        MATCH (t:CShipMode {name:$new})
        DELETE r
        CREATE (l)-[:HAS_SHIP_MODE]->(t)
        RETURN count(l) AS Changed
    """
}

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

agg = """
    count(l) AS LineItems,
    sum(l.ExtendedPrice*(1-l.Discount)) AS NetSales
"""

integrity = {
    "A": """
        MATCH (l:AOrderLine)
        RETURN count(l) AS Lines,
        sum(CASE WHEN l.ShipMode IS NULL
              OR l.OrderID IS NULL
              OR l.LineNumber IS NULL
              THEN 1 ELSE 0 END) AS Invalid
    """,
    "B": """
        MATCH (l:BOrderLine)
        OPTIONAL MATCH (l)-[:HAS_TRAIT]->
            (t:BMetadataValue {category:'ShipMode'})
        WITH l,count(t) AS n,count(t.value) AS v
        RETURN count(l) AS Lines,
        sum(CASE WHEN n<>1 OR v<>1
              OR l.OrderID IS NULL
              OR l.LineNumber IS NULL
              THEN 1 ELSE 0 END) AS Invalid
    """,
    "C": """
        MATCH (l:COrderLine)
        OPTIONAL MATCH (l)-[:HAS_SHIP_MODE]->(t:CShipMode)
        WITH l,count(t) AS n,count(t.name) AS v
        RETURN count(l) AS Lines,
        sum(CASE WHEN n<>1 OR v<>1
              OR l.OrderID IS NULL
              OR l.LineNumber IS NULL
              THEN 1 ELSE 0 END) AS Invalid
    """
}


def validate(system, expected):

    with driver.session(database="neo4j") as session:

        actual = pd.DataFrame([
            r.data()
            for r in session.run(queries[system] + agg)
        ]).set_index(KEYS).sort_index()

        structure = session.run(
            integrity[system]
        ).single(strict=True)

    assert actual.index.equals(expected.index)
    assert actual.LineItems.eq(expected.LineItems).all()

    error = float(
        (actual.NetSales - expected.NetSales).abs().max()
    )

    assert error <= 0.01
    assert structure["Lines"] == 600572
    assert structure["Invalid"] == 0

    return actual, error, int(structure["Invalid"])


def move_rows(selected, new):

    expected = base.copy()

    grouped = selected.groupby(KEYS).Revenue.agg(
        LineItems="size", NetSales="sum"
    )

    for key, row in grouped.iterrows():

        target = (
            key[0], key[1], new, key[3]
        )

        expected.loc[key, "LineItems"] -= row.LineItems
        expected.loc[key, "NetSales"] -= row.NetSales

        if target not in expected.index:
            expected.loc[target, :] = [0, 0]

        expected.loc[target, "LineItems"] += row.LineItems
        expected.loc[target, "NetSales"] += row.NetSales

    return expected[
        expected.LineItems > 0
    ].sort_index()


with driver.session(database="neo4j") as session:

    session.run("""
        CREATE INDEX dss_a_shipmode IF NOT EXISTS
        FOR (l:AOrderLine) ON (l.ShipMode)
    """).consume()

    session.run("""
        CREATE CONSTRAINT dss_failure_probe IF NOT EXISTS
        FOR (p:DSSFailureProbe) REQUIRE p.id IS UNIQUE
    """).consume()

    session.run("""
        MERGE (:DSSFailureProbe {id:'existing'})
    """).consume()

    session.run("CALL db.awaitIndexes(300)").consume()


def execute(cypher, params, count, mode):

    injected = False
    fault_code = ""

    with driver.session(database="neo4j") as session:

        t0 = time.perf_counter()

        try:

            with session.begin_transaction() as tx:

                t1 = time.perf_counter()

                result = tx.run(cypher, **params)
                changed = result.single(strict=True)["Changed"]
                counters = result.consume().counters

                assert changed == count

                t2 = time.perf_counter()

                if mode == "rollback":

                    injected = True

                    tx.run("""
                        CREATE (:DSSFailureProbe {id:'existing'})
                    """).consume()

                    raise AssertionError(
                        "Expected constraint violation did not occur"
                    )

                tx.commit()

        except Neo4jError as e:

            if not (
                mode == "rollback"
                and injected
                and "Constraint" in e.code
                and "DSSFailureProbe" in str(e)
            ):
                raise

            fault_code = e.code

        t3 = time.perf_counter()

    if mode == "rollback":
        assert fault_code

    return {
        "ChangedElements": changed,
        "PropertiesSet": counters.properties_set,
        "RelationshipsCreated": counters.relationships_created,
        "RelationshipsDeleted": counters.relationships_deleted,
        "Begin_ms": (t1 - t0) * 1000,
        "Update_ms": (t2 - t1) * 1000,
        "Finalize_ms": (t3 - t2) * 1000,
        "Total_ms": (t3 - t0) * 1000,
        "FaultCode": fault_code
    }


def experiment(system, operation, old):

    selected = samples[samples.ShipMode == old]

    if operation == "Rename":

        new = old + " Updated"

        full = base.reset_index()
        full.loc[full.ShipMode == old, "ShipMode"] = new
        full = full.set_index(KEYS).sort_index()

        affected = int(
            base.xs(old, level="ShipMode").LineItems.sum()
        )

        cypher = rename[system]
        count = affected if system == "A" else 1

        expected = full

        if MODE == "partial" and system == "A":

            cypher = partial_A
            selected = selected.head(BATCH)
            count = len(selected)
            expected = move_rows(selected, new)

        params = {
            "old": old,
            "new": new,
            "budget": BATCH
        }

        restore = rename[system]

    else:

        selected = selected.head(1)

        new = modes[(modes.index(old) + 1) % len(modes)]

        full = move_rows(selected, new)
        expected = full

        affected = count = 1

        sample = selected.iloc[0]

        params = {
            "old": old,
            "new": new,
            "oid": int(sample.OrderID),
            "line": int(sample.LineNumber)
        }

        cypher = restore = correct[system]

    measurements = execute(
        cypher, params, count, MODE
    )

    if MODE == "rollback":

        actual, error, invalid = validate(system, base)

        intended = base
        stale = 0

    else:

        try:

            actual, error, invalid = validate(
                system, expected
            )

            intended = full

            stale = (
                int(actual.xs(old, level="ShipMode").LineItems.sum())
                if operation == "Rename"
                and old in actual.index.get_level_values("ShipMode")
                else 0
            )

        finally:

            reverse = dict(params, old=new, new=old)

            execute(restore, reverse, count, "commit")

            validate(system, base)

    e, a = intended.NetSales.align(
        actual.NetSales, fill_value=0
    )

    wape = 100 * (e - a).abs().sum() / e.sum()

    return {
        "System": system,
        "Operation": operation,
        "Scenario": old,
        "Transaction": MODE,
        "AffectedRecords": affected,
        **measurements,
        "InvalidAssignments": invalid,
        "MaxKPIError": error,
        "StaleRecords": stale,
        "WAPE_Percent": wape,
        "Validation": True
    }


for system in ["A", "B", "C"]:
    validate(system, base)

print("Initial baseline: PASSED")

operations = (
    ["Rename"]
    if MODE == "partial"
    else ["Rename", "Correction"]
)

schedule = [
    (system, operation, mode)
    for system in ["A", "B", "C"]
    for operation in operations
    for mode in modes
]

random.Random(2026).shuffle(schedule)

results = []

for system, operation, mode in schedule:

    results.append(
        experiment(system, operation, mode)
    )

    print(
        "Completed:", len(results),
        system, operation, mode,
        flush=True
    )

for system in ["A", "B", "C"]:
    validate(system, base)

driver.close()

df = pd.DataFrame(results)

assert len(df) == (21 if MODE == "partial" else 42)
assert df.Validation.all()

summary = df.groupby(["Operation", "System"]).agg(
    Runs=("Scenario", "count"),
    Passed=("Validation", "sum"),
    MedianTime_ms=("Total_ms", "median"),
    MedianFinalize_ms=("Finalize_ms", "median"),
    MeanProperties=("PropertiesSet", "mean"),
    MeanEdgesCreated=("RelationshipsCreated", "mean"),
    MeanEdgesDeleted=("RelationshipsDeleted", "mean"),
    InvalidAssignments=("InvalidAssignments", "sum"),
    MaxKPIError=("MaxKPIError", "max"),
    MeanStaleRecords=("StaleRecords", "mean"),
    MeanWAPE=("WAPE_Percent", "mean")
)

df.to_csv(RAW, index=False, mode="x")
summary.to_csv(SUMMARY, mode="x")

print("\nTPC-H TRANSACTION RESULTS")
print(summary.round(4).to_string())

print("\nFinal baseline: PASSED")
print("Validation: PASSED")