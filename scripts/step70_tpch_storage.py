import os
import sys
import time
import uuid
import subprocess
import pandas as pd
from neo4j import GraphDatabase

original = "neo4j-bi-tpch"

def docker(*args):
    return subprocess.check_output(
        ["docker", *args], text=True
    ).strip()

image = docker("inspect", "-f", "{{.Image}}", original)

assert docker(
    "inspect", "-f", "{{.State.Running}}", original
) == "true"

env = os.environ.copy()
env["NEO4J_AUTH"] = "neo4j/" + env["NEO4J_PASSWORD"]

scripts = {
    "A": [
        "step54_tpch_system_a.py",
        "step55_tpch_sales_a.py"
    ],
    "B": [
        "step57_tpch_system_b.py",
        "step58_tpch_sales_b.py"
    ],
    "C": [
        "step61_tpch_system_c.py",
        "step62_tpch_sales_c.py"
    ]
}

for files in scripts.values():
    for file in files:
        assert os.path.isfile("scripts/" + file), file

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
run_id = uuid.uuid4().hex[:8]
active = None

docker("stop", "-t", "120", original)

try:
    for system, files in scripts.items():

        name = f"bi-storage-{system.lower()}-{run_id}"
        volume = name + "-data"

        print("\nBuilding System", system, flush=True)

        subprocess.run([
            "docker", "run", "-d",
            "--name", name,
            "-p", "127.0.0.1:7687:7687",
            "-v", volume + ":/data",
            "-e", "NEO4J_AUTH",
            image
        ], env=env, check=True)

        active = name

        connect().close()

        for file in files:
            subprocess.run(
                [sys.executable, "scripts/" + file],
                check=True
            )

        d = connect()

        nodes = d.execute_query(
            "MATCH (n) RETURN count(n) AS n"
        ).records[0]["n"]

        edges = d.execute_query(
            "MATCH ()-[r]->() RETURN count(r) AS n"
        ).records[0]["n"]

        d.close()

        assert nodes == (
            765572 if system == "A" else 765593
        )

        assert edges == (
            750572 if system == "A" else 2116716
        )

        docker("stop", "-t", "120", name)
        active = None

        output = docker(
            "run", "--rm",
            "--volumes-from", name + ":ro",
            "--user", "0",
            "--entrypoint", "/bin/bash",
            image,
            "-c",
            "du -sb /data/databases/neo4j && "
            "du -sB1 /data/databases/neo4j && "
            "du -sb /data/transactions/neo4j"
        )

        sizes = [
            int(line.split()[0])
            for line in output.splitlines()
        ]

        results.append({
            "System": system,
            "Nodes": nodes,
            "Relationships": edges,
            "StoreBytes": sizes[0],
            "AllocatedBytes": sizes[1],
            "TransactionLogBytes": sizes[2],
            "StoreMiB": sizes[0] / 1048576,
            "Container": name,
            "Volume": volume
        })

        pd.DataFrame(results).to_csv(
            "results/tpch_storage_comparison.csv",
            index=False
        )

        print("Storage measured:", system, flush=True)

finally:
    if active:
        docker("stop", "-t", "120", active)

    docker("start", original)

df = pd.DataFrame(results)

print("\nSTORAGE RESULTS")
print(df.to_string(index=False))