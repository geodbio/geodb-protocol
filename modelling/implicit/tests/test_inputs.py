import copy

import pytest

from geodb_implicit import inputs


def test_the_fingerprint_is_the_contracts_rule():
    rows = [{"b": 2, "a": "é"}, {"a": "x", "b": 1}]
    texts = inputs.row_texts(rows, ["a", "b"])
    assert texts == sorted(['{"a":"\\u00e9","b":2}', '{"a":"x","b":1}'])
    assert inputs.fingerprint(rows, ["a", "b"]) == inputs.fingerprint(list(reversed(rows)), ["a", "b"])


def test_a_fold_repeated_on_every_page_is_one_fold_with_its_lines_joined(answer):
    folds = answer["tables"]["folds"]
    assert len(folds) > 1 and len({f["id"] for f in folds}) == 1          # the read repeats it per page
    data = inputs.from_answer(answer, {})
    assert len(data.rows["folds"]) == 1
    ids = [line["id"] for line in data.rows["folds"][0]["lines"]]
    assert len(ids) == len(set(ids)) == len({line["id"] for f in folds for line in f["lines"]})


def test_one_manifest_input_per_table_plus_the_frame(data):
    assert len(data.pulls) == len(inputs.TABLES) + 1
    for item in data.pulls:
        assert {"what", "read", "filters", "fields", "rows", "fingerprint", "pulled_at"} <= set(item)
    assert data.counts()["contacts"] == len(data.table("contacts"))


def test_the_snapshot_gives_back_the_same_data_and_refuses_another(data, tmp_path):
    written = inputs.write_snapshot(data, tmp_path / "snap")
    assert all(name.endswith(".parquet") for _item, name, _blob in written)
    again = inputs.read_snapshot(tmp_path / "snap", check_against=data.pulls)
    assert [p["fingerprint"] for p in again.pulls] == [p["fingerprint"] for p in data.pulls]
    assert again.rows["contacts"] == data.rows["contacts"]                 # the same order: a deterministic re-run
    other = copy.deepcopy(data.pulls)
    other[0]["fingerprint"] = "0" * 64
    with pytest.raises(inputs.SnapshotMismatch):
        inputs.read_snapshot(tmp_path / "snap", check_against=other)
