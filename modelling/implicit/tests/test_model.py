"""The model, its partition and its checks on the simulated Kestrel set, and
the honesty rules: never a displacement made up, never "every contact"."""

import numpy as np
import pytest
from conftest import ORDER

from geodb_implicit import build, checks, filing, partition


def test_the_order_is_the_users_and_a_missing_unit_is_refused(data):
    with pytest.raises(build.ModelInputError, match="not in the stratigraphic order"):
        build.build(data, ORDER[:-1], nelements=20_000)
    with pytest.raises(build.ModelInputError, match="ask the user"):
        build.build(data, ["KSL"], nelements=20_000)


def test_a_fault_with_no_stated_displacement_is_a_surface_with_no_offset(model):
    by_name = {f.name: f for f in model.faults}
    assert by_name["F3"].stated is None and by_name["F3"].used == 0
    assert by_name["F3"].source.startswith("not stated")
    assert "F3" in model.surfaces                                          # built alone, cutting nothing
    check, _table = checks.displacement_used_vs_stated(model)
    assert check["pass"] and "F3 NOT STATED" in check["detail"]
    assert any("F3" in d["choice"] and "NO offset" in d["choice"] for d in model.decisions)


def test_stated_displacements_are_used_as_stated_and_a_reverse_fault_lifts_its_hanging_wall(model):
    by_name = {f.name: f for f in model.faults}
    assert by_name["F1"].used == 40.0 and by_name["F1"].source == "stated"
    assert by_name["F2"].used == -25.0 and by_name["F2"].sense == "reverse"


def test_a_displacement_the_user_gives_is_their_logged_decision(data):
    m = build.build(data, ORDER, displacements={"F3": 15}, nelements=20_000)
    f3 = {f.name: f for f in m.faults}["F3"]
    assert (f3.used, f3.source) == (15.0, "given by the user")
    assert any("F3" in d["choice"] and "given by the user" in d["choice"] for d in m.decisions)
    with pytest.raises(build.ModelInputError):
        build.build(data, ORDER, displacements={"F9": 1}, nelements=20_000)


def test_an_abutting_fault_lives_on_the_side_its_data_lie(model, data):
    loc = data.table("fault_locations")
    for name in ("F2", "F3"):
        pts = loc[loc["fault_name"] == name][["X", "Y", "Z"]].to_numpy(float)
        assert np.isfinite(model.fault_value(name, pts)).mean() > 0.9


def test_the_volume_is_a_partition(grid):
    assert grid.unlabelled() == 0
    assert sum(grid.volumes().values()) == pytest.approx(grid.modelled_volume())
    check, _table = checks.volume_partition(grid)
    assert check["pass"]


def test_the_checks_report_shares_and_list_the_wrong_contacts(model, grid, data):
    solids = partition.unit_solids(grid)
    found, tables = checks.run_all(model, grid, data, solids)
    names = [c["name"] for c in found]
    for wanted in ("contacts_right_side", "fault_trace_misfit", "displacement_used_vs_stated",
                   "volume_partition", "fold_axis"):
        assert wanted in names
    right = next(c for c in found if c["name"] == "contacts_right_side")
    assert "of" in right["detail"] and "per fault block" in right["detail"]
    assert "honours every" not in " ".join(c["detail"] for c in found)
    total = int(right["detail"].split(" of ")[1].split()[0])
    good = int(right["detail"].split(" of ")[0])
    assert good / total > 0.85
    assert len(tables["contacts_wrong"]) == total - good
    for row in tables["contacts_wrong"]:
        assert {"hole", "depth", "logged_above", "model_above", "nearest_fault"} <= set(row)
    assert all(s["closed"] for s in solids.values())


def test_each_unit_files_as_a_solid_with_its_decisions(model, grid, data):
    solids = partition.unit_solids(grid)
    outputs = filing.unit_outputs(model, solids)
    assert set(outputs) == set(ORDER)
    found, _tables = checks.run_all(model, grid, data, solids)
    choice = {"choice": "LoopStructural FDI", "alternatives": ["gstlearn"], "reason": "faults"}
    manifest = filing.manifest(model=model, data=data, unit="KLS", output=outputs["KLS"], checks=found,
                               snapshots=[], recipe_name="faulted_model.py", recipe_text="print(1)\n",
                               parameters={"project": 7716}, env={"python": "3.13", "packages": {}},
                               made_by="test", engine_choice=choice,
                               table={"file": "contacts_wrong.csv", "sha256": "0" * 64})
    assert manifest["kind"] == "solid"
    assert [o["role"] for o in manifest["outputs"]][:2] == ["mesh", "table"]
    decisions = manifest["disclosure"]["decisions"]
    assert decisions[0]["choice"] == "LoopStructural FDI"
    assert all({"choice", "alternatives", "reason", "effect"} <= set(d) for d in decisions)
    assert outputs["KLS"]["glb"][:4] == b"glTF"
