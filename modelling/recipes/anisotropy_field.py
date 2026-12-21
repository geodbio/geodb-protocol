#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "numpy==2.5.5",
#     "scipy==1.18.1",
#     "gstlearn==1.11.1",
# ]
# ///
"""Reference helper: DYNAMIC ANISOTROPY for a folded or bent body (report
workflow Phase 4, plan "Dynamic anisotropy (R6)").

The search and variogram ellipsoid turn with the local geology instead of
holding one orientation for the whole deposit. geoDB runs none of this: your
AI runs it in its own sandbox, files the orientation field as an
``anisotropy_field`` model run (its ``field`` output, which geoDB draws as
ellipsoid glyphs in 3D) and the estimate names that run upstream.

    the geologist's interpretation, read from geoDB
        (structural-model-inputs/: contact orientations, fold planes and
         hinge lines, each tie saying who made it)
    -> normals_from_inputs() / axis_from_inputs()   the measured planes (and a fold axis)
    -> interpolate_normals()  the NORMAL VECTORS interpolated to a lattice
                              (never the angles: an azimuth wraps at 360)
    -> field_angles()         azimuth, dip, plunge per lattice point (geoDB's
                              convention; the fold axis, when stated, sets the
                              major axis)
    -> write_field()          the CSV geoDB checks and draws (role "field")
    -> krige_rotated()        ROUTE 1, teach first: block-by-block rotation,
                              one ordinary kriging per orientation bin
    -> krige_nostat()         ROUTE 2: one non-stationary model, the angles
                              read from the lattice, POINT support

Measured (gstlearn 1.11.1, 2 vCPU / 7 GB, a synthetic folded layer, 7,200
blocks, three seeds; ``ENGINES.md`` "Folded bodies"): the stationary model had
RMSE 0.31-0.36, both routes 0.22, correlation 0.58 -> 0.84, in 3 s (route 1)
and 6 s (route 2). The gain is on the LIMBS; at the hinge the stationary model
is as good: report hinge and limb separately. Grade-tonnage moved by only 1-2
tonnage points: claim a better local estimate and shape, never a better total.
NOT SPDE for an estimate (worse, 4 GB, needs Matern). NOT block discretisation
under NoStat (30x slower, no gain). Unfolding is a different method (tight
folds, thin tabular bodies): not here.

Conventions (geoDB's, the server's ``run_ellipsoids.CONVENTION``): X east, Y
north, Z up in the project local grid. ``azimuth`` = the major axis's bearing
clockwise from grid north; ``dip`` = its tilt below horizontal, positive DOWN;
``plunge`` = the turn of the other two axes about the major axis, clockwise
looking along it. ``ranges`` [major, semi-major, minor]. In gstlearn 1.11.1
these are ``angles = [90 - azimuth, dip, plunge]`` with ``ranges`` in the same
order (:func:`gst_angles`; MEASURED against gstlearn's own covariance, the
demo checks it again). Ranges are PRACTICAL ranges (gstlearn's default).

    uv run anisotropy_field.py --demo      # a synthetic fold drilled by INCLINED holes; no key, no geoDB data

It is a LIBRARY: it pulls nothing and files nothing. Every number (lattice
spacing, smoothing, bin width, search) is a parameter to propose with its
evidence; the person decides.
"""
import csv
import hashlib
import io
import json
import math
import sys
import time

import numpy as np

GSTLEARN_VERSION = '1.11.1'
#: The field file's columns (the server's ``run_ellipsoids.FIELD_COLUMNS``).
FIELD_COLUMNS = ('x', 'y', 'z', 'azimuth', 'dip', 'plunge')
RANGE_COLUMNS = ('range_major', 'range_semi', 'range_minor')
#: Orientation bins of route 1, degrees (measured: 2.5 lost nothing against the true field).
DEFAULT_BIN_DEGREES = 2.5
SHAPES = {'spherical': 'SPHERICAL', 'exponential': 'EXPONENTIAL', 'gaussian': 'GAUSSIAN'}


# ── the convention ──────────────────────────────────────────────────────────

def axes(azimuth=0.0, dip=0.0, plunge=0.0):
    """``(major, semi_major, minor)`` unit vectors for the stated angles:
    R = Rz(-azimuth) . Rx(-dip) . Ry(plunge) on major = +Y, semi = +X,
    minor = +Z (geoDB's ``run_ellipsoids.axes``, the same numbers)."""
    a, d, p = (math.radians(float(v or 0.0)) for v in (azimuth, dip, plunge))
    ca, sa, cd, sd, cp, sp = math.cos(a), math.sin(a), math.cos(d), math.sin(d), math.cos(p), math.sin(p)

    def rot(v):
        x, y, z = v
        x, z = x * cp + z * sp, -x * sp + z * cp
        y, z = y * cd + z * sd, -y * sd + z * cd
        x, y = x * ca + y * sa, -x * sa + y * ca
        return np.array([x, y, z])
    return rot((0.0, 1.0, 0.0)), rot((1.0, 0.0, 0.0)), rot((0.0, 0.0, 1.0))


def angles_from_axes(major, minor):
    """``(azimuth, dip, plunge)`` of the frame whose major and minor axes are
    given (unit vectors; the semi-major axis completes it). The major axis is
    turned to point down (dip >= 0); a horizontal one to an azimuth below 180."""
    major = np.asarray(major, dtype=float)
    minor = np.asarray(minor, dtype=float)
    major = major / np.linalg.norm(major)
    if major[2] > 1e-12 or (abs(major[2]) <= 1e-12 and math.atan2(major[0], major[1]) < 0):
        major = -major
    dip = math.degrees(math.asin(max(-1.0, min(1.0, -major[2]))))
    azimuth = math.degrees(math.atan2(major[0], major[1])) % 360.0
    _m, semi0, minor0 = axes(azimuth, dip, 0.0)
    minor = minor - (minor @ major) * major
    minor = minor / np.linalg.norm(minor)
    # plunge: the turn about the major axis that takes minor0 to minor (clockwise looking along it)
    plunge = math.degrees(math.atan2(minor @ semi0, minor @ minor0))
    if plunge > 90.0:
        plunge -= 180.0
    elif plunge < -90.0:
        plunge += 180.0
    return azimuth, dip, plunge


def gst_angles(azimuth, dip=0.0, plunge=0.0):
    """geoDB's angles as gstlearn 1.11.1's rotation, ranges [major, semi,
    minor] in the same order. MEASURED 2026-12-20: equal covariances on four
    random orientations, error 0.0; the demo re-checks it on every run."""
    return [90.0 - float(azimuth), float(dip), float(plunge)]


# ── the orientation field from the interpretation ───────────────────────────

def normals_from_inputs(tables):
    """Points and upward unit NORMALS of every measured plane in a
    ``structural-model-inputs`` answer's ``tables`` (``contact_orientations``,
    and the planes of ``folds`` / ``other_features``): ``(points n x 3,
    normals n x 3, rows used)``. A row without a position or an orientation
    is skipped (and counted); nothing is guessed."""
    rows = list(tables.get('contact_orientations') or [])
    for group in ('folds', 'other_features'):
        for feature in tables.get(group) or []:
            rows += feature.get('planes') or []
    pts, nrm, skipped = [], [], 0
    for r in rows:
        x, y, z = r.get('X'), r.get('Y'), r.get('Z')
        n = (r.get('nx'), r.get('ny'), r.get('nz'))
        if None in (x, y, z) or None in n:
            skipped += 1
            continue
        v = np.asarray(n, dtype=float)
        if not np.isfinite(v).all() or np.linalg.norm(v) == 0:
            skipped += 1
            continue
        v = v / np.linalg.norm(v)
        pts.append((float(x), float(y), float(z)))
        nrm.append(v if v[2] >= 0 else -v)
    return np.asarray(pts, dtype=float).reshape(-1, 3), np.asarray(nrm, dtype=float).reshape(-1, 3), skipped


def axis_from_inputs(tables):
    """The mean fold-axis direction of the ``folds`` hinge-line measurements
    (a unit vector pointing down), or None when none is stated."""
    vecs = []
    for feature in tables.get('folds') or []:
        for line in feature.get('lines') or []:
            v = line.get('vector')
            if v and None not in v:
                v = np.asarray(v, dtype=float)
                v = v / np.linalg.norm(v)
                vecs.append(v if v[2] <= 0 else -v)
    if not vecs:
        return None
    m = np.mean(vecs, axis=0)
    return m / np.linalg.norm(m)


def interpolate_normals(points, normals, targets, *, smoothing=1.0, kernel='linear'):
    """Upward unit normals at ``targets``: a radial-basis interpolation of the
    normal's COMPONENTS (never of the angles: an azimuth wraps at 360), then
    renormalised. Measured: 80 noisy dips (4 degrees) gave an estimate within
    0.002 RMSE of the true field's."""
    from scipy.interpolate import RBFInterpolator
    rb = RBFInterpolator(np.asarray(points, float), np.asarray(normals, float), kernel=kernel, smoothing=smoothing)
    n = rb(np.asarray(targets, float))
    n[:, 2] = np.abs(n[:, 2]) + 1e-12
    return n / np.linalg.norm(n, axis=1)[:, None]


def field_angles(normals, *, axis=None):
    """``(azimuth, dip, plunge)`` arrays: the minor axis is the layer's
    NORMAL; the major axis is the fold axis projected into the layer when one
    is given, else the layer's strike (horizontal)."""
    out = np.zeros((len(normals), 3))
    for i, n in enumerate(np.asarray(normals, float)):
        if axis is not None:
            major = np.asarray(axis, float) - (np.asarray(axis, float) @ n) * n
        else:
            major = np.cross([0.0, 0.0, 1.0], n)
        if np.linalg.norm(major) < 1e-9:           # a flat layer with no axis: north
            major = np.array([0.0, 1.0, 0.0])
        out[i] = angles_from_axes(major / np.linalg.norm(major), n)
    return out[:, 0], out[:, 1], out[:, 2]


def lattice(lo, hi, spacing):
    """Lattice points from ``lo`` to ``hi`` (each a 3-vector) at ``spacing``
    (a number or a 3-vector), x fastest. Keep the spacing at most a third of the
    range ACROSS the layer (measured: coarser lost accuracy, finer bought nothing)."""
    sp = np.broadcast_to(np.asarray(spacing, float), (3,))
    axes_ = [np.arange(lo[i], hi[i] + sp[i] / 2, sp[i]) for i in range(3)]
    z, y, x = np.meshgrid(axes_[2], axes_[1], axes_[0], indexing='ij')
    return np.c_[x.ravel(), y.ravel(), z.ravel()]


def write_field(xyz, angles, *, ranges=None):
    """The field as the CSV geoDB checks and draws (an output with
    ``"role": "field"``): ``(bytes, sha256)``. Upload the bytes as a project
    file, then name it in the manifest with that hash."""
    az, dip, pl = angles
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator='\n')
    w.writerow(FIELD_COLUMNS + (RANGE_COLUMNS if ranges is not None else ()))
    for i, p in enumerate(np.asarray(xyz, float)):
        row = [f'{p[0]:.3f}', f'{p[1]:.3f}', f'{p[2]:.3f}', f'{az[i]:.3f}', f'{dip[i]:.3f}', f'{pl[i]:.3f}']
        if ranges is not None:
            r = np.asarray(ranges, float)
            r = r[i] if r.ndim == 2 else r
            row += [f'{v:.3f}' for v in r]
        w.writerow(row)
    data = buf.getvalue().encode('utf-8')
    return data, hashlib.sha256(data).hexdigest()


def bin_keys(angles, step=DEFAULT_BIN_DEGREES):
    """One key per target: its orientation rounded to ``step`` degrees (the
    groups of route 1). Bins on the major axis and the normal as unit vectors
    snapped to the step, so an azimuth near 0 and near 360 fall together."""
    az, dip, pl = (np.asarray(a, float) for a in angles)
    keys = []
    for a, d, p in zip(az, dip, pl, strict=True):
        a2, d2, p2 = (round(v / step) * step for v in angles_from_axes(*_major_minor(a, d, p)))
        a2 %= 360.0
        if d2 == 0 and a2 >= 180.0:
            # A horizontal axis at azimuth a and a + 180 is the same axis; turning
            # it round mirrors the turn about it, so the plunge changes sign too.
            a2, p2 = a2 - 180.0, -p2
        keys.append((a2, d2, p2 + 0.0))
    return keys


def _major_minor(a, d, p):
    major, _semi, minor = axes(a, d, p)
    return major, minor


# ── gstlearn ────────────────────────────────────────────────────────────────

def gl():
    import gstlearn
    gstlearn.defineDefaultSpace(gstlearn.ESpaceType.RN, 3)      # FIRST: the 3D trap
    return gstlearn


def gst_model(variogram, angles):
    """The variogram (``parameters`` of a variogram run: nugget, structures
    with model / sill / ranges) as a gstlearn model turned to ``angles``
    (azimuth, dip, plunge). Ordinary kriging (constant unknown mean)."""
    g = gl()
    model = None
    for s in variogram['structures']:
        cov = getattr(g.ECov, SHAPES[s['model']])
        ranges = [float(r) for r in s['ranges']] + [float(s['ranges'][-1])] * (3 - len(s['ranges']))
        if model is None:
            model = g.Model.createFromParam(cov, ranges=ranges, sill=float(s['sill']), angles=gst_angles(*angles))
        else:
            model.addCovFromParam(cov, ranges=ranges, sill=float(s['sill']), angles=gst_angles(*angles))
    if float(variogram.get('nugget') or 0.0) > 0:
        model.addCovFromParam(g.ECov.NUGGET, sill=float(variogram['nugget']))
    model.setDriftIRF(0)
    return model


def _db(points, values):
    g = gl()
    db = g.Db.create()
    db['x'], db['y'], db['z'] = points[:, 0], points[:, 1], points[:, 2]
    db['v'] = values
    db.setLocators(['x', 'y', 'z'], g.ELoc.X)
    db.setLocator('v', g.ELoc.Z)
    return db


def _neigh(plan):
    g = gl()
    return g.NeighMoving.create(False, int(plan['max_samples']), float(plan['radius']), int(plan.get('min_samples', 1)),
                                1, 0, coeffs=[1, 1, 1], angles=[0, 0, 0])


def krige_rotated(points, values, grid, inside, block_angles, variogram, plan, *, step=DEFAULT_BIN_DEGREES,
                  block=None):
    """ROUTE 1 (teach first): block-by-block rotation. ``grid`` a gstlearn
    ``DbGrid`` of the blocks (x fastest), ``inside`` a mask of the blocks to
    estimate, ``block_angles`` (azimuth, dip, plunge) arrays per grid node.
    The blocks are grouped by orientation (``step`` degrees) and each group is
    kriged with the model turned to it, the others masked out (``ELoc.SEL``).
    ``plan``: ``max_samples``, ``min_samples``, ``radius`` of an isotropic
    search (or turn the search with the model, as your search plan says).
    ``block``: a discretisation like ``[3, 3, 2]`` for block support (point
    support when None). Returns ``(estimates per node, groups)``. Look at a
    section for seams between groups and report them."""
    g = gl()
    db = _db(np.asarray(points, float), np.asarray(values, float))
    opt = g.KrigOpt()
    if block is not None:
        opt.setOptionCalcul(g.EKrigOpt.BLOCK, list(block))
    inside = np.asarray(inside, bool)
    keys = bin_keys(block_angles, step)
    est = np.full(len(inside), np.nan)
    groups = sorted({k for k, i in zip(keys, inside, strict=True) if i})
    key_arr = np.array([hash(k) for k in keys])
    for key in groups:
        sel = inside & (key_arr == hash(key))
        grid['sel'] = sel.astype(float)
        grid.setLocator('sel', g.ELoc.SEL)
        g.kriging(db, grid, gst_model(variogram, key), _neigh(plan), flag_est=True, flag_std=False, krigopt=opt,
                  namconv=g.NamingConvention('ROT'))
        est[sel] = np.asarray(grid.getColumn('ROT.v.estim'))[sel]
        grid.deleteColumns(['ROT*'])
    return est, len(groups)


def krige_nostat(points, values, grid, inside, lattice_grid_spec, lattice_angles, variogram, plan):
    """ROUTE 2: ONE non-stationary model whose angles are read from a lattice
    (a gstlearn ``DbGrid``: ``lattice_grid_spec`` = ``(nx, dx, x0)``, angles in
    DEGREES in gstlearn's convention per node), POINT support (block
    discretisation under NoStat is 30x slower and bought nothing). Trap
    (1.11.1): the MODEL-level ``makeAngleNoStatDb`` silently does nothing; this
    uses the covariance level, and checks the model says it is non-stationary."""
    g = gl()
    db = _db(np.asarray(points, float), np.asarray(values, float))
    nx, dx, x0 = lattice_grid_spec
    lat = g.DbGrid.create(nx=list(nx), dx=list(dx), x0=list(x0))
    a, b, c = np.asarray([gst_angles(*t) for t in zip(*lattice_angles, strict=True)]).T
    lat['a0'], lat['a1'], lat['a2'] = a, b, c
    model = gst_model(variogram, (0.0, 0.0, 0.0))
    for i in range(model.getNCov()):
        cv = model.getCovAniso(i)
        if cv.getType() == g.ECov.NUGGET:
            continue
        cv.attachNoStatDb(lat)
        for index, name in enumerate(('a0', 'a1', 'a2')):
            cv.makeAngleNoStatDb(name, index)
    if 'Angle' not in model.toString():
        raise RuntimeError('the model did not take the angle field (gstlearn trap: attach it at the covariance level)')
    grid['sel'] = np.asarray(inside, bool).astype(float)
    grid.setLocator('sel', g.ELoc.SEL)
    g.kriging(db, grid, model, _neigh(plan), flag_est=True, flag_std=False, krigopt=g.KrigOpt(),
              namconv=g.NamingConvention('NS'))
    est = np.asarray(grid.getColumn('NS.v.estim'), float)
    grid.deleteColumns(['NS*'])
    return est


# ── the demo: a synthetic fold drilled by INCLINED holes ─────────────────────

LAM, AMP, THK, LX, LY = 300.0, 40.0, 24.0, 400.0, 300.0
R_ALONG, R_ACROSS, PRACT_K = 180.0, 24.0, 2.995732


def _surf(x):
    return AMP * np.cos(2 * np.pi * x / LAM)


def _slope(x):
    return -AMP * 2 * np.pi / LAM * np.sin(2 * np.pi * x / LAM)


def _inbody(x, y, z):
    return (np.abs(z - _surf(x)) <= THK / 2) & (x >= 0) & (x <= LX) & (y >= 0) & (y <= LY)


class _Truth:
    """An exponential-covariance field in UNFOLDED coordinates (arclength along
    the fold, y, height above the layer), lognormal grades. Invented."""

    def __init__(self, seed, nfeat=3000, sd=0.45):
        r = np.random.default_rng(seed)
        a = np.array([R_ALONG, R_ALONG, R_ACROSS]) / PRACT_K
        z = r.standard_normal((nfeat, 3))
        g_ = np.abs(r.standard_normal((nfeat, 1)))
        self.w, self.ph, self.n, self.sd = z / g_ / a, r.uniform(0, 2 * np.pi, nfeat), nfeat, sd
        xs = np.linspace(-20, LX + 20, 8001)
        ds = np.sqrt(1 + _slope(xs) ** 2)
        self._xs, self._arc = xs, np.concatenate([[0], np.cumsum((ds[1:] + ds[:-1]) / 2 * np.diff(xs))])

    def grade(self, x, y, z):
        u = np.c_[np.interp(x, self._xs, self._arc), y, z - _surf(x)]
        f = np.sqrt(2.0 / self.n) * np.cos(u @ self.w.T + self.ph).sum(1)
        return np.exp(self.sd * f - self.sd ** 2 / 2)


def _inclined_holes(seed, spacing=40.0, step=2.0, dip=60.0, azimuth=90.0):
    """Holes dipping ``dip`` degrees toward ``azimuth`` (across the fold), 2 m
    composites where they cross the layer."""
    r = np.random.default_rng(seed + 1000)
    gx, gy = np.meshgrid(np.arange(0, LX + 40, spacing), np.arange(20, LY, spacing))
    hx, hy = gx.ravel() + r.uniform(-8, 8, gx.size), gy.ravel() + r.uniform(-8, 8, gx.size)
    d = np.array([math.sin(math.radians(azimuth)) * math.cos(math.radians(dip)),
                  math.cos(math.radians(azimuth)) * math.cos(math.radians(dip)), -math.sin(math.radians(dip))])
    rows = []
    for h, (x0, y0) in enumerate(zip(hx, hy, strict=True)):
        top = AMP + THK + 10.0
        t = np.arange(step / 2, 3 * (top + AMP + THK), step)
        p = np.c_[x0 + t * d[0], y0 + t * d[1], top + t * d[2]]
        k = _inbody(p[:, 0], p[:, 1], p[:, 2])
        rows += [(h, *q) for q in p[k]]
    a = np.array(rows)
    return a[:, 0].astype(int), a[:, 1:4]


def demo(seed=1):
    """Every function on a synthetic fold drilled by inclined holes, with a
    known truth: the convention check, the field from noisy measured dips,
    route 1 and route 2 against the stationary model, hinge and limb apart."""
    g = gl()
    t0 = time.time()
    # 1. the convention, re-checked against gstlearn's own covariance
    rng = np.random.default_rng(seed)
    h = rng.normal(0, 40, (100, 3))
    worst = 0.0
    for angles in ((20, 10, 0), (45, 30, 20), (300, 70, -35)):
        major, semi, minor = axes(*angles)
        lag = np.sqrt((h @ major / 100) ** 2 + (h @ semi / 50) ** 2 + (h @ minor / 10) ** 2)
        mine = np.exp(-PRACT_K * lag)
        m = g.Model.createFromParam(g.ECov.EXPONENTIAL, ranges=[100, 50, 10], sill=1.0, angles=gst_angles(*angles))
        d1 = g.Db.createFromSamples(1, g.ELoadBy.SAMPLE, [0.0, 0.0, 0.0], ['x', 'y', 'z'], ['x1', 'x2', 'x3'])
        d2 = g.Db.create()
        d2['x'], d2['y'], d2['z'] = h[:, 0], h[:, 1], h[:, 2]
        d2.setLocators(['x', 'y', 'z'], g.ELoc.X)
        theirs = np.asarray(m.evalCovMat(d1, d2).getValues(), float).ravel()
        worst = max(worst, float(np.abs(theirs - mine).max()))
    # 2. the data: a fold, inclined holes, noisy oriented-core dips at 80 composites
    truth = _Truth(seed)
    holes, pts = _inclined_holes(seed)
    vals = truth.grade(*pts.T) + rng.normal(0, 0.05, len(pts))
    k = rng.choice(len(pts), min(80, len(pts)), replace=False)
    th = np.arctan(_slope(pts[k, 0])) + np.radians(rng.normal(0, 4, len(k)))
    meas = np.c_[-np.sin(th), np.radians(rng.normal(0, 4, len(k))), np.cos(th)]
    meas /= np.linalg.norm(meas, axis=1)[:, None]
    # 3. the blocks and their truth
    dx, nx = (10.0, 10.0, 4.0), (40, 30, 26)
    x0 = (5.0, 5.0, -AMP - THK / 2 + 2.0)
    gz, gy, gx = (a.ravel() for a in np.meshgrid(*[x0[i] + dx[i] * np.arange(nx[i]) for i in (2, 1, 0)],
                                                  indexing='ij'))
    inside = _inbody(gx, gy, gz)
    true_block = truth.grade(gx[inside], gy[inside], gz[inside])
    grid = g.DbGrid.create(nx=list(nx), dx=list(dx), x0=list(x0))
    variance = float(np.var(vals))
    vario = {'nugget': 0.05 * variance,
             'structures': [{'model': 'exponential', 'sill': 0.95 * variance, 'ranges': [R_ALONG, R_ALONG, R_ACROSS]}]}
    plan = {'max_samples': 24, 'min_samples': 4, 'radius': 150.0}
    # 4. the field at the blocks, from the measured dips (axis along y, the fold's)
    normals = interpolate_normals(pts[k], meas, np.c_[gx, gy, gz])
    az, dip, pl = field_angles(normals, axis=np.array([0.0, 1.0, 0.0]))
    hinge = np.abs(np.degrees(np.arctan(_slope(gx[inside])))) < 10
    limb = np.abs(np.degrees(np.arctan(_slope(gx[inside])))) >= 30

    def score(est):
        e = est[inside] - true_block
        rm = lambda m: float(np.sqrt(np.nanmean(e[m] ** 2)))  # noqa: E731
        return {'rmse': rm(np.ones_like(e, bool)), 'hinge': rm(hinge), 'limb': rm(limb),
                'r': float(np.corrcoef(est[inside][np.isfinite(est[inside])],
                                       true_block[np.isfinite(est[inside])])[0, 1])}
    out = {'gstlearn': g.__version__ if hasattr(g, '__version__') else GSTLEARN_VERSION,
           'convention_max_error': worst, 'holes': int(holes.max() + 1), 'composites': int(len(pts)),
           'blocks': int(inside.sum())}
    t = time.time()
    stationary, _n = krige_rotated(pts, vals, grid, inside, (np.full(len(gx), 0.0), np.zeros(len(gx)),
                                                             np.zeros(len(gx))), vario, plan)
    out['stationary'] = {**score(stationary), 'seconds': round(time.time() - t, 1)}
    t = time.time()
    rotated, groups = krige_rotated(pts, vals, grid, inside, (az, dip, pl), vario, plan)
    out['route1_block_by_block'] = {**score(rotated), 'groups': groups, 'seconds': round(time.time() - t, 1)}
    t = time.time()
    lat_pts = lattice((-20, -20, -AMP - THK), (LX + 20, LY + 20, AMP + THK), (10, 10, 6))
    lat_n = interpolate_normals(pts[k], meas, lat_pts)
    lat_angles = field_angles(lat_n, axis=np.array([0.0, 1.0, 0.0]))
    spec = ([len(np.unique(lat_pts[:, i])) for i in range(3)], [10, 10, 6], [-20, -20, -AMP - THK])
    nostat = krige_nostat(pts, vals, grid, inside, spec, lat_angles, vario, plan)
    out['route2_nostat_point'] = {**score(nostat), 'lattice_points': int(len(lat_pts)),
                                  'seconds': round(time.time() - t, 1)}
    data, digest = write_field(lat_pts[::50], tuple(a[::50] for a in lat_angles), ranges=[R_ALONG, R_ALONG, R_ACROSS])
    out['field_file'] = {'rows': data.count(b'\n') - 1, 'sha256': digest}
    out['seconds'] = round(time.time() - t0, 1)
    return out


def main(argv):
    if '--demo' in argv:
        seed = int(argv[argv.index('--seed') + 1]) if '--seed' in argv else 1
        print(json.dumps(demo(seed), indent=1))  # noqa: T201 — a script: its demo prints its answer
        return 0
    print(__doc__)  # noqa: T201
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
