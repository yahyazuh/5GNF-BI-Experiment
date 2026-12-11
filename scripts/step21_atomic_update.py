import os
import pandas as pd
from neo4j import GraphDatabase

OLD = "Western Europe"
NEW = "Western European Region"

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

reference = pd.read_csv(
    "results/kpi_reference_regional_sales.csv"
)
reference["Region"] = reference["Region"].replace(OLD, NEW)

systems = {
    "A": (
        "MATCH (o:AOrder {ShipRegion:$old}) SET o.ShipRegion=$new",
        "MATCH (o:AOrder)-[:HAS_LINE]->(l:AOrderLine) "
        "RETURN o.ShipRegion AS Region, "
    ),
    "B": (
        "MATCH (t:BMetadataValue {category:'ShipRegion',value:$old}) "
        "SET t.value=$new",
        "MATCH (t:BMetadataValue {category:'ShipRegion'})"
        "<-[:HAS_TRAIT]-(o:BOrder)-[:HAS_LINE]->(l:BOrderLine) "
        "RETURN t.value AS Region, "
    )
}

results = []

for system, (update, query) in systems.items():
    with driver.session(database="neo4j") as session:
        with session.begin_transaction() as tx:
            summary = tx.run(update, old=OLD, new=NEW).consume()

            records = tx.run(
                query + "count(DISTINCT o) AS Orders, "
                "count(l) AS LineItems, "
                "sum(l.UnitPrice*l.Quantity*(1.0-l.Discount)) "
                "AS NetSales"
            )

            actual = pd.DataFrame([r.data() for r in records])
            m = reference.merge(actual, on="Region", how="outer",
                                suffixes=("_Ref", "_Actual"))

            passed = (
                ((m.NetSales_Ref-m.NetSales_Actual).abs() <= 0.01)
                & (m.Orders_Ref == m.Orders_Actual)
                & (m.LineItems_Ref == m.LineItems_Actual)
            )

            result = {
                "System": system,
                "PropertiesUpdated": summary.counters.properties_set,
                "CorrectKPIs": int(passed.sum()),
                "TotalKPIs": len(m)
            }

            results.append(result)
            tx.rollback()

driver.close()

df = pd.DataFrame(results)
df.to_csv("results/atomic_update_experiment.csv", index=False)
print(df.to_string(index=False))
