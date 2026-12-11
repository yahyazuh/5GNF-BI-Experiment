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

driver.execute_query("""
    CREATE CONSTRAINT a_customer_id IF NOT EXISTS
    FOR (n:ACustomer) REQUIRE n.CustomerID IS UNIQUE
""")

driver.execute_query("""
    CREATE CONSTRAINT a_order_id IF NOT EXISTS
    FOR (n:AOrder) REQUIRE n.OrderID IS UNIQUE
""")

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
    MERGE (c:ACustomer {CustomerID:row.CustomerID})
    SET c.MarketSegment=row.MarketSegment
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
    MATCH (c:ACustomer {CustomerID:row.CustomerID})
    MERGE (o:AOrder {OrderID:row.OrderID})
    SET o.OrderPriority=row.OrderPriority
    MERGE (o)-[:PLACED_BY]->(c)
    RETURN count(*) AS n
    """
)

print("Imported customers:", customers)
print("Imported orders:", orders)

print(driver.execute_query("""
    MATCH (o:AOrder)
    OPTIONAL MATCH (o)-[r:PLACED_BY]->(:ACustomer)
    WITH o, count(r) AS links
    RETURN count(o) AS Orders,
           sum(links) AS CustomerLinks,
           sum(CASE WHEN links<>1 THEN 1 ELSE 0 END)
               AS InvalidLinks
""").records)

driver.close()
c.close()