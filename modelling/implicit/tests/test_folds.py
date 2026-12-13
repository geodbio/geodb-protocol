"""The fold frame: one hinge point found from the bedding, lines up the
plunge. Either mistake (value 0 at every axial plane, down-plunge lines)
collapsed or mirrored the frame on this set (unit agreement 0.165)."""

import numpy as np

from geodb_implicit import build, folds


def _parts(data):
    co = data.table("contact_orientations")
    fold = data.rows["folds"][0]
    lines = [line for line in fold["lines"] if line.get("vector")]
    return lines, co[co["type_code"] == "AP"], co[co["type_code"] == "BD"]


def test_the_hinge_is_where_the_bedding_turns_over(data):
    _lines, axial, bedding = _parts(data)
    point, misplaced, used = folds.hinge(axial, bedding)
    across = axial[["nx", "ny", "nz"]].to_numpy(dtype=float).mean(axis=0)
    across /= np.linalg.norm(across)
    # The synthetic anticline's axial surface passes through (500, 500, 1000).
    assert abs(float((point - np.array([500.0, 500.0, 1000.0])) @ across)) < 60.0
    assert misplaced < 0.05 * used


def test_no_hinge_when_every_plane_leans_one_way(data):
    _lines, axial, bedding = _parts(data)
    across = axial[["nx", "ny", "nz"]].to_numpy(dtype=float).mean(axis=0)
    one_limb = bedding[bedding[["nx", "ny", "nz"]].to_numpy(dtype=float) @ across > 0]
    assert folds.hinge(axial, one_limb) is None


def test_the_lines_point_up_the_plunge():
    v = folds.up_plunge([[0.5, 0.86, -0.1], [-0.5, -0.86, 0.1], [0.5, 0.86, -0.08]])
    assert (v[:, 2] > 0).all()


def test_the_frame_follows_the_measured_lines(data):
    lines, axial, bedding = _parts(data)
    frame, _point, _misplaced = folds.build_frame(lines, axial, bedding, build.model_box(data, 50.0),
                                                  nelements=10_000)
    xyz = np.array([[line["X"], line["Y"], line["Z"]] for line in lines])
    g = frame[1].evaluate_gradient(xyz)
    off = [folds.angle(gi, line["vector"]) for gi, line in zip(g, lines, strict=True)]
    assert float(np.median(off)) < 10.0
