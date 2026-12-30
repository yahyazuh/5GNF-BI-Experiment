import sys
import json
import random
import sqlite3
import subprocess
import time
from pathlib import Path

import pandas as pd
from neo4j import GraphDatabase

MODE = sys.argv[1] if len(sys.argv) > 1 else "commit"
assert MODE in ["commit", "rollback"]

OUT = Path("extensions/results")
RAW = OUT / f"northwind_atomic_{MODE}_raw.csv"
SUMMARY = OUT / f"northwind_atomic_{MODE}_summary.csv"

assert not RAW.exists()
assert not SUMMARY.exists()

container = "dss-neo4j-northwind"

info = json.loads(
    subprocess.check_output(["docker", "inspect", container])
)[0]

assert info["State"]["Running"]

assert any(
    m.get("Name") == "dss_bi_northwind_data"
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

conn = sqlite3.connect(
    "file:data/northwind.db?mode=ro", uri=True
)

source = pd.read_sql_query("""
    SELECT o.OrderID,
           o.ShipCity AS City,
           o.ShipCountry AS Country,
           o.ShipRegion AS Region,
           COUNT(d.OrderID) AS LineItems,
           SUM(d.UnitPrice*d.Quantity*(1-d.Discount)) AS NetSales
    FROM Orders o
    JOIN [Order Details] d ON o.OrderID=d.OrderID
    GROUP BY o.OrderID,o.ShipCity,o.ShipCountry,o.ShipRegion
""", conn).set_index("OrderID").sort_index()

conn.close()

assert len(source) == 16282
assert source.LineItems.sum() == 609283

regions = sorted(source.Region.unique())
countries = sorted(source.Country.unique())

rename = {
    "A": """
        MATCH (o:AOrder {ShipRegion:$old})
        SET o.ShipRegion=$new
        RETURN count(o) AS Changed
    """,
    "B": """
        MATCH (t:BMetadataValue
            {category:'ShipRegion',value:$old})
        SET t.value=$new
        RETURN count(t) AS Changed
    """,
    "C": """
        MATCH (r:CRegion {name:$old})
        SET r.name=$new
        RETURN count(r) AS Changed
    """
}

reclassify = {
    "A": """
        MATCH (o:AOrder
            {ShipCountry:$country,ShipRegion:$old})
        SET o.ShipRegion=$new
        RETURN count(o) AS Changed
    """,
    "B": """
        MATCH (o:BOrder)-[:HAS_TRAIT]->
            (:BMetadataValue
                {category:'ShipCountry',value:$country})
        MATCH (o)-[r:HAS_TRAIT]->(:BMetadataValue
                {category:'ShipRegion',value:$old})
        MATCH (t:BMetadataValue
                {category:'ShipRegion',value:$new})
        DELETE r
        MERGE (o)-[:HAS_TRAIT]->(t)
        RETURN count(o) AS Changed
    """,
    "C": """
        MATCH (c:CCountry {name:$country})
            -[r:IN_REGION]->(:CRegion {name:$old})
        MATCH (t:CRegion {name:$new})
        DELETE r
        MERGE (c)-[:IN_REGION]->(t)
        RETURN count(c) AS Changed
    """
}

metadata = {
    "A": """
        MATCH (o:AOrder)
        RETURN o.OrderID AS OrderID,
            [o.ShipCity] AS Cities,
            [o.ShipCountry] AS Countries,
            [o.ShipRegion] AS Regions
    """,
    "B": """
        MATCH (o:BOrder)
        OPTIONAL MATCH (o)-[:HAS_TRAIT]->(t:BMetadataValue)
        RETURN o.OrderID AS OrderID,
        collect(CASE WHEN t.category='ShipCity'
                     THEN t.value END) AS Cities,
        collect(CASE WHEN t.category='ShipCountry'
                     THEN t.value END) AS Countries,
        collect(CASE WHEN t.category='ShipRegion'
                     THEN t.value END) AS Regions
    """,
    "C": """
        MATCH (o:COrder)
        OPTIONAL MATCH (o)-[:SHIPS_TO]->(city:CCity)
            -[:IN_COUNTRY]->(country:CCountry)
            -[:IN_REGION]->(r:CRegion)
        RETURN o.OrderID AS OrderID,
            collect(city.name) AS Cities,
            collect(country.name) AS Countries,
            collect(r.name) AS Regions
    """
}

queries = {
    "A": """
        MATCH (o:AOrder)-[:HAS_LINE]->(l:AOrderLine)
        RETURN o.ShipRegion AS Region,
    """,
    "B": """
        MATCH (t:BMetadataValue {category:'ShipRegion'})
        <-[:HAS_TRAIT]-(o:BOrder)-[:HAS_LINE]->(l:BOrderLine)
        RETURN t.value AS Region,
    """,
    "C": """
        MATCH (r:CRegion)<-[:IN_REGION]-(:CCountry)
        <-[:IN_COUNTRY]-(:CCity)<-[:SHIPS_TO]-(o:COrder)
        -[:HAS_LINE]->(l:COrderLine)
        RETURN r.name AS Region,
    """
}

agg = """
    count(DISTINCT o) AS Orders,
    count(l) AS LineItems,
    sum(l.UnitPrice*l.Quantity*(1-l.Discount)) AS NetSales
"""


def validate(system, expected):

    with driver.session(database="neo4j") as session:

        with session.begin_transaction() as tx:

            rows = [
                r.data() for r in tx.run(metadata[system])
            ]

            kpi = pd.DataFrame([
                r.data()
                for r in tx.run(queries[system] + agg)
            ]).set_index("Region")

            tx.rollback()

    assert len(rows) == len(expected)

    reconstructed = []

    for row in rows:

        for key in ["Cities", "Countries", "Regions"]:
            assert len(row[key]) == 1
            assert row[key][0] is not None

        reconstructed.append({
            "OrderID": row["OrderID"],
            "City": row["Cities"][0],
            "Country": row["Countries"][0],
            "Region": row["Regions"][0]
        })

    actual = pd.DataFrame(
        reconstructed
    ).set_index("OrderID").sort_index()

    assert actual.index.is_unique
    assert actual.index.equals(expected.index)

    mismatches = int(
        (actual != expected[["City", "Country", "Region"]])
        .any(axis=1).sum()
    )

    fd_violations = sum(
        int(actual.groupby(a)[b].nunique().gt(1).sum())
        for a, b in [
            ("Country", "Region"),
            ("City", "Country"),
            ("City", "Region")
        ]
    )

    ref = expected.groupby("Region").agg(
        Orders=("Region", "size"),
        LineItems=("LineItems", "sum"),
        NetSales=("NetSales", "sum")
    )

    assert set(kpi.index) == set(ref.index)

    kpi = kpi.reindex(ref.index)

    max_error = float(
        (kpi.NetSales - ref.NetSales).abs().max()
    )

    assert mismatches == 0
    assert fd_violations == 0
    assert kpi.Orders.eq(ref.Orders).all()
    assert kpi.LineItems.eq(ref.LineItems).all()
    assert max_error <= 0.01

    return {
        "MetadataMismatches": mismatches,
        "FDViolations": fd_violations,
        "MaxKPIError": max_error,
        "Validation": True
    }


def execute(query, params, count, mode):

    with driver.session(database="neo4j") as session:

        t0 = time.perf_counter()

        with session.begin_transaction() as tx:

            t1 = time.perf_counter()

            result = tx.run(query, **params)
            changed = result.single(strict=True)["Changed"]
            counters = result.consume().counters

            assert changed == count

            t2 = time.perf_counter()

            if mode == "commit":
                tx.commit()
            else:
                try:
                    raise RuntimeError("Injected application failure")
                except RuntimeError:
                    tx.rollback()

            t3 = time.perf_counter()

    return {
        "ChangedElements": changed,
        "PropertiesSet": counters.properties_set,
        "RelationshipsCreated": counters.relationships_created,
        "RelationshipsDeleted": counters.relationships_deleted,
        "Begin_ms": (t1 - t0) * 1000,
        "Update_ms": (t2 - t1) * 1000,
        "Finalize_ms": (t3 - t2) * 1000,
        "Total_ms": (t3 - t0) * 1000
    }


# Comparable indexed lookup paths on the isolated clone.

with driver.session(database="neo4j") as s:

    for name, label, props in [
        ("dss_a_region", "AOrder", ["ShipRegion"]),
        ("dss_a_country", "AOrder", ["ShipCountry"]),
        ("dss_b_trait", "BMetadataValue", ["category", "value"]),
        ("dss_c_region", "CRegion", ["name"]),
        ("dss_c_country", "CCountry", ["name"])
    ]:

        indexes = [
            r.data() for r in s.run(
                "SHOW INDEXES YIELD labelsOrTypes, properties, type"
            )
        ]

        exists = any(
            x["labelsOrTypes"] == [label]
            and x["properties"] == props
            and x["type"] == "RANGE"
            for x in indexes
        )

        if not exists:

            fields = ", ".join("n." + p for p in props)

            s.run(
                f"CREATE INDEX {name} IF NOT EXISTS "
                f"FOR (n:{label}) ON ({fields})"
            ).consume()

    s.run("CALL db.awaitIndexes(300)").consume()


def experiment(system, operation, scenario, mode):

    expected = source.copy()

    if operation == "Rename":

        old = scenario
        new = old + " DSS Atomic"
        mask = source.Region == old

        query = rename[system]

        count = int(mask.sum()) if system == "A" else 1

    else:

        mask = source.Country == scenario
        old = source.loc[mask, "Region"].unique()

        assert len(old) == 1

        old = old[0]
        new = regions[(regions.index(old) + 1) % len(regions)]

        query = reclassify[system]

        count = int(mask.sum()) if system in ["A", "B"] else 1

    expected.loc[mask, "Region"] = new

    params = {
        "old": old,
        "new": new,
        "country": scenario
    }

    measurements = execute(query, params, count, mode)

    if mode == "commit":

        try:

            validation = validate(system, expected)

        finally:

            # Compensating transaction restores the clone.
            reverse = dict(params, old=new, new=old)
            execute(query, reverse, count, "commit")
            validate(system, source)

    else:

        # New session verifies that rollback preserved the baseline.
        validation = validate(system, source)

    return {
        "System": system,
        "Operation": operation,
        "Scenario": scenario,
        "Transaction": mode,
        "AffectedOrders": int(mask.sum()),
        **measurements,
        **validation
    }


for system in ["A", "B", "C"]:
    validate(system, source)

print("Initial baseline: PASSED")

# Unmeasured warm-up for each architecture and operation.

for system in ["A", "B", "C"]:
    experiment(system, "Rename", regions[0], MODE)
    experiment(system, "Reclassification", countries[0], MODE)

schedule = [
    (system, "Rename", region)
    for system in ["A", "B", "C"]
    for region in regions
] + [
    (system, "Reclassification", country)
    for system in ["A", "B", "C"]
    for country in countries
]

random.Random(2026).shuffle(schedule)

results = []

for system, operation, scenario in schedule:

    row = experiment(system, operation, scenario, MODE)
    results.append(row)

    print(
        "Completed:",
        len(results),
        system,
        operation,
        scenario,
        flush=True
    )

for system in ["A", "B", "C"]:
    validate(system, source)

driver.close()

df = pd.DataFrame(results)

assert len(df) == 90
assert df.Validation.all()

summary = df.groupby(["Operation", "System"]).agg(
    Runs=("Scenario", "count"),
    CorrectTransactions=("Validation", "sum"),
    MedianTime_ms=("Total_ms", "median"),
    MedianFinalize_ms=("Finalize_ms", "median"),
    MeanProperties=("PropertiesSet", "mean"),
    MeanEdgesCreated=("RelationshipsCreated", "mean"),
    MeanEdgesDeleted=("RelationshipsDeleted", "mean"),
    FDViolations=("FDViolations", "sum"),
    MetadataMismatches=("MetadataMismatches", "sum"),
    MaxKPIError=("MaxKPIError", "max")
)

df.to_csv(RAW, index=False, mode="x")
summary.to_csv(SUMMARY, mode="x")

print("\nATOMIC TRANSACTION RESULTS")
print(summary.round(4).to_string())

print("\nFinal baseline: PASSED")
print("Validation: PASSED")