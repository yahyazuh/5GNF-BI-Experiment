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
RUNS = ROOT / "repro/runs"

NW_STEPS = [21, 22, 27, 28, 29, 30, 31, 33, 34,
            39, 40, 41, 42, 43, 44, 45, 46, 47]

TPCH_STEPS = [66, 67, 68, 69, 70, 71, 72, 73, 75]

if sys.argv[1] == "prepare":

    datasets = sorted(RUNS.glob("dataset_preparation_*"))[-1]
    regional = sorted(RUNS.glob("northwind_kpi_*"))[-1]
    tpch = sorted(RUNS.glob("tpch_reconstruction_*"))[-1]

    out = RUNS / datetime.now().strftime(
        "original_workflow_%Y%m%d_%H%M%S_%f"
    )

    out.mkdir(parents=True, exist_ok=False)

    shutil.copytree(datasets / "data", out / "data")
    shutil.copytree(ROOT / "scripts", out / "scripts")
    (out / "results").mkdir()

    # Copy independently generated baseline KPI files.
    for pattern in [
        "kpi_reference_regional_sales.csv",
        "kpi_system_?.csv"
    ]:
        for path in regional.glob(pattern):
            shutil.copy2(path, out / "results")

    for path in (tpch / "results").glob("tpch_*.csv"):
        shutil.copy2(path, out / "results")

    # Independent cross-entity reference.
    with sqlite3.connect(
        (out / "data/northwind.db").as_uri() + "?mode=ro",
        uri=True
    ) as con:
        reference = pd.read_sql_query("""
            SELECT TRIM(o.ShipCountry) AS ShipCountry,
                   TRIM(s.Country) AS SupplierCountry,
                   COUNT(*) AS LineItems,
                   SUM(l.Quantity*l.UnitPrice*
                       (1.0-l.Discount)) AS NetSales
            FROM Orders o
            JOIN [Order Details] l ON o.OrderID=l.OrderID
            JOIN Products p ON l.ProductID=p.ProductID
            JOIN Suppliers s ON p.SupplierID=s.SupplierID
            GROUP BY TRIM(o.ShipCountry), TRIM(s.Country)
            ORDER BY ShipCountry, SupplierCountry
        """, con)

    reference.to_csv(
        out / "results/kpi_reference_cross_entity.csv",
        index=False
    )

    # Isolate all Docker container identifiers.
    for path in (out / "scripts").glob("*.py"):
        code = path.read_text(encoding="utf-8-sig")
        changed = code.replace(
            "neo4j-bi-tpch", "repro-neo4j-tpch"
        ).replace(
            "neo4j-bi", "repro-neo4j-northwind"
        ).replace(
            "bi-storage-", "repro-bi-storage-"
        ).replace(
            "bi-scale-", "repro-bi-scale-"
        )

        if changed != code:
            path.write_text(changed, encoding="utf-8")

    (out / "workflow.json").write_text(
        json.dumps({
            "DatasetRun": str(datasets),
            "RegionalRun": str(regional),
            "TPCHRun": str(tpch),
            "Completed": []
        }, indent=2),
        encoding="utf-8"
    )

    print("Original workflow workspace:", out)

elif sys.argv[1] == "run":

    out = Path(sys.argv[2]).resolve()
    step = int(sys.argv[3])

    if not out.is_relative_to(RUNS.resolve()):
        raise RuntimeError("Unsafe workspace")

    journal = out / "workflow.json"
    config = json.loads(journal.read_text(encoding="utf-8"))

    if step not in NW_STEPS + TPCH_STEPS:
        raise RuntimeError("Unsupported step")

    if step in config["Completed"]:
        raise RuntimeError("Step already executed in this workspace")

    sequence = NW_STEPS if step in NW_STEPS else TPCH_STEPS
    position = sequence.index(step)

    if not all(
        s in config["Completed"]
        for s in sequence[:position]
    ):
        raise RuntimeError("Earlier workflow steps are missing")

    dataset = "northwind" if step in NW_STEPS else "tpch"
    container = f"repro-neo4j-{dataset}"

    info = json.loads(subprocess.check_output(
        ["docker", "inspect", container]
    ))[0]

    if not info["State"]["Running"] or not any(
        m.get("Name") == f"repro_bi_{dataset}_data"
        and m["Destination"] == "/data"
        for m in info["Mounts"]
    ):
        raise RuntimeError("Incorrect reconstruction database")

    if step in [71, 72]:
        storage = pd.read_csv(
            out / "results/tpch_storage_comparison.csv"
        )
        if not storage.Container.str.startswith(
            "repro-bi-storage-"
        ).all():
            raise RuntimeError("Unsafe storage containers")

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

    script = next(
        (out / "scripts").glob(f"step{step:02d}_*.py")
    )

    subprocess.run(
        [sys.executable, str(script)],
        cwd=out, env=env, check=True
    )

    config["Completed"].append(step)

    journal.write_text(
        json.dumps(config, indent=2), encoding="utf-8"
    )

    print("Completed step:", step)

else:
    raise RuntimeError("Use prepare or run")