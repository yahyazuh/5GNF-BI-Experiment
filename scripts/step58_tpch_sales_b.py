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
    CREATE CONSTRAINT b_line_key IF NOT EXISTS
    FOR (l:BOrderLine)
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
        MATCH (o:BOrder {OrderID:row.OrderID})

        MERGE (l:BOrderLine {
            OrderID:row.OrderID,
            LineNumber:row.LineNumber
        })

        SET l.ExtendedPrice=row.ExtendedPrice,
            l.Discount=row.Discount

        MERGE (o)-[:HAS_LINE]->(l)

        MERGE (m:BMetadataValue {
            category:'ShipMode',
            value:row.ShipMode
        })

        MERGE (i:BMetadataValue {
            category:'ShipInstruction',
            value:row.ShipInstruction
        })

        MERGE (l)-[:HAS_TRAIT]->(m)
        MERGE (l)-[:HAS_TRAIT]->(i)

        RETURN count(*) AS n
    """, rows=rows)

    total += result.records[0]["n"]

print("Imported sales records:", total)

print(driver.execute_query("""
    MATCH (l:BOrderLine)
    OPTIONAL MATCH (o:BOrder)-[r:HAS_LINE]->(l)
    WITH l, count(r) AS links,
         count(CASE WHEN o.OrderID=l.OrderID
                    THEN 1 END) AS valid
    RETURN count(l) AS Lines,
           sum(links) AS Relationships,
           sum(CASE WHEN links=1 AND valid=1
                    THEN 0 ELSE 1 END) AS InvalidLinks
""").records)

print(driver.execute_query("""
    MATCH (n)-[r:HAS_TRAIT]->(t:BMetadataValue)
    RETURN t.category AS Category,
           count(DISTINCT t) AS Traits,
           count(r) AS Assignments
    ORDER BY Category
""").records)

driver.close()
c.close()