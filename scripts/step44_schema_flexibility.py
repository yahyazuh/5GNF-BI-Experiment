import os
import sqlite3
import pandas as pd
from neo4j import GraphDatabase

c = sqlite3.connect("file:data/northwind.db?mode=ro", uri=True)
c.row_factory = sqlite3.Row

rows = [dict(r) for r in c.execute("""
    SELECT SupplierID, ContactTitle FROM Suppliers
""")]

c.close()

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

driver.execute_query("""
    CREATE CONSTRAINT c_contact_title IF NOT EXISTS
    FOR (t:CContactTitle) REQUIRE t.name IS UNIQUE
""")

queries = {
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

results = []

for system, query in queries.items():
    with driver.session(database="neo4j") as session:
        with session.begin_transaction() as tx:

            counters = tx.run(
                query, rows=rows
            ).consume().counters

            results.append({
                "System": system,
                "NodesCreated": counters.nodes_created,
                "RelationshipsCreated": counters.relationships_created,
                "PropertiesSet": counters.properties_set,
                "NewLabelsRequired": int(system == "C"),
                "NewConstraintsRequired": int(system == "C")
            })

            tx.rollback()

driver.close()

df = pd.DataFrame(results)
df.to_csv("results/schema_flexibility.csv", index=False)
print(df.to_string(index=False))