import os
import duckdb
from neo4j import GraphDatabase

c = duckdb.connect(
    "data/tpch_sf01.duckdb", read_only=True
)

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

constraints = [
    "FOR (n:BCustomer) REQUIRE n.CustomerID IS UNIQUE",
    "FOR (n:BOrder) REQUIRE n.OrderID IS UNIQUE",
    "FOR (t:BMetadataValue) REQUIRE (t.category,t.value) IS UNIQUE"
]

for constraint in constraints:
    driver.execute_query(
        "CREATE CONSTRAINT IF NOT EXISTS " + constraint
    )

def import_batches(sql, cypher):
    cursor = c.execute(sql)
    columns = [x[0] for x in cursor.description]
    total = 0

    while batch := cursor.fetchmany(2000):
        rows = [dict(zip(columns, r)) for r in batch]
        result = driver.execute_query(cypher, rows=rows)
        total += result.records[0]["n"]

    return total

customers = import_batches(
    """
    SELECT c_custkey AS CustomerID,
           c_mktsegment AS MarketSegment
    FROM customer
    """,
    """
    UNWIND $rows AS row
    MERGE (c:BCustomer {CustomerID:row.CustomerID})
    MERGE (t:BMetadataValue {
        category:'MarketSegment',
        value:row.MarketSegment
    })
    MERGE (c)-[:HAS_TRAIT]->(t)
    RETURN count(*) AS n
    """
)

orders = import_batches(
    """
    SELECT o_orderkey AS OrderID,
           o_custkey AS CustomerID,
           o_orderpriority AS OrderPriority
    FROM orders
    """,
    """
    UNWIND $rows AS row
    MATCH (c:BCustomer {CustomerID:row.CustomerID})
    MERGE (o:BOrder {OrderID:row.OrderID})
    MERGE (o)-[:PLACED_BY]->(c)
    MERGE (t:BMetadataValue {
        category:'OrderPriority',
        value:row.OrderPriority
    })
    MERGE (o)-[:HAS_TRAIT]->(t)
    RETURN count(*) AS n
    """
)

print("Imported customers:", customers)
print("Imported orders:", orders)

print(driver.execute_query("""
    MATCH (n)-[r:HAS_TRAIT]->(t:BMetadataValue)
    RETURN t.category AS Category,
           count(DISTINCT t) AS Traits,
           count(r) AS Assignments
    ORDER BY Category
""").records)

print(driver.execute_query("""
    MATCH (o:BOrder)
    OPTIONAL MATCH (o)-[r:PLACED_BY]->(:BCustomer)
    WITH o, count(r) AS links
    RETURN count(o) AS Orders,
           sum(links) AS CustomerLinks,
           sum(CASE WHEN links<>1 THEN 1 ELSE 0 END)
               AS InvalidLinks
""").records)

driver.close()
c.close()