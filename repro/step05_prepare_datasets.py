import csv
import hashlib
import shutil
import sqlite3
import urllib.request
from pathlib import Path
from datetime import datetime
import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "repro/runs" / datetime.now().strftime(
    "dataset_preparation_%Y%m%d_%H%M%S_%f"
)

DATA = OUT / "data"
RESULTS = OUT / "results"

DATA.mkdir(parents=True, exist_ok=False)
RESULTS.mkdir()

def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

with (ROOT / "results/final_file_manifest.csv").open(
    encoding="utf-8-sig"
) as f:
    manifest = list(csv.DictReader(f))

expected_hash = next(
    r["SHA256"] for r in manifest
    if r["File"].replace("\\", "/") == "data/northwind.db"
)

# Northwind: reuse or acquire the verified source.
source = ROOT / "data/northwind.db"
target = DATA / "northwind.db"

url = (
    "https://raw.githubusercontent.com/"
    "jpwhite3/northwind-SQLite3/main/dist/northwind.db"
)

if source.exists():
    shutil.copy2(source, target)
else:
    urllib.request.urlretrieve(url, target)

if sha256(target) != expected_hash:
    raise RuntimeError("Northwind source checksum mismatch")

checks = []

def check(name, actual, expected):
    passed = actual == expected
    checks.append({
        "Check": name,
        "Expected": expected,
        "Actual": actual,
        "Passed": passed
    })
    print(name, actual, "PASS" if passed else "FAIL")

    if not passed:
        raise RuntimeError(name)

with sqlite3.connect(target.as_uri() + "?mode=ro", uri=True) as con:
    check("Northwind checksum", sha256(target), expected_hash)
    check("SQLite integrity", con.execute(
        "PRAGMA integrity_check"
    ).fetchone()[0], "ok")

    check("Foreign key violations", len(con.execute(
        "PRAGMA foreign_key_check"
    ).fetchall()), 0)

    for table, expected in [
        ("Orders", 16282),
        ("[Order Details]", 609283),
        ("Customers", 93),
        ("Products", 77),
        ("Suppliers", 29)
    ]:
        check(table, con.execute(
            f"SELECT COUNT(*) FROM {table}"
        ).fetchone()[0], expected)

    for lhs, rhs in [
        ("ShipCountry", "ShipRegion"),
        ("ShipCity", "ShipCountry"),
        ("ShipCity", "ShipRegion")
    ]:
        violations = con.execute(f"""
            SELECT COUNT(*) FROM (
                SELECT {lhs}
                FROM Orders
                GROUP BY {lhs}
                HAVING COUNT(DISTINCT {rhs}) > 1
            )
        """).fetchone()[0]

        check(f"{lhs} -> {rhs}", violations, 0)

# TPC-H: original generator and scale factors.
check("DuckDB version", duckdb.__version__, "2.0.1")

scales = [
    (0.01, "tpch_sf001.duckdb", 1500, 15000, 60175),
    (0.1, "tpch_sf01.duckdb", 15000, 150000, 600572),
    (0.2, "tpch_sf02.duckdb", 30000, 300000, 1199969)
]

for sf, filename, customers, orders, lines in scales:

    path = DATA / filename
    print("Generating TPC-H scale:", sf, flush=True)

    with duckdb.connect(str(path)) as con:

        try:
            con.execute("LOAD tpch")
        except duckdb.Error:
            con.execute("INSTALL tpch")
            con.execute("LOAD tpch")

        con.execute(f"CALL dbgen(sf={sf})")

        for table, expected in [
            ("customer", customers),
            ("orders", orders),
            ("lineitem", lines)
        ]:
            check(
                f"SF {sf}: {table}",
                con.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0],
                expected
            )

        if sf == 0.1:
            reference = con.execute("""
                SELECT c.c_mktsegment AS MarketSegment,
                       o.o_orderpriority AS OrderPriority,
                       l.l_shipmode AS ShipMode,
                       l.l_shipinstruct AS ShipInstruction,
                       COUNT(*) AS LineItems,
                       SUM(l.l_extendedprice *
                           (1-l.l_discount)) AS NetSales
                FROM customer c
                JOIN orders o ON c.c_custkey = o.o_custkey
                JOIN lineitem l ON o.o_orderkey = l.l_orderkey
                GROUP BY ALL
                ORDER BY 1,2,3,4
            """).df()

            reference.to_csv(
                RESULTS / "tpch_kpi_reference.csv", index=False
            )

archive = pd.read_csv(
    ROOT / "results/tpch_kpi_reference.csv"
)

keys = [
    "MarketSegment", "OrderPriority",
    "ShipMode", "ShipInstruction"
]

m = archive.merge(
    reference, on=keys, how="outer",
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

check("TPC-H KPI groups", len(m), 700)
check("TPC-H correct KPI groups", int(m.Passed.sum()), 700)

m.to_csv(RESULTS / "tpch_reference_validation.csv", index=False)

pd.DataFrame(checks).to_csv(
    RESULTS / "dataset_validation.csv", index=False
)

print("Maximum KPI error:", m.AbsoluteError.max())
print("Dataset preparation: PASSED")
print("Output:", OUT)