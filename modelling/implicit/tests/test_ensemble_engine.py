"""The ensemble on the real engine (LoopStructural), small: three
realisations of the simulated Kestrel set with F1's displacement drawn from a
range, on one box and one grid. Slow (a few builds); the toy-engine tests in
``test_ensemble.py`` pin the rest."""

import numpy as np
from conftest import ORDER

from geodb_implicit import ensemble, filing


def test_three_realisations_on_the_engine(data):
    spread = ensemble.plan(data, displacement_ranges={"F1": (30, 50)})
    result = ensemble.run(data, ORDER, spread, n=3, seed=3, nelements=20_000, cell=40.0)
    assert len(result.built) == 3 and not result.failed
    assert result.labels.shape[0] == 3
    for r in result.built:
        f1 = next(d for d in r.draws if d["what"] == "F1 displacement")
        assert 30 <= f1["value"] <= 50 and r.seconds > 0
        displacement = next(c for c in r.checks if c["name"] == "displacement_used_vs_stated")
        assert displacement["pass"] and "sampled from the user's range" in displacement["detail"]
        assert "F3 NOT STATED" in displacement["detail"]                 # held as a surface, said
    below = np.isfinite(result.entropy)
    total = sum(np.nan_to_num(p) for p in result.probability.values())
    assert np.allclose(total[below], 1.0)
    outputs = filing.ensemble_outputs(ensemble.shells(result), result.order)
    assert outputs and all(o["layer_name"].endswith("(ensemble)") for o in outputs.values())
    checks = {c["name"]: c for c in ensemble.summary_checks(result, outputs)}
    assert checks["realisations_built"]["pass"] and checks["sampled_within_stated_ranges"]["pass"]
    table, options = ensemble.block_table(result, data.frame)
    assert options["crs_epsg"] == 32611 and {f"prob_{u.lower()}" for u in ORDER} <= set(table)
