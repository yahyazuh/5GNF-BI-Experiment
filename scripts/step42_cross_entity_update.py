import os
import pandas as pd
from neo4j import GraphDatabase

OLD = "USA"
NEW = "United States"

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

ref = pd.read_csv("results/kpi_reference_cross_entity.csv")

keys = ["ShipCountry", "SupplierCountry"]

assert not ref[keys].eq(NEW).any().any()
ref[keys] = ref[keys].replace(OLD, NEW)

updates = {
    "A": [
        "MATCH (o:AOrder {ShipCountry:$old}) "
        "SET o.ShipCountry=$new",
        "MATCH (s:ASupplier {Country:$old}) "
        "SET s.Country=$new"
    ],
    "B": [
        "MATCH (t:BMetadataValue "
        "{category:'ShipCountry',value:$old}) "
        "SET t.value=$new"
    ],
    "C": [
        "MATCH (t:CCountry {name:$old}) "
        "SET t.name=$new",
        "MATCH (c:CCity {country:$old}) "
        "SET c.country=$new"
    ]
}

metadata = {
    "A": "RETURN o.ShipCountry AS ShipCountry, "
         "s.Country AS SupplierCountry, ",
    "B": "MATCH (o)-[:HAS_TRAIT]->"
         "(a:BMetadataValue {category:'ShipCountry'}) "
         "MATCH (s)-[:HAS_TRAIT]->"
         "(b:BMetadataValue {category:'ShipCountry'}) "
         "RETURN a.value AS ShipCountry, "
         "b.value AS SupplierCountry, ",
    "C": "MATCH (o)-[:SHIPS_TO]->(:CCity)"
         "-[:IN_COUNTRY]->(a:CCountry) "
         "MATCH (s)-[:IN_SUPPLIER_COUNTRY]->(b:CCountry) "
         "RETURN a.name AS ShipCountry, "
         "b.name AS SupplierCountry, "
}

results = []

for system in updates:
    with driver.session(database="neo4j") as session:
        with session.begin_transaction() as tx:

            writes = sum(
                tx.run(q, old=OLD, new=NEW)
                  .consume().counters.properties_set
                for q in updates[system]
            )

            query = (
                f"MATCH (o:{system}Order)"
                f"-[:HAS_LINE]->(l:{system}OrderLine)"
                f"-[:FOR_PRODUCT]->(:{system}Product)"
                f"-[:SUPPLIED_BY]->(s:{system}Supplier) "
                + metadata[system] +
                "count(l) AS LineItems, "
                "sum(l.UnitPrice*l.Quantity*"
                "(1.0-l.Discount)) AS NetSales"
            )

            actual = pd.DataFrame([
                r.data() for r in tx.run(query)
            ])

            m = ref.merge(
                actual, on=keys, how="outer",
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
                "PropertiesUpdated": writes,
                "CorrectKPIs": int(passed.sum()),
                "TotalKPIs": len(m)
            })

            tx.rollback()

driver.close()

df = pd.DataFrame(results)
df.to_csv(
    "results/cross_entity_update.csv",
    index=False
)

print(df.to_string(index=False))