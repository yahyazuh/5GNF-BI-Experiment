import os
import sqlite3
import pandas as pd
from neo4j import GraphDatabase

COUNTRY = "Germany"
NEW = "Northern Europe"

c = sqlite3.connect("file:data/northwind.db?mode=ro", uri=True)

reference = pd.read_sql_query("""
    SELECT CASE WHEN o.ShipCountry = ?
                THEN ? ELSE o.ShipRegion END AS Region,
           COUNT(DISTINCT o.OrderID) AS Orders,
           COUNT(*) AS LineItems,
           SUM(d.UnitPrice*d.Quantity*(1.0-d.Discount))
               AS NetSales
    FROM Orders o
    JOIN [Order Details] d ON o.OrderID=d.OrderID
    GROUP BY 1
""", c, params=(COUNTRY, NEW))

c.close()

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

updates = {
    "A": """
        MATCH (o:AOrder {ShipCountry:$country})
        SET o.ShipRegion=$new
    """,
    "B": """
        MATCH (o:BOrder)-[:HAS_TRAIT]->
              (:BMetadataValue {category:'ShipCountry',
                                value:$country})
        MATCH (o)-[r:HAS_TRAIT]->
              (:BMetadataValue {category:'ShipRegion'})
        MATCH (t:BMetadataValue {category:'ShipRegion',
                                value:$new})
        DELETE r
        MERGE (o)-[:HAS_TRAIT]->(t)
    """,
    "C": """
        MATCH (c:CCountry {name:$country})
              -[r:IN_REGION]->(:CRegion)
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
              <-[:HAS_TRAIT]-(o:BOrder)
              -[:HAS_LINE]->(l:BOrderLine)
        RETURN t.value AS Region,
    """,
    "C": """
        MATCH (r:CRegion)<-[:IN_REGION]-(:CCountry)
              <-[:IN_COUNTRY]-(:CCity)
              <-[:SHIPS_TO]-(o:COrder)
              -[:HAS_LINE]->(l:COrderLine)
        RETURN r.name AS Region,
    """
}

aggregation = """
    count(DISTINCT o) AS Orders,
    count(l) AS LineItems,
    sum(l.UnitPrice*l.Quantity*(1.0-l.Discount))
        AS NetSales
"""

results = []

for system in updates:
    with driver.session(database="neo4j") as session:
        with session.begin_transaction() as tx:

            counters = tx.run(
                updates[system],
                country=COUNTRY,
                new=NEW
            ).consume().counters

            actual = pd.DataFrame([
                r.data() for r in
                tx.run(queries[system] + aggregation)
            ])

            m = reference.merge(
                actual, on="Region", how="outer",
                suffixes=("_Ref", "_Actual"),
                validate="one_to_one"
            )

            passed = (
                ((m.NetSales_Ref-m.NetSales_Actual).abs() <= 0.01)
                & (m.Orders_Ref == m.Orders_Actual)
                & (m.LineItems_Ref == m.LineItems_Actual)
            )

            results.append({
                "System": system,
                "PropertiesUpdated": counters.properties_set,
                "RelationshipsCreated": counters.relationships_created,
                "RelationshipsDeleted": counters.relationships_deleted,
                "CorrectKPIs": int(passed.sum()),
                "TotalKPIs": len(m)
            })

            tx.rollback()

driver.close()

df = pd.DataFrame(results)
df.to_csv("results/reclassification_experiment.csv", index=False)
print(df.to_string(index=False))