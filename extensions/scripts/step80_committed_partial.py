import json
import random
import sqlite3
import subprocess
from pathlib import Path

import pandas as pd
from neo4j import GraphDatabase

from step77_northwind_decision_inputs import (
    RENAME, RECLASSIFY, query
)

OUT = Path("extensions/results")
RAW = OUT / "northwind_committed_partial_raw.csv"
SUMMARY = OUT / "northwind_committed_partial_summary.csv"

assert not RAW.exists()
assert not SUMMARY.exists()

BUDGET = 100

info = json.loads(subprocess.check_output([
    "docker", "inspect", "dss-neo4j-northwind"
]))[0]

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
    SELECT OrderID,
           ShipCity AS City,
           ShipCountry AS Country,
           ShipRegion AS Region
    FROM Orders
""", conn).set_index("OrderID").sort_index()

conn.close()

reference = pd.read_csv(
    "results/kpi_reference_regional_sales.csv"
).set_index("Region")

historical = pd.read_csv(
    OUT / "northwind_decision_inputs.csv"
)

historical = historical[
    historical.Budget == BUDGET
]

metadata_queries = {
    "A": """
        MATCH (o:AOrder)
        RETURN o.OrderID AS OrderID,
               o.ShipCity AS City,
               o.ShipCountry AS Country,
               o.ShipRegion AS Region
    """,
    "B": """
        MATCH (o:BOrder)-[:HAS_TRAIT]->
            (c:BMetadataValue {category:'ShipCity'})
        MATCH (o)-[:HAS_TRAIT]->
            (n:BMetadataValue {category:'ShipCountry'})
        MATCH (o)-[:HAS_TRAIT]->
            (r:BMetadataValue {category:'ShipRegion'})
        RETURN o.OrderID AS OrderID,
               c.value AS City,
               n.value AS Country,
               r.value AS Region
    """,
    "C": """
        MATCH (o:COrder)-[:SHIPS_TO]->(c:CCity)
            -[:IN_COUNTRY]->(n:CCountry)
            -[:IN_REGION]->(r:CRegion)
        RETURN o.OrderID AS OrderID,
               c.name AS City,
               n.name AS Country,
               r.name AS Region
    """
}


def read_state(system):

    with driver.session(database="neo4j") as session:

        with session.begin_transaction() as tx:

            metadata = pd.DataFrame([
                r.data()
                for r in tx.run(metadata_queries[system])
            ]).set_index("OrderID").sort_index()

            kpi = query(tx, system)

            tx.rollback()

    assert metadata.index.is_unique
    assert metadata.index.equals(source.index)

    assert kpi.LineItems.sum() == 609283

    return metadata, kpi


def check_baseline(system):

    metadata, kpi = read_state(system)

    assert metadata.equals(source)
    assert set(kpi.index) == set(reference.index)

    kpi = kpi.reindex(reference.index)

    assert kpi.LineItems.eq(reference.LineItems).all()

    assert (
        kpi.NetSales - reference.NetSales
    ).abs().le(0.01).all()


def commit_batch(cypher, params):

    with driver.session(database="neo4j") as session:

        with session.begin_transaction() as tx:

            counters = tx.run(
                cypher, **params
            ).consume().counters

            tx.commit()

    return counters


for system in ["A", "B", "C"]:
    check_baseline(system)

print("Initial baseline: PASSED")

schedule = list(
    historical.groupby(
        ["System", "Operation", "Scenario"]
    )
)

assert len(schedule) == 90

random.Random(2026).shuffle(schedule)

results = []

for (system, operation, scenario), g in schedule:

    old = g.OldRegion.iloc[0]
    new = g.NewRegion.iloc[0]

    if operation == "Rename":

        mask = source.Region == old
        cypher = RENAME[system]

        shared = system in ["B", "C"]

    else:

        mask = source.Country == scenario
        cypher = RECLASSIFY[system]

        shared = system == "C"

    full_expected = source.copy()
    full_expected.loc[mask, "Region"] = new

    partial_expected = source.copy()

    affected = source.index[mask]

    selected = affected if shared else affected[:BUDGET]

    partial_expected.loc[selected, "Region"] = new

    params = {
        "old": old,
        "new": new,
        "country": scenario,
        "budget": BUDGET
    }

    counters = commit_batch(cypher, params)

    try:

        actual, kpi = read_state(system)

        assert actual.equals(partial_expected)

        mismatches = int(
            (actual != full_expected).any(axis=1).sum()
        )

        fd = {
            f"{a}_to_{b}": int(
                actual.groupby(a)[b]
                .nunique().gt(1).sum()
            )
            for a, b in [
                ("Country", "Region"),
                ("City", "Country"),
                ("City", "Region")
            ]
        }

        expected = g.set_index("Group")

        groups = expected.index.union(kpi.index)

        e = expected.ReferenceSales.reindex(
            groups, fill_value=0
        )

        a = kpi.NetSales.reindex(
            groups, fill_value=0
        )

        previous = expected.ActualSales.reindex(
            groups, fill_value=0
        )

        assert (a - previous).abs().le(0.01).all()

        previous_lines = expected.ActualLineItems.reindex(
            groups, fill_value=0
        )

        assert kpi.LineItems.reindex(
            groups, fill_value=0
        ).eq(previous_lines).all()

        wape = 100 * (e - a).abs().sum() / e.sum()

        results.append({
            "System": system,
            "Operation": operation,
            "Scenario": scenario,
            "Budget": BUDGET,
            "BatchCommitted": True,
            "BusinessUpdateComplete": mismatches == 0,
            "StaleOrders": mismatches,
            "FDViolations": sum(fd.values()),
            "WAPE_Percent": wape,
            "PropertiesSet": counters.properties_set,
            "RelationshipsCreated": counters.relationships_created,
            "RelationshipsDeleted": counters.relationships_deleted
        })

    finally:

        reverse = dict(params, old=new, new=old)

        commit_batch(cypher, reverse)

        check_baseline(system)

    print(
        "Completed:", len(results),
        system, operation, scenario,
        flush=True
    )

driver.close()

df = pd.DataFrame(results)

assert len(df) == 90

summary = df.groupby(["Operation", "System"]).agg(
    Scenarios=("Scenario", "count"),
    SuccessfulCommits=("BatchCommitted", "sum"),
    CompleteBusinessUpdates=("BusinessUpdateComplete", "sum"),
    MeanStaleOrders=("StaleOrders", "mean"),
    MeanFDViolations=("FDViolations", "mean"),
    MeanWAPE=("WAPE_Percent", "mean"),
    MaxWAPE=("WAPE_Percent", "max")
)

df.to_csv(RAW, index=False, mode="x")
summary.to_csv(SUMMARY, mode="x")

print("\nCOMMITTED PARTIAL UPDATE RESULTS")
print(summary.round(4).to_string())
print("\nBaseline restored: PASSED")
print("Historical comparison: PASSED")