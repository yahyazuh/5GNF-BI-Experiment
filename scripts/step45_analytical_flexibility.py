import os
import sqlite3
import pandas as pd
from neo4j import GraphDatabase

c = sqlite3.connect("file:data/northwind.db?mode=ro", uri=True)
c.row_factory = sqlite3.Row

rows = [dict(r) for r in c.execute(
    "SELECT SupplierID, ContactTitle FROM Suppliers"
)]

ref = pd.read_sql_query("""
    SELECT s.ContactTitle AS Title,
           COUNT(*) AS LineItems,
           SUM(d.UnitPrice*d.Quantity*(1.0-d.Discount))
               AS NetSales
    FROM [Order Details] d
    JOIN Products p ON d.ProductID=p.ProductID
    JOIN Suppliers s ON p.SupplierID=s.SupplierID
    GROUP BY s.ContactTitle
""", c)

c.close()

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

updates = {
    "A": """
        UNWIND $rows AS row
        MATCH (s:ASupplier {SupplierID:row.SupplierID})
        SET s.ContactTitle=row.ContactTitle
    """,
    "B": """
        UNWIND $rows AS row
        MATCH (s:BSupplier {SupplierID:row.SupplierID})
        MERGE (t:BMetadataValue {
            category:'SupplierContactTitle',
            value:row.ContactTitle
        })
        MERGE (s)-[:HAS_TRAIT]->(t)
    """,
    "C": """
        UNWIND $rows AS row
        MATCH (s:CSupplier {SupplierID:row.SupplierID})
        MERGE (t:CContactTitle {name:row.ContactTitle})
        MERGE (s)-[:HAS_CONTACT_TITLE]->(t)
    """
}

extensions = {
    "A": "RETURN s.ContactTitle AS Title, ",
    "B": """
        MATCH (s)-[:HAS_TRAIT]->
        (t:BMetadataValue {category:'SupplierContactTitle'})
        RETURN t.value AS Title,
    """,
    "C": """
        MATCH (s)-[:HAS_CONTACT_TITLE]->(t:CContactTitle)
        RETURN t.name AS Title,
    """
}

results = []

for system in updates:
    with driver.session(database="neo4j") as session:
        with session.begin_transaction() as tx:

            tx.run(updates[system], rows=rows).consume()

            query = (
                f"MATCH (l:{system}OrderLine)"
                f"-[:FOR_PRODUCT]->(:{system}Product)"
                f"-[:SUPPLIED_BY]->(s:{system}Supplier) "
                + extensions[system] +
                "count(l) AS LineItems, "
                "sum(l.UnitPrice*l.Quantity*"
                "(1.0-l.Discount)) AS NetSales"
            )

            actual = pd.DataFrame([
                r.data() for r in tx.run(query)
            ])

            m = ref.merge(
                actual, on="Title", how="outer",
                suffixes=("_Ref", "_Actual"),
                validate="one_to_one",
                indicator=True
            )

            passed = (
                m["_merge"].eq("both")
                & ((m.NetSales_Ref -
                    m.NetSales_Actual).abs() <= 0.01)
                & (m.LineItems_Ref == m.LineItems_Actual)
            )

            results.append({
                "System": system,
                "CorrectKPIs": int(passed.sum()),
                "TotalKPIs": len(m),
                "Accuracy": 100 * passed.mean()
            })

            tx.rollback()

driver.close()

df = pd.DataFrame(results)
df.to_csv(
    "results/analytical_flexibility.csv",
    index=False
)

print(df.to_string(index=False))