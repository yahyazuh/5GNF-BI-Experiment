import os
import sqlite3
import pandas as pd
from neo4j import GraphDatabase

c = sqlite3.connect("file:data/northwind.db?mode=ro", uri=True)

source = pd.read_sql_query("""
    SELECT o.ShipCountry AS Country,
           o.ShipRegion AS Region,
           SUM(d.UnitPrice*d.Quantity*(1.0-d.Discount))
               AS NetSales
    FROM Orders o
    JOIN [Order Details] d ON o.OrderID=d.OrderID
    GROUP BY 1,2
""", c)

c.close()

regions = sorted(source.Region.unique())

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

updates = {
    "A": """
        MATCH (o:AOrder {ShipCountry:$country})
        WITH o ORDER BY o.OrderID LIMIT $budget
        SET o.ShipRegion=$new
    """,
    "B": """
        MATCH (o:BOrder)-[:HAS_TRAIT]->
        (:BMetadataValue {category:'ShipCountry',value:$country})
        WITH o ORDER BY o.OrderID LIMIT $budget
        MATCH (o)-[r:HAS_TRAIT]->
        (:BMetadataValue {category:'ShipRegion'})
        MATCH (t:BMetadataValue {category:'ShipRegion',value:$new})
        DELETE r
        MERGE (o)-[:HAS_TRAIT]->(t)
    """,
    "C": """
        MATCH (c:CCountry {name:$country})
        -[r:IN_REGION]->(:CRegion)
        WITH c,r LIMIT $budget
        MATCH (t:CRegion {name:$new})
        DELETE r
        MERGE (c)-[:IN_REGION]->(t)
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
    sum(l.UnitPrice*l.Quantity*(1.0-l.Discount)) AS NetSales
"""

def top3(s):
    return set(
        s.sort_index()
         .sort_values(ascending=False, kind="stable")
         .head(3).index
    )

results = []

for country in sorted(source.Country.unique()):
    old = source.loc[source.Country == country, "Region"].unique()
    assert len(old) == 1

    new = regions[(regions.index(old[0]) + 1) % len(regions)]

    ref = source.copy()
    ref.loc[ref.Country == country, "Region"] = new
    expected = ref.groupby("Region").NetSales.sum()

    for budget in [1, 100, 1000]:
        for system in updates:
            with driver.session(database="neo4j") as session:
                with session.begin_transaction() as tx:

                    tx.run(
                        updates[system],
                        country=country,
                        new=new,
                        budget=budget
                    ).consume()

                    actual = pd.DataFrame([
                        r.data() for r in
                        tx.run(queries[system] + agg)
                    ]).set_index("Region").NetSales

                    e, a = expected.align(actual, fill_value=0)
                    error = (e-a).abs()

                    results.append({
                        "System": system,
                        "Country": country,
                        "TargetRegion": new,
                        "Budget": budget,
                        "WAPE": 100*error.sum()/e.sum(),
                        "Top3Correct": int(top3(actual)==top3(expected))
                    })

                    tx.rollback()

    print("Completed:", country)

driver.close()

df = pd.DataFrame(results)
assert len(df) == 189

df.to_csv(
    "results/reclassification_generalization_raw.csv",
    index=False
)

summary = df.groupby("System").agg(
    Scenarios=("Country", "count"),
    MeanWAPE=("WAPE", "mean"),
    MaxWAPE=("WAPE", "max"),
    Top3Accuracy=("Top3Correct", "mean")
)

summary["Top3Accuracy"] *= 100

summary.to_csv(
    "results/reclassification_generalization_summary.csv"
)

print(summary.round(4).to_string())
