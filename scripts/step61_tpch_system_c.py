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
    "FOR (n:CCustomer) REQUIRE n.CustomerID IS UNIQUE",
    "FOR (n:COrder) REQUIRE n.OrderID IS UNIQUE",
    "FOR (n:CMarketSegment) REQUIRE n.name IS UNIQUE",
    "FOR (n:COrderPriority) REQUIRE n.name IS UNIQUE"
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
        total += driver.execute_query(
            cypher, rows=rows
        ).records[0]["n"]

    return total

customers = import_batches(
    """
    SELECT c_custkey AS CustomerID,
           c_mktsegment AS MarketSegment
    FROM customer
    """,
    """
    UNWIND $rows AS row
    MERGE (c:CCustomer {CustomerID:row.CustomerID})
    MERGE (s:CMarketSegment {name:row.MarketSegment})
    MERGE (c)-[:IN_SEGMENT]->(s)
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
    MATCH (c:CCustomer {CustomerID:row.CustomerID})
    MERGE (o:COrder {OrderID:row.OrderID})
    MERGE (o)-[:PLACED_BY]->(c)
    MERGE (p:COrderPriority {name:row.OrderPriority})
    MERGE (o)-[:HAS_PRIORITY]->(p)
    RETURN count(*) AS n
    """
)

print("Imported customers:", customers)
print("Imported orders:", orders)

for label in ["CCustomer", "COrder",
              "CMarketSegment", "COrderPriority"]:
    print(label, driver.execute_query(
        f"MATCH (n:{label}) RETURN count(n) AS n"
    ).records[0]["n"])

print(driver.execute_query("""
    MATCH (o:COrder)
    OPTIONAL MATCH (o)-[r:PLACED_BY]->(:CCustomer)
    WITH o, count(r) AS links
    RETURN count(o) AS Orders,
           sum(links) AS CustomerLinks,
           sum(CASE WHEN links<>1 THEN 1 ELSE 0 END)
               AS InvalidLinks
""").records)

driver.close()
c.close()