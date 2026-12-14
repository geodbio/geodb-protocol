"""The model as a PARTITION of the volume: every cell of one grid belongs to
exactly one unit (no overlap, no gap by construction), cut at the ground
surface; each unit's solid is drawn from its own cells, so the solids tile
the model the way the grid does.

    grid = label_grid(model, cell=10)
    grid.volumes()            # {unit: volume}, summing to grid.modelled_volume()
    solids = unit_solids(grid)  # {unit: (vertices, faces, volume)}
"""

from dataclasses import dataclass

import numpy as np

from .glb import closed, outward

ABOVE_GROUND = -2


@dataclass
class Grid:
    origin: np.ndarray        # the first cell's centre
    cell: float
    shape: tuple
    labels: np.ndarray        # (nx, ny, nz): index into ``names``; ABOVE_GROUND above the surface
    names: list
    blocks: np.ndarray | None = None   # fault-block label per cell (object), None when no faults
    no_value: np.ndarray | None = None  # cells the engine gave no value (taken as the basement)

    @property
    def cell_volume(self):
        return self.cell ** 3

    def centres(self):
        axes = [self.origin[i] + self.cell * np.arange(self.shape[i]) for i in range(3)]
        x, y, z = np.meshgrid(*axes, indexing="ij")
        return np.column_stack([x.ravel(), y.ravel(), z.ravel()])

    def volumes(self):
        counts = np.bincount(self.labels[self.labels >= 0].ravel(), minlength=len(self.names))
        return {name: float(counts[i] * self.cell_volume) for i, name in enumerate(self.names)}

    def modelled_volume(self):
        return float(np.count_nonzero(self.labels != ABOVE_GROUND) * self.cell_volume)

    def no_value_misplaced(self):
        """(cells with no value, of them those NOT under the basement or the unit
        just above it): a cell the engine gave no value is taken as the basement,
        which is right below the lowest base and wrong inside the sequence (a
        hole in the field, e.g. where a fault restores a point off the support)."""
        if self.no_value is None:
            return 0, 0
        allowed = {len(self.names) - 1, len(self.names) - 2}
        above = np.full(self.labels.shape, -3, dtype=np.int16)
        above[:, :, :-1] = self.labels[:, :, 1:]
        above_no_value = np.zeros(self.labels.shape, dtype=bool)
        above_no_value[:, :, :-1] = self.no_value[:, :, 1:]
        ok = np.isin(above, list(allowed) + [ABOVE_GROUND, -3]) | above_no_value
        return int(self.no_value.sum()), int((self.no_value & ~ok).sum())

    def unlabelled(self):
        """Cells below the ground that no unit claims (must be 0)."""
        return int(np.count_nonzero(self.labels == -1))


def label_grid(model, cell=None, *, ground=True, chunk=200_000):
    """Every cell's unit (and fault block). ``cell`` defaults to about 200,000
    cells in the model box."""
    from .engines import grid_cell
    lo, hi = model.box
    cell = float(cell or grid_cell((lo, hi)))
    shape = tuple(int(n) for n in np.maximum(np.floor((hi - lo) / cell), 1))
    origin = lo + cell / 2
    grid = Grid(origin=origin, cell=cell, shape=shape, labels=np.zeros(shape, dtype=np.int16), names=model.order)
    pts = grid.centres()
    labels = np.empty(len(pts), dtype=np.int16)
    no_value = np.zeros(len(pts), dtype=bool)
    blocks = np.empty(len(pts), dtype=object) if model.faults else None
    for start in range(0, len(pts), chunk):
        part = pts[start:start + chunk]
        labels[start:start + chunk], no_value[start:start + chunk] = model.unit_index_and_no_value(part)
        if blocks is not None:
            blocks[start:start + chunk] = model.block_at(part)
    if ground and model.surface is not None:
        surface = model.surface(pts[:, 0], pts[:, 1])
        labels[pts[:, 2] > surface] = ABOVE_GROUND
    grid.labels = labels.reshape(shape)
    grid.no_value = (no_value & (labels != ABOVE_GROUND)).reshape(shape)
    if blocks is not None:
        grid.blocks = blocks.reshape(shape)
    return grid


def unit_solids(grid, smallest=50):
    """``{unit: (vertices, faces, volume)}``: each unit's cells as one closed
    surface (marching cubes on the unit's indicator, padded so it closes at
    the model box). Pieces under ``smallest`` triangles are dropped (and
    counted in ``dropped``)."""
    out = {}
    for i, name in enumerate(grid.names):
        solid = mask_solid(grid, grid.labels == i, smallest)
        if solid is not None:
            out[name] = solid
    return out


def mask_solid(grid, mask, smallest=50):
    """One closed surface around the cells of ``mask`` (a boolean array of the
    grid's shape), or None when no cell is in it: marching cubes on the
    indicator, padded so it closes at the model box; pieces under
    ``smallest`` triangles dropped. ``{vertices, faces, volume, pieces, kept, closed}``."""
    from skimage import measure
    mask = np.asarray(mask, dtype=np.float32)
    if not mask.any():
        return None
    padded = np.pad(mask, 1, mode="constant", constant_values=0.0)
    vertices, faces, _n, _v = measure.marching_cubes(padded, level=0.5, spacing=(grid.cell,) * 3)
    vertices = vertices + (grid.origin - grid.cell)
    faces = faces.astype(np.int64)
    vertices, faces, pieces, kept = drop_speckle(vertices, faces, smallest)
    faces, volume = outward(vertices, faces)
    return {"vertices": vertices, "faces": faces, "volume": volume, "pieces": pieces, "kept": kept,
            "closed": closed(faces)}


def drop_speckle(vertices, faces, smallest):
    """Keep the connected pieces of at least ``smallest`` triangles."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    edges = np.vstack([faces[:, [0, 1]], faces[:, [1, 2]]])
    graph = coo_matrix((np.ones(len(edges)), (edges[:, 0], edges[:, 1])), shape=(len(vertices),) * 2)
    count, label = connected_components(graph, directed=False)
    face_label = label[faces[:, 0]]
    sizes = np.bincount(face_label, minlength=count)
    pieces = int(np.count_nonzero(sizes))
    keep = np.flatnonzero(sizes >= smallest)
    if len(keep) == 0:
        keep = np.array([int(sizes.argmax())])
    faces = faces[np.isin(face_label, keep)]
    used = np.unique(faces)
    remap = np.full(len(vertices), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    return vertices[used], remap[faces], pieces, len(keep)
