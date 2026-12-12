# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "LoopStructural==1.12.0",
#     "numpy==2.5.5",
#     "pandas==3.1.2",
#     "scipy==1.18.1",
# ]
# ///
"""Repro: faults first, then a fold frame, then a folded foliation, in ONE
LoopStructural model (ENGINES.md, "Faulted models").

On LoopStructural 1.12.0 this raises numpy ``LinAlgError: Singular matrix``
inside the folded foliation's fold constraints (sample_fold_geometry ->
the frame's coordinate 0 evaluate_gradient -> gradient_from_tetrahedron).
Before it, LoopStructural logs "Not enough constraints for scalar field add
more" (_geological_feature_builder.py:260). Measured 2026-12-12: about 10
CPU minutes on a 4-CPU machine. Re-run it when LoopStructural releases: if it builds, the folded foliation
WITH the faults can be measured against FDI (0.95 on this set).

    uv run folded_faulted_repro.py [path/to/kestrel_inputs.json.gz] [--buffer 0.1]

Data: the SIMULATED Kestrel faulted fold (no customer data), the answer of
geoDB's structural-model-inputs read that the geodb-implicit package's tests
ship: ../implicit/tests/data/kestrel_inputs.json.gz in the published
modelling/ folder. Offline; no key, no geoDB.

Exit 0 and "REPRODUCED" when the error is raised as recorded; exit 1 and
"BUILT" when the model builds (the record in ENGINES.md is then stale).
"""

import gzip
import json
import logging
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT = os.path.join(HERE, "..", "implicit", "tests", "data", "kestrel_inputs.json.gz")
ORDER = ["KSL", "KSS", "KLS", "KSH", "KCG", "BSM"]
# The package's estimates on this set (its decision log); KSL is open upward.
THICKNESS = {"KSL": 68.4, "KSS": 68.0, "KLS": 68.4, "KSH": 68.2, "KCG": 56.3}
# Stated on the project: F1 normal 40 m, F2 reverse 25 m (negative: the
# default slip is down the fault). F3 states none and is left out (no offset).
DISPLACEMENT = {"F1": 40.0, "F2": -25.0}


def tables(path):
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)["tables"]


def contacts(t):
    """Each unit's base (the footwall side of a contact) where the next unit
    of the order lies below it."""
    rows = pd.DataFrame(t["contacts"])
    rows = rows[rows["xyz_status"] == "ok"]
    below = rows[rows["side"] == "hanging_wall"].set_index(["hole", "depth"])["name"].to_dict()
    out = []
    for _, r in rows[rows["side"] == "footwall"].iterrows():
        under = below.get((r["hole"], r["depth"]))
        if under is not None and ORDER.index(under) == ORDER.index(r["name"]) + 1:
            out.append({"X": r["X"], "Y": r["Y"], "Z": r["Z"], "name": r["name"]})
    return pd.DataFrame(out)


def main(argv):
    path = DEFAULT
    buffer = 0.1
    rest = list(argv[1:])
    while rest:
        word = rest.pop(0)
        if word == "--buffer":
            buffer = float(rest.pop(0))
        else:
            path = word
    from LoopStructural import GeologicalModel, __version__ as version
    from LoopStructural.modelling import ProcessInputData
    for name in list(logging.root.manager.loggerDict):
        if name.split(".")[0] in ("LoopStructural", "loop_interpolation", "loop_common"):
            logging.getLogger(name).setLevel(logging.ERROR)

    t = tables(path)
    co = pd.DataFrame(t["contact_orientations"])
    co = co[co["xyz_status"] == "ok"]
    bd = co[co["type_code"] == "BD"][["X", "Y", "Z", "nx", "ny", "nz"]].copy()
    flip = bd["nz"] < 0
    bd.loc[flip, ["nx", "ny", "nz"]] *= -1
    bd["name"] = ORDER[0]
    ap = co[co["type_code"] == "AP"]
    loc = pd.DataFrame(t["fault_locations"])
    loc = loc[loc["fault_name"].isin(DISPLACEMENT)][["X", "Y", "Z", "fault_name"]]
    ori = pd.DataFrame(t["fault_orientations"])
    ori = ori[ori["fault_name"].isin(DISPLACEMENT)][["X", "Y", "Z", "gx", "gy", "gz", "fault_name"]]
    pts = pd.concat([pd.DataFrame(t["contacts"])[["X", "Y", "Z"]], co[["X", "Y", "Z"]], loc[["X", "Y", "Z"]]])
    lo = pts.min().to_numpy(dtype=float)
    hi = pts.max().to_numpy(dtype=float)
    pad = 0.05 * float(np.max(hi - lo))
    lo, hi = lo - pad, hi + pad

    processor = ProcessInputData(
        contacts=contacts(t), contact_orientations=bd, stratigraphic_order=[("supergroup_0", ORDER)],
        thicknesses=THICKNESS, fault_orientations=ori, fault_locations=loc,
        fault_properties=pd.DataFrame({"displacement": list(DISPLACEMENT.values())}, index=list(DISPLACEMENT)),
        fault_edges=None, origin=lo, maximum=hi)
    processor.foliation_properties = {"supergroup_0": {"nelements": 1000}}
    model = GeologicalModel.from_processor(processor)       # 1. the faults (and a small plain foliation)
    # F2 abuts F1, on the side its own points lie.
    f1 = model["F1"]
    f1.builder.up_to_date()
    side = f1[0].evaluate_value(pd.concat([loc, ori])[lambda d: d["fault_name"] == "F2"][["X", "Y", "Z"]]
                                .to_numpy(dtype=float))
    model["F2"].add_abutting_fault(f1, positive=bool(np.nanmean(side >= 0) >= 0.5))

    # 2. the fold frame: axial-plane normals, ONE value point on the hinge
    # (where the bedding turns over across the axial planes), lines up-plunge.
    across = ap[["nx", "ny", "nz"]].to_numpy(dtype=float).mean(axis=0)
    across /= np.linalg.norm(across)
    xyz = bd[["X", "Y", "Z"]].to_numpy(dtype=float)
    lean = np.sign(bd[["nx", "ny", "nz"]].to_numpy(dtype=float) @ across)
    s = xyz @ across
    cut = min(np.unique(s), key=lambda c: min(int(np.sum((s < c) & (lean > 0)) + np.sum((s >= c) & (lean < 0))),
                                              int(np.sum((s < c) & (lean < 0)) + np.sum((s >= c) & (lean > 0)))))
    centre = xyz.mean(axis=0)
    hinge = centre + (cut - centre @ across) * across
    lines = {line["id"]: line for fold in t["folds"] for line in fold.get("lines") or [] if line.get("vector")}
    lines = list(lines.values())
    vec = np.array([line["vector"] for line in lines], dtype=float)
    vec *= np.where(vec[:, 2] < 0, -1.0, 1.0)[:, None]
    lxyz = np.array([[line["X"], line["Y"], line["Z"]] for line in lines], dtype=float)
    strat = processor.data[processor.data["feature_name"] == "supergroup_0"].copy()
    strat["feature_name"] = "folded"
    frame_rows = pd.concat([
        pd.DataFrame({"X": ap["X"], "Y": ap["Y"], "Z": ap["Z"], "gx": ap["nx"], "gy": ap["ny"], "gz": ap["nz"],
                      "coord": 0, "feature_name": "fold_frame"}),
        pd.DataFrame({"X": [hinge[0]], "Y": [hinge[1]], "Z": [hinge[2]], "val": [0.0], "coord": [0],
                      "feature_name": ["fold_frame"]}),
        pd.DataFrame({"X": lxyz[:, 0], "Y": lxyz[:, 1], "Z": lxyz[:, 2], "gx": vec[:, 0], "gy": vec[:, 1],
                      "gz": vec[:, 2], "coord": 1, "feature_name": "fold_frame"}),
        pd.DataFrame({"X": lxyz[:1, 0], "Y": lxyz[:1, 1], "Z": lxyz[:1, 2], "val": 0.0, "coord": 1,
                      "feature_name": "fold_frame"}),
    ], ignore_index=True)
    model.data = pd.concat([model.data, strat, frame_rows], ignore_index=True)
    frame = model.create_and_add_fold_frame("fold_frame", nelements=20_000, buffer=buffer)
    # 3. the folded foliation over the frame, after the faults.
    model.create_and_add_folded_foliation("folded", fold_frame=frame, nelements=20_000, buffer=buffer)
    try:
        model.update()
    except np.linalg.LinAlgError as error:
        sys.stdout.write(f"REPRODUCED: LinAlgError: {error} (LoopStructural {version}, buffer {buffer})\n")
        return 0
    value = model.evaluate_feature_value("folded", xyz)
    sys.stdout.write(f"BUILT: the folded foliation with the faults built (LoopStructural {version}); "
                     f"{int(np.isfinite(value).sum())} of {len(value)} bedding points evaluate. Measure it against "
                     "the truth and update ENGINES.md.\n")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
