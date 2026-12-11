import os
import pandas as pd
from neo4j import GraphDatabase

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

reference = pd.read_csv("results/tpch_kpi_reference.csv")
reference = reference.groupby("ShipMode").NetSales.sum()

updates = {
    "A": """
        MATCH (l:AOrderLine {ShipMode:$old})
        WITH l ORDER BY l.OrderID,l.LineNumber
        LIMIT $budget
        SET l.ShipMode=$new
    """,
    "B": """
        MATCH (t:BMetadataValue
        {category:'ShipMode',value:$old})
        WITH t LIMIT $budget
        SET t.value=$new
    """,
    "C": """
        MATCH (t:CShipMode {name:$old})
        WITH t LIMIT $budget
        SET t.name=$new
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

results = []
details = []

for old in sorted(reference.index):

    new = old + " Updated"
    expected = reference.rename(index={old: new})

    for budget in [1, 1000, 10000]:
        for system in updates:

            with driver.session(database="neo4j") as session:
                with session.begin_transaction() as tx:

                    counters = tx.run(
                        updates[system],
                        old=old,
                        new=new,
                        budget=budget
                    ).consume().counters

                    actual = pd.DataFrame([
                        r.data() for r in
                        tx.run(queries[system] + agg)
                    ]).set_index("Mode")

                    assert actual.LineItems.sum() == 600572

                    e, a = expected.align(
                        actual.NetSales, fill_value=0
                    )

                    target_error = (
                        100 * abs(expected[new] -
                        actual.NetSales.get(new, 0))
                        / expected[new]
                    )

                    results.append({
                        "System": system,
                        "ShipMode": old,
                        "Budget": budget,
                        "PropertiesUpdated":
                            counters.properties_set,
                        "KPIErrorPercent": target_error,
                        "WAPE":
                            100 * (e-a).abs().sum()/e.sum()
                    })

                    for mode in e.index:
                        details.append({
                            "System": system,
                            "Scenario": old,
                            "Budget": budget,
                            "Mode": mode,
                            "ReferenceSales": e[mode],
                            "ActualSales": a[mode],
                            "OfficialMode":
                                mode in expected.index
                        })

                    tx.rollback()

    print("Completed:", old)

driver.close()

df = pd.DataFrame(results)
assert len(df) == 63

df.to_csv(
    "results/tpch_reliability_raw.csv", index=False
)

pd.DataFrame(details).to_csv(
    "results/tpch_reliability_details.csv", index=False
)

summary = df.groupby("System").agg(
    Scenarios=("ShipMode", "count"),
    MeanKPIError=("KPIErrorPercent", "mean"),
    MaxKPIError=("KPIErrorPercent", "max"),
    MeanWAPE=("WAPE", "mean")
)

summary.to_csv("results/tpch_reliability_summary.csv")
print(summary.round(6).to_string())