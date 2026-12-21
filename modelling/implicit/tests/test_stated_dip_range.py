"""0.2.1: a dip range STATED on a fault (geoDB ``dip_min`` / ``dip_max`` on the
structural feature, served in ``fault_properties``) is sampled like a stated
displacement range, said to be the project's; a range the user gives wins;
one end alone, or a range with no width, holds the dip fixed and says why.
Pinned without the engine (as test_ensemble.py)."""

import copy

import pytest
from geodb_implicit import build, ensemble, inputs


def _with(answer, **by_fault):
    changed = copy.deepcopy(answer)
    for row in changed["tables"]["fault_properties"]:
        for key, value in (by_fault.get(row["fault_name"]) or {}).items():
            row[key] = value
    return inputs.from_answer(changed, {"project": 7716}, pulled_at="2026-12-12T00:00:00Z")


def _fault(spread, name):
    return {f.name: f for f in spread.faults}[name]


def test_a_stated_dip_range_is_sampled_and_named_the_projects(answer):
    data = _with(answer, F1={"dip_min": 55.0, "dip_max": 65.0})
    spread = ensemble.plan(data)
    f1 = _fault(spread, "F1")
    assert f1.dip == (55.0, 65.0)
    assert f1.dip_from == "the project's stated range"
    choice = [d for d in spread.decisions if d["choice"].startswith("fault F1: dip sampled")][0]
    assert "the project's stated range" in choice["choice"]
    assert choice["reason"] == "stated on the fault (dip_min, dip_max)"
    held = [d for d in spread.decisions if d["choice"].startswith("fault F2: dip")][0]
    assert "held fixed" in held["choice"]


def test_the_users_range_wins_over_the_stated_one(answer):
    data = _with(answer, F1={"dip_min": 55.0, "dip_max": 65.0})
    f1 = _fault(ensemble.plan(data, dip_ranges={"F1": (58, 60)}), "F1")
    assert f1.dip == (58.0, 60.0)
    assert f1.dip_from == "the user's range"


def test_one_end_or_no_width_holds_it_fixed_and_says_why(answer):
    one_end = _with(answer, F1={"dip_min": 55.0, "dip_max": None, "displacement_min": 30.0,
                                "displacement_max": 50.0})
    f1 = _fault(ensemble.plan(one_end), "F1")
    assert f1.dip is None
    assert "only one end of a dip range is stated" in f1.dip_from
    flat = _with(answer, F1={"dip_min": 60.0, "dip_max": 60.0, "displacement_min": 30.0, "displacement_max": 50.0})
    f1 = _fault(ensemble.plan(flat), "F1")
    assert f1.dip is None
    assert "has no width" in f1.dip_from


def test_a_stated_range_outside_0_to_90_is_refused(answer):
    with pytest.raises(build.ModelInputError, match="0 to 90"):
        ensemble.plan(_with(answer, F1={"dip_min": 50.0, "dip_max": 95.0}))


def test_a_stated_dip_range_alone_is_something_to_vary(answer):
    # Nothing else stated: the dip range alone makes an ensemble (never "nothing can vary").
    spread = ensemble.plan(_with(answer, F1={"dip_min": 55.0, "dip_max": 65.0}))
    assert spread.varies()


def test_no_stated_dip_range_is_0_2_0_exactly(answer):
    data = _with(answer, F1={"displacement_min": 30.0, "displacement_max": 50.0})
    assert _fault(ensemble.plan(data), "F1").dip_from == "held fixed as measured: the project states no dip range"


def test_a_steep_fault_logged_dipping_both_ways_is_steep():
    # Review finding 1: 85 E and 85 W upward normals cancel in a vector mean (a flat plane).
    import math

    import numpy as np
    a = math.radians(85)
    normals = np.array([[math.sin(a), 0.0, math.cos(a)], [-math.sin(a), 0.0, math.cos(a)]])
    # As axes they straddle the vertical: their mean plane is vertical (90), never flat (the vector mean's 0).
    assert abs(ensemble.mean_dip(normals) - 90.0) < 1e-6
    same_way = np.array([[math.sin(a), 0.0, math.cos(a)], [math.sin(a) * 0.99, 0.1411, math.cos(a)]])
    assert 84.0 < ensemble.mean_dip(same_way) < 86.0


def test_a_stated_range_without_a_measured_orientation_is_held_never_refused(answer):
    # Review finding 3: a range a geologist saved on the feature never stops every ensemble.
    data = _with(answer, F1={"displacement_min": 30.0, "displacement_max": 50.0, "dip_min": 55.0, "dip_max": 65.0})
    from unittest import mock
    with mock.patch.object(ensemble, "mean_dip", return_value=None):
        f1 = _fault(ensemble.plan(data), "F1")
    assert f1.dip is None
    assert "no measured orientation" in f1.dip_from
