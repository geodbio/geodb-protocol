# geodb-implicit

Building blocks for **faulted, multi-unit implicit geological models** from geoDB
data, on [LoopStructural](https://github.com/Loop3D/LoopStructural). It runs in
**your** sandbox: geoDB computes nothing for an outside AI; it serves the data,
keeps what you file, and publishes tested helpers like this one.

```bash
pip install geodb-implicit          # geodb-client >= 0.3.14, LoopStructural 1.12
```

Where the package index does not have it yet, install it from this repository:

```bash
pip install "git+https://github.com/geodbio/geodb-protocol#subdirectory=modelling/implicit"
```

Apache-2.0. GemPy is not a dependency (it is EUPL-licensed); if you want it,
that is your user's call.

## What it does

```python
import geodb
from geodb_implicit import inputs, engines, build, partition, checks, filing

gx = geodb.Client()                                  # GEODB_SESSION_KEY / GEODB_TOKEN from the environment
data = inputs.pull(gx, project, family="lithology", set="Core logging")
choice = engines.pick(data)                          # the measured ladder of ENGINES.md, as code
model = build.build(data, order=["youngest", "...", "basement"])   # the ORDER IS THE USER'S: ask them
grid = partition.label_grid(model)                   # every cell in exactly one unit
solids = partition.unit_solids(grid)                 # one closed solid per unit
found, tables = checks.run_all(model, grid, data, solids)

# 0.2.0: how sure is it? N realisations within the STATED ranges only
spread = ensemble.plan(data)                         # what varies, what is held fixed, and why
result = ensemble.run(data, order, spread, n=20, seed=7)
shells = ensemble.shells(result)                     # P90 / P50 / P10 solid of each unit
table, read_options = ensemble.block_table(result, data.frame)   # prob_<unit>, entropy, most_likely per block
```

| module | what |
|---|---|
| `inputs` | pulls `structural-model-inputs/` (every page of holes) into pandas tables; one manifest input per table with its fingerprint; writes / reads the Parquet snapshot that lets anyone re-run a model offline |
| `engines` | the engine picker: one unit, no faults and few contacts → potential-field kriging (`recipes/potential_field.py`); several units, any fault or fold → LoopStructural FDI, its support sized by the hole spacing and memory |
| `build` | LoopStructural: the faults first (abutting relations applied on the side each fault's data lie), then the stratigraphy in the user's order; thicknesses measured from whole intercepts unless the user states them; every choice in `model.decisions` |
| `partition` | the model as a partition of the volume, cut at the ground between the collars; one solid per unit |
| `checks` | contacts on the right side per fault block, fault-trace misfit (0.2.1: median, 90th percentile and worst point each within a tolerance; a failing fault names its worst points and files only with the person's stated reason, `fault_fit_gate`), displacement used vs stated, volume partition, the fold axis, the list of every contact the model gets wrong |
| `folds` | the measured fold axis, the bedding's pi-axis, a fold frame from the fold-axis lines and axial planes, and its check against the model |
| `ensemble` | geometric ensembles: fault displacement and dip drawn within each fault's STATED range (or the user's; a stated dip range from 0.2.1), contact positions only within a tolerance the user gives; N realisations from one seed on one box and grid, each checked against the logged data; per-cell probability of each unit, normalised entropy, P90 / P50 / P10 shells, the block table and the realisations as Parquet |
| `filing` | one `MeshLayer` (kind `solid`) per unit with its run (manifest, recipe, log, `decisions`), the snapshot and the wrong-contacts table uploaded once; a new run is the next version of each layer. An ensemble files ONE object per unit whose members are its P90 / P50 / P10 shells (P50 drawn by default) and one `BlockModel` of the per-block probabilities; a rebuild may land as PROPOSED where the project requires approval, and is reported so |

## Honesty rules (kept by the code)

- **A fault the project gives no displacement is modelled as a surface with no
  offset, and reported as such.** A displacement is used only as the project
  states it, or as the user gives it (`displacements=`), which is logged as
  their decision. None is ever made up.
- **Never "honours every contact".** LoopStructural fits contacts by least
  squares. The checks give the share of logged contacts on the right side per
  fault block and list every one the model gets wrong.
- **The stratigraphic order is the user's.** geoDB stores none; the package
  refuses to guess.
- **An ensemble samples only a stated range.** A fault with no range keeps
  its displacement and dip in every realisation, and the run says it is held
  fixed (no spread is invented). The project stores no dip range, so dip
  varies only within a range the user gives. With nothing to vary the
  ensemble refuses rather than file one model N times. P90 / P50 / P10 are
  the cells where a unit lies in at least 90 / 50 / 10 percent of the
  realisations (P90 the smallest, surest shell).
- **Nothing is written before the user's yes.** `filing.prepare` runs the
  server's dry runs; `filing.file` dry-runs each layer write again and stops at
  any refusal or warning the user has not accepted.

## The recipes

`recipes/faulted_model.py` (the whole model, filed), `recipes/ensemble.py`
(the geometric ensemble, filed as one multi-member object per unit plus a
probability block model) and `recipes/fold_frame.py`
(the fold from its fold-axis data, filed as a validation run) in the
geodb-protocol `modelling/` folder use this package. Each one is pinned
(PEP 723) and re-runs offline from its snapshot. `ENGINES.md`, section "Faulted
models", has the measurements.

## Tests

```bash
pip install -e ".[test]" && pytest
```

The tests run on a simulated data set: geoDB's synthetic Kestrel faulted fold,
with six units, three faults and an open plunging anticline. It contains no
customer data.
