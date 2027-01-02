# 5GNF-BI-Experiment



## Overview



This repository contains experimental materials for evaluating 5GNF-inspired metadata representation in graph-based Business Intelligence (BI) systems.



The study compares three architectures:



- System A: Inline Property Graph

- System B: 5GNF-Inspired Atomic Trait Graph

- System C: Dedicated Dimensional Graph



## Datasets



- Northwind: 16,282 orders and 609,283 order line items.

- TPC-H: Scale factors 0.01, 0.1 and 0.2, generated using DuckDB.



The evaluation uses study-specific analytical workloads rather than the official TPC-H benchmark protocol.



## Experimental Scope



- Metadata redundancy and information preservation

- KPI accuracy and decision reliability

- Metadata maintenance and schema adaptability

- Query performance, storage and scalability

- Maintenance-query trade-offs



## Experimental Environment



- Windows 11

- Python 3.12.0

- Neo4j 5.26.35 Community Edition

- Docker Desktop 4.50.0

- DuckDB 2.0.1

- SQLite



## Repository Structure



- `scripts/` - Experimental Python scripts.

- `results/` - Raw measurements, validation outputs, statistical analyses and integrity verification.

- `requirements.txt` - Python dependencies.

- `requirements_tpch.txt` - Dependencies for the TPC-H experiments.



## Data Sources



- Northwind: https://github.com/jpwhite3/northwind-SQLite3

- TPC-H: https://www.tpc.org/tpch/

- DuckDB TPC-H extension: https://duckdb.org/docs/stable/core_extensions/tpch



Source database files are not included in this repository.



## Reproducibility

Experimental scripts, raw measurements, statistical
analyses, and validation evidence are provided.

Database reconstruction and execution instructions
are available in [REPRODUCIBILITY.md](REPRODUCIBILITY.md).

Independent validation results are available in
[Validation Evidence](repro/evidence/).

Original performance and transaction measurements
are archived; these experiments have not all been
independently rerun from scratch.


The implementation evaluates a 5GNF-inspired atomic
trait architecture within the selected metadata scope.
Full formal conformance to 5GNF is not claimed.




## Related Publication



Sa'd, Y., Angles, R., & Merunka, V. (2026). A Fifth Graph Normal Form for Property Graph Schemas. IEEE Access.



https://doi.org/10.1109/ACCESS.2026.3759700



## Repository Status

Experimental evaluation completed. This repository
contains the experimental scripts, raw results,
statistical analyses, and integrity verification
materials associated with the study.




## Extended Experimental Evaluation

See [Extended Experiment Documentation](extensions/README.md) for economic decision impact, transaction consistency, rollback tests, statistical analysis, and reproducibility instructions.


## Reproducibility Recovery

See [Reproducibility Instructions](REPRODUCIBILITY.md) for database reconstruction, independent validation, rerunnable workflows, and [validation evidence](repro/evidence/).
