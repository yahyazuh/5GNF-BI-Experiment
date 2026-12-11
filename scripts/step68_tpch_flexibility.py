import os
import duckdb
import pandas as pd
from neo4j import GraphDatabase

c = duckdb.connect(
    "data/tpch_sf01.duckdb", read_only=True
)

rows = c.execute("""
    SELECT c_custkey AS CustomerID,
           n_name AS Nation
    FROM customer
    JOIN nation ON c_nationkey=n_nationkey
""").fetchdf().to_dict("records")

ref = c.execute("""
    SELECT n_name AS Nation,
           COUNT(*) AS LineItems,
           SUM(l_extendedprice*(1-l_discount)) AS NetSales
    FROM lineitem
    JOIN orders ON l_orderkey=o_orderkey
    JOIN customer ON o_custkey=c_custkey
    JOIN nation ON c_nationkey=n_nationkey
    GROUP BY 1
""").fetchdf()

c.close()

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

driver.execute_query("""
    CREATE CONSTRAINT c_tpch_nation_name IF NOT EXISTS
    FOR (n:CNation) REQUIRE n.name IS UNIQUE
""")

updates = {
    "A": """
        UNWIND $rows AS row
        MATCH (c:ACustomer {CustomerID:row.CustomerID})
        SET c.CustomerNation=row.Nation
    """,
    "B": """
        UNWIND $rows AS row
        MATCH (c:BCustomer {CustomerID:row.CustomerID})
        MERGE (t:BMetadataValue {
            category:'CustomerNation',
            value:row.Nation
        })
        MERGE (c)-[:HAS_TRAIT]->(t)
    """,
    "C": """
        UNWIND $rows AS row
        MATCH (c:CCustomer {CustomerID:row.CustomerID})
        MERGE (n:CNation {name:row.Nation})
        MERGE (c)-[:IN_NATION]->(n)
    """
}

extensions = {
    "A": "RETURN c.CustomerNation AS Nation, ",
    "B": """
        MATCH (c)-[:HAS_TRAIT]->
        (t:BMetadataValue {category:'CustomerNation'})
        RETURN t.value AS Nation,
    """,
    "C": """
        MATCH (c)-[:IN_NATION]->(n:CNation)
        RETURN n.name AS Nation,
    """
}

results = []

try:
    for system in updates:
        with driver.session(database="neo4j") as session:
            with session.begin_transaction() as tx:

                nodes = relationships = properties = 0

                for i in range(0, len(rows), 2000):
                    s = tx.run(
                        updates[system],
                        rows=rows[i:i+2000]
                    ).consume().counters

                    nodes += s.nodes_created
                    relationships += s.relationships_created
                    properties += s.properties_set

                query = (
                    f"MATCH (c:{system}Customer)"
                    f"<-[:PLACED_BY]-(o:{system}Order)"
                    f"-[:HAS_LINE]->(l:{system}OrderLine) "
                    + extensions[system] +
                    "count(l) AS LineItems, "
                    "sum(l.ExtendedPrice*(1.0-l.Discount)) "
                    "AS NetSales"
                )

                actual = pd.DataFrame([
                    r.data() for r in tx.run(query)
                ])

                m = ref.merge(
                    actual, on="Nation", how="outer",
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
                    "NodesCreated": nodes,
                    "RelationshipsCreated": relationships,
                    "PropertiesSet": properties,
                    "NewLabels": int(system == "C"),
                    "NewConstraints": int(system == "C"),
                    "CorrectKPIs": int(passed.sum()),
                    "TotalKPIs": len(m)
                })

                tx.rollback()
finally:
    driver.execute_query(
        "DROP CONSTRAINT c_tpch_nation_name IF EXISTS"
    )
    driver.close()

df = pd.DataFrame(results)
df.to_csv("results/tpch_schema_flexibility.csv", index=False)

print(df.to_string(index=False))