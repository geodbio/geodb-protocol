# Resource estimation with gstlearn: the call for each step

Guide topics `geostatistics` and `resource-estimation` say what a defensible
estimate needs and why. This page maps each step to the gstlearn call that
does it, **as run on gstlearn 1.11.1** (Python 3.13, numpy 2.2.5) on
2026-12-03, with the traps of that version. `recipes/resource_estimation.py`
wraps the estimation steps in tested functions; its `--demo` runs every one of
them on a synthetic deposit with a known truth.

gstlearn is the geostatistics library of MINES Paris - PSL (BSD 3-clause,
`pip install gstlearn`). It is the authority on its own tools: **read its
documentation before you write code against it**, and when a call here does
not match the version you installed, believe the installed package
(`gstlearn.__version__`, `help(gstlearn.kriging)`) and say so.

- Home: `https://gstlearn.org`
- Python courses (read the one for the step in hand):
  `https://soft.mines-paristech.fr/gstlearn/courses-latest/python/` with
  `04_Variography`, `05_Kriging`, `06a_Multivariate`, `07a_Simulations`,
  `07b_Condexp`, `09_SPDE` (each `<name>.html`)
- Tutorials: `https://soft.mines-paristech.fr/gstlearn/demos-latest/python/`
  with `Tuto_Vario3D`, `Tuto_Neighborhood`, `Tuto_Moving_Neighborhood`,
  `Tuto_BlockKriging`, `Tuto_Xvalid`, `Tuto_CoKriging`, `Tuto_ColCok`,
  `Tuto_Anamorphosis`, `Tuto_Selectivity`, `Tuto_Simtub`,
  `Tuto_Simulation_3D`, `Tuto_CalcSimuPost`, `Tuto_PGS`, `Tuto_SPDE`
- Class and function reference:
  `https://soft.mines-paristech.fr/gstlearn/doxygen-latest/`
- Source and notebooks: `https://github.com/gstlearn/gstlearn` (`doc/courses`,
  `doc/demo`)

The `-latest` pages describe the newest release. Pin the version you run and
record it in the run's environment.

## Traps of gstlearn 1.11.1 (each measured)

| trap | what happens | do this |
|---|---|---|
| The default space is 2D | A 3D model, variogram or point built before the space is set fails ("Problem with the number of coordinates") or is built in 2D | `gl.defineDefaultSpace(gl.ESpaceType.RN, 3)` first, before any other call |
| `NeighMoving.create` with a radius alone | The search distance is measured in the horizontal plane only ("Maximum horizontal distance"): in 3D it does not keep the nearest samples (28 of 28 test blocks chose different samples from a true 3D search) | Always pass the anisotropy: `coeffs=[1, semi/major, minor/major]` and `angles=...` (use `[1, 1, 1]` for an isotropic search), or `useBallTree=True` |
| Sectors | `nsect` sectors are equal wedges about the search's MINOR axis, measured from the major axis in range units (the major / semi-major plane after the anisotropy), for 4 and 8 alike: not octants, and not plan-view wedges unless the search is flat with equal major and semi ranges (measured 2026-12-22 on 600 random pairs, dips to 70 degrees: this rule 600 of 600, true plan wedges 506) | File the run with `sectors` and `sector_mode: "minor_axis"`; there is no above / below split. For steep bodies check the selection with `test_neigh` |
| A search with sectors can hang | `kriging` never returns when a sample lies exactly along the search's major axis from the target: rounding in the rotation puts it in a sector that does not exist. Regular drill grids with an axis-aligned search do this routinely (found by a cold test 2026-12-03; reproduced on a 50 m grid at azimuth 90 and 0 with 4 or 8 sectors, any variogram model) | Turn the SEARCH ellipse a hundredth of a degree off the grid (the recipe's `search` does, by `SECTOR_NUDGE_DEGREES`), or use one sector. Run long kriging calls under a time limit: a call that should take seconds and has not returned is this |
| The search minimum is not enforced with sectors | `NeighMoving` compares `nmini` with the samples inside the ellipse BEFORE the per-sector cap (`nsmax`), so a target whose sectors keep fewer than the minimum is kriged, cross-validated or used to condition a simulation anyway (found by a cold test 2026-12-03: 555 blocks kriged from 2 to 5 samples against a minimum of 6, some from one hole; reproduced on a synthetic sparse corner; upstream `NeighMoving::_moving` checks `nsel` again after `_movingSectorNsmax` without lowering it). A target with no sample at all is refused, except in `simtub`, which draws it unconditionally | Count what the search keeps and refuse short targets yourself: `gl.test_neigh(db, grid, model, neigh)` writes `<tag>.<var>.Number` per target, the count of the kriging system. `krige_blocks`, `cross_validate`, `simulate` and `cokrige_blocks` in the recipe do this, leave a short target unestimated (NaN) and count it (`below_minimum`; `uncertainty` reports `blocks_not_simulated`). `test_neigh` ignores the cross-validation flags (it counts the target and its own hole), so `cross_validate` counts each left-out sample or hole against the rest (`_xvalid_samples_used`) |
| Outputs become the Z variables | `xvalid` and `rawToGaussian` set their output columns as the database's Z locator, so a second run works on the first run's outputs | Before each run: `db.setLocator(name, gl.ELoc.Z, cleanSameLocator=True)` |
| Output names repeat | A second `kriging` with the same naming convention on the same grid adds new columns; `getColumn` with the old name returns the FIRST run | Give each run its own `NamingConvention`, or `db.deleteColumns(['Tag.*'])` after reading |
| Rotation convention | `angles=[a, b, c]`: `a` turns the major axis counter-clockwise from east (+X); a positive `b` plunges it downward; `c` rolls the semi-major axis up | From geoDB's azimuth (clockwise from north), dip (below horizontal) and plunge (the turn about the major axis, clockwise looking along it): `angles=[90 - azimuth, dip, plunge]`, ranges [major, semi-major, minor] (measured 2026-12-20: equal covariances, error 1e-16; `recipes/anisotropy_field.py` `gst_angles`). Check it: evaluate `model.evalCovMat` along the intended axis |
| Non-stationary angles at MODEL level | `model.makeAngleNoStatDb(...)` fails ("You have to define a Db") or silently does nothing: the estimate equals the stationary one | Attach at the COVARIANCE level: `cv = model.getCovAniso(i); cv.attachNoStatDb(lattice); cv.makeAngleNoStatDb('a0', 0); cv.makeAngleNoStatDb('a1', 1)` (column name first, then the angle index), and check `model.toString()` lists the angle |
| Non-stationary model with BLOCK support | Each discretisation point re-evaluates the non-stationary covariance: 31 times slower than point support for the same accuracy | Point support with NoStat; or the block-by-block rotation route |
| `krigingSPDE` with `ECov.EXPONENTIAL` | Returns 0 but prints a "Linkage error" and the estimates are NaN or garbage | `ECov.MATERN, param=0.5` (exponential in 3D); take the LAST `...estim` column |
| Ranges | Spherical: where the sill is reached. Exponential and Gaussian: PRACTICAL ranges, the covariance exactly 5% of the sill at the range: `exp(-k h / a)` and `exp(-(k h / a)^2)` with `k` = 2.995732 and 1.730818 (`model.getCovAniso(0).getScadef()`; ln 20 and sqrt(ln 20) to six decimals) | `recipes/variogram.py` and `recipes/resource_estimation.py` use the same `k` (`PRACTICAL_RANGE_SCALE`; the demo checks all three shapes against gstlearn's `evalCov`). Many texts use 3 instead (5e-4 apart in covariance): convert when numbers come from another package |
| `krigtest` on block rank 0 | Answers with the LAST block's kriging system (measured 2026-12-04: ranks 0 and n-1 return the same samples and weights), so a check over `range(0, n)` reports a false difference on block 0 | `krigtest` in the recipe asks rank 0 of a two-block copy of the grid shifted one block west (there it is the last block); call gstlearn's `krigtest` through it |
| `Model.fit` unconstrained | On one synthetic test with a true range of 120 it returned a range of 753 and a total sill 1.8 times the variance | Never file an automatic fit unread. Use `recipes/variogram.py` (the sill tied to the declustered variance), or pass `gl.Constraints` and plot the fit over the experimental points |
| `declustering` | Offers a moving-window count (method 1, needs `radius`) and two kriging-weight methods (2 and 3, need a model). It has no cell declustering | Cell declustering with a cell-size sweep: `decluster` in `recipes/variogram.py` |
| A one-sample neighbourhood as "nearest neighbour" | With the radius-only search above it does not return the nearest sample (16% of blocks matched) | `nearest_neighbour` in `recipes/resource_estimation.py` (numpy) |
| `simulatePotential` | Crashes the process (see `ENGINES.md`) | Not needed for grade simulation: use `simtub` |

## The steps

Every snippet assumes `import gstlearn as gl` and the 3D space set.

### Data and grid

    db = gl.Db.create(); db['x'] = x; db['y'] = y; db['z'] = z; db['au'] = values
    db.setLocators(['x', 'y', 'z'], gl.ELoc.X)
    db.setLocator('au', gl.ELoc.Z)
    db['hole'] = hole_codes; db.setLocator('hole', gl.ELoc.C)      # for leaving whole holes out
    grid = gl.DbGrid.create(nx=[nx, ny, nz], dx=[sx, sy, sz], x0=[first centroid])

`x0` is the centroid of the first block. One database per domain: select the
domain's composites yourself (`recipes/domain_coding.py` tags them), so a hard
boundary is honoured by construction. For a soft boundary add the composites
within the stated distance across the contact.

### Experimental variograms and the model

    vp = gl.VarioParam()
    vp.addDir(gl.DirParam.create(nlag=12, dlag=20, toldis=0.5, tolang=22.5, codir=[ux, uy, uz]))   # one per direction
    vario = gl.Vario.computeFromDb(vp, db)
    vario.getGgVec(idir, 0, 0), vario.getHhVec(idir, 0, 0), vario.getSwVec(idir, 0, 0)   # gamma, mean lag, pairs

`codir` is the direction's unit vector; `bench` and `cylrad` bound the search
across it. For the fit, `recipes/variogram.py` fits all directions and the
downhole variogram together with the sill tied to the declustered variance,
and returns the `parameters` used below. Build the gstlearn model from them:

    model = gl.Model.createFromParam(gl.ECov.SPHERICAL, sill=s1, ranges=[major, semi, minor], angles=[90 - azimuth, dip, plunge])
    model.addCovFromParam(gl.ECov.NUGGET, sill=nugget)
    model.setDriftIRF(0)            # ordinary kriging: an unknown, locally constant mean

No `setDriftIRF` call and `model.setMeans([m])` is simple kriging with the
known mean `m`. `setDriftIRF(1)` adds a linear drift of the coordinates
(universal kriging); `setDriftIRF(0, 1)` with a variable under the `ELoc.F`
locator in BOTH the data and the grid is kriging with an external drift
(course `06a_Multivariate`). `gst_model` in the recipe does this from a filed
variogram.

### The search plan and neighbourhood analysis

    neigh = gl.NeighMoving.create(False, nmaxi, radius, nmini, nsect, nsmax,
                                  coeffs=[1, semi / major, minor / major], angles=[90 - azimuth, dip, plunge])
    option = gl.KrigOpt(); option.setOptionCalcul(gl.EKrigOpt.BLOCK, [4, 4, 2])     # block discretisation
    res = gl.krigtest(db, grid, model, neigh, block_rank, option, False)   # rank 0: see the traps (recipe `krigtest`)

`res` holds one block's kriging system: `nbgh` (the samples used), `wgt` (the
weights), `lhs` (the samples' covariance matrix), `rhs` (their covariance with
the block), `mu` (the Lagrange parameter) and `var` (the block's own
variance). From them, with w the weights:

    Cov(Z, Z*) = w . rhs        Var(Z*) = w . lhs . w
    kriging variance   = var - 2 Cov(Z, Z*) + Var(Z*)      (equals var - w . rhs + mu)
    slope of regression = Cov(Z, Z*) / Var(Z*)
    kriging efficiency  = (var - kriging variance) / var

`neighbourhood_analysis` in the recipe does this for candidate plans and test
blocks. `gl.test_neigh(db, grid, model, neigh)` writes, per block, the number
of samples, the nearest and farthest distance and the sectors filled. There is
no maximum-per-hole option in the neighbourhood: limit it by the sector
settings, or thin the composites handed to the search, and report the number
of holes per block from `nbgh`.

Measured on 4 CPUs (one used), 1,700 composites, at most 24 samples per block:
ordinary point kriging of 50,000 nodes in 14 s, block kriging (4 x 4 x 2) in
21 s. The cost grows with the blocks times the cube of the samples per block,
so a tuned moving neighbourhood on a block model is cheap; the slow case in
`ENGINES.md` is a fine isosurface grid with large neighbourhoods.

### Estimating

    gl.kriging(db, grid, model, neigh, True, True, False, option, gl.NamingConvention('OK'))
    grid.getColumn('OK.au.estim'), grid.getColumn('OK.au.stdev')

**Check the engine on your own data:** `independent_check` in the recipe
re-solves a sample of blocks in plain numpy (`numpy_block`, thirty readable
lines) from the same samples gstlearn chose and returns the largest relative
difference. On the demo, 52 blocks agree to 1e-14. Report it with every
estimate; a difference beyond rounding means the installed version does not
do what this page says.

`flag_est`, `flag_std`, `flag_varz` in that order. Blocks with no sample in
the search come back undefined (NaN), but blocks whose sectors keep fewer than
the minimum are estimated anyway (see the traps): count each block's samples
with `test_neigh`, set the short ones back to NaN, estimate them in the next
pass with a wider search and keep the pass number (`krige_blocks` does all of
this and reports `below_minimum` by pass).

**Cokriging:** put every variable under the Z locator
(`db.setLocators(['au', 'proxy'], gl.ELoc.Z, cleanSameLocator=True)`, NaN
where one is not measured); `gl.Vario.computeFromDb` then computes the direct
and cross variograms; `model = gl.Model.createFromDb(db)` and
`model.fit(vario, types=[gl.ECov.NUGGET, gl.ECov.SPHERICAL])` fit a linear
model of coregionalisation with valid sill matrices (print `model.toString()`
and state it); `gl.kriging` with that model cokriges (tutorial
`Tuto_CoKriging`). **Collocated cokriging:** `option.setColCok(ranks)` with
the secondary known at every target (tutorial `Tuto_ColCok`).

### A folded or bent body: a locally varying orientation

`recipes/anisotropy_field.py`: the orientation field from the measured planes
in `structural-model-inputs/` (`normals_from_inputs`, `axis_from_inputs`,
`interpolate_normals`, `field_angles`), the `field` file geoDB draws
(`write_field`), then ROUTE 1, block-by-block rotation (`krige_rotated`: one
`kriging` per 2.5 degree orientation group, the others masked with
`grid.setLocator('sel', gl.ELoc.SEL)`), or ROUTE 2, one non-stationary model at
point support (`krige_nostat`). Measured in `ENGINES.md` "Folded bodies".

### Validating

    gl.xvalid(db, model, neigh, flag_kfold, 1, 1, 0, gl.KrigOpt(), gl.NamingConvention('XV'))
    db.getColumn('XV.au.esterr')      # estimate minus true
    db.getColumn('XV.au.stderr')      # that error over its kriging standard deviation

`flag_kfold=True` leaves out every sample sharing the target's code (`ELoc.C`):
set the code to the hole. Neither `xvalid` nor `test_neigh` enforces the minimum
with sectors (see the traps); `cross_validate` counts each target's samples
with its own sample or hole left out and sets short targets back to NaN
and refuses `by_hole` when the db carries no hole codes (gstlearn would
quietly leave single samples out). Each count sees only the composites
inside the search's bounding sphere (`neigh.getMaxRadius()`). Measured on
4 CPUs (one used), 20 composites per hole, the cost of the count leaving
one composite out / leaving holes out: 1,700 composites 0.6 s / 0.2 s;
5,000 composites 2.3 s / 0.6 s; 20,000 composites 20 s / 3.5 s. Leaving
one out grows with the composites squared (one call per composite, each
scanning the coordinates): past a few tens of thousands, cross-validate
by hole, which is the check that matters, or on a sample of the holes. `cross_validate`, `swath`, `nearest_neighbour`,
`expected_block_variance` and `validation_checks` in the recipe give the
global-bias, swath and smoothing checks as the `checks` of a validation run.

### Gaussian transform and change of support

    anam = gl.AnamHermite(30)
    anam.fitFromArray(values, declustering_weights / declustering_weights.sum())
    anam.rawToGaussian(db, 'au')              # adds 'Y.au'
    anam.gaussianToRaw(grid, 'Simu.Y.au.S1')  # adds 'Z.Simu.Y.au.S1'
    r = anam.evalSupportCoefficient(1, raw_model, [sx, sy, sz], [4, 4, 2])   # discrete Gaussian model, block size

`raw_model` is the variogram of the GRADES (its sill the grade variance), not
of the Gaussian values: with the Gaussian model the coefficient comes out far
too small (on one lognormal test 0.51 against the correct 0.93).

Tutorials `Tuto_Anamorphosis` and `Tuto_Selectivity` (grade-tonnage curves at
point and block support, `gl.Selectivity`); course `07b_Condexp` for
conditional expectation and probabilities above a cutoff.

### Conditional simulation

    gaussian_model = ...                     # the variogram of the Gaussian values, sill 1, no drift (mean 0)
    gl.simtub(db, fine_grid, gaussian_model, neigh, nbsimu, seed, nbtuba)
    # adds 'Simu.Y.au.S1' ... 'Simu.Y.au.S<n>' (one realisation: 'Simu.Y.au')

Turning bands, conditioned by kriging in the neighbourhood given (`None` and
an unconditional model for a non-conditional test). Same seed, same result.
Simulate on a grid of nodes fine enough to stand for points, back-transform
each node, then average nodes into blocks (`simulate`, `reblock`,
`uncertainty` in the recipe). `gl.simuPost` post-processes realisations
(tutorial `Tuto_CalcSimuPost`); `gl.simulateSPDE` scales to large grids
(course `09_SPDE`); `gl.simpgs` simulates categories such as domains (course
`08_SimuPGS`, tutorial `Tuto_PGS`).

Measured: 20 conditional realisations on 40,000 nodes, 1,700 composites, at
most 24 samples per node, 400 bands: about 15 s.

## What the demo shows (2026-12-03, seed 7)

`uv run recipes/resource_estimation.py --demo` builds a lognormal deposit with
a known truth, drills it with 85 holes (25 of them clustered), and runs every
function. On that run:

- the gstlearn model and the numpy reference agree to 1e-16 (the rotation
  mapping);
- the neighbourhood analysis levels off: slope of regression 0.78, 0.91,
  0.97, 0.975, 0.977 at a maximum of 4, 8, 16, 24, 32 samples;
- gstlearn kriged 80 of the 5,000 blocks from fewer than the first pass's
  minimum of 8 samples; `krige_blocks` set them back and the second pass
  estimated them (`below_minimum` {'1': 80, '2': 0});
- the block model's mean is within 2.6% of the declustered mean and 3.6% of
  the nearest-neighbour model; its variance is 0.58 of the block variance the
  variogram implies (it is smooth, as kriging is);
- leaving whole holes out gives a larger error (RMSE 0.79) than leaving one
  sample out (0.71): the second flatters;
- the true metal above the cutoff lies inside the simulated P10 to P90, and
  the simulated blocks carry 0.77 of the true block variance where the kriged
  blocks carry 0.49;
- with the primary missing from half the holes, cokriging with a correlated
  secondary follows the truth better (correlation 0.56) than kriging the
  primary alone (0.48).

These numbers describe one synthetic deposit: they show the tools behave, not
what to expect on real ground.
