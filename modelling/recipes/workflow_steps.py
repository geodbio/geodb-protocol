#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "numpy==2.2.5",
# ]
# ///
"""Reference helper: the STEPS of a resource workflow, filed one by one so a
person can review each (geoDB report workflow, 2026-12-20).

A LIBRARY: download it beside your own scripts and import its functions.
Each turns numbers you already computed into the ``results`` geoDB draws and
the manifest it files; none of them estimates anything. Tested on synthetic
data with known answers in geoDB's own test suite.

    upstream(...)            an ``inputs`` entry naming an upstream step (a model run or a 3D object)
    composite_results(...)   the compositing summary table
    cell_curve(...)          the declustered mean for each cell size (cell declustering)
    top_cut_results(...)     the grade histogram, the cap and how much metal it removed
    swath(...)               one axis of a swath plot (estimate vs samples per slice)
    grade_tonnage(...)       tonnes and mean grade above each cutoff
    global_means(...)        the global mean of each population
    step_manifest(...)       the manifest of one step, its ``results`` included

The chain: file the composites first, then each later step names the steps it
used with ``upstream(...)`` (``run`` = the model run's id, ``layer`` = the 3D
object's id, the estimate's block model) and their served
``manifest_sha256``. geoDB records the version of each it was built on and
shows the step Stale when one of them gets a new version.

Conventions: lengths in the project local grid's unit; grades in the units you
state; ``weights`` are declustering weights (any positive scale).
"""
from __future__ import annotations

import hashlib
import math

import numpy as np

RECIPE_VERSION = '1.0'
STEP_KINDS = ('composite', 'decluster', 'top_cut', 'domain', 'anisotropy_field', 'neighbourhood', 'variogram',
              'validation', 'estimate_report')


def _r(value, digits=6):
    value = float(value)
    return round(value, digits) if math.isfinite(value) else None


def upstream(what, *, run=None, layer=None, manifest_sha256=None):
    """One ``inputs`` entry naming an upstream step: a model run (``run``) or
    a 3D object (``layer``), with the ``manifest_sha256`` geoDB served for it."""
    if (run is None) == (layer is None):
        raise ValueError('name one upstream step: run= or layer=')
    item = {'what': str(what), 'read': 'model-runs/' if run is not None else 'block-models/'}
    item['run' if run is not None else 'layer'] = int(run if run is not None else layer)
    if manifest_sha256:
        item['fingerprint'] = str(manifest_sha256)
    return item


def composite_results(samples_in, composites_out, length, *, residual_rule=''):
    """The compositing step's ``results``: one summary table."""
    row = [int(samples_in), int(composites_out), _r(length)]
    columns = ['Samples in', 'Composites out', 'Length']
    if residual_rule:
        columns.append('Residuals')
        row.append(str(residual_rule)[:200])
    return {'tables': [{'title': 'Compositing', 'columns': columns, 'rows': [row]}]}


def cell_weights(points, size):
    """Cell declustering weights for one cell size (one origin): each sample
    weighs 1 / the number of samples in its cell, scaled to a mean of 1."""
    points = np.asarray(points, dtype=float)
    keys = np.floor((points - points.min(axis=0)) / float(size)).astype(np.int64)
    _unique, inverse, counts = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
    weights = 1.0 / counts[inverse.ravel()]
    return weights * (len(weights) / weights.sum())


def cell_curve(points, values, sizes, *, chosen=None, units=''):
    """The declustering step's ``results``: the declustered mean for each cell
    size, and the size used (``chosen``; default: the one giving the lowest
    mean, the usual choice when the high grades are the clustered ones)."""
    values = np.asarray(values, dtype=float)
    means = [float(np.average(values, weights=cell_weights(points, s))) for s in sizes]
    if chosen is None:
        chosen = sizes[int(np.argmin(means))]
    return {'cell_curve': {'cells': [_r(s) for s in sizes], 'means': [_r(m) for m in means], 'chosen': _r(chosen),
                           **({'units': units} if units else {})}}


def top_cut_results(values, cap, *, weights=None, bins=20, log=True, variable='', units=''):
    """The top-cut step's ``results``: the histogram (bins on a log scale by
    default, each bin split into kept and cut), the cap, and a summary table
    (how many were cut, the metal removed, the mean before and after)."""
    values = np.asarray(values, dtype=float)
    weights = np.ones_like(values) if weights is None else np.asarray(weights, dtype=float)
    positive = values[values > 0]
    if log and positive.size:
        low, high = math.log10(positive.min()), math.log10(max(values.max(), cap) * 1.0001)
        edges = np.logspace(low, high, bins + 1)
    else:
        edges = np.linspace(min(values.min(), 0.0), max(values.max(), cap) * 1.0001, bins + 1)
    counts, _ = np.histogram(values, bins=edges)
    capped, _ = np.histogram(values[values > cap], bins=edges)
    cut = values > cap
    before = float(np.average(values, weights=weights))
    after_values = np.minimum(values, cap)
    after = float(np.average(after_values, weights=weights))
    removed = (before - after) / before * 100 if before else 0.0
    return {
        'histogram': {'variable': variable or 'grade', **({'units': units} if units else {}), 'log': bool(log),
                      'edges': [_r(e, 6) for e in edges], 'counts': [int(c) for c in counts],
                      'capped_counts': [int(c) for c in capped]},
        'cap': _r(cap),
        'tables': [{'title': 'Top-cut', 'columns': ['Cap', 'Samples cut', 'Metal removed (%)', 'Mean before',
                                                     'Mean after'],
                    'rows': [[_r(cap), int(cut.sum()), _r(removed, 2), _r(before, 4), _r(after, 4)]]}],
    }


def swath(axis, sample_coords, sample_values, block_coords, block_values, *, width, sample_weights=None,
          estimate_label='Blocks', samples_label='Composites', units=''):
    """One swath of a validation's ``results.swaths``: the mean of the blocks
    and of the (declustered) samples in each slice of ``width`` along
    ``axis`` (easting / northing / elevation), and the samples per slice."""
    sample_coords, block_coords = np.asarray(sample_coords, float), np.asarray(block_coords, float)
    sample_values, block_values = np.asarray(sample_values, float), np.asarray(block_values, float)
    weights = np.ones_like(sample_values) if sample_weights is None else np.asarray(sample_weights, float)
    low = min(sample_coords.min(), block_coords.min())
    high = max(sample_coords.max(), block_coords.max())
    n = max(1, int(math.ceil((high - low) / width)))
    centres, blocks, samples, counts = [], [], [], []
    for k in range(n):
        a, b = low + k * width, low + (k + 1) * width
        s = (sample_coords >= a) & ((sample_coords < b) | (k == n - 1))
        g = (block_coords >= a) & ((block_coords < b) | (k == n - 1))
        centres.append(_r((a + b) / 2, 3))
        samples.append(_r(np.average(sample_values[s], weights=weights[s])) if s.any() else None)
        blocks.append(_r(block_values[g].mean()) if g.any() else None)
        counts.append(int(s.sum()))
    return {'axis': axis, 'slice': _r(width), 'centres': centres, 'counts': counts,
            'series': [{'label': estimate_label, 'values': blocks, 'role': 'estimate'},
                       {'label': samples_label, 'values': samples, 'role': 'samples'}],
            **({'units': units} if units else {})}


def grade_tonnage(grades, tonnes, cutoffs, *, marked=None, cutoff_units='', tonnage_units='', grade_units=''):
    """Tonnes and mean grade above each cutoff (a validation's or an estimate
    report's ``results.grade_tonnage``). ``tonnes``: each block's tonnage."""
    grades, tonnes = np.asarray(grades, float), np.asarray(tonnes, float)
    out_t, out_g = [], []
    for cutoff in cutoffs:
        above = grades >= cutoff
        total = float(tonnes[above].sum())
        out_t.append(_r(total))
        out_g.append(_r(float((grades[above] * tonnes[above]).sum() / total)) if total > 0 else None)
    out = {'cutoffs': [_r(c) for c in cutoffs], 'tonnes': out_t, 'grade': out_g}
    for key, value in (('marked_cutoff', marked), ('cutoff_units', cutoff_units),
                       ('tonnage_units', tonnage_units), ('grade_units', grade_units)):
        if value not in (None, ''):
            out[key] = _r(value) if key == 'marked_cutoff' else value
    return out


def global_means(*populations, units=''):
    """``results.global_means`` from ``(label, mean, role)`` tuples (role:
    samples / estimate / other)."""
    return [{'label': label, 'mean': _r(mean), 'role': role, **({'units': units} if units else {})}
            for label, mean, role in populations]


def step_manifest(kind, *, title, made_by, parameters, inputs, results, disclosure, recipe_text, recipe_file,
                  environment, outputs, checks, caveats, replaces=None):
    """The manifest of ONE workflow step (the model-run contract; geoDB
    refuses one that does not follow it). ``inputs`` holds the pulls and the
    ``upstream(...)`` entries; ``results`` the numbers geoDB draws."""
    if kind not in STEP_KINDS:
        raise ValueError(f'kind is one of {", ".join(STEP_KINDS)}')
    return {
        'manifest_version': 1, 'kind': kind, 'title': title, 'made_by': made_by, 'replaces': replaces,
        'inputs': list(inputs), 'parameters': dict(parameters), 'results': dict(results),
        'recipe': {'file': recipe_file, 'sha256': hashlib.sha256(recipe_text.encode('utf-8')).hexdigest(),
                   'entry': f'uv run {recipe_file} parameters.json'},
        'environment': dict(environment), 'outputs': list(outputs), 'checks': list(checks),
        'disclosure': dict(disclosure), 'caveats': caveats,
    }


__all__ = ['upstream', 'composite_results', 'cell_weights', 'cell_curve', 'top_cut_results', 'swath',
           'grade_tonnage', 'global_means', 'step_manifest', 'STEP_KINDS', 'RECIPE_VERSION']
