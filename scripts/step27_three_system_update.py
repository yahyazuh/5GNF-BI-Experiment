import os
import pandas as pd
from neo4j import GraphDatabase

OLD = "Western Europe"
NEW = "Western European Region"
BUDGET = 1000

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

reference = pd.read_csv(
    "results/kpi_reference_regional_sales.csv"
)

target = reference.loc[
    reference.Region == OLD, "NetSales"
].iloc[0]

systems = {
    'C': ('MATCH (r:CRegion {name:$old}) WITH r LIMIT $budget SET r.name=$new', 'MATCH (r:CRegion)<-[:IN_REGION]-(:CCountry)<-[:IN_COUNTRY]-(:CCity)<-[:SHIPS_TO]-(o:COrder)-[:HAS_LINE]->(l:COrderLine) WHERE r.name IN [$old,$new] RETURN r.name AS Region, '),
    "A": (
        "MATCH (o:AOrder {ShipRegion:$old}) "
        "WITH o ORDER BY o.OrderID LIMIT $budget "
        "SET o.ShipRegion=$new",

        "MATCH (o:AOrder)-[:HAS_LINE]->(l:AOrderLine) "
        "WHERE o.ShipRegion IN [$old,$new] "
        "RETURN o.ShipRegion AS Region, "
    ),
    "B": (
        "MATCH (t:BMetadataValue "
        "{category:'ShipRegion',value:$old}) "
        "WITH t LIMIT $budget SET t.value=$new",

        "MATCH (t:BMetadataValue {category:'ShipRegion'})"
        "<-[:HAS_TRAIT]-(o:BOrder)-[:HAS_LINE]->(l:BOrderLine) "
        "WHERE t.value IN [$old,$new] "
        "RETURN t.value AS Region, "
    )
}

results = []

for system, (update, query) in systems.items():
    with driver.session(database="neo4j") as session:
        with session.begin_transaction() as tx:

            summary = tx.run(
                update, old=OLD, new=NEW, budget=BUDGET
            ).consume()

            records = tx.run(
                query +
                "count(DISTINCT o) AS Orders, "
                "sum(l.UnitPrice*l.Quantity*(1.0-l.Discount)) "
                "AS NetSales",
                old=OLD, new=NEW
            )

            data = {r["Region"]: r.data() for r in records}

            stale = data.get(OLD, {}).get("Orders", 0)
            actual = data.get(NEW, {}).get("NetSales", 0)

            error = abs(target - actual)
            error_pct = 100 * error / target

            results.append({
                "System": system,
                "PropertiesUpdated": summary.counters.properties_set,
                "StaleOrders": stale,
                "ReferenceKPI": target,
                "ActualKPI": actual,
                "AbsoluteError": error,
                "KPIErrorPercent": error_pct
            })

            tx.rollback()

driver.close()

df = pd.DataFrame(results)
df.to_csv("results/three_system_update_experiment.csv", index=False)
print(df.to_string(index=False))