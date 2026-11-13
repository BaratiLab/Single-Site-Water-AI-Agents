---
title: Autonomous Discovery and Optimization of a Single Site Water Potential
subtitle: Project description and 16 week research plan
date: 2026-11-13
status: Working research plan
---

# Autonomous Discovery and Optimization of a Single Site Water Potential

Project description and 16 week research plan

| Document status | Prepared for | Date |
| --- | --- | --- |
| Working research plan | Research team and principal investigator | 13 November 2026 |

Purpose

This document defines a reproducible program for improving, testing, and reporting a compact electrostatics free single site water potential. It converts the current exploratory result into a controlled research workflow with explicit scientific hypotheses, acceptance gates, provenance, independent validation, and comparisons against established coarse grained models and nonagentic optimization methods.

Status of evidence

*All current model values in this document are provisional results from the prior fitting and validation round. They have not yet been independently reproduced or established as publication quality measurements. All future thresholds are planning targets until the research team freezes the protocol.*

## Document guide

This plan is designed to support a first author paper and a reusable research pipeline. The near term decision is whether the baseline is numerically trustworthy. Only after that gate passes should additional swarm runs begin.

### Table of contents

- [Executive summary](#executive-summary)
- [Project context and current baseline](#project-context-and-current-baseline)
- [Research objectives and hypotheses](#research-objectives-and-hypotheses)
- [Scientific contribution and novelty](#scientific-contribution-and-novelty)
- [End to end agent swarm workflow](#end-to-end-agent-swarm-workflow)
- [Two level optimization strategy](#two-level-optimization-strategy)
- [Numerical and physical correctness checks](#numerical-and-physical-correctness-checks)
- [Multi objective acceptance criteria](#multi-objective-acceptance-criteria)
- [Reproducibility and provenance architecture](#reproducibility-and-provenance-architecture)
- [Three tier molecular dynamics evaluation](#three-tier-molecular-dynamics-evaluation)
- [Training development and blind test splits](#training-development-and-blind-test-splits)
- [Validation properties targets and limitations](#validation-properties-targets-and-limitations)
- [Benchmark and ablation plan](#benchmark-and-ablation-plan)
- [Work packages](#work-packages)
- [Tentative 16 week timeline](#tentative-16-week-timeline)
- [Deliverables](#deliverables)
- [Risks and mitigations](#risks-and-mitigations)
- [Immediate next steps](#immediate-next-steps)
- [Computational resource estimate](#computational-resource-estimate)
- [Reference framework](#reference-framework)

### Reading conventions

| Label | Meaning |
| --- | --- |
| Provisional baseline | Reported in the prior exploratory round; requires clean reproduction, uncertainty analysis, and independent verification. |
| Initial acceptance gate | Proposed minimum criterion for selection; the team must freeze the value and protocol before optimization. |
| Aspirational target | Stretch objective that is not required for the minimum publishable model unless promoted before the protocol is frozen. |
| Reference value | Value from IAPWS, experiment, or a documented benchmark; conditions and uncertainty must accompany it. |

## Executive summary

The project will develop and validate a compact single site water potential while testing whether an agent swarm can improve scientific model development under a fixed, auditable protocol. The present candidate is encouraging at the ambient liquid state, but it is not ready for a publication claim. Its density and compressibility are close to reference values, whereas thermal expansion is substantially underestimated, fixed density pressure is inconsistent with the target, and no speed advantage over native mW has been established.

The recommended workflow separates functional form discovery from coefficient optimization. Specialist agents may propose bounded changes and diagnose failures, but deterministic code performs simulation, analysis, acceptance, and recordkeeping. Candidates move through fast screening, calibration, and final validation. Mandatory properties must pass individual uncertainty aware thresholds; strong performance on one property cannot compensate for failure on another.

The first two weeks focus on reproducing and auditing Baseline v0. The remaining program builds the optimization engine, executes controlled search, freezes a finalist, opens a blind test set once, and completes benchmarks and ablations. A publishable contribution would combine a defensible potential with evidence that the workflow improves discovery efficiency, interpretability, or reproducibility relative to matched conventional searches. The project will not claim universal water accuracy or physical dielectric response from an orientation free model.

## Project context and current baseline

### Research context

A single site model replaces each water molecule with one interaction site and represents tetrahedral organization through short range many body terms. This reduction enables simulations at scales that are difficult for atomistic water models, but it removes explicit molecular orientation, hydrogen atoms, electrostatics, and molecular polarization. The research question is therefore not whether the model can reproduce every property of water. It is whether a compact and interpretable potential can reproduce a declared domain of thermodynamic, structural, transport, and phase behavior with known limitations and demonstrable computational value.

### Provisional Baseline v0

| Property | Provisional candidate | Reference or comparator | Current interpretation |
| --- | --- | --- | --- |
| Density | 0.99542 g cm⁻³ | 0.99705 g cm⁻³ | Promising preliminary fit; about 0.16 percent low. |
| Isothermal compressibility | 4.435 × 10⁻⁵ bar⁻¹ | 4.525 × 10⁻⁵ bar⁻¹ | Promising preliminary fit; about 2.0 percent low. |
| Thermal expansion | 1.366 × 10⁻⁴ K⁻¹ | 2.573 × 10⁻⁴ K⁻¹ | Material deficiency; approximately 47 percent low. |
| Pressure at central fixed density | Approximately 183 bar | Approximately 1 bar | Unresolved and outside the proposed gate. |
| Global equation of state pressure estimate | Approximately 66 bar | Approximately 1 bar | Inconsistent with direct central state sampling; source of discrepancy unknown. |
| Liquid RDF RMS error | 0.12371 | 0.13182 for mW | Slightly better under the prior metric; requires identical protocol and independent reproduction. |
| Production benchmark | 8.29 s per 10 ps | 7.59 s per 10 ps for native mW | No demonstrated speed advantage in the prior benchmark. |

*Baseline conditions, system sizes, trajectory lengths, replicate counts, software versions, hardware, and uncertainty estimates must be recovered and recorded before these values are used in a manuscript.*

### Known deficiencies and open questions

- Pressure consistency is unresolved. The direct fixed density result and the global equation of state estimate disagree substantially, which may reflect sampling, analysis, fitting, or energy force virial inconsistency.

- Thermal expansion is poorly reproduced even though density and compressibility are close to their references. The candidate may be overfit to a narrow ambient state.

- Property tradeoffs are not controlled. Sequential single property tuning can improve one metric while degrading another.

- The current RDF comparison is not yet a blind or independently reproduced benchmark.

- The implementation has not shown a speed advantage over native mW under a matched benchmark.

- Phase behavior, transfer across state points, transport, finite size effects, and uncertainty have not yet received publication quality validation.

- The added value of the agent swarm over conventional optimization has not yet been isolated by matched controls and ablations.

## Research objectives and hypotheses

| Objective | Working hypothesis | Evidence required |
| --- | --- | --- |
| O1 Establish a trusted baseline | The current pressure discrepancy can be localized through force, virial, cutoff, ensemble, and sampling audits. | Independent numerical checks, clean environment reproduction, replicated state point estimates, and a documented disposition for each discrepancy. |
| O2 Improve a bounded property set | A compact short range functional family can meet all mandatory ambient and near ambient gates without excessive complexity. | A frozen finalist that passes every mandatory gate with uncertainty and does not rely on compensating errors in the aggregate score. |
| O3 Test functional form discovery | Agent proposed structural changes can find useful tradeoffs that coefficient optimization within the starting form misses. | Matched budget comparison against coefficient only optimization and other nonagentic searches across independent search seeds. |
| O4 Demonstrate transfer and limitations | A model selected on a restricted training set will retain useful accuracy at withheld liquid states and selected phase or transport tests. | One time blind evaluation, preregistered metrics, failure reporting, and sensitivity to system size and protocol. |
| O5 Deliver reproducible science | An immutable experiment graph and deterministic evaluator will make every reported result traceable and rerunnable. | Versioned code and environments, content hashes, raw outputs, analysis recipes, and one command reproduction of manuscript figures. |

## Scientific contribution and novelty

### Position relative to mW and ML BOP

mW established that a short range monatomic potential with a tetrahedral angular term can reproduce important structural, thermodynamic, and phase behavior at very low cost relative to atomistic models. ML BOP and related models later demonstrated multilevel evolutionary fitting of coarse grained bond order forms against energetics, experiments, and temperature dependent molecular dynamics properties. These precedents mean that neither monatomic water, tetrahedral short range interactions, nor automated property based optimization is novel by itself.

| Dimension | mW | ML BOP | Proposed project claim |
| --- | --- | --- | --- |
| Representation | Single site, short range, tetrahedral many body potential | Single site coarse grained bond order family, including machine learned variants | Compact single site family with controlled and interpretable changes |
| Development strategy | Hand designed and parametrized physical form | Multilevel evolutionary strategy using MD informed properties | Agent proposed hypotheses plus conventional numerical optimization under fixed gates |
| Primary precedent | Efficient water like anomalies and phase behavior | Automated multilevel fitting with broad structural and thermodynamic targets | Auditable closed loop discovery with failure memory, held out tests, and uncertainty aware acceptance |
| Required comparison | Matched accuracy and runtime protocol | Compatible published properties and method level comparison | Matched compute budgets against nonagentic baselines and coefficient only ablation |

### Defensible novelty statement

The strongest potential contribution is a reproducible methodology for agent assisted physical model discovery, demonstrated on a demanding water potential. The claim becomes credible only if the study shows at least one of the following under matched conditions: better discovery efficiency, a better accuracy complexity tradeoff, a useful functional form change that conventional coefficient tuning does not find, stronger provenance and failure analysis, or improved transfer to withheld states. If none is demonstrated, the paper should present the result as a carefully validated potential and negative or neutral comparison of agentic search rather than imply superiority.

## End to end agent swarm workflow

| Stage | Deterministic system | Agent contribution | Decision artifact |
| --- | --- | --- | --- |
| 1 Target specification | Loads fixed references, tolerances, splits, budgets, and forbidden information | Suggests candidate hypotheses before freeze; cannot change targets during a run | Versioned protocol manifest |
| 2 Candidate proposal | Validates schema and constructs immutable candidate ID | Functional form agent proposes bounded term or topology changes | Candidate specification and parent link |
| 3 Numerical screening | Checks dimensions, invariance, continuity, gradients, virial, stability, and cost | Numerical specialist interprets failures and proposes next tests | Pass or fail record with diagnostics |
| 4 Molecular dynamics | Executes approved inputs and seeds in a fixed environment | Controller allocates budget among eligible candidates | Raw outputs, checkpoints, logs, and hashes |
| 5 Property analysis | Computes observables and uncertainty from raw outputs | Property specialists diagnose tradeoffs without editing results | Signed metric record and convergence report |
| 6 Selection | Applies hard constraints and updates the Pareto front | Agents propose follow up experiments using training and development evidence only | Selection event with rationale |
| 7 Freeze and validate | Locks finalist and opens the blind test once | Validation agent challenges the interpretation | Final model card and blind test report |

### Swarm roles and boundaries

| Role | Primary responsibility | Prohibited action |
| --- | --- | --- |
| Thermodynamics specialist | Density, fixed density pressure, compressibility, expansion, and equation of state diagnosis | Changing reference values, tolerances, or ensemble definitions after seeing results |
| Structure specialist | RDF, angular distributions, coordination, tetrahedral order, and state transfer | Selecting only favorable ranges or normalizations |
| Functional form specialist | Interpretable bounded additions, deletions, and envelope changes | Submitting arbitrary unsafe code or unbounded expressions |
| Numerical optimization specialist | Coefficient optimization, acquisition, local refinement, and Pareto maintenance | Bypassing feasibility checks or spending beyond the fixed budget |
| Validation specialist | Convergence, uncertainty, leakage, and claim challenge | Using blind test results to tune or select a replacement candidate |
| Performance specialist | Runtime, scaling, memory, and implementation complexity | Comparing unmatched hardware, compiler, precision, or output settings |
| Controller | Budget allocation, queueing, stop rules, and recovery | Editing metrics or suppressing failed jobs |

## Two level optimization strategy

### Inner loop coefficient optimization

For a fixed expression, conventional numerical methods search coefficient space. Candidate methods include CMA ES for rugged continuous spaces, Bayesian optimization when evaluations are expensive and dimensionality is moderate, and local derivative free refinement around promising points. The inner loop uses only the training split and may promote candidates to development validation according to the fixed budget policy.

### Outer loop functional form discovery

The outer loop changes the search space only when diagnostics support a hypothesis. Allowed changes can include polynomial or spline order, the repulsive core and attractive well, smooth second shell corrections, angular weighting, bounded coordination dependence, smooth cutoff design, and deletion of ineffective terms. Each proposal must state the predicted property effect, added parameter count, computational cost, and a falsifying test.

| Control | Rule |
| --- | --- |
| Complexity budget | Set maximum term count, coefficient count, neighbor operations, and allowable cutoff before search begins. |
| Hierarchy | Search coefficients within a form before escalating to a more complex form unless a numerical or physical failure justifies early escalation. |
| Promotion | Promote only candidates that pass hard feasibility checks and improve or expand the uncertainty aware Pareto front. |
| Stopping | Stop on acceptance, compute budget exhaustion, or preregistered stagnation across a fixed number of accepted evaluations. |
| Rollback | Retain every parent and child; a failed change never overwrites the last valid candidate. |

## Numerical and physical correctness checks

| Check | Method | Pass condition before calibration |
| --- | --- | --- |
| Units and invariance | Static expression inspection and randomized transforms | Correct dimensions; translation, rotation, and permutation invariance within numerical tolerance |
| Force consistency | Compare analytical forces with centered finite differences of energy over representative configurations | Error below a frozen absolute and relative tolerance across typical and stressed configurations |
| Virial consistency | Compare analytical virial with numerical energy derivative under isotropic and selected strain perturbations | Agreement within a frozen tolerance and sign convention verified |
| Cutoff smoothness | Evaluate energy, force, and required derivatives approaching the cutoff from both sides | No discontinuity above tolerance; continuity order documented |
| Short range stability | Pair and local cluster scans plus high force configurations | No unbounded attraction, nonfinite value, or integration destroying force in declared domain |
| NVE conservation | Microcanonical runs at representative states with timestep sweep | Energy drift statistically consistent with the selected timestep and integrator |
| Implementation parity | Serial versus parallel, restart versus uninterrupted, and independent evaluator comparisons | Metrics agree within expected floating point and sampling variation |
| Ensemble correctness | Known potential controls and analytic sanity cases | Thermostat and barostat reproduce expected distributions without contaminating measured observables |

### Pressure audit

1. Freeze one representative configuration and compare analytical and numerical force and virial components term by term.

1. At matched temperature and density, run independent NVT replicas and estimate pressure with block or autocorrelation aware uncertainty.

1. Construct a local pressure density curve around the reference state and compare its central pressure and slope with direct fluctuation estimates.

1. Repeat with timestep, system size, neighbor settings, precision, and implementation variants to isolate numerical sensitivity.

1. Document whether the approximately 66 bar and approximately 183 bar estimates differ because of protocol, estimator, sampling, or code. Do not average incompatible estimates.

*An NPT simulation barostatted to 1 bar tests the equilibrium density predicted at that pressure. It does not provide an independent prediction of pressure accuracy. Pressure accuracy is tested in NVT at a specified density or through a properly estimated equation of state.*

## Multi objective acceptance criteria

Selection uses hard property gates, statistical precision, feasibility constraints, and a Pareto comparison of accuracy, complexity, and runtime. For every mandatory property, the absolute deviation plus a prespecified uncertainty margin must remain within the allowed tolerance. A candidate that misses any mandatory gate fails even if its aggregate score is excellent. The protocol must define how uncertainty is estimated and what happens when a confidence interval is too wide.

| Property | Initial acceptance gate | Aspirational target | Status and notes |
| --- | --- | --- | --- |
| Density at ambient reference state | Within 0.3 percent | Within 0.1 percent | Proposed planning values; reference state and source to be frozen |
| Pressure at fixed reference density | Within ±50 bar with sufficient precision | Within ±20 bar | Mandatory diagnostic; absolute rather than relative error |
| Isothermal compressibility or bulk modulus | Within 10 percent | Within 5 percent | Estimator equivalence and finite size sensitivity required |
| Thermal expansion | Within 15 percent | Within 8 percent | Requires multiple temperatures and a documented fit interval |
| Liquid radial distribution function | Competitive with mW under the identical frozen metric | Material improvement over mW without worsening thermodynamics | Metric, bins, range, normalization, and reference data must be fixed |
| Numerical correctness | All checks pass | Tighter parity and conservation tolerances | Hard feasibility constraint |
| Runtime | No material regression versus Baseline v0 under matched settings | Faster than native mW or a clear accuracy cost advantage | Current result does not demonstrate a speed advantage |
| Model complexity | Within frozen parameter and operation budget | Simpler than Baseline v0 at comparable accuracy | Report both symbolic and implementation complexity |

*All targets above are provisional. The research team should approve and freeze the mandatory set, tolerances, confidence convention, and compute budget before the first optimization campaign.*

## Reproducibility and provenance architecture

| Layer | Required record | Integrity mechanism |
| --- | --- | --- |
| Scientific protocol | Reference sources, state points, splits, tolerances, budgets, observables, stop rules | Versioned manifest approved before search |
| Potential | Exact symbolic form, coefficients, units, cutoff, code version, parent, proposal rationale | Canonical serialization and content derived immutable ID |
| Simulation | Inputs, seeds, initial coordinates, replicas, ensemble, schedule, LAMMPS version, build flags, hardware | Run manifest plus hashes of all inputs |
| Outputs | Thermodynamic logs, trajectories or sufficient checkpoints, restart files, failure logs | Read only artifact store with checksums and retention policy |
| Analysis | Code version, settings, equilibration choice, autocorrelation or block analysis, exclusions | Deterministic analysis job and signed metric record |
| Decision | Eligibility, Pareto status, promotion or rejection, agent proposal, controller action | Append only event history with timestamps and parent links |
| Publication | Figure recipe, table recipe, source run IDs, environment, expected outputs | One command figure reproduction and separate simulation reproduction command |

### Operational requirements

- Use a version controlled repository with reviewed changes and tagged releases for Baseline v0, each campaign, the frozen finalist, and the paper.

- Lock software dependencies or publish a container specification. Record the exact LAMMPS build and potential implementation commit.

- Use structured configuration files as the source of truth. Generated input files should be derived artifacts, not hand edited records.

- Make execution idempotent and restartable. Repeated identical requests should reuse or explicitly replicate an experiment rather than overwrite it.

- Record failures as first class evidence, including scheduler failure, instability, nonconvergence, invalid observable, and budget termination.

- Separate metadata and compact metrics from large artifacts. A SQLite or experiment tracking database may index content addressed trajectory storage.

- Require the independent evaluator to read raw outputs; agent written summaries are never the source of manuscript numbers.

## Three tier molecular dynamics evaluation

| Tier | Purpose | Typical work | Promotion rule |
| --- | --- | --- | --- |
| A Fast screening | Reject unsafe or clearly unpromising candidates at low cost | Expression checks, force and virial samples, energy and volume scans, short relaxation, short NVE and NVT runs | All numerical gates pass and no catastrophic structural or thermodynamic failure |
| B Calibration | Estimate mandatory properties and support optimization | Replicated NVT and NPT state points, local equation of state, density curve, compressibility, expansion, RDF, convergence analysis | Mandatory training gates pass and candidate is Pareto eligible on development validation |
| C Final validation | Test a frozen finalist without feedback into tuning | Longer independent replicas, larger systems, withheld states and seeds, diffusion finite size study, phase or melting tests, matched benchmarks | Report all preregistered results; no retuning after blind set opens |

*Trajectory length is chosen from equilibration, autocorrelation, effective sample size, and target precision. A short trajectory can screen for gross failures but cannot be assumed adequate for compressibility, diffusion, thermal expansion, or phase equilibrium.*

## Training development and blind test splits

| Split | Permitted use | Illustrative contents | Leakage control |
| --- | --- | --- | --- |
| Training and optimization | Coefficient fitting, proposal diagnosis, acquisition, and iterative search | Declared ambient and neighboring liquid state points, fixed seeds, primary thermodynamic and structural targets | Agents and optimizers may see results; every access is logged |
| Development validation | Candidate selection, workflow tuning, early stopping, and model family decisions | Different seeds and selected nearby temperatures or densities not used in coefficient updates | Results may influence selection, so they are not described as untouched tests |
| Blind test | One time evaluation of the frozen model and frozen claims | Withheld temperatures, densities, seeds, system sizes, structures, transport, and selected phase behavior | Encrypted or access controlled manifest; opened only after candidate and analysis commit are tagged |

*If the blind test reveals a serious failure, the team may begin a new model generation, but the original blind result remains reported and the former test becomes development data. A new independent blind set is then required for the revised model.*

## Validation properties targets and limitations

| Property family | Validation design | Target status | Key limitation |
| --- | --- | --- | --- |
| Ambient thermodynamics | Density, fixed density pressure, compressibility, expansion, local equation of state | Mandatory initial gates | Fluctuation properties require long correlated sampling |
| Liquid structure | O O RDF, angular distribution, coordination, tetrahedral order across states | Mandatory competitive benchmark | A single scalar RDF error can hide localized defects |
| Density anomaly | Density temperature curve and temperature of maximum density | Extended; approximately 5 K aspirational error | Fit range and uncertainty in maximum must be reported |
| Transport | Self diffusion with multiple sizes or a justified finite size correction | Extended; within 15 percent aspirational | Single site coarse graining changes dynamical interpretation; thermostat effects matter |
| Phase behavior | Ice liquid coexistence or free energy method for melting; selected ice densities and structures | Advanced; approximately 5 K aspirational melting error | Heating ramp disappearance of ice is not an equilibrium melting estimate |
| Thermal properties | Heat capacity and related response functions where statistically feasible | Exploratory unless promoted before freeze | Classical coarse grained models omit nuclear quantum effects and internal molecular modes |
| Dielectric response | No intrinsic prediction claim | Out of scope | An orientation free electrostatics free site has no molecular dipole fluctuations |
| Interfaces and solutions | Not used for acceptance in this project generation | Future work | A neat water fit does not establish transfer to solvation, ions, or heterogeneous interfaces |

## Benchmark and ablation plan

### Physical model benchmarks

- Compare the frozen candidate with mW under identical state points, system sizes, sampling, observable definitions, LAMMPS settings, hardware, precision, and output frequency.

- Compare with ML BOP where compatible code and published protocols permit a fair evaluation. Clearly distinguish newly run values from literature values.

- Report accuracy and uncertainty for each property, not only a combined score. Include model complexity, neighbor count, wall time, throughput, and scaling.

### Discovery method benchmarks

| Method | What it isolates | Matching requirement |
| --- | --- | --- |
| Random or space filling search | Value of directed optimization over uninformed sampling | Same starting family, evaluation ladder, and total MD budget |
| Numerical optimization only | Value of changing the functional form | Same initial form, coefficient bounds, promotion rules, and search seeds where applicable |
| Nonagentic evolutionary or symbolic search | Value of language model guided hypotheses versus a conventional structural search | Same grammar, complexity limit, candidate count, and MD budget |
| Agent swarm full workflow | Combined proposal, diagnosis, and memory system | Independent repeats and all agent calls, prompts, outputs, and costs recorded |

### Ablations

- Remove functional form proposals and allow coefficient changes only.

- Remove specialist roles and use one general proposal agent with the same information and call budget.

- Remove the failure experience buffer while preserving the same optimizer and MD budget.

- Replace hard per property gates with a weighted aggregate score to test whether compensation masks important defects.

- Remove uncertainty aware promotion and compare false promotions, wasted Tier B cost, and final reliability.

- Remove development validation and select only on training performance to measure overfitting.

## Work packages

| Work package | Scope | Exit criterion | Primary deliverable |
| --- | --- | --- | --- |
| WP1 Baseline audit | Recover candidate and protocols; reproduce results; audit forces, virial, cutoff, conservation, pressure, and performance | Baseline disposition approved and pressure discrepancy explained or bounded | Baseline v0 report and immutable package |
| WP2 Evaluation framework | Structured configs, execution, analysis, uncertainty, tiering, database, artifact store, and dashboards | Known controls reproduce; restart and deduplication tests pass | Reproducible workflow release |
| WP3 Search system | Bounded grammar, inner optimizer, agent roles, controller, budgets, Pareto front, and experience buffer | Dry run and synthetic objective tests pass | Optimization engine release |
| WP4 Optimization campaigns | Independent full and control searches with matched budgets | Budget or acceptance stop reached with complete logs | Candidate portfolio and discovery efficiency data |
| WP5 Final validation | Freeze finalist; run Tier C and blind tests; evaluate limitations | All preregistered tests complete and reported | Final model card and validation report |
| WP6 Benchmarks and paper | mW and compatible ML BOP comparisons, ablations, figures, archive, and manuscript | Figures reproducible and claims supported by frozen evidence | Submission package and public research artifact |

## Tentative 16 week timeline

| Weeks | Primary work | Decision or milestone |
| --- | --- | --- |
| 1 to 2 | WP1 clean reproduction, numerical audit, fixed density pressure diagnosis, baseline performance benchmark | Gate 1 Freeze Baseline v0 or stop to repair implementation |
| 2 to 4 | WP2 manifests, deterministic runner, analysis, uncertainty, provenance, tiering, and control potentials | Gate 2 Evaluation framework validated |
| 3 to 5 | WP3 candidate grammar, coefficient optimizer, specialist interfaces, controller, stop rules, and dry runs | Gate 3 Search system ready |
| 5 to 6 | Pilot campaigns on a reduced state and budget set; calibrate costs without changing blind targets | Gate 4 Campaign protocol frozen |
| 6 to 10 | Full matched optimization campaigns and independent search seeds; ongoing Pareto and convergence review | Gate 5 Shortlist selected from development validation |
| 10 to 11 | Replicate shortlist at higher precision; audit implementation and complexity; freeze finalist | Gate 6 Finalist and analysis commit tagged |
| 11 to 13 | Tier C validation, larger systems, withheld states, transport and selected phase tests | Gate 7 Blind report locked |
| 13 to 14 | mW and compatible ML BOP benchmarks; method controls and ablations | Benchmark package complete |
| 14 to 16 | Figures, tables, model card, archive, manuscript drafting, internal review, and claim audit | Submission ready package |

*The schedule assumes access to adequate compute and a recoverable baseline implementation. Phase equilibrium calculations or repeated failed audits may extend beyond 16 weeks; such an extension is preferable to compressing validation.*

## Deliverables

| ID | Deliverable | Completion standard |
| --- | --- | --- |
| D1 | Baseline v0 package | Exact potential, environment, inputs, raw evidence, uncertainty, correctness report, and performance benchmark |
| D2 | Protocol and target manifest | Approved property definitions, splits, gates, budgets, stop rules, and reference sources |
| D3 | Reproducible evaluation pipeline | Restartable execution, deterministic analysis, provenance database, artifact hashes, and control tests |
| D4 | Agent swarm optimization engine | Bounded candidate grammar, role interfaces, inner optimizer, controller, and complete decision history |
| D5 | Optimization campaign archive | Full and baseline searches with matched budgets, independent seeds, failed candidates, and Pareto histories |
| D6 | Frozen finalist and model card | Expression, parameters, intended domain, known limitations, numerical requirements, and usage example |
| D7 | Validation and benchmark report | Tier C and blind results, mW and ML BOP comparisons where fair, scaling, uncertainty, and ablations |
| D8 | Publication package | Manuscript, editable figures and tables, one command figure recipes, code release, data archive, and reproducibility guide |

## Risks and mitigations

| Risk | Consequence | Mitigation and trigger |
| --- | --- | --- |
| Force or virial inconsistency | The optimizer learns a numerical artifact and pressure results are invalid | Block optimization until finite difference and strain derivative checks pass; add regression tests for every accepted form |
| Sampling noise and nonconvergence | False ranking and unstable acceptance | Use replicas, autocorrelation aware uncertainty, precision based continuation, and inconclusive status when error bars are too wide |
| Property conflict | Density improves while expansion, pressure, or structure fails | Use mandatory per property gates and Pareto selection; never allow aggregate compensation for hard failures |
| Overfitting and test leakage | Published accuracy does not transfer | Freeze split manifests, log data access, separate controller permissions, and open the blind set once |
| Search cost escalation | Campaign cannot finish or comparisons become unfair | Tiered evaluation, fixed budgets, early rejection, deduplication, surrogate assisted allocation, and preregistered stop rules |
| Functional form bloat | Small gains create an opaque or slow potential | Complexity and operation budgets, parsimony objective, deletion ablations, and matched runtime tests |
| Agent hallucination or unsafe proposal | Invalid expressions, spurious claims, or execution risk | Schema constrained proposals, allowlisted operators, isolated code generation, deterministic validation, and no agent authority over results |
| No advantage over conventional search | Agentic novelty claim is unsupported | Treat the comparison as a scientific result; focus claims on validated model quality, reproducibility, and failure analysis |
| Model representation limit | The potential cannot reproduce orientational, dielectric, or chemistry dependent behavior | State the intended domain, keep dielectric and reactive claims out of scope, and identify future model extensions |
| Unfair speed benchmark | Performance claim is misleading | Match hardware, build, precision, neighbor settings, trajectory output, system size, and equilibration; publish scripts and uncertainty |

## Immediate next steps

1. Recover the exact current potential, coefficients, source code, LAMMPS build, input files, reference data, hardware record, and scripts that produced every provisional baseline value.

1. Write and approve a Baseline v0 protocol that fixes state points, systems, ensembles, equilibration, production, seeds, uncertainty estimators, and pass criteria for force, virial, cutoff, and conservation checks.

1. Reproduce the central fixed density pressure with independent replicas and reconcile it with the global equation of state estimate before beginning any new optimization.

1. Create the target manifest with the PI. Mark each property as mandatory, extended, advanced, or out of scope; approve provisional gates and aspirational targets separately.

1. Define the training, development, and blind split manifests and protect the blind manifest from the optimization controller.

1. Implement the immutable candidate schema, content hashes, run manifests, failure taxonomy, and independent metric evaluator.

1. Benchmark Baseline v0 and native mW under one matched performance protocol to establish the actual cost baseline.

1. Run a low cost end to end pilot using a fixed form and coefficient optimization only. Use it to validate orchestration and cost estimates, not to revise the blind test after results are seen.

1. Freeze the full campaign budget and matched comparator methods, then launch independent search replicates.

### Decision gates for the research team

| Decision | Required evidence | If the answer is no |
| --- | --- | --- |
| Is Baseline v0 numerically trustworthy | Force, virial, cutoff, conservation, restart, and implementation parity checks | Repair or replace the implementation before optimization |
| Are targets and splits frozen | Approved manifest with sources, conditions, tolerances, roles, and access rules | Do not compare search methods or claim blind validation |
| Does the finalist pass every mandatory gate | Independent Tier B estimates with uncertainty and no numerical failure | Report the best Pareto result as incomplete; do not promote by aggregate score |
| Is the agentic claim supported | Matched budget controls, independent repeats, and preregistered efficiency or quality statistic | Limit claims to the validated model and workflow; report neutral or negative result |
| Is the paper ready for submission | Blind report, benchmark package, model card, limitations, reproducible figures, and archived provenance | Resolve the missing evidence or narrow the claims |

## Computational resource estimate

This estimate is provisional because the current benchmark does not record the system size, timestep, hardware, core count, parallel layout, or trajectory output frequency. Those details are needed before requesting a formal allocation. The best available scaling datum is **8.29 seconds per 10 ps** for the current potential.

At that rate:

- 1 ns costs about 829 seconds, or **0.230 benchmark-equivalent worker-hours**.
- 1 μs of aggregate molecular dynamics costs about **230 benchmark-equivalent worker-hours**.
- A campaign containing 20 μs of aggregate dynamics costs about **4,600 benchmark-equivalent worker-hours** before queueing and workflow overhead.

A benchmark-equivalent worker-hour means one hour using the same hardware and parallel resources as the provisional benchmark. It is not yet a CPU core-hour or node-hour. For example, if the benchmark used 32 CPU cores, one benchmark-equivalent worker-hour would correspond to 32 core-hours.

### Planning scenarios

| Scenario | Illustrative aggregate MD | Benchmark-equivalent worker-hours | Intended outcome |
| --- | ---: | ---: | --- |
| Baseline audit and workflow pilot | 1 to 3 μs | 230 to 690 | Reproduce Baseline v0, diagnose pressure, validate automation, and obtain reliable performance scaling |
| Minimum viable optimization study | 5 to 15 μs | 1,150 to 3,450 | Tier A and Tier B search, a small number of search repeats, and final validation without extensive phase-equilibrium work |
| Full optimization plus controls and ablations | 20 to 60 μs | 4,600 to 13,800 | Independent search seeds, matched conventional optimizers, agent ablations, larger-system checks, and a strong blind validation package |
| Advanced phase and melting study | Additional 20 to 100 μs | Additional 4,600 to 23,000 | Coexistence or free-energy calculations, multiple sizes, and phase-specific convergence studies |

The recommended initial request is enough capacity for **approximately 20 μs of aggregate MD**, or **about 4,600 benchmark-equivalent worker-hours**, with the option to request a second allocation after the baseline audit. A 50 percent contingency is reasonable for equilibration, failed candidates, reruns, and convergence extensions. That gives an initial planning envelope of roughly **7,000 benchmark-equivalent worker-hours**. The project should not commit the larger phase-behavior budget until the ambient-liquid model passes its mandatory gates.

### Suggested campaign decomposition

| Evaluation stage | Illustrative workload | Approximate aggregate MD |
| --- | --- | ---: |
| Tier A screening | 500 to 2,000 candidates with 0.05 to 0.2 ns of short dynamics each | 0.025 to 0.4 μs |
| Tier B calibration | 50 to 150 promoted candidates with 30 to 100 ns across states and replicas per candidate | 1.5 to 15 μs |
| Tier C validation | 1 to 3 frozen finalists with 0.3 to 1.0 μs across withheld states, replicas, and sizes per finalist | 0.3 to 3 μs |
| Search controls and ablations | Two to four matched campaign equivalents | Usually the dominant multiplier |

These are architecture estimates rather than prescribed trajectory lengths. Actual lengths must follow autocorrelation, effective sample size, and target precision. The Tier B promotion count and the number of matched comparator campaigns will have more effect on total cost than the inexpensive Tier A screen.

### GPU requirement

**A GPU is not required for the scientific workflow.** The present evidence supports a CPU-first plan:

- LAMMPS can distribute many independent candidates and replicas across ordinary CPU nodes. This workload is naturally parallel even when a single trajectory does not scale well.
- A custom many-body pair style receives no automatic GPU speedup. It must have a compatible Kokkos, GPU, or other accelerator implementation and produce numerically equivalent energies, forces, and virials.
- Small single-site systems may underuse a high-end GPU. Many concurrent CPU jobs can provide better throughput and simpler scheduling.
- The current 8.29-second benchmark is a CPU or unspecified-hardware baseline and contains no evidence of GPU acceleration.

A GPU becomes useful if a representative benchmark shows a clear end-to-end throughput or cost advantage after including data transfer, neighbor construction, output, and reduced CPU occupancy. A practical plan is to reserve access to **one modern accelerator for a short porting and benchmark task**, not to make GPUs a prerequisite for the campaign. The GPU implementation must pass the same force, virial, conservation, and reproducibility tests as the CPU implementation before production use.

The agent swarm also does not require a local GPU if language-model calls use a hosted API. Local inference is optional and would create a separate hardware requirement; depending on model size and quantization, it may need one or more GPUs with substantial memory. That choice should be justified by privacy, throughput, or API cost rather than by the molecular dynamics workload.

### Storage and orchestration

Plan for **50 to 200 GB** if the workflow retains logs, compressed checkpoints, selected trajectories, and only the frames needed for analysis. Saving dense trajectories for every candidate can raise storage to **1 to 10 TB** without improving reproducibility. Tier A trajectories should normally be discarded after derived diagnostics and a short retention period, while Tier C raw data should receive the strongest retention. The experiment database itself should remain small; large artifacts should live in content-addressed object or shared storage.

Before submitting a compute request, run a scaling matrix over system size, CPU core count, and optional accelerator use. Report ns per day, energy use if available, total node occupancy, and cost per statistically effective sample. Use those measurements to convert the worker-hour ranges above into the cluster's core-hour, node-hour, or service-unit accounting.

## Reference framework

The final manuscript should cite primary sources for all reference values and benchmark methods. The following sources define the initial comparison and validation framework.

1. Molinero, V. and Moore, E. B. Water Modeled As an Intermediate Element between Carbon and Silicon. Journal of Physical Chemistry B 113, 4008–4016 (2009). https://doi.org/10.1021/jp805227c

2. Chan, H. et al. Machine learning coarse grained models for water. Nature Communications 10, 379 (2019). https://doi.org/10.1038/s41467-018-08222-6

3. International Association for the Properties of Water and Steam. Revised Release on the IAPWS Formulation 1995 for the Thermodynamic Properties of Ordinary Water Substance for General and Scientific Use, R6-95(2018). https://www.iapws.org/relguide/IAPWS-95.html

4. Yeh, I. C. and Hummer, G. System Size Dependence of Diffusion Coefficients and Viscosities from Molecular Dynamics Simulations with Periodic Boundary Conditions. Journal of Physical Chemistry B 108, 15873–15879 (2004). https://doi.org/10.1021/jp0477147

*Reference values for structure, transport, and phase behavior must be selected with state conditions, isotopic composition where relevant, uncertainty, and data processing documented. Literature values should not be mixed with newly simulated values without clear labels.*

## Provisional status statement

This project description is a working research plan. It does not assert that the current single site potential is validated, faster than mW, transferable across phases, or superior to ML BOP. Those conclusions require the numerical audit, frozen acceptance protocol, independent validation, and matched benchmarks described here. The project will preserve negative and inconclusive results so that the final paper reflects the evidence rather than the intended outcome.
