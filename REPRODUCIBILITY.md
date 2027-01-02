# Reproducibility Instructions

This repository supports the study "The Impact of Metadata
Representation on Decision Reliability, Maintainability,
and Performance in Graph-Based Business Intelligence Systems."

The original experimental scripts and measurements are preserved.
The `repro/` directory provides reconstructed database preparation,
independent validation, repeatable execution workspaces, and
reproducibility evidence.

## 1. Software environment

- Windows 11
- Python 3.12.0
- Neo4j Community Edition 5.26.35
- Docker Desktop 4.50.0
- DuckDB 2.0.1
- SQLite

Install dependencies:

```cmd
py -3.12 -m venv bi_env
bi_env\Scripts\activate
python -m pip install -r requirements_tpch.txt
```

The original environment is documented in
`results/final_environment.txt` and
`extensions/results/extension_environment.txt`.

## 2. Dataset preparation

Sources:

- Northwind: https://github.com/jpwhite3/northwind-SQLite3
- TPC-H: https://www.tpc.org/tpch/
- DuckDB: https://duckdb.org/docs/stable/core_extensions/tpch

Run:

```cmd
python repro/step05_prepare_datasets.py
```

Record the generated dataset directory as `DATASET_RUN`.

Northwind is verified against the original SHA-256 checksum:

`2f4f5c68dfcd33ba27373eae48c7a4869800c68095ee0f9f0da494f83382a877`

TPC-H is generated using DuckDB 2.0.1.

| Dataset | Orders | Sales records |
|---|---:|---:|
| Northwind | 16,282 | 609,283 |
| TPC-H SF 0.01 | 15,000 | 60,175 |
| TPC-H SF 0.1 | 150,000 | 600,572 |
| TPC-H SF 0.2 | 300,000 | 1,199,969 |

The regenerated DuckDB files are validated logically rather
than assumed to be byte-identical to the historical databases.
The analytical workloads are study-specific and do not constitute
an official TPC-H benchmark.

## 3. Database preparation

Use fresh Docker containers and dedicated storage volumes.
Do not reuse or delete the original experimental databases.

The expected reconstruction containers and volumes are:

| Container | Volume |
|---|---|
| repro-neo4j-northwind | repro_bi_northwind_data |
| repro-neo4j-tpch | repro_bi_tpch_data |

On a clean installation, set a local password:

```cmd
set "NEO4J_PASSWORD=YOUR_LOCAL_PASSWORD"
set "NEO4J_AUTH=neo4j/%NEO4J_PASSWORD%"
```

Create the Northwind instance only if the container and volume
names are unused:

```cmd
docker run -d --name repro-neo4j-northwind -p 127.0.0.1:7474:7474 -p 127.0.0.1:7687:7687 -e NEO4J_AUTH -v repro_bi_northwind_data:/data neo4j:5.26.35
```

Wait until Neo4j reports that it has started.

Copy the verified Northwind source from the generated dataset
directory into `data/northwind.db` if it is not already present.

Execute:

```cmd
python repro/step01_northwind_build.py
python repro/step02_northwind_validate.py
python repro/step03_northwind_regional_kpi.py
```

The construction script was recovered from the original graph
structures, constraints, source identifiers and experimental
queries. The original insertion sequence and batch size were
not fully recorded. The reconstructed import uses batches of
5,000 records.

Stop Northwind and create the TPC-H instance using the same
Neo4j version and authentication settings:

```cmd
docker stop -t 120 repro-neo4j-northwind
docker run -d --name repro-neo4j-tpch -p 127.0.0.1:7474:7474 -p 127.0.0.1:7687:7687 -e NEO4J_AUTH -v repro_bi_tpch_data:/data neo4j:5.26.35
```

After startup, run:

```cmd
python repro/step06_tpch_reconstruction.py DATASET_RUN
```

Replace `DATASET_RUN` with the actual dataset directory.

Only one reconstruction container should use port 7687 at a time.

## 4. Original experimental workflow

Prepare an isolated execution workspace:

```cmd
python repro/step11_original_runner.py prepare
```

Record the generated directory as `WORKFLOW_RUN`.

Start the reconstructed Northwind instance before executing
the Northwind experiments.

Run each step separately:

```cmd
python repro/step11_original_runner.py run WORKFLOW_RUN 21
```

Replace the workspace path and step number as appropriate.

Execute the original scripts in the following sequence:

| Dataset | Steps |
|---|---|
| Northwind | 21, 22, 27, 28, 29, 30, 31, 33, 34 |
| Northwind cross-entity | 39, 40, 41, 42, 43, 44, 45, 46, 47 |
| TPC-H | 66, 67, 68, 69, 70, 71, 72, 73, 75 |

Switch to the reconstructed TPC-H instance before its sequence.
The storage and scalability scripts create isolated containers.

For independent cross-entity construction and KPI validation,
execute Step 04 while Northwind is running:

```cmd
python repro/step04_northwind_cross_entity.py
```

For the original benchmark sequence, complete the initial regional
experiments before introducing the cross-entity structures.

The runner changes only Docker identifiers in temporary script
copies. The archived scripts remain unchanged. Timing results
obtained in new executions must be treated as new measurements.

## 5. Additional experiments

Prepare a separate extension workspace:

```cmd
python repro/step08_extension_runner.py prepare DATASET_RUN
```

By default, this uses archived base-experiment results.
For a completely fresh workflow, supply the independently
generated base results directory as the third argument.

Record the generated directory as `EXTENSION_RUN`.

Execute each task separately:

```cmd
python repro/step08_extension_runner.py run EXTENSION_RUN northwind_inputs
```

Additional task order:

1. northwind_inputs
2. economic
3. northwind_commit
4. northwind_rollback
5. northwind_partial
6. tpch_commit
7. tpch_rollback
8. tpch_partial
9. statistics
10. figures

Use the appropriate reconstructed database for each live task.
The economic model, statistical analysis, and figure generation
do not require a running database.

The original output protection is preserved. To repeat an
experiment, prepare a new workspace rather than deleting findings
from an existing run.

## 6. Recalculation and audits

To independently recalculate results from archived measurements:

```cmd
python repro/step07_recalculate.py
python repro/step10_verify_statistics.py
```

To verify archive integrity:

```cmd
python repro/step09_audit.py archive
```

Missing historical source database files are reported as
NOT_AVAILABLE rather than incorrectly reported as verified.

To verify newly generated reproduction evidence:

```cmd
python repro/step09_audit.py reproduction
```

The original Steps 74 and 82 document the historical audits.
The new audits distinguish archive integrity from fresh execution
and recalculation evidence.

## 7. Reproducibility assessment

Recovery validation was conducted on Windows using the original
Python and Neo4j versions.

| Validation | Result |
|---|---|
| Original archive integrity | 145/145 |
| Northwind record reconstruction | Zero mismatches |
| Northwind regional graph KPI groups | 27/27 |
| Northwind cross-entity graph KPI groups | 1,008/1,008 |
| TPC-H graph KPI groups | 2,100/2,100 |
| TPC-H B and C reconstruction | Zero mismatches |
| Northwind historical update scenarios | 270/270 |
| Economic primary evaluations | 477 |
| Economic sensitivity evaluations | 4,293 |
| Recalculated result tables | 12/12 |
| Statistical comparisons | 48/48 |
| Reproduction-evidence audit | 18/18 |

The Northwind SQL reference results and TPC-H reference results
matched their original archived counterparts. Original Step 21
was also independently rerun and matched.

The original query comparisons use Bonferroni correction.
Additional comparisons use Holm correction separately within
each statistical test family.

Validation evidence is available in `repro/evidence/`.

The complete new execution sequence has not yet been rerun
end-to-end. Fresh performance, storage, scalability, committed
transaction, rollback, and TPC-H incomplete-update experiments
remain outside the independent recovery validation scope.

Their original archived observations remain unchanged.
Recalculation of archived measurements is not equivalent to
independent reexecution of the underlying experiments.

## 8. Preservation of results

All new execution outputs are written under `repro/runs/`.
These temporary directories and source database binaries are
excluded from version control.

The original experimental design, archived scripts, measurements,
and scientific findings have not been replaced.