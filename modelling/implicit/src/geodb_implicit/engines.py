"""The engine picker: the measured ladder of ``modelling/ENGINES.md`` as code.

Choose by the data the project holds and its size, never by preference, and
say which engine and why. :func:`pick` answers a dict a run puts straight
into its ``decisions`` (``choice``, ``alternatives``, ``reason``) plus the
settings it implies (``nelements``, ``cell``).

The ladder (ENGINES.md, 2026-11-26 and the faulted section):

1. ONE layered unit, no faults, no folds, at most about 1,500 to 2,000
   contacts: potential-field kriging (gstlearn; ``recipes/potential_field.py``)
   is the most accurate on sparse drilling.
2. Several units, or any fault, or a fold, or more contacts than that:
   a structural modeller. LoopStructural's finite-difference interpolator
   (FDI) holds its time and memory flat with the data; it honours contacts by
   least squares, so report the share on the right side.
3. Any fault without a stated displacement: still LoopStructural, the fault
   built as a surface with no offset (never a displacement made up).

The interpolation support (``nelements``) is sized by the drilling density:
a cell about a fifth of the median spacing between holes, kept between
``MIN_ELEMENTS`` and the memory budget.
"""

import math
import os

import numpy as np

#: Contacts one potential-field kriging solve takes (ENGINES.md: ~4 equations a contact, ~0.1 s each).
POTENTIAL_FIELD_MAX_CONTACTS = 1500
MIN_ELEMENTS = 50_000
#: Elements per GB of memory LoopStructural FDI used on the faulted set (measured, ENGINES.md "Faulted models").
ELEMENTS_PER_GB = 400_000
MAX_ELEMENTS = 1_000_000


def sandbox():
    """CPUs and memory (GB) of this sandbox, read where they can be."""
    cpus = os.cpu_count() or 1
    memory = None
    try:
        with open("/proc/meminfo", encoding="ascii") as handle:
            for line in handle:
                if line.startswith("MemTotal:"):
                    memory = int(line.split()[1]) / 1024 / 1024
                    break
    except OSError:
        pass
    return {"cpus": cpus, "memory_gb": round(memory, 1) if memory else None}


def hole_spacing(collars_xy):
    """The median distance from each collar to its nearest other collar."""
    pts = np.asarray(collars_xy, dtype=float)
    if len(pts) < 2:
        return None
    from scipy.spatial import cKDTree
    distance, _ = cKDTree(pts).query(pts, k=2)
    return float(np.median(distance[:, 1]))


def describe(data):
    """The facts the ladder reads, from :class:`geodb_implicit.inputs.Inputs`."""
    contacts = data.table("contacts")
    ends = data.table("open_ends")
    tops = ends[ends.get("end") == "top_of_hole"] if len(ends) else ends
    xy = np.array([e[:2] for e in tops["xyz"]]) if len(tops) else np.zeros((0, 2))
    folds = data.rows.get("folds") or []
    return {
        "contacts": int(len(contacts)),
        "units": int(contacts["name"].nunique()) if len(contacts) else 0,
        "holes": int(contacts["hole"].nunique()) if len(contacts) else 0,
        "faults": len(data.faults()),
        "folds": len(folds),
        "fold_axis_lines": sum(len(f.get("lines") or []) for f in folds),
        "orientations": int(len(data.table("contact_orientations"))),
        "hole_spacing": hole_spacing(xy),
    }


def pick(data=None, *, facts=None, box=None, memory_gb=None):
    """The engine for these data. ``facts`` (as :func:`describe` answers) can
    stand in for ``data``; ``box`` = ((xmin, ymin, zmin), (xmax, ymax, zmax))
    sizes the support; ``memory_gb`` defaults to this sandbox's."""
    facts = facts or describe(data)
    memory_gb = memory_gb or sandbox()["memory_gb"] or 4.0
    structural = facts["units"] > 2 or facts["faults"] > 0 or facts["folds"] > 0
    if not structural and facts["contacts"] <= POTENTIAL_FIELD_MAX_CONTACTS:
        return {
            "engine": "gstlearn potential-field kriging",
            "recipe": "recipes/potential_field.py",
            "choice": "potential-field kriging (gstlearn) of one layered unit",
            "alternatives": ["LoopStructural FDI"],
            "reason": (f"one unit, no fault, no fold and {facts['contacts']} contacts (at most about "
                       f"{POTENTIAL_FIELD_MAX_CONTACTS}): the most accurate engine on sparse drilling (ENGINES.md)"),
            "facts": facts,
        }
    why = []
    if facts["units"] > 2:
        why.append(f"{facts['units']} units")
    if facts["faults"]:
        why.append(f"{facts['faults']} fault(s)")
    if facts["folds"]:
        why.append(f"{facts['folds']} fold(s)")
    if facts["contacts"] > POTENTIAL_FIELD_MAX_CONTACTS:
        why.append(f"{facts['contacts']} contacts")
    budget = int(min(MAX_ELEMENTS, max(MIN_ELEMENTS, memory_gb * 0.5 * ELEMENTS_PER_GB)))
    cell = None
    nelements = min(budget, 100_000)
    if box is not None and facts.get("hole_spacing"):
        lo, hi = (np.asarray(v, dtype=float) for v in box)
        cell = max(facts["hole_spacing"] / 5.0, 1.0)
        wanted = int(np.prod(np.maximum(hi - lo, cell) / cell))
        nelements = int(min(budget, max(MIN_ELEMENTS, wanted)))
        cell = float((np.prod(hi - lo) / nelements) ** (1 / 3))
    return {
        "engine": "LoopStructural FDI",
        "recipe": "recipes/faulted_model.py",
        "choice": "LoopStructural, finite-difference interpolator (FDI), faults first then the stratigraphy",
        "alternatives": ["gstlearn potential-field kriging (one unit, no faults)",
                         "GemPy (EUPL licence: ask the user before using it)"],
        "reason": ("a structural modeller is needed for " + ", ".join(why or ["these data"])
                   + f"; FDI holds time and memory flat (ENGINES.md); support of {nelements:,} elements"
                   + (f" (cell about {cell:.1f}, a fifth of the median hole spacing "
                      f"{facts['hole_spacing']:.0f} where memory allows)" if cell else "")),
        "nelements": nelements,
        "cell": cell,
        "facts": facts,
    }


def grid_cell(box, target_cells=200_000):
    """The output grid's cell: about ``target_cells`` cells (labelling runs at a few thousand points a second with faults) in the box."""
    lo, hi = (np.asarray(v, dtype=float) for v in box)
    return float(math.ceil((np.prod(hi - lo) / target_cells) ** (1 / 3)))
