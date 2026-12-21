"""Geometric ensembles: how sure the model is of where each unit lies, given
the ranges the project (or the user) states for its faults.

    spread = ensemble.plan(data)                                  # what varies, what is held fixed, and why
    result = ensemble.run(data, order, spread, n=20, seed=7)      # N realisations on one grid
    result.probability["KLS"]                                     # per cell, the share of realisations in KLS
    shells = ensemble.shells(result)                              # P10 / P50 / P90 solid of each unit
    table = ensemble.block_table(result, data.frame)              # prob_<unit>, entropy, most_likely per block

Honesty rules (kept by the code):

* **Only a STATED range is sampled.** A fault's displacement is drawn within
  the project's ``displacement_min`` .. ``displacement_max``, or a range the
  user gives (``displacement_ranges=``, logged as their decision). A fault
  with no range keeps its displacement (stated, given or none) in every
  realisation, and the plan SAYS it is held fixed: no spread is invented.
* **Dip:** drawn within the fault's STATED dip range (geoDB ``dip_min`` ..
  ``dip_max`` on the structural feature, 0.2.1), or a range the user gives
  (``dip_ranges=``, degrees, logged as their decision; it wins). With neither,
  dip is held fixed as measured and said so. The fault pivots about the
  centre of its own data.
* **Contacts** move only within a tolerance the user states
  (``contact_tolerance=``, along the hole, in the project's length unit).
* **Nothing to vary, nothing built:** with every fault fixed and no
  tolerance, N realisations would be one model N times; :func:`plan` refuses.
* Every realisation is checked against the LOGGED data (not its jittered
  copy) and its seed is kept, so any one of them can be built again.

P90 / P50 / P10 here: the cells where the unit lies in at least 90 / 50 /
10 percent of the realisations. P90 is the smallest, surest shell; P10 the
largest. The words go with the filed object so a reader never has to guess
which way round they are.
"""

import math
import time
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from .build import ModelInputError
from .partition import ABOVE_GROUND

#: The shells filed for each unit: (member name, the least share of realisations).
LEVELS = (("P90", 0.9), ("P50", 0.5), ("P10", 0.1))
DEFAULT_MEMBER = "P50"
#: An ensemble's realisations, at most (memory: one int8 label per cell each).
MAX_REALISATIONS = 200
MIN_REALISATIONS = 2
LEVEL_WORDS = ("P90 / P50 / P10: the cells where the unit lies in at least 90 / 50 / 10 percent of the "
               "realisations (P90 the smallest, surest shell; P10 the largest)")


@dataclass
class FaultSpread:
    name: str
    displacement: tuple | None        # (low, high) sampled, or None = held fixed
    displacement_from: str            # whose range, or why it is fixed
    dip: tuple | None                 # (low, high) degrees, or None = held fixed
    dip_from: str
    measured_dip: float | None = None


@dataclass
class Spread:
    faults: list
    contact_tolerance: float | None
    decisions: list = field(default_factory=list)

    def varies(self):
        return bool(self.contact_tolerance) or any(f.displacement or f.dip for f in self.faults)

    def fixed(self):
        """The faults nothing about which is sampled."""
        return [f.name for f in self.faults if not f.displacement and not f.dip]


@dataclass
class Realisation:
    index: int
    seed: int
    draws: list                       # [{"what", "value", "source"}]
    checks: list
    seconds: float
    peak_memory_mb: float
    error: str | None = None


@dataclass
class Ensemble:
    order: list
    spread: Spread
    seed: int
    grid: object                      # the realisations' common grid (partition.Grid of the first)
    labels: np.ndarray                # (n_built, cells) int8, C order of grid.shape; ABOVE_GROUND above
    realisations: list
    first_model: object = None
    probability: dict = field(default_factory=dict)   # unit -> (nx, ny, nz) float32, NaN above ground
    entropy: np.ndarray | None = None
    most_likely: np.ndarray | None = None              # index into order, -1 above ground

    @property
    def built(self):
        return [r for r in self.realisations if r.error is None]

    @property
    def failed(self):
        return [r for r in self.realisations if r.error is not None]


# --------------------------------------------------------------------------- #
# What varies                                                                   #
# --------------------------------------------------------------------------- #
def _range(value):
    low, high = (float(v) for v in value)
    if not (math.isfinite(low) and math.isfinite(high)) or low > high:
        raise ModelInputError(f"A range is (low, high) with low not above high; {value!r} is not.")
    return low, high


def fault_normals(data, name):
    """The fault's measured normals (unit vectors, pointing up) and their points."""
    table = data.table("fault_orientations")
    if not len(table) or "fault_name" not in table:
        return np.zeros((0, 3)), np.zeros((0, 3))
    part = table[table["fault_name"] == name]
    if "xyz_status" in part:
        part = part[part["xyz_status"] == "ok"]
    part = part[["X", "Y", "Z", "gx", "gy", "gz"]].dropna()
    normals = np.array(part[["gx", "gy", "gz"]].to_numpy(dtype=float))
    if not len(normals):
        return normals, normals
    normals /= np.linalg.norm(normals, axis=1)[:, None]
    normals[normals[:, 2] < 0] *= -1
    return normals, part[["X", "Y", "Z"]].to_numpy(dtype=float)


def axial_mean(normals):
    """The AXIAL mean of plane normals (0.2.1): the principal axis of the
    orientation tensor, pointing up. A plain vector mean of upward normals
    cancels for a steep plane logged dipping either way (85 E and 85 W
    averaged to a flat plane); the axis does not."""
    _values, axes = np.linalg.eigh(normals.T @ normals)
    axis = axes[:, -1]
    if axis[2] < 0:
        axis = -axis
    return axis / np.linalg.norm(axis)


def mean_dip(normals):
    """Dip (degrees) of the axial mean of the normals, or None."""
    if not len(normals):
        return None
    mean = axial_mean(normals)
    return float(np.degrees(np.arccos(np.clip(abs(mean[2]), 0, 1))))


def plan(data, *, displacement_ranges=None, dip_ranges=None, contact_tolerance=None, displacements=None):
    """What each realisation samples and what it holds fixed, with why, as
    :class:`Spread` (its ``decisions`` in the model-run shape).
    ``displacements``: the single values the user gave (``build``'s), named
    as theirs where a fault is held fixed. Raises
    :class:`ModelInputError` when nothing can vary."""
    displacement_ranges = {k: _range(v) for k, v in (displacement_ranges or {}).items()}
    dip_ranges = {k: _range(v) for k, v in (dip_ranges or {}).items()}
    names = data.faults()
    unknown = sorted((set(displacement_ranges) | set(dip_ranges)) - set(names))
    if unknown:
        raise ModelInputError(f"A range is given for {', '.join(unknown)}, which has no location or orientation on "
                              "the project.")
    for name, (low, high) in dip_ranges.items():
        if low < 0 or high > 90:
            raise ModelInputError(f"The dip range of {name} is {low:g} to {high:g}: a dip lies in 0 to 90 degrees.")
    if contact_tolerance is not None:
        contact_tolerance = float(contact_tolerance)
        if not math.isfinite(contact_tolerance) or contact_tolerance < 0:
            raise ModelInputError("contact_tolerance is a length along the hole, 0 or more.")
        contact_tolerance = contact_tolerance or None
    stated = {row.get("fault_name"): row for row in data.rows.get("fault_properties") or []}
    faults, decisions = [], []
    for name in names:
        props = stated.get(name) or {}
        low, high = props.get("displacement_min"), props.get("displacement_max")
        displacement = None
        if name in displacement_ranges:
            displacement, d_from = displacement_ranges[name], "the user's range"
        elif low is not None and high is not None:
            displacement, d_from = _range((low, high)), "the project's stated range"
        if displacement and displacement[0] == displacement[1]:      # a range with no width is one value
            displacement, d_from = None, f"held fixed at {displacement[0]:g}: {d_from} has no width"
        elif not displacement:
            value = props.get("displacement")
            given = (displacements or {}).get(name)
            d_from = (f"held fixed at the user's displacement {abs(float(given)):g}: no range is stated"
                      if given is not None else
                      "held fixed at the stated displacement " + f"{float(value):g}: the project states no range"
                      if value is not None else
                      "held fixed with NO offset (a surface only): the project states neither a displacement nor "
                      "a range")
            if low is not None or high is not None:
                d_from += f" (only one end of a range is stated: min {low}, max {high})"
        normals, _pts = fault_normals(data, name)
        measured = mean_dip(normals)
        dip_low, dip_high = props.get("dip_min"), props.get("dip_max")
        if name in dip_ranges:
            dip, dip_from = dip_ranges[name], "the user's range"
        elif dip_low is not None and dip_high is not None:
            # 0.2.1: a dip range STATED on the fault (geoDB dip_min / dip_max) is sampled like a
            # stated displacement range, and named as the project's.
            dip, dip_from = _range((dip_low, dip_high)), "the project's stated range"
            if dip[0] < 0 or dip[1] > 90:
                raise ModelInputError(f"The stated dip range of {name} is {dip[0]:g} to {dip[1]:g}: a dip lies in "
                                      "0 to 90 degrees.")
        else:
            dip = None
            dip_from = "held fixed as measured: the project states no dip range"
            if dip_low is not None or dip_high is not None:
                dip_from += f" (only one end of a dip range is stated: min {dip_low}, max {dip_high})"
        if dip is not None and measured is None:
            if dip_from == "the user's range":
                raise ModelInputError(f"A dip range is given for {name}, which has no measured orientation to "
                                      "turn: give it orientations first, or leave its dip fixed.")
            # A range stated on the project never stops the ensemble (review): it is said and held.
            dip, dip_from = None, (f"held fixed: the project states a dip range {dip[0]:g} to {dip[1]:g} but the "
                                   "fault has no measured orientation to turn")
        if dip is not None:
            if dip[0] == dip[1]:
                dip, dip_from = None, f"held fixed: {dip_from} {dip[0]:g} to {dip[1]:g} has no width"
        faults.append(FaultSpread(name=name, displacement=displacement, displacement_from=d_from, dip=dip,
                                  dip_from=dip_from, measured_dip=measured))
        if displacement:
            decisions.append({
                "choice": f"fault {name}: displacement sampled uniformly from {d_from} {displacement[0]:g} to "
                          f"{displacement[1]:g}",
                "alternatives": ["hold it at one value", "a range the user states"],
                "reason": ("the range the user gave" if d_from == "the user's range" else
                           "stated on the fault (displacement_min, displacement_max)"),
                "effect": "the offset across the fault differs between realisations, within the range only"})
        else:
            decisions.append({
                "choice": f"fault {name}: displacement {d_from}",
                "alternatives": ["a displacement range the user states (displacement_ranges)"],
                "reason": "no spread is invented for a fault: only a stated range is sampled",
                "effect": "the same offset in every realisation, so the spread here says nothing about this fault"})
        if dip:
            decisions.append({
                "choice": f"fault {name}: dip sampled uniformly from {dip_from} {dip[0]:g} to {dip[1]:g} "
                          f"degrees (measured {measured:.1f}), turning the fault about the centre of its data",
                "alternatives": ["hold the measured dip"],
                "reason": ("the range the user gave" if dip_from == "the user's range" else
                           "stated on the fault (dip_min, dip_max)"),
                "effect": "the fault's surface pivots on its strike line through its data's centre"
                          + ("" if dip[0] <= measured <= dip[1] else
                             "; the measured dip lies OUTSIDE this range, so no realisation fits the measurements")})
        else:
            decisions.append({
                "choice": f"fault {name}: dip {dip_from}",
                "alternatives": ["a dip range the user states (dip_ranges)"],
                "reason": "no spread is invented for a fault: only a stated range is sampled",
                "effect": "the same fault surface in every realisation"})
    if contact_tolerance:
        decisions.append({
            "choice": f"contacts moved along their hole by up to {contact_tolerance:g} either way (uniform), each "
                      "contact on its own",
            "alternatives": ["contacts as logged"],
            "reason": "the tolerance the user stated for the logged depths",
            "effect": "unit thicknesses and contact positions vary within it; every check still scores the "
                      "logged contacts"})
    else:
        decisions.append({
            "choice": "contacts as logged in every realisation",
            "alternatives": ["a tolerance the user states (contact_tolerance)"],
            "reason": "no tolerance was stated",
            "effect": "the spread comes from the faults alone"})
    spread = Spread(faults=faults, contact_tolerance=contact_tolerance, decisions=decisions)
    if not spread.varies():
        raise ModelInputError(
            "Nothing can vary: no fault has a stated displacement range, the user gave no dip or displacement "
            "range and no contact tolerance, so every realisation would be the same model. Ask the user for the "
            "ranges they believe (displacement_ranges, dip_ranges, contact_tolerance), or file the single model.")
    return spread


# --------------------------------------------------------------------------- #
# One realisation's data                                                        #
# --------------------------------------------------------------------------- #
def _rotation(axis, angle):
    """Rodrigues: the matrix turning by ``angle`` radians about the unit ``axis``."""
    x, y, z = axis
    k = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + math.sin(angle) * k + (1 - math.cos(angle)) * (k @ k)


def dip_turn(normals, target):
    """The rotation (3x3) about the fault's strike line taking the mean
    normal's dip to ``target`` degrees."""
    mean = axial_mean(normals)
    horizontal = np.array([mean[0], mean[1], 0.0])
    if np.linalg.norm(horizontal) < 1e-9:                # a flat fault: any horizontal strike
        horizontal = np.array([1.0, 0.0, 0.0])
    horizontal /= np.linalg.norm(horizontal)
    strike = np.array([-horizontal[1], horizontal[0], 0.0])
    now = math.degrees(math.acos(min(1.0, abs(mean[2]))))
    delta = math.radians(target - now)
    best = None
    for sign in (1, -1):
        turn = _rotation(strike, sign * delta)
        turned = turn @ mean
        dip = math.degrees(math.acos(min(1.0, abs(turned[2]))))
        if best is None or abs(dip - target) < best[0]:
            best = (abs(dip - target), turn)
    return best[1]


def _hole_directions(contacts):
    """Per row, the unit vector down the hole at that contact (from the hole's
    other contacts; straight down where the hole has only one)."""
    out = np.tile([0.0, 0.0, -1.0], (len(contacts), 1))
    for _hole, rows in contacts.groupby("hole", sort=False):
        part = rows.drop_duplicates("depth").sort_values("depth")
        xyz = part[["X", "Y", "Z"]].to_numpy(dtype=float)
        depth = part["depth"].to_numpy(dtype=float)
        ok = np.all(np.isfinite(xyz), axis=1)
        xyz, depth = xyz[ok], depth[ok]
        if len(depth) < 2:
            continue
        for index, row in rows.iterrows():
            i = int(np.clip(np.searchsorted(depth, row["depth"]), 1, len(depth) - 1))
            step = xyz[i] - xyz[i - 1]
            span = depth[i] - depth[i - 1]
            if span > 0 and np.linalg.norm(step) > 0:
                out[contacts.index.get_loc(index)] = step / np.linalg.norm(step)
    return out


def realise(data, spread, rng):
    """(this realisation's :class:`~geodb_implicit.inputs.Inputs`, sampled
    displacements for ``build(sampled=)``, draws). The logged data are never
    changed: the copy is."""
    tables = dict(data.tables)
    rows = dict(data.rows)
    sampled, draws = {}, []
    for fault in spread.faults:
        if fault.displacement:
            low, high = fault.displacement
            value = float(rng.uniform(low, high))
            sampled[fault.name] = {"value": value, "low": low, "high": high, "from": fault.displacement_from}
            draws.append({"what": f"{fault.name} displacement", "value": value, "source": fault.displacement_from})
        if fault.dip:
            target = float(rng.uniform(*fault.dip))
            normals, pts = fault_normals(data, fault.name)
            turn = dip_turn(normals, target)
            loc = tables.get("fault_locations", pd.DataFrame())
            centre_parts = [pts]
            if len(loc):
                centre_parts.append(loc[loc["fault_name"] == fault.name][["X", "Y", "Z"]].dropna()
                                    .to_numpy(dtype=float))
            centre = np.vstack(centre_parts).mean(axis=0)
            for name, has_normal in (("fault_orientations", True), ("fault_locations", False)):
                table = tables.get(name)
                if table is None or not len(table):
                    continue
                table = table.copy()
                mine = table["fault_name"] == fault.name
                xyz = table.loc[mine, ["X", "Y", "Z"]].to_numpy(dtype=float)
                table.loc[mine, ["X", "Y", "Z"]] = (xyz - centre) @ turn.T + centre
                if has_normal:
                    g = table.loc[mine, ["gx", "gy", "gz"]].to_numpy(dtype=float)
                    table.loc[mine, ["gx", "gy", "gz"]] = g @ turn.T
                    if "dip" in table:
                        table.loc[mine, "dip"] = np.degrees(np.arccos(np.clip(
                            np.abs((g @ turn.T)[:, 2]) / np.linalg.norm(g, axis=1), 0, 1)))
                tables[name] = table
            draws.append({"what": f"{fault.name} dip", "value": target, "source": fault.dip_from})
    if spread.contact_tolerance:
        contacts = tables.get("contacts")
        if contacts is not None and len(contacts):
            contacts = contacts.copy()
            keys = contacts[["hole", "depth"]].drop_duplicates()
            shift = rng.uniform(-spread.contact_tolerance, spread.contact_tolerance, size=len(keys))
            lookup = {(h, d): s for (h, d), s in zip(keys.itertuples(index=False, name=None), shift, strict=True)}
            moved = np.array([lookup[(h, d)] for h, d in zip(contacts["hole"], contacts["depth"], strict=True)])
            direction = _hole_directions(contacts)
            contacts[["X", "Y", "Z"]] = contacts[["X", "Y", "Z"]].to_numpy(dtype=float) + moved[:, None] * direction
            contacts["depth"] = contacts["depth"].astype(float) + moved
            tables["contacts"] = contacts
            draws.append({"what": "contact shift (root mean square)", "value": float(np.sqrt(np.mean(shift ** 2))),
                          "source": f"the user's tolerance {spread.contact_tolerance:g}"})
    return replace(data, tables=tables, rows=rows), sampled, draws


# --------------------------------------------------------------------------- #
# The run                                                                        #
# --------------------------------------------------------------------------- #
def realisation_checks(model, grid, data):
    """The checks each realisation reports, against the LOGGED data."""
    from . import checks
    fit, fit_table = checks.fault_trace_misfit(model, data)
    fit["fit_table"] = fit_table           # for fit_summary (the draws file keeps name / pass / detail)
    found = [checks.contacts_right_side(model, data)[0], fit,
             checks.displacement_used_vs_stated(model)[0], checks.volume_partition(grid)[0]]
    return found


def fit_summary(result):
    """``(check, table)``: the fault-trace misfit over EVERY built realisation
    (0.2.1). The table holds, per fault, its worst realisation's entry (by the
    worst point), so :func:`checks.fault_fit_gate` gates the filing on it."""
    from .checks import DETAIL_LIMIT, joined
    worst, failing = {}, []
    for r in result.built:
        for c in r.checks:
            if c.get("name") != "fault_trace_misfit":
                continue
            if not c.get("pass"):
                failing.append(r.index)
            for t in c.get("fit_table") or []:
                if t.get("max") is None:
                    continue
                have = worst.get(t["fault"])
                if have is None or t["max"] > have["max"]:
                    worst[t["fault"]] = dict(t, realisation=r.index)
    table = [worst[k] for k in sorted(worst)]
    over = [t["fault"] for t in table if t.get("over")]
    parts = [f"{t['fault']} worst in realisation #{t['realisation']}: median {t['median']} / 90th pct {t['p90']} / "
             f"max {t['max']}" + (" OVER (" + ", ".join(t["over"]) + ")" if t.get("over") else "") for t in table]
    check = {"name": "fault_trace_misfit_every_realisation", "pass": not failing and bool(table),
             "detail": joined(parts, DETAIL_LIMIT - 200,
                              lead=(f"{len(failing)} of {len(result.built)} realisations fail the fault fit; "
                                    if failing else f"all {len(result.built)} realisations fit their faults; "),
                              tail=(f"; over tolerance: {', '.join(over)}" if over else ""))}
    return check, table


def contacts_share(check):
    """The share of logged contacts on the right side, from the check's detail."""
    try:
        good, rest = check["detail"].split(" of ", 1)
        return int(good) / int(rest.split()[0])
    except (ValueError, ZeroDivisionError, KeyError):
        return None


def run(data, order, spread, *, n=20, seed=None, nelements=None, cell=None, build_options=None, builder=None,
        labeller=None, checker=None, progress=None):
    """Build ``n`` realisations on ONE box and ONE grid and count, per cell,
    how many put each unit there. ``build_options``: the single model's
    settings (thicknesses, displacements, bedding_types, value_sources,
    padding). ``builder`` / ``labeller`` / ``checker`` default to the
    package's (tests stand them in). A realisation that fails to build is
    kept with its error and left out of the counts. Returns :class:`Ensemble`."""
    from . import build as build_module
    from . import partition
    builder = builder or build_module.build
    labeller = labeller or partition.label_grid
    checker = checker or realisation_checks
    n = int(n)
    if not MIN_REALISATIONS <= n <= MAX_REALISATIONS:
        raise ModelInputError(f"An ensemble takes {MIN_REALISATIONS} to {MAX_REALISATIONS} realisations; {n} asked.")
    options = dict(build_options or {})
    padding = options.pop("padding", None)
    seed = int(seed if seed is not None else np.random.SeedSequence().entropy % (2 ** 32))
    children = np.random.SeedSequence(seed).spawn(n)
    # One box for every realisation: the logged data's, padded as the single model pads it.
    span = build_module.model_box(data, 0.0)
    if padding is None:
        padding = float(0.05 * np.max(span[1] - span[0]))
    box = build_module.model_box(data, padding)
    if nelements is None:
        from .engines import pick
        nelements = pick(data, box=box)["nelements"]
    if cell is None:
        from .engines import grid_cell
        cell = grid_cell(box)
    grid0, labels, realisations, first = None, [], [], None
    for index, child in enumerate(children):
        child_seed = int(child.generate_state(1)[0])
        rng = np.random.default_rng(child_seed)
        started = time.perf_counter()
        draws, model = [], None
        try:
            copy, sampled, draws = realise(data, spread, rng)
            model = builder(copy, order, box=box, padding=padding, nelements=nelements, sampled=sampled, **options)
            grid = labeller(model, cell)
            found = checker(model, grid, data)
            error = None
        except ModelInputError:
            raise                                      # the data cannot make this model at all: say so once
        except Exception as exc:  # noqa: BLE001 - a realisation that fails is reported, never dropped unsaid
            grid, found, error = None, [], f"{type(exc).__name__}: {str(exc)[:300]}"
        # The build's own traced peak (build() traces itself; labelling adds the grid's arrays).
        peak = float(getattr(model, "peak_memory_mb", 0.0) or 0.0)
        seconds = time.perf_counter() - started
        realisations.append(Realisation(index=index, seed=child_seed, draws=draws, checks=found, seconds=seconds,
                                        peak_memory_mb=peak, error=error))
        if error is None:
            if grid0 is None:
                grid0, first = grid, model
            elif grid.shape != grid0.shape:
                raise RuntimeError("A realisation's grid differs from the first one's: the box must be fixed.")
            labels.append(grid.labels.astype(np.int8).ravel())
        if progress:
            progress(realisations[-1])
    if not labels:
        raise ModelInputError("No realisation could be built: " + "; ".join(r.error for r in realisations[:3]))
    result = Ensemble(order=list(order), spread=spread, seed=seed, grid=grid0, labels=np.vstack(labels),
                      realisations=realisations, first_model=first)
    aggregate(result)
    return result


def aggregate(result):
    """Per cell: the probability of each unit, the normalised entropy (0 =
    every realisation agrees, 1 = they agree least) and the most likely unit."""
    labels = result.labels
    shape = result.grid.shape
    below = labels[0] != ABOVE_GROUND
    units = len(result.order)
    counts = np.zeros((units, labels.shape[1]), dtype=np.float32)
    for i in range(units):
        counts[i] = (labels == i).sum(axis=0)
    total = len(labels)
    probability = counts / total
    with np.errstate(divide="ignore", invalid="ignore"):
        terms = np.where(probability > 0, probability * np.log(probability), 0.0)
    entropy = (-terms.sum(axis=0) / math.log(units)) if units > 1 else np.zeros(labels.shape[1])
    entropy = (np.clip(entropy, 0.0, 1.0) + 0.0).astype(np.float32)   # + 0.0: never a -0.0
    likely = probability.argmax(axis=0).astype(np.int16)
    probability[:, ~below] = np.nan
    entropy[~below] = np.nan
    likely[~below] = -1
    result.probability = {u: probability[i].reshape(shape) for i, u in enumerate(result.order)}
    result.entropy = entropy.reshape(shape)
    result.most_likely = likely.reshape(shape)
    return result


# --------------------------------------------------------------------------- #
# What is filed                                                                 #
# --------------------------------------------------------------------------- #
def shells(result, levels=LEVELS, smallest=50):
    """``{unit: {"members": {name: solid}, "notes": [str]}}``: each unit's
    P90 / P50 / P10 solids (:func:`geodb_implicit.partition.mask_solid`). A
    level no cell reaches has no member, and a note says so."""
    from .partition import mask_solid
    out = {}
    for unit in result.order:
        p = np.nan_to_num(result.probability[unit], nan=0.0)
        members, notes = {}, []
        for name, level in levels:
            solid = mask_solid(result.grid, p >= level - 1e-6, smallest)
            if solid is None:
                notes.append(f"{name}: none (nowhere is {unit} in {level:.0%} of the realisations)")
            else:
                members[name] = solid
        if members:
            out[unit] = {"members": members, "notes": notes}
    return out


def _base_frame(frame):
    """(origin, rotation degrees, base EPSG) or None when the frame cannot be turned back."""
    origin = frame.get("origin")
    epsg = frame.get("base_epsg") or frame.get("epsg")
    if not origin or len(origin) < 2 or epsg is None:
        return None
    return (float(origin[0]), float(origin[1])), float(frame.get("rotation_degrees") or 0.0), int(epsg)


def block_table(result, frame, column_names=None):
    """(DataFrame, read options) of the cells below the ground: centroids and
    size in the project's base coordinate system (a block model is read in
    it), ``prob_<unit>`` per unit, ``entropy`` and ``most_likely``. The read
    options carry ``crs_epsg`` and, for a turned grid, ``rotation``. None
    when the frame cannot be turned back to the base coordinate system."""
    base = _base_frame(frame)
    if base is None:
        return None, None
    (ox, oy), degrees, epsg = base
    grid = result.grid
    centres = grid.centres()
    below = np.isfinite(result.entropy.ravel())
    x, y, z = centres[below, 0], centres[below, 1], centres[below, 2]
    r = math.radians(degrees)
    east = ox + x * math.cos(r) - y * math.sin(r)
    north = oy + x * math.sin(r) + y * math.cos(r)
    columns = {"xc": east, "yc": north, "zc": z, "dx": np.full(len(x), grid.cell), "dy": np.full(len(x), grid.cell),
               "dz": np.full(len(x), grid.cell)}
    names = column_names or probability_columns(result.order)
    for unit in result.order:
        columns[names[unit]] = np.round(result.probability[unit].ravel()[below], 4)
    columns["entropy"] = np.round(result.entropy.ravel()[below], 4)
    columns["most_likely"] = np.array(result.order, dtype=object)[result.most_likely.ravel()[below]]
    options = {"crs_epsg": epsg}
    if abs(degrees) > 1e-9:
        # The bearing of the grid's Y axis, clockwise from the base system's north.
        options["rotation"] = {"azimuth": round(math.degrees(math.atan2(-math.sin(r), math.cos(r))), 6)}
    return pd.DataFrame(columns), options


def probability_columns(order):
    """``{unit: "prob_<unit>"}``, each name distinct (the viewer's probability rule)."""
    from .filing import slug
    out, used = {}, set()
    for i, unit in enumerate(order):
        name = f"prob_{slug(unit)}"
        if name in used:
            name = f"{name}_{i + 1}"
        used.add(name)
        out[unit] = name
    return out


def parquet_bytes(frame, metadata=None):
    import io
    import json

    import pyarrow as pa
    import pyarrow.parquet as pq
    table = pa.Table.from_pandas(frame, preserve_index=False)
    if metadata:
        table = table.replace_schema_metadata({**(table.schema.metadata or {}),
                                               b"geodb_implicit": json.dumps(metadata, default=str).encode()})
    buffer = io.BytesIO()
    pq.write_table(table, buffer, compression="zstd")
    return buffer.getvalue()


def realisations_frame(result):
    """One row per cell below the ground: its index in the grid (C order) and
    the unit index each realisation gives it (``r000``, ``r001``, ...)."""
    below = np.flatnonzero(result.labels[0] != ABOVE_GROUND)
    columns = {"cell": below.astype(np.int32)}
    for i, row in enumerate(result.labels):
        columns[f"r{result.built[i].index:03d}"] = row[below].astype(np.int8)
    return pd.DataFrame(columns)


def samples_frame(result):
    """One row per draw and per check of each realisation (its seed, what was
    drawn, the share of logged contacts on the right side). Deterministic for a seed."""
    rows = []
    for r in result.realisations:
        # Time and memory differ run to run: they go to the run log, never into this
        # file, so a confirmed re-run files the very bytes the user was shown.
        base = {"realisation": r.index, "seed": r.seed, "error": r.error}
        for draw in r.draws:
            rows.append({**base, "what": draw["what"], "value": float(draw["value"]), "source": draw["source"],
                         "passed": None})
        for check in r.checks:
            share = contacts_share(check) if check["name"] == "contacts_right_side" else None
            rows.append({**base, "what": f"check {check['name']}", "value": share, "source": check["detail"][:500],
                         "passed": bool(check["pass"])})
        if not r.draws and not r.checks:
            rows.append({**base, "what": "not built", "value": None, "source": r.error, "passed": False})
    return pd.DataFrame(rows)


def run_files(result):
    """``{file name: bytes}``: the realisations and the draws, as Parquet."""
    grid = result.grid
    meta = {"order": result.order, "seed": result.seed, "origin": [float(v) for v in grid.origin],
            "cell": grid.cell, "shape": list(grid.shape), "above_ground": ABOVE_GROUND,
            "frame": "project local grid, Z up; cell = index in C order of shape"}
    return {"realisations.parquet": parquet_bytes(realisations_frame(result), meta),
            "realisation_draws.parquet": parquet_bytes(samples_frame(result), {"seed": result.seed})}


def summary_checks(result, shell_outputs=None):
    """The ensemble's own checks (beside each realisation's, in the draws file)."""
    from .checks import DETAIL_LIMIT, joined
    built, failed = result.built, result.failed
    out = [{"name": "realisations_built", "pass": not failed,
            "detail": (f"{len(built)} of {len(result.realisations)} realisations built (seed {result.seed})"
                       + (": " + joined([f"#{r.index} {r.error}" for r in failed], 1500, lead="failed: ")
                          if failed else "; each one's seed is in the draws file, so any can be built again"))}]
    shares = [contacts_share(c) for r in built for c in r.checks if c["name"] == "contacts_right_side"]
    shares = [s for s in shares if s is not None]
    if shares:
        out.append({"name": "contacts_right_side_per_realisation", "pass": bool(min(shares) >= 0.85),
                    "detail": (f"logged contacts on the right side, per realisation: lowest {min(shares):.1%}, "
                               f"median {float(np.median(shares)):.1%}, highest {max(shares):.1%} (against the "
                               "logged contacts, not their jittered copies)")})
    if any(c.get("name") == "fault_trace_misfit" for r in built for c in r.checks):
        out.append(fit_summary(result)[0])
    partition_ok = [c["pass"] for r in built for c in r.checks if c["name"] == "volume_partition"]
    if partition_ok:
        out.append({"name": "volume_partition_every_realisation", "pass": all(partition_ok),
                    "detail": f"{sum(partition_ok)} of {len(partition_ok)} realisations partition the volume"})
    within, outside = 0, []
    ranges = {f"{f.name} displacement": f.displacement for f in result.spread.faults if f.displacement}
    ranges.update({f"{f.name} dip": f.dip for f in result.spread.faults if f.dip})
    for r in built:
        for draw in r.draws:
            span = ranges.get(draw["what"])
            if span is None:
                continue
            if span[0] - 1e-9 <= draw["value"] <= span[1] + 1e-9:
                within += 1
            else:
                outside.append(f"#{r.index} {draw['what']} {draw['value']:g}")
    fixed = result.spread.fixed()
    out.append({"name": "sampled_within_stated_ranges", "pass": not outside,
                "detail": joined([f"{f.name}: displacement {f.displacement_from}; dip {f.dip_from}"
                                  for f in result.spread.faults], DETAIL_LIMIT - 300,
                                 lead=f"{within} draws, all inside their ranges. Per fault: " if not outside else
                                 "outside their range: " + ", ".join(outside[:10]) + ". Per fault: ",
                                 tail=(f". Held fixed in every realisation (nothing about them sampled): "
                                       f"{joined(fixed, 250, more='in the decisions')}" if fixed else ""))})
    stack = np.stack([np.nan_to_num(p, nan=0.0) for p in result.probability.values()])
    below = np.isfinite(result.entropy)
    sums = stack.sum(axis=0)[below]
    out.append({"name": "probabilities_sum_to_one", "pass": bool(np.allclose(sums, 1.0, atol=1e-4)),
                "detail": (f"in each of {int(below.sum()):,} cells below the ground the units' probabilities sum to 1 "
                           f"(worst {float(np.max(np.abs(sums - 1))) if len(sums) else 0:.1e} off)")})
    if shell_outputs:
        caps = all(m["under_caps"] for o in shell_outputs.values() for m in o["members"])
        closed = [f"{u} {m['name']}" for u, o in shell_outputs.items() for m in o["members"] if not m["closed"]]
        out.append({"name": "size_under_the_caps", "pass": caps,
                    "detail": "every member mesh is under the mesh layer's size and triangle caps" if caps else
                    "a member mesh is over the caps"})
        out.append({"name": "closed_solids", "pass": not closed,
                    "detail": "every member's solid is closed" if not closed else "not closed: " + ", ".join(closed)})
    return out
