"""Folds from fold-axis data: the axis as measured, the axis the bedding gives
(its pi-axis), and a LoopStructural fold frame built from the fold-axis lines
(and the axial planes, where measured).

    report = fold_report(data, box)          # per fold: axes, agreement, the frame
    check = frame_check(model, report)       # the model's bedding against the frame's axis

Why a check and not the build: the model is carried by the measured bedding
(LoopStructural FDI, with the faults), and the frame from the fold-axis data
is the independent test of it. A folded foliation over this frame, built
correctly (below), scored 0.891 unit agreement on the faulted synthetic set
against 0.95 for the plain model: it cannot carry the faults' throw
(ENGINES.md "Faulted models").

Two inputs make or break the frame (both were wrong once and gave 0.165):
- Coordinate 0 takes ONE value point, on the hinge. Axial-plane measurements
  lie anywhere on the limbs; giving each of them value 0 collapses the
  coordinate. The hinge is found from the bedding: where its dip turns over
  across the axial planes (`hinge`).
- The fold-axis lines point UP the plunge. LoopStructural's default fold
  sense (`fold_norm=-1`) and its limb rotation both assume it; down-plunge
  vectors mirror the limbs.
"""

import contextlib
import math
import sys

import numpy as np
import pandas as pd


def trend_plunge(vector):
    """(trend, plunge) in degrees of a line, pointing down (plunge >= 0)."""
    v = np.asarray(vector, dtype=float)
    v = v / np.linalg.norm(v)
    if v[2] > 0:
        v = -v
    plunge = math.degrees(math.asin(-v[2]))
    trend = math.degrees(math.atan2(v[0], v[1])) % 360.0
    return round(trend, 1), round(plunge, 1)


def mean_axis(vectors):
    """The principal direction of a set of lines (sign-free): the largest
    eigenvector of their orientation tensor, and how tight they are (its
    eigenvalue share, 1 = all parallel)."""
    v = np.asarray(vectors, dtype=float)
    v = v / np.linalg.norm(v, axis=1)[:, None]
    values, vectors_ = np.linalg.eigh(v.T @ v / len(v))
    return vectors_[:, -1], float(values[-1])


def pi_axis(normals):
    """The fold axis the bedding gives: the direction its normals are
    perpendicular to (the smallest eigenvector of their orientation tensor)."""
    n = np.asarray(normals, dtype=float)
    n = n / np.linalg.norm(n, axis=1)[:, None]
    values, vectors_ = np.linalg.eigh(n.T @ n / len(n))
    return vectors_[:, 0], values


def angle(a, b):
    """The angle between two lines in degrees (sign-free)."""
    a, b = (np.asarray(x, dtype=float) / np.linalg.norm(x) for x in (a, b))
    return float(np.degrees(np.arccos(np.clip(abs(float(a @ b)), 0.0, 1.0))))


def _lines(fold):
    return [line for line in fold.get("lines") or [] if line.get("vector") and line.get("xyz_status", "ok") == "ok"]


def axial_normals(axial_planes):
    """(the direction across the fold, the axial-plane normals turned to agree
    with it). Sign-free: an upright fold's axial planes logged dipping either
    way (88 towards 090 and 88 towards 270) have near-opposite normals that a
    plain mean cancels; their principal direction does not. The direction's
    sign follows the normals' mean where it is clear, else points up / east:
    the frame's check (its axis) does not depend on it."""
    n = np.asarray(axial_planes[["nx", "ny", "nz"]].to_numpy(dtype=float))
    n = n / np.linalg.norm(n, axis=1)[:, None]
    across, _ = mean_axis(n)
    mean = n.mean(axis=0)
    for ref in (mean if np.linalg.norm(mean) > 0.5 else None, np.array([0.0, 0.0, 1.0]), np.array([1.0, 0.0, 0.0])):
        if ref is not None and abs(float(across @ ref)) > 1e-6:
            if across @ ref < 0:
                across = -across
            break
    return across, n * np.where(n @ across < 0, -1.0, 1.0)[:, None]


def hinge(axial_planes, bedding):
    """A point on the fold's hinge, from the data: the mean axial-plane normal
    gives the direction across the fold; the bedding normals lean one way on
    one limb and the other way on the other; the hinge is where they turn
    over (the cut along that direction that misplaces the fewest planes).
    Returns (point, planes misplaced by that cut, bedding planes used), or
    None when every plane leans the same way (no hinge in the data)."""
    across, _ = axial_normals(axial_planes)
    xyz = bedding[["X", "Y", "Z"]].to_numpy(dtype=float)
    normals = bedding[["nx", "ny", "nz"]].to_numpy(dtype=float)
    normals = normals * np.where(normals[:, 2] < 0, -1.0, 1.0)[:, None]      # up: younger upward, one sense
    lean = np.sign(normals @ across)
    if len(set(lean[lean != 0])) < 2:
        return None
    s = xyz @ across
    best = None
    for cut in np.unique(s):
        below = s < cut
        wrong = min(int(np.sum(below & (lean > 0)) + np.sum(~below & (lean < 0))),
                    int(np.sum(below & (lean < 0)) + np.sum(~below & (lean > 0))))
        if best is None or wrong < best[0]:
            best = (wrong, float(cut))
    centre = xyz.mean(axis=0)
    point = centre + (best[1] - float(centre @ across)) * across
    return point, best[0], len(xyz)


def up_plunge(vectors):
    """Line vectors turned to point up the plunge (one sense for all, the
    mean axis's upward one)."""
    v = np.asarray(vectors, dtype=float)
    axis, _ = mean_axis(v)
    if axis[2] < 0:
        axis = -axis
    return v * np.where(v @ axis < 0, -1.0, 1.0)[:, None]


def build_frame(lines, axial_planes, bedding, box, nelements=20_000):
    """A LoopStructural fold frame: coordinate 0 from the axial planes (their
    normals) with value 0 at ONE point on the hinge (`hinge`), coordinate 1
    from the fold-axis lines (pointing up the plunge, value 0 at the first).
    Returns (frame, hinge point, planes misplaced) or None when there are no
    axial planes or no hinge in the bedding (coordinate 0 needs both)."""
    if not len(axial_planes) or not lines or len(bedding) < 3:
        return None
    found = hinge(axial_planes, bedding)
    if found is None:
        return None
    point, misplaced, _ = found
    from LoopStructural import GeologicalModel

    from .build import _quiet
    lo, hi = box
    ap = axial_planes
    _, normals = axial_normals(ap)                 # one sense for every axial-plane gradient
    vec = up_plunge([line["vector"] for line in lines])
    xyz = np.array([[line["X"], line["Y"], line["Z"]] for line in lines], dtype=float)
    data = pd.concat([
        pd.DataFrame({"X": ap["X"].to_numpy(), "Y": ap["Y"].to_numpy(), "Z": ap["Z"].to_numpy(),
                      "gx": normals[:, 0], "gy": normals[:, 1], "gz": normals[:, 2],
                      "coord": 0, "feature_name": "fold_frame"}),
        pd.DataFrame({"X": [point[0]], "Y": [point[1]], "Z": [point[2]], "val": [0.0], "coord": [0],
                      "feature_name": ["fold_frame"]}),
        pd.DataFrame({"X": xyz[:, 0], "Y": xyz[:, 1], "Z": xyz[:, 2], "gx": vec[:, 0], "gy": vec[:, 1],
                      "gz": vec[:, 2], "coord": 1, "feature_name": "fold_frame"}),
        pd.DataFrame({"X": xyz[:1, 0], "Y": xyz[:1, 1], "Z": xyz[:1, 2], "val": 0.0, "coord": 1,
                      "feature_name": "fold_frame"}),
    ], ignore_index=True)
    with contextlib.redirect_stdout(sys.stderr):
        model = GeologicalModel(lo, hi)
        _quiet()
        model.data = data
        frame = model.create_and_add_fold_frame("fold_frame", nelements=nelements)
        frame[0].builder.up_to_date()
        frame[1].builder.up_to_date()
    return frame, point, misplaced


def fold_report(data, box, *, axial_types=("AP",), bedding_types=("BD",), nelements=20_000):
    """Per fold feature: the measured axis (mean of its lines), the bedding's
    pi-axis, the angle between, the axial planes used and the frame."""
    co = data.table("contact_orientations")
    bed = co[co["type_code"].isin(bedding_types)] if len(co) and "type_code" in co else co
    axial = co[co["type_code"].isin(axial_types)] if len(co) and "type_code" in co else co.iloc[0:0]
    out = []
    for fold in data.rows.get("folds") or []:
        lines = _lines(fold)
        if not lines:
            out.append({"fold": fold.get("name"), "lines": 0, "note": "no fold-axis line measured"})
            continue
        axis, tightness = mean_axis([line["vector"] for line in lines])
        entry = {"fold": fold.get("name"), "kind": fold.get("kind"), "fold_sense": fold.get("fold_sense"),
                 "lines": len(lines), "measured_axis": trend_plunge(axis), "line_tightness": round(tightness, 3),
                 "line_spread": round(float(np.median([angle(axis, line["vector"]) for line in lines])), 1)}
        if len(bed) >= 3:
            pi, eig = pi_axis(bed[["nx", "ny", "nz"]].to_numpy(dtype=float))
            entry["pi_axis"] = trend_plunge(pi)
            entry["axis_vs_pi"] = round(angle(axis, pi), 1)
            entry["bedding_planes"] = len(bed)
            # A cylindrical fold: the normals girdle (smallest eigenvalue near 0).
            entry["cylindricity"] = round(1.0 - float(eig[0]) / max(float(eig[1]), 1e-12), 3)
        built = build_frame(lines, axial, bed, box, nelements=nelements)
        entry["axial_planes"] = len(axial)
        entry["frame"] = frame = built[0] if built else None
        if built is None:
            entry["note"] = ("no fold frame: it needs axial-plane measurements and bedding that turns over "
                             "across them (a hinge)")
        else:
            entry["hinge"] = [round(float(x), 1) for x in built[1]]
            entry["hinge_misplaced"] = built[2]
            xyz = np.array([[line["X"], line["Y"], line["Z"]] for line in lines], dtype=float)
            g = frame[1].evaluate_gradient(xyz)
            ok = np.linalg.norm(g, axis=1) > 0
            entry["frame_axis_residual"] = round(float(np.median(
                [angle(gi, line["vector"]) for gi, line, k in zip(g, lines, ok, strict=True) if k])), 1)
        out.append(entry)
    return out


def frame_check(model, report, threshold=10.0):
    """The model's stratigraphic gradient against the frame's fold axis
    (coordinate 1's gradient) through the model box: a folded bedding
    contains its fold axis, so the angle off the bedding is 0 when they
    agree. A check dict, or None without a frame."""
    entries = [e for e in report if e.get("frame") is not None]
    if not entries:
        return None
    from .build import FEATURE
    lo, hi = model.box
    rng = np.random.default_rng(0)
    pts = lo + rng.random((2000, 3)) * (hi - lo)
    parts = []
    for entry in entries:
        axis = entry["frame"][1].evaluate_gradient(pts)
        grad = model.engine.evaluate_feature_gradient(FEATURE, pts)
        ok = (np.linalg.norm(axis, axis=1) > 0) & (np.linalg.norm(grad, axis=1) > 0)
        a = axis[ok] / np.linalg.norm(axis[ok], axis=1)[:, None]
        g = grad[ok] / np.linalg.norm(grad[ok], axis=1)[:, None]
        off = np.degrees(np.arcsin(np.clip(np.abs(np.einsum("ij,ij->i", a, g)), 0, 1)))
        parts.append((entry["fold"], float(np.median(off)), float(np.percentile(off, 90)), int(ok.sum())))
    worst = max(p[1] for p in parts)
    return {"name": "fold_frame_vs_model", "pass": worst <= threshold,
            "detail": "; ".join(f"{name}: the fold frame's axis (from the fold-axis lines and axial planes) lies a "
                                f"median {m:.1f} degrees off the model's bedding (90th percentile {p90:.1f}) at "
                                f"{n} points through the model box" for name, m, p90, n in parts)}
