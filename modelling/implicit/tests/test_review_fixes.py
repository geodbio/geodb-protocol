"""The independent review's findings (lane 4), each pinned: a contact not
placed in 3D, the field's holes counted as basement, the confirm token and
the live filing, an abutment the engine cannot apply, the manifest's length
limits, axial planes logged dipping either way."""

import copy

import numpy as np
import pandas as pd
from conftest import ORDER

from geodb_implicit import build, checks, filing, folds, inputs, partition


def _data(answer, edit):
    changed = copy.deepcopy(answer)
    edit(changed["tables"])
    return inputs.from_answer(changed, {"project": 7716}, pulled_at="2026-12-12T00:00:00Z")


def test_a_contact_not_placed_in_3d_neither_spoils_the_box_nor_is_dropped_unsaid(answer):
    def unplace(tables):
        row = next(r for r in tables["contacts"] if r["side"] == "footwall")
        row.update(X=None, Y=None, Z=None, xyz_status="no_trace")
    data = _data(answer, unplace)
    lo, hi = build.model_box(data, 10.0)
    assert np.all(np.isfinite(lo)) and np.all(np.isfinite(hi))
    _used, skipped = build.conformable_contacts(data, ORDER)
    assert any("not placed in 3D" in s["why"] for s in skipped)


def test_cells_without_a_value_inside_the_sequence_fail_the_partition():
    names = ["A", "B", "C"]
    labels = np.zeros((2, 2, 4), dtype=np.int16)
    labels[:, :, 0] = 2                       # basement at the bottom
    labels[:, :, 1] = 1
    no_value = np.zeros(labels.shape, dtype=bool)
    no_value[:, :, 0] = True                  # under the lowest base: the basement, right
    grid = partition.Grid(origin=np.zeros(3), cell=1.0, shape=labels.shape, labels=labels, names=names,
                          no_value=no_value)
    assert grid.no_value_misplaced() == (4, 0)
    assert checks.volume_partition(grid)[0]["pass"]
    labels[0, 0, 2] = 2                       # a hole in the field inside A, counted as basement
    no_value[0, 0, 2] = True
    grid.labels = labels
    total, misplaced = grid.no_value_misplaced()
    assert (total, misplaced) == (5, 1)
    check = checks.volume_partition(grid)[0]
    assert not check["pass"] and "a hole in the field" in check["detail"]


def test_the_token_binds_the_plan_and_the_live_write_is_checked(tmp_path):
    outputs = {"A": {"sha256": "a" * 64, "file": "a_solid.glb"}}
    new = {"A": {"name": "A (faulted model)", "layer": None, "ambiguous": []}}
    versioned = {"A": {"name": "A (faulted model)", "layer": 7, "ambiguous": []}}
    assert filing.confirm_token(1, outputs, {}, new) != filing.confirm_token(1, outputs, {}, versioned)

    class Result:
        def __init__(self, ok, rows=None, refused=None):
            self.ok, self.rows, self.refused, self.write_id, self.body, self.id = ok, rows or [], refused or [], 9, {}, 5

    class Client:
        def __init__(self):
            self.keys = []

        def upload_project_file(self, path, project, category, dry_run=False):
            return Result(True)

        def write(self, model, rows, intent, project=None, dry_run=False, idempotency_key=None):
            if dry_run:
                return Result(True, rows=[{"status": "created"}])
            self.keys.append(idempotency_key)
            return Result(False, rows=[{"status": "refused", "reason_code": "project_frozen"}],
                          refused=[{"reason_code": "project_frozen", "remedy": "ask the owner"}])

    (tmp_path / "a_solid.glb").write_bytes(b"glb")
    manifests = {"A": {"outputs": []}}
    gx = Client()
    result = filing.file(gx, 1, str(tmp_path), outputs, manifests, recipe_name="r.py", recipe_text="x", log_text="",
                         method="m", token="t1", plan=new, state_file=str(tmp_path / "s.json"))
    assert result["filed"] is False and result["stopped"]["A"]["refused"][0]["reason_code"] == "project_frozen"
    filing.file(gx, 1, str(tmp_path), outputs, manifests, recipe_name="r.py", recipe_text="x", log_text="",
                method="m", token="t1", plan=new, state_file=str(tmp_path / "s.json"))
    assert len(gx.keys) == 2 and gx.keys[0] == gx.keys[1]          # a retry carries the same key


def test_a_layer_name_several_layers_carry_is_never_guessed(tmp_path):
    class Client:
        def _get(self, path, params=None):
            return {"mesh_layers": [{"id": 3, "name": "A (faulted model)"}, {"id": 4, "name": "A (faulted model)"}]}
    plan = filing.layer_plan(Client(), 1, {"A": {"sha256": "a" * 64}})
    assert plan["A"]["layer"] is None and plan["A"]["ambiguous"] == [3, 4]
    result = filing.file(Client(), 1, str(tmp_path), {"A": {"sha256": "a" * 64, "file": "a.glb"}}, {"A": {}},
                         recipe_name="r", recipe_text="x", log_text="", method="m", token="t", plan=plan)
    assert result["filed"] is False


def test_long_details_fit_the_manifest_and_say_what_was_left_out():
    parts = [f"F{i} NOT STATED: modelled as a surface with no offset (movement sense not stated)" for i in range(60)]
    text = checks.joined(parts, checks.DETAIL_LIMIT, lead="lead: ", tail=".")
    assert len(text) <= checks.DETAIL_LIMIT and "more (in the run's table output)" in text and text.endswith(".")
    assert checks.joined(parts[:2], checks.DETAIL_LIMIT) == "; ".join(parts[:2])


def test_upright_axial_planes_logged_dipping_either_way_do_not_cancel():
    ap = pd.DataFrame({"nx": [0.999, -0.999, 0.998, -0.998], "ny": [0.0, 0.0, 0.05, -0.05],
                       "nz": [0.035, 0.035, 0.03, 0.03]})
    across, normals = folds.axial_normals(ap)
    assert abs(abs(across[0]) - 1.0) < 0.01
    assert (normals @ across > 0).all()


def test_a_fault_with_orientations_only_is_not_reported_as_no_fault(answer, model):
    def no_locations(tables):
        tables["fault_locations"] = []
    check, _table = checks.fault_trace_misfit(model, _data(answer, no_locations))
    assert not check["pass"] and "cannot be measured" in check["detail"]


def test_an_abutment_the_engine_cannot_apply_is_said_not_applied(answer):
    # F1 (the older) loses its stated displacement; F3 (abuts F1) is given one.
    def unstate_f1(tables):
        for row in tables["fault_properties"]:
            if row["fault_name"] == "F1":
                row["displacement"] = None
    data = _data(answer, unstate_f1)
    model = build.build(data, ORDER, displacements={"F3": 15}, nelements=10_000)
    choices = [d["choice"] for d in model.decisions]
    assert any("not applied" in c and "F3 abuts F1" in c for c in choices)
    disclosure = filing.disclosure(model, data, ORDER[0], {"choice": "c", "alternatives": [], "reason": "r"})
    assert any("not applied: F3 abuts F1" in limit for limit in disclosure["limitations"])
