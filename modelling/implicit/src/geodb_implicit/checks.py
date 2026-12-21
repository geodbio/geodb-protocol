"""The checks every faulted model reports, each with its numbers.

A failed check is reported, never dropped. The model is judged against the
data it was built from; nothing here claims the model "honours every
contact": it says what share it puts on the right side, per fault block, and
lists every one it gets wrong.

* ``contacts_right_side``: each logged contact (incl. the ones the build left
  out) tested a short step above and below: the model must give the unit
  logged above and the unit logged below. Per fault block.
* ``fault_trace_misfit``: the distance from each mapped trace point and each
  logged fault intercept to the modelled fault surface, per fault: passes
  only when each fault's median, 90th percentile and worst point are within
  :func:`fit_tolerances` (0.2.1); a failing fault names its worst points and
  is filed only with the person's reason (:func:`fault_fit_gate`).
* ``displacement_used_vs_stated``: per fault, the displacement the project
  states, the one used and where it came from; a fault with none stated is
  reported as modelled with no offset.
* ``volume_partition``: every cell below the ground in exactly one unit; the
  unit volumes sum to the modelled volume; each drawn solid's volume against
  its cells'.
* ``fold_axis``: where fold-axis lines were measured, the angle between the
  model's bedding and the measured axis (a fold axis lies in the bedding:
  ideally 0 degrees off the plane).
* ``contacts_wrong``: the list (hole, depth, logged above / below, the model's
  above / below, nearest fault): a table output, never a sentence.
"""

import numpy as np
import pandas as pd

from .build import FEATURE
from .partition import ABOVE_GROUND

#: The longest check detail the model-run manifest takes (its schema).
DETAIL_LIMIT = 2000


def joined(parts, limit, lead="", tail="", more="in the run's table output"):
    """``lead`` + the parts joined by "; " + ``tail``, within ``limit``
    characters: past it, as many parts as fit and "... and N more (<more>)"."""
    body = "; ".join(parts)
    if len(lead) + len(body) + len(tail) <= limit:
        return lead + body + tail
    kept = []
    for i, part in enumerate(parts):
        note = f"; ... and {len(parts) - i - 1} more ({more})"
        if len(lead) + len("; ".join([*kept, part])) + len(note) + len(tail) > limit:
            break
        kept.append(part)
    left = len(parts) - len(kept)
    return lead + "; ".join(kept) + f"; ... and {left} more ({more})" + tail


def _pct(n, d):
    return f"{(100.0 * n / d):.1f}%" if d else "n/a"


def contacts_right_side(model, data, step=None, threshold=0.9):
    """(check, wrong rows, per-block table)."""
    contacts = data.table("contacts")
    if not len(contacts):
        return {"name": "contacts_right_side", "pass": False, "detail": "no logged contact to test"}, [], []
    step = float(step or max(1.0, 0.25 * min(v for v in model.thicknesses.values() if v > 0)))
    key = ["hole", "depth"]
    above = contacts[contacts["side"] == "footwall"].drop_duplicates(key).set_index(key)
    below = contacts[contacts["side"] == "hanging_wall"].drop_duplicates(key).set_index(key)
    rows = []
    for (hole, depth), up in above.iterrows():
        down = below.loc[(hole, depth)] if (hole, depth) in below.index else None
        rows.append({"hole": hole, "depth": float(depth), "xyz": np.array([up["X"], up["Y"], up["Z"]], float),
                     "above": up["name"], "below": None if down is None else down["name"]})
    if not rows:
        return {"name": "contacts_right_side", "pass": False, "detail": "no contact with a unit above it"}, [], []
    xyz = np.array([r["xyz"] for r in rows])
    up_pts, down_pts = xyz + [0, 0, step], xyz - [0, 0, step]
    model_up, model_down = model.unit_at(up_pts), model.unit_at(down_pts)
    blocks = model.block_at(xyz)
    fault_distance = nearest_fault_distance(model, xyz)
    wrong, per_block = [], {}
    for i, r in enumerate(rows):
        ok_up = model_up[i] == r["above"]
        ok_down = r["below"] is None or model_down[i] == r["below"]
        good = bool(ok_up and ok_down)
        b = per_block.setdefault(blocks[i] or "all", [0, 0])
        b[0] += int(good)
        b[1] += 1
        if not good:
            name, dist = fault_distance[i]
            wrong.append({"hole": r["hole"], "depth": round(r["depth"], 2), "x": round(float(xyz[i, 0]), 2),
                          "y": round(float(xyz[i, 1]), 2), "z": round(float(xyz[i, 2]), 2),
                          "logged_above": r["above"], "logged_below": r["below"],
                          "model_above": str(model_up[i]), "model_below": str(model_down[i]),
                          "block": blocks[i] or "all", "nearest_fault": name,
                          "fault_distance": None if dist is None else round(float(dist), 1)})
    total = len(rows)
    right = total - len(wrong)
    table = [{"block": k, "contacts": v[1], "right_side": v[0], "share": round(v[0] / v[1], 3)}
             for k, v in sorted(per_block.items())]
    worst = min((t["share"] for t in table), default=0.0)
    check = {"name": "contacts_right_side", "pass": bool(right / total >= threshold and worst >= threshold - 0.1),
             "detail": joined([f"{t['block']} {t['right_side']}/{t['contacts']}" for t in table], DETAIL_LIMIT,
                              lead=(f"{right} of {total} logged contacts ({_pct(right, total)}) have the logged "
                                    f"unit {step:.1f} above and below them in the model; per fault block: "),
                              tail=(f". The {len(wrong)} it gets wrong are listed (output contacts_wrong). Least "
                                    "squares: not every contact is honoured."))}
    return check, wrong, table


def nearest_fault_distance(model, points):
    """(fault name, distance) per point to the nearest modelled fault surface
    (|value| / |gradient| of each fault's field), or (None, None)."""
    pts = np.asarray(points, dtype=float)
    best = [(None, None)] * len(pts)
    for fault in model.faults:
        d = fault_distance(model, fault.name, pts)
        for i, v in enumerate(d):
            if np.isfinite(v) and (best[i][1] is None or v < best[i][1]):
                best[i] = (fault.name, float(v))
    return best


def fault_distance(model, name, points):
    value = model.fault_value(name, points)          # the fault surface's own field (0 on the fault)
    gradient = model.fault_gradient(name, points)
    norm = np.linalg.norm(gradient, axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.abs(value) / norm


#: The fault-trace misfit tolerances (workspace-22 ruling, 2026-12-21): per fault, the
#: median, the 90th percentile and the worst point of the distance from its mapped trace
#: points and logged intercepts to the modelled fault, each at most max(floor, share x cell),
#: the floors in metres (converted on a feet grid). A fault is a constraint the model is
#: fitted to: a correct model sits far inside one cell (Kestrel: medians under 1 m, the
#: worst point under 4 m, at a 30 m cell).
FIT_FLOORS_M = {"median": 2.5, "p90": 5.0, "max": 10.0}
FIT_CELL_SHARE = {"median": 0.1, "p90": 0.3, "max": 0.5}
WORST_LISTED = 3
_FEET_PER_METRE = 3.280839895


def fit_tolerances(model, data):
    """``{median, p90, max}`` in the grid's length unit for this model's cell."""
    cell = float((np.prod(model.box[1] - model.box[0]) / model.nelements) ** (1 / 3))
    per = _FEET_PER_METRE if str(data.length_unit).startswith("f") else 1.0
    return {k: max(FIT_FLOORS_M[k] * per, FIT_CELL_SHARE[k] * cell) for k in FIT_FLOORS_M}


def _where(row):
    """Which input a fault location is: a trace point or a logged intercept."""
    def whole(v):
        return int(v) if isinstance(v, float) and v.is_integer() else v
    if row.get("source") == "trace":
        return {"source": "trace", "trace": whole(row.get("id")), "point": whole(row.get("point"))}
    out = {"source": row.get("source") or "?", "id": whole(row.get("id"))}
    if row.get("hole") is not None:
        out.update(hole=row.get("hole"), depth=row.get("depth"))
    return out


def _where_text(w):
    if w["source"] == "trace":
        return f"trace {w.get('trace')} point {w.get('point')}"
    if w.get("hole"):
        return f"{w['hole']} at {w.get('depth')}"
    return f"{w['source']} {w.get('id')}"


def fault_trace_misfit(model, data, tolerance=None):
    """(check, per-fault table). ``tolerance``: a dict overriding :func:`fit_tolerances`."""
    locations = data.table("fault_locations")
    if not model.faults:
        return {"name": "fault_trace_misfit", "pass": True, "detail": "no fault in the model"}, []
    if not len(locations):
        return {"name": "fault_trace_misfit", "pass": False,
                "detail": "no mapped trace point or logged intercept for any fault (orientations only): the "
                          "distance from the data to the modelled faults cannot be measured"}, []
    tol = dict(fit_tolerances(model, data), **(tolerance or {}))
    table = []
    for fault in model.faults:
        rows = locations[locations["fault_name"] == fault.name]
        if not len(rows):
            table.append({"fault": fault.name, "points": 0})
            continue
        d_all = np.asarray(fault_distance(model, fault.name, rows[["X", "Y", "Z"]].to_numpy(dtype=float)),
                           dtype=float)
        finite = np.isfinite(d_all)
        d = d_all[finite]
        by_source = {}
        sources = rows["source"] if "source" in rows else pd.Series(["?"] * len(rows), index=rows.index)
        for source in sorted(sources.unique()):
            sd = d_all[(sources == source).to_numpy() & finite]
            if len(sd):
                by_source[source] = round(float(np.median(sd)), 2)
        entry = {"fault": fault.name, "points": len(rows), "measured": len(d),
                 "median": round(float(np.median(d)), 2) if len(d) else None,
                 "p90": round(float(np.percentile(d, 90)), 2) if len(d) else None,
                 "max": round(float(d.max()), 2) if len(d) else None, "median_by_source": by_source}
        if len(d):
            entry["over"] = [k for k in ("median", "p90", "max") if entry[k] > tol[k]]
            if entry["over"]:
                order = np.argsort(np.where(finite, d_all, -np.inf))[::-1][:WORST_LISTED]
                records = rows.to_dict("records")
                entry["worst"] = [dict(_where(records[i]), distance=round(float(d_all[i]), 2)) for i in order
                                  if np.isfinite(d_all[i])]
        table.append(entry)
    unmeasured = [t["fault"] for t in table if t.get("median") is None]
    over = [t["fault"] for t in table if t.get("over")]
    parts = []
    for t in table:
        if t.get("median") is None:
            parts.append(f"{t['fault']} not measured ({t['points']} points, none where the fault reaches)")
            continue
        beyond = t["points"] - t["measured"]
        text = (f"{t['fault']} median {t['median']} / 90th pct {t['p90']} / max {t['max']} over "
                f"{t['measured']} points" + (f" ({beyond} beyond where the fault reaches, left out)"
                                             if beyond else ""))
        if t.get("over"):
            text += (" OVER (" + ", ".join(t["over"]) + "); worst: "
                     + ", ".join(f"{_where_text(w)} {w['distance']}" for w in t.get("worst", [])))
        parts.append(text)
    tail = (f" (tolerances: median {tol['median']:.1f}, 90th pct {tol['p90']:.1f}, max {tol['max']:.1f}, in "
            f"{data.length_unit})" + (f"; over tolerance: {', '.join(over)}" if over else ""))
    check = {"name": "fault_trace_misfit", "pass": bool(table and not over and not unmeasured),
             "detail": joined(parts, DETAIL_LIMIT - len(tail),
                              lead="distance from the mapped trace points and logged intercepts to each modelled "
                                   "fault: ", tail=tail)}
    return check, table


FIT_DECISION = "filed although its fault-trace misfit is over tolerance"


def fault_fit_gate(table, accepted):
    """The filing gate of a failed fault fit (workspace-22 ruling): a fault over
    tolerance is filed only with the PERSON's stated reason, ``accepted``
    ``{fault: reason}`` (asked in plain words, quoted, never written by the AI
    on its own). ``{undecided: [fault], worst: {fault: [point]}, decisions:
    [entry]}``: each accepted fault becomes a decision-log entry."""
    accepted = {k: str(v).strip() for k, v in (accepted or {}).items() if str(v or "").strip()}
    undecided, worst, decisions = [], {}, []
    for t in table:
        if not t.get("over"):
            continue
        worst[t["fault"]] = t.get("worst", [])
        reason = accepted.get(t["fault"])
        if not reason:
            undecided.append(t["fault"])
            continue
        decisions.append({
            "choice": f"fault {t['fault']}: {FIT_DECISION} ({', '.join(t['over'])})",
            "alternatives": ["fix the inputs or the model and build again", "leave the fault out"],
            "reason": f"Reason given by the person: {reason}",
            "effect": (f"the modelled fault is median {t['median']} / 90th pct {t['p90']} / max {t['max']} from "
                       "its trace points and intercepts; worst: "
                       + ", ".join(f"{_where_text(w)} {w['distance']}" for w in t.get("worst", [])))[:1000]})
    return {"undecided": undecided, "worst": worst, "decisions": decisions}


def displacement_used_vs_stated(model):
    """(check, per-fault table). Fails if a stated displacement was replaced
    silently (it never is by :func:`geodb_implicit.build.build`)."""
    table, silent = [], []
    for f in model.faults:
        table.append({"fault": f.name, "stated": f.stated, "used": abs(f.used), "signed_used": f.used,
                      "source": f.source, "movement_sense": f.sense or "not stated",
                      "sense_source": f.sense_source})
        if f.source == "stated" and f.stated is not None and abs(abs(f.used) - abs(f.stated)) > 1e-9:
            silent.append(f.name)
        if f.source.startswith("not stated") and f.used != 0:
            silent.append(f.name)
    parts = []
    for t in table:
        if t["source"] == "stated":
            parts.append(f"{t['fault']} stated {t['stated']:g}, used {t['used']:g}")
        elif t["source"].startswith("sampled"):
            parts.append(f"{t['fault']} " + ("not stated" if t["stated"] is None else f"stated {t['stated']:g}")
                         + f", used {t['used']:g} {t['source']}")
        elif t["source"] == "given by the user":
            parts.append(f"{t['fault']} " + ("not stated" if t["stated"] is None else f"stated {t['stated']:g}")
                         + f", used {t['used']:g} given by the user")
        else:
            parts.append(f"{t['fault']} NOT STATED: modelled as a surface with no offset")
        if t["movement_sense"] == "not stated":
            parts[-1] += " (movement sense not stated: hanging wall down assumed)"
    check = {"name": "displacement_used_vs_stated", "pass": not silent,
             "detail": (joined(parts, DETAIL_LIMIT, tail=f". Silently changed: {', '.join(silent)}" if silent else "")
                        if parts else "no fault in the model")}
    return check, table


def volume_partition(grid, solids=None, tolerance=0.05):
    """(check, per-unit table)."""
    volumes = grid.volumes()
    total = grid.modelled_volume()
    summed = sum(volumes.values())
    gaps = grid.unlabelled()
    table = []
    worst = 0.0
    for name in grid.names:
        row = {"unit": name, "cells_volume": round(volumes.get(name, 0.0)),
               "share": round(volumes.get(name, 0.0) / total, 4) if total else None}
        if solids and name in solids:
            mesh = solids[name]["volume"]
            row["solid_volume"] = round(mesh)
            row["solid_closed"] = bool(solids[name]["closed"])
            if volumes.get(name):
                off = abs(mesh - volumes[name]) / volumes[name]
                row["solid_vs_cells"] = round(off, 4)
                if volumes[name] > 50 * grid.cell_volume:
                    worst = max(worst, off)
        table.append(row)
    no_value, misplaced = grid.no_value_misplaced()
    below = int(np.count_nonzero(grid.labels != ABOVE_GROUND))
    ok = (gaps == 0 and abs(summed - total) <= 1e-6 * max(total, 1.0) and worst <= tolerance
          and misplaced <= 0.005 * max(below, 1))
    check = {"name": "volume_partition", "pass": bool(ok),
             "detail": (f"{np.count_nonzero(grid.labels != ABOVE_GROUND):,} cells of {grid.cell:g} below the ground, "
                        f"each in exactly one unit ({gaps} in none); unit volumes sum to {summed:,.0f} of "
                        f"{total:,.0f} modelled" + (f"; each solid within {worst:.1%} of its cells' volume "
                                                    f"(units over 50 cells)" if solids else "")
                        + (f"; {no_value:,} cells had no value from the engine and are counted as "
                           f"{grid.names[-1]}" + (f", {misplaced:,} of them inside the sequence (not under "
                                                  f"{grid.names[-1]} or the unit above it): a hole in the field"
                                                  if misplaced else ", all under the lowest base")
                           if no_value else "")
                        + "; no tonnage or grade is claimed")}
    return check, table


def fold_axis(model, data, threshold=15.0):
    """(check or None, detail table): angle between the model's bedding plane
    and each measured fold-axis line (the axis lies in the folded bedding)."""
    lines = [line for fold in data.rows.get("folds") or [] for line in fold.get("lines") or []
             if line.get("vector") and line.get("xyz_status", "ok") == "ok"]
    if not lines:
        return None, []
    pts = np.array([[line["X"], line["Y"], line["Z"]] for line in lines], dtype=float)
    vec = np.array([line["vector"] for line in lines], dtype=float)
    vec /= np.linalg.norm(vec, axis=1)[:, None]
    grad = model.engine.evaluate_feature_gradient(FEATURE, pts)
    norm = np.linalg.norm(grad, axis=1)
    ok = norm > 0
    cosine = np.abs(np.einsum("ij,ij->i", grad[ok] / norm[ok, None], vec[ok]))
    off_plane = np.degrees(np.arcsin(np.clip(cosine, 0, 1)))
    if not len(off_plane):
        return ({"name": "fold_axis", "pass": False,
                 "detail": f"the model gives no bedding direction at any of the {len(lines)} fold-axis lines: the "
                           "fold cannot be compared"}, [{"lines": len(lines), "median_off_plane": None}])
    median = float(np.median(off_plane))
    check = {"name": "fold_axis", "pass": median <= threshold,
             "detail": (f"the {len(lines)} measured fold-axis lines lie a median {median:.1f} degrees off the "
                        f"model's bedding (90th percentile {float(np.percentile(off_plane, 90)):.1f}); "
                        "a fold axis lies in the folded bedding, so 0 is a perfect fit")}
    return check, [{"lines": len(lines), "median_off_plane": round(median, 2)}]


def run_all(model, grid, data, solids=None):
    """Every check, and the tables the run files beside them."""
    checks, tables = [], {}
    check, wrong, per_block = contacts_right_side(model, data)
    checks.append(check)
    tables["contacts_wrong"] = wrong
    tables["contacts_by_block"] = per_block
    check, table = fault_trace_misfit(model, data)
    checks.append(check)
    tables["fault_trace_misfit"] = table
    check, table = displacement_used_vs_stated(model)
    checks.append(check)
    tables["displacements"] = table
    check, table = volume_partition(grid, solids)
    checks.append(check)
    tables["volumes"] = table
    check, table = fold_axis(model, data)
    if check:
        checks.append(check)
        tables["fold_axis"] = table
    skipped = model.skipped_contacts
    reasons = {}
    for row in skipped:
        reasons[row["why"]] = reasons.get(row["why"], 0) + 1
    checks.append({"name": "contacts_left_out", "pass": True,
                   "detail": joined([f"{n} {why}" for why, n in sorted(reasons.items(), key=lambda kv: -kv[1])],
                                    DETAIL_LIMIT, lead=f"{len(skipped)} logged contacts were not interpolated: ",
                                    tail="; those placed in 3D are scored above") if skipped else
                   "every logged contact with the next unit of the order below it was interpolated"})
    return checks, tables
