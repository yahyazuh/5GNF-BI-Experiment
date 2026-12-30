\# Economic Decision Impact and Transactional Consistency



This extension evaluates the economic decision implications

of graph metadata representation and the role of transactional

consistency in graph-based Business Intelligence systems.



\## Experimental Scope



The original experiments and results remain unchanged.



Three architectures are compared:



\- A: Inline Property Graph

\- B: 5GNF-Inspired Atomic Trait Graph

\- C: Dedicated Dimensional Graph



Datasets: Northwind and TPC-H-derived data (SF 0.1).



\## Additional Evaluations



\- Simulated constrained budget allocation and decision regret.

\- Sensitivity analysis across nine model configurations.

\- Alias reconciliation as a reporting-level control.

\- Complete atomic metadata updates.

\- Application-triggered and database-triggered rollback.

\- Successfully committed but incomplete business updates.

\- Paired statistical comparisons and Holm correction.



\## Economic Model



The model allocates 100,000 hypothetical budget units

using normalized historical sales as demand weights.



The objective is:



&#x20;   U(x) = sum(w\_i \* log(1 + x\_i / s))



subject to:



&#x20;   sum(x\_i) = 1

&#x20;   0 <= x\_i <= capacity



The primary configuration uses alpha = 1 and capacity = 0.40,

where s = alpha / number of decision groups.



Sensitivity analysis evaluates alpha values of 0.25, 1 and 4,

and capacity limits of 0.30, 0.40 and 0.50.



Decision regret is the relative utility loss compared with the

allocation obtained using correct metadata.



These outcomes are simulated and do not represent actual

financial losses or observed managerial decisions.



\## Reproduction Prerequisites



Use the original Python dependencies, source databases,

Neo4j 5.26.35 and Docker containers documented in the

main repository.



The original Northwind and TPC-H graph instances must

already have been constructed.



Execute from the project root in a separate working copy.

Preserve existing archived outputs before rerunning scripts.



\## Execution Sequence



| Script | Purpose |

|---|---|

| step77\_northwind\_decision\_inputs.py | Detailed KPI reconstruction |

| step78\_economic\_decision\_model.py | Economic decision simulation |

| step79\_northwind\_atomic.py | Northwind commit and rollback |

| step80\_committed\_partial.py | Northwind committed partial updates |

| step80\_tpch\_atomic.py | TPC-H transaction experiments |

| step81\_statistics.py | Statistical analysis |

| step81\_figures.py | Publication figures |

| step82\_final\_audit.py | Integrity verification |



Start the original Northwind container for Step 77.



```cmd

python extensions\\scripts\\step77\_northwind\_decision\_inputs.py

python extensions\\scripts\\step78\_economic\_decision\_model.py

```



For the transaction experiments, stop the original containers

and clone their data volumes using read-only source mounts.



```cmd

docker volume create dss\_bi\_northwind\_data

docker run --rm --user 0:0 --entrypoint /bin/cp -v neo4j\_bi\_data:/source:ro -v dss\_bi\_northwind\_data:/target neo4j:5.26.35 -a /source/. /target/



docker volume create dss\_bi\_tpch\_data

docker run --rm --user 0:0 --entrypoint /bin/cp -v neo4j\_tpch\_data:/source:ro -v dss\_bi\_tpch\_data:/target neo4j:5.26.35 -a /source/. /target/

```



Create these volumes only when they do not already exist.



Start the Northwind clone as `dss-neo4j-northwind`

and the TPC-H clone as `dss-neo4j-tpch`, using their

respective cloned volumes, original authentication settings,

and local Bolt port 7687. Run only one clone at a time.



Northwind:



```cmd

python extensions\\scripts\\step79\_northwind\_atomic.py commit

python extensions\\scripts\\step79\_northwind\_atomic.py rollback

python extensions\\scripts\\step80\_committed\_partial.py

```



TPC-H:



```cmd

python extensions\\scripts\\step80\_tpch\_atomic.py commit

python extensions\\scripts\\step80\_tpch\_atomic.py rollback

python extensions\\scripts\\step80\_tpch\_atomic.py partial

```



Final analysis:



```cmd

python extensions\\scripts\\step81\_statistics.py

python extensions\\scripts\\step81\_figures.py

python extensions\\scripts\\step82\_final\_audit.py

```



The final audit requires all original source files, including

the database files omitted from the public repository.



\## Principal Results



\- 333 original architecture-scenario combinations.

\- 477 primary economic evaluations.

\- 4,293 sensitivity evaluations.

\- 132 successful atomic commit tests.

\- 132 successful rollback validation tests.

\- 111 committed partial-update scenarios.

\- 23 of 23 final audit checks passed.



All 111 original experimental files retained their

recorded checksums.



\## Interpretation and Limitations



Correct atomic transactions preserved correctness across

all three architectures.



Incomplete business updates are distinct from ACID violations.

The partial-update budgets are illustrative physical

modification limits: 100 for Northwind and 1,000 for TPC-H.



Metadata centralization reduced renaming-related errors,

while explicit dependency representation was required for

efficient hierarchical reclassification.



Alias reconciliation eliminated renaming-related regret

in all three architectures under the tested reporting control.



Statistical tests are exploratory. Bootstrap ranges describe

target-level resampling, while economic sensitivity ranges

reflect model assumptions rather than confidence intervals.



The results do not establish universal superiority of 5GNF.



\## Results and Verification



\- `results/`: raw measurements, summaries and statistical tests.

\- `figures/`: publication figures in PDF and PNG format.

\- `scripts/`: experimental implementation.

\- `results/extension\_environment.txt`: software environment.

\- `results/extension\_file\_manifest.csv`: SHA-256 checksums.

\- `results/extension\_final\_audit.csv`: final validation checks.



The extension manifest records the 34 experimental files

generated before this documentation was added.

