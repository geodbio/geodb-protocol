"""0.2.1 (workspace-22 ruling, 2026-12-21): the fault-trace misfit check PASSES
only when, per fault, median <= max(2.5 m, 0.1 cell), 90th pct <= max(5 m,
0.3 cell) and max <= max(10 m, 0.5 cell), in the grid's length unit; the result
states the three tolerances and every fault's median / 90th pct / max, names the
faults over, and lists each failing fault's WORST points (which input, how far)
so a person can tell a bad model from a bad input. A failing fault is filed only
with the person's stated reason (fault_fit_gate -> a decisions entry).

The distances are stood in (the measured numbers of the Kestrel cases, cell
30.2 m): the logic runs in milliseconds, without the engine."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from geodb_implicit import checks

CELL = 30.2


def _setup(monkeypatch, per_fault, unit="m"):
    rows, distances = [], {}
    for name, values in per_fault.items():
        distances[name] = np.asarray(values, dtype=float)
        for i, _v in enumerate(values):
            if i % 2:
                rows.append({"X": 0.0, "Y": 0.0, "Z": 0.0, "fault_name": name, "source": "drill_structure",
                             "id": 1000 + i, "hole": f"KF-{i:03d}", "depth": 10.0 * i})
            else:
                rows.append({"X": 0.0, "Y": 0.0, "Z": 0.0, "fault_name": name, "source": "trace", "id": 77,
                             "point": i})
    table = pd.DataFrame(rows)
    data = SimpleNamespace(table=lambda name: table if name == "fault_locations" else pd.DataFrame(),
                           length_unit="feet" if unit == "ft" else "metres")
    model = SimpleNamespace(faults=[SimpleNamespace(name=n) for n in per_fault],
                            box=(np.zeros(3), np.full(3, CELL * 10)), nelements=1000)

    def fake_distance(_model, name, points):
        return distances[name][:len(points)]
    monkeypatch.setattr(checks, "fault_distance", fake_distance)
    return model, data


def _spread(median, p90, top, n=40):
    """n distances with this median, 90th percentile and max."""
    low = np.linspace(0, median, n // 2)
    high = np.linspace(median, p90, int(n * 0.4))
    tail = np.linspace(p90, top, n - len(low) - len(high))
    return np.concatenate([low, high, tail])


def test_the_correct_kestrel_model_passes(monkeypatch):
    model, data = _setup(monkeypatch, {"F1": _spread(0.86, 2.18, 3.46), "F2": _spread(0.48, 2.11, 3.59),
                                       "F3": _spread(0.68, 1.45, 2.74)})
    check, table = checks.fault_trace_misfit(model, data)
    assert check["pass"], check["detail"]
    assert "3.0" in check["detail"] and "9.1" in check["detail"] and "15.1" in check["detail"]
    assert not [t for t in table if t.get("over")]


def test_the_mis_oriented_model_of_drive_7_fails_and_names_the_faults(monkeypatch):
    model, data = _setup(monkeypatch, {"F1": _spread(6.26, 21.72, 48.88), "F2": _spread(4.43, 13.05, 64.53),
                                       "F3": _spread(0.79, 2.55, 2.87)})
    check, table = checks.fault_trace_misfit(model, data)
    assert not check["pass"]
    over = sorted(t["fault"] for t in table if t.get("over"))
    assert over == ["F1", "F2"]
    assert "over tolerance: F1, F2" in check["detail"]
    f1 = next(t for t in table if t["fault"] == "F1")
    assert f1["worst"][0]["distance"] == pytest.approx(48.88, abs=0.01)


def test_one_bad_input_point_fails_and_is_named(monkeypatch):
    good = list(_spread(0.86, 2.18, 3.46))
    good[-3] = 25.0                                      # index 37 (odd): a logged intercept
    model, data = _setup(monkeypatch, {"F1": good})
    check, table = checks.fault_trace_misfit(model, data)
    assert not check["pass"]
    worst = table[0]["worst"][0]
    assert worst["distance"] == pytest.approx(25.0)
    assert worst["source"] == "drill_structure" and worst["hole"] and worst["depth"] is not None
    assert worst["hole"] in check["detail"]


def test_a_feet_grid_reads_the_metre_floors_in_feet(monkeypatch):
    model, data = _setup(monkeypatch, {"F1": _spread(0.5, 1.0, 2.0)}, unit="ft")
    model.box = (np.zeros(3), np.full(3, 10.0))          # a tiny cell: the floors decide
    check, _table = checks.fault_trace_misfit(model, data)
    assert "8.2" in check["detail"] and "16.4" in check["detail"] and "32.8" in check["detail"]


def test_a_failing_fault_files_only_with_the_persons_reason(monkeypatch):
    model, data = _setup(monkeypatch, {"F1": _spread(6.26, 21.72, 48.88), "F3": _spread(0.79, 2.55, 2.87)})
    _check, table = checks.fault_trace_misfit(model, data)
    gate = checks.fault_fit_gate(table, {})
    assert gate["undecided"] == ["F1"] and gate["decisions"] == []
    assert gate["worst"]["F1"]
    gate = checks.fault_fit_gate(table, {"F1": "  "})           # a blank reason is no reason
    assert gate["undecided"] == ["F1"]
    gate = checks.fault_fit_gate(table, {"F1": "The mapped trace is a 1990s sketch; the drilling is right."})
    assert gate["undecided"] == []
    entry = gate["decisions"][0]
    assert set(entry) <= {"choice", "alternatives", "reason", "effect"}
    assert "F1" in entry["choice"]
    assert entry["reason"] == "Reason given by the person: The mapped trace is a 1990s sketch; the drilling is right."
    assert "48.88" in entry["effect"]


def test_the_ensemble_reports_the_fit_of_every_realisation_and_gates_on_the_worst():
    from geodb_implicit import ensemble

    def realisation(index, f1_max):
        table = [{"fault": "F1", "points": 40, "measured": 40, "median": 0.8, "p90": 2.0, "max": f1_max,
                  "over": ["max"] if f1_max > 15.1 else [],
                  **({"worst": [{"source": "trace", "trace": 77, "point": 3, "distance": f1_max}]}
                     if f1_max > 15.1 else {})}]
        check = {"name": "fault_trace_misfit", "pass": f1_max <= 15.1, "detail": "...", "fit_table": table}
        return SimpleNamespace(index=index, checks=[check])
    result = SimpleNamespace(built=[realisation(0, 3.0), realisation(1, 25.0), realisation(2, 4.0)])
    check, table = ensemble.fit_summary(result)
    assert check["name"] == "fault_trace_misfit_every_realisation"
    assert not check["pass"] and "1 of 3" in check["detail"] and "F1" in check["detail"]
    assert table[0]["max"] == 25.0 and table[0]["over"] == ["max"]
    assert checks.fault_fit_gate(table, {})["undecided"] == ["F1"]
    ok, _ = ensemble.fit_summary(SimpleNamespace(built=[realisation(0, 3.0)]))
    assert ok["pass"]
