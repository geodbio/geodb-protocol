"""Measure geodb-implicit 0.2.0 ensembles on the SIMULATED Kestrel set for
ENGINES.md "Geometric ensembles": time and memory per realisation.

Usage: python measure_ensemble.py <tests/data dir> <n> <nelements> <cell> <out.json>
"""
import gzip
import json
import os
import resource
import sys
import time

ORDER = ["KSL", "KSS", "KLS", "KSH", "KCG", "BSM"]


def main(data_dir, n, nelements, cell, out):
    from geodb_implicit import ensemble, filing, inputs
    with gzip.open(os.path.join(data_dir, "kestrel_inputs.json.gz"), "rt", encoding="utf-8") as fh:
        answer = json.load(fh)
    data = inputs.from_answer(answer, {"project": 7716, "family": "lithology", "set": "Core logging"},
                              pulled_at="2026-12-12T00:00:00Z")
    spread = ensemble.plan(data, displacement_ranges={"F1": (30, 50), "F2": (15, 35)})
    started = time.perf_counter()
    result = ensemble.run(data, ORDER, spread, n=n, seed=11, nelements=nelements, cell=cell)
    run_s = time.perf_counter() - started
    t0 = time.perf_counter()
    shells = ensemble.shells(result)
    outputs = filing.ensemble_outputs(shells, result.order)
    table, _options = ensemble.block_table(result, data.frame)
    post_s = time.perf_counter() - t0
    rows = [{"index": r.index, "seconds": round(r.seconds, 1), "peak_memory_mb": round(r.peak_memory_mb, 1),
             "error": r.error} for r in result.realisations]
    report = {"n": n, "nelements": nelements, "cell": cell, "run_seconds": round(run_s, 1),
              "aggregate_shells_table_seconds": round(post_s, 1),
              "max_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
              "cells": int(result.labels.shape[1]) if result.labels.ndim > 1 else None,
              "built": len(result.built), "failed": len(result.failed), "realisations": rows,
              "outputs": sorted(outputs), "table_rows": len(table),
              "load": os.getloadavg()}
    with open(out, "w") as fh:
        json.dump(report, fh, indent=1, default=str)
    print(json.dumps(report, indent=1, default=str))


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4]), sys.argv[5])
