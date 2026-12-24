#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "numpy==2.2.5",
#     "scipy==1.16.2",
#     "pyarrow==24.0.0",
# ]
# ///
"""Reference helper: a fitted 3D variogram of drill composites, filed as a
model run of kind variogram.

Two ways to use it. As a LIBRARY: download it beside your own script and
import its functions (``PairSet``, ``experimental``, ``frame_variograms``, ``fit``,
``fit_frame``, ``decluster``, ``normal_score``, ``scan_azimuths``,
``model_gamma``); each is tested on synthetic data with known answers in
geoDB's own test suite. As a RECIPE: it pulls one element's laboratory values
and the drill samples' desurveyed positions, composites them, fits the
variogram and files it.

    pull the samples' positions and one element's laboratory values
    -> fixed-length composites down each hole (optionally only the samples of
       one domain, tagged by domain_coding.py)
    -> declustered statistics (cell declustering) and a transform
       (normal score by default)
    -> experimental variograms along the major, semi-major and minor axes of
       one orientation, plus a downhole variogram
    -> ONE joint fit of a nested model (nugget + one or more structures) to
       all four, each direction fitted only up to its own max fit lag, the
       downhole lags fitted over each pair's real 3D vector, and the total
       sill tied to the declustered variance of the values fitted
    -> a ModelRun of kind variogram (dry run first), or offline a re-run

It is re-runnable as written: every setting comes from the parameters, every
input from the API pulls it makes, the key from the environment.

    export GEODB_SESSION_KEY=...        # or GEODB_TOKEN for a key of your own
    uv run variogram.py parameters.json

Nothing is written to geoDB before the user says yes. A run first builds
and checks, keeps what it would file in the working folder, and sends the
server's DRY RUN of each write: it prints what would be written, every
warning and every failed check, and stops. Show the user; after their yes,
run it again with ``--confirm <the token it printed>``: it rebuilds,
refuses if the output or its target differs from the one shown (the data
or the settings changed), uploads, dry runs the last write and files it. If that last dry
run warns, it stops again; after the user accepts, add ``--accept-warnings
<the codes they accepted>`` (the uploaded files are re-used, never sent twice). ``"dry_run": true`` in
the parameters builds and checks with nothing sent at all.

Offline, with no key (an audit package):

    uv run variogram.py parameters.json --inputs ./snapshot/ [--check-against manifest.json]

parameters.json, at least: {"project": 123, "element": "Au"}.

Conventions (state them with any numbers you carry over). X east, Y north, Z
up, in the project local grid's unit. The orientation is the major axis's
``azimuth`` (degrees clockwise from grid north) and ``dip`` (degrees below
horizontal), and ``plunge``: the turn of the semi-major and minor axes about
the major axis, degrees, clockwise looking along it. At ``plunge`` 0 (the
default) the semi-major axis is horizontal, 90 degrees clockwise of the
major; the minor axis is perpendicular to both. A body that dips, with a long
axis that is neither its strike nor its dip line, needs all three:
``plane_angles`` gives them from the plane and the long axis in it. That is
the grade-shell recipe's ``anisotropy`` convention (and the one geoDB draws
ellipsoids in), so the fitted ``anisotropy`` feeds it as is. Each structure's ``ranges`` are [major, semi-major, minor]. Spherical
ranges are the distance where the structure reaches its sill; exponential and
Gaussian ranges are PRACTICAL ranges (95% of the sill: ``1 - exp(-k h / a)``
and ``1 - exp(-(k h / a)^2)`` with gstlearn's own ``k``,
``PRACTICAL_RANGE_SCALE``), so a range fitted here means the same curve in
gstlearn. Each experimental lag counts the pairs whose separation is
nearest to it (within the lag tolerance); ``gamma`` is half the mean squared
difference.

Why a joint fit over real vectors: a downhole variogram of an inclined hole
does not lie along any one axis, so its lags are compared with the model
evaluated at the pairs' own 3D separation vectors (a sample of up to
``keep`` per lag), never at a distance along a single axis. Long lags of a
direction are reported but only lags up to its ``max_fit_lag`` are fitted:
past that a direction's pairs come from fewer holes and its gamma wanders.
The total sill is tied to the declustered variance so the fit cannot trade
sill against range.

A fitted variogram is an interpretation for the user to review, not a
resource estimate; on two-population data or erratic variograms say so and
do not file a fit nobody would defend.

geoDB runs no geostatistics itself (its in-app assistant's fit was removed
2026-12-20): this file is tested code your AI runs in its own sandbox, and
geoDB never runs it.
"""
import hashlib
import json
import math
import os
import platform
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone

import numpy as np

RECIPE_VERSION = '1.3'

DEFAULTS = {
    'project': None,            # the project id (required)
    'element': None,            # for example "Au" (required); the variable
    'units': 'ppm',             # the values' units after conversion: ppm, ppb, pct or g/t
    'name': None,               # the model run's name (default: "<element> variogram")
    'run': None,                # an existing variogram ModelRun id: file this as its next version
    'made_by': None,
    'dry_run': False,
    'source_type': 'lab',       # laboratory values only (never pool field XRF silently)
    'sample_set': None,         # one sampling pass, its id or exact name; required when the project has several
    'composite_length': 2.0,    # metres down the hole
    'min_coverage': 0.5,        # the share of a composite's length its valued samples must cover, else it is dropped
    'bdl': 'half',              # a below-detection result counts as half its detection limit
    'merge_strategy': 'high',   # several results for one sample: the highest
    'domain_file': None,        # a tags file written by domain_coding.py (CSV or Parquet: id + domain columns)
    'domain_column': 'domain',  # the tag column in that file
    'domain': None,             # keep only the samples tagged with this value; None = every sample
    'transform': 'normal_score',  # 'normal_score', 'log10' or 'none'
    'floor': 1e-3,              # added before a log
    'decluster_cell': None,     # the declustering cell in grid units; None = the size giving the lowest mean
    'azimuth': None,            # the major axis (degrees clockwise from grid north); None = scanned at "dip"
    'dip': 0.0,                 # its tilt, degrees below horizontal
    'plunge': 0.0,              # the turn of the other two axes about it, degrees, clockwise looking along it
    'scan_step': 15.0,          # the azimuth scan's step when azimuth is None
    'lag': None,                # the directional lag; None = the median distance to the nearest other hole
    'n_lags': 12,
    'lag_tolerance': None,      # None = half the lag
    'angle_tolerance': 22.5,
    'bandwidth': None,          # None = 1.5 lags
    'downhole_lag': None,       # None = the composite length
    'downhole_lags': 15,
    'max_fit_lag': None,        # {"major":, "semi":, "minor":, "downhole":}; a missing one = 2/3 of its lags
    'downhole_weight': 1.0,     # the weight of the downhole lags in the joint fit (against the directional ones)
    'models': ['spherical'],    # one model per structure: spherical, exponential, gaussian
    'sill': 'declustered_variance',  # or a number, or 'free'
    'min_pairs': 30,            # lags with fewer pairs are reported, never fitted
    'keep': 200,                # pair vectors kept per lag for the fit
    # Written by the run (the fitted result); ignored when a parameters file is read.
    'variable': None,
    'nugget': None,
    'structures': None,
    'anisotropy': None,
    'directions': None,
}
RESULT_KEYS = ('variable', 'nugget', 'structures', 'anisotropy', 'directions')
TO_PPM = {'ppm': 1.0, 'g/t': 1.0, 'gpt': 1.0, 'ppb': 1e-3, 'pct': 1e4, '%': 1e4, 'percent': 1e4}
CAVEAT = ('A fitted variogram of drill composites, an interpretation for review. It is not a mineral resource '
          'estimate and carries no tonnage or grade claim.')
BASE = os.environ.get('GEODB_BASE_URL', 'https://api.geodb.io').rstrip('/')
SNAPSHOT_INDEX = 'inputs.json'
GRID_FIELDS = ['crs_epsg', 'origin_x', 'origin_y', 'rotation_degrees']
#: A calibrated mine grid's definition, as ``coordinate-system/`` states it
#: (``frame`` ``mine_grid``): what fingerprints a mine grid instead.
MINE_GRID_FIELDS = ['frame', 'target_epsg', 'affine', 'z_scale', 'zoff', 'xy_unit', 'z_unit', 'z_to_xy']


def grid_fields(row):
    """The fields that define ``row``'s grid (a mine grid states its own)."""
    return MINE_GRID_FIELDS if (row or {}).get('frame') == 'mine_grid' else GRID_FIELDS


def refuse_mixed_units(row):
    """A mine grid whose Z unit is not its XY unit (``z_to_xy`` != 1): this
    recipe measures distances and angles in the frame as served, so it would
    mix units. It stops, saying so, rather than fit a wrong variogram."""
    if (row or {}).get('frame') == 'mine_grid' and abs(float(row.get('z_to_xy') or 1.0) - 1.0) > 1e-9:
        raise SystemExit('This project\'s mine grid states Z in another unit than X and Y (z_to_xy '
                         f'{float(row["z_to_xy"]):.6g}); this recipe does not yet put them in one unit, so '
                         'nothing was built. Tell the user.')
SAMPLE_FIELDS = ['id', 'name', 'bhid', 'depth_from', 'depth_to', 'xyz_from', 'xyz_to', 'set_id']
VALUE_FIELDS = ['sample_type', 'sample_id', 'sample_name', 'excluded', 'value', 'units', 'below_detection',
                'detection_limit']
DOMAIN_FIELDS = ['id', 'domain']
OUTPUT_FILE = 'variogram.json'
LOG = []


# --------------------------------------------------------------------------- #
# The library: directions, pairs, experimental variograms                      #
# --------------------------------------------------------------------------- #
def axes(azimuth, dip, plunge=0.0):
    """``[major, semi, minor]`` unit vectors (rows) of an orientation, in the
    convention of the module docstring."""
    az, d = math.radians(float(azimuth)), math.radians(float(dip))
    u = np.array([math.sin(az) * math.cos(d), math.cos(az) * math.cos(d), -math.sin(d)])
    v = np.array([math.cos(az), -math.sin(az), 0.0])
    if plunge:
        t = math.radians(float(plunge))
        v = math.cos(t) * v + math.sin(t) * np.cross(u, v)
    return np.vstack([u, v, np.cross(u, v)])


def plane_angles(dip_direction, dip, *, pitch=None, axis_trend=None, axis_plunge=None):
    """From geology to angles: ``(azimuth, dip, plunge)`` of the ellipse of a
    body lying in a plane (``dip_direction`` and ``dip``, degrees, clockwise
    from grid north and below horizontal) with its long axis along a line IN
    that plane, given one of two ways:

    * ``pitch``: degrees down from the plane's strike, 0 to 180, the strike
      taken with the dip to its right (``dip_direction`` - 90);
    * ``axis_plunge`` and ``axis_trend``: how steeply the axis plunges and
      which way. The line is the one in the plane with exactly that plunge;
      the trend picks which of the two (within 30 degrees, else the line is
      not in the plane and this refuses).

    The major axis is that line, the semi-major lies in the plane across it
    and the minor crosses the body. The ``plunge`` returned is the turn about
    the major axis, not the geological plunge of the long axis (that is the
    ``dip`` returned)."""
    by_trend = axis_trend is not None or axis_plunge is not None
    if (pitch is None) != by_trend or (by_trend and (axis_trend is None or axis_plunge is None)):
        raise ValueError('Give the long axis one way: "pitch", or "axis_plunge" and "axis_trend".')
    a, d = math.radians(float(dip_direction)), math.radians(float(dip))
    strike = np.array([-math.cos(a), math.sin(a), 0.0])
    down = np.array([math.sin(a) * math.cos(d), math.cos(a) * math.cos(d), -math.sin(d)])
    if by_trend:
        t = math.radians(float(axis_trend))
        toward = np.array([math.sin(t), math.cos(t)])
        if abs(math.sin(d)) < 1e-9:                                 # a flat plane: any trend, no plunge
            if abs(float(axis_plunge)) > 1e-6:
                raise ValueError('A line in a flat plane does not plunge.')
            line = np.array([toward[0], toward[1], 0.0])
        else:
            share = math.sin(math.radians(float(axis_plunge))) / math.sin(d)
            if not 0.0 <= share <= 1.0 + 1e-9:
                raise ValueError(f'No line in a plane dipping {dip:g} plunges {axis_plunge:g}.')
            angle = math.asin(min(share, 1.0))
            lines = [math.cos(k) * strike + math.sin(k) * down for k in (angle, math.pi - angle)]
            line = max(lines, key=lambda c: float(c[:2] @ toward))
            flat = float(np.linalg.norm(line[:2]))
            if flat > 1e-9 and float(line[:2] @ toward) / flat < math.cos(math.radians(30.0)):
                raise ValueError(f'The lines of that plane plunging {axis_plunge:g} trend '
                                 + ' and '.join(f'{orientation(c)[0]:.0f}' for c in lines)
                                 + f', not {axis_trend:g}: the long axis is not in the plane.')
    else:
        k = math.radians(float(pitch))
        line = math.cos(k) * strike + math.sin(k) * down
    major = line / np.linalg.norm(line)
    tilt = math.degrees(math.asin(max(-1.0, min(1.0, -float(major[2])))))
    azimuth = (math.degrees(math.atan2(major[0], major[1])) if math.hypot(major[0], major[1]) > 1e-9
               else float(dip_direction)) % 360.0
    frame = axes(azimuth, tilt)
    across = np.cross(np.cross(strike, down), major)                # in the plane, across the long axis
    turn = math.degrees(math.atan2(float(across @ frame[2]), float(across @ frame[1])))
    turn = turn - 180.0 if turn > 90.0 + 1e-9 else turn + 180.0 if turn <= -90.0 + 1e-9 else turn    # no sign
    return round(azimuth, 9) % 360.0, round(tilt, 9) + 0.0, round(turn, 9) + 0.0


def orientation(vector):
    """``(azimuth, dip)`` of a direction, taken pointing down (dip >= 0)."""
    x, y, z = (np.asarray(vector, dtype=float) / np.linalg.norm(vector)).tolist()
    if z > 0 or (z == 0 and (x < 0 or (x == 0 and y < 0))):
        x, y, z = -x, -y, -z
    azimuth = 0.0 if math.hypot(x, y) < 1e-12 else math.degrees(math.atan2(x, y)) % 360.0
    return round(azimuth, 6) % 360.0, round(math.degrees(math.asin(max(-1.0, min(1.0, -z)))), 6)


def angle_between_azimuths(a, b):
    """The angle between two horizontal axes (an axis has no sign: 0 to 90)."""
    d = abs(float(a) - float(b)) % 180.0
    return min(d, 180.0 - d)


#: The most pairs one :class:`PairSet` keeps. Past it, the pairs of an evenly
#: random (seeded, so repeatable) subset of anchor points are kept instead, and
#: the result says so (``sampling``): about 48 bytes a pair, so the default
#: holds the pair set near 150 MB however many composites there are.
MAX_PAIRS = 3_000_000
#: The kept separation vectors of a lag are chosen evenly from each block of
#: this many consecutive anchor points, then evenly from those, so they spread
#: over the whole data set rather than the first holes.
KEEP_BLOCK = 2048


def _values_key(values):
    return hashlib.sha256(np.ascontiguousarray(values, dtype=np.float64).tobytes()).hexdigest()


class PairSet:
    """Every pair of points closer than ``reach``, ENUMERATED ONCE and kept
    compact, for every directional variogram of one set of values (a whole
    azimuth fan and the major, semi-major and minor axes bin the same set):
    ``i``, ``j`` (int32), ``d`` (the separation vector ``points[j] -
    points[i]``), ``h`` (its length) and ``sq`` (the squared difference of the
    two values). Pairs of coincident points are dropped (they never count).

    When more than ``max_pairs`` pairs lie within reach, only the pairs of a
    seeded random subset of anchor points are kept (each pair once), sized to
    about ``max_pairs``; ``sampling`` states the numbers. Every lag's gamma is
    then the mean over a uniform sample of its pairs, and its ``pairs`` count
    is the number used. The neighbour lists are built a slice of points at a
    time, each slice holding about ``chunk_pairs`` pairs, so memory follows
    the pairs kept, not the points times their neighbours."""

    def __init__(self, points, values, *, reach, max_pairs=MAX_PAIRS, chunk_pairs=1_000_000, seed=0):
        from scipy.spatial import cKDTree
        points = np.asarray(points, dtype=np.float64)
        values = np.asarray(values, dtype=np.float64)
        n = len(points)
        self.reach, self.n, self.values_key = float(reach), n, _values_key(values)
        tree = cKDTree(points)
        neighbours = np.asarray(tree.query_ball_point(points, r=self.reach, return_length=True), dtype=np.int64)
        within = int((neighbours.sum() - n) // 2)            # each pair counted from both ends, self once
        if within <= max_pairs:
            anchors, sampled = np.arange(n, dtype=np.int64), False
        else:
            share = max_pairs / (2.0 * within)
            count = min(n, max(1, int(round(n * share))))
            anchors = np.sort(np.random.default_rng(seed).choice(n, count, replace=False)).astype(np.int64)
            sampled = True
        is_anchor = np.zeros(n, dtype=bool)
        is_anchor[anchors] = True
        cumulative = np.cumsum(neighbours[anchors])
        parts = {'i': [], 'j': [], 'd': [], 'h': [], 'sq': []}
        start = 0
        while start < len(anchors):
            done = int(cumulative[start - 1]) if start else 0
            stop = max(int(np.searchsorted(cumulative, done + chunk_pairs, side='right')), start + 1)
            block = anchors[start:stop]
            found = tree.query_ball_point(points[block], r=self.reach, return_sorted=False)
            sizes = np.fromiter((len(f) for f in found), dtype=np.int64, count=len(block))
            start = stop
            if not sizes.sum():
                continue
            j = np.concatenate([np.asarray(f, dtype=np.int64) for f in found if len(f)])
            i = np.repeat(block, sizes)
            keep = (j > i) if not sampled else ((j != i) & (~is_anchor[j] | (j > i)))
            i, j = i[keep], j[keep]
            d = points[j] - points[i]
            h = np.linalg.norm(d, axis=1)
            real = h > 0
            i, j, d, h = i[real], j[real], d[real], h[real]
            parts['i'].append(i.astype(np.int32))
            parts['j'].append(j.astype(np.int32))
            parts['d'].append(d)
            parts['h'].append(h)
            parts['sq'].append((values[j] - values[i]) ** 2)
        empty = {'i': np.zeros(0, np.int32), 'j': np.zeros(0, np.int32), 'd': np.zeros((0, 3)), 'h': np.zeros(0),
                 'sq': np.zeros(0)}
        for key, chunks in parts.items():
            setattr(self, key, np.concatenate(chunks) if chunks else empty[key])
        self.sampling = {'pairs_within_reach': within, 'pairs_kept': int(len(self.h)), 'sampled': sampled,
                         'anchors': int(len(anchors)), 'points': n, 'max_pairs': int(max_pairs)}

    def check(self, points, values, reach):
        """Refuse a pair set built for other points, other values or a
        shorter reach."""
        if self.n != len(points) or self.values_key != _values_key(values):
            raise ValueError('This pair set was built for other points or values: build one with PairSet.')
        if reach > self.reach + 1e-9:
            raise ValueError(f'This pair set reaches {self.reach:g}; these lags need {reach:g}.')


def _stratified(rows, blocks, keep):
    """Up to ``keep`` of ``rows`` (in order): evenly from each run of equal
    ``blocks``, then evenly from those."""
    if not len(rows):
        return rows
    cuts = np.flatnonzero(blocks[1:] != blocks[:-1]) + 1
    picked = [part[_evenly(len(part), keep)] for part in np.split(rows, cuts)]
    joined = np.concatenate(picked)
    return joined[_evenly(len(joined), keep)]


def _hole_pairs(points, holes, reach):
    """Every pair (i < j) in the same hole closer than ``reach``."""
    order = np.argsort(holes, kind='stable')
    labels = holes[order]
    cuts = np.flatnonzero(labels[1:] != labels[:-1]) + 1
    for members in np.split(order, cuts):
        members = np.sort(members)
        m = len(members)
        if m < 2:
            continue
        if m <= 3000:
            a, b = np.triu_indices(m, 1)
            i, j = members[a], members[b]
            near = np.linalg.norm(points[j] - points[i], axis=1) <= reach
            yield i[near], j[near]
        else:
            # A very long hole: its own neighbour search (a down-hole reach
            # is short, so few pairs each).
            from scipy.spatial import cKDTree
            found = cKDTree(points[members]).query_pairs(reach, output_type='ndarray')
            found = found[np.lexsort((found[:, 1], found[:, 0]))]
            yield members[found[:, 0]], members[found[:, 1]]


def _evenly(count, keep):
    if count <= keep:
        return np.arange(count)
    return np.unique(np.linspace(0, count - 1, keep).round().astype(np.int64))


def _reach(lag, n_lags, lag_tolerance=None):
    lag = float(lag)
    return n_lags * lag + (lag / 2.0 if lag_tolerance is None else float(lag_tolerance))


def experimental(points, values, *, lag, n_lags, azimuth=None, dip=0.0, lag_tolerance=None, angle_tolerance=22.5,
                 bandwidth=None, holes=None, downhole=False, keep=200, pairs=None, max_pairs=MAX_PAIRS):
    """One experimental semivariogram.

    Directional (``azimuth`` / ``dip``): every pair whose separation lies
    within ``angle_tolerance`` degrees of the direction (either sense) and,
    when ``bandwidth`` is given, no further than that from its line, taken
    from ``pairs`` (a :class:`PairSet` of these points and values reaching at
    least ``n_lags * lag + lag_tolerance``; built here when not given: pass
    one to bin several directions from one enumeration).
    Downhole (``downhole=True``, ``holes`` labels each point): only pairs in
    the same hole, at their true 3D distance, every one (never sampled). Each
    pair counts in the lag nearest its distance, if within ``lag_tolerance``
    (default half the lag).

    Returns ``{..., 'lags': [{'index', 'lag', 'h', 'gamma', 'pairs'}],
    'vectors': {index: array[m, 3]}, 'sampling'}``: ``h`` is the lag's mean
    pair distance, ``vectors`` up to ``keep`` of its pairs' real separation
    vectors (evenly chosen), the fit's input; ``sampling`` the pair set's
    numbers (None downhole)."""
    points = np.asarray(points, dtype=np.float64)
    values = np.asarray(values, dtype=np.float64)
    lag = float(lag)
    tolerance = lag / 2.0 if lag_tolerance is None else float(lag_tolerance)
    reach = n_lags * lag + tolerance
    sums = np.zeros(n_lags + 1)
    distances = np.zeros(n_lags + 1)
    counts = np.zeros(n_lags + 1, dtype=np.int64)
    kept = [[] for _ in range(n_lags + 1)]
    sampling = None
    if downhole:
        for i, j in _hole_pairs(points, np.asarray(holes), reach):
            if not len(i):
                continue
            d = points[j] - points[i]
            h = np.linalg.norm(d, axis=1)
            k = np.rint(h / lag).astype(np.int64)
            ok = (h > 0) & (k >= 1) & (k <= n_lags) & (np.abs(h - k * lag) <= tolerance + 1e-12)
            if not ok.any():
                continue
            i, j, d, h, k = i[ok], j[ok], d[ok], h[ok], k[ok]
            sums += np.bincount(k, weights=(values[j] - values[i]) ** 2, minlength=n_lags + 1)
            distances += np.bincount(k, weights=h, minlength=n_lags + 1)
            counts += np.bincount(k, minlength=n_lags + 1)
            for index in np.unique(k):
                rows = np.flatnonzero(k == index)
                kept[index].append(d[rows[_evenly(len(rows), keep)]])
        kept = {index: np.vstack(parts) for index, parts in enumerate(kept) if parts}
    else:
        if pairs is None:
            pairs = PairSet(points, values, reach=reach, max_pairs=max_pairs)
        else:
            pairs.check(points, values, reach)
        sampling = pairs.sampling
        along_axis = axes(azimuth, dip)[0]
        cos_tol = math.cos(math.radians(float(angle_tolerance)))
        h = pairs.h
        along = pairs.d @ along_axis
        ok = np.abs(along) >= cos_tol * h - 1e-12
        if bandwidth is not None:
            ok &= np.sqrt(np.maximum(h * h - along * along, 0.0)) <= float(bandwidth) + 1e-12
        k = np.rint(h / lag).astype(np.int64)
        ok &= (k >= 1) & (k <= n_lags) & (np.abs(h - k * lag) <= tolerance + 1e-12)
        rows = np.flatnonzero(ok)
        k = k[rows]
        sums = np.bincount(k, weights=pairs.sq[rows], minlength=n_lags + 1)
        distances = np.bincount(k, weights=h[rows], minlength=n_lags + 1)
        counts = np.bincount(k, minlength=n_lags + 1)
        order = np.argsort(k, kind='stable')
        cuts = np.searchsorted(k[order], np.arange(1, n_lags + 2))
        kept = {}
        for index in range(1, n_lags + 1):
            mine = rows[order[cuts[index - 1]:cuts[index]]]
            if len(mine):
                kept[index] = pairs.d[_stratified(mine, pairs.i[mine] // KEEP_BLOCK, keep)]
    lags, vectors = [], {}
    for index in range(1, n_lags + 1):
        if not counts[index]:
            continue
        lags.append({'index': index, 'lag': index * lag, 'h': float(distances[index] / counts[index]),
                     'gamma': float(sums[index] / (2.0 * counts[index])), 'pairs': int(counts[index])})
        joined = kept[index]
        vectors[index] = joined[_evenly(len(joined), keep)]
    return {'azimuth': None if downhole else float(azimuth), 'dip': None if downhole else float(dip),
            'downhole': bool(downhole), 'lag': lag, 'lag_tolerance': tolerance, 'n_lags': int(n_lags),
            'angle_tolerance': None if downhole else float(angle_tolerance),
            'bandwidth': None if (downhole or bandwidth is None) else float(bandwidth),
            'lags': lags, 'vectors': vectors, 'sampling': sampling}


# --------------------------------------------------------------------------- #
# The library: models and the fit                                               #
# --------------------------------------------------------------------------- #
def _spherical(h):
    return np.where(h < 1.0, 1.5 * h - 0.5 * h ** 3, 1.0)


#: gstlearn 1.11.1's practical-range constants (``CovAniso.getScadef()``: ln 20
#: and sqrt(ln 20) to six decimals), the same as resource_estimation.py's: a
#: range fitted here is the range gstlearn is given. Before 2026-12-05 this
#: file used 3 for both (a 1e-4-level difference from gstlearn's curves).
PRACTICAL_RANGE_SCALE = {'exponential': 2.995732, 'gaussian': 1.730818}


def _exponential(h):
    return 1.0 - np.exp(-PRACTICAL_RANGE_SCALE['exponential'] * h)


def _gaussian(h):
    return 1.0 - np.exp(-(PRACTICAL_RANGE_SCALE['gaussian'] * h) ** 2)


SHAPES = {'spherical': _spherical, 'exponential': _exponential, 'gaussian': _gaussian}


def model_gamma(vectors, nugget, structures, frame):
    """The model's semivariogram at each separation vector: ``nugget`` plus,
    for each structure, ``sill`` times its shape at the anisotropic distance
    (each component along ``frame``'s axes divided by that axis's range)."""
    vectors = np.atleast_2d(np.asarray(vectors, dtype=np.float64))
    local = vectors @ np.asarray(frame).T
    out = np.where(np.linalg.norm(vectors, axis=1) > 0, float(nugget), 0.0)
    for structure in structures:
        reduced = np.sqrt(((local / np.asarray(structure['ranges'], dtype=np.float64)) ** 2).sum(axis=1))
        out = out + float(structure['sill']) * SHAPES[structure['model']](reduced)
    return out


def _fit_rows(variograms, min_pairs):
    rows = []
    for item in variograms:
        limit = item.get('max_fit_lag')
        weight = float(item.get('weight', 1.0))
        for lag in item['lags']:
            if lag['pairs'] < min_pairs or (limit is not None and lag['h'] > float(limit)):
                continue
            rows.append((lag['gamma'], lag['pairs'] * weight, item['vectors'][lag['index']]))
    return rows


def fit(variograms, *, frame, total_sill, models=('spherical',), min_pairs=30):
    """ONE weighted least-squares fit of ``nugget + sum(structures)`` to every
    experimental variogram in ``variograms`` at once.

    Each item is an :func:`experimental` result plus ``max_fit_lag`` (lags
    whose mean distance is beyond it are not fitted) and ``weight`` (a
    multiplier on its lags' weights). Each lag weighs its pair count times
    that multiplier, and its model value is the mean of the model over the
    lag's kept REAL pair vectors. ``total_sill`` ties nugget plus the
    structures' sills to it exactly (pass ``None`` to fit the sill freely).
    ``models`` names one shape per structure; structures come back ordered by
    their major range, each ``{'model', 'sill', 'ranges': [major, semi,
    minor]}``. Deterministic: a fixed set of starting points, the best kept."""
    from scipy.optimize import least_squares
    frame = np.asarray(frame, dtype=np.float64)
    rows = _fit_rows(variograms, min_pairs)
    if len(rows) < 3:
        raise ValueError(f'Only {len(rows)} lags carry {min_pairs} or more pairs within their max fit lag: too few '
                         f'to fit a variogram.')
    gammas = np.array([r[0] for r in rows])
    weights = np.sqrt(np.array([r[1] for r in rows]))
    sizes = np.array([len(r[2]) for r in rows])
    vectors = np.vstack([r[2] for r in rows])
    owner = np.repeat(np.arange(len(rows)), sizes)
    local = np.abs(vectors @ frame.T)
    present = np.linalg.norm(vectors, axis=1) > 0
    lengths = np.linalg.norm(vectors, axis=1)
    shortest, longest = float(lengths[present].min()), float(lengths.max())
    n = len(models)
    free = total_sill is None
    scale = float(np.max(gammas)) if free else float(total_sill)
    scale = scale if scale > 0 else 1.0
    low_r, high_r = math.log(max(shortest / 4.0, 1e-9)), math.log(longest * 5.0)

    def unpack(x):
        sill = scale * math.exp(x[-1]) if free else scale
        nugget = sill * x[0]
        rest = sill - nugget
        shares, left = [], 1.0
        for k in range(n - 1):
            shares.append(left * x[1 + k])
            left -= shares[-1]
        shares.append(left)
        base = n
        structures = [{'model': models[k], 'sill': rest * shares[k],
                       'ranges': np.exp(x[base + 3 * k: base + 3 * k + 3])} for k in range(n)]
        return nugget, structures

    def residuals(x):
        nugget, structures = unpack(x)
        g = np.where(present, nugget, 0.0)
        for s in structures:
            reduced = np.sqrt(((local / s['ranges']) ** 2).sum(axis=1))
            g = g + s['sill'] * SHAPES[s['model']](reduced)
        modelled = np.bincount(owner, weights=g, minlength=len(rows)) / sizes
        return weights * (gammas - modelled) / scale

    best = None
    for nugget0 in (0.05, 0.3):
        for reach0 in (0.25, 0.6):
            x0 = [nugget0] + [0.5] * (n - 1)
            for k in range(n):
                start = longest * reach0 * (3.0 ** (k - (n - 1)))
                x0 += [math.log(min(max(start, math.exp(low_r) * 1.01), math.exp(high_r) * 0.99))] * 3
            lower = [0.0] + [0.0] * (n - 1) + [low_r] * (3 * n)
            upper = [0.95] + [1.0] * (n - 1) + [high_r] * (3 * n)
            if free:
                x0.append(0.0)
                lower.append(math.log(0.1))
                upper.append(math.log(10.0))
            answer = least_squares(residuals, np.array(x0), bounds=(lower, upper), method='trf', max_nfev=4000)
            if best is None or answer.cost < best.cost - 1e-15:
                best = answer
    nugget, structures = unpack(best.x)
    structures = sorted(({'model': s['model'], 'sill': float(s['sill']),
                          'ranges': [float(r) for r in s['ranges']]} for s in structures),
                        key=lambda s: s['ranges'][0])
    at_bound = bool(np.any(np.isclose(best.x[n:n + 3 * n], low_r)) or np.any(np.isclose(best.x[n:n + 3 * n], high_r)))
    return {'nugget': float(nugget), 'structures': structures, 'total_sill': float(nugget + sum(
        s['sill'] for s in structures)), 'lags_fitted': len(rows), 'cost': float(best.cost),
        'range_at_bound': at_bound, 'range_bounds': [math.exp(low_r), math.exp(high_r)]}


def frame_variograms(points, values, holes, *, azimuth, dip=0.0, plunge=0.0, directional, downhole,
                     max_fit_lag=None, downhole_weight=1.0, keep=200, pairs=None):
    """The four experimental variograms one orientation is fitted to: along
    its major, semi-major and minor axes (``directional``: ``lag``,
    ``n_lags`` and optionally ``lag_tolerance``, ``angle_tolerance``,
    ``bandwidth``; all three binned from ONE :class:`PairSet`, ``pairs`` or
    built here) and down the holes (``downhole``: ``lag``, ``n_lags``),
    each carrying its ``name``, its own ``azimuth``/``dip`` and its
    ``max_fit_lag`` (a missing one = two thirds of its lags)."""
    frame = axes(azimuth, dip, plunge)
    limits = dict(max_fit_lag or {})
    if pairs is None:
        pairs = PairSet(points, values, reach=_reach(directional['lag'], directional['n_lags'],
                                                     directional.get('lag_tolerance')))
    out = []
    for name, key, vector in (('major', 'major', frame[0]), ('semi-major', 'semi', frame[1]),
                              ('minor', 'minor', frame[2])):
        az, dp = orientation(vector)
        item = experimental(points, values, azimuth=az, dip=dp, keep=keep, pairs=pairs, **directional)
        item.update({'name': name, 'max_fit_lag': limits.get(key) if limits.get(key) is not None
                     else 2.0 / 3.0 * directional['n_lags'] * directional['lag'], 'weight': 1.0})
        out.append(item)
    item = experimental(points, values, holes=holes, downhole=True, keep=keep, **downhole)
    item.update({'name': 'downhole', 'max_fit_lag': limits.get('downhole') if limits.get('downhole') is not None
                 else 2.0 / 3.0 * downhole['n_lags'] * downhole['lag'], 'weight': float(downhole_weight)})
    out.append(item)
    return out


def fit_frame(points, values, holes, *, azimuth, dip=0.0, plunge=0.0, total_sill, models=('spherical',),
              directional, downhole, max_fit_lag=None, downhole_weight=1.0, min_pairs=30, keep=200, pairs=None):
    """:func:`frame_variograms` then :func:`fit`: the fitted model plus the
    experimental variograms (``variograms``) it was fitted to."""
    sets = frame_variograms(points, values, holes, azimuth=azimuth, dip=dip, plunge=plunge,
                            directional=directional, downhole=downhole, max_fit_lag=max_fit_lag, downhole_weight=downhole_weight, keep=keep,
                            pairs=pairs)
    result = fit(sets, frame=axes(azimuth, dip, plunge), total_sill=total_sill, models=list(models),
                 min_pairs=min_pairs)
    return {**result, 'variograms': sets}


def scan_azimuths(points, values, *, lag, n_lags, total_sill, step=15.0, dip=0.0, plunge=0.0,
                  angle_tolerance=22.5, bandwidth=None, min_pairs=30, models=('spherical',), keep=100, pairs=None):
    """The major axis's azimuth from a fan, for a major axis plunging
    ``dip``: the experimental variograms along every azimuth in ``step``
    (plunging ``dip``) are computed ONCE, from one :class:`PairSet`, then for
    each candidate orientation ``axes(candidate, dip)`` the anisotropic model
    is fitted to the WHOLE fan (:func:`fit`, each lag over its real pair
    vectors). Every candidate is judged on the same data, so the costs
    compare, and the lowest cost names the major axis.

    Horizontal (``dip`` 0): an azimuth and its opposite are one direction, so
    the fan covers 0 to 180 degrees; the candidates cover 0 to 90, because
    ``axes(a + 90, 0)`` is ``axes(a, 0)`` with the two horizontal axes
    swapped, and the candidate's longer horizontal range names the major (the
    candidate or 90 degrees from it). Plunging (``dip`` not 0): azimuth a and
    a + 180 are different directions and swapping the horizontal axes is no
    longer the same frame, so the fan and the candidates both go round the
    full circle, nothing is swapped, and the azimuth comes back in 0 to 360
    (the direction the major axis plunges toward).

    With a ``plunge`` (every candidate turned by it about its own major
    axis), azimuth a and a + 180 are different bodies even at ``dip`` 0, so
    the candidates go round the full circle and nothing is swapped; the fan
    then also holds each candidate's semi-major direction, which is what
    tells two such bodies apart.

    Returns ``{'azimuth', 'dip', 'fan': [{'azimuth', 'pairs'}], 'candidates':
    [{'azimuth', 'cost', 'ranges'}]}`` (with a ``plunge``: that too, and each
    fan direction's own ``dip``). A first look for the user to confirm,
    not a substitute for the geology (choosing the azimuth with the longest
    range fitted to each direction alone picks the wrong axis on noisy data)."""
    fan, sets = [], []
    if pairs is None:
        pairs = PairSet(points, values, reach=_reach(lag, n_lags))
    level, turned = abs(float(dip)) < 1e-9, abs(float(plunge)) > 1e-9
    horizontal = level and not turned
    directions = [(float(a), dip) for a in np.arange(0.0, 180.0 if level else 360.0, float(step))]
    if turned:
        for a in np.arange(0.0, 360.0, float(step)):
            across = orientation(axes(float(a), dip, plunge)[1])
            if across not in directions:
                directions.append(across)
    for azimuth, tilt in directions:
        item = experimental(points, values, azimuth=azimuth, dip=tilt, lag=lag, n_lags=n_lags,
                            angle_tolerance=angle_tolerance, bandwidth=bandwidth, keep=keep, pairs=pairs)
        item.update({'max_fit_lag': 2.0 / 3.0 * n_lags * lag, 'weight': 1.0})
        sets.append(item)
        fan.append({'azimuth': azimuth, **({'dip': float(tilt)} if turned else {}),
                    'pairs': int(sum(r['pairs'] for r in item['lags'] if r['h'] <= item['max_fit_lag']))})
    candidates = []
    for azimuth in np.arange(0.0, 90.0 if horizontal else 360.0, float(step)):
        try:
            result = fit(sets, frame=axes(float(azimuth), dip, plunge), total_sill=total_sill, models=list(models),
                         min_pairs=min_pairs)
        except ValueError:
            continue
        ranges = max(result['structures'], key=lambda s: s['sill'])['ranges']
        if horizontal:
            major = float(azimuth) if ranges[0] >= ranges[1] else (float(azimuth) + 90.0) % 180.0
            ranges = sorted(ranges[:2], reverse=True) + [ranges[2]]
        else:
            major = float(azimuth)
        candidates.append({'azimuth': major, 'cost': result['cost'], 'ranges': list(ranges)})
    if not candidates:
        raise ValueError('No azimuth has three lags with enough pairs: set the azimuth by hand.')
    return {'azimuth': min(candidates, key=lambda c: c['cost'])['azimuth'], 'dip': float(dip),
            **({'plunge': float(plunge)} if turned else {}), 'fan': fan, 'candidates': candidates}


# --------------------------------------------------------------------------- #
# The library: declustering and the transform                                   #
# --------------------------------------------------------------------------- #
def decluster(points, values, *, cell=None, sizes=None, offsets=5, zratio=None, choose='min'):
    """Cell declustering: each point weighs one over the number of points in
    its cell, averaged over ``offsets`` shifted grids, scaled to sum to the
    number of points. Cells are columns in plan (all depths together: drill
    clustering is of holes) unless ``zratio`` sets the cell's height as a
    multiple of its width. Without ``cell``, the size among ``sizes`` (default
    20 sizes from 1% to 50% of the plan extent) giving the lowest declustered
    mean (``choose='min'``; 'max' when the low values are the clustered ones).
    Returns ``(weights, cell, table)``: ``table`` lists each size and its
    declustered mean."""
    points = np.asarray(points, dtype=np.float64)
    values = np.asarray(values, dtype=np.float64)
    n = len(points)
    extent = float(np.ptp(points[:, :2], axis=0).max()) or 1.0
    low = points.min(axis=0)

    def weights_for(size):
        total = np.zeros(n)
        for k in range(offsets):
            shift = size * k / offsets
            scaled = (points - low + shift) / size
            if zratio is None:
                keys = np.floor(scaled[:, :2]).astype(np.int64)
            else:
                keys = np.floor(scaled / [1.0, 1.0, float(zratio)]).astype(np.int64)
            _, inverse, counts = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
            total += 1.0 / counts[inverse.ravel()]
        return total * n / total.sum()

    if cell is not None:
        w = weights_for(float(cell))
        return w, float(cell), [{'cell': float(cell), 'mean': float(np.average(values, weights=w))}]
    candidates = sizes if sizes is not None else extent * np.geomspace(0.01, 0.5, 20)
    table = []
    for size in candidates:
        w = weights_for(float(size))
        table.append({'cell': float(size), 'mean': float(np.average(values, weights=w))})
    pick = (min if choose == 'min' else max)(table, key=lambda t: t['mean'])
    return weights_for(pick['cell']), pick['cell'], table


def weighted_stats(values, weights):
    """``(mean, variance)`` with the weights (the declustered statistics)."""
    values = np.asarray(values, dtype=np.float64)
    weights = np.asarray(weights, dtype=np.float64)
    mean = float(np.average(values, weights=weights))
    return mean, float(np.average((values - mean) ** 2, weights=weights))


def normal_score(values, weights):
    """The declustered normal score: each value's weighted cumulative
    probability (mid-step) through the standard normal quantile. Equal values
    get equal scores; the order is kept."""
    from scipy.stats import norm
    values = np.asarray(values, dtype=np.float64)
    weights = np.asarray(weights, dtype=np.float64)
    unique, inverse = np.unique(values, return_inverse=True)
    mass = np.bincount(inverse.ravel(), weights=weights, minlength=len(unique))
    cumulative = np.cumsum(mass) - mass / 2.0
    return norm.ppf(cumulative / mass.sum())[inverse.ravel()]


def transform(values, weights, how, floor=1e-3):
    if how == 'normal_score':
        return normal_score(values, weights)
    if how == 'log10':
        return np.log10(np.maximum(values, 0.0) + floor)
    if how == 'none':
        return np.asarray(values, dtype=np.float64)
    raise ValueError(f'Unknown transform "{how}": normal_score, log10 or none.')


def nearest_other_hole(points, holes):
    """The median distance from a point to the nearest point in ANOTHER hole
    (the drill spacing, a starting lag); None when there is one hole only.
    The nearest neighbours of a point are mostly in its own hole, so the
    search widens (32, 64, 128, ... neighbours) for the points that have not
    yet met another hole, until every point has."""
    from scipy.spatial import cKDTree
    points = np.asarray(points, dtype=np.float64)
    holes = np.asarray(holes)
    n = len(points)
    if n < 2 or len(np.unique(holes)) < 2:
        return None
    tree = cKDTree(points)
    first = np.full(n, np.nan)
    todo = np.arange(n)
    k = 32
    while len(todo):
        k = min(k, n)
        distance, index = tree.query(points[todo], k=k)
        distance, index = distance.reshape(len(todo), -1), index.reshape(len(todo), -1)
        other = holes[index] != holes[todo][:, None]
        found = other.any(axis=1)
        first[todo[found]] = distance[found, other[found].argmax(axis=1)]
        todo = todo[~found]
        if k == n:
            break
        k *= 2
    return float(np.median(first))


def choose_lag(p, points, holes):
    """``(lag, where it came from)``: the given ``lag``, else the median
    distance to the nearest composite in another hole (4 significant
    figures), else (one hole) five composite lengths."""
    if p['lag'] is not None:
        return float(p['lag']), 'given'
    spacing = nearest_other_hole(points, holes)
    if spacing is None:
        return (float(p['composite_length']) * 5.0,
                'no other hole: five composite lengths; set "lag" to the drill spacing')
    return float(f'{spacing:.4g}'), 'the median distance from a composite to the nearest composite in another hole'


# --------------------------------------------------------------------------- #
# The API, the snapshot, the environment (as the other reference recipes)      #
# --------------------------------------------------------------------------- #
def _auth():
    key = os.environ.get('GEODB_SESSION_KEY') or os.environ.get('GEODB_TOKEN')
    if not key:
        raise SystemExit('Set GEODB_SESSION_KEY (or GEODB_TOKEN) in the environment; never write a key into a '
                         'recipe.')
    return {'Authorization': 'Grant ' + key}          # the scheme is Grant for every geoDB key


def call(method, url, body=None, headers=None, raw=None):
    data = raw if raw is not None else (json.dumps(body).encode('utf-8') if body is not None else None)
    request = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            text = response.read()
    except urllib.error.HTTPError as error:
        text = error.read()
        try:
            answer = json.loads(text)
        except ValueError:
            answer = {'detail': text[:300].decode('utf-8', 'replace')}
        raise SystemExit(f'{method} {url.split("?")[0]} answered {error.code} {answer.get("reason_code", "")}: '
                         f'{answer.get("detail", "")}\n  remedy: {answer.get("remedy", "")}') from None
    try:
        return json.loads(text) if text else {}
    except ValueError:                      # a storage host answers a block PUT with no JSON
        return {}


def api(path, **params):
    query = ('?' + urllib.parse.urlencode(params)) if params else ''
    return call('GET', f'{BASE}/api/v2/{path}{query}', headers=_auth())


def pull(path, **params):
    """Every row of a list, following ``next`` to the end."""
    rows, url = [], f'{BASE}/api/v2/{path}?' + urllib.parse.urlencode({'limit': 500, **params})
    while url:
        page = call('GET', url, headers=_auth())
        rows.extend(page['results'])
        url = page.get('next')
    return rows


def write(body, key=None):
    headers = {**_auth(), 'Content-Type': 'application/json'}
    if key:
        headers['Idempotency-Key'] = key
    answer = call('POST', f'{BASE}/api/v2/records/', body=body, headers=headers)
    row = answer['rows'][0]
    if row['status'] == 'refused':
        raise SystemExit(f'{body["model"]} {body["intent"]} was refused: {row.get("reason_code")}: '
                         f'{row.get("detail")}\n  remedy: {row.get("remedy")}\n  {json.dumps(row.get("offending"))}')
    return answer, row


def row_texts(rows, fields):
    """Each row reduced to ``fields`` as the fingerprint rule writes it,
    sorted: the fingerprint's own texts, and what a snapshot stores."""
    return sorted(json.dumps({k: row.get(k) for k in fields}, sort_keys=True, separators=(',', ':'),
                             ensure_ascii=True) for row in rows)


def fingerprint_of_texts(texts):
    """The model-run contract's one rule: SHA-256 of the sorted row texts
    joined with "," inside "[" "]"."""
    return hashlib.sha256(('[' + ','.join(texts) + ']').encode('utf-8')).hexdigest()


def write_snapshot(folder, index, item, texts):
    import pyarrow as pa
    import pyarrow.parquet as pq
    os.makedirs(folder, exist_ok=True)
    slug = re.sub(r'[^a-z0-9]+', '-', (item.get('read') or item['what']).lower()).strip('-')[:40] or 'pull'
    name = f'{index}-{slug}.parquet'
    pq.write_table(pa.table({'row': pa.array(texts, type=pa.string())}), os.path.join(folder, name),
                   compression='zstd')
    return name


def read_snapshot(folder):
    """The pulls of an earlier run, from its snapshot. Each file must give
    the fingerprint the run recorded, or nothing is built."""
    import pyarrow.parquet as pq
    with open(os.path.join(folder, SNAPSHOT_INDEX), encoding='utf-8') as handle:
        inputs = json.load(handle)
    pulls = []
    for item in inputs:
        texts = sorted(pq.read_table(os.path.join(folder, item['snapshot'])).column('row').to_pylist())
        found = fingerprint_of_texts(texts)
        if found != item.get('fingerprint'):
            raise SystemExit(f'The snapshot file {item["snapshot"]} gives fingerprint {found}, but the run recorded '
                             f'{item.get("fingerprint")}: it is not the data the run used. Nothing was built.')
        pulls.append([json.loads(text) for text in texts])
    return inputs, pulls


def read_domain_file(path, column):
    """``[{"id", "domain"}]`` from a domain_coding.py tags file (CSV or
    Parquet with an ``id`` column and the tag ``column``)."""
    if path.lower().endswith('.parquet'):
        import pyarrow.parquet as pq
        table = pq.read_table(path, columns=['id', column]).to_pydict()
        ids, tags = table['id'], table[column]
    else:
        import csv
        with open(path, encoding='utf-8', newline='') as handle:
            reader = list(csv.DictReader(handle))
        ids, tags = [r['id'] for r in reader], [r[column] for r in reader]
    return [{'id': int(i), 'domain': (None if t in (None, '') else str(t))} for i, t in zip(ids, tags, strict=True)]


# --------------------------------------------------------------------------- #
# Filing: the server's dry run first; the write only after the user's yes     #
# --------------------------------------------------------------------------- #
#: The files an online run uploaded, by project and content hash: a run that
#: stopped at a warning re-uses them when it is run again (never uploads twice).
UPLOADED = 'uploaded.json'


def server_dry_run(body):
    """The server's dry run of one write (nothing is written): what it would
    do and every warning. A refusal stops the run (``write``)."""
    answer, row = write({**body, 'dry_run': True})
    out = {'model': body['model'], 'intent': body['intent'], 'status': row.get('status'),
           'warnings': [{'code': w.get('code'), 'detail': w.get('detail') or w.get('message')}
                        for w in (answer.get('warnings') or []) + (row.get('warnings') or [])]}
    if row.get('result') is not None:
        out['result'] = row['result']
    if answer.get('before_writing'):
        out['before_writing'] = answer['before_writing']
    return out


def upload_body(p, data, file_name, category):
    """The ``upload_start`` write of one file (sent as a dry run first)."""
    return {'model': 'ProjectFile', 'intent': 'upload_start', 'records': [
        {'project': p['project'], 'file_name': file_name, 'size': len(data), 'category': category,
         'name': file_name.rsplit('.', 1)[0]}]}


def _uploaded():
    try:
        with open(UPLOADED, encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def upload(p, data, file_name, category):
    """A file as a project file: upload_start, PUT the blocks, upload_commit.
    Called only after the user's yes. A file this folder already uploaded to
    the project (the same bytes) is not sent again: its id is re-used."""
    key = f'{p["project"]}:{hashlib.sha256(data).hexdigest()}'
    done = _uploaded()
    if key in done:
        say(f'{file_name}: already uploaded as project file {done[key]}, re-used')
        return done[key]
    _answer, started = write({**upload_body(p, data, file_name, category), 'dry_run': False})
    plan = started['result']
    for block in plan['blocks']:
        url = block.get('url') or plan['put']['url_template'].replace('{block_id}', urllib.parse.quote(block['id']))
        # Only the storage host is contacted here; no key goes with a block.
        call('PUT', url, raw=data[block['offset']:block['offset'] + block['length']],
             headers={'Content-Type': 'application/octet-stream'})
    _answer, committed = write(plan['commit'] | {'dry_run': False}, key=str(uuid.uuid4()))
    done[key] = committed['result']['id']
    with open(UPLOADED, 'w', encoding='utf-8') as handle:
        json.dump(done, handle, indent=2)
    return done[key]


def wait_for_yes(summary, would_write, answers, checks, token):
    """Stop before any write: print what would be written, the server's dry
    run of it and every failed check. Nothing is written until the user says
    yes and the recipe runs again with ``--confirm <token>``."""
    sys.stdout.write(json.dumps({
        **summary, 'filed': False, 'waiting_for_yes': True, 'would_write': would_write, 'dry_runs': answers,
        'failed_checks': [c['name'] for c in checks if not c['pass']],
        'next': (f'Show the user what would be written, the dry runs\' warnings and any failed check. Only after '
                 f'their yes, run again with --confirm {token}. Nothing was written.')}, indent=2) + '\n')


def confirm_token(output_sha256, p):
    """What ``--confirm`` names: this output AND where it is filed (project,
    the layer or run it replaces, its name), so a yes never carries over to
    other bytes or another target."""
    target = {key: p.get(key) for key in ('project', 'layer', 'run', 'name', 'made_by')}
    text = json.dumps({'output': output_sha256, 'target': target}, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:32]


def confirmed(options, token):
    """The run may write: ``--confirm`` names this very output and target
    (the data or the settings did not change since the user saw it)."""
    if options['confirm'] != token:
        raise SystemExit(f'--confirm {options["confirm"]} is not this run ({token}): the data, the parameters or '
                         f'the target changed since the user saw the dry run. Show them the new one. Nothing was '
                         f'written.')


def stop_at_warnings(summary, answer, options, uploaded):
    """After the uploads, the last dry run (the one that needs the uploaded
    files) carries a warning the user has not accepted: stop and say so.
    ``--accept-warnings`` names the codes the user accepted after seeing
    them; any other code stops the run. True = stopped."""
    unaccepted = sorted({w['code'] for w in answer['warnings']} - options['accept_warnings'])
    if not unaccepted:
        return False
    sys.stdout.write(json.dumps({
        **summary, 'filed': False, 'waiting_for_yes': True, 'dry_runs': [answer], 'uploaded': uploaded,
        'next': (f'The dry run returned warnings: show them to the user. Only after their yes, run again with '
                 f'--confirm {options["confirm"]} --accept-warnings {",".join(unaccepted)} (the uploaded files '
                 f'are re-used). Nothing else was written.')},
        indent=2) + '\n')
    return True


def now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def pinned():
    """``{package: version}`` from this file's own pinned header (PEP 723)."""
    import tomllib
    with open(os.path.abspath(__file__), encoding='utf-8') as handle:
        text = handle.read()
    block = re.search(r'(?m)^# /// script\s*$\n((?:^#(?: .*)?$\n)+?)^# ///\s*$', text)
    if not block:
        return {}
    meta = tomllib.loads(''.join(line[2:] + '\n' for line in block.group(1).splitlines()))
    out = {}
    for dep in meta.get('dependencies', []):
        name, _, version = dep.partition('==')
        out[name.strip()] = version.strip()
    return out


def environment():
    from importlib import metadata
    packages = {}
    for name in pinned():
        try:
            packages[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            packages[name] = 'not installed'
    return {'python': platform.python_version(), 'platform': platform.system(), 'packages': packages}


def environment_check(env):
    wanted = pinned()
    off = {name: (wanted[name], env['packages'].get(name)) for name in wanted
           if env['packages'].get(name) != wanted[name]}
    return {'name': 'environment_matches_header', 'pass': not off,
            'detail': ('every package is the version the header pins' if not off else
                       'installed versions differ from the header: '
                       + ', '.join(f'{n} {have} (pinned {want})' for n, (want, have) in sorted(off.items()))
                       + '; run it with `uv run` to get the pinned environment')}


def say(line):
    LOG.append(line)
    sys.stderr.write(line + '\n')


def arguments(argv):
    """``parameters.json [--inputs FOLDER] [--check-against manifest.json] [--confirm TOKEN
    [--accept-warnings CODE,...]]``."""
    args, options = [], {'inputs': None, 'check_against': None, 'confirm': None, 'accept_warnings': set()}
    rest = list(argv[1:])
    while rest:
        word = rest.pop(0)
        if word in ('--inputs', '--check-against', '--confirm'):
            if not rest:
                raise SystemExit(f'{word} needs a value.')
            options[word[2:].replace('-', '_')] = rest.pop(0)
        elif word == '--accept-warnings':
            if not rest:
                raise SystemExit('--accept-warnings needs the warning codes the user accepted, comma-separated.')
            options['accept_warnings'] = {code.strip() for code in rest.pop(0).split(',') if code.strip()}
        else:
            args.append(word)
    if options['inputs'] and (options['confirm'] or options['accept_warnings']):
        raise SystemExit('An offline re-run (--inputs) files nothing; --confirm is for an online run.')
    return args, options


# --------------------------------------------------------------------------- #
# The data                                                                      #
# --------------------------------------------------------------------------- #
def pull_inputs(p, snapshot=None):
    """The grid, the samples' positions and the laboratory values (the
    grade-shell recipe's three pulls, the same fields), plus the domain tags
    when a ``domain_file`` is named, reduced to its fingerprinted fields."""
    project = p['project']
    sample_filters, value_filters = pass_filters(p)
    inputs = [
        {'what': 'the project local grid', 'read': f'projects/{project}/coordinate-system/', 'filters': {},
         'fields': GRID_FIELDS},
        {'what': 'drill samples: depths and desurveyed positions on the local grid', 'read': 'drill-samples/',
         'filters': sample_filters, 'fields': SAMPLE_FIELDS},
        {'what': f'laboratory values of {p["element"]} (the drill samples\' rows are used)',
         'read': 'assay-results/', 'filters': value_filters, 'fields': VALUE_FIELDS},
    ]
    if p['domain_file']:
        inputs.append({'what': 'domain tags of the drill samples, made by domain_coding.py (re-make them before '
                               'this run when the mesh or the samples change)',
                       'filters': {'file': os.path.basename(p['domain_file']), 'column': p['domain_column']},
                       'fields': DOMAIN_FIELDS})
    if snapshot:
        recorded, pulls = read_snapshot(snapshot)
        if [i.get('read') for i in recorded] != [i.get('read') for i in inputs]:
            raise SystemExit('The snapshot holds other pulls than this recipe makes; nothing was built.')
        for item, done in zip(inputs, recorded, strict=True):
            item.update({k: done[k] for k in ('filters', 'rows', 'fingerprint', 'pulled_at', 'snapshot') if k in done})
        inputs[0]['fields'] = grid_fields(pulls[0][0] if pulls[0] else None)
        refuse_mixed_units(pulls[0][0] if pulls[0] else None)
        texts = [row_texts(rows, item['fields']) for rows, item in zip(pulls, inputs, strict=True)]
    else:
        grid = api(f'projects/{project}/coordinate-system/').get('coordinate_system')
        if not grid:
            raise SystemExit('This project has no local grid (no located data yet). Tell the user; nothing '
                             'was built.')
        inputs[0]['fields'] = grid_fields(grid)
        refuse_mixed_units(grid)
        pulled = [[grid], pull_samples(inputs[1]['filters']), pull('assay-results/', **inputs[2]['filters'])]
        if p['domain_file']:
            pulled.append(read_domain_file(p['domain_file'], p['domain_column']))
        texts = []
        for item, rows in zip(inputs, pulled, strict=True):
            texts.append(row_texts(rows, item['fields']))
            item.update({'rows': len(rows), 'fingerprint': fingerprint_of_texts(texts[-1]), 'pulled_at': now()})
    rows = [[json.loads(t) for t in group] for group in texts]
    grid, samples, values = rows[0][0], rows[1], rows[2]
    tags = {r['id']: r['domain'] for r in rows[3]} if len(rows) > 3 else None
    kept = [{**s, 'hole': s['bhid']['hole_id'] if isinstance(s['bhid'], dict) else s['bhid']}
            for s in one_pass(p, samples, inputs[1]['filters'])]
    values = join_values(kept, values)            # joined over the whole pass, then narrowed with the samples
    domain = p['domain']['tag'] if isinstance(p['domain'], dict) else p['domain']
    if domain is not None:
        if tags is None:
            raise SystemExit('"domain" is set but no "domain_file" names the tags. Run domain_coding.py first.')
        kept = [s for s in kept if tags.get(s['id']) == str(domain)]
    return grid, kept, values, inputs, texts


def pass_filters(p):
    """The filters of the samples' pull and the values' pull. A named
    sampling pass (``sample_set``: its id or exact name) goes on BOTH, so the
    server answers only that pass's samples and only their values; with none
    named, a project with several passes is refused by the server
    (``set_choice_required``) before anything is computed."""
    narrow = {'set': p['sample_set']} if p['sample_set'] is not None else {}
    return ({'project_id': p['project'], **narrow},
            {'project_id': p['project'], 'element': p['element'], 'source_type': p['source_type'], **narrow})


def pull_samples(filters):
    """The drill samples' pull, with what to do when the project has several
    sampling passes and none is named."""
    try:
        return pull('drill-samples/', **filters)
    except SystemExit as stop:
        if 'set_choice_required' not in str(stop):
            raise
        raise SystemExit(f'{stop}\n  This project has several sampling passes. Two passes over the same ground '
                         f'would be counted twice: ask the user which one and set "sample_set" (its id or exact '
                         f'name). Nothing was built.') from None


def one_pass(p, sample_rows, filters):
    """The samples of one sampling pass. Pulled with the pass named, every row
    is in it (rows with no stored pass read as the project's default pass, as
    the server serves them). A snapshot pulled without a pass (an older run)
    is narrowed here, as that run did."""
    if 'set' in filters:
        return list(sample_rows)
    sets = sorted({s.get('set_id') for s in sample_rows if s.get('set_id') is not None})
    if p['sample_set'] is None and len(sets) > 1:
        raise SystemExit(f'This project has {len(sets)} sampling passes (set ids {sets}). Two passes over the same '
                         f'ground would be counted twice: ask the user which one and set "sample_set".')
    return [s for s in sample_rows if p['sample_set'] is None or s.get('set_id') == p['sample_set']]


def join_values(samples, value_rows):
    """The laboratory values of ``samples``, each keyed to its sample's id.
    A value names its sample by id (the first live drill sample of that name
    in the project) and by name (the laboratory's key). Within one pass a name
    is one sample, so a value whose id is another pass's sample of the same
    name joins by name; a value that matches no sample here is left out and
    counted in the log. This function and :func:`one_pass` are the same in
    every reference recipe that reads laboratory values: change them together."""
    ids = {s['id'] for s in samples}
    by_name = {}
    for s in samples:
        if s.get('name') is not None:
            by_name.setdefault(s['name'], []).append(s['id'])
    joined, unmatched = [], 0
    for v in value_rows:
        if v.get('sample_type') != 'drill' or v.get('excluded'):
            continue
        if v.get('sample_id') in ids:
            joined.append(v)
            continue
        named = by_name.get(v.get('sample_name')) or []
        if len(named) == 1:
            joined.append({**v, 'sample_id': named[0]})
        else:
            unmatched += 1
    if unmatched:
        say(f'{unmatched} drill values match no sample of the pass used and were left out')
    return joined


def sample_grades(p, values):
    """``{sample id: value in the run's units}`` and what was assumed. Units
    are read trimmed and in any case (" PPM" is ppm); a value in a unit not
    in ``TO_PPM`` is left out and counted (``unknown_units``, the names in
    ``unknown_unit_names``); a sample with several results keeps one by
    ``merge_strategy`` (``merged`` counts them). This function and
    :func:`values_check` are the same in every reference recipe that reads
    laboratory values: change them together."""
    target = TO_PPM[str(p['units']).strip().lower()]
    grades, notes = {}, {'below_detection': 0, 'below_detection_no_limit': 0, 'unknown_units': 0, 'merged': 0}
    unknown = set()
    for v in values:
        factor = TO_PPM.get(str(v['units'] or '').strip().lower())
        if factor is None:
            notes['unknown_units'] += 1
            unknown.add(str(v['units'] or '').strip() or 'none')
            continue
        value = float(v['value'])
        if v['below_detection'] and p['bdl'] == 'half':
            notes['below_detection'] += 1
            if v['detection_limit'] is not None:
                value = float(v['detection_limit']) / 2.0
            else:
                notes['below_detection_no_limit'] += 1
                value = value / 2.0
        value = value * factor / target
        if v['sample_id'] in grades:
            notes['merged'] += 1
            value = max(value, grades[v['sample_id']]) if p['merge_strategy'] == 'high' else grades[v['sample_id']]
        grades[v['sample_id']] = value
    notes['unknown_unit_names'] = sorted(unknown)[:20]
    return grades, notes


def values_check(assumed):
    """The check on the values read: none left out for an unknown unit (and
    how many samples had several results, one kept)."""
    unknown = assumed['unknown_units']
    return {'name': 'values_units_known', 'pass': unknown == 0,
            'detail': (f'{unknown} values in units not recognised ({", ".join(assumed["unknown_unit_names"])}) were '
                       f'left out (units known: {", ".join(sorted(TO_PPM))}); ' if unknown else
                       'every value is in a known unit; ')
                      + f'{assumed["merged"]} samples had several results (one kept by merge_strategy)'}


def composites(p, samples, grades):
    """Fixed-length composites down each hole from the collar, length-weighted
    over the samples that carry a value. A composite is kept only when those
    samples cover at least ``min_coverage`` of its length (the last one of a
    hole: of its length to the hole's last sample), and it is placed at the
    length-weighted centre of the pieces of samples it uses (each piece's
    middle on its sample's desurveyed line), not at the middle of its
    interval: ``(points, values, holes)``."""
    length = float(p['composite_length'])
    need = float(p['min_coverage'])
    holes = {}
    for s in samples:
        if s['xyz_from'] is None or s['xyz_to'] is None or s['depth_to'] <= s['depth_from']:
            continue
        holes.setdefault(s['hole'], []).append(s)
    points, values, labels = [], [], []
    for label, (_hole, rows) in enumerate(sorted(holes.items(), key=lambda item: str(item[0]))):
        bottom = max(r['depth_to'] for r in rows)
        rows = sorted((r for r in rows if r['id'] in grades), key=lambda r: (r['depth_from'], r['depth_to']))
        if not rows:
            continue
        tops = np.array([r['depth_from'] for r in rows])
        reach = np.maximum.accumulate(np.array([r['depth_to'] for r in rows]))
        for k in range(int(math.ceil(bottom / length))):
            top, base = k * length, min((k + 1) * length, bottom)
            first = int(np.searchsorted(reach, top, side='right'))     # rows ending at or above top never overlap
            last = int(np.searchsorted(tops, base, side='left'))       # rows starting at or below base never do
            weight = total = 0.0
            centre = np.zeros(3)
            for r in rows[first:last]:
                upper, lower = max(top, r['depth_from']), min(base, r['depth_to'])
                overlap = lower - upper
                if overlap <= 0:
                    continue
                t = ((upper + lower) / 2.0 - r['depth_from']) / (r['depth_to'] - r['depth_from'])
                start, end = np.asarray(r['xyz_from'], dtype=np.float64), np.asarray(r['xyz_to'], dtype=np.float64)
                weight += overlap
                total += overlap * grades[r['id']]
                centre += overlap * (start + t * (end - start))
            if weight <= 0 or weight < need * (base - top) - 1e-9:
                continue
            points.append(centre / weight)
            values.append(total / weight)
            labels.append(label)
    return (np.asarray(points, dtype=np.float64).reshape(-1, 3), np.asarray(values, dtype=np.float64),
            np.asarray(labels, dtype=np.int64))


def _r(value, digits=6):
    return None if value is None else round(float(value), digits)


# --------------------------------------------------------------------------- #
# The run                                                                       #
# --------------------------------------------------------------------------- #
def checks_for(result, sets, scan, variance, sill='declustered_variance', min_pairs=30):
    """The fit's checks. ``variance`` is the declustered variance of the
    values fitted; ``sill`` the setting the fit used ('declustered_variance',
    'free' or a number), and the sill check states what that did;
    ``min_pairs`` the fit's own (a lag with fewer pairs is not fitted)."""
    checks = []
    nugget, structures = result['nugget'], result['structures']
    longest = max(structures, key=lambda s: s['sill'])
    major, semi, minor = longest['ranges']
    checks.append({'name': 'axes_ordered', 'pass': bool(major >= semi >= minor),
                   'detail': f'the largest structure\'s ranges: major {major:.4g}, semi-major {semi:.4g}, minor '
                             f'{minor:.4g} (if they are not in that order, the orientation is not the data\'s: '
                             f'look at the fan and ask the user)'})
    total = f'nugget {nugget:.4g} + sills {sum(s["sill"] for s in structures):.4g} = {result["total_sill"]:.6g}'
    if sill == 'declustered_variance':
        checks.append({'name': 'sill_tied_to_declustered_variance',
                       'pass': abs(result['total_sill'] - variance) <= 1e-9 * max(1.0, abs(variance)),
                       'detail': f'{total}; declustered variance {variance:.6g}'})
    elif sill == 'free':
        checks.append({'name': 'sill_free', 'pass': True,
                       'detail': f'the total sill was fitted freely: {total}; the declustered variance is '
                                 f'{variance:.6g} (a sill far from it says the lags fitted do not reach it, or a '
                                 f'trend; say which)'})
    else:
        fixed = float(sill)
        checks.append({'name': 'sill_fixed', 'pass': abs(result['total_sill'] - fixed) <= 1e-9 * max(1.0, abs(fixed)),
                       'detail': f'the total sill was fixed at {fixed:g} as given: {total}; declustered variance '
                                 f'{variance:.6g}'})
    checks.append({'name': 'ranges_within_the_lags', 'pass': not result['range_at_bound'],
                   'detail': 'no fitted range sits at its bound' if not result['range_at_bound'] else
                             f'a fitted range sits at a bound ({result["range_bounds"][0]:.4g} or '
                             f'{result["range_bounds"][1]:.4g}): that direction does not see its range in the lags '
                             f'fitted; say so, or lengthen its lags'})
    fitted = {s['name']: sum(1 for r in s['lags'] if r['pairs'] >= min_pairs and r['h'] <= s['max_fit_lag'])
              for s in sets}
    thin = [f'{name} ({count} lags)' for name, count in fitted.items() if count < 3]
    checks.append({'name': 'every_direction_has_lags', 'pass': not thin,
                   'detail': (f'every direction has three or more fitted lags (lags of {min_pairs} or more pairs, '
                              f'within its max fit lag)' if not thin else
                              f'too few fitted lags of {min_pairs} or more pairs: ' + ', '.join(thin)
                              + ' (its range is not constrained by data)')})
    nugget_share = nugget / result['total_sill'] if result['total_sill'] else 0.0
    checks.append({'name': 'nugget_stated', 'pass': True,
                   'detail': f'nugget {nugget_share:.0%} of the sill, read mostly from the downhole lags'})
    if scan is not None:
        checks.append({'name': 'orientation_from_the_fan', 'pass': True,
                       'detail': f'the major azimuth {scan["azimuth"]:g} fitted a fan of '
                                 f'{len(scan["fan"])} directions '
                                 + (f'(dip {scan["dip"]:g}, plunge {scan["plunge"]:g}) best' if 'plunge' in scan else
                                    f'plunging {scan["dip"]:g} best') + f' (fit cost by '
                                 f'candidate: '
                                 + ', '.join(f'{c["azimuth"]:g}: {c["cost"]:.4g}' for c in scan['candidates'])
                                 + '); confirm it with the user'})
    return checks


def disclosure(p, assumed, cell, mean, variance, n_composites, n_holes, scan, sampling, lag_note):
    domain = p['domain']['tag'] if isinstance(p['domain'], dict) else p['domain']
    return {
        'domain': (f'the samples tagged "{domain}" in {os.path.basename(p["domain_file"])}' if domain is not None
                   else 'every drill sample of the project (no domain applied)'),
        'sample_population': f'drill samples of {p["sample_set"] if p["sample_set"] is not None else "the one sampling pass"}, '
                             f'{p["source_type"]} values of {p["element"]}: {n_composites} composites in {n_holes} holes',
        'compositing': f'{p["composite_length"]:g} m down the hole from the collar, length-weighted'
                       + (' over the domain\'s samples only' if domain is not None else '')
                       + f'; a composite is kept when samples with a value cover at least '
                         f'{float(p["min_coverage"]):.0%} of its length, and placed at the length-weighted centre '
                         f'of the samples it uses',
        'capping': 'none applied',
        'metal_removed': 'none (no capping)',
        'declustering': f'cell declustering in plan, cell {cell:.4g} grid units'
                        + (' (the size giving the lowest mean)' if p['decluster_cell'] is None else ' (given)')
                        + f'; declustered mean {mean:.6g}, variance {variance:.6g} of the transformed values',
        'transform': {'normal_score': 'declustered normal score (the sill does not carry over to raw grades)',
                      'log10': f'log10 of the value plus {p["floor"]:g}', 'none': 'none applied'}[p['transform']],
        'below_detection': (f'half the detection limit ({assumed["below_detection"]} values; '
                            f'{assumed["below_detection_no_limit"]} had no limit on file and took half the value)'
                            if p['bdl'] == 'half' else 'the reported value'),
        'assumptions': ['one stationary domain: one mean and one variogram throughout',
                        'the orientation (azimuth, dip' + (', plunge' if p['plunge'] else '') + ') is the data\'s'
                        + (' as scanned' if scan is not None else ' as given'),
                        f'several results for one sample: the {p["merge_strategy"]} is kept '
                        f'({assumed.get("merged", 0)} samples had more than one)',
                        f'{assumed.get("unknown_units", 0)} values in units not recognised were left out',
                        f'the directional lag: {lag_note}'],
        'limitations': ['a fitted variogram is an interpretation for review, not a mineral resource estimate',
                        'ranges beyond the lags fitted in a direction are not seen by the data',
                        'directional gamma at long lags rests on fewer holes and is not fitted past each '
                        'direction\'s max fit lag'],
        'how_fitted': (f'one weighted least-squares fit (weights: pairs per lag; downhole lags x{p["downhole_weight"]:g}) '
                       f'of nugget + {" + ".join(p["models"])} to the major, semi-major, minor and downhole '
                       f'experimental variograms at once, each lag compared with the model averaged over up to '
                       f'{p["keep"]} of its pairs\' real 3D separation vectors, each direction fitted only to its '
                       f'max fit lag, lags under {p["min_pairs"]} pairs left out; total sill '
                       + ('tied to the declustered variance' if p['sill'] == 'declustered_variance' else
                          'fitted freely' if p['sill'] == 'free' else f'fixed at {p["sill"]}')
                       + ('; directional lags from every one of the '
                          f'{sampling["pairs_within_reach"]} pairs within reach' if not sampling['sampled'] else
                          f'; directional lags from a seeded random sample of {sampling["pairs_kept"]} of the '
                          f'{sampling["pairs_within_reach"]} pairs within reach (the pairs of '
                          f'{sampling["anchors"]} of the {sampling["points"]} composites, capped at '
                          f'{sampling["max_pairs"]}); downhole lags from every pair')),
    }


def main(argv):
    args, options = arguments(argv)
    offline = options['inputs']
    p = dict(DEFAULTS)
    if args:
        with open(args[0], encoding='utf-8') as handle:
            given = json.load(handle)
        unknown = sorted(set(given) - set(DEFAULTS))
        if unknown:
            raise SystemExit(f'Unknown parameters: {", ".join(unknown)}')
        p.update({k: v for k, v in given.items() if k not in RESULT_KEYS})
    missing = [key for key in ('project', 'element') if p[key] is None]
    if missing:
        raise SystemExit(f'Set {", ".join(missing)} in the parameters file.')
    if not 0.0 < float(p['min_coverage']) <= 1.0:
        raise SystemExit('"min_coverage" is a share of the composite length, above 0 and at most 1.')
    if str(p['units']).strip().lower() not in TO_PPM:
        raise SystemExit(f'"units" must be one of {", ".join(sorted(TO_PPM))}.')
    unknown_models = [m for m in p['models'] if m not in SHAPES]
    if not p['models'] or unknown_models:
        raise SystemExit(f'"models" names one shape per structure, each one of {", ".join(SHAPES)}.')
    with open(os.path.abspath(__file__), encoding='utf-8') as handle:
        recipe = handle.read()
    env = environment()
    say(f'recipe {os.path.basename(__file__)} {RECIPE_VERSION}, sha256 '
        f'{hashlib.sha256(recipe.encode("utf-8")).hexdigest()}; python {env["python"]}; '
        + ', '.join(f'{k} {v}' for k, v in sorted(env['packages'].items())))
    say('offline: every pull read from the snapshot ' + offline if offline else 'online: pulling from ' + BASE)

    grid, samples, values, inputs, texts = pull_inputs(p, snapshot=offline)
    if offline and options['check_against']:
        with open(options['check_against'], encoding='utf-8') as handle:
            recorded = json.load(handle).get('inputs', [])
        for index, item in enumerate(inputs):
            stated = recorded[index].get('fingerprint') if index < len(recorded) else None
            if stated != item['fingerprint']:
                raise SystemExit(f'The snapshot of pull {index} ({item.get("read") or item["what"]}) is not the data '
                                 f'the filed run recorded (fingerprint {item["fingerprint"]}, filed {stated}). '
                                 f'Nothing was built.')
    for item in inputs:
        say(f'pull {item.get("read") or item["what"]}: {item["rows"]} rows, fingerprint {item["fingerprint"]}')
    grades, assumed = sample_grades(p, values)
    points, raw, holes = composites(p, samples, grades)
    if len(raw) < 50:
        raise SystemExit(f'Only {len(raw)} composites carry a {p["element"]} value on positioned samples: too few '
                         f'for a variogram. Nothing was fitted.')
    weights, cell, _table = decluster(points, raw, cell=p['decluster_cell'])
    fitted_values = transform(raw, weights, p['transform'], p['floor'])
    mean, variance = weighted_stats(fitted_values, weights)
    say(f'{len(raw)} composites in {len(np.unique(holes))} holes; declustering cell {cell:.4g}; declustered mean '
        f'{mean:.6g}, variance {variance:.6g} ({p["transform"]})')
    lag, lag_source = choose_lag(p, points, holes)
    say(f'lag {lag:g} ({lag_source})')
    directional = {'lag': lag, 'n_lags': int(p['n_lags']), 'lag_tolerance': p['lag_tolerance'],
                   'angle_tolerance': float(p['angle_tolerance']),
                   'bandwidth': p['bandwidth'] if p['bandwidth'] is not None else 1.5 * lag}
    downhole = {'lag': float(p['downhole_lag'] if p['downhole_lag'] is not None else p['composite_length']),
                'n_lags': int(p['downhole_lags'])}
    if p['sill'] == 'declustered_variance':
        total_sill = variance
    elif p['sill'] == 'free':
        total_sill = None
    else:
        total_sill = float(p['sill'])
    # Every pair within reach, enumerated ONCE for the scan and the three axes.
    pairs = PairSet(points, fitted_values, reach=max(_reach(lag, int(p['n_lags']), p['lag_tolerance']),
                                                     _reach(lag, int(p['n_lags']))))
    sampling = pairs.sampling
    say(f'pairs within reach {pairs.reach:.4g}: {sampling["pairs_within_reach"]}; '
        + (f'{sampling["pairs_kept"]} kept, those of {sampling["anchors"]} of the {sampling["points"]} composites '
           f'(seeded random anchors; the cap is {sampling["max_pairs"]} pairs)' if sampling['sampled'] else
           'every one kept'))
    scan = None
    azimuth = p['azimuth']
    if azimuth is None:
        scan = scan_azimuths(points, fitted_values, lag=lag, n_lags=int(p['n_lags']),
                             total_sill=total_sill if total_sill is not None else variance,
                             step=float(p['scan_step']), dip=float(p['dip']), plunge=float(p['plunge']),
                             angle_tolerance=directional['angle_tolerance'], bandwidth=directional['bandwidth'],
                             min_pairs=int(p['min_pairs']), models=list(p['models']), pairs=pairs)
        azimuth = scan['azimuth']
        say(f'scan: the longest range is along azimuth {azimuth:g}')
    sets = frame_variograms(points, fitted_values, holes, azimuth=azimuth, dip=float(p['dip']),
                            plunge=float(p['plunge']), directional=directional, downhole=downhole, max_fit_lag=p['max_fit_lag'],
                            downhole_weight=float(p['downhole_weight']), keep=int(p['keep']), pairs=pairs)
    frame = axes(azimuth, float(p['dip']), float(p['plunge']))
    try:
        result = fit(sets, frame=frame, total_sill=total_sill, models=list(p['models']), min_pairs=int(p['min_pairs']))
    except ValueError as error:
        raise SystemExit(f'{error} Nothing was fitted.') from None
    checks = checks_for(result, sets, scan, variance, sill=p['sill'], min_pairs=int(p['min_pairs']))
    checks.append(values_check(assumed))
    checks.append(environment_check(env))
    for check in checks:
        say(f'check {check["name"]}: {"pass" if check["pass"] else "FAIL"}: {check.get("detail", "")}')

    structures = [{'model': s['model'], 'sill': _r(s['sill'], 9), 'ranges': [_r(r, 6) for r in s['ranges']]}
                  for s in result['structures']]
    nugget = _r(result['nugget'], 9)
    directions = [{'name': s['name'], 'azimuth': _r(s['azimuth']), 'dip': _r(s['dip']), 'downhole': s['downhole'],
                   'lag': _r(s['lag']), 'lag_tolerance': _r(s['lag_tolerance']), 'n_lags': s['n_lags'],
                   'angle_tolerance': _r(s['angle_tolerance']), 'bandwidth': _r(s['bandwidth']),
                   'max_fit_lag': _r(s['max_fit_lag']), 'weight': _r(s['weight'])} for s in sets]
    for item in directions:
        if item['downhole']:                       # the contract states numbers; downhole has no one direction
            item['azimuth'], item['dip'] = 0.0, 90.0
            item['note'] = ('pairs down each hole at their own 3D separation; azimuth 0 and dip 90 are placeholders '
                            'the contract needs, not a vertical direction')
    longest = max(structures, key=lambda s: s['sill'])
    # The third angle is stated only when it is used: a run without one writes what it always wrote.
    turned = {'plunge': _r(p['plunge'])} if float(p['plunge']) else {}
    across = ('plunge the turn of the semi-major and minor axes about the major axis, clockwise looking along it'
              if turned else 'semi-major horizontal 90 degrees clockwise of it')
    anisotropy = {'azimuth': _r(azimuth), 'dip': _r(p['dip']), **turned, 'ranges': longest['ranges'],
                  'convention': f'major axis azimuth clockwise from grid north, dip below horizontal; {across}; '
                                'ranges [major, semi-major, minor] of the structure with the largest sill (the '
                                'grade-shell recipe\'s anisotropy)'}
    domain = p['domain']['tag'] if isinstance(p['domain'], dict) else p['domain']
    experimental_rows = [{'name': s['name'], 'lags': [[_r(r['h'], 4), _r(r['gamma'], 6), r['pairs']]
                                                      for r in s['lags']]} for s in sets]
    table = {'variable': p['element'], 'transform': p['transform'], 'units': p['units'],
             'declustered_mean': _r(mean, 9), 'declustered_variance': _r(variance, 9), 'decluster_cell': _r(cell),
             'nugget': nugget, 'structures': structures, 'anisotropy': anisotropy, 'directions': directions,
             'experimental': experimental_rows, 'columns': ['h', 'gamma', 'pairs'], 'pair_sampling': sampling,
             'fan': ({'directions': scan['fan'], 'candidates': [{'azimuth': c['azimuth'], 'cost': _r(c['cost'], 9),
                                                                 'ranges': [_r(r) for r in c['ranges']]}
                                                                for c in scan['candidates']]}
                     if scan is not None else None)}
    table_bytes = (json.dumps(table, indent=1, sort_keys=True) + '\n').encode('utf-8')
    table_sha256 = hashlib.sha256(table_bytes).hexdigest()
    say(f'output {OUTPUT_FILE}: nugget {nugget:g}, ' + '; '.join(
        f'{s["model"]} sill {s["sill"]:g} ranges {s["ranges"]}' for s in structures) + f', sha256 {table_sha256}')
    parameters = {**p, 'variable': p['element'], 'domain': {'tag': domain, 'file': (
        os.path.basename(p['domain_file']) if p['domain_file'] else None)},
        'nugget': nugget, 'structures': structures, 'anisotropy': anisotropy, 'directions': directions}
    name = p['name'] or f'{p["element"]} variogram' + (f' ({domain})' if domain is not None else '')
    manifest = {
        'manifest_version': 1,
        'kind': 'variogram',
        'title': name,
        'made_by': p['made_by'] or f'geoDB reference variogram recipe {RECIPE_VERSION}',
        'replaces': p['run'],
        'inputs': [{k: v for k, v in item.items() if k != 'snapshot'} for item in inputs],
        'parameters': parameters,
        'recipe': {'file': os.path.basename(__file__), 'sha256': hashlib.sha256(recipe.encode('utf-8')).hexdigest(),
                   'entry': f'uv run {os.path.basename(__file__)} parameters.json'},
        'environment': env,
        'outputs': [{'file': OUTPUT_FILE, 'sha256': table_sha256, 'role': 'table',
                     'experimental': experimental_rows}],
        # The experimental points as numbers geoDB draws (report workflow Phase 3):
        # one entry per direction in the order of `directions`; the downhole
        # direction lies along no one axis, so no model curve is drawn for it.
        'results': {'experimental': [
            {'label': s['name'], 'axis': None if s['downhole'] else min(i, 2),
             **({} if s['downhole'] else {'azimuth': _r(s['azimuth']), 'dip': _r(s['dip'])}),
             'lags': [{'lag': _r(r['h'], 4), 'gamma': _r(r['gamma'], 6), 'pairs': int(r['pairs'])}
                      for r in s['lags'][:100] if r['pairs']]}
            for i, s in enumerate(sets) if any(r['pairs'] for r in s['lags'])],
            'variance': _r(max(variance, 0.0), 9)},
        'checks': checks,
        'disclosure': disclosure(p, assumed, cell, mean, variance, len(raw), len(np.unique(holes)), scan, sampling,
                                 f'{lag:g} ({lag_source})'),
        'caveats': CAVEAT,
    }
    summary = {'name': name, 'nugget': nugget, 'structures': structures, 'anisotropy': anisotropy,
               'total_sill': _r(result['total_sill'], 9), 'composites': int(len(raw)), 'table_sha256': table_sha256,
               'checks': checks}

    if offline:
        folder = os.path.join(os.path.dirname(os.path.abspath(offline.rstrip('/'))), 'rerun')
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, OUTPUT_FILE), 'wb') as handle:
            handle.write(table_bytes)
        with open(os.path.join(folder, 'manifest.json'), 'w', encoding='utf-8') as handle:
            json.dump(manifest, handle, indent=2)
        with open(os.path.join(folder, 'run_log.txt'), 'w', encoding='utf-8') as handle:
            handle.write('\n'.join(LOG) + '\n')
        out = {**summary, 'filed': False, 'offline': True, 'wrote': folder}
        if options['check_against']:
            with open(options['check_against'], encoding='utf-8') as handle:
                filed = json.load(handle)
            stated = next((o['sha256'] for o in filed.get('outputs', []) if o.get('role') == 'table'), None)
            out['matches_filed_run'] = stated == table_sha256
            out['filed_table_sha256'] = stated
        sys.stdout.write(json.dumps(out, indent=2) + '\n')
        return

    snapshot = 'snapshot'
    for index, (item, rows) in enumerate(zip(inputs, texts, strict=True)):
        item['snapshot'] = write_snapshot(snapshot, index, item, rows)
    with open(os.path.join(snapshot, SNAPSHOT_INDEX), 'w', encoding='utf-8') as handle:
        json.dump(inputs, handle, indent=2)
    with open(OUTPUT_FILE, 'wb') as handle:
        handle.write(table_bytes)
    manifest['inputs'] = [{k: v for k, v in item.items() if k != 'snapshot'} for item in inputs]
    # What would be filed, kept here for the user to look at before any yes.
    with open('manifest.json', 'w', encoding='utf-8') as handle:
        json.dump(manifest, handle, indent=2)
    with open('run_log.txt', 'w', encoding='utf-8') as handle:
        handle.write('\n'.join(LOG) + '\n')
    if p['dry_run']:
        sys.stdout.write(json.dumps({**summary, 'filed': False,
                                     'wrote': [OUTPUT_FILE, 'manifest.json', 'run_log.txt', snapshot]}, indent=2) + '\n')
        return

    # Filing. The server's dry run first; nothing is written before the user's yes (--confirm).
    snapshots = []
    for index, item in enumerate(inputs):
        with open(os.path.join(snapshot, item['snapshot']), 'rb') as handle:
            snapshots.append((index, item, handle.read()))

    def body_of(run_manifest):
        run = {'manifest': run_manifest, 'recipe': recipe, 'recipe_name': os.path.basename(__file__),
               'log': '\n'.join(LOG)}
        if p['run'] is None:
            return {'model': 'ModelRun', 'intent': 'create', 'records': [{'project': p['project'], 'name': name,
                                                                           'run': run}]}
        return {'model': 'ModelRun', 'intent': 'update', 'records': [{'id': p['run'], 'run': run}]}

    if not options['confirm']:
        answers = [server_dry_run(upload_body(p, data, item['snapshot'], 'OT')) for _i, item, data in snapshots]
        # The run itself, dry run without its snapshot files (they are uploaded only after the yes).
        answers.append(server_dry_run(body_of(manifest)))
        would_write = ([f'project file {item["snapshot"]} ({len(data):,} bytes, the input snapshot of pull {i})'
                        for i, item, data in snapshots]
                       + [(f'a new variogram model run "{name}"' if p['run'] is None else
                           f'the next version of model run {p["run"]}') + ' (manifest, recipe, log)'])
        wait_for_yes(summary, would_write, answers, checks, confirm_token(table_sha256, p))
        return
    confirmed(options, confirm_token(table_sha256, p))
    uploaded = []
    for index, item, data in snapshots:
        stored = upload(p, data, item['snapshot'], 'OT')
        uploaded.append(stored)
        manifest['outputs'].append({'file': item['snapshot'], 'sha256': hashlib.sha256(data).hexdigest(),
                                    'role': 'snapshot', 'input': index, 'fingerprint': item['fingerprint'],
                                    'project_file': stored})
    body = body_of(manifest)
    checked = server_dry_run(body)
    if stop_at_warnings(summary, checked, options, uploaded):
        return
    answer, row = write({**body, 'dry_run': False}, key=str(uuid.uuid4()))
    filed = {**summary, 'filed': True, 'run': row['id'], 'write_id': answer.get('write_id'), 'status': row['status'],
             'warnings': [w['code'] for w in checked['warnings']] + [w['code'] for w in row.get('warnings') or []]}
    sys.stdout.write(json.dumps(filed, indent=2) + '\n')


if __name__ == '__main__':
    main(sys.argv)
