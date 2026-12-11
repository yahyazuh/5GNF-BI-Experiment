import os
import pandas as pd
from neo4j import GraphDatabase

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

ref = pd.read_csv("results/kpi_reference_cross_entity.csv")
keys = ["ShipCountry", "SupplierCountry"]
ref[keys] = ref[keys].replace("USA", "United States")

with driver.session(database="neo4j") as session:
    with session.begin_transaction() as tx:

        # Establish immutable country identifiers.
        tx.run("""
            MATCH (c:CCountry)
            SET c.countryKey=c.name
        """).consume()

        # Rename only the display name.
        writes = tx.run("""
            MATCH (c:CCountry {countryKey:'USA'})
            SET c.name='United States'
        """).consume().counters.properties_set

        records = tx.run("""
            MATCH (o:COrder)-[:HAS_LINE]->(l:COrderLine)
            -[:FOR_PRODUCT]->(:CProduct)
            -[:SUPPLIED_BY]->(s:CSupplier)
            MATCH (o)-[:SHIPS_TO]->(:CCity)
                     -[:IN_COUNTRY]->(a:CCountry)
            MATCH (s)-[:IN_SUPPLIER_COUNTRY]->(b:CCountry)
            RETURN a.name AS ShipCountry,
                   b.name AS SupplierCountry,
                   count(l) AS LineItems,
                   sum(l.UnitPrice*l.Quantity*
                       (1.0-l.Discount)) AS NetSales
        """)

        actual = pd.DataFrame([r.data() for r in records])

        m = ref.merge(
            actual, on=keys, how="outer",
            suffixes=("_Ref", "_Actual"),
            validate="one_to_one",
            indicator=True
        )

        passed = (
            m["_merge"].eq("both")
            & ((m.NetSales_Ref-m.NetSales_Actual).abs() <= 0.01)
            & (m.LineItems_Ref == m.LineItems_Actual)
        )

        invalid = tx.run("""
            MATCH (city:CCity)-[:IN_COUNTRY]->(c:CCountry)
            WHERE city.country <> c.countryKey
            RETURN count(city) AS n
        """).single()["n"]

        result = pd.DataFrame([{
            "System": "C_Optimized",
            "PropertiesUpdated": writes,
            "CorrectKPIs": int(passed.sum()),
            "TotalKPIs": len(m),
            "InvalidCityKeys": invalid
        }])

        tx.rollback()

driver.close()

result.to_csv(
    "results/optimized_dimension_update.csv",
    index=False
)

print(result.to_string(index=False))