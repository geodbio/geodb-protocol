"""Build a faulted, multi-unit implicit model on LoopStructural.

    model = build(data, order=["youngest", ..., "oldest (basement)"])

* **The stratigraphic order is the geologist's.** geoDB stores none: ask the
  user, youngest first, the last unit being the basement (its base is never
  seen). Nothing is guessed.
* **Contacts:** each logged base of a unit where the unit below is the NEXT
  one in the order (a conformable contact). A contact across which a unit is
  missing (a fault, an unconformity, a mis-logged interval) is left out of
  the interpolation and listed (``model.skipped_contacts``); it is still
  scored by the checks.
* **Orientations:** the bedding planes (feature types ``bedding_types``,
  default ``BD``), as logged and derived from core angles, as normals.
* **Thicknesses:** each unit's true thickness from the holes that cross it
  whole (along-hole length times the cosine to the nearest bedding normal),
  the median per unit, unless the user states them (``thicknesses=``).
* **Faults:** every fault with locations or orientations. Displacement ONLY
  as the project states it (``fault_properties.displacement``), or as the
  user gives it (``displacements=``, logged as their decision). A fault with
  neither is built as a surface with NO offset and reported so: never a
  displacement made up. A reverse fault takes the hanging wall up (negative
  displacement with LoopStructural's default downward slip); a fault whose
  movement sense is not stated is modelled hanging wall down, and said.
  Abutting relations (``fault_edges``, kind ``abuts``) are applied.
* **Folds:** carried by the bedding orientations. A fold frame from the fold-
  axis data checks the result (:mod:`geodb_implicit.checks`); LoopStructural
  1.12's folded-foliation interpolator did not reproduce the synthetic fold
  (ENGINES.md, "Faulted models"), so it is not used to build.

Every choice lands in ``model.decisions`` in the model-run ``decisions`` shape
(``choice``, ``alternatives``, ``reason``, ``effect``).
"""

import contextlib
import logging
import sys
import time
import tracemalloc
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

GROUP = "supergroup_0"
FEATURE = GROUP


class ModelInputError(ValueError):
    """The data cannot make this model; the message says what is missing."""


@dataclass
class Fault:
    name: str
    stated: float | None             # the project's stated displacement (None = not stated)
    used: float                      # the displacement passed to the engine (signed)
    source: str                      # "stated" | "given by the user" | "not stated: surface only"
    sense: str | None                # normal / reverse / ... as stated, else None
    sense_source: str                # "stated" | "not stated: hanging wall down assumed"
    locations: int = 0
    orientations: int = 0


@dataclass
class Model:
    engine: object                   # the LoopStructural GeologicalModel
    order: list
    column: dict                     # unit -> (min, max) of the stratigraphic field
    faults: list
    box: tuple                       # (lo, hi) arrays, local grid
    thicknesses: dict
    thickness_evidence: dict
    decisions: list
    contacts_used: pd.DataFrame
    skipped_contacts: list
    orientations_used: int
    surface: object                  # callable (x, y) -> z of the ground (from the collars)
    nelements: int
    seconds: float = 0.0
    peak_memory_mb: float = 0.0
    settings: dict = field(default_factory=dict)
    surfaces: dict = field(default_factory=dict)   # surface-only faults: name -> their own small model
    sides: dict = field(default_factory=dict)      # (older, younger) -> the younger lies on older's + side

    @property
    def basement(self):
        return self.order[-1]

    def scalar(self, points):
        return self.engine.evaluate_feature_value(FEATURE, np.asarray(points, dtype=float))

    def unit_index(self, points):
        """Index into ``order`` of the unit at each point (-1 outside the box)."""
        return self.unit_index_and_no_value(points)[0]

    def unit_index_and_no_value(self, points):
        """(unit index, no-value mask): the engine gives NO value (NaN) below the
        lowest base, so a point without one is taken as the basement; the mask
        says which, so a check can tell a basement from a hole in the field."""
        pts = np.asarray(points, dtype=float)
        value = np.asarray(self.scalar(pts), dtype=float)
        lo, hi = self.box
        inside = np.all((pts >= lo) & (pts <= hi), axis=1)
        out = np.full(len(pts), len(self.order) - 1, dtype=int)   # below every base = the basement
        for i, unit in enumerate(self.order[:-1]):
            low, high = self.column[unit]
            out[(value >= low) & (value < high)] = i
        out[~inside] = -1
        return out, ~np.isfinite(value) & inside

    def unit_at(self, points):
        idx = self.unit_index(points)
        names = np.array(self.order + ["outside"], dtype=object)
        return names[idx]

    def fault_frame(self, name):
        """The field whose zero is the fault surface (the fault frame's first
        coordinate), from the model or, for a surface-only fault, its own."""
        return self.surfaces.get(name, self.engine)[name][0]

    def fault_value(self, name, points):
        """The fault's field at the points; NaN where the fault does not reach
        (beyond the older fault it abuts)."""
        pts = np.asarray(points, dtype=float)
        value = np.array(self.fault_frame(name).evaluate_value(pts), dtype=float)
        if name in self.surfaces:
            for (older, younger), positive in self.sides.items():
                if younger == name:
                    side = self.fault_value(older, pts)
                    value[(side >= 0) != positive] = np.nan
        return value

    def fault_gradient(self, name, points):
        return self.fault_frame(name).evaluate_gradient(np.asarray(points, dtype=float))

    def block_at(self, points):
        """The fault block of each point: each fault's side ("+" / "-"), or
        "." where the fault does not reach (an abutting fault's far side)."""
        pts = np.asarray(points, dtype=float)
        parts = []
        for fault in self.faults:
            v = self.fault_value(fault.name, pts)
            parts.append(np.where(np.isnan(v), ".", np.where(v >= 0, "+", "-")))
        if not parts:
            return np.full(len(pts), "all", dtype=object)
        labels = []
        for row in zip(*parts, strict=True):
            labels.append(" ".join(f"{f.name}{s}" for f, s in zip(self.faults, row, strict=True) if s != "."))
        return np.array(labels, dtype=object)


# --------------------------------------------------------------------------- #
# Tables                                                                        #
# --------------------------------------------------------------------------- #
def conformable_contacts(data, order):
    """(used, skipped): the logged bases of each unit whose unit below is the
    next in ``order``; every other contact, with why."""
    contacts = data.table("contacts")
    if not len(contacts):
        raise ModelInputError("No logged contacts: the read gave none for this logging set and these units.")
    unknown = sorted(set(contacts["name"]) - set(order))
    if unknown:
        raise ModelInputError(f"Units logged but not in the stratigraphic order: {', '.join(unknown)}. "
                              "Ask the user where they sit (or leave them out with the read's units filter).")
    ok = contacts[contacts.get("xyz_status", "ok") == "ok"] if "xyz_status" in contacts else contacts
    key = ["hole", "depth"]
    above = ok[ok["side"] == "footwall"].set_index(key)["name"]
    below = ok[ok["side"] == "hanging_wall"].set_index(key)["name"]
    rank = {u: i for i, u in enumerate(order)}
    used, skipped = [], []
    for (hole, depth), unit_above in above.items():
        rows = ok[(ok["hole"] == hole) & (ok["depth"] == depth) & (ok["side"] == "footwall")]
        xyz = rows.iloc[0][["X", "Y", "Z"]].to_numpy(dtype=float)
        unit_below = below.get((hole, depth))
        if isinstance(unit_below, pd.Series):
            unit_below = unit_below.iloc[0]
        record = {"hole": hole, "depth": float(depth), "X": xyz[0], "Y": xyz[1], "Z": xyz[2],
                  "above": unit_above, "below": unit_below}
        if unit_below is not None and rank.get(unit_below) == rank[unit_above] + 1:
            used.append({**record, "name": unit_above})
        else:
            why = ("no unit logged below it" if unit_below is None else
                   "the same unit above and below it (a logging break, not a contact)"
                   if unit_below == unit_above else
                   "the units across it are not next to each other in the order (a fault, an unconformity "
                   "or a logging question)" if rank.get(unit_below, -1) > rank[unit_above] else
                   "an older unit above a younger one (overturned, faulted or mis-logged)")
            skipped.append({**record, "why": why})
    if "xyz_status" in contacts:
        for _, row in contacts[(contacts["xyz_status"] != "ok") & (contacts["side"] == "footwall")].iterrows():
            skipped.append({"hole": row["hole"], "depth": float(row["depth"]), "X": None, "Y": None, "Z": None,
                            "above": row["name"], "below": None,
                            "why": f"not placed in 3D ({row['xyz_status']}): left out of the interpolation"})
    return pd.DataFrame(used), skipped


def bedding(data, bedding_types=("BD",), value_sources=None):
    table = data.table("contact_orientations")
    if not len(table):
        return pd.DataFrame(columns=["X", "Y", "Z", "nx", "ny", "nz"])
    keep = table["type_code"].isin(bedding_types) if "type_code" in table else np.ones(len(table), bool)
    if value_sources is not None and "value_source" in table:
        keep &= table["value_source"].isin(value_sources)
    if "xyz_status" in table:
        keep &= table["xyz_status"] == "ok"
    out = table[keep][["X", "Y", "Z", "nx", "ny", "nz"]].dropna().copy()
    flip = out["nz"] < 0                       # normals point up (younger upward)
    out.loc[flip, ["nx", "ny", "nz"]] *= -1
    return out


def estimate_thicknesses(data, order, orientations):
    """Median true thickness per unit from whole intercepts (top and base in
    one hole, with no gap), and the evidence (count, spread)."""
    contacts = data.table("contacts")
    normals = orientations[["nx", "ny", "nz"]].to_numpy(dtype=float)
    where = orientations[["X", "Y", "Z"]].to_numpy(dtype=float)
    mean = normals.mean(axis=0) if len(normals) else np.array([0.0, 0.0, 1.0])
    mean /= np.linalg.norm(mean)
    if len(where):
        from scipy.spatial import cKDTree
        tree = cKDTree(where)
    out, evidence = {}, {}
    for unit in order[:-1]:
        tops = contacts[(contacts["name"] == unit) & (contacts["side"] == "hanging_wall")]
        bases = contacts[(contacts["name"] == unit) & (contacts["side"] == "footwall")]
        values = []
        for _, top in tops.iterrows():
            later = bases[(bases["hole"] == top["hole"]) & (bases["depth"] > top["depth"])]
            if not len(later):
                continue
            base = later.sort_values("depth").iloc[0]
            a = np.array([top["X"], top["Y"], top["Z"]], dtype=float)
            b = np.array([base["X"], base["Y"], base["Z"]], dtype=float)
            if not (np.all(np.isfinite(a)) and np.all(np.isfinite(b))):
                continue                      # a contact not placed in 3D (no trace, no elevation)
            if len(where):
                _, near = tree.query((a + b) / 2, k=min(5, len(where)))
                n = normals[np.atleast_1d(near)].mean(axis=0)
                n /= np.linalg.norm(n)
            else:
                n = mean
            values.append(abs(float(np.dot(b - a, n))))
        if values:
            out[unit] = float(np.median(values))
            evidence[unit] = {"intercepts": len(values), "p10": float(np.percentile(values, 10)),
                              "p90": float(np.percentile(values, 90))}
        else:
            evidence[unit] = {"intercepts": 0}
    return out, evidence


def ground_surface(data):
    """z of the ground at (x, y), from the collars (the top-of-hole ends):
    linear between collars, the nearest collar outside them."""
    ends = data.table("open_ends")
    tops = ends[ends["end"] == "top_of_hole"] if len(ends) and "end" in ends else ends
    if not len(tops):
        return None
    xyz = np.array([e for e in tops["xyz"] if e is not None], dtype=float)
    from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator
    near = NearestNDInterpolator(xyz[:, :2], xyz[:, 2])
    if len(xyz) < 4:
        return lambda x, y: near(np.column_stack([x, y]))
    linear = LinearNDInterpolator(xyz[:, :2], xyz[:, 2])

    def z(x, y):
        pts = np.column_stack([np.ravel(x), np.ravel(y)])
        out = linear(pts)
        bad = np.isnan(out)
        out[bad] = near(pts[bad])
        return out
    return z


def fault_tables(data, displacements=None, sampled=None):
    """(locations, orientations, properties DataFrame, [Fault]) for the engine.
    ``sampled``: ``{fault: {"value", "low", "high", "from"}}``, a displacement
    an ensemble drew from a range (``from`` says whose range: "the project's
    stated range" or "the user's range")."""
    displacements = dict(displacements or {})
    sampled = dict(sampled or {})
    locations = data.table("fault_locations")
    orientations = data.table("fault_orientations")
    stated = {}
    for row in data.rows.get("fault_properties") or []:
        stated[row.get("fault_name")] = row
    names = data.faults()
    unknown = sorted((set(displacements) | set(sampled)) - set(names))
    if unknown:
        raise ModelInputError(f"Displacement given for {', '.join(unknown)}, which has no location or orientation "
                              "on the project.")
    faults = []
    for name in names:
        props = stated.get(name) or {}
        value = props.get("displacement")
        sense = props.get("movement_sense")
        if name in sampled:
            draw = sampled[name]
            magnitude = abs(float(draw["value"]))
            source = f"sampled from {draw.get('from') or 'a range'} {float(draw['low']):g} to {float(draw['high']):g}"
        elif name in displacements:
            magnitude, source = abs(float(displacements[name])), "given by the user"
        elif value is not None:
            magnitude, source = abs(float(value)), "stated"
        else:
            magnitude, source = 0.0, "not stated: surface only"
        reverse = str(sense or "").lower() in ("reverse", "thrust")
        sense_source = "stated" if sense else "not stated: hanging wall down assumed"
        faults.append(Fault(name=name, stated=None if value is None else float(value),
                            used=-magnitude if reverse else magnitude, source=source, sense=sense,
                            sense_source=sense_source,
                            locations=int((locations["fault_name"] == name).sum()) if len(locations) else 0,
                            orientations=int((orientations["fault_name"] == name).sum()) if len(orientations) else 0))
    loc = (locations[locations.get("xyz_status", "ok") == "ok"] if len(locations) and "xyz_status" in locations
           else locations)
    ori = (orientations[orientations.get("xyz_status", "ok") == "ok"]
           if len(orientations) and "xyz_status" in orientations else orientations)
    loc = loc[["X", "Y", "Z", "fault_name"]].copy() if len(loc) else None
    if len(ori):
        ori = ori[["X", "Y", "Z", "gx", "gy", "gz", "fault_name"]].dropna().copy()
    else:
        ori = pd.DataFrame(columns=["X", "Y", "Z", "gx", "gy", "gz", "fault_name"])
    offsetting = [f for f in faults if f.used != 0]
    properties = pd.DataFrame({"displacement": [f.used for f in offsetting]}, index=[f.name for f in offsetting])
    return loc, ori, properties, faults


def fault_edges(data, names):
    """(older, younger) pairs from the ``abuts`` relations (A abuts B: B is older)."""
    edges = []
    for row in data.rows.get("fault_edges") or []:
        if str(row.get("kind") or row.get("type") or "").startswith("abut") and row.get("from") in names \
                and row.get("to") in names:
            edges.append((row["to"], row["from"]))
    return edges


def _quiet():
    """The engine's loggers (each module sets its own level and stdout handler) to errors only."""
    for name in list(logging.root.manager.loggerDict):
        if name.split(".")[0] in ("LoopStructural", "loop_interpolation", "loop_common"):
            logging.getLogger(name).setLevel(logging.ERROR)


def _points_of(name, locations, orientations):
    parts = []
    for table in (locations, orientations):
        if table is not None and len(table):
            parts.append(table[table["fault_name"] == name][["X", "Y", "Z"]].to_numpy(dtype=float))
    return np.vstack(parts) if parts else np.zeros((0, 3))


def _side(engine, older, pts):
    feature = engine[older]
    if getattr(feature, "builder", None) is not None:
        feature.builder.up_to_date()
    value = feature[0].evaluate_value(pts) if len(pts) else np.zeros(0)
    value = np.asarray(value, dtype=float)
    value = value[np.isfinite(value)]
    return bool(np.mean(value >= 0) >= 0.5) if len(value) else True


def surface_only(name, locations, orientations, lo, hi):
    """A fault with no displacement, as a SURFACE: built alone in its own
    small model (LoopStructural marks a zero-displacement fault inactive and
    never builds it). The nominal displacement it is built with offsets
    nothing: its model holds no other feature."""
    from LoopStructural import GeologicalModel
    rows = []
    if locations is not None and len(locations):
        part = locations[locations["fault_name"] == name]
        rows.append(pd.DataFrame({"X": part["X"], "Y": part["Y"], "Z": part["Z"], "val": 0.0, "coord": 0,
                                  "feature_name": name}))
    if orientations is not None and len(orientations):
        part = orientations[orientations["fault_name"] == name]
        rows.append(pd.DataFrame({"X": part["X"], "Y": part["Y"], "Z": part["Z"], "gx": part["gx"],
                                  "gy": part["gy"], "gz": part["gz"], "coord": 0, "feature_name": name}))
    aux = GeologicalModel(lo, hi)
    aux.data = pd.concat(rows, ignore_index=True)
    aux.create_and_add_fault(name, 1.0)
    aux.update()
    return aux


def abut(engine, edges, locations, orientations):
    """Make each younger fault stop at the older one it abuts, on the side its
    own data lie (LoopStructural's own guess can pick the other side, which
    removes the younger fault where it was mapped). ``{(older, younger): positive}``."""
    sides = {}
    for older, younger in edges:
        positive = _side(engine, older, _points_of(younger, locations, orientations))
        engine[younger].add_abutting_fault(engine[older], positive=positive)
        sides[(older, younger)] = positive
    return sides


def model_box(data, padding):
    parts = []
    for name in ("contacts", "contact_orientations", "fault_locations"):
        table = data.table(name)
        if len(table):
            parts.append(table[["X", "Y", "Z"]].to_numpy(dtype=float))
    ends = data.table("open_ends")
    if len(ends):
        parts.append(np.array([e for e in ends["xyz"] if e is not None and None not in e], dtype=float)
                     .reshape(-1, 3))
    pts = np.vstack(parts)
    pts = pts[np.all(np.isfinite(pts), axis=1)]       # rows not placed in 3D (no trace, no elevation) are left out
    if not len(pts):
        raise ModelInputError("No contact, orientation or fault point is placed in 3D (every row lacks a trace "
                              "or an elevation): desurvey the holes first.")
    lo, hi = pts.min(axis=0) - padding, pts.max(axis=0) + padding
    return lo, hi


# --------------------------------------------------------------------------- #
# The build                                                                     #
# --------------------------------------------------------------------------- #
def build(data, order, *, thicknesses=None, displacements=None, bedding_types=("BD",), value_sources=None,
          padding=None, nelements=None, quiet=True, box=None, sampled=None):
    """Build the model. ``order``: units youngest first, the basement last
    (the user's). ``thicknesses`` / ``displacements``: the user's, by name.
    ``box`` (lo, hi): a fixed model box (an ensemble keeps one box for every
    realisation); ``sampled``: displacements an ensemble drew from a range
    (:func:`fault_tables`). Returns :class:`Model`."""
    from LoopStructural import GeologicalModel
    from LoopStructural.modelling import ProcessInputData
    if quiet:
        _quiet()

    order = [str(u) for u in order]
    if len(order) < 2 or len(set(order)) != len(order):
        raise ModelInputError("The stratigraphic order needs at least two distinct units, youngest first, the "
                              "basement last. geoDB stores no order: ask the user.")
    decisions = []
    contacts, skipped = conformable_contacts(data, order)
    if not len(contacts):
        raise ModelInputError("No conformable contact (a unit's base with the next unit of the order below it): "
                              "check the order with the user.")
    orientations = bedding(data, bedding_types, value_sources)
    if not len(orientations):
        raise ModelInputError(f"No bedding orientation of type {', '.join(bedding_types)}: a structural model "
                              "needs measured planes. Ask the user which logged type is bedding.")
    estimated, evidence = estimate_thicknesses(data, order, orientations)
    given = {k: float(v) for k, v in (thicknesses or {}).items()}
    thick = {}
    for unit in order[:-1]:
        if unit in given:
            thick[unit] = given[unit]
        elif unit in estimated and estimated[unit] > 0:
            thick[unit] = estimated[unit]
        elif unit == order[0]:
            thick[unit] = 0.0               # the top unit is open upward
        else:
            raise ModelInputError(f"No whole intercept of {unit} to measure its thickness: ask the user for it "
                                  "(thicknesses=).")
    if order[0] not in given and order[0] not in estimated:
        thick[order[0]] = max(thick.values()) if thick else 1.0
    loc, ori, props, faults = fault_tables(data, displacements, sampled)
    edges = fault_edges(data, [f.name for f in faults])
    offset_names = set(props.index)
    surface_names = [f.name for f in faults if f.name not in offset_names]
    offset_edges = [e for e in edges if e[0] in offset_names and e[1] in offset_names]
    if box is not None:
        lo, hi = (np.asarray(v, dtype=float) for v in box)
        padding = float(padding or 0.0)
    else:
        span = model_box(data, 0.0)
        if padding is None:
            padding = float(0.05 * np.max(span[1] - span[0]))
        lo, hi = model_box(data, padding)
    if nelements is None:
        from .engines import pick
        nelements = pick(data, box=(lo, hi))["nelements"]

    co = orientations.copy()
    co["name"] = order[0]             # one conformable sequence: every bedding plane belongs to it
    processor = ProcessInputData(
        contacts=contacts[["X", "Y", "Z", "name"]].copy(), contact_orientations=co,
        stratigraphic_order=[(GROUP, order)], thicknesses={**thick},
        fault_orientations=ori[ori["fault_name"].isin(offset_names)] if offset_names else None,
        fault_locations=loc[loc["fault_name"].isin(offset_names)] if offset_names else None,
        fault_properties=props if offset_names else None, fault_edges=None, origin=lo, maximum=hi)
    tracemalloc.start()
    started = time.perf_counter()
    processor.foliation_properties = {GROUP: {"nelements": int(nelements)}}
    with contextlib.redirect_stdout(sys.stderr):      # the engine prints progress; keep stdout for the answer
        engine = GeologicalModel.from_processor(processor)
        sides = abut(engine, offset_edges, loc, ori)
        engine.update()
    surfaces = {}
    for name in surface_names:
        with contextlib.redirect_stdout(sys.stderr):
            surfaces[name] = surface_only(name, loc, ori, lo, hi)
    for older, younger in edges:
        if (older, younger) not in sides:
            sides[(older, younger)] = _side(engine if older in offset_names else surfaces[older], older,
                                            _points_of(younger, loc, ori))
    seconds = time.perf_counter() - started
    peak = tracemalloc.get_traced_memory()[1] / 1e6
    tracemalloc.stop()
    column = {u: (float(r["min"]), float(np.inf if u == order[0] else r["max"]))
              for u, r in processor.stratigraphic_column[GROUP].items() if u != order[-1]}

    # The decision log of this build.
    n_given = [u for u in order[:-1] if u in given]
    decisions.append({
        "choice": "stratigraphic order " + " > ".join(order) + " (youngest first, " + order[-1] + " the basement)",
        "alternatives": ["another order the user states"],
        "reason": "the order the user gave; geoDB stores no stratigraphic order",
        "effect": f"{len(contacts)} contacts where the next unit lies below were interpolated; "
                  f"{len(skipped)} across which a unit is missing were left out and are scored by the checks"})
    decisions.append({
        "choice": "unit thicknesses " + ", ".join(f"{u} {thick[u]:.1f}" for u in order[:-1]),
        "alternatives": ["thicknesses the user states"],
        "reason": ("stated by the user for " + ", ".join(n_given) + "; " if n_given else "")
                  + "the median true thickness of whole intercepts elsewhere (along-hole length times the cosine "
                    "to the nearest bedding normals): " + ", ".join(
                        f"{u} from {evidence.get(u, {}).get('intercepts', 0)} intercepts" for u in order[1:-1]
                        if u not in given)
                  + (f"; the top unit {order[0]} is open upward (its value only spaces the field)"
                     if order[0] not in given and not evidence.get(order[0], {}).get("intercepts") else ""),
        "effect": "they set the spacing of the contacts in the stratigraphic field; a unit with too few intercepts "
                  "is as thick as this guess"})
    decisions.append({
        "choice": f"{len(orientations)} bedding planes ({', '.join(bedding_types)}) as the field's normals"
                  + (f", value sources {', '.join(value_sources)}" if value_sources else
                     ", as logged and derived from core angles"),
        "alternatives": ["as-logged planes only", "a fold frame folded foliation (not used: see ENGINES.md)"],
        "reason": "one conformable sequence; the fold is carried by the measured bedding",
        "effect": "where bedding is sparse the field is smooth between measurements; the fold-axis check "
                  "measures how well the fold is followed"})
    for fault in faults:
        if fault.source == "stated":
            choice = f"fault {fault.name}: displacement {abs(fault.used):g} as the project states it"
            reason = "stated on the fault"
        elif fault.source.startswith("sampled"):
            choice = f"fault {fault.name}: displacement {abs(fault.used):g} {fault.source}"
            reason = "one realisation of an ensemble: drawn within the range, never outside it"
        elif fault.source == "given by the user":
            choice = f"fault {fault.name}: displacement {abs(fault.used):g} given by the user"
            reason = ("the project states none" if fault.stated is None else
                      f"the user's value instead of the stated {fault.stated:g}")
        else:
            choice = f"fault {fault.name}: modelled as a surface with NO offset (built alone, cutting nothing)"
            reason = "the project states no displacement for it and the user gave none; none is made up"
        decisions.append({
            "choice": choice + (f" ({fault.sense})" if fault.sense else
                                "; movement sense not stated, hanging wall down assumed"),
            "alternatives": ["a displacement the user states", "leave the fault out"],
            "reason": reason,
            "effect": "the units are offset across it by that amount" if fault.used else
                      "units are not offset across it; contacts across it are scored by the checks"})
    if edges:
        from .checks import joined
        applied = [(a, b) for a, b in edges if (a in offset_names) == (b in offset_names) or b not in offset_names]
        not_applied = [(a, b) for a, b in edges if (a, b) not in applied]
        side = {e: "positive" if sides[e] else "negative" for e in edges}
        if applied:
            decisions.append({
                "choice": joined([f"{b} abuts {a} on its {side[(a, b)]} side" for a, b in applied], 1000,
                                 lead="fault relations applied: ", more="in the run log"),
                "alternatives": ["faults that cross each other"],
                "reason": "the abutting relations recorded on the project's features; the side is the one the "
                          "younger fault's own locations and intercepts lie on",
                "effect": "the younger fault stops at the older one"})
        if not_applied:
            decisions.append({
                "choice": joined([f"{b} abuts {a} (recorded), NOT applied" for a, b in not_applied], 1000,
                                 lead="fault relations not applied: ", more="in the run log"),
                "alternatives": ["a displacement the user states for the older fault, which applies the relation"],
                "reason": "the older fault has no stated displacement, so it is a surface outside the engine and the "
                          "engine cannot stop the younger fault at it",
                "effect": "the younger fault offsets the units on both sides of the older one, across the whole "
                          "model; contacts there are scored by the checks"})

    decisions.append({
        "choice": f"LoopStructural FDI, support of {nelements:,} elements, model box padded {padding:.1f} "
                  "beyond the data",
        "alternatives": ["gstlearn potential-field kriging (one unit, no faults)", "a finer or coarser support"],
        "reason": "the engine picker (several units and faults; ENGINES.md)",
        "effect": f"built in {seconds:.1f} s"
                  + (" (the box fixed by the caller, the same for every realisation)" if box is not None else "")})
    surface = ground_surface(data)
    return Model(engine=engine, surfaces=surfaces, sides=sides, order=order, column=column, faults=faults,
                 box=(lo, hi), thicknesses=thick,
                 thickness_evidence=evidence, decisions=decisions, contacts_used=contacts, skipped_contacts=skipped,
                 orientations_used=len(orientations), surface=surface, nelements=int(nelements),
                 seconds=seconds, peak_memory_mb=peak,
                 settings={"order": order, "thicknesses": given, "displacements": dict(displacements or {}),
                           "bedding_types": list(bedding_types), "value_sources": value_sources,
                           "padding": padding, "nelements": int(nelements)})
