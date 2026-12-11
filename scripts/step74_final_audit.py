import os
import sys
import hashlib
import platform
import subprocess
from pathlib import Path

import pandas as pd
from neo4j import GraphDatabase

checks = []

def check(name, passed):
    checks.append({
        "Check": name,
        "Passed": bool(passed)
    })
    print(name, "PASS" if passed else "FAIL")

def load(name):
    return pd.read_csv("results/" + name + ".csv")

# 1. Analytical correctness
ref = load("tpch_kpi_reference")

keys = [
    "MarketSegment", "OrderPriority",
    "ShipMode", "ShipInstruction"
]

for system in ["a", "b", "c"]:

    actual = load("tpch_kpi_system_" + system)

    m = ref.merge(
        actual, on=keys, how="outer",
        suffixes=("_Ref", "_Actual"),
        validate="one_to_one",
        indicator=True
    )

    check(
        "KPI correctness " + system.upper(),
        len(m) == 700
        and m["_merge"].eq("both").all()
        and (m.LineItems_Ref ==
             m.LineItems_Actual).all()
        and ((m.NetSales_Ref -
              m.NetSales_Actual).abs() <= 0.01).all()
    )

# 2. Reconstruction
for name in [
    "tpch_reconstruction",
    "tpch_reconstruction_c"
]:
    df = load(name)

    check(
        name,
        df.SourceRecords.sum() == 765572
        and df.GraphRecords.sum() == 765572
        and df.Mismatches.sum() == 0
    )

# 3. Experimental completeness
experiments = {
    "tpch_reliability_raw": 63,
    "tpch_decision_reliability_raw": 63,
    "tpch_schema_flexibility": 3,
    "tpch_performance_raw": 90,
    "tpch_storage_comparison": 3,
    "tpch_scalability_raw": 90,
    "tpch_maintenance_raw": 126,
    "tpch_break_even": 9
}

for name, expected in experiments.items():
    df = load(name)
    check(name, len(df) == expected)

df = load("tpch_maintenance_raw")
check("Maintenance KPI validation",
      df.KPIValidation.all())

# 4. Live 5GNF structural integrity
d = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=("neo4j", os.environ["NEO4J_PASSWORD"])
)

configs = {
    "BCustomer": ["MarketSegment"],
    "BOrder": ["OrderPriority"],
    "BOrderLine": ["ShipMode", "ShipInstruction"]
}

for label, categories in configs.items():

    r = d.execute_query(f"""
        MATCH (n:{label})
        WITH n,
             [(n)-[:HAS_TRAIT]->(t) | t] AS traits
        WHERE size(traits) <> size($categories)
           OR any(k IN $categories WHERE n[k] IS NOT NULL)
           OR any(t IN traits WHERE
               NOT 'BMetadataValue' IN labels(t)
               OR t.value IS NULL
               OR t.category IS NULL
               OR NOT t.category IN $categories)
           OR any(k IN $categories WHERE
               size([t IN traits WHERE t.category=k]) <> 1)
        RETURN count(n) AS violations
    """, categories=categories).records[0]

    check(label + " metadata integrity",
          r["violations"] == 0)

r = d.execute_query("""
    MATCH (t:BMetadataValue)
    RETURN count(t) AS Traits,
           count(DISTINCT [t.category,t.value]) AS UniqueTraits
""").records[0]

check("Canonical trait uniqueness",
      r["Traits"] == r["UniqueTraits"] == 21)

r = d.execute_query("""
    MATCH ()-[r:HAS_TRAIT]->(:BMetadataValue)
    RETURN count(r) AS Assignments
""").records[0]

check("Trait assignments",
      r["Assignments"] == 1366144)

constraints = d.execute_query(
    "SHOW CONSTRAINTS"
).records

check("Composite trait uniqueness constraint", any(
    "BMetadataValue" in (r["labelsOrTypes"] or [])
    and set(r["properties"] or []) == {"category", "value"}
    and "UNIQUENESS" in r["type"]
    for r in constraints
))

d.close()

# 5. Save reproducibility environment
Path("results/final_environment.txt").write_text(
    platform.platform() + "\n"
    + sys.version + "\n"
    + subprocess.check_output(
        ["docker", "--version"], text=True
    )
    + subprocess.check_output(
        [sys.executable, "-m", "pip", "freeze"],
        text=True
    ),
    encoding="utf-8"
)

# 6. Save file integrity manifest
manifest = []

for folder in ["data", "scripts", "results"]:

    for p in sorted(Path(folder).rglob("*")):

        if not p.is_file():
            continue

        if p.name in [
            "final_file_manifest.csv",
            "final_audit.csv"
        ]:
            continue

        h = hashlib.sha256()

        with p.open("rb") as f:
            while chunk := f.read(1048576):
                h.update(chunk)

        manifest.append({
            "File": str(p),
            "Bytes": p.stat().st_size,
            "SHA256": h.hexdigest()
        })

pd.DataFrame(manifest).to_csv(
    "results/final_file_manifest.csv", index=False
)

df = pd.DataFrame(checks)
df.to_csv("results/final_audit.csv", index=False)

print("\nFINAL AUDIT")
print(df.to_string(index=False))
print("\nChecks passed:", df.Passed.sum(), "/", len(df))
print("Files recorded:", len(manifest))
print("Audit:", "PASSED" if df.Passed.all() else "FAILED")