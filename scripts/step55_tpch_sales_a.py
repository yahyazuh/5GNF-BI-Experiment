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
    CREATE CONSTRAINT a_line_key IF NOT EXISTS
    FOR (l:AOrderLine)
    REQUIRE (l.OrderID,l.LineNumber) IS UNIQUE
""")

cursor = c.execute("""
    SELECT l_orderkey AS OrderID,
           l_linenumber AS LineNumber,
           CAST(l_extendedprice AS DOUBLE) AS ExtendedPrice,
           CAST(l_discount AS DOUBLE) AS Discount,
           l_shipmode AS ShipMode,
           l_shipinstruct AS ShipInstruction
    FROM lineitem
""")

columns = [x[0] for x in cursor.description]
total = 0

while batch := cursor.fetchmany(2000):

    rows = [dict(zip(columns, r)) for r in batch]

    result = driver.execute_query("""
        UNWIND $rows AS row
        MATCH (o:AOrder {OrderID:row.OrderID})
        MERGE (l:AOrderLine {
            OrderID:row.OrderID,
            LineNumber:row.LineNumber
        })
        SET l.ExtendedPrice=row.ExtendedPrice,
            l.Discount=row.Discount,
            l.ShipMode=row.ShipMode,
            l.ShipInstruction=row.ShipInstruction
        MERGE (o)-[:HAS_LINE]->(l)
        RETURN count(*) AS n
    """, rows=rows)

    total += result.records[0]["n"]

print("Imported sales records:", total)

print(driver.execute_query("""
    MATCH (l:AOrderLine)
    OPTIONAL MATCH (o:AOrder)-[r:HAS_LINE]->(l)
    WITH l, count(r) AS links,
         count(CASE WHEN o.OrderID=l.OrderID
                    THEN 1 END) AS valid
    RETURN count(l) AS Lines,
           sum(links) AS Relationships,
           sum(CASE WHEN links=1 AND valid=1
                    THEN 0 ELSE 1 END) AS InvalidLinks
""").records)

driver.close()
c.close()