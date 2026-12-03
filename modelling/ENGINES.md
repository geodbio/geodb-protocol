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

## Version-specific traps

| package | version | trap |
|---|---|---|
| gstlearn | 1.11.1 | `simulatePotential` crashes the process (also on gstlearn's own tutorial data). Do not call it. For uncertainty, condition simulations yourself (for example random Fourier features with the same covariance, conditioned by the potential cokriging), check them against the kriged field, report P10 / P50 / P90 volumes |
| gstlearn | 1.11.1 | `setDriftIRF(1)` makes `krigingPotential` fail: set no drift |
| gstlearn | 1.11.1 | `krigingPotential` takes no neighbourhood (unique only) and writes only to a grid (`DbGrid`; select nodes with a selection column) |
| gstlearn | 1.11.1 | potential kriging needs a gradient-capable covariance (`CovGradientAnalytic` over a cubic one). A cubic covariance is stable; a Gaussian one without a drift swings away from the data and is ill-conditioned at long ranges |

The reference recipe `recipes/potential_field.py` avoids each of these.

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

## Re-measure

    uv run benchmark/benchmark.py --sizes 2400,24900 --cases unit,grade --timeout 900 --out results.csv

The script generates the drilling (no geoDB data, no key), runs each engine in
its own process under the time cap and writes the same columns as
`benchmark/results_2026-11-26.csv`. The synthetic shapes differ from the
2026-11-26 run's, so compare engines within one run, not numbers across runs.
