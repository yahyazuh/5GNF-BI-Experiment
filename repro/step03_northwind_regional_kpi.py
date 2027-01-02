import json
import sqlite3
import subprocess
from pathlib import Path
from datetime import datetime
import pandas as pd
from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "repro/runs" / datetime.now().strftime(
    "northwind_kpi_%Y%m%d_%H%M%S_%f"
)
OUT.mkdir(parents=True, exist_ok=False)

source = sqlite3.connect(
    (ROOT / "data/northwind.db").as_uri() + "?mode=ro",
    uri=True
)

# Independent SQL reference.
reference = pd.read_sql_query("""
    SELECT o.ShipRegion AS Region,
           COUNT(DISTINCT o.OrderID) AS Orders,
           COUNT(*) AS LineItems,
           SUM(l.Quantity * l.UnitPrice *
               (1.0 - l.Discount)) AS NetSales
    FROM Orders o
    JOIN [Order Details] l ON o.OrderID = l.OrderID
    GROUP BY o.ShipRegion
    ORDER BY Region
""", source)

source.close()

reference.to_csv(
    OUT / "kpi_reference_regional_sales.csv", index=False
)

info = json.loads(subprocess.check_output(
    ["docker", "inspect", "repro-neo4j-northwind"]
))[0]

auth = next(
    x.split("=", 1)[1]
    for x in info["Config"]["Env"]
    if x.startswith("NEO4J_AUTH=")
)

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=tuple(auth.split("/", 1))
)

queries = {
    "A": """
        MATCH (o:AOrder)-[:HAS_LINE]->(l:AOrderLine)
        RETURN o.ShipRegion AS Region,
    """,
    "B": """
        MATCH (t:BMetadataValue {category:'ShipRegion'})
        <-[:HAS_TRAIT]-(o:BOrder)-[:HAS_LINE]->(l:BOrderLine)
        RETURN t.value AS Region,
    """,
    "C": """
        MATCH (r:CRegion)<-[:IN_REGION]-(:CCountry)
        <-[:IN_COUNTRY]-(:CCity)<-[:SHIPS_TO]-(o:COrder)
        -[:HAS_LINE]->(l:COrderLine)
        RETURN r.name AS Region,
    """
}

aggregation = """
    count(DISTINCT o) AS Orders,
    count(l) AS LineItems,
    sum(l.Quantity*l.UnitPrice*(1.0-l.Discount)) AS NetSales
    ORDER BY Region
"""

checks = []

def compare(name, expected, actual):
    m = expected.merge(
        actual, on="Region", how="outer",
        suffixes=("_Ref", "_Actual"),
        indicator=True, validate="one_to_one"
    )

    m["AbsoluteError"] = (
        m.NetSales_Ref - m.NetSales_Actual
    ).abs()

    m["Passed"] = (
        m["_merge"].eq("both")
        & m.Orders_Ref.eq(m.Orders_Actual)
        & m.LineItems_Ref.eq(m.LineItems_Actual)
        & m.AbsoluteError.le(0.01)
    )

    passed = len(m) == 9 and m.Passed.all()

    m.to_csv(OUT / f"validation_{name}.csv", index=False)

    checks.append({
        "Comparison": name,
        "Groups": len(m),
        "MaxError": m.AbsoluteError.max(),
        "Passed": passed
    })

    print(name, "PASS" if passed else "FAIL",
          "Max error:", m.AbsoluteError.max())

compare(
    "sql_vs_archive",
    pd.read_csv(ROOT / "results/kpi_reference_regional_sales.csv"),
    reference
)

try:
    with driver.session(
        database="neo4j", default_access_mode="READ"
    ) as session:

        for system in "ABC":
            actual = pd.DataFrame([
                r.data()
                for r in session.run(
                    queries[system] + aggregation
                )
            ])

            filename = f"kpi_system_{system.lower()}.csv"

            actual.to_csv(OUT / filename, index=False)

            compare(f"{system}_vs_sql", reference, actual)

            compare(
                f"{system}_vs_archive",
                pd.read_csv(ROOT / "results" / filename),
                actual
            )

finally:
    driver.close()

pd.DataFrame(checks).to_csv(
    OUT / "kpi_validation_summary.csv", index=False
)

passed = all(r["Passed"] for r in checks)

print("Regional groups:", len(reference))
print("Total line items:", reference.LineItems.sum())
print("Total net sales:", reference.NetSales.sum())
print("KPI validation:", "PASSED" if passed else "FAILED")

if not passed:
    raise RuntimeError("KPI validation failed")