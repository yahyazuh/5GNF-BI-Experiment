import sys
import shutil
import subprocess
from pathlib import Path
from datetime import datetime
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "repro/runs" / datetime.now().strftime(
    "archive_recalculation_%Y%m%d_%H%M%S_%f"
)

OUT.mkdir(parents=True, exist_ok=False)

original_outputs = [
    "query_performance_statistics.csv",
    "cross_entity_performance_statistics.csv",
    "tpch_decision_reliability_raw.csv",
    "tpch_decision_reliability_summary.csv",
    "tpch_break_even.csv",
    "tpch_break_even_sensitivity.csv"
]

extension_outputs = [
    "economic_decision_raw.csv",
    "economic_decision_allocations.csv",
    "economic_decision_primary_summary.csv",
    "economic_decision_sensitivity_summary.csv",
    "extension_statistical_comparisons.csv",
    "economic_sensitivity_ranges.csv"
]

# Copy archived inputs, excluding outputs to be recalculated.
shutil.copytree(
    ROOT / "results",
    OUT / "results",
    ignore=shutil.ignore_patterns(*original_outputs)
)

shutil.copytree(
    ROOT / "extensions/results",
    OUT / "extensions/results",
    ignore=shutil.ignore_patterns(
        *extension_outputs,
        "extension_final_audit.csv",
        "extension_file_manifest.csv",
        "extension_environment.txt"
    )
)

(OUT / "extensions/figures").mkdir()

scripts = [
    "scripts/step29_statistical_analysis.py",
    "scripts/step47_cross_entity_statistics.py",
    "scripts/step67_tpch_decisions.py",
    "scripts/step73_break_even.py",
    "scripts/step75_break_even_sensitivity.py",
    "extensions/scripts/step78_economic_decision_model.py",
    "extensions/scripts/step81_statistics.py",
    "extensions/scripts/step81_figures.py"
]

for script in scripts:
    print("Recalculating:", script, flush=True)

    subprocess.run(
        [sys.executable, str(ROOT / script)],
        cwd=OUT,
        check=True
    )

checks = []

for folder, filenames in [
    ("results", original_outputs),
    ("extensions/results", extension_outputs)
]:
    for filename in filenames:
        expected = pd.read_csv(ROOT / folder / filename)
        actual = pd.read_csv(OUT / folder / filename)

        pd.testing.assert_frame_equal(
            expected, actual,
            check_dtype=False,
            check_exact=False,
            rtol=1e-10,
            atol=1e-8
        )

        for col in ["P_Value", "Adjusted_P"]:
            if col in expected:
                if not (
                    (expected[col] - actual[col]).abs()
                    <= 1e-12
                ).all():
                    raise RuntimeError(
                        f"P-value mismatch: {filename}"
                    )

        checks.append({
            "File": f"{folder}/{filename}",
            "Rows": len(actual),
            "Status": "MATCH"
        })

        print(filename, "MATCH")

pd.DataFrame(checks).to_csv(
    OUT / "recalculation_validation.csv",
    index=False
)

print("Tables matched:", len(checks))
print("Archive recalculation: PASSED")
print("Output:", OUT)