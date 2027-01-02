import os
import sys
import json
import shutil
import sqlite3
import subprocess
from pathlib import Path
from datetime import datetime
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "repro/runs" / datetime.now().strftime(
    "northwind_cross_entity_%Y%m%d_%H%M%S_%f"
)

OUT.mkdir(parents=True, exist_ok=False)
(OUT / "data").mkdir()
(OUT / "results").mkdir()

source = ROOT / "data/northwind.db"

# Independently regenerate the SQL reference.
with sqlite3.connect(
    source.as_uri() + "?mode=ro", uri=True
) as con:
    reference = pd.read_sql_query("""
        SELECT TRIM(o.ShipCountry) AS ShipCountry,
               TRIM(s.Country) AS SupplierCountry,
               COUNT(*) AS LineItems,
               SUM(l.Quantity * l.UnitPrice *
                   (1.0 - l.Discount)) AS NetSales
        FROM Orders o
        JOIN [Order Details] l ON o.OrderID = l.OrderID
        JOIN Products p ON l.ProductID = p.ProductID
        JOIN Suppliers s ON p.SupplierID = s.SupplierID
        GROUP BY TRIM(o.ShipCountry), TRIM(s.Country)
        ORDER BY ShipCountry, SupplierCountry
    """, con)

filename = "kpi_reference_cross_entity.csv"
reference.to_csv(OUT / "results" / filename, index=False)

checks = []

def compare(name, expected, actual):
    m = expected.merge(
        actual,
        on=["ShipCountry", "SupplierCountry"],
        how="outer",
        suffixes=("_Ref", "_Actual"),
        indicator=True,
        validate="one_to_one"
    )

    m["AbsoluteError"] = (
        m.NetSales_Ref - m.NetSales_Actual
    ).abs()

    m["Passed"] = (
        m["_merge"].eq("both")
        & m.LineItems_Ref.eq(m.LineItems_Actual)
        & m.AbsoluteError.le(0.01)
    )

    passed = len(m) == 336 and m.Passed.all()

    checks.append({
        "Comparison": name,
        "Groups": len(m),
        "MaxError": m.AbsoluteError.max(),
        "Passed": passed
    })

    print(name, "PASS" if passed else "FAIL",
          "Max error:", m.AbsoluteError.max())

    if not passed:
        raise RuntimeError(f"Validation failed: {name}")

compare(
    "SQL_vs_archive",
    pd.read_csv(ROOT / "results" / filename),
    reference
)

# Protect the original database.
info = json.loads(subprocess.check_output(
    ["docker", "inspect", "repro-neo4j-northwind"]
))[0]

if not info["State"]["Running"] or not any(
    m.get("Name") == "repro_bi_northwind_data"
    and m["Destination"] == "/data"
    for m in info["Mounts"]
):
    raise RuntimeError("Incorrect reconstruction database")

auth = next(
    x.split("=", 1)[1]
    for x in info["Config"]["Env"]
    if x.startswith("NEO4J_AUTH=")
)

user, password = auth.split("/", 1)

env = {
    **os.environ,
    "NEO4J_PASSWORD": password,
    "NEO4J_USER": user
}

# Reuse the original scripts in a separate workspace.
shutil.copy2(source, OUT / "data/northwind.db")

for script in [
    "step39_cross_entity.py",
    "step40_product_links.py",
    "step41_cross_entity_kpi.py"
]:
    print("Executing:", script, flush=True)

    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script)],
        cwd=OUT,
        env=env,
        check=True
    )

for system in "ABC":
    filename = f"cross_entity_kpi_{system}.csv"
    actual = pd.read_csv(OUT / "results" / filename)

    compare(f"{system}_vs_SQL", reference, actual)

    compare(
        f"{system}_vs_archive",
        pd.read_csv(ROOT / "results" / filename),
        actual
    )

pd.DataFrame(checks).to_csv(
    OUT / "results/validation_summary.csv",
    index=False
)

print("Cross-entity validation: PASSED")
print("Results:", OUT)