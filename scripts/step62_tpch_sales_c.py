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
    "FOR (l:COrderLine) REQUIRE (l.OrderID,l.LineNumber) IS UNIQUE",
    "FOR (m:CShipMode) REQUIRE m.name IS UNIQUE",
    "FOR (i:CShipInstruction) REQUIRE i.name IS UNIQUE"
]

for constraint in constraints:
    driver.execute_query(
        "CREATE CONSTRAINT IF NOT EXISTS " + constraint
    )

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
        MATCH (o:COrder {OrderID:row.OrderID})

        MERGE (l:COrderLine {
            OrderID:row.OrderID,
            LineNumber:row.LineNumber
        })

        SET l.ExtendedPrice=row.ExtendedPrice,
            l.Discount=row.Discount

        MERGE (o)-[:HAS_LINE]->(l)

        MERGE (m:CShipMode {name:row.ShipMode})
        MERGE (i:CShipInstruction {name:row.ShipInstruction})

        MERGE (l)-[:HAS_SHIP_MODE]->(m)
        MERGE (l)-[:HAS_SHIP_INSTRUCTION]->(i)

        RETURN count(*) AS n
    """, rows=rows)

    total += result.records[0]["n"]

print("Imported sales records:", total)

for label in ["COrderLine", "CShipMode", "CShipInstruction"]:
    print(label, driver.execute_query(
        f"MATCH (n:{label}) RETURN count(n) AS n"
    ).records[0]["n"])

print(driver.execute_query("""
    MATCH (l:COrderLine)
    OPTIONAL MATCH (o:COrder)-[r:HAS_LINE]->(l)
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