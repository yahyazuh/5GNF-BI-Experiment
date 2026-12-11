import os
import sys
import ast
import time
import uuid
import random
import duckdb
import tempfile
import subprocess
import pandas as pd
from pathlib import Path
from neo4j import GraphDatabase

original = "neo4j-bi-tpch"
run_id = uuid.uuid4().hex[:8]

def docker(*args):
    return subprocess.check_output(
        ["docker", *args], text=True
    ).strip()

image = docker("inspect", "-f", "{{.Image}}", original)

env = os.environ.copy()
env["NEO4J_AUTH"] = "neo4j/" + env["NEO4J_PASSWORD"]

scripts = {
    "A": ["step54_tpch_system_a.py",
          "step55_tpch_sales_a.py"],
    "B": ["step57_tpch_system_b.py",
          "step58_tpch_sales_b.py"],
    "C": ["step61_tpch_system_c.py",
          "step62_tpch_sales_c.py"]
}

# Reuse identical queries from Step 69
tree = ast.parse(
    Path("scripts/step69_tpch_performance.py").read_text(
        encoding="utf-8-sig"
    )
)

values = {}

for node in tree.body:
    if isinstance(node, ast.Assign):
        for target in node.targets:
            if isinstance(target, ast.Name):
                if target.id in ["queries", "aggregation"]:
                    try:
                        values[target.id] = ast.literal_eval(
                            node.value
                        )
                    except (ValueError, SyntaxError):
                        pass

queries = {
    k: v + values["aggregation"]
    for k, v in values["queries"].items()
}

existing = pd.read_csv(
    "results/tpch_storage_comparison.csv"
).set_index("System").Container.to_dict()

keys = [
    "MarketSegment", "OrderPriority",
    "ShipMode", "ShipInstruction"
]

def connect():
    for _ in range(90):
        d = GraphDatabase.driver(
            "bolt://127.0.0.1:7687",
            auth=("neo4j", os.environ["NEO4J_PASSWORD"])
        )
        try:
            d.verify_connectivity()
            return d
        except Exception:
            d.close()
            time.sleep(2)

    raise RuntimeError("Neo4j startup failed")

results = []
active = None

assert docker(
    "inspect", "-f", "{{.State.Running}}", original
) == "true"

docker("stop", "-t", "120", original)

try:
    for sf in [0.01, 0.1, 0.2]:

        tag = str(sf).replace(".", "")

        if sf == 0.1:
            db = "data/tpch_sf01.duckdb"
        else:
            db = f"data/tpch_scale_{tag}_{run_id}.duckdb"

            c = duckdb.connect(db)
            c.execute("LOAD tpch")
            c.execute(f"CALL dbgen(sf={sf})")
            c.close()

        c = duckdb.connect(db, read_only=True)

        reference = c.execute("""
            SELECT c_mktsegment AS MarketSegment,
                   o_orderpriority AS OrderPriority,
                   l_shipmode AS ShipMode,
                   l_shipinstruct AS ShipInstruction,
                   count(*) AS LineItems,
                   sum(l_extendedprice*(1-l_discount))
                       AS NetSales
            FROM lineitem
            JOIN orders ON l_orderkey=o_orderkey
            JOIN customer ON o_custkey=c_custkey
            GROUP BY 1,2,3,4
        """).fetchdf()

        c.close()

        expected = {
            tuple(r[k] for k in keys):
            (r.LineItems, r.NetSales)
            for _, r in reference.iterrows()
        }

        lines = int(reference.LineItems.sum())

        print("\nScale:", sf, "Sales records:", lines,
              flush=True)

        systems = ["A", "B", "C"]
        random.Random(2026 + int(sf*100)).shuffle(systems)

        for system in systems:

            print("Testing:", system, flush=True)

            if sf == 0.1:

                active = existing[system]
                docker("start", active)

            else:

                active = (
                    f"bi-scale-{tag}-{system.lower()}-{run_id}"
                )

                subprocess.run([
                    "docker", "run", "-d",
                    "--name", active,
                    "-p", "127.0.0.1:7687:7687",
                    "-v", active + "-data:/data",
                    "-e", "NEO4J_AUTH",
                    image
                ], env=env, check=True)

                connect().close()

                with tempfile.TemporaryDirectory() as tmp:
                    for filename in scripts[system]:

                        source = Path(
                            "scripts", filename
                        ).read_text(encoding="utf-8-sig")

                        assert "data/tpch_sf01.duckdb" in source

                        source = source.replace(
                            "data/tpch_sf01.duckdb", db
                        )

                        script = Path(tmp, filename)
                        script.write_text(
                            source, encoding="utf-8"
                        )

                        subprocess.run(
                            [sys.executable, str(script)],
                            check=True
                        )

            d = connect()

            try:
                # Three warm-up executions
                for _ in range(3):
                    d.execute_query(queries[system])

                # Ten measured executions
                for trial in range(1, 11):

                    start = time.perf_counter()

                    records = d.execute_query(
                        queries[system]
                    ).records

                    elapsed = (
                        time.perf_counter()-start
                    )*1000

                    actual = {
                        tuple(r[k] for k in keys):
                        (r["LineItems"], r["NetSales"])
                        for r in records
                    }

                    assert len(records) == len(expected)
                    assert actual.keys() == expected.keys()

                    assert all(
                        actual[k][0] == expected[k][0]
                        and abs(actual[k][1] -
                                expected[k][1]) <= 0.01
                        for k in expected
                    )

                    results.append({
                        "ScaleFactor": sf,
                        "SalesRecords": lines,
                        "System": system,
                        "Trial": trial,
                        "Time_ms": elapsed,
                        "CorrectKPIs": len(actual)
                    })

                pd.DataFrame(results).to_csv(
                    "results/tpch_scalability_raw.csv",
                    index=False
                )

            finally:
                d.close()

            docker("stop", "-t", "120", active)
            active = None

            print("Completed:", sf, system, flush=True)

finally:
    if active:
        subprocess.run(
            ["docker", "stop", "-t", "120", active],
            check=False
        )

    docker("start", original)

df = pd.DataFrame(results)

assert len(df) == 90

summary = df.groupby(
    ["ScaleFactor", "SalesRecords", "System"]
).Time_ms.agg(
    Runs="count",
    Median="median",
    Mean="mean",
    Std="std"
)

summary.to_csv(
    "results/tpch_scalability_summary.csv"
)

print("\nSCALABILITY RESULTS")
print(summary.round(3).to_string())