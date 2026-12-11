import os
import pandas as pd
from neo4j import GraphDatabase

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

reference = pd.read_csv(
    "results/kpi_reference_cross_entity.csv"
)

queries = {
    "A": """
        MATCH (o:AOrder)-[:HAS_LINE]->(l:AOrderLine)
        -[:FOR_PRODUCT]->(:AProduct)
        -[:SUPPLIED_BY]->(s:ASupplier)
        RETURN o.ShipCountry AS ShipCountry,
               s.Country AS SupplierCountry,
    """,
    "B": """
        MATCH (o:BOrder)-[:HAS_LINE]->(l:BOrderLine)
        -[:FOR_PRODUCT]->(:BProduct)
        -[:SUPPLIED_BY]->(s:BSupplier)
        MATCH (o)-[:HAS_TRAIT]->
              (a:BMetadataValue {category:'ShipCountry'})
        MATCH (s)-[:HAS_TRAIT]->
              (b:BMetadataValue {category:'ShipCountry'})
        RETURN a.value AS ShipCountry,
               b.value AS SupplierCountry,
    """,
    "C": """
        MATCH (o:COrder)-[:HAS_LINE]->(l:COrderLine)
        -[:FOR_PRODUCT]->(:CProduct)
        -[:SUPPLIED_BY]->(s:CSupplier)
        MATCH (o)-[:SHIPS_TO]->(:CCity)
                 -[:IN_COUNTRY]->(a:CCountry)
        MATCH (s)-[:IN_SUPPLIER_COUNTRY]->(b:CCountry)
        RETURN a.name AS ShipCountry,
               b.name AS SupplierCountry,
    """
}

aggregation = """
    count(l) AS LineItems,
    sum(l.UnitPrice*l.Quantity*(1.0-l.Discount)) AS NetSales
"""

results = []

for system, query in queries.items():

    actual = pd.DataFrame([
        r.data() for r in
        driver.execute_query(query + aggregation).records
    ])

    actual.to_csv(
        f"results/cross_entity_kpi_{system}.csv",
        index=False
    )

    m = reference.merge(
        actual,
        on=["ShipCountry", "SupplierCountry"],
        how="outer",
        suffixes=("_Ref", "_Actual"),
        validate="one_to_one",
        indicator=True
    )

    error = (
        m.NetSales_Ref - m.NetSales_Actual
    ).abs()

    passed = (
        m["_merge"].eq("both")
        & (error <= 0.01)
        & (m.LineItems_Ref == m.LineItems_Actual)
    )

    results.append({
        "System": system,
        "CorrectKPIs": int(passed.sum()),
        "TotalKPIs": len(m),
        "Accuracy": 100 * passed.mean(),
        "MaxError": error.max(),
        "TotalSales": actual.NetSales.sum()
    })

driver.close()

df = pd.DataFrame(results)
df.to_csv(
    "results/cross_entity_kpi_validation.csv",
    index=False
)

print(df.to_string(index=False))