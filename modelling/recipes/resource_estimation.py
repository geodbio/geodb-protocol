#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "numpy==2.2.5",
#     "gstlearn==1.11.1",
# ]
# ///
"""Reference helper: the estimation half of a resource estimate with gstlearn.

Guide topic ``resource-estimation`` says WHAT to do and why; this file is the
tested HOW for the steps after the variogram, on gstlearn (MINES Paris - PSL,
BSD 3-clause). Download it beside your own script and import its functions,
or read it as the worked example and adapt it. ``GSTLEARN.md`` beside the
recipes maps every step to its gstlearn call and lists the version's traps.

    composites of ONE domain (positions in the local grid, values, hole ids,
        declustering weights from variogram.py's ``decluster``)
    + the fitted variogram's ``parameters`` (nugget, structures, anisotropy:
        the shape variogram.py files)
    -> gst_model()            the same model in gstlearn, convention checked
    -> neighbourhood_analysis()  slope of regression, kriging efficiency,
                              negative weights for candidate search plans
    -> krige_blocks()         ordinary block kriging, multi-pass search, each
                              block keeping its pass, sample count and
                              nearest distance
    -> independent_check()    a sample of blocks re-solved in plain numpy
                              and compared with gstlearn: report it
    -> nearest_neighbour()    the declustered reference model (numpy)
    -> cross_validate()       leave one out, or leave whole holes out
    -> validation_checks()    global bias, swaths, smoothing against the
                              block variance expected at that support: the
                              ``checks`` of a ModelRun of kind validation
    -> simulate()             conditional simulation in Gaussian space
                              (anamorphosis, turning bands), back-transformed
                              and averaged to blocks; uncertainty() gives
                              P10 / P50 / P90 above a cutoff
    -> cokrige_blocks()       two variables under a linear model of
                              coregionalisation

It is a LIBRARY, not a pipeline: it pulls nothing and files nothing. Pull the
inputs as ``recipes/variogram.py`` does, tag domains with
``recipes/domain_coding.py``, and file the results as model runs (guide topic
``3d-meshes``, "Variograms, validation and estimate reports") and the block
table as a ``BlockModel``. Every numeric choice here (a search radius, a
minimum, a cutoff) is a parameter: propose it with its evidence and let the
user decide. Nothing this file returns is a mineral resource; a disclosed
estimate is its Qualified or Competent Person's.

    uv run resource_estimation.py --demo      # synthetic deposit, no key, no geoDB data

Conventions. X east, Y north, Z up, in the project local grid's unit. A
variogram ``anisotropy`` is ``azimuth`` (major axis, degrees clockwise from
grid north), ``dip`` (degrees below horizontal) and, when it is not 0,
``plunge`` (the turn of the other two axes about the major one, clockwise
looking along it), ``ranges`` [major, semi-major, minor]: variogram.py's
convention, honoured by the model, the search and the numpy check alike. gstlearn's rotation is angles
[counter-clockwise from east, plunge down, roll]: ``gst_angles`` converts, and
the demo checks the two give the same covariance. Spherical ranges are where
the sill is reached; exponential and Gaussian ranges are practical ranges
(the distance where the structure reaches 95% of its sill) with gstlearn's own
constants (``PRACTICAL_RANGE_SCALE``), so one range means one curve in
variogram.py, this file and gstlearn. Blocks are axis-aligned, named by their
centroids.
"""
import json
import math
import sys

import numpy as np

GSTLEARN_VERSION = '1.11.1'
SHAPES = ('spherical', 'exponential', 'gaussian')
#: Degrees added to the SEARCH ellipse's azimuth (never the model's). gstlearn
#: 1.11.1 loops forever in a search with sectors when a sample lies exactly along
#: the search's major axis from the target (rounding in the rotation puts it in a
#: sector that does not exist), which a regular drill grid with an axis-aligned
#: search does routinely. A turn this small moves the sector edges off the grid
#: and changes no estimate that matters.
SECTOR_NUDGE_DEGREES = 0.0137
#: A practical range ``a`` as a covariance: exponential ``exp(-k h / a)``,
#: Gaussian ``exp(-(k h / a)^2)``, with gstlearn 1.11.1's own ``k`` (its
#: ``CovAniso.getScadef()``: ln 20 and sqrt(ln 20) to six decimals, so the
#: curve is at 5% of the sill at the range). ``variogram.py`` fits with the
#: same constants. Before 2026-12-05 both files used 3 (a curve at 4.98%):
#: a 1e-4-level difference from gstlearn on these two shapes.
PRACTICAL_RANGE_SCALE = {'exponential': 2.995732, 'gaussian': 1.730818}
#: A search plan. Radii are along the variogram's axes; later passes multiply
#: them by ``radius_factor`` and may relax ``min_samples``.
DEFAULT_PASSES = (
    {'radius_factor': 1.0, 'min_samples': 8, 'max_samples': 24, 'sectors': 8, 'max_per_sector': 4, 'sector_mode': 'minor_axis'},
    {'radius_factor': 2.0, 'min_samples': 4, 'max_samples': 24, 'sectors': 8, 'max_per_sector': 4, 'sector_mode': 'minor_axis'},
)


def gl():
    """gstlearn, with the default space set to 3D. gstlearn's default space is
    2D: without this a 3D model or variogram is built in 2D and fails, or
    worse, answers."""
    import gstlearn
    gstlearn.defineDefaultSpace(gstlearn.ESpaceType.RN, 3)
    return gstlearn


def gst_angles(azimuth, dip=0.0, plunge=0.0):
    """variogram.py's (azimuth clockwise from north, dip below horizontal,
    plunge about the major axis) as gstlearn's rotation angles."""
    return [90.0 - float(azimuth), float(dip), float(plunge)]


def orientation_of(anisotropy):
    """``(azimuth, dip, plunge)`` of a variogram's ``anisotropy``: the one
    place they are read, so no step can leave the third angle out."""
    return tuple(float(anisotropy.get(key) or 0.0) for key in ('azimuth', 'dip', 'plunge'))


def frame(azimuth, dip=0.0, plunge=0.0):
    """``[major, semi, minor]`` unit vectors (rows): variogram.py's ``axes``."""
    az, d = math.radians(float(azimuth)), math.radians(float(dip))
    u = np.array([math.sin(az) * math.cos(d), math.cos(az) * math.cos(d), -math.sin(d)])
    v = np.array([math.cos(az), -math.sin(az), 0.0])
    if plunge:
        t = math.radians(float(plunge))
        v = math.cos(t) * v + math.sin(t) * np.cross(u, v)
    return np.vstack([u, v, np.cross(u, v)])


def model_covariance(vectors, variogram):
    """The model's covariance at each separation vector, in plain numpy: the
    reference ``gst_model`` is checked against."""
    vectors = np.atleast_2d(np.asarray(vectors, dtype=np.float64))
    aniso = variogram.get('anisotropy') or {}
    local = vectors @ frame(*orientation_of(aniso)).T
    out = np.where(np.linalg.norm(vectors, axis=1) > 0, 0.0, float(variogram.get('nugget', 0.0)))
    for s in variogram['structures']:
        h = np.sqrt(((local / np.asarray(s['ranges'], dtype=np.float64)) ** 2).sum(axis=1))
        shape = {'spherical': np.where(h < 1.0, 1.0 - 1.5 * h + 0.5 * h ** 3, 0.0),
                 'exponential': np.exp(-PRACTICAL_RANGE_SCALE['exponential'] * h),
                 'gaussian': np.exp(-(PRACTICAL_RANGE_SCALE['gaussian'] * h) ** 2)}[s['model']]
        out = out + float(s['sill']) * shape
    return out


def gst_model(variogram, *, mean=None):
    """A gstlearn ``Model`` from a fitted variogram's parameters (``nugget``,
    ``structures`` each ``{'model', 'sill', 'ranges'}``, ``anisotropy``
    ``{'azimuth', 'dip'}`` and ``'plunge'``). ``mean=None`` is ordinary kriging (an unknown
    mean, one universality condition); a number is simple kriging with that
    known mean (for Gaussian values, 0)."""
    g = gl()
    kinds = {'spherical': g.ECov.SPHERICAL, 'exponential': g.ECov.EXPONENTIAL, 'gaussian': g.ECov.GAUSSIAN}
    aniso = variogram.get('anisotropy') or {}
    angles = gst_angles(*orientation_of(aniso))
    model = None
    for s in variogram['structures']:
        if s['model'] not in kinds:
            raise ValueError(f"structure model {s['model']!r} is not one of {SHAPES}")
        ranges = [float(r) for r in s['ranges']]
        if model is None:
            model = g.Model.createFromParam(kinds[s['model']], sill=float(s['sill']), ranges=ranges, angles=angles)
        else:
            model.addCovFromParam(kinds[s['model']], sill=float(s['sill']), ranges=ranges, angles=angles)
    if model is None:
        raise ValueError('a variogram needs at least one structure')
    if float(variogram.get('nugget', 0.0)) > 0:
        model.addCovFromParam(g.ECov.NUGGET, sill=float(variogram['nugget']))
    if mean is None:
        model.setDriftIRF(0)
    else:
        model.setMeans([float(mean)])
    return model


def make_db(points, values, *, holes=None, name='grade'):
    """Composites as a gstlearn ``Db``: coordinates, one variable to estimate
    (``values``: an array, or ``{name: array}`` for several, NaN where a
    variable is not measured) and the hole of each as its code (used to leave
    whole holes out in cross-validation)."""
    g = gl()
    points = np.asarray(points, dtype=np.float64)
    db = g.Db.create()
    for i, axis in enumerate('xyz'):
        db[axis] = points[:, i]
    db.setLocators(['x', 'y', 'z'], g.ELoc.X)
    columns = values if isinstance(values, dict) else {name: values}
    for key, column in columns.items():
        db[key] = np.asarray(column, dtype=np.float64)
    db.setLocators(list(columns), g.ELoc.Z)
    if holes is not None:
        _, codes = np.unique(np.asarray(holes), return_inverse=True)
        db['hole'] = codes.astype(np.float64)
        db.setLocator('hole', g.ELoc.C)
    return db


def block_grid(origin, size, counts):
    """A block model as a gstlearn ``DbGrid``: ``origin`` is the CENTROID of
    the first block, ``size`` the block size, ``counts`` the blocks along
    east, north and up."""
    return gl().DbGrid.create(nx=[int(n) for n in counts], dx=[float(s) for s in size],
                              x0=[float(o) for o in origin])


def centroids(grid):
    return np.column_stack([grid.getColumn(f'x{i}') for i in (1, 2, 3)])


def search(variogram, plan, *, cross_validation=False):
    """A moving neighbourhood shaped like the variogram: radii in the ratio of
    its ranges and turned the same way, the major radius ``radius_factor``
    times the major range (or ``radius``), with sector limits.

    It always passes the anisotropy (``coeffs``, ``angles``): gstlearn 1.11.1's
    ``NeighMoving.create`` given a radius alone measures the search distance in
    the horizontal plane only, so in 3D it does not keep the nearest samples.
    gstlearn's sectors are equal wedges about the search's MINOR axis, measured
    in range units from the major axis: flat, and with equal major and semi
    ranges, they look like plan wedges; otherwise they are not (600 random
    pairs, ``GSTLEARN.md``). There is no above / below split at 8. A
    ``neighbourhood`` run filed for this search states ``sectors`` = the plan's
    (1 = none), ``max_per_sector``, and ``sector_mode`` = ``"minor_axis"``;
    a plan asking for ``"plan"`` or ``"octants"`` is refused here. With sectors the
    ellipse is turned by ``SECTOR_NUDGE_DEGREES`` (see there: without it
    gstlearn 1.11.1 can hang on gridded drilling)."""
    if int(plan.get('sectors', 1)) > 1 and plan.get('sector_mode', 'minor_axis') != 'minor_axis':
        raise ValueError('gstlearn cuts sectors about the minor axis only: sector_mode "minor_axis"')
    g = gl()
    aniso = variogram.get('anisotropy') or {}
    ranges = np.asarray(aniso.get('ranges') or max(variogram['structures'], key=lambda s: s['sill'])['ranges'],
                        dtype=np.float64)
    radius = float(plan['radius']) if plan.get('radius') else float(plan.get('radius_factor', 1.0)) * ranges[0]
    azimuth, dip, plunge = orientation_of(aniso)
    nudge = SECTOR_NUDGE_DEGREES if int(plan.get('sectors', 1)) > 1 else 0.0
    return g.NeighMoving.create(bool(cross_validation), int(plan['max_samples']), radius, int(plan['min_samples']),
                                int(plan.get('sectors', 1)), int(plan.get('max_per_sector') or plan['max_samples']),
                                coeffs=[1.0, ranges[1] / ranges[0], ranges[2] / ranges[0]],
                                angles=gst_angles(azimuth + nudge, dip, plunge))


def samples_used(dbin, target, model, neigh, *, tag='USED', nearest=False):
    """How many samples the search ``neigh`` keeps for each target of
    ``target`` (a grid, or the samples themselves for cross-validation), after
    every limit including the per-sector cap (0 where none). Read with
    ``test_neigh``, whose count is the kriging system's.

    It exists because gstlearn 1.11.1 compares the search's minimum with the
    samples inside the ellipse BEFORE the per-sector cap: a target whose
    sectors keep fewer than the minimum is estimated anyway (a cold test on
    2026-12-03 found 555 blocks kriged from 2 to 5 samples against a minimum
    of 6). Every function here that estimates compares this count with the
    plan's ``min_samples`` (:func:`short_of_minimum`) and leaves a target
    short of it unestimated. With ``nearest`` it also returns the distance
    to the nearest sample kept (NaN where none), in search-ellipse units."""
    g = gl()
    if g.test_neigh(dbin, target, model, neigh, g.NamingConvention(tag)) != 0:
        raise RuntimeError('gstlearn could not count the search')
    names = target.getAllNames()
    column = lambda suffix: next(n for n in names if n.startswith(f'{tag}.') and n.endswith(suffix))
    used = np.nan_to_num(np.asarray(target.getColumn(column('.Number')), dtype=np.float64)).astype(int)
    closest = np.asarray(target.getColumn(column('.MinDist')), dtype=np.float64) if nearest else None
    target.deleteColumns([f'{tag}.*'])
    return (used, closest) if nearest else used


def short_of_minimum(used, plan):
    """Targets whose search keeps fewer samples than the plan's minimum: the
    one rule every estimating function here applies to :func:`samples_used`."""
    return np.asarray(used) < int(plan['min_samples'])


def block_option(discretisation):
    """Block kriging over ``discretisation`` points along each axis."""
    g = gl()
    option = g.KrigOpt()
    option.setOptionCalcul(g.EKrigOpt.BLOCK, [int(n) for n in discretisation])
    return option


def krigtest(db, grid, model, neigh, block, option):
    """gstlearn's ``krigtest`` (ONE block's kriging system: the samples it
    chose, ``nbgh``; ``wgt``, ``lhs``, ``rhs``, ``var``) for the block of rank
    ``block`` in ``grid``. Every call here goes through this.

    gstlearn 1.11.1 answers rank 0 with the LAST block's system (measured
    2026-12-04: rank 0 and rank n-1 return the same samples and weights), so
    rank 0 is asked of a two-block copy of the grid shifted one block west,
    where the same block is rank 1 (the last). Blocks are axis-aligned
    (:func:`block_grid`); a rotated grid's rank 0 is refused. The copy
    carries no selection: a grid whose selection masks block 0 has its rank
    0 refused too (it is not a block of the estimate)."""
    g = gl()
    block = int(block)
    if block < 0 or block >= grid.getNSample():
        raise ValueError(f'block rank {block} is outside the grid (0 to {grid.getNSample() - 1})')
    if block != 0:
        return g.krigtest(db, grid, model, neigh, block, option, False)
    if any(abs(float(a)) > 0 for a in grid.getAngles()):
        raise ValueError('krigtest: rank 0 of a rotated grid cannot be asked (gstlearn 1.11.1 answers it '
                         'with the last block); pick another block')
    if not grid.isActive(0):
        raise ValueError('krigtest: block 0 is outside the grid\'s selection; pick an active block')
    size = [float(d) for d in grid.getDXs()]
    origin = [float(grid.getX0(i)) for i in range(3)]
    pair = g.DbGrid.create(nx=[2, 1, 1], dx=size, x0=[origin[0] - size[0], origin[1], origin[2]])
    return g.krigtest(db, pair, model, neigh, 1, option, False)


def kriging_quality(weights, lhs, rhs, block_variance):
    """The quality of ONE ordinary-kriged block from its system (no gstlearn):
    ``weights`` of the samples, ``lhs`` their covariance matrix, ``rhs`` their
    covariance with the block, ``block_variance`` the block's own.

    slope of regression = Cov(Z, Z*) / Var(Z*): 1 is conditionally unbiased.
    kriging efficiency  = (block variance - kriging variance) / block variance.
    """
    weights, rhs = np.asarray(weights, dtype=np.float64), np.asarray(rhs, dtype=np.float64)
    covariance = float(weights @ rhs)
    variance = float(weights @ np.asarray(lhs, dtype=np.float64) @ weights)
    kriging_variance = float(block_variance) - 2.0 * covariance + variance
    return {'samples': int(weights.size), 'slope_of_regression': covariance / variance if variance > 0 else float('nan'),
            'kriging_efficiency': (float(block_variance) - kriging_variance) / float(block_variance),
            'kriging_variance': kriging_variance, 'block_variance': float(block_variance),
            'negative_weight_sum': float(weights[weights < 0].sum()), 'weight_sum': float(weights.sum())}


def matrix(m):
    """A gstlearn matrix (a ``KrigTest`` result's ``wgt`` / ``lhs`` / ``rhs`` /
    ``var``) as a numpy array, read straight from its values. Never
    ``.toTL()``: that is only attached by ``import gstlearn.conv``, which needs
    pandas and scipy; without them it is a stub that returns None."""
    return np.array(m.getValues(False), dtype=float).reshape(m.getNRows(), m.getNCols())


def neighbourhood_analysis(db, grid, variogram, plans, blocks, *, discretisation=(4, 4, 2)):
    """Kriging neighbourhood analysis: for each candidate search ``plan`` and
    each test block (ranks in ``grid``: pick well-informed, average and poorly
    informed ones), the slope of regression, kriging efficiency, kriging
    variance and negative weights, read from the block's own kriging system.
    Raise ``max_samples`` until the slope and efficiency stop improving."""
    g = gl()
    model, option = gst_model(variogram), block_option(discretisation)
    rows = []
    for index, plan in enumerate(plans):
        neigh = search(variogram, plan)
        for block in blocks:
            res = krigtest(db, grid, model, neigh, block, option)
            row = {'plan': index, 'block': int(block), 'min_samples': plan['min_samples'],
                   'max_samples': plan['max_samples']}
            if res.nech < 1:
                rows.append({**row, 'samples': 0})
                continue
            rows.append({**row, **kriging_quality(matrix(res.wgt).ravel(), matrix(res.lhs),
                                                  matrix(res.rhs).ravel(),
                                                  float(matrix(res.var).ravel()[0]))})
    return rows


def krige_blocks(db, grid, variogram, *, passes=DEFAULT_PASSES, discretisation=(4, 4, 2), variable='grade'):
    """Ordinary block kriging with a multi-pass search. Returns, per block:
    ``estimate``, ``kriging_std``, ``search_pass`` (1-based; 0 = not
    estimated), ``samples`` and ``nearest`` (distance to the nearest sample
    used, in search-ellipse units of the pass). A block keeps the FIRST pass
    that estimated it.

    A pass's ``min_samples`` is ENFORCED here: gstlearn 1.11.1 kriges a block
    whose sectors keep fewer samples than the minimum (see
    :func:`samples_used`), so such a block is set back to unestimated and
    left to the next pass. ``below_minimum`` counts them by pass (``{'1':
    555}``): report it. Blocks still unestimated after the last pass have
    ``search_pass`` 0."""
    g = gl()
    model, option = gst_model(variogram), block_option(discretisation)
    n = grid.getNSample()
    out = {'estimate': np.full(n, np.nan), 'kriging_std': np.full(n, np.nan), 'search_pass': np.zeros(n, dtype=int),
           'samples': np.zeros(n, dtype=int), 'nearest': np.full(n, np.nan), 'below_minimum': {}}
    for number, plan in enumerate(passes, start=1):
        neigh = search(variogram, plan)
        tag = f'P{number}'
        if g.kriging(db, grid, model, neigh, True, True, False, option, g.NamingConvention(tag)) != 0:
            raise RuntimeError(f'gstlearn kriging failed on pass {number}')
        estimate = np.asarray(grid.getColumn(f'{tag}.{variable}.estim'))
        used, nearest = samples_used(db, grid, model, neigh, tag=f'N{number}', nearest=True)
        short = (out['search_pass'] == 0) & np.isfinite(estimate) & short_of_minimum(used, plan)
        out['below_minimum'][str(number)] = int(short.sum())
        fill = (out['search_pass'] == 0) & np.isfinite(estimate) & ~short
        out['estimate'][fill] = estimate[fill]
        out['kriging_std'][fill] = np.asarray(grid.getColumn(f'{tag}.{variable}.stdev'))[fill]
        out['samples'][fill] = used[fill]
        out['nearest'][fill] = nearest[fill]
        out['search_pass'][fill] = number
        grid.deleteColumns([f'{tag}.*'])      # or the next run reads this run's columns
    return out


def numpy_block(points, values, variogram, centre, size, *, discretisation=(4, 4, 2)):
    """ONE block by ordinary block kriging in plain numpy, from the samples
    given (no gstlearn): ``(estimate, kriging_std, explained)``, where
    ``explained`` is the block variance less the kriging variance (it depends
    only on the solve). Thirty lines a person can read, used by
    :func:`independent_check`. The block's own variance is averaged over the
    same nodes, which reads slightly high at a coarse discretisation
    (gstlearn uses a second, shifted set), so ``kriging_std`` is the looser
    of the three numbers."""
    points, values = np.asarray(points, dtype=np.float64), np.asarray(values, dtype=np.float64)
    steps = [(np.arange(n) + 0.5) / n - 0.5 for n in discretisation]
    inside = np.stack(np.meshgrid(*steps, indexing='ij'), axis=-1).reshape(-1, 3) * np.asarray(size, dtype=np.float64)
    nodes = np.asarray(centre, dtype=np.float64) + inside
    n = len(points)
    lhs = np.zeros((n + 1, n + 1))
    lhs[:n, :n] = model_covariance((points[:, None, :] - points[None, :, :]).reshape(-1, 3), variogram).reshape(n, n)
    lhs[:n, n] = lhs[n, :n] = 1.0
    smooth = {**variogram, 'nugget': 0.0}                    # a block average carries no nugget
    to_block = model_covariance((points[:, None, :] - nodes[None, :, :]).reshape(-1, 3), smooth).reshape(n, -1).mean(1)
    within = float(model_covariance((nodes[:, None, :] - nodes[None, :, :]).reshape(-1, 3), smooth).mean())
    solution = np.linalg.solve(lhs, np.r_[to_block, 1.0])
    weights, lagrange = solution[:n], solution[n]
    variance = within - float(weights @ to_block) - float(lagrange)
    return float(weights @ values), float(np.sqrt(max(variance, 0.0))), float(weights @ to_block + lagrange)


def independent_check(db, grid, variogram, plan, blocks, *, size, discretisation=(4, 4, 2), variable='grade'):
    """An independent second opinion on the engine: re-solve a sample of
    ``blocks`` (ranks in ``grid``) in plain numpy from the SAME samples
    gstlearn chose, and compare with gstlearn's own. Returns the largest
    relative difference of the estimate and of the variance explained (block
    variance less kriging variance): report it with every estimate. A difference beyond rounding
    means the installed gstlearn does not do what this file assumes: stop."""
    g = gl()
    model, option, neigh = gst_model(variogram), block_option(discretisation), search(variogram, plan)
    xyz = centroids(grid)
    points = np.column_stack([db.getColumn(axis) for axis in 'xyz'])
    values = np.asarray(db.getColumn(variable))
    worst_estimate = worst_explained = 0.0
    compared = 0
    for block in blocks:
        res = krigtest(db, grid, model, neigh, block, option)
        if res.nech < 2 or short_of_minimum(res.nech, plan):          # krige_blocks leaves these unestimated
            continue
        used = np.asarray(res.nbgh, dtype=int)
        weights = matrix(res.wgt).ravel()
        theirs = float(weights @ values[used])
        rhs, lhs = matrix(res.rhs).ravel(), matrix(res.lhs)
        their_explained = float(2 * weights @ rhs - weights @ lhs @ weights)
        ours, _std, our_explained = numpy_block(points[used], values[used], variogram, xyz[int(block)], size,
                                                discretisation=discretisation)
        worst_estimate = max(worst_estimate, abs(ours - theirs) / max(abs(theirs), 1e-12))
        worst_explained = max(worst_explained, abs(our_explained - their_explained) / max(abs(their_explained), 1e-12))
        compared += 1
    return {'blocks_compared': compared, 'largest_relative_difference_estimate': worst_estimate,
            'largest_relative_difference_variance_explained': worst_explained}


def nearest_neighbour(points, values, targets, *, scale=(1.0, 1.0, 1.0), chunk=2000):
    """The nearest-neighbour model: each target (block centroid) takes the
    value of its nearest composite, in plain numpy. ``scale`` divides each
    axis before the distance (an anisotropic nearest neighbour, in the local
    grid's axes). A declustered copy of the data at point support: the
    reference for global and swath bias, never for tonnage above a cutoff."""
    points = np.asarray(points, dtype=np.float64) / np.asarray(scale, dtype=np.float64)
    targets = np.asarray(targets, dtype=np.float64) / np.asarray(scale, dtype=np.float64)
    values, out = np.asarray(values, dtype=np.float64), np.empty(len(targets))
    for start in range(0, len(targets), int(chunk)):
        part = targets[start:start + chunk]
        out[start:start + chunk] = values[((part[:, None, :] - points[None, :, :]) ** 2).sum(axis=2).argmin(axis=1)]
    return out


def cross_validate(db, variogram, plan, *, by_hole=True, variable='grade'):
    """Cross-validation with the final variogram and search: each composite
    estimated from the others, leaving out its WHOLE HOLE when ``by_hole``
    (the db's code; composites down one hole flatter a leave-one-out).
    Returns the statistics and the per-sample errors. The plan's
    ``min_samples`` is enforced as in :func:`krige_blocks`: a sample whose
    search keeps fewer is not estimated (its error is NaN), and
    ``below_minimum`` counts those gstlearn had estimated anyway; they are
    part of ``not_estimated``."""
    g = gl()
    if by_hole:
        _hole_codes(db)                 # refuses, rather than gstlearn quietly leaving one out
    model, neigh = gst_model(variogram), search(variogram, plan, cross_validation=True)
    tag = 'XVH' if by_hole else 'XV1'
    # gstlearn makes each run's outputs the db's Z variables: name the target again, or a second run
    # cross-validates the first run's errors.
    db.setLocator(variable, g.ELoc.Z, cleanSameLocator=True)
    if g.xvalid(db, model, neigh, bool(by_hole), 1, 1, 0, g.KrigOpt(), g.NamingConvention(tag)) != 0:
        raise RuntimeError('gstlearn cross-validation failed')
    error = np.asarray(db.getColumn(f'{tag}.{variable}.esterr'), dtype=np.float64)        # estimate minus true
    standardised = np.asarray(db.getColumn(f'{tag}.{variable}.stderr'), dtype=np.float64)
    true = np.asarray(db.getColumn(variable))
    db.deleteColumns([f'{tag}.*'])
    db.setLocator(variable, g.ELoc.Z, cleanSameLocator=True)
    used = _xvalid_samples_used(db, model, search(variogram, plan), by_hole=by_hole, variable=variable)
    short = np.isfinite(error) & short_of_minimum(used, plan)
    error[short], standardised[short] = np.nan, np.nan
    ok = np.isfinite(error) & np.isfinite(true)
    estimate = true[ok] + error[ok]
    slope = float(np.cov(true[ok], estimate)[0, 1] / np.var(estimate, ddof=1)) if ok.sum() > 2 else float('nan')
    return {'by_hole': bool(by_hole), 'n': int(ok.sum()), 'not_estimated': int((~ok).sum()),
            'below_minimum': int(short.sum()),
            'mean_error': float(error[ok].mean()), 'rmse': float(np.sqrt((error[ok] ** 2).mean())),
            'mean_squared_standardised_error': float(np.nanmean(standardised[ok] ** 2)),
            'correlation': float(np.corrcoef(true[ok], estimate)[0, 1]), 'slope_true_on_estimate': slope,
            'errors': error, 'standardised_errors': standardised}


def _xvalid_samples_used(db, model, neigh, *, by_hole, variable):
    """The samples ``xvalid``'s search keeps for each composite, leaving out
    the composite itself (or its whole hole). ``test_neigh`` cannot count this
    directly: it ignores the cross-validation flags (on 1.11.1 it counts the
    target and its own hole), so each left-out group is counted against the
    others with a plain search (``neigh`` built without ``cross_validation``).
    Each count sees only the composites inside the search's bounding sphere
    (``getMaxRadius``), which the search can never reach past, so leaving one
    composite out at a time costs one small gstlearn call per composite."""
    g = gl()
    points = np.column_stack([np.asarray(db.getColumn(axis), dtype=np.float64) for axis in 'xyz'])
    values = np.asarray(db.getColumn(variable), dtype=np.float64)
    codes = _hole_codes(db) if by_hole else np.arange(len(values))
    reach = float(neigh.getMaxRadius()) * (1.0 + 1e-9)
    used = np.zeros(len(values), dtype=int)
    for code in np.unique(codes):
        out = codes == code
        group = points[out]
        lo, hi = group.min(axis=0) - reach, group.max(axis=0) + reach
        near = ~out & np.all((points >= lo) & (points <= hi), axis=1)
        if not near.any():
            continue                                   # nothing in reach: 0 samples
        target = g.Db.createFromSamples(int(out.sum()), g.ELoadBy.SAMPLE, group.ravel().tolist(),
                                        ['x', 'y', 'z'], ['x1', 'x2', 'x3'])
        rows = np.column_stack([points[near], values[near]])      # one row works too (make_db's columns need two)
        others = g.Db.createFromSamples(int(near.sum()), g.ELoadBy.SAMPLE, rows.ravel().tolist(),
                                        ['x', 'y', 'z', variable], ['x1', 'x2', 'x3', 'z1'])
        used[out] = samples_used(others, target, model, neigh)
    return used


def _hole_codes(db):
    """Each composite's hole code (``make_db``'s ``holes``). Leaving whole
    holes out without them would silently leave single composites out."""
    if 'hole' not in db.getAllNames():
        raise ValueError("cross-validation by hole needs each composite's hole: build the db with "
                         "make_db(..., holes=...), or pass by_hole=False to leave one composite out")
    return np.asarray(db.getColumn('hole'))


def swath(coordinate, values, *, width, weights=None, start=None):
    """Mean of ``values`` in slices of ``width`` along one ``coordinate``:
    ``[{'from', 'to', 'n', 'mean'}]``. Run it on the block estimates, the
    nearest-neighbour model and the (declustering-weighted) composites with
    the same ``width`` and ``start`` and plot the three together."""
    coordinate, values = np.asarray(coordinate, dtype=np.float64), np.asarray(values, dtype=np.float64)
    weights = np.ones_like(values) if weights is None else np.asarray(weights, dtype=np.float64)
    ok = np.isfinite(values) & np.isfinite(coordinate)
    start = float(np.floor(coordinate[ok].min() / width) * width) if start is None else float(start)
    index = np.floor((coordinate - start) / float(width)).astype(int)
    rows = []
    for i in range(int(index[ok].max()) + 1):
        pick = ok & (index == i)
        rows.append({'from': start + i * width, 'to': start + (i + 1) * width, 'n': int(pick.sum()),
                     'mean': float(np.average(values[pick], weights=weights[pick])) if pick.any() else None})
    return rows


def expected_block_variance(db, grid, variogram, plan, block, *, discretisation=(4, 4, 2)):
    """The variance of true block grades the variogram implies at this block
    size (the block-to-block covariance): what the estimates' variance is
    compared with. Krige's relationship in one number."""
    res = krigtest(db, grid, gst_model(variogram), search(variogram, plan), block, block_option(discretisation))
    return float(matrix(res.var).ravel()[0])


def validation_checks(estimate, nn, composites, weights, *, block_xyz, composite_xyz, swath_width,
                      block_variance=None, bias_tolerance=0.05, swath_tolerance=0.10, swath_min_n=30,
                      domain='all'):
    """The standard checks of a block model, as the ``checks`` list of a
    ``ModelRun`` of kind ``validation`` (each ``{'name', 'passed', 'value',
    'tolerance', 'detail'}``). The tolerances are parameters: state the ones
    you used; they are the user's to set, not this file's."""
    estimate, nn = np.asarray(estimate, dtype=np.float64), np.asarray(nn, dtype=np.float64)
    composites, weights = np.asarray(composites, dtype=np.float64), np.asarray(weights, dtype=np.float64)
    done = np.isfinite(estimate)
    declustered = float(np.average(composites, weights=weights))
    model_mean, nn_mean = float(estimate[done].mean()), float(np.nanmean(nn[done]))
    checks = [{'name': 'blocks estimated', 'passed': bool(done.all()), 'value': float(done.mean()), 'tolerance': 1.0,
               'detail': f'{int(done.sum())} of {done.size} blocks of domain {domain} carry an estimate'}]
    for name, reference in (('global bias against the declustered composite mean', declustered),
                            ('global bias against the nearest-neighbour model', nn_mean)):
        relative = model_mean / reference - 1.0
        checks.append({'name': name, 'passed': bool(abs(relative) <= bias_tolerance), 'value': relative,
                       'tolerance': bias_tolerance,
                       'detail': f'model mean {model_mean:.6g}, reference {reference:.6g}, naive composite mean '
                                 f'{float(composites.mean()):.6g}, at zero cutoff, domain {domain}'})
    for axis, label in enumerate(('easting', 'northing', 'elevation')):
        start = float(np.floor(min(block_xyz[:, axis].min(), composite_xyz[:, axis].min()) / swath_width[axis])
                      * swath_width[axis])
        model_rows = swath(block_xyz[done, axis], estimate[done], width=swath_width[axis], start=start)
        data_rows = swath(composite_xyz[:, axis], composites, width=swath_width[axis], weights=weights, start=start)
        worst, compared = 0.0, 0
        for m, d in zip(model_rows, data_rows):
            if m['mean'] is None or d['mean'] is None or d['n'] < swath_min_n or not d['mean']:
                continue
            compared += 1
            worst = max(worst, abs(m['mean'] / d['mean'] - 1.0))
        checks.append({'name': f'swath along {label}', 'passed': bool(compared > 0 and worst <= swath_tolerance),
                       'value': worst, 'tolerance': swath_tolerance,
                       'detail': f'largest relative gap between the model and the declustered composites over '
                                 f'{compared} slices of {swath_width[axis]:g} holding at least {swath_min_n} '
                                 f'composites; plot the slices'})
    if block_variance:
        ratio = float(estimate[done].var() / block_variance)
        checks.append({'name': 'smoothing against the expected block variance', 'passed': bool(0.6 <= ratio <= 1.1),
                       'value': ratio, 'tolerance': [0.6, 1.1],
                       'detail': 'variance of the block estimates over the block variance the variogram implies; '
                                 'well below 1 means the model is smoother than the ground, which distorts the '
                                 'grade-tonnage curve (below the mean: tonnage overstated, grade understated; '
                                 'above the mean: tonnage understated): correct for support or simulate'})
    return checks


def simulate(db, grid, gaussian_variogram, plan, *, weights=None, realisations=50, seed=20261203, bands=400,
             hermite=30, variable='grade', floor=0.0, cap=None):
    """Conditional simulation of grades at the grid's nodes.

    The composites are turned to Gaussian values by a Hermite anamorphosis
    fitted with the declustering ``weights``; ``gaussian_variogram`` is the
    variogram of those values (sill 1); turning bands simulates them,
    conditioned by simple kriging with mean 0; each realisation is
    back-transformed and clipped to ``[floor, cap]`` (state both). The grid
    should be FINE (several nodes per block each way): average the returned
    nodes into blocks with :func:`reblock` for block support. Returns
    ``[realisations, nodes]``. Same seed, same result.

    The plan's ``min_samples`` is enforced as in :func:`krige_blocks`: a node
    whose conditioning search keeps fewer samples (gstlearn 1.11.1 conditions
    it anyway; with none it draws it unconditionally, from the global
    distribution) is NaN in every realisation. Count them with
    ``np.isnan(nodes[0]).sum()``; :func:`uncertainty` reports the blocks they
    leave out. Simulate those parts with a wider pass, or state them as not
    simulated."""
    g = gl()
    values = np.asarray(db.getColumn(variable))
    anam = g.AnamHermite(int(hermite))
    w = np.ones_like(values) if weights is None else np.asarray(weights, dtype=np.float64)
    if anam.fitFromArray(values, w / w.sum()) != 0 or anam.rawToGaussian(db, variable) != 0:
        raise RuntimeError('gstlearn anamorphosis failed')
    db.setLocator(f'Y.{variable}', g.ELoc.Z, cleanSameLocator=True)
    try:
        model = gst_model(gaussian_variogram, mean=0.0)
        neigh = search(gaussian_variogram, plan)
        if g.simtub(db, grid, model, neigh, int(realisations), int(seed), int(bands)) != 0:
            raise RuntimeError('gstlearn turning bands failed')
        short = short_of_minimum(samples_used(db, grid, model, neigh, tag='SIMN'), plan)
        out = np.empty((int(realisations), grid.getNSample()))
        for i in range(int(realisations)):
            name = f'Simu.Y.{variable}' if realisations == 1 else f'Simu.Y.{variable}.S{i + 1}'
            anam.gaussianToRaw(grid, name)
            out[i] = np.asarray(grid.getColumn(f'Z.{name}'))
        grid.deleteColumns(['Simu.*', 'Z.Simu.*'])
        out[:, short] = np.nan
    finally:
        db.deleteColumns([f'Y.{variable}'])
        db.setLocator(variable, g.ELoc.Z, cleanSameLocator=True)
    return np.clip(out, floor, cap)


def reblock(nodes, counts, factor):
    """Average fine nodes (``[realisations, nx*ny*nz]``, x fastest) into
    blocks of ``factor`` nodes along each axis: block support."""
    nx, ny, nz = (int(c) for c in counts)
    fx, fy, fz = (int(f) for f in factor)
    cube = np.asarray(nodes).reshape(-1, nz, ny, nx)
    cube = cube.reshape(-1, nz // fz, fz, ny // fy, fy, nx // fx, fx).mean(axis=(2, 4, 6))
    return cube.reshape(cube.shape[0], -1)


def uncertainty(blocks, *, cutoff, block_volume, density=1.0):
    """P10 / P50 / P90 over the realisations of the tonnes, grade and metal
    above ``cutoff`` (percentiles: P10 is exceeded by 90% of realisations),
    and each block's probability of exceeding it. P10 to P90 is an 80%
    interval; a precision rule stated at 90% confidence uses P5 to P95. The
    blocks are selected on their simulated TRUE grades (perfect selection):
    selection on a future estimate recovers less (the information effect).
    Blocks :func:`simulate` left unsimulated (NaN) are left out of every sum
    and counted in ``blocks_not_simulated``: state it with the interval."""
    blocks = np.asarray(blocks, dtype=np.float64)
    missing = np.isnan(blocks).any(axis=0)
    above = np.nan_to_num(blocks, nan=-np.inf) >= float(cutoff)
    tonnes = above.sum(axis=1) * float(block_volume) * float(density)
    metal = np.where(above, blocks, 0.0).sum(axis=1) * float(block_volume) * float(density)
    grade = np.divide(metal, tonnes, out=np.full_like(metal, np.nan), where=tonnes > 0)
    def spread(v):
        p5, p10, p50, p90, p95 = (float(x) for x in np.nanpercentile(v, [5, 10, 50, 90, 95]))
        return {'p5': p5, 'p10': p10, 'p50': p50, 'p90': p90, 'p95': p95,
                'relative_half_range_80': (p90 - p10) / (2.0 * p50) if p50 else None,
                'relative_half_range_90': (p95 - p5) / (2.0 * p50) if p50 else None}
    return {'cutoff': float(cutoff), 'realisations': int(blocks.shape[0]), 'tonnes': spread(tonnes),
            'grade': spread(grade), 'metal': spread(metal), 'blocks_not_simulated': int(missing.sum()),
            'probability_above_cutoff': np.where(missing, np.nan, above.mean(axis=0))}


def cokrige_blocks(db, grid, plan_variogram, plan, *, variables, lag, n_lags, discretisation=(4, 4, 2)):
    """Ordinary block cokriging of ``variables`` (columns of ``db``, the first
    the primary; NaN where one is not measured). Fits a linear model of
    coregionalisation (nugget plus one spherical structure, omnidirectional)
    to the direct and cross variograms with gstlearn, which keeps each sill
    matrix positive semi-definite; the search comes from ``plan_variogram``.
    Returns the primary's estimate, its standard deviation and the fitted
    model's text: read it and state it. The plan's ``min_samples`` is
    enforced as in :func:`krige_blocks` (``below_minimum`` counts the blocks
    set back to unestimated). When every sample carries every
    variable this gains little over kriging each alone.

    The fit is automatic, omnidirectional and unconstrained: a first pass,
    not a model to file unread. ``fit_warning`` is set when the fitted total
    sill of a variable is not within a quarter of its variance; plot the fit
    over the experimental points, and for the estimate of record fit
    directional variograms with constraints."""
    g = gl()
    db.setLocators(list(variables), g.ELoc.Z, cleanSameLocator=True)
    try:
        vario = g.Vario.computeFromDb(g.VarioParam.createOmniDirection(nlag=int(n_lags), dlag=float(lag)), db)
        model = g.Model.createFromDb(db)
        if vario is None or model.fit(vario, types=[g.ECov.NUGGET, g.ECov.SPHERICAL]) != 0:
            raise RuntimeError('gstlearn could not fit the model of coregionalisation')
        model.setDriftIRF(0)
        neigh = search(plan_variogram, plan)
        g.kriging(db, grid, model, neigh, True, True, False, block_option(discretisation), g.NamingConvention('CK'))
        short = short_of_minimum(samples_used(db, grid, model, neigh, tag='CKN'), plan)     # see krige_blocks
        primary = variables[0]
        warning = None
        for i, name in enumerate(variables):
            variance, sill = float(np.nanvar(np.asarray(db.getColumn(name)))), float(model.getTotalSill(i, i))
            if variance > 0 and not 0.75 <= sill / variance <= 1.25:
                warning = (warning or '') + f'{name}: fitted total sill {sill:.4g} against variance {variance:.4g}. '
        estimate = np.asarray(grid.getColumn(f'CK.{primary}.estim'), dtype=np.float64)
        kriging_std = np.asarray(grid.getColumn(f'CK.{primary}.stdev'), dtype=np.float64)
        below = int((np.isfinite(estimate) & short).sum())
        estimate[short], kriging_std[short] = np.nan, np.nan
        out = {'estimate': estimate, 'kriging_std': kriging_std, 'model': model.toString(),
               'fit_warning': warning, 'below_minimum': below}
        grid.deleteColumns(['CK.*'])
        return out
    finally:
        db.setLocator(variables[0], g.ELoc.Z, cleanSameLocator=True)


# --------------------------------------------------------------------------- #
# The demo: a synthetic deposit with a known truth                              #
# --------------------------------------------------------------------------- #
def demo(seed=7):
    """Every function on a synthetic deposit (no key, no geoDB data), with the
    answers checked against the truth. Returns the summary it prints."""
    g = gl()
    rng = np.random.default_rng(seed)
    truth = {'nugget': 0.15, 'structures': [{'model': 'spherical', 'sill': 0.85, 'ranges': [120.0, 80.0, 25.0]}],
             'anisotropy': {'azimuth': 60.0, 'dip': 0.0, 'ranges': [120.0, 80.0, 25.0]}}
    fine = block_grid([5, 5, 2.5], [10, 10, 5], [50, 40, 20])
    g.simtub(None, fine, gst_model(truth, mean=0.0), None, 1, 4321)
    grade = np.exp(0.9 * np.asarray(fine.getColumn('Simu')) - 0.405)
    hx = np.r_[rng.uniform(20, 480, 60), 250 + rng.normal(0, 25, 25)]
    hy = np.r_[rng.uniform(20, 380, 60), 200 + rng.normal(0, 25, 25)]
    points, values, holes = [], [], []
    for hole, (x, y) in enumerate(zip(hx, hy)):
        ix, iy = int(np.clip(x // 10, 0, 49)), int(np.clip(y // 10, 0, 39))
        for iz in range(20):
            points.append((x, y, 2.5 + 5 * iz)); values.append(grade[ix + 50 * (iy + 40 * iz)]); holes.append(hole)
    points, values, holes = np.array(points), np.array(values), np.array(holes)
    cell = np.floor(points / [60.0, 60.0, 20.0]).astype(int)
    _, inverse, counts = np.unique(cell, axis=0, return_inverse=True, return_counts=True)
    weights = 1.0 / counts[inverse.ravel()]
    weights *= weights.size / weights.sum()
    variance = float(np.average((values - np.average(values, weights=weights)) ** 2, weights=weights))
    raw = {'nugget': 0.15 * variance, 'anisotropy': truth['anisotropy'],
           'structures': [{'model': 'spherical', 'sill': 0.85 * variance, 'ranges': [120.0, 80.0, 25.0]}]}
    out = {'gstlearn': g.__version__, 'composites': int(values.size), 'holes': int(holes.max() + 1),
           'naive_mean': float(values.mean()), 'declustered_mean': float(np.average(values, weights=weights)),
           'true_mean': float(grade.mean())}

    # the rotation and range conventions: gstlearn's model against the numpy reference, each shape
    vectors = rng.normal(0, 60, (200, 3))
    worst = 0.0
    for shape in SHAPES:
        check = {**truth, 'structures': [{**truth['structures'][0], 'model': shape}]}
        model = gst_model(check, mean=0.0)
        theirs = np.array([model.evalCov(g.SpacePoint([0.0, 0.0, 0.0]), g.SpacePoint([float(c) for c in v]))
                           for v in vectors])
        worst = max(worst, float(np.abs(theirs - model_covariance(vectors, check)).max()))
    out['convention_max_difference'] = worst

    db = make_db(points, values, holes=holes)
    blocks = block_grid([10, 10, 5], [20, 20, 10], [25, 20, 10])
    xyz = centroids(blocks)
    plans = [{'radius_factor': 1.25, 'min_samples': 4, 'max_samples': n, 'sectors': 8, 'max_per_sector': 4, 'sector_mode': 'minor_axis'}
             for n in (4, 8, 16, 24, 32)]
    kna = neighbourhood_analysis(db, blocks, raw, plans, [2512, 1287, 3730])
    out['kna'] = [{'max_samples': p['max_samples'],
                   'slope': float(np.nanmean([r.get('slope_of_regression', np.nan) for r in kna if r['plan'] == i])),
                   'efficiency': float(np.nanmean([r.get('kriging_efficiency', np.nan) for r in kna
                                                   if r['plan'] == i]))} for i, p in enumerate(plans)]
    passes = ({'radius_factor': 1.25, 'min_samples': 8, 'max_samples': 24, 'sectors': 8, 'max_per_sector': 4, 'sector_mode': 'minor_axis'},
              {'radius_factor': 2.5, 'min_samples': 4, 'max_samples': 24, 'sectors': 8, 'max_per_sector': 4, 'sector_mode': 'minor_axis'})
    kriged = krige_blocks(db, blocks, raw, passes=passes)
    nn = nearest_neighbour(points, values, xyz)
    out['independent_check'] = independent_check(db, blocks, raw, passes[0], range(0, 5000, 97), size=[20, 20, 10])
    block_truth = reblock(grade[None, :], [50, 40, 20], [2, 2, 2])[0]
    out['blocks'] = int(kriged['estimate'].size)
    out['by_pass'] = {str(k): int((kriged['search_pass'] == k).sum()) for k in (0, 1, 2)}
    out['below_minimum'] = kriged['below_minimum']
    out['model_mean'], out['nn_mean'] = float(np.nanmean(kriged['estimate'])), float(np.nanmean(nn))
    out['correlation_with_truth'] = float(np.corrcoef(block_truth, kriged['estimate'])[0, 1])
    cvv = expected_block_variance(db, blocks, raw, passes[0], 2512)
    out['checks'] = validation_checks(kriged['estimate'], nn, values, weights, block_xyz=xyz, composite_xyz=points,
                                      swath_width=(60.0, 60.0, 20.0), block_variance=cvv)
    for by_hole in (False, True):
        result = cross_validate(db, raw, passes[0], by_hole=by_hole)
        out['cross_validation_by_hole' if by_hole else 'cross_validation_leave_one_out'] = {
            k: v for k, v in result.items() if not isinstance(v, np.ndarray)}

    nodes = simulate(db, block_grid([5, 5, 2.5], [10, 10, 5], [50, 40, 20]), truth, passes[1], weights=weights,
                     realisations=20, cap=float(values.max()))
    simulated = reblock(nodes, [50, 40, 20], [2, 2, 2])
    spread = uncertainty(simulated, cutoff=1.0, block_volume=20 * 20 * 10)
    # Compare like with like: blocks left unsimulated (short of the minimum) leave every total.
    kept = ~np.isnan(simulated).any(axis=0)
    truth_kept, kriged_kept = block_truth[kept], kriged['estimate'][kept]
    true_metal = float((truth_kept * (truth_kept >= 1.0)).sum() * 4000)
    kriged_metal = float(np.nansum(kriged_kept * (kriged_kept >= 1.0)) * 4000)
    out['metal_above_cutoff'] = {'truth': true_metal, 'kriged': kriged_metal,
                                 'blocks_not_simulated': spread['blocks_not_simulated'], **spread['metal']}
    out['simulated_block_variance_over_truth'] = float(simulated[:, kept].var(axis=1).mean() / truth_kept.var())
    out['kriged_block_variance_over_truth'] = float(np.nanvar(kriged['estimate']) / block_truth.var())

    secondary = 0.6 * values + rng.normal(0, 0.2, values.size)
    primary = values.copy()
    primary[np.isin(holes, np.arange(0, 85, 2))] = np.nan            # half the holes: secondary only
    both = make_db(points, {'grade': primary, 'proxy': secondary}, holes=holes)
    alone = krige_blocks(make_db(points[np.isfinite(primary)], primary[np.isfinite(primary)]), blocks, raw,
                         passes=passes)
    co = cokrige_blocks(both, blocks, raw, passes[1], variables=['grade', 'proxy'], lag=15.0, n_lags=12)
    ok = np.isfinite(alone['estimate']) & np.isfinite(co['estimate'])
    out['cokriging'] = {'correlation_with_truth_kriging_alone': float(np.corrcoef(block_truth[ok],
                                                                                  alone['estimate'][ok])[0, 1]),
                        'correlation_with_truth_cokriging': float(np.corrcoef(block_truth[ok],
                                                                              co['estimate'][ok])[0, 1]),
                        'fit_warning': co['fit_warning']}
    return out


def main(argv):
    if '--demo' not in argv:
        sys.stderr.write(__doc__)
        return 2
    summary = demo()
    print(json.dumps(summary, indent=1, default=float))
    failed = [name for name, bad in (
        ('gstlearn version', summary['gstlearn'] != GSTLEARN_VERSION),
        ('rotation convention', summary['convention_max_difference'] > 1e-6),
        ('kriged model follows the truth', summary['correlation_with_truth'] < 0.5),
        ('independent numpy check', max(summary['independent_check']['largest_relative_difference_estimate'],
                                        summary['independent_check']['largest_relative_difference_variance_explained'])
         > 1e-6),
        ('global bias', not all(c['passed'] for c in summary['checks'] if c['name'].startswith('global bias'))),
    ) if bad]
    if failed:
        sys.stderr.write(f'demo self-check failed: {failed}\n')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
