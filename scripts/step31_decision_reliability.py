import os
import pandas as pd
from neo4j import GraphDatabase

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

reference = pd.read_csv(
    "results/kpi_reference_regional_sales.csv"
)

updates = {
    "A": """
        MATCH (o:AOrder {ShipRegion:$old})
        WITH o ORDER BY o.OrderID LIMIT $budget
        SET o.ShipRegion=$new
    """,
    "B": """
        MATCH (t:BMetadataValue
        {category:'ShipRegion',value:$old})
        WITH t LIMIT $budget SET t.value=$new
    """,
    "C": """
        MATCH (r:CRegion {name:$old})
        WITH r LIMIT $budget SET r.name=$new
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

aggregation = """
    sum(l.UnitPrice*l.Quantity*(1.0-l.Discount)) AS NetSales
"""

def ranking(data):
    return data.sort_values(
        ["NetSales", "Region"],
        ascending=[False, True]
    )["Region"].tolist()

results = []

for old in sorted(reference.Region):
    new = old + " Updated"

    ref = reference.copy()
    ref["Region"] = ref["Region"].replace(old, new)

    expected = ranking(ref)
    target = ref.loc[ref.Region == new, "NetSales"].iloc[0]

    for budget in [1, 100, 1000]:
        for system in updates:
            with driver.session(database="neo4j") as session:
                with session.begin_transaction() as tx:

                    tx.run(
                        updates[system],
                        old=old, new=new, budget=budget
                    ).consume()

                    actual = pd.DataFrame([
                        r.data() for r in
                        tx.run(queries[system] + aggregation)
                    ])

                    # Reports use the current official region labels.
                    current = actual[
                        actual.Region.isin(ref.Region)
                    ]

                    observed = ranking(current)

                    revenue = current.loc[
                        current.Region == new, "NetSales"
                    ].sum()

                    results.append({
                        "System": system,
                        "Region": old,
                        "Budget": budget,
                        "Top1Correct": int(
                            observed[0] == expected[0]
                        ),
                        "Top3Correct": int(
                            set(observed[:3]) == set(expected[:3])
                        ),
                        "KPIErrorPercent":
                            100 * abs(target-revenue)/target
                    })

                    tx.rollback()

    print("Completed:", old)

driver.close()

df = pd.DataFrame(results)
df.to_csv(
    "results/decision_reliability_raw.csv",
    index=False
)

summary = df.groupby("System").agg(
    Scenarios=("Region", "count"),
    Top1Accuracy=("Top1Correct", "mean"),
    Top3Accuracy=("Top3Correct", "mean"),
    MeanKPIError=("KPIErrorPercent", "mean"),
    MaxKPIError=("KPIErrorPercent", "max")
)

summary["Top1Accuracy"] *= 100
summary["Top3Accuracy"] *= 100

summary.to_csv(
    "results/decision_reliability_summary.csv"
)

print(summary.round(4).to_string())