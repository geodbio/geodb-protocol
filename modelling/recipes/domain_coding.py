#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "numpy==2.2.5",
#     "pyarrow==24.0.0",
# ]
# ///
"""Reference helper: tag drill samples or logged intervals by 3D geometry
(inside a solid, above or below a surface) and evaluate a surface at points.

Two ways to use it. As a LIBRARY: download it beside your own script and
import its functions (``read_glb``, ``mesh_report``, ``inside_solid``, ``inside_by_vote``,
``crossings``, ``surface_z``, ``side_of_surface``, ``heightfield_z``,
``interval_share``); each is tested in geoDB's own test suite on meshes whose
inside is known exactly. As a RECIPE: it pulls the rows of one read (drill
samples by default; any interval read whose rows carry ``xyz_from`` /
``xyz_to``), downloads the project's mesh layers the rules name, and writes
one tag per row to ``domains.csv`` and ``domains.parquet`` (``id`` and
``domain`` columns, the variogram recipe's ``domain_file``), with a summary.
It files nothing in geoDB.

    pull the rows (id, hole, depths, desurveyed ends on the local grid)
    -> download each mesh layer a rule names (its .glb, as filed)
    -> for each rule, in order: inside / outside a closed solid, above /
       below a surface (along its "up" direction: a fault's pole for its
       hanging wall)
    -> each row takes the first rule it passes (at its mid-point, or by the
       majority of its length), else "default"
    -> the tags, each rule's share of each row, and the checks

    export GEODB_SESSION_KEY=...        # or GEODB_TOKEN for a key of your own
    uv run domain_coding.py parameters.json

Offline, with no key: ``uv run domain_coding.py parameters.json --inputs ./snapshot/``.

parameters.json, at least: {"project": 123, "rules": [{"name": "ore",
"layer": 45, "test": "inside"}]}. A rule names a mesh layer (``layer``, its
id in ``mesh-layers/``) or a local ``.glb`` (``file``) and a ``test``:
``inside``, ``outside``, ``above`` or ``below``. ``up`` (default [0, 0, 1])
is the direction "above" points along.

THE METHOD (fast, no mesh library, no ray accelerator). Every test is a
count of crossings along one straight line: the surface's triangles are
bucketed by the plan cell they cover (in the frame where "up" is Z), and each
point is tested only against the triangles of its own cell with exact edge
functions. A point is inside a closed solid when an odd number of triangles
lie above it. Rays through a shared edge or vertex are counted once (each
edge belongs to exactly one of its two triangles, decided the same way from
both sides). The cost grows with the points times the few triangles per
cell, not with points times triangles: 400,000 points against a 32,768
triangle solid take seconds on 2 CPUs (a general mesh library's
point-in-mesh test without its ray accelerator was measured taking minutes
and running out of memory at that size). Needs: numpy only (pyarrow to
write Parquet).

Honesty rules it applies: a solid that is not closed is reported, inside /
outside is then taken by the majority of three perpendicular lines from each
point (a hole lets one escape, rarely two), and the rows where the lines
disagree are counted; a point whose line misses a surface is NOT COVERED,
never guessed above or below, and a line that crosses a surface more than
once (a fold, a doubled sheet) is counted; all appear in the checks.

Frame: the mesh and the rows must be in the same frame: geoDB's meshes and
the reads' ``xyz_from`` / ``xyz_to`` are both in the project local grid, Z
up, in the grid's unit. A .glb is read as written (Z up, as geoDB's meshes
are), with any node transforms applied.
"""
import csv
import hashlib
import json
import os
import platform
import re
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import numpy as np

RECIPE_VERSION = '1.0'

DEFAULTS = {
    'project': None,            # the project id (required)
    'rules': None,              # [{"name", "layer" or "file", "test", "up"?}], in precedence order (required)
    'read': 'drill-samples/',   # the rows to tag: any read whose rows carry id, bhid, depths, xyz_from, xyz_to
    'filters': {},              # more filters for that read, for example {"set": 3}
    'default': None,            # the tag of a row no rule takes (None leaves it empty)
    'tag_by': 'midpoint',       # 'midpoint', or 'majority' (more than half of the row's length passes)
    'steps': 10,                # points along each row for its share of each rule
    'output': 'domains',        # the file stem: domains.csv, domains.parquet, domains.json
}
TESTS = ('inside', 'outside', 'above', 'below')
CAVEAT = ('Domain tags made by geometry from the meshes named, for selecting data. They inherit every error of '
          'those meshes and are not a geological interpretation in themselves.')
BASE = os.environ.get('GEODB_BASE_URL', 'https://api.geodb.io').rstrip('/')
SNAPSHOT_INDEX = 'inputs.json'
ROW_FIELDS = ['id', 'bhid', 'depth_from', 'depth_to', 'xyz_from', 'xyz_to']
LOG = []


# --------------------------------------------------------------------------- #
# Reading a mesh                                                                #
# --------------------------------------------------------------------------- #
_COMPONENTS = {5120: 'i1', 5121: 'u1', 5122: '<i2', 5123: '<u2', 5125: '<u4', 5126: '<f4'}
_WIDTH = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}


def _accessor(document, binary, index):
    accessor = document['accessors'][index]
    if 'sparse' in accessor:
        raise ValueError('A sparse accessor is not read: export the mesh without sparse storage.')
    view = document['bufferViews'][accessor['bufferView']]
    dtype = np.dtype(_COMPONENTS[accessor['componentType']])
    width = _WIDTH[accessor['type']]
    start = view.get('byteOffset', 0) + accessor.get('byteOffset', 0)
    stride = view.get('byteStride') or dtype.itemsize * width
    count = accessor['count']
    if stride == dtype.itemsize * width:
        flat = np.frombuffer(binary, dtype=dtype, count=count * width, offset=start)
        return flat.reshape(count, width).astype(np.float64 if dtype.kind == 'f' else np.int64)
    rows = np.frombuffer(binary, dtype=np.uint8, count=stride * (count - 1) + dtype.itemsize * width, offset=start)
    out = np.empty((count, width), dtype=np.float64 if dtype.kind == 'f' else np.int64)
    for k in range(count):
        out[k] = np.frombuffer(rows[k * stride:k * stride + dtype.itemsize * width].tobytes(), dtype=dtype)
    return out


def _node_matrix(node):
    if 'matrix' in node:
        return np.array(node['matrix'], dtype=np.float64).reshape(4, 4).T     # glTF stores column-major
    t = np.eye(4)
    t[:3, 3] = node.get('translation', [0.0, 0.0, 0.0])
    x, y, z, w = node.get('rotation', [0.0, 0.0, 0.0, 1.0])
    r = np.eye(4)
    r[:3, :3] = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                 [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                 [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    s = np.diag(list(node.get('scale', [1.0, 1.0, 1.0])) + [1.0])
    return t @ r @ s


def read_glb(data):
    """``(vertices[n, 3], faces[m, 3])`` from a binary glTF 2 file: every
    triangle primitive of the default scene, with node transforms applied,
    coordinates as written (geoDB's meshes are Z up in the project local
    grid). Raises ``ValueError`` on anything else."""
    if len(data) < 20 or data[:4] != b'glTF':
        raise ValueError('Not a binary glTF (.glb) file.')
    version, _length = struct.unpack_from('<II', data, 4)
    if version != 2:
        raise ValueError(f'glTF version {version}; only version 2 is read.')
    offset, document, binary = 12, None, b''
    while offset + 8 <= len(data):
        size, kind = struct.unpack_from('<II', data, offset)
        chunk = data[offset + 8:offset + 8 + size]
        if kind == 0x4E4F534A:
            document = json.loads(chunk)
        elif kind == 0x004E4942:
            binary = bytes(chunk)
        offset += 8 + size
    if document is None:
        raise ValueError('The .glb has no JSON chunk.')
    if document.get('extensionsRequired'):
        raise ValueError(f'The .glb requires extensions ({", ".join(document["extensionsRequired"])}): export it '
                         f'without compression.')
    vertices, faces, base = [], [], 0
    scene = document.get('scenes', [{}])[document.get('scene', 0)] if document.get('scenes') else {}
    roots = scene.get('nodes', list(range(len(document.get('nodes', [])))))
    stack = [(root, np.eye(4)) for root in roots]
    while stack:
        index, parent = stack.pop()
        node = document['nodes'][index]
        matrix = parent @ _node_matrix(node)
        stack.extend((child, matrix) for child in node.get('children', []))
        if 'mesh' not in node:
            continue
        for primitive in document['meshes'][node['mesh']]['primitives']:
            mode = primitive.get('mode', 4)
            if mode not in (4, 5, 6):
                continue
            points = _accessor(document, binary, primitive['attributes']['POSITION'])[:, :3]
            points = points @ matrix[:3, :3].T + matrix[:3, 3]
            if 'indices' in primitive:
                order = _accessor(document, binary, primitive['indices']).ravel()
            else:
                order = np.arange(len(points))
            if mode == 4:
                tri = order[:len(order) // 3 * 3].reshape(-1, 3)
            elif mode == 5:
                tri = np.array([(order[k], order[k + 1], order[k + 2]) if k % 2 == 0 else
                                (order[k + 1], order[k], order[k + 2]) for k in range(len(order) - 2)])
            else:
                tri = np.array([(order[0], order[k], order[k + 1]) for k in range(1, len(order) - 1)])
            if len(tri):
                vertices.append(points)
                faces.append(tri.reshape(-1, 3) + base)
                base += len(points)
    if not faces:
        raise ValueError('The .glb holds no triangles.')
    return np.vstack(vertices), np.vstack(faces).astype(np.int64)


def weld(vertices, faces, tolerance=1e-6):
    """Merge vertices closer than ``tolerance`` (separate primitives of one
    surface share no vertices until welded)."""
    scale = max(float(np.ptp(vertices, axis=0).max()), 1.0)
    keys = np.round(vertices / (tolerance * scale)).astype(np.int64)
    _, first, inverse = np.unique(keys, axis=0, return_index=True, return_inverse=True)
    return vertices[first], inverse.ravel()[faces]


def mesh_report(vertices, faces):
    """``closed`` (every edge shared by exactly two triangles), the counts of
    ``boundary_edges`` (one triangle) and ``non_manifold_edges`` (more than
    two), ``degenerate`` triangles, after welding coincident vertices."""
    vertices, faces = weld(np.asarray(vertices, dtype=np.float64), np.asarray(faces, dtype=np.int64))
    edges = np.sort(np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1)
    _, shared = np.unique(edges, axis=0, return_counts=True)
    a, b, c = (vertices[faces[:, k]] for k in range(3))
    degenerate = int(np.count_nonzero(np.linalg.norm(np.cross(b - a, c - a), axis=1) == 0))
    boundary, many = int(np.count_nonzero(shared == 1)), int(np.count_nonzero(shared > 2))
    return {'closed': bool(len(faces) and boundary == 0 and many == 0), 'triangles': int(len(faces)),
            'boundary_edges': boundary, 'non_manifold_edges': many, 'degenerate': degenerate}


# --------------------------------------------------------------------------- #
# The engine: straight lines through bucketed triangles                         #
# --------------------------------------------------------------------------- #
def _frame(up):
    """Rows of a right-handed rotation taking ``up`` to +Z (None: identity)."""
    if up is None:
        return None
    e3 = np.asarray(up, dtype=np.float64)
    e3 = e3 / np.linalg.norm(e3)
    if np.allclose(e3, [0.0, 0.0, 1.0], atol=0.0, rtol=0.0):
        return None
    a = np.array([1.0, 0.0, 0.0]) if abs(e3[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    e1 = a - (a @ e3) * e3
    e1 /= np.linalg.norm(e1)
    return np.vstack([e1, np.cross(e3, e1), e3])


class PlanIndex:
    """The triangles of a mesh bucketed by the plan cells (X, Y) they cover,
    for exact vertical-line tests. Build once, query many points."""

    def __init__(self, vertices, faces, up=None, max_cells=4_000_000, max_entries=20_000_000):
        rotation = _frame(up)
        vertices = np.asarray(vertices, dtype=np.float64)
        self.rotation = rotation
        if rotation is not None:
            vertices = vertices @ rotation.T
        tri = vertices[np.asarray(faces, dtype=np.int64)]
        a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
        area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
        span = max(float(np.ptp(vertices[:, :2], axis=0).max()), 1e-9)
        keep = np.abs(area) > 1e-13 * span * span          # a triangle seen edge-on is grazed, never crossed
        a, b, c, area = a[keep], b[keep], c[keep], area[keep]
        self.facing = np.sign(area)
        flip = area < 0                                     # make each one counter-clockwise in plan
        b, c = np.where(flip[:, None], c, b), np.where(flip[:, None], b, c)
        self.z = np.column_stack([a[:, 2], b[:, 2], c[:, 2]])
        # Edge k is opposite vertex k: B->C, C->A, A->B. Each edge is evaluated
        # from its endpoints in ONE canonical order (the lower (x, y) first),
        # so the two triangles sharing it compute exactly opposite values.
        self.origin, self.delta, self.sign, self.owned = [], [], [], []
        for u, v in ((b, c), (c, a), (a, b)):
            swap = (u[:, 0] > v[:, 0]) | ((u[:, 0] == v[:, 0]) & (u[:, 1] > v[:, 1]))
            start = np.where(swap[:, None], v[:, :2], u[:, :2])
            end = np.where(swap[:, None], u[:, :2], v[:, :2])
            self.origin.append(start)
            self.delta.append(end - start)
            self.sign.append(np.where(swap, -1.0, 1.0))
            d = v[:, :2] - u[:, :2]
            # A point exactly on an edge belongs to the triangle for which the
            # edge is a "left" or "top" edge (the rasteriser's rule): exactly
            # one of the two triangles that share it.
            self.owned.append((d[:, 1] < 0) | ((d[:, 1] == 0) & (d[:, 0] < 0)))
        self.count = len(a)
        if not self.count:
            self.cells = None
            return
        low = np.minimum(np.minimum(a[:, :2], b[:, :2]), c[:, :2])
        high = np.maximum(np.maximum(a[:, :2], b[:, :2]), c[:, :2])
        self.low = low.min(axis=0)
        extent = np.maximum(high.max(axis=0) - self.low, 1e-9)
        # The cell follows the triangles' AREA (the side of a square of twice
        # it), not their bounding boxes: a long thin triangle has a long box
        # and would make every cell hold most of the mesh. It grows only while
        # the grid or the (cell, triangle) entries would pass their caps.
        side = np.sqrt(np.abs(area))
        size = max(float(np.median(side)), float(extent.max()) / 4096.0, 1e-9)
        while True:
            lo = np.floor((low - self.low) / size).astype(np.int64)
            hi = np.floor((high - self.low) / size).astype(np.int64)
            wide = hi[:, 0] - lo[:, 0] + 1
            counts = wide * (hi[:, 1] - lo[:, 1] + 1)
            if np.prod(np.ceil(extent / size) + 1) <= max_cells and int(counts.sum()) <= max_entries:
                break
            size *= 1.5
        self.size = size
        self.shape = (np.ceil(extent / size) + 1).astype(np.int64)
        owner = np.repeat(np.arange(self.count), counts)
        local = np.arange(int(counts.sum())) - np.repeat(np.cumsum(counts) - counts, counts)
        cell = (lo[owner, 0] + local % wide[owner]) * self.shape[1] + lo[owner, 1] + local // wide[owner]
        order = np.argsort(cell, kind='stable')
        self.cells = owner[order]
        self.starts = np.searchsorted(cell[order], np.arange(int(np.prod(self.shape)) + 1))

    def hits(self, points, pairs_per_chunk=4_000_000):
        """Every (point, triangle) whose vertical line crosses: yields
        ``(point index, triangle index, z of the crossing, the point's z)``
        in the index's frame."""
        points = np.asarray(points, dtype=np.float64)
        if points.shape[1] == 2:
            points = np.column_stack([points, np.zeros(len(points))])
        if self.rotation is not None:
            points = points @ self.rotation.T
        if self.cells is None or not len(points):
            return
        cell2 = np.floor((points[:, :2] - self.low) / self.size).astype(np.int64)
        inside = np.all((cell2 >= 0) & (cell2 < self.shape), axis=1)
        which = np.flatnonzero(inside)
        cell = cell2[which, 0] * self.shape[1] + cell2[which, 1]
        counts = self.starts[cell + 1] - self.starts[cell]
        cumulative = np.cumsum(counts)
        start = 0
        while start < len(which):           # chunks of at most pairs_per_chunk tests (one point at least)
            done = int(cumulative[start - 1]) if start else 0
            stop = max(int(np.searchsorted(cumulative, done + pairs_per_chunk, side='right')), start + 1)
            yield from self._test(points, which[start:stop], cell[start:stop], counts[start:stop])
            start = stop

    def _test(self, points, which, cell, counts):
        total = int(counts.sum())
        if not total:
            return
        point = np.repeat(which, counts)
        local = np.arange(total) - np.repeat(np.cumsum(counts) - counts, counts)
        tri = self.cells[np.repeat(self.starts[cell], counts) + local]
        p = points[point, :2]
        weights, ok = [], np.ones(total, dtype=bool)
        for k in range(3):
            o, d = self.origin[k][tri], self.delta[k][tri]
            w = self.sign[k][tri] * (d[:, 0] * (p[:, 1] - o[:, 1]) - d[:, 1] * (p[:, 0] - o[:, 0]))
            ok &= (w > 0) | ((w == 0) & self.owned[k][tri])
            weights.append(w)
        if not ok.any():
            return
        w0, w1, w2 = (w[ok] for w in weights)
        tri = tri[ok]
        z = (w0 * self.z[tri, 0] + w1 * self.z[tri, 1] + w2 * self.z[tri, 2]) / (w0 + w1 + w2)
        yield point[ok], tri, z, points[point[ok], 2]


def crossings(points, vertices, faces, *, up=None, index=None):
    """``(above, below)``: for each point, how many of the mesh's triangles
    its line along ``up`` crosses beyond it and behind it. On a closed solid
    both have the parity of being inside; where they differ the line escaped
    through a hole in the mesh."""
    index = index or PlanIndex(vertices, faces, up=up)
    above = np.zeros(len(points), dtype=np.int64)
    below = np.zeros(len(points), dtype=np.int64)
    for point, _tri, z, own in index.hits(points):
        above += np.bincount(point[z > own], minlength=len(points))
        below += np.bincount(point[z < own], minlength=len(points))
    return above, below


def _vote_indexes(vertices, faces, up=None):
    """The three plan indexes of :func:`inside_by_vote`: along ``up`` and two
    directions perpendicular to it and to each other."""
    rotation = _frame(up)
    e1, e2, e3 = (np.eye(3) if rotation is None else rotation)
    return [PlanIndex(vertices, faces, up=tuple(e)) if not np.allclose(e, [0.0, 0.0, 1.0]) else
            PlanIndex(vertices, faces) for e in (e3, e1, e2)]


def inside_by_vote(points, vertices, faces, *, up=None, indexes=None):
    """``(inside, votes)`` for a solid that may not be closed: three
    perpendicular lines from each point (along ``up``, default Z, and two
    across it) each say inside on an odd count of crossings beyond the
    point, and the majority wins. A hole lets one line escape, rarely two.
    ``votes`` (0 to 3) is how many said inside; where it is 1 or 2 the lines
    disagreed (report those). On a closed solid use :func:`inside_solid`."""
    indexes = indexes or _vote_indexes(vertices, faces, up=up)
    points = np.asarray(points, dtype=np.float64)
    votes = np.zeros(len(points), dtype=np.int64)
    for index in indexes:
        votes += crossings(points, None, None, index=index)[0] % 2
    return votes >= 2, votes


def inside_solid(points, vertices, faces, *, index=None):
    """True where a point is inside a closed solid (an odd number of its
    triangles above it). Check the solid with :func:`mesh_report` first, and
    where it matters compare both rays with :func:`crossings`."""
    above, _below = crossings(points, vertices, faces, index=index)
    return above % 2 == 1


def surface_z(points_xy, vertices, faces, *, pick='highest', index=None):
    """``(z, hits)``: the surface's height at each plan point (the highest
    sheet, or the lowest with ``pick='lowest'``; NaN where the surface does
    not reach) and how many sheets the vertical line crosses (more than one:
    an overturned or folded surface)."""
    points_xy = np.asarray(points_xy, dtype=np.float64)[:, :2]
    index = index or PlanIndex(vertices, faces)
    highest = pick == 'highest'
    z = np.full(len(points_xy), -np.inf if highest else np.inf)
    hits = np.zeros(len(points_xy), dtype=np.int64)
    for point, _tri, height, _own in index.hits(points_xy):
        hits += np.bincount(point, minlength=len(points_xy))
        (np.maximum if highest else np.minimum).at(z, point, height)
    z[np.isinf(z)] = np.nan
    return z, hits


def heightfield_z(points_xy, heightfield):
    """Bilinear height of a regular grid ``{"origin": [x0, y0], "cell": [dx,
    dy], "z": [[...]]}`` (``z[i][j]`` at x0 + i dx, y0 + j dy) at plan
    points; NaN outside the grid or next to a missing node."""
    points_xy = np.asarray(points_xy, dtype=np.float64)[:, :2]
    grid = np.asarray(heightfield['z'], dtype=np.float64)
    fx = (points_xy[:, 0] - float(heightfield['origin'][0])) / float(heightfield['cell'][0])
    fy = (points_xy[:, 1] - float(heightfield['origin'][1])) / float(heightfield['cell'][1])
    nx, ny = grid.shape
    out = np.full(len(points_xy), np.nan)
    ok = (fx >= 0) & (fx <= nx - 1) & (fy >= 0) & (fy <= ny - 1)
    i = np.minimum(np.floor(fx[ok]).astype(np.int64), nx - 2)
    j = np.minimum(np.floor(fy[ok]).astype(np.int64), ny - 2)
    tx, ty = fx[ok] - i, fy[ok] - j
    out[ok] = (grid[i, j] * (1 - tx) * (1 - ty) + grid[i + 1, j] * tx * (1 - ty)
               + grid[i, j + 1] * (1 - tx) * ty + grid[i + 1, j + 1] * tx * ty)
    return out


def side_of_surface(points, vertices=None, faces=None, *, up=None, heightfield=None, index=None):
    """+1 above the surface, -1 below, 0 NOT COVERED (the point's line along
    ``up`` misses it), for a triangulated surface or a ``heightfield``.
    "Above" is the side ``up`` points to: [0, 0, 1] by default; a fault's
    pole (its upward normal) makes "above" its hanging wall. Where a folded
    surface crosses the line several times, a point is above when an even
    number of sheets lie beyond it."""
    points = np.asarray(points, dtype=np.float64)
    if heightfield is not None:
        if up is not None:
            raise ValueError('A heightfield is vertical: give a triangulated surface for another "up".')
        z = heightfield_z(points[:, :2], heightfield)
        return np.where(np.isnan(z), 0, np.where(points[:, 2] > z, 1, np.where(points[:, 2] < z, -1, 0)))
    above, below = crossings(points, vertices, faces, up=up, index=index)
    return np.where(above + below == 0, 0, np.where(above % 2 == 0, 1, -1))


def interval_share(starts, ends, test, steps=10):
    """The share of each interval's length for which ``test`` (points[n, 3]
    -> bool[n]) holds, from ``steps`` evenly spaced points along it."""
    starts, ends = np.asarray(starts, dtype=np.float64), np.asarray(ends, dtype=np.float64)
    t = (np.arange(steps) + 0.5) / steps
    points = starts[:, None, :] + t[None, :, None] * (ends - starts)[:, None, :]
    return np.asarray(test(points.reshape(-1, 3)), dtype=float).reshape(len(starts), steps).mean(axis=1)


# --------------------------------------------------------------------------- #
# The API, the snapshot, the environment (as the other reference recipes)      #
# --------------------------------------------------------------------------- #
def _auth():
    key = os.environ.get('GEODB_SESSION_KEY') or os.environ.get('GEODB_TOKEN')
    if not key:
        raise SystemExit('Set GEODB_SESSION_KEY (or GEODB_TOKEN) in the environment; never write a key into a '
                         'recipe.')
    return {'Authorization': 'Grant ' + key}          # the scheme is Grant for every geoDB key


def _refusal(method, url, error):
    text = error.read()
    try:
        answer = json.loads(text)
    except ValueError:
        answer = {'detail': text[:300].decode('utf-8', 'replace')}
    return SystemExit(f'{method} {url.split("?")[0]} answered {error.code} {answer.get("reason_code", "")}: '
                      f'{answer.get("detail", "")}\n  remedy: {answer.get("remedy", "")}')


def call(method, url, headers=None):
    request = urllib.request.Request(url, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            text = response.read()
    except urllib.error.HTTPError as error:
        raise _refusal(method, url, error) from None
    return json.loads(text) if text else {}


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


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def download(path):
    """A project file's bytes. A large file answers with a redirect to a
    short-lived signed storage link: that link is followed WITHOUT the key
    (the link carries its own permission; the key never goes to the storage
    host). A sandbox allowed only the API cannot reach the storage host:
    then it stops and names the remedy (the user downloads the .glb, and the
    rule names it with "file")."""
    url = f'{BASE}/api/v2/{path}'
    opener = urllib.request.build_opener(_Stay)
    try:
        with opener.open(urllib.request.Request(url, headers=_auth()), timeout=300) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        if not (error.code in (301, 302, 303, 307, 308) and error.headers.get('Location')):
            raise _refusal('GET', url, error) from None
        location = error.headers['Location']
    try:
        with urllib.request.urlopen(urllib.request.Request(location), timeout=300) as response:
            return response.read()
    except (urllib.error.URLError, OSError) as error:
        host = urllib.parse.urlsplit(location).hostname or 'the storage host'
        reason = getattr(error, 'reason', None) or error
        raise SystemExit(f'GET {url.split("?")[0]} sends the file from {host}, which this sandbox could not reach '
                         f'({reason}).\n  remedy: ask the user to download the .glb from geoDB and give it to you, '
                         f'then name it with a "file" rule instead of "layer" (the same test). Nothing was '
                         f'tagged.') from None


def row_texts(rows, fields):
    return sorted(json.dumps({k: row.get(k) for k in fields}, sort_keys=True, separators=(',', ':'),
                             ensure_ascii=True) for row in rows)


def fingerprint_of_texts(texts):
    """The model-run contract's one rule: SHA-256 of the sorted row texts
    joined with "," inside "[" "]"."""
    return hashlib.sha256(('[' + ','.join(texts) + ']').encode('utf-8')).hexdigest()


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


def say(line):
    LOG.append(line)
    sys.stderr.write(line + '\n')


def arguments(argv):
    """``parameters.json [--inputs FOLDER]``."""
    args, options = [], {'inputs': None}
    rest = list(argv[1:])
    while rest:
        word = rest.pop(0)
        if word == '--inputs':
            if not rest:
                raise SystemExit('--inputs needs a path.')
            options['inputs'] = rest.pop(0)
        else:
            args.append(word)
    return args, options


# --------------------------------------------------------------------------- #
# The run                                                                       #
# --------------------------------------------------------------------------- #
def _source_of(rule):
    return ('layer', int(rule['layer'])) if rule.get('layer') is not None else ('file', os.path.basename(rule['file']))


def planned_inputs(p):
    """The row pull, then one input per distinct mesh the rules name, in
    rule order."""
    inputs = [{'what': f'the rows to tag ({p["read"]})', 'read': p['read'],
               'filters': {'project_id': p['project'], **(p['filters'] or {})}, 'fields': ROW_FIELDS}]
    seen = []
    for rule in p['rules']:
        source = _source_of(rule)
        if source in seen:
            continue
        seen.append(source)
        if source[0] == 'layer':
            inputs.append({'what': f'mesh layer {source[1]}', 'read': 'mesh-layers/',
                           'filters': {'project': p['project'], 'id': source[1]}, 'mesh': True, 'layer': source[1]})
        else:
            inputs.append({'what': f'mesh file {source[1]}', 'filters': {'file': source[1]}, 'mesh': True,
                           'file': rule['file']})
    return inputs


def pull_inputs(p, snapshot=None):
    """``(rows, meshes {source: bytes}, inputs, payloads)``: online from the
    API (and local files), offline from a snapshot whose every file must
    give its recorded fingerprint."""
    inputs = planned_inputs(p)
    if snapshot:
        import pyarrow.parquet as pq
        with open(os.path.join(snapshot, SNAPSHOT_INDEX), encoding='utf-8') as handle:
            recorded = json.load(handle)
        if [(i.get('read'), i.get('layer'), os.path.basename(i.get('file') or '')) for i in recorded] != \
                [(i.get('read'), i.get('layer'), os.path.basename(i.get('file') or '')) for i in inputs]:
            raise SystemExit('The snapshot holds other inputs than these rules name; nothing was tagged.')
        payloads = []
        for item, done in zip(inputs, recorded, strict=True):
            path = os.path.join(snapshot, done['snapshot'])
            if item.get('mesh'):
                with open(path, 'rb') as handle:
                    payload = handle.read()
                found = hashlib.sha256(payload).hexdigest()
            else:
                payload = sorted(pq.read_table(path).column('row').to_pylist())
                found = fingerprint_of_texts(payload)
            if found != done.get('fingerprint'):
                raise SystemExit(f'The snapshot file {done["snapshot"]} gives fingerprint {found}, but the run '
                                 f'recorded {done.get("fingerprint")}. Nothing was tagged.')
            item.update({k: v for k, v in done.items() if k not in ('what', 'read', 'fields', 'mesh', 'layer', 'file')})
            payloads.append(payload)
    else:
        payloads = []
        for item in inputs:
            if not item.get('mesh'):
                texts = row_texts(pull(item['read'], **item['filters']), ROW_FIELDS)
                item.update({'rows': len(texts), 'fingerprint': fingerprint_of_texts(texts), 'pulled_at': now()})
                payloads.append(texts)
            elif item.get('layer') is not None:
                answer = api('mesh-layers/', project=p['project'], id=item['layer'])
                layers = answer.get('mesh_layers') or []
                if not layers:
                    raise SystemExit(f'No mesh layer {item["layer"]} on project {p["project"]}. Nothing was tagged.')
                layer = layers[0]
                if not layer.get('project_file'):
                    raise SystemExit(f'Mesh layer {item["layer"]} ("{layer.get("name")}") draws no project file (a '
                                     f'layer geoDB solved): export it as a .glb first. Nothing was tagged.')
                data = download(f'project-files/{layer["project_file"]}/download/')
                item.update({'what': f'mesh layer {item["layer"]} "{layer.get("name")}" version '
                                     f'{layer.get("version")}', 'version': layer.get('version'),
                             'project_file': layer['project_file'],
                             'manifest_sha256': (layer.get('run') or {}).get('manifest_sha256'),
                             'fingerprint': hashlib.sha256(data).hexdigest(), 'pulled_at': now()})
                payloads.append(data)
            else:
                with open(item['file'], 'rb') as handle:
                    data = handle.read()
                item.update({'fingerprint': hashlib.sha256(data).hexdigest(), 'pulled_at': now()})
                payloads.append(data)
    rows = [json.loads(text) for text in payloads[0]]
    meshes = {}
    for item, payload in zip(inputs[1:], payloads[1:], strict=True):
        source = ('layer', item['layer']) if item.get('layer') is not None else ('file', os.path.basename(item['file']))
        meshes[source] = payload
    return rows, meshes, inputs, payloads


def _safe(name):
    return re.sub(r'[^A-Za-z0-9]+', '_', str(name)).strip('_') or 'rule'


def tag(p, rows, meshes):
    """Each positioned row's tag and each rule's share of it, plus the checks."""
    positioned = [r for r in rows if isinstance(r.get('xyz_from'), list) and isinstance(r.get('xyz_to'), list)
                  and len(r['xyz_from']) == 3 and len(r['xyz_to']) == 3]
    starts = np.array([r['xyz_from'] for r in positioned], dtype=np.float64).reshape(-1, 3)
    ends = np.array([r['xyz_to'] for r in positioned], dtype=np.float64).reshape(-1, 3)
    middles = (starts + ends) / 2.0
    checks, shares, passes = [], {}, {}
    built = {}
    for rule in p['rules']:
        name, test = rule['name'], rule['test']
        source = _source_of(rule)
        up = tuple(rule['up']) if rule.get('up') is not None else None
        if (source, up) not in built:
            vertices, faces = weld(*read_glb(meshes[source]))
            built[(source, up)] = (vertices, faces, PlanIndex(vertices, faces, up=up))
        vertices, faces, index = built[(source, up)]
        where = f'{source[0]} {source[1]}'
        if test in ('inside', 'outside'):
            report = mesh_report(vertices, faces)
            checks.append({'name': f'mesh_closed: {name}', 'pass': report['closed'],
                           'detail': f'{where}: {report["triangles"]} triangles, {report["boundary_edges"]} boundary '
                                     f'and {report["non_manifold_edges"]} non-manifold edges'
                                     + ('' if report['closed'] else ': inside/outside is taken by the majority of '
                                        'three perpendicular lines from each point, still unreliable near the '
                                        'holes')})
            if report['closed']:
                above, below = crossings(middles, vertices, faces, index=index)
                disagree = int(np.count_nonzero(above % 2 != below % 2))
                how = 'the line up and the line down'

                def run(points, _index=index, _test=test):
                    hit = crossings(points, None, None, index=_index)[0] % 2 == 1
                    return hit if _test == 'inside' else ~hit
            else:
                if ('vote', source, up) not in built:
                    built[('vote', source, up)] = _vote_indexes(vertices, faces, up=up)
                voters = built[('vote', source, up)]
                _inside, votes = inside_by_vote(middles, vertices, faces, indexes=voters)
                disagree = int(np.count_nonzero((votes > 0) & (votes < 3)))
                how = 'the three perpendicular lines'

                def run(points, _voters=voters, _test=test):
                    hit = inside_by_vote(points, None, None, indexes=_voters)[0]
                    return hit if _test == 'inside' else ~hit
            checks.append({'name': f'rays_agree: {name}', 'pass': disagree == 0,
                           'detail': f'{disagree} of {len(middles)} rows\' mid-points get different answers from '
                                     f'{how} (a line escaping through a hole in the mesh)'})
        else:
            above, below = crossings(middles, None, None, index=index)
            sheets = above + below
            uncovered = int(np.count_nonzero(sheets == 0))
            checks.append({'name': f'covered: {name}', 'pass': uncovered == 0,
                           'detail': f'{uncovered} of {len(middles)} rows\' mid-points are not under or over the '
                                     f'surface along {list(up) if up else [0, 0, 1]} (left untagged by this rule, '
                                     f'never guessed)'})
            several = int(np.count_nonzero(sheets > 1))
            even = int(np.count_nonzero((sheets > 0) & (sheets % 2 == 0)))
            checks.append({'name': f'one_sheet: {name}', 'pass': several == 0,
                           'detail': f'{several} of {len(middles) - uncovered} covered rows\' mid-points have a line '
                                     f'that crosses the surface more than once (a fold, an overturned limb or a '
                                     f'doubled sheet: above and below are then taken by parity); {even} cross an '
                                     f'even number of times (ambiguous: a fold, or a hole in the surface the line '
                                     f'passes through): look at those rows'})

            def run(points, _index=index, _test=test):
                s = side_of_surface(points, index=_index)
                return s == (1 if _test == 'above' else -1)
        share = interval_share(starts, ends, run, steps=int(p['steps'])) if len(starts) else np.zeros(0)
        mid = run(middles) if len(middles) else np.zeros(0, dtype=bool)
        shares[name] = share
        passes[name] = mid if p['tag_by'] == 'midpoint' else share > 0.5
    tags = []
    for k in range(len(positioned)):
        tags.append(next((rule['name'] for rule in p['rules'] if passes[rule['name']][k]), p['default']))
    return positioned, tags, shares, checks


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
        p.update(given)
    if p['project'] is None or not p['rules']:
        raise SystemExit('Set "project" and "rules" in the parameters file.')
    names = [rule.get('name') for rule in p['rules']]
    for rule in p['rules']:
        if not rule.get('name') or rule.get('test') not in TESTS or (rule.get('layer') is None) == (not rule.get('file')):
            raise SystemExit(f'Each rule needs a "name", a "test" ({", ".join(TESTS)}) and exactly one of "layer" or '
                             f'"file": {json.dumps(rule)}')
    if len(set(names)) != len(names) or p['default'] in names:
        raise SystemExit('Rule names must differ from each other and from "default".')
    if p['tag_by'] not in ('midpoint', 'majority'):
        raise SystemExit('"tag_by" is "midpoint" or "majority".')
    with open(os.path.abspath(__file__), encoding='utf-8') as handle:
        recipe = handle.read()
    env = environment()
    say(f'recipe {os.path.basename(__file__)} {RECIPE_VERSION}, sha256 '
        f'{hashlib.sha256(recipe.encode("utf-8")).hexdigest()}; python {env["python"]}; '
        + ', '.join(f'{k} {v}' for k, v in sorted(env['packages'].items())))
    say('offline: every input read from the snapshot ' + offline if offline else 'online: pulling from ' + BASE)
    rows, meshes, inputs, payloads = pull_inputs(p, snapshot=offline)
    for item in inputs:
        say(f'input {item["what"]}: fingerprint {item["fingerprint"]}')
    positioned, tags, shares, checks = tag(p, rows, meshes)
    unpositioned = len(rows) - len(positioned)
    checks.append({'name': 'rows_positioned', 'pass': unpositioned == 0,
                   'detail': f'{len(positioned)} of {len(rows)} rows carry both desurveyed ends; the other '
                             f'{unpositioned} are left untagged (no position)'})
    for check in checks:
        say(f'check {check["name"]}: {"pass" if check["pass"] else "FAIL"}: {check["detail"]}')
    counts = {}
    for value in tags:
        key = value if value is not None else 'untagged'
        counts[key] = counts.get(key, 0) + 1
    say('tags: ' + ', '.join(f'{k} {v}' for k, v in counts.items()))

    columns = ['id', 'hole', 'depth_from', 'depth_to', 'domain'] + [f'share_{_safe(n)}' for n in names]
    table = []
    for k, row in enumerate(positioned):
        bhid = row.get('bhid')
        hole = bhid.get('hole_id', bhid.get('id')) if isinstance(bhid, dict) else bhid
        table.append([row['id'], hole, row.get('depth_from'), row.get('depth_to'), tags[k]]
                     + [round(float(shares[n][k]), 6) for n in names])
    folder = os.path.join(os.path.dirname(os.path.abspath(offline.rstrip('/'))), 'rerun') if offline else '.'
    os.makedirs(folder, exist_ok=True)
    stem = os.path.join(folder, p['output'])
    with open(stem + '.csv', 'w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        writer.writerows(table)
    import pyarrow as pa
    import pyarrow.parquet as pq
    pq.write_table(pa.table({c: [r[i] for r in table] for i, c in enumerate(columns)}) if table else
                   pa.table({c: pa.array([], type=pa.string()) for c in columns}), stem + '.parquet')
    outputs = []
    for suffix in ('.csv', '.parquet'):
        with open(stem + suffix, 'rb') as handle:
            outputs.append({'file': os.path.basename(stem + suffix), 'sha256': hashlib.sha256(handle.read()).hexdigest()})
    summary = {'recipe': {'file': os.path.basename(__file__), 'version': RECIPE_VERSION,
                          'sha256': hashlib.sha256(recipe.encode('utf-8')).hexdigest()},
               'parameters': p, 'environment': env,
               'inputs': [{k: v for k, v in item.items() if k not in ('snapshot', 'mesh', 'file')} for item in inputs],
               'counts': counts, 'checks': checks, 'outputs': outputs, 'caveats': CAVEAT}
    with open(stem + '.json', 'w', encoding='utf-8') as handle:
        json.dump(summary, handle, indent=2)
    with open(os.path.join(folder, 'run_log.txt'), 'w', encoding='utf-8') as handle:
        handle.write('\n'.join(LOG) + '\n')
    result = {'rows': len(rows), 'counts': counts, 'checks': checks,
              'wrote': [os.path.basename(stem) + s for s in ('.csv', '.parquet', '.json')] + ['run_log.txt']}
    if offline:
        sys.stdout.write(json.dumps({**result, 'offline': True, 'folder': folder}, indent=2) + '\n')
        return

    snapshot = 'snapshot'
    os.makedirs(snapshot, exist_ok=True)
    import pyarrow as pa
    import pyarrow.parquet as pq
    for index, (item, payload) in enumerate(zip(inputs, payloads, strict=True)):
        if item.get('mesh'):
            item['snapshot'] = f'{index}-mesh.glb'
            with open(os.path.join(snapshot, item['snapshot']), 'wb') as handle:
                handle.write(payload)
        else:
            item['snapshot'] = f'{index}-rows.parquet'
            pq.write_table(pa.table({'row': pa.array(payload, type=pa.string())}),
                           os.path.join(snapshot, item['snapshot']), compression='zstd')
    with open(os.path.join(snapshot, SNAPSHOT_INDEX), 'w', encoding='utf-8') as handle:
        json.dump(inputs, handle, indent=2)
    sys.stdout.write(json.dumps({**result, 'snapshot': snapshot}, indent=2) + '\n')


if __name__ == '__main__':
    main(sys.argv)
