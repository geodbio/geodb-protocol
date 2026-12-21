"""geodb-implicit: building blocks for faulted, multi-unit implicit geological
models from geoDB data, run in YOUR sandbox (geoDB runs no compute for an
outside AI; it publishes tested helpers instead).

    from geodb_implicit import inputs, engines, build, partition, checks, filing, folds

    data = inputs.pull(gx, project, family="lithology", set="Core logging")
    choice = engines.pick(data)
    model = build.build(data, ["Top unit", ..., "Basement"])   # the order is the user's
    grid = partition.label_grid(model)
    solids = partition.unit_solids(grid)
    found, tables = checks.run_all(model, grid, data, solids)
    report = folds.fold_report(data, model.box)                 # fold axes and the fold frame
    # filing.prepare(...) dry-runs every write; filing.file(...) files after the user's yes.
    # The reference recipe recipes/faulted_model.py runs all of it end to end.
    spread = ensemble.plan(data)                  # 0.2.0: what varies (stated ranges only) and what is held fixed
    result = ensemble.run(data, [...], spread, n=20, seed=7)   # recipes/ensemble.py files it

Honesty rules the package keeps: a fault whose displacement the project does
not state is modelled as a surface with NO offset and reported as such (a
displacement is used only when stated, or given by the user and logged as
their decision); the checks report the share of logged contacts the model
puts on the right side and list every one it gets wrong, never "honours every
contact".
"""

__version__ = "0.2.1"

from . import (
    build,
    checks,
    engines,
    ensemble,
    filing,
    folds,
    glb,
    inputs,
    partition,
)

__all__ = ["__version__", "build", "checks", "engines", "ensemble", "filing", "folds", "glb", "inputs", "partition"]
