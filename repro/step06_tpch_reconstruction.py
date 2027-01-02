import os
import sys
import json
import shutil
import subprocess
from pathlib import Path
from datetime import datetime
import pandas as pd
from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parents[1]
DATASET_RUN = Path(sys.argv[1]).resolve()

OUT = ROOT / "repro/runs" / datetime.now().strftime(
    "tpch_reconstruction_%Y%m%d_%H%M%S_%f"
)

OUT.mkdir(parents=True, exist_ok=False)
(OUT / "data").mkdir()
(OUT / "results").mkdir()

shutil.copy2(
    DATASET_RUN / "data/tpch_sf01.duckdb",
    OUT / "data/tpch_sf01.duckdb"
)

shutil.copy2(
    DATASET_RUN / "results/tpch_kpi_reference.csv",
    OUT / "results/tpch_kpi_reference.csv"
)

info = json.loads(subprocess.check_output(
    ["docker", "inspect", "repro-neo4j-tpch"]
))[0]

if not info["State"]["Running"] or not any(
    m.get("Name") == "repro_bi_tpch_data"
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

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=(user, password)
)

with driver.session(database="neo4j") as session:
    if session.run(
        "MATCH (n) RETURN count(n) AS total"
    ).single()["total"] != 0:
        raise RuntimeError("Database is not empty")

# Execute the original scripts in their original sequence.
for script in [
    "step54_tpch_system_a.py",
    "step55_tpch_sales_a.py",
    "step57_tpch_system_b.py",
    "step58_tpch_sales_b.py",
    "step59_tpch_reconstruction.py",
    "step61_tpch_system_c.py",
    "step62_tpch_sales_c.py",
    "step64_tpch_reconstruction_c.py",
    "step65_tpch_metadata.py"
]:
    print("Executing:", script, flush=True)

    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script)],
        cwd=OUT, env=env, check=True
    )

queries = {
    "A": """
        MATCH (c:ACustomer)<-[:PLACED_BY]-(o:AOrder)
              -[:HAS_LINE]->(l:AOrderLine)
        RETURN c.MarketSegment AS MarketSegment,
               o.OrderPriority AS OrderPriority,
               l.ShipMode AS ShipMode,
               l.ShipInstruction AS ShipInstruction,
    """,
    "B": """
        MATCH (c:BCustomer)<-[:PLACED_BY]-(o:BOrder)
              -[:HAS_LINE]->(l:BOrderLine)
        MATCH (c)-[:HAS_TRAIT]->
              (s:BMetadataValue {category:'MarketSegment'})
        MATCH (o)-[:HAS_TRAIT]->
              (p:BMetadataValue {category:'OrderPriority'})
        MATCH (l)-[:HAS_TRAIT]->
              (m:BMetadataValue {category:'ShipMode'})
        MATCH (l)-[:HAS_TRAIT]->
              (i:BMetadataValue {category:'ShipInstruction'})
        RETURN s.value AS MarketSegment,
               p.value AS OrderPriority,
               m.value AS ShipMode,
               i.value AS ShipInstruction,
    """,
    "C": """
        MATCH (c:CCustomer)<-[:PLACED_BY]-(o:COrder)
              -[:HAS_LINE]->(l:COrderLine)
        MATCH (c)-[:IN_SEGMENT]->(s:CMarketSegment)
        MATCH (o)-[:HAS_PRIORITY]->(p:COrderPriority)
        MATCH (l)-[:HAS_SHIP_MODE]->(m:CShipMode)
        MATCH (l)-[:HAS_SHIP_INSTRUCTION]->(i:CShipInstruction)
        RETURN s.name AS MarketSegment,
               p.name AS OrderPriority,
               m.name AS ShipMode,
               i.name AS ShipInstruction,
    """
}

aggregation = """
    count(l) AS LineItems,
    sum(l.ExtendedPrice*(1.0-l.Discount)) AS NetSales
    ORDER BY MarketSegment, OrderPriority,
             ShipMode, ShipInstruction
"""

keys = [
    "MarketSegment", "OrderPriority",
    "ShipMode", "ShipInstruction"
]

reference = pd.read_csv(
    OUT / "results/tpch_kpi_reference.csv"
)

checks = []

def compare(name, expected, actual):
    m = expected.merge(
        actual, on=keys, how="outer",
        suffixes=("_Ref", "_New"),
        validate="one_to_one", indicator=True
    )

    m["AbsoluteError"] = (
        m.NetSales_Ref - m.NetSales_New
    ).abs()

    m["Passed"] = (
        m["_merge"].eq("both")
        & m.LineItems_Ref.eq(m.LineItems_New)
        & m.AbsoluteError.le(0.01)
    )

    passed = len(m) == 700 and m.Passed.all()

    checks.append({
        "Comparison": name,
        "Groups": len(m),
        "MaxError": m.AbsoluteError.max(),
        "Passed": passed
    })

    print(name, "PASS" if passed else "FAIL",
          "Max error:", m.AbsoluteError.max())

    if not passed:
        raise RuntimeError(name)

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

            filename = f"tpch_kpi_system_{system.lower()}.csv"

            actual.to_csv(
                OUT / "results" / filename, index=False
            )

            compare(f"{system}_vs_SQL", reference, actual)

            compare(
                f"{system}_vs_archive",
                pd.read_csv(ROOT / "results" / filename),
                actual
            )

finally:
    driver.close()

for filename in [
    "tpch_reconstruction.csv",
    "tpch_reconstruction_c.csv",
    "tpch_metadata_comparison.csv"
]:
    pd.testing.assert_frame_equal(
        pd.read_csv(ROOT / "results" / filename),
        pd.read_csv(OUT / "results" / filename),
        check_dtype=False,
        check_exact=True
    )

    print(filename, "MATCH")

pd.DataFrame(checks).to_csv(
    OUT / "results/validation_summary.csv",
    index=False
)

print("TPC-H reconstruction and KPI validation: PASSED")
print("Output:", OUT)