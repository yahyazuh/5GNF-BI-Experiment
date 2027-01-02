import sys
import json
import shutil
import hashlib
import subprocess
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "repro/runs"

def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

if sys.argv[1] == "prepare":

    datasets = Path(sys.argv[2]).resolve()

    # Optional independently regenerated base results.
    base = (
        Path(sys.argv[3]).resolve()
        if len(sys.argv) > 3
        else ROOT / "results"
    )

    out = RUNS / datetime.now().strftime(
        "extension_run_%Y%m%d_%H%M%S_%f"
    )

    out.mkdir(parents=True, exist_ok=False)

    shutil.copytree(base, out / "results")
    shutil.copytree(datasets / "data", out / "data")
    shutil.copytree(
        ROOT / "extensions/scripts",
        out / "extensions/scripts"
    )

    (out / "extensions/results").mkdir()
    (out / "extensions/figures").mkdir()

    # Change only container identifiers in temporary copies.
    replacements = {
        "dss-neo4j-northwind": "repro-neo4j-northwind",
        "dss-neo4j-tpch": "repro-neo4j-tpch",
        "neo4j-bi": "repro-neo4j-northwind"
    }

    records = []

    for original in (ROOT / "extensions/scripts").glob("*.py"):
        staged = out / "extensions/scripts" / original.name

        code = original.read_text(encoding="utf-8-sig")

        for old, new in replacements.items():
            code = code.replace(old, new)

        if code != original.read_text(encoding="utf-8-sig"):
            staged.write_text(code, encoding="utf-8")

        records.append({
            "Script": original.name,
            "OriginalSHA256": sha256(original),
            "StagedSHA256": sha256(staged)
        })

    config = {
        "BaseResults": str(base),
        "DatasetRun": str(datasets),
        "ContainerReplacements": replacements,
        "Scripts": records
    }

    (out / "extension_run_config.json").write_text(
        json.dumps(config, indent=2), encoding="utf-8"
    )

    print("Extension workspace:", out)

elif sys.argv[1] == "run":

    out = Path(sys.argv[2]).resolve()
    task = sys.argv[3]

    if not out.is_relative_to(RUNS.resolve()):
        raise RuntimeError("Unsafe workspace")

    if not (out / "extension_run_config.json").is_file():
        raise RuntimeError("Invalid extension workspace")

    tasks = {
        "northwind_inputs": (
            "step77_northwind_decision_inputs.py", [], "northwind"
        ),
        "economic": (
            "step78_economic_decision_model.py", [], None
        ),
        "northwind_commit": (
            "step79_northwind_atomic.py", ["commit"], "northwind"
        ),
        "northwind_rollback": (
            "step79_northwind_atomic.py", ["rollback"], "northwind"
        ),
        "northwind_partial": (
            "step80_committed_partial.py", [], "northwind"
        ),
        "tpch_commit": (
            "step80_tpch_atomic.py", ["commit"], "tpch"
        ),
        "tpch_rollback": (
            "step80_tpch_atomic.py", ["rollback"], "tpch"
        ),
        "tpch_partial": (
            "step80_tpch_atomic.py", ["partial"], "tpch"
        ),
        "statistics": (
            "step81_statistics.py", [], None
        ),
        "figures": (
            "step81_figures.py", [], None
        )
    }

    script, args, dataset = tasks[task]

    if dataset:
        container = f"repro-neo4j-{dataset}"
        volume = f"repro_bi_{dataset}_data"

        info = json.loads(subprocess.check_output(
            ["docker", "inspect", container]
        ))[0]

        if not info["State"]["Running"] or not any(
            m.get("Name") == volume
            and m["Destination"] == "/data"
            for m in info["Mounts"]
        ):
            raise RuntimeError("Incorrect reconstruction database")

        ports = info["NetworkSettings"]["Ports"]["7687/tcp"]

        if not any(p["HostPort"] == "7687" for p in ports):
            raise RuntimeError("Incorrect Bolt port")

    subprocess.run(
        [
            sys.executable,
            str(out / "extensions/scripts" / script),
            *args
        ],
        cwd=out,
        check=True
    )

    print("Task completed:", task)

else:
    raise RuntimeError("Use prepare or run")