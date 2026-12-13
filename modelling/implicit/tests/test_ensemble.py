"""Geometric ensembles (0.2.0), pinned WITHOUT the engine: the plan samples
only stated ranges and says what it holds fixed; a realisation's draws stay
inside their ranges and leave the logged data alone; the counts, the
P90 / P50 / P10 shells, the block table and the filing of ONE multi-member
object per unit. The engine is stood in by a layered toy model, so these run
in seconds; the real LoopStructural ensemble is ``test_ensemble_engine.py``."""

import copy
import io
import math

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pytest
from geodb_implicit import build, ensemble, filing, inputs
from geodb_implicit.partition import ABOVE_GROUND, Grid


def _with_ranges(answer, ranges):
    changed = copy.deepcopy(answer)
    for row in changed["tables"]["fault_properties"]:
        if row["fault_name"] in ranges:
            row["displacement_min"], row["displacement_max"] = ranges[row["fault_name"]]
    return inputs.from_answer(changed, {"project": 7716}, pulled_at="2026-12-12T00:00:00Z")


# --------------------------------------------------------------------------- #
# The plan: only stated ranges vary                                            #
# --------------------------------------------------------------------------- #
def test_nothing_to_vary_is_refused_never_n_copies_of_one_model(data):
    with pytest.raises(build.ModelInputError, match="Nothing can vary"):
        ensemble.plan(data)


def test_a_stated_range_is_sampled_and_every_other_fault_is_said_to_be_held_fixed(answer):
    data = _with_ranges(answer, {"F1": (30.0, 50.0)})
    spread = ensemble.plan(data)
    by_name = {f.name: f for f in spread.faults}
    assert by_name["F1"].displacement == (30.0, 50.0)
    assert by_name["F1"].displacement_from == "the project's stated range"
    assert by_name["F2"].displacement is None and "held fixed at the stated displacement 25" in \
        by_name["F2"].displacement_from
    assert by_name["F3"].displacement is None and "NO offset" in by_name["F3"].displacement_from
    assert all(f.dip is None and "no dip range" in f.dip_from for f in spread.faults)
    assert sorted(spread.fixed()) == ["F2", "F3"]
    words = " ".join(d["choice"] for d in spread.decisions)
    assert "F2: displacement held fixed" in words and "F3: dip held fixed" in words
    assert all({"choice", "alternatives", "reason", "effect"} <= set(d) for d in spread.decisions)


def test_the_users_ranges_are_logged_as_theirs_and_checked(data):
    spread = ensemble.plan(data, displacement_ranges={"F3": (0, 10)}, dip_ranges={"F1": (55, 65)},
                           contact_tolerance=2.0)
    by_name = {f.name: f for f in spread.faults}
    assert by_name["F3"].displacement_from == "the user's range"
    assert by_name["F1"].dip == (55.0, 65.0) and by_name["F1"].measured_dip is not None
    assert spread.contact_tolerance == 2.0
    assert any("the user stated" in d["reason"] for d in spread.decisions)
    with pytest.raises(build.ModelInputError, match="F9"):
        ensemble.plan(data, displacement_ranges={"F9": (1, 2)})
    with pytest.raises(build.ModelInputError, match="0 to 90"):
        ensemble.plan(data, dip_ranges={"F1": (60, 95)})
    with pytest.raises(build.ModelInputError, match="low not above high"):
        ensemble.plan(data, displacement_ranges={"F1": (50, 30)})
    with pytest.raises(build.ModelInputError, match="contact_tolerance"):
        ensemble.plan(data, contact_tolerance=-1)


def test_a_range_with_no_width_is_held_fixed_and_cannot_make_an_ensemble(data, answer):
    # Review 2026-12-13, finding 7.
    with pytest.raises(build.ModelInputError, match="Nothing can vary"):
        ensemble.plan(data, displacement_ranges={"F1": (40, 40)}, dip_ranges={"F2": (60, 60)})
    spread = ensemble.plan(_with_ranges(answer, {"F1": (40.0, 40.0)}), displacement_ranges={"F2": (15, 35)})
    f1 = {f.name: f for f in spread.faults}["F1"]
    assert f1.displacement is None and "has no width" in f1.displacement_from


# --------------------------------------------------------------------------- #
# One realisation                                                               #
# --------------------------------------------------------------------------- #
def test_draws_stay_in_range_the_logged_data_are_untouched_and_a_seed_repeats(data):
    spread = ensemble.plan(data, displacement_ranges={"F1": (30, 50)}, dip_ranges={"F1": (50, 52)},
                           contact_tolerance=3.0)
    before = {k: v.copy() for k, v in data.tables.items()}
    copy_a, sampled_a, draws_a = ensemble.realise(data, spread, np.random.default_rng(11))
    _copy_b, sampled_b, draws_b = ensemble.realise(data, spread, np.random.default_rng(11))
    assert draws_a == draws_b and sampled_a == sampled_b
    for name, table in before.items():
        pd.testing.assert_frame_equal(table, data.tables[name])            # the logged data never move
    assert 30 <= sampled_a["F1"]["value"] <= 50
    dip = next(d["value"] for d in draws_a if d["what"] == "F1 dip")
    normals, _ = ensemble.fault_normals(copy_a, "F1")
    assert ensemble.mean_dip(normals) == pytest.approx(dip, abs=0.5)
    moved = copy_a.tables["contacts"][["X", "Y", "Z"]].to_numpy() - data.tables["contacts"][["X", "Y", "Z"]].to_numpy()
    assert np.nanmax(np.linalg.norm(moved, axis=1)) <= 3.0 + 1e-6
    assert np.nanmax(np.linalg.norm(moved, axis=1)) > 0


def test_a_displacement_drawn_from_a_range_is_said_to_be_sampled(data):
    loc, ori, props, faults = build.fault_tables(
        data, sampled={"F3": {"value": 7.5, "low": 0, "high": 10, "from": "the user's range"}})
    f3 = {f.name: f for f in faults}["F3"]
    assert f3.used == 7.5 and f3.source == "sampled from the user's range 0 to 10"
    assert "F3" in props.index


# --------------------------------------------------------------------------- #
# The run, on a toy engine                                                     #
# --------------------------------------------------------------------------- #
class _Toy:
    """Three flat units whose lower contact sits where the sampled offset puts it."""

    def __init__(self, offset):
        self.offset = offset
        self.peak_memory_mb = 1.0


def _toy_builder(data, order, *, box, padding, nelements, sampled, **options):
    value = sampled["F1"]["value"] if "F1" in sampled else 0.0
    return _Toy(value)


def _toy_labeller(model, cell):
    shape = (6, 5, 10)
    labels = np.zeros(shape, dtype=np.int16)
    k = np.arange(shape[2])
    contact = 3 + int(model.offset // 10)              # 30..50 -> index 6..8
    labels[:, :, k < contact] = 2
    labels[:, :, (k >= contact) & (k < 9)] = 1
    labels[:, :, k >= 9] = ABOVE_GROUND
    labels[:, :, 0] = 2
    return Grid(origin=np.array([5.0, 5.0, 5.0]), cell=10.0, shape=shape, labels=labels, names=["A", "B", "C"])


def _toy_checker(model, grid, data):
    return [{"name": "contacts_right_side", "pass": True, "detail": "9 of 10 logged contacts (90%) ..."},
            {"name": "volume_partition", "pass": True, "detail": "ok"}]


@pytest.fixture(scope="module")
def toy(answer):
    data = _with_ranges(answer, {"F1": (30.0, 50.0)})
    spread = ensemble.plan(data)
    return data, ensemble.run(data, ["A", "B", "C"], spread, n=12, seed=5, nelements=1000, cell=10.0,
                              builder=_toy_builder, labeller=_toy_labeller, checker=_toy_checker)


def test_probabilities_partition_each_cell_and_entropy_is_zero_where_all_agree(toy):
    _data, result = toy
    assert len(result.built) == 12 and not result.failed
    total = sum(np.nan_to_num(p) for p in result.probability.values())
    below = np.isfinite(result.entropy)
    assert np.allclose(total[below], 1.0)
    assert np.all(np.isnan(result.entropy[:, :, 9]))                    # above the ground: no block
    assert np.all(result.entropy[:, :, 0] == 0) and np.all(result.probability["C"][:, :, 0] == 1)
    assert 0 < np.nanmax(result.entropy) <= 1
    assert set(np.unique(result.most_likely)) <= {-1, 1, 2}


def test_a_seed_gives_the_same_ensemble_again(toy):
    data, result = toy
    again = ensemble.run(data, ["A", "B", "C"], result.spread, n=12, seed=5, nelements=1000, cell=10.0,
                         builder=_toy_builder, labeller=_toy_labeller, checker=_toy_checker)
    assert np.array_equal(again.labels, result.labels)
    assert [r.seed for r in again.realisations] == [r.seed for r in result.realisations]


def test_a_realisation_that_fails_is_kept_and_reported(answer):
    data = _with_ranges(answer, {"F1": (30.0, 50.0)})
    calls = []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("solver did not converge")
        return _toy_builder(*args, **kwargs)
    result = ensemble.run(data, ["A", "B", "C"], ensemble.plan(data), n=4, seed=1, nelements=1000, cell=10.0,
                          builder=flaky, labeller=_toy_labeller, checker=_toy_checker)
    assert len(result.built) == 3 and result.failed[0].error.startswith("RuntimeError")
    checks = {c["name"]: c for c in ensemble.summary_checks(result)}
    assert checks["realisations_built"]["pass"] is False and "3 of 4" in checks["realisations_built"]["detail"]
    with pytest.raises(build.ModelInputError, match="2 to 200"):
        ensemble.run(data, ["A"], ensemble.plan(data), n=1, builder=flaky)


def test_shells_nest_and_file_as_one_object_per_unit_with_p50_drawn(toy):
    _data, result = toy
    shells = ensemble.shells(result)
    outputs = filing.ensemble_outputs(shells, result.order)
    b = outputs["B"]
    assert b["layer_name"] == "B (ensemble)" and b["default_member"] in [m["name"] for m in b["members"]]
    assert "P50" in next(m for m in b["members"] if m["name"] == b["default_member"])["levels"]
    volumes = {lvl: m["volume"] for m in b["members"] for lvl in m["levels"]}
    assert volumes["P90"] <= volumes["P50"] <= volumes["P10"]
    assert len({m["sha256"] for m in b["members"]}) == len(b["members"])   # one file per member
    assert all(m["glb"][:4] == b"glTF" for m in b["members"])
    checks = {c["name"]: c for c in ensemble.summary_checks(result, outputs)}
    assert checks["probabilities_sum_to_one"]["pass"]
    assert checks["sampled_within_stated_ranges"]["pass"]
    detail = checks["sampled_within_stated_ranges"]["detail"]
    assert "Held fixed in every realisation" in detail and "F2" in detail and "F3" in detail  # held fixed, said
    assert checks["contacts_right_side_per_realisation"]["detail"].startswith("logged contacts on the right side")


def test_a_unit_every_realisation_agrees_on_files_one_mesh_and_says_so():
    solid = {"vertices": np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float),
             "faces": np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]), "volume": 1 / 6, "closed": True}
    outputs = filing.ensemble_outputs({"A": {"members": {"P90": solid, "P50": solid, "P10": solid}, "notes": []}},
                                      ["A"])
    assert outputs["A"]["members"] == [] and outputs["A"]["member_names"] == ["P90 = P50 = P10"]
    assert any("no spread" in n for n in outputs["A"]["notes"])
    partial = filing.ensemble_outputs({"A": {"members": {"P10": solid}, "notes": ["P90: none", "P50: none"]}},
                                      ["A"])
    assert not any("no spread" in n for n in partial["A"]["notes"])
    assert any("only P10" in n for n in partial["A"]["notes"])


def test_the_block_table_is_in_the_base_system_with_probability_columns(toy):
    _data, result = toy
    frame = {"origin": [612000.0, 4985000.0], "rotation_degrees": 0.0, "base_epsg": 32611}
    table, options = ensemble.block_table(result, frame)
    assert options == {"crs_epsg": 32611}
    assert {"xc", "yc", "zc", "dx", "dy", "dz", "prob_a", "prob_b", "prob_c", "entropy", "most_likely"} <= set(table)
    assert table["xc"].min() == pytest.approx(612005.0) and table["yc"].min() == pytest.approx(4985005.0)
    probs = table[["prob_a", "prob_b", "prob_c", "entropy"]].to_numpy()
    assert np.all((probs >= 0) & (probs <= 1))
    assert len(table) == int(np.isfinite(result.entropy).sum())
    turned, options = ensemble.block_table(result, {**frame, "rotation_degrees": 30.0})
    assert options["rotation"]["azimuth"] == pytest.approx(-30.0)
    r = math.radians(30)
    x, y = 5.0, 5.0
    assert turned["xc"].iloc[0] == pytest.approx(612000 + x * math.cos(r) - y * math.sin(r))
    assert ensemble.block_table(result, {"rotation_degrees": 0})[0] is None


def test_the_run_files_are_parquet_with_every_realisation_and_draw(toy):
    _data, result = toy
    files = ensemble.run_files(result)
    labels = pq.read_table(io.BytesIO(files["realisations.parquet"])).to_pandas()
    assert [c for c in labels if c.startswith("r")] == [f"r{i:03d}" for i in range(12)]
    draws = pq.read_table(io.BytesIO(files["realisation_draws.parquet"])).to_pandas()
    assert "seconds" not in draws and "peak_memory_mb" not in draws        # review finding 5: deterministic bytes
    assert ensemble.run_files(result) == files
    assert set(draws["what"]) >= {"F1 displacement", "check contacts_right_side"}
    assert draws[draws["what"] == "F1 displacement"]["value"].between(30, 50).all()


# --------------------------------------------------------------------------- #
# Filing                                                                        #
# --------------------------------------------------------------------------- #
class _Result:
    def __init__(self, ok=True, rows=None, refused=None, body=None, id=None):
        self.ok, self.rows, self.refused, self.write_id, self.body, self.id = ok, rows or [], refused or [], 9, \
            body or {}, id


class _Client:
    def __init__(self, proposed=False):
        self.writes, self.next_id, self.proposed = [], 100, proposed

    def upload_project_file(self, path, project, category, dry_run=False):
        if dry_run:
            return _Result()
        self.next_id += 1
        return _Result(id=self.next_id)

    def write(self, model, rows, intent, project=None, dry_run=False, idempotency_key=None):
        if not dry_run:
            self.writes.append((model, intent, copy.deepcopy(rows[0])))
        warnings = [{"code": "version_proposed"}] if self.proposed and intent == "update" and not dry_run else []
        return _Result(rows=[{"status": "updated" if intent == "update" else "created", "id": 7,
                              "warnings": warnings}])


def _member_output(tmp_path):
    members = []
    for name, data in (("P90", b"glTF-a"), ("P50", b"glTF-b"), ("P10", b"glTF-c")):
        (tmp_path / f"u_{name}.glb").write_bytes(data)
        members.append({"name": name, "levels": [name], "file": f"u_{name}.glb", "glb": data,
                        "sha256": filing.sha256(data), "triangles": 4, "volume": 1.0, "closed": True,
                        "under_caps": True})
    return {"U": {"members": members, "default_member": "P50", "sha256": "f" * 64, "layer_name": "U (ensemble)"}}


def test_a_new_ensemble_is_created_as_one_object_with_its_members(tmp_path, data):
    outputs = _member_output(tmp_path)
    manifest = {"outputs": [{"role": "mesh", "file": "u_P50.glb"}, {"role": "member", "file": "u_P90.glb"},
                            {"role": "member", "file": "u_P10.glb"}]}
    gx = _Client()
    plan = {"U": {"name": "U (ensemble)", "layer": None, "ambiguous": []}}
    result = filing.file(gx, 1, str(tmp_path), outputs, {"U": manifest}, recipe_name="r.py", recipe_text="x",
                         log_text="", method="m", token="t", plan=plan)
    assert result["filed"]
    model, intent, record = gx.writes[0]
    assert (model, intent) == ("MeshLayer", "create")
    assert [m["name"] for m in record["members"]] == ["P90", "P50", "P10"] and record["default_member"] == "P50"
    assert record["project_file"] == next(m["project_file"] for m in record["members"] if m["name"] == "P50")
    ids = {m["name"]: m["project_file"] for m in record["members"]}
    listed = {o["file"]: o.get("project_file") for o in record["run"]["manifest"]["outputs"] if o["role"] == "member"}
    assert listed == {"u_P90.glb": ids["P90"], "u_P10.glb": ids["P10"]}


def test_a_rebuild_is_the_next_version_and_a_proposed_one_is_reported(tmp_path):
    outputs = _member_output(tmp_path)
    manifest = {"outputs": []}
    gx = _Client(proposed=True)
    plan = {"U": {"name": "U (ensemble)", "layer": 42, "ambiguous": []}}
    result = filing.file(gx, 1, str(tmp_path), outputs, {"U": manifest}, recipe_name="r.py", recipe_text="x",
                         log_text="", method="m", token="t", plan=plan)
    _model, intent, record = gx.writes[0]
    assert intent == "update" and record["id"] == 42 and "project_file" not in record
    assert len(record["members"]) == 3 and record["run"]["manifest"]["replaces"] == 42
    assert result["layers"]["U"]["proposed"] is True


def test_the_manifest_names_the_default_member_as_the_mesh(tmp_path, data):
    from types import SimpleNamespace
    model = SimpleNamespace(faults=[], decisions=[], order=["U", "V"], contacts_used=[], orientations_used=0,
                            sides={})
    output = _member_output(tmp_path)["U"]
    choice = {"choice": "LoopStructural FDI", "alternatives": ["gstlearn"], "reason": "faults"}
    manifest = filing.manifest(model=model, data=data, unit="KLS", output=output, checks=[], snapshots=[],
                               recipe_name="ensemble.py", recipe_text="x", parameters={}, env={}, made_by="t",
                               engine_choice=choice,
                               extra_outputs=[{"role": "table", "file": "realisations.parquet", "sha256": "0" * 64}])
    roles = [(o["role"], o["file"]) for o in manifest["outputs"]]
    assert roles[0] == ("mesh", "u_P50.glb")
    assert ("member", "u_P90.glb") in roles and ("table", "realisations.parquet") in roles
    assert manifest["title"] == "U (ensemble)"


def test_a_proposed_rebuild_is_an_outcome_not_a_stop(tmp_path):
    # Review 2026-12-13, finding 2: the dry run of a governed rebuild warns version_proposed.
    class Proposing(_Client):
        def write(self, model, rows, intent, project=None, dry_run=False, idempotency_key=None):
            if not dry_run:
                self.writes.append((model, intent, copy.deepcopy(rows[0])))
            return _Result(rows=[{"status": "updated", "id": 7, "warnings": [{"code": "version_proposed"}]}])
    outputs = _member_output(tmp_path)
    gx = Proposing()
    result = filing.file(gx, 1, str(tmp_path), outputs, {"U": {"outputs": []}}, recipe_name="r.py", recipe_text="x",
                         log_text="", method="m", token="t", plan={"U": {"name": "U (ensemble)", "layer": 42,
                                                                         "ambiguous": []}})
    assert result["filed"] is True and result["layers"]["U"]["proposed"] is True
    path = tmp_path / "p.parquet"
    path.write_bytes(b"PAR1")
    blocks = filing.file_block_model(gx, 1, str(path), {"outputs": []}, plan={"name": "P", "layer": 3,
                                                                                 "ambiguous": []},
                                     method="m", read_options={}, recipe_name="r", recipe_text="x", log_text="",
                                     token="t")
    assert blocks["filed"] is True and blocks["proposed"] is True


def test_units_whose_names_slug_alike_keep_apart_files():
    solid = {"vertices": np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float),
             "faces": np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]), "volume": 1 / 6, "closed": True}
    shells = {u: {"members": {"P50": solid}, "notes": []} for u in ("A-1", "A 1")}
    outputs = filing.ensemble_outputs(shells, ["A-1", "A 1"])
    assert outputs["A-1"]["file"] != outputs["A 1"]["file"]


def test_the_block_model_is_dry_run_then_filed_with_its_run(tmp_path):
    path = tmp_path / "probability.parquet"
    path.write_bytes(b"PAR1")
    gx = _Client()
    manifest = {"outputs": [{"role": "block_model", "file": "probability.parquet", "sha256": "0" * 64}]}
    result = filing.file_block_model(gx, 1, str(path), manifest, plan={"name": "P", "layer": None, "ambiguous": []},
                                     method="m", read_options={"crs_epsg": 32611}, recipe_name="r", recipe_text="x",
                                     log_text="", token="t")
    assert result["filed"]
    model, intent, record = gx.writes[0]
    assert (model, intent) == ("BlockModel", "create") and record["crs_epsg"] == 32611
    assert record["run"]["manifest"]["outputs"][0]["project_file"] == record["project_file"]
    refused = filing.file_block_model(gx, 1, str(path), manifest, plan={"name": "P", "layer": None,
                                                                        "ambiguous": [3, 4]},
                                      method="m", read_options={}, recipe_name="r", recipe_text="x", log_text="",
                                      token="t")
    assert refused["filed"] is False
