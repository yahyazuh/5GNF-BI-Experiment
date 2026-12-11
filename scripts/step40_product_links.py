import os
from neo4j import GraphDatabase

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

for system in ["A", "B", "C"]:
    with driver.session(database="neo4j") as session:

        session.run(f"""
            MATCH (l:{system}OrderLine)
            CALL (l) {{
                MATCH (p:{system}Product
                       {{ProductID:l.ProductID}})
                MERGE (l)-[:FOR_PRODUCT]->(p)
            }} IN TRANSACTIONS OF 2000 ROWS
        """).consume()

        result = session.run(f"""
            MATCH (l:{system}OrderLine)
            OPTIONAL MATCH (l)-[r:FOR_PRODUCT]->
                           (p:{system}Product)
            WITH l, count(r) AS links,
                 count(CASE WHEN l.ProductID=p.ProductID
                            THEN 1 END) AS valid
            RETURN count(l) AS Lines,
                   sum(links) AS ProductLinks,
                   sum(CASE WHEN links=1 AND valid=1
                            THEN 0 ELSE 1 END) AS InvalidLinks
        """).single()

        print("System:", system, result.data())

driver.close()