# Modelling engines: measured

Which engine to use for a 3D model at which size, as measured. The teaching
(topic `3d-meshes`, "Choosing the engine") states the durable rules; this page
holds the numbers and the version-specific traps behind them. Numbers are
**approximate and depend on the sandbox**: check your own CPUs and memory, and
re-measure with `benchmark/benchmark.py` when it matters.

## The 2026-11-26 run

- **Sandbox:** a chat app's code sandbox, 2 vCPU, 7.8 GiB memory, x86_64,
  Python 3.13.
- **Packages:** gstlearn 1.11.1, LoopStructural 1.12.0, ferreus_rbf 0.3.0, and
  scipy's `RBFInterpolator`. Each installed with one plain `pip install` in its
  own virtual environment.
- **Data:** synthetic drilling with an analytic truth, 300 samples per hole: a
  layered unit (`unit`) and a grade body (`grade`), at about 2,400, 25,000,
  250,000 and 1,000,000 samples (8, 83, 833 and 3,333 holes). The grid is
  10 x 8 x 3 m. The full table is `benchmark/results_2026-11-26.csv`.
- **Time cap:** 900 s per run.

### Layered unit: error of the surface (mean, m), volume error, time, memory

| engine | ~2,400 pts (8 holes) | ~25,000 (83) | ~250,000 (833) | ~1,000,000 (3,333) |
|---|---|---|---|---|
| gstlearn potential-field kriging | **2.3 m**, −4%, 5 s, 0.2 GB | 0.7 m, −5%, 58 s | 0.2 m, −5%, 681 s, 1.1 GB | not run (predicted over the cap) |
| LoopStructural FDI | 7.2 m, −9%, 103 s, 0.9 GB | 0.8 m, −6%, 123 s | 0.8 m, −6%, 85 s | 0.5 m, −6%, 84 s, 0.9 GB |
| scipy RBF, global | 12.3 m, −27%, 6 s | timeout (4.8 GB at the cap) | | |
| scipy RBF, coarse to fine | 12.5 m, −37%, 1 s | 1.7 m, −14%, 6 s | | |
| scipy RBF, local (64) | 15.1 m, −12%, 10 s, 0.1 GB | 2.1 m, −12%, 22 s | 0.4 m, −4%, 23 s | 0.2 m, −4%, 28 s, 0.3 GB |
| ferreus_rbf | 12.3 m, −27%, 5 s | 1.7 m, −13%, 3 s | 0.3 m, −5%, 54 s, 1.3 GB | 0.2 m, −4%, 149 s, 5.5 GB |

LoopStructural FDI honours the contacts by least squares: it put 96% of the
inside samples inside at ~2,400 points and 97 to 99.9% when denser. Every other
engine here was at 99.4% or better.

### Grade body: error of the shell (mean, m), volume error, time, memory

| engine | ~2,400 pts (8 holes) | ~25,000 (83) | ~250,000 (833) | ~1,000,000 (3,333) |
|---|---|---|---|---|
| gstlearn SPDE | 31.3 m, −65%, 8 s, 0.4 GB | 5.0 m, −6%, 8 s | 2.1 m, −0.6%, 12 s | 1.6 m, −0.1%, 40 s, 0.7 GB |
| scipy RBF, global | 31.7 m, −74%, 5 s | timeout (4.8 GB at the cap) | | |
| scipy RBF, coarse to fine | 29.9 m, −85%, 1 s | 5.2 m, −7%, 7 s | | |
| scipy RBF, local (64) | 35.4 m, −65%, 10 s | 7.0 m, −7%, 23 s | 2.0 m, −0.1%, 29 s | 1.1 m, +0.4%, 27 s, 0.3 GB |
| ferreus_rbf | 31.7 m, −74%, 5 s | 5.1 m, −7%, 4 s | 1.9 m, −0.2%, 62 s, 1.3 GB | 1.0 m, +0.4%, 187 s, 5.5 GB |
| gstlearn kriging, unique neighbourhood | 31.4 m, −70%, 319 s | not run | | |
| gstlearn kriging, moving neighbourhood | 30.0 m, −25%, 290 s | timeout | | |

At ~2,400 points the grade body was crossed by only two fences of holes, and
every engine missed most of its volume. Sparse drilling decides more than the
engine.

## What it means (rules of thumb)

- **Layered unit, sparse drilling:** potential-field kriging (gstlearn) is the
  most accurate by a wide margin. Its cost grows with the equations (about four
  per contact, about 0.1 s each here): keep it to roughly 1,500 to 2,000
  contacts. Past that, LoopStructural FDI holds its time and memory flat.
- **Grade body:** scipy RBF over all points up to about 5,000; coarse to fine
  with thinning further, though it lost the most volume on sparse data. Past
  about 25,000, gstlearn SPDE or scipy with a local neighbourhood of about 50 to
  70 points (cost grows with grid nodes times neighbours cubed: 150 neighbours
  on 2.5 million nodes was slow). ferreus_rbf scales to a million points but
  needs about 5.5 GB there: offer it only on escalation.
- **For a drawn shell on a fine grid, never** gstlearn ordinary kriging with
  a unique or a large moving neighbourhood over every node: minutes at a few
  thousand points. This is a run-time rule for drawing, not a method rule. A
  grade ESTIMATE on a block model is ordinary block kriging with a tuned
  moving neighbourhood, and that is quick: measured 2026-12-03, 1,700
  composites, at most 24 samples per block, 50,000 blocks in 14 s (points) and
  21 s (blocks discretised 4 x 4 x 2). See `GSTLEARN.md`.
- **Extrapolation:** a potential field carries a layer on to the model box's
  edge and a signed-distance interpolation closes it. They agree where drilled
  and differ away from the holes (on one demo project the extra volume lay 120
  to 180 m from drilling). Clip to the drilled volume or state the distance.

## Faulted models (2026-12-12)

The package `geodb-implicit` (`implicit/` in this folder) and the recipes
`recipes/faulted_model.py` and `recipes/fold_frame.py`, measured on geoDB's
SIMULATED Kestrel faulted fold. Six units (KSL, KSS, KLS, KSH, KCG over a
basement), an open anticline plunging 6 degrees towards 030, and three
faults: F1 normal 40 m, F2 reverse 25 m abutting F1, and F3 normal 15 m
whose displacement the project does NOT state. 209 logged contacts, 915
bedding planes, 10 axial planes, 95 fold-axis lines, 116 fault points. The
truth is a 20 m grid of the units (`truth/unit_grid_20m_local.csv`,
generator `kestrel_truth.py`).

- **Machine:** the dev VM, 4 CPUs, shared, with a load average of 13 to 16
  from other work during every run. The times are what a busy machine gave:
  a quiet run of the 60k model took 2 min 13 s. Compare rows, and expect
  your own sandbox to differ.
- **Packages:** LoopStructural 1.12.0, numpy 2.5.5, scipy 1.18.1,
  scikit-image 0.26.0. Each configuration ran in its own process.

| configuration (LoopStructural FDI) | unit agreement with truth | logged contacts on the right side | fault-trace misfit, median (90th pct), m | volume error inside the truth box | build time | labelling 20 m grid | peak memory |
|---|---|---|---|---|---|---|---|
| faults as stated, F3 a surface only, 30k elements | 0.948 | 205 of 209 (98.1%) | F1 0.86 (2.2), F2 0.48 (2.1), F3 0.68 (1.5) | KSL −1%, KSS +1%, KLS +1%, KSH +2%, KCG −13%, BSM +12% | 314 s | 40 s | 0.48 GB |
| the same, 60k (the package default here) | 0.950 | 205 of 209 | same | KCG −12%, BSM +10%, others within 2.2% | 452 s | 24 s | 0.61 GB |
| the same, 120k | 0.949 | 205 of 209 | same | KCG −13%, BSM +11%, others within 2% | 745 s | 23 s | 0.87 GB |
| F3 given 15 m by the user (its true throw), 60k | 0.944 | 205 of 209 | same | KCG −13%, BSM +10% | 399 s | 36 s | 0.63 GB |
| no faults (stratigraphy only), 60k | 0.946 | 206 of 209 | none modelled | KCG −13%, BSM +10% | 257 s (88 s in an earlier run) | 0.4 s | 0.57 GB |
| as-logged bedding only (399 planes; the 516 derived from core angles left out), 60k | 0.950 | 205 of 209 | same | KCG −13%, BSM +11%, others within 2.3% | 404 s | 31 s | 0.61 GB |

What it means:

- **Four units are within 2.3% of their true volume. KCG is 13% short
  and the basement 11% over** in every configuration. The thickness of KCG
  is ESTIMATED from 8 whole intercepts at 56 m; it is 70 m in the truth.
  More elements do not fix a thickness: ask the user for thicknesses when
  few whole intercepts exist (`thicknesses=`), and say which were
  estimated (the decision log does).
- **More elements bought nothing past 30k here**; time and memory grew.
- **The bedding derived from core angles agreed with the as-logged planes**:
  leaving it out changed nothing. On a real project, confirm the core-angle
  convention with the user before relying on derived planes.
- **The faults are where they were mapped**: within 1 m median of the
  trace points and logged intercepts.
- **What the fault-trace misfit check measures** (geodb-implicit 0.2.1,
  ruled 2026-12-21): per fault, the distance from each mapped trace point
  and each logged intercept to the modelled fault surface, as the median,
  the 90th percentile and the worst point. It PASSES only when each is
  within its tolerance: median at most max(2.5 m, 0.1 cell), 90th pct at
  most max(5 m, 0.3 cell), worst point at most max(10 m, 0.5 cell), in the
  grid's unit (cell = the interpolation support's size, 30 m here, so 3.0
  / 9.1 / 15.1 m). The correct Kestrel model above passes with a wide
  margin; a model built under the wrong core-orientation convention (a
  cold drive, 2026-12-21: F1 6.3 / 21.7 / 48.9 m) fails. A failing fault
  names its worst points (trace id + point, or hole + depth): a bad model
  and a bad input look different there. Until 0.2.1 the check judged the
  median alone against one whole cell, and that model passed.
- **The agreement sits near 0.95 with or without the faults**: the throws
  (15 to 40 m) move only the cells near each fault, and most of the
  disagreement is the KCG thickness. A whole-box score hides a fault; the
  checks that see one are the right-side share per fault block and the
  fault-trace misfit.
- **Giving F3 its true 15 m did not improve the score** (0.944 against
  0.950 with no offset). A 15 m throw is under the support's resolution.
  It is still the user's decision to give it, logged as theirs, never ours.

### Folds: the fold frame, and the folded foliation

The fold frame (`folds.build_frame`) is the independent check of the
model's bedding: its axis lies a median 3.1 degrees from the measured
fold-axis lines. The bedding's pi-axis lies 0.1 degrees from the measured
axis (29.6 towards 030 at 6 degrees; truth 030 at 6). Two inputs decide
whether the frame is right, and both were once wrong here (unit agreement
0.165):

- **Coordinate 0 takes ONE value point, on the hinge.** Axial-plane
  measurements lie anywhere on the limbs, up to 490 m from the hinge here.
  Value 0 at each of them collapses the coordinate: its gradient fell to
  0.07 and the fitted limbs rotated 23 to 72 degrees (truth ±16). The
  package finds the hinge from the data: where the bedding turns over
  across the axial planes (34 of 915 planes on the wrong side; within
  about 30 m of the true hinge).
- **The fold-axis lines point UP the plunge.** LoopStructural's default
  fold sense (`fold_norm=-1`) and its limb rotation both assume it.
  Down-plunge lines mirror the limbs: 0.084, or 0.388 with
  `invert_fold_norm=True`.

Built that way, a LoopStructural folded foliation gives these results, side by side:

| model of the units | unit agreement with the faulted truth |
|---|---|
| FDI with the faults (the package) | **0.950** |
| folded foliation over the frame, faults ignored | 0.891 (0.839 against the same fold with no faults, where FDI scores 0.815) |
| faults first, then the fold frame, then the folded foliation, in one model | **does not build** in LoopStructural 1.12 (below; repro `benchmark/folded_faulted_repro.py`) |

The folded foliation follows the fold better, and it cannot carry the
faults' throw. So the package builds the units with FDI and the faults,
and uses the frame as the check (`fold_frame_vs_model`).

## Geometric ensembles (2026-12-13)

`geodb-implicit` 0.2.0 `ensemble.run` on the same SIMULATED Kestrel set:
F1's throw drawn from 30 to 50 m and F2's from 15 to 35 m (the ranges the
user gives in the drive; the project states none), F3 and every dip held
fixed, seed 11, labelled on a 20 m grid (98,208 cells). Each realisation is
one full LoopStructural build, so an ensemble costs about n times one model.
Same packages as above (LoopStructural 1.12.0, numpy 2.5.5, scipy 1.18.1,
scikit-image 0.26.0); dev VM, 4 CPUs, under `MemoryMax=6G CPUQuota=150%`,
one process per row.

| configuration | built / failed | seconds per realisation | total | P10/P50/P90 shells, probability + entropy table | peak memory (Python, per realisation) | peak RSS (process) |
|---|---|---|---|---|---|---|
| 5 realisations, 30k elements | 5 / 0 | 42, 41, 68, 53, 93 (median 53) | 298 s | 0.7 s | 0.16 GB | 0.73 GB |
| 3 realisations, 60k elements | 3 / 0 | 137, 88, 76 (median 88) | 301 s | under 1 s | 0.30 GB | 0.78 GB |

What it means:

- **Plan on one to two minutes per realisation** on a shared 4-CPU machine
  (load rose from 1 to 5 during the 30k run as other work started; the
  spread between realisations is mostly that). 20 realisations (the
  package default `n`) at 30k is roughly 15 to 30 minutes: say so before
  running, or start with fewer.
- **Memory does not grow with n:** each realisation's model is dropped
  after labelling; the process held under 0.8 GB at both sizes. Only the
  label array grows (n x cells, small at 20 m).
- **The aggregation is free:** shells, probabilities and entropy from the
  labels took under a second.
- **30k elements is enough here** (the faulted-model table above: more
  elements bought nothing past 30k), and it halves the time.
- The package test `tests/test_ensemble_engine.py` (3 realisations, 20k
  elements, 40 m cell) passed in 81 s, peak RSS 0.54 GB.

Re-measure (with `geodb-implicit` and LoopStructural installed):

    python benchmark/measure_ensemble.py implicit/tests/data 5 30000 20 out.json

It reads the simulated `kestrel_inputs.json.gz` and records seconds and peak
memory per realisation, as `realisation_draws` logs them.

## Version-specific traps

| package | version | trap |
|---|---|---|
| gstlearn | 1.11.1 | `simulatePotential` crashes the process (also on gstlearn's own tutorial data). Do not call it. For uncertainty, condition simulations yourself (for example random Fourier features with the same covariance, conditioned by the potential cokriging), check them against the kriged field, report P10 / P50 / P90 volumes |
| gstlearn | 1.11.1 | `setDriftIRF(1)` makes `krigingPotential` fail: set no drift |
| gstlearn | 1.11.1 | `krigingPotential` takes no neighbourhood (unique only) and writes only to a grid (`DbGrid`; select nodes with a selection column) |
| gstlearn | 1.11.1 | potential kriging needs a gradient-capable covariance (`CovGradientAnalytic` over a cubic one). A cubic covariance is stable; a Gaussian one without a drift swings away from the data and is ill-conditioned at long ranges |
| LoopStructural | 1.12.0 | a fault with displacement 0 becomes an inactive fault and is never built: it evaluates as NaN everywhere. For a fault whose displacement is not stated, build its surface in its own small model with a nominal displacement (it offsets nothing) and say the fault has no offset (`build.surface_only`) |
| LoopStructural | 1.12.0 | `add_abutting_fault` with `positive=None` picked the wrong side for one fault, and its whole block evaluated as NaN. Take the side from the younger fault's own points on the older fault's first coordinate (`build.abut`) |
| LoopStructural | 1.12.0 | the slip direction defaults to down the fault: a reverse fault needs a NEGATIVE displacement. Measured: F1 +40 (normal), F2 −25 (reverse) |
| LoopStructural | 1.12.0 | `ProcessInputData` contacts: `name` is the unit whose BASE the point is. A contact named for the unit above swaps every unit (0.069 agreement); the basement evaluates as NaN, so treat NaN below the lowest contact as the basement |
| LoopStructural | 1.12.0 | its interpolation loggers write INFO lines to stdout from import on. Set every `LoopStructural` / `loop_interpolation` logger to ERROR after the import (`build._quiet`) or a recipe's JSON answer is buried |
| LoopStructural | 1.12.0 | the CG solve depends on the row order: the same data in another order gives a slightly different model. Sort rows canonically (`inputs._canonical`) so an offline re-run reproduces the filed one |
| LoopStructural | 1.12.0 | a folded foliation silently uses DFI whatever `interpolatortype` says (the warning is at a level most setups hide): FDI, PLI and DFI runs are one model. Passing `fold_axis` as a numpy array crashes `update_build_arguments`; pass a list |
| LoopStructural | 1.12.0 | faults added before a fold frame and a folded foliation (from_processor faults, then `create_and_add_fold_frame`, then `create_and_add_folded_foliation`) raise numpy `LinAlgError: Singular matrix` in the fold constraints (`sample_fold_geometry` → the frame's coordinate 0 `evaluate_gradient` → `gradient_from_tetrahedron`), with support buffer 0.1 and 0.4, after "Not enough constraints for scalar field" is logged. Not worked around. Re-check on a new release: `uv run benchmark/folded_faulted_repro.py` (offline, on the shipped Kestrel answer; prints REPRODUCED or BUILT) |
| LoopStructural | 1.12.0 | "dgz opposite to normal constraints" is logged on a correct fold frame too. Ignore it; `dgz_alignment='correct'` does not help |

The reference recipe `recipes/potential_field.py` avoids each gstlearn trap; the package `geodb-implicit` (and so
`recipes/faulted_model.py`) avoids each LoopStructural one.

## Domain tags and variograms (reference helpers)

Steps every modelling run repeats and that are easy to get subtly wrong
have tested helpers in `recipes/`. For the estimate itself (the search plan,
block kriging, cokriging, validation, conditional simulation) see
`recipes/resource_estimation.py` and the call map `GSTLEARN.md`. Each is a pinned recipe and a library of
functions you can import.

- **`recipes/domain_coding.py`:** tags samples or logged intervals inside a
  solid, outside it, or above or below a surface (along any direction: a
  fault's pole gives its hanging wall), from mesh layers' `.glb` files, and
  evaluates a surface's height at points. Numpy only. Each point is tested
  along one straight line against the few triangles bucketed in its plan
  cell, with exact edge rules so a line through a shared edge or vertex
  counts once. A solid that is not closed is tagged by the majority of
  three perpendicular lines and reported; a surface crossed more than once
  along a line is reported. Measured 2026-11-28 on 2 CPUs: 400,000 points
  against a 32,768-triangle solid in about 0.3 s (index build 0.02 s),
  against 131,072 triangles in about 0.3 s, peak memory about 0.5 GB.
- **`recipes/variogram.py`:** experimental variograms along the major,
  semi-major and minor axes plus downhole, fitted together in one weighted
  fit; each direction only up to its own max fit lag; each downhole lag
  compared with the model averaged over its pairs' real 3D vectors (an
  inclined hole lies along no single axis); the total sill tied to the
  declustered variance; a declustered normal score; and an azimuth scan that
  fits every candidate orientation to one shared fan (at a plunge the fan
  and the candidates go round the full circle). Scipy and numpy only. The
  pairs within reach are enumerated once for every direction; past 3,000,000
  only the pairs of seeded random anchor points are kept, and the run says
  so. On synthetic data a noise-free fit returns each range within 2%; over
  five seeded realisations the median ranges were within 20%. Measured
  2026-11-28: the whole recipe on 50,000 composites in 9 to 15 s, peak
  memory about 0.76 GB.

| package | version | trap |
|---|---|---|
| trimesh | any, without embree | `contains` (point in mesh) falls back to a slow ray test: reported taking minutes and running out of memory on about 400,000 points in a chat sandbox. Use `recipes/domain_coding.py`, or install the ray accelerator with the user's go |
| any | | picking the azimuth with the longest range fitted to each direction alone picks the semi-major axis on noisy data (3 of 10 seeded realisations in our tests); fit each candidate orientation to the whole fan instead |

## Folded bodies: a locally varying orientation (2026-12-20)

Measured with gstlearn 1.11.1 in a sandbox capped like a chat sandbox (2 vCPU,
7 GB), on a synthetic folded layer (wavelength 300 m, dips to 40 degrees,
24 m thick) with a known truth: 70 vertical holes, 840 composites, 7,200
blocks of 10 x 10 x 4 m, ordinary kriging, the same exponential model and the
same search for every method. Re-run: `benchmark/dynamic_anisotropy/`.

| method | RMSE | r | hinge | limb | time | peak memory |
|---|---|---|---|---|---|---|
| stationary, horizontal | 0.357 | 0.58 | 0.234 | 0.420 | 2 s | 0.5 GB |
| stationary, best single tilt (an oracle) | 0.314 | 0.66 | 0.374 | 0.297 | 2 s | 0.5 GB |
| block-by-block rotation (2.5 degree bins) | **0.223** | **0.84** | 0.230 | 0.223 | 3 s | 0.5 GB |
| NoStat angles, lattice 10 m, POINT support | 0.225 | 0.84 | 0.23 | 0.226 | 6 s | 0.5 GB |
| NoStat angles, lattice 20 m, block support | 0.245 | 0.80 | 0.280 | 0.232 | 170-210 s | 0.5 GB |
| NoStat field DERIVED from 80 noisy dips | 0.247 | 0.80 | 0.249 | 0.245 | 174 s | 0.5 GB |
| SPDE, Matern nu 0.5 | 0.306 | 0.72 | 0.307 | 0.312 | 207 s | 4.2 GB |

Seeds 2 and 3 ranked the methods the same. Drilled by INCLINED holes instead
(60 degrees across the fold, `recipes/anisotropy_field.py --demo`, the field
derived from 80 noisy dips): stationary 0.324 / 0.416 / 0.417 (seeds 1-3),
block-by-block rotation 0.277 / 0.353 / 0.333, NoStat point support 0.278 /
0.357 / 0.337, in 2-3 s and 4 s.

- **Teach first: block-by-block rotation** (`krige_rotated`): best on every
  seed, seconds, no lattice, each group an ordinary stationary model. Look at a
  section for seams between groups.
- **Second: NoStat angles at POINT support** (`krige_nostat`): one model, no
  seams, the same accuracy. Keep the lattice spacing at most a third of the
  range across the layer. Never block discretisation under NoStat (30 times
  slower, nothing gained).
- **Not SPDE for an estimate** (worse, 4 GB, needs Matern; keep it for
  simulation after its own benchmark).
- **The gain is on the limbs.** At the hinge the stationary model was as good:
  report hinge and limb separately.
- **Grade-tonnage moved by 1 to 2 tonnage points** (smoothing dominates):
  claim a better local estimate and shape, never a better total.
- **Deriving the field is safe:** interpolate the NORMAL VECTORS of the dip
  measurements (radial basis, smoothing 1), renormalise, then read the angles;
  never interpolate angles (an azimuth wraps). It scored within 0.002 of the
  true field.
- **Unfolding** wins only for tight folds and thin tabular bodies, where
  samples on opposite limbs are close in a straight line; not measured here.

## Re-measure

    uv run benchmark/benchmark.py --sizes 2400,24900 --cases unit,grade --timeout 900 --out results.csv

The script generates the drilling (no geoDB data, no key), runs each engine in
its own process under the time cap and writes the same columns as
`benchmark/results_2026-11-26.csv`. The synthetic shapes differ from the
2026-11-26 run's, so compare engines within one run, not numbers across runs.
