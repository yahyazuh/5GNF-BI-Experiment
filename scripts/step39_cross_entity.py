import os
import sqlite3
from neo4j import GraphDatabase

c = sqlite3.connect("file:data/northwind.db?mode=ro", uri=True)
c.row_factory = sqlite3.Row

suppliers = [dict(r) for r in c.execute(
    "SELECT SupplierID, TRIM(Country) AS Country FROM Suppliers"
)]

products = [dict(r) for r in c.execute(
    "SELECT ProductID, SupplierID FROM Products"
)]

c.close()

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

supplier_queries = {
    "A": """
        UNWIND $rows AS row
        MERGE (s:ASupplier {SupplierID:row.SupplierID})
        SET s.Country=row.Country
    """,
    "B": """
        UNWIND $rows AS row
        MERGE (s:BSupplier {SupplierID:row.SupplierID})
        MERGE (t:BMetadataValue
        {category:'ShipCountry',value:row.Country})
        MERGE (s)-[:HAS_TRAIT]->(t)
    """,
    "C": """
        UNWIND $rows AS row
        MERGE (s:CSupplier {SupplierID:row.SupplierID})
        MERGE (t:CCountry {name:row.Country})
        MERGE (s)-[:IN_SUPPLIER_COUNTRY]->(t)
    """
}

for system in ["A", "B", "C"]:

    for entity in ["Supplier", "Product"]:
        driver.execute_query(
            f"CREATE CONSTRAINT IF NOT EXISTS "
            f"FOR (n:{system}{entity}) "
            f"REQUIRE n.{entity}ID IS UNIQUE"
        )

    driver.execute_query(
        supplier_queries[system], rows=suppliers
    )

    driver.execute_query(
        f"""
        UNWIND $rows AS row
        MERGE (p:{system}Product {{ProductID:row.ProductID}})
        WITH p,row
        MATCH (s:{system}Supplier {{SupplierID:row.SupplierID}})
        MERGE (p)-[:SUPPLIED_BY]->(s)
        """,
        rows=products
    )

    print("System:", system)

    for entity in ["Supplier", "Product"]:
        print(entity, driver.execute_query(
            f"MATCH (n:{system}{entity}) RETURN count(n) AS n"
        ).records[0]["n"])

    print("Supplier links:", driver.execute_query(
        f"MATCH (:{system}Product)-[r:SUPPLIED_BY]->"
        f"(:{system}Supplier) RETURN count(r) AS n"
    ).records[0]["n"])

driver.close()