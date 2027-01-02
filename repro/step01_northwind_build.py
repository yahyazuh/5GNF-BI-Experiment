import csv
import hashlib
import json
import sqlite3
import subprocess
from pathlib import Path
from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/northwind.db"
CONTAINER = "repro-neo4j-northwind"
VOLUME = "repro_bi_northwind_data"
BATCH = 5000

# Verify the original source database.
with (ROOT / "results/final_file_manifest.csv").open(
    encoding="utf-8-sig"
) as f:
    manifest = list(csv.DictReader(f))

expected = next(
    r["SHA256"] for r in manifest
    if r["File"].replace("\\", "/") == "data/northwind.db"
)

if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != expected:
    raise RuntimeError("Source database checksum mismatch")

# Protect the original experimental databases.
info = json.loads(subprocess.check_output(
    ["docker", "inspect", CONTAINER]
))[0]

if not info["State"]["Running"]:
    raise RuntimeError("Reconstruction container is not running")

if not any(
    m.get("Name") == VOLUME and m["Destination"] == "/data"
    for m in info["Mounts"]
):
    raise RuntimeError("Incorrect database volume")

ports = info["NetworkSettings"]["Ports"]["7687/tcp"]

if not any(p["HostPort"] == "7687" for p in ports):
    raise RuntimeError("Incorrect Bolt port")

auth = next(
    x.split("=", 1)[1]
    for x in info["Config"]["Env"]
    if x.startswith("NEO4J_AUTH=")
)

driver = GraphDatabase.driver(
    "bolt://127.0.0.1:7687",
    auth=tuple(auth.split("/", 1))
)

source = sqlite3.connect(
    SOURCE.resolve().as_uri() + "?mode=ro", uri=True
)
source.row_factory = sqlite3.Row

# Recovered initial uniqueness constraints.
constraints = [
    ("a_order_id", "AOrder", "n.OrderID"),
    ("a_line_id", "AOrderLine", "n.LineID"),
    ("b_order_id", "BOrder", "n.OrderID"),
    ("b_line_id", "BOrderLine", "n.LineID"),
    ("b_trait_key", "BMetadataValue",
     "(n.category,n.value)"),
    ("constraint_454d672a", "COrder", "n.OrderID"),
    ("c_line_id", "COrderLine", "n.LineID"),
    ("constraint_5d7a5f4", "CCity",
     "(n.name,n.country)"),
    ("constraint_f74c37f7", "CCountry", "n.name"),
    ("constraint_21e917e6", "CRegion", "n.name")
]

order_queries = {
    "A": """
        UNWIND $rows AS row
        CREATE (o:AOrder)
        SET o = row
        RETURN count(o) AS total
    """,
    "B": """
        UNWIND $rows AS row
        CREATE (o:BOrder {OrderID:row.OrderID})
        MERGE (co:BMetadataValue {
            category:'ShipCountry',
            value:row.ShipCountry})
        MERGE (r:BMetadataValue {
            category:'ShipRegion',
            value:row.ShipRegion})
        MERGE (ci:BMetadataValue {
            category:'ShipCity',
            value:row.ShipCity})
        MERGE (o)-[:HAS_TRAIT]->(co)
        MERGE (o)-[:HAS_TRAIT]->(r)
        MERGE (o)-[:HAS_TRAIT]->(ci)
        RETURN count(o) AS total
    """,
    "C": """
        UNWIND $rows AS row
        CREATE (o:COrder {OrderID:row.OrderID})
        MERGE (ci:CCity {
            name:row.ShipCity,
            country:row.ShipCountry})
        MERGE (co:CCountry {name:row.ShipCountry})
        MERGE (r:CRegion {name:row.ShipRegion})
        MERGE (o)-[:SHIPS_TO]->(ci)
        MERGE (ci)-[:IN_COUNTRY]->(co)
        MERGE (co)-[:IN_REGION]->(r)
        RETURN count(o) AS total
    """
}

def import_batches(session, sql, query):
    cursor = source.execute(sql)
    total = 0

    while True:
        batch = cursor.fetchmany(BATCH)
        if not batch:
            break

        rows = [dict(r) for r in batch]
        imported = session.run(
            query, rows=rows
        ).single()["total"]

        if imported != len(rows):
            raise RuntimeError("Incomplete batch import")

        total += imported

    return total

try:
    with driver.session(database="neo4j") as session:

        if session.run(
            "MATCH (n) RETURN count(n) AS total"
        ).single()["total"] != 0:
            raise RuntimeError(
                "Database is not empty. Import refused."
            )

        for name, label, key in constraints:
            session.run(
                f"CREATE CONSTRAINT {name} IF NOT EXISTS "
                f"FOR (n:{label}) REQUIRE {key} IS UNIQUE"
            ).consume()

        session.run("CALL db.awaitIndexes(300)").consume()

        for system in "ABC":

            orders = import_batches(
                session,
                """
                SELECT OrderID, ShipCity,
                       ShipCountry, ShipRegion
                FROM Orders ORDER BY OrderID
                """,
                order_queries[system]
            )

            print(
                system, "Orders:", orders,
                flush=True
            )

            lines = import_batches(
                session,
                """
                SELECT rowid AS LineID, OrderID,
                       ProductID, UnitPrice,
                       Quantity, Discount
                FROM [Order Details]
                ORDER BY rowid
                """,
                f"""
                UNWIND $rows AS row
                MATCH (o:{system}Order {{
                    OrderID:row.OrderID}})
                CREATE (l:{system}OrderLine {{
                    LineID:row.LineID,
                    ProductID:row.ProductID,
                    UnitPrice:row.UnitPrice,
                    Quantity:row.Quantity,
                    Discount:row.Discount}})
                CREATE (o)-[:HAS_LINE]->(l)
                RETURN count(l) AS total
                """
            )

            print(
                system, "Order lines:", lines,
                flush=True
            )

            if orders != 16282 or lines != 609283:
                raise RuntimeError(
                    "Unexpected record counts"
                )

    print("Northwind construction: PASSED")

finally:
    source.close()
    driver.close()