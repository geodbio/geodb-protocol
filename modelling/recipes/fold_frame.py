#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "geodb-implicit==0.2.1",
#     "geodb-client==0.3.14",
#     "LoopStructural==1.12.0",
#     "numpy==2.5.5",
#     "pandas==3.1.2",
#     "scipy==1.18.1",
#     "scikit-image==0.26.0",
#     "pyarrow==26.0.1",
# ]
# ///
"""Reference recipe: a fold from its fold-axis data, as a check of a
structural model, filed as a ``validation`` model run. Built on the
``geodb-implicit`` package.

For a project whose folds are recorded as structural features with fold-axis
lines tied to them (and, where mapped, axial planes):

    pull the project's structural-model inputs
    -> per fold: the axis as measured (the mean of its lines and how tight
       they are), the axis the bedding gives (its pi-axis: the direction the
       bedding normals are perpendicular to) and the angle between them
    -> a LoopStructural fold frame from the fold-axis lines (coordinate 1)
       and the axial planes (coordinate 0), and how far its axis lies from
       the measured lines
    -> with ``"model": true``, the faulted model of ``faulted_model.py``
       (same settings) and two checks of it: the measured lines and the
       frame's axis against the model's bedding (a fold axis lies in the
       folded bedding)
    -> the checks, the decisions and the fold table filed as a validation run

Why a check: geodb-implicit carries the fold through the measured bedding;
the fold-axis data are the independent test of that (ENGINES.md, "Faulted
models"). Re-runnable as written; nothing is written before the user's yes:

    export GEODB_SESSION_KEY=...
    uv run fold_frame.py parameters.json                 # builds, checks, dry runs; prints a token
    uv run fold_frame.py parameters.json --confirm TOKEN # after the user's yes: files the run
    uv run fold_frame.py parameters.json --inputs ./snapshot/   # offline

parameters.json, at least: {"project": 123}; with "model": true also
"order" (the user's stratigraphic order, youngest first).
"""
import csv
import hashlib
import io
import json
import os
import re
import sys

RECIPE_VERSION = '1.2'

DEFAULTS = {
    'project': None,            # the project id (required)
    'family': 'lithology',
    'set': None,
    'units': None,
    'axial_types': ['AP'],      # the type codes of axial planes
    'bedding_types': ['BD'],    # the type codes of bedding
    'model': False,             # also build the faulted model and check it against the fold
    'order': None,              # the user's stratigraphic order (needed with "model": true)
    'thicknesses': None,
    'displacements': None,
    'nelements': None,
    'tolerance_degrees': 10.0,  # an axis within this of another agrees
    'name': None,
    'made_by': None,
    'dry_run': False,
}
LOG = []


def say(line):
    LOG.append(line)
    sys.stderr.write(line + '\n')


def pinned():
    """``{package: version}`` from this file's own pinned header (PEP 723)."""
    import tomllib
    with open(os.path.abspath(__file__), encoding='utf-8') as handle:
        text = handle.read()
    block = re.search(r'(?m)^# /// script\s*$\n((?:^#(?: .*)?$\n)+?)^# ///\s*$', text)
    meta = tomllib.loads(''.join(line[2:] + '\n' for line in block.group(1).splitlines())) if block else {}
    return {dep.partition('==')[0].strip(): dep.partition('==')[2].strip() for dep in meta.get('dependencies', [])}


def environment_check(env):
    wanted = pinned()
    off = {n: (wanted[n], env['packages'].get(n)) for n in wanted if env['packages'].get(n) != wanted[n]}
    return {'name': 'environment_matches_header', 'pass': not off,
            'detail': ('every package is the version the header pins' if not off else
                       'installed versions differ from the header: '
                       + ', '.join(f'{n} {have} (pinned {want})' for n, (want, have) in sorted(off.items()))
                       + '; run it with `uv run` to get the pinned environment')}


def pins_gate(env, options):
    """Before ANY upload: a run whose installed packages are not the header's
    pins is filed only with the user's yes (``--accept-warnings
    run_environment_unpinned``), so the refusal never leaves uploaded files
    behind (cold drive 2026-12-21: a pip venv's pyarrow 27 was refused at
    filing after 30 uploads)."""
    check = environment_check(env)
    if check['pass'] or 'run_environment_unpinned' in options['accept_warnings']:
        return
    raise SystemExit('Nothing uploaded, nothing filed: ' + check['detail'] + '. geoDB files a run made in '
                     'another environment only with the user\'s yes: run it with `uv run` (the pinned '
                     'environment), or tell the user and, after their yes, add --accept-warnings '
                     'run_environment_unpinned.')


def arguments(argv):
    args, options = [], {'inputs': None, 'check_against': None, 'confirm': None, 'accept_warnings': set()}
    rest = list(argv[1:])
    while rest:
        word = rest.pop(0)
        if word in ('--inputs', '--check-against', '--confirm'):
            if not rest:
                raise SystemExit(f'{word} needs a value.')
            options[word[2:].replace('-', '_')] = rest.pop(0)
        elif word == '--accept-warnings':
            if not rest:
                raise SystemExit('--accept-warnings needs the warning codes the user accepted, comma-separated.')
            options['accept_warnings'] = {c.strip() for c in rest.pop(0).split(',') if c.strip()}
        else:
            args.append(word)
    if options['inputs'] and (options['confirm'] or options['accept_warnings']):
        raise SystemExit('An offline re-run (--inputs) files nothing; --confirm is for an online run.')
    return args, options


def client():
    import geodb
    key = os.environ.get('GEODB_SESSION_KEY') or os.environ.get('GEODB_TOKEN')
    if not key:
        raise SystemExit('Set GEODB_SESSION_KEY (or GEODB_TOKEN) in the environment; never write a key here.')
    kwargs = {}
    if os.environ.get('GEODB_BASE_URL'):
        kwargs['base_url'] = os.environ['GEODB_BASE_URL']
    if os.environ.get('GEODB_AUTH_SCHEME'):
        kwargs['auth_scheme'] = os.environ['GEODB_AUTH_SCHEME']
    return geodb.Client(token=key, **kwargs)


def table_csv(rows):
    buffer = io.StringIO()
    fields = sorted({k for row in rows for k in row})
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode('utf-8')


def main(argv):
    from geodb_implicit import build, checks, filing, folds, inputs
    args, options = arguments(argv)
    p = dict(DEFAULTS)
    if args:
        with open(args[0], encoding='utf-8') as handle:
            given = json.load(handle)
        unknown = sorted(set(given) - set(DEFAULTS))
        if unknown:
            raise SystemExit(f'Unknown parameters: {", ".join(unknown)}')
        p.update(given)
    if not p['project']:
        raise SystemExit('Set project in the parameters file.')
    if p['model'] and not p['order']:
        raise SystemExit('"model": true needs the stratigraphic order: ask the user (youngest first).')
    with open(os.path.abspath(__file__), encoding='utf-8') as handle:
        recipe = handle.read()
    recipe_name = os.path.basename(__file__)
    env = filing.environment(pinned())
    offline = options['inputs']
    if offline:
        data = inputs.read_snapshot(offline)
        gx = None
    else:
        gx = client()
        data = inputs.pull(gx, p['project'], family=p['family'], set=p['set'], units=p['units'])
    for item in data.pulls:
        say(f'pull {item["what"]}: {item["rows"]} rows, fingerprint {item["fingerprint"]}')
    if not data.rows.get('folds'):
        raise SystemExit('The project records no fold feature: record the fold and tie its fold-axis lines to it '
                         '(or ask the user which lines are fold axes). Nothing was built.')
    box = build.model_box(data, 0.0)
    pad = 0.05 * float(max(box[1] - box[0]))
    box = (box[0] - pad, box[1] + pad)
    report = folds.fold_report(data, box, axial_types=tuple(p['axial_types']),
                               bedding_types=tuple(p['bedding_types']))
    tol = float(p['tolerance_degrees'])
    found, rows = [], []
    for entry in report:
        row = {k: v for k, v in entry.items() if k != 'frame'}
        rows.append(row)
        name = entry['fold']
        if not entry.get('lines'):
            found.append({'name': f'fold_axis_measured: {name}', 'pass': False,
                          'detail': f'{name}: no fold-axis line is tied to it; nothing to test'})
            continue
        found.append({'name': f'fold_axis_measured: {name}', 'pass': entry['line_spread'] <= tol,
                      'detail': f'{name}: {entry["lines"]} lines, mean axis trend/plunge {entry["measured_axis"]}, '
                                f'median {entry["line_spread"]} degrees from it'})
        if 'axis_vs_pi' in entry:
            found.append({'name': f'fold_axis_vs_bedding: {name}', 'pass': entry['axis_vs_pi'] <= tol,
                          'detail': f'{name}: the bedding\'s pi-axis {entry["pi_axis"]} lies {entry["axis_vs_pi"]} '
                                    f'degrees from the measured axis ({entry["bedding_planes"]} planes; '
                                    f'cylindricity {entry["cylindricity"]})'})
        if entry.get('frame') is not None:
            found.append({'name': f'fold_frame_fit: {name}', 'pass': entry['frame_axis_residual'] <= tol,
                          'detail': f'{name}: the fold frame\'s axis lies a median {entry["frame_axis_residual"]} '
                                    f'degrees from the measured lines ({entry["axial_planes"]} axial planes; '
                                    f'hinge placed at {entry["hinge"]} from the bedding, '
                                    f'{entry["hinge_misplaced"]} bedding planes lean the other way)'})
        else:
            found.append({'name': f'fold_frame_fit: {name}', 'pass': False,
                          'detail': f'{name}: no fold frame: {entry.get("note", "")}'})
    model = None
    if p['model']:
        try:
            model = build.build(data, p['order'], thicknesses=p['thicknesses'], displacements=p['displacements'],
                                bedding_types=tuple(p['bedding_types']), nelements=p['nelements'])
        except build.ModelInputError as error:
            raise SystemExit(f'{error} Nothing was built.') from None
        check, _table = checks.fold_axis(model, data, threshold=tol)
        if check:
            found.append(check)
        check = folds.frame_check(model, report, threshold=tol)
        if check:
            found.append(check)
    found.append(environment_check(env))
    for check in found:
        say(f'check {check["name"]}: {"pass" if check["pass"] else "FAIL"}: {check["detail"]}')

    table = table_csv(rows)
    folder = os.path.join(os.path.dirname(os.path.abspath(offline.rstrip('/'))), 'rerun') if offline else '.'
    os.makedirs(folder, exist_ok=True)
    table_path = os.path.join(folder, 'fold_report.csv')
    with open(table_path, 'wb') as handle:
        handle.write(table)
    snapshots = []
    if not offline:
        # The input snapshot: the audit package's offline re-run reads it (--inputs).
        for item, name, blob in inputs.write_snapshot(data, os.path.join(folder, 'snapshot')):
            snapshots.append({'file': name, 'sha256': hashlib.sha256(blob).hexdigest(),
                              'fingerprint': item['fingerprint']})
    decisions = [
        {'choice': 'the fold-axis lines tied to each fold feature as its measured axis (their principal direction)',
         'alternatives': ['every line of a lineation type, tied or not'],
         'reason': 'a person or an AI tied them to the fold; untied lines stay untied',
         'effect': 'the measured axis and its spread in the checks'},
        {'choice': 'a LoopStructural fold frame from the axial planes (coordinate 0, value 0 at one point on '
                   'the hinge, found where the bedding turns over) and the fold-axis lines pointing up the '
                   'plunge (coordinate 1), used as a check, not to build the units',
         'alternatives': ['build the units with the folded-foliation interpolator over the frame',
                          'value 0 at every axial-plane measurement'],
         'reason': 'the units are carried by the measured bedding with the faults; a folded foliation cannot '
                   'carry the faults\' throw, and axial-plane measurements lie on the limbs, not on the hinge '
                   '(ENGINES.md, "Faulted models")',
         'effect': 'the frame\'s axis is compared with the lines and with the model\'s bedding'},
    ] + ([dict(d) for d in model.decisions] if model else [])
    manifest = {
        'manifest_version': 1,
        'kind': 'validation',
        'title': p['name'] or 'Fold axes against the bedding and the model',
        'made_by': p['made_by'] or f'geoDB reference fold-frame recipe {RECIPE_VERSION} (geodb-implicit)',
        'inputs': [dict(x) for x in data.pulls],
        'parameters': {**p, 'subject': ('the folds of the project and the faulted model of the order '
                                        + ' > '.join(p['order'])) if p['model'] else 'the folds of the project'},
        'recipe': {'file': recipe_name, 'sha256': hashlib.sha256(recipe.encode('utf-8')).hexdigest(),
                   'entry': f'uv run {recipe_name} parameters.json'},
        'environment': env,
        'outputs': [{'file': 'fold_report.csv', 'sha256': hashlib.sha256(table).hexdigest(), 'role': 'table'}],
        'checks': found,
        'disclosure': {
            'domain': 'the folds recorded as structural features, with their tied fold-axis lines',
            'sample_population': '; '.join(f'{r["fold"]}: {r.get("lines", 0)} lines, {r.get("axial_planes", 0)} '
                                           f'axial planes, {r.get("bedding_planes", 0)} bedding planes' for r in rows),
            'compositing': 'none', 'capping': 'none (no grades)', 'metal_removed': 'none (no grades)',
            'declustering': 'none', 'transform': 'none', 'below_detection': 'not applicable',
            'assumptions': ['the fold is cylindrical over the project (one axis)',
                            'the bedding planes belong to the folded sequence'],
            'limitations': ['a check of axes, not a model of the fold\'s shape', 'one axis per fold feature'],
            'decisions': decisions[:50],
        },
        'caveats': 'A check of fold axes and of a structural model against them; not a resource estimate.',
    }
    summary = {'folds': rows, 'checks': found}
    if offline or p['dry_run']:
        sys.stdout.write(json.dumps({**summary, 'filed': False, 'wrote': folder}, indent=2, default=str) + '\n')
        return
    token = hashlib.sha256(json.dumps({'checks': found, 'table': hashlib.sha256(table).hexdigest(), 'p': p},
                                      sort_keys=True, default=str).encode()).hexdigest()[:16]
    if not options['confirm']:
        dry = gx.file_model_run(manifest, recipe, p['project'], recipe_name=recipe_name, log='\n'.join(LOG),
                                dry_run=True)
        sys.stdout.write(json.dumps({**summary, 'filed': False, 'would_write': [
            'project file fold_report.csv (the fold table)', f'{len(snapshots)} input snapshot files (Parquet)',
            'a validation model run with its manifest, recipe and log'],
            'dry_run': dry.body, 'confirm_token': token,
            'next': f'show the user; after their yes: uv run {recipe_name} {args[0] if args else "parameters.json"} '
                    f'--confirm {token}'}, indent=2, default=str) + '\n')
        return
    if options['confirm'] != token:
        raise SystemExit('The result differs from the one shown: run it again without --confirm. Nothing was filed.')
    pins_gate(env, options)
    # Each file uploaded once (uploaded.json keeps the ids, so a retry after a cut-off
    # sends nothing twice); a refused upload stops the run.
    manifest['outputs'][0]['project_file'] = filing.upload_inputs(gx, p['project'], folder, snapshots, table_path,
                                                                  os.path.join(folder, 'uploaded.json'))
    for index, item in enumerate(snapshots):
        manifest['outputs'].append({'file': item['file'], 'sha256': item['sha256'], 'role': 'snapshot',
                                    'input': index, 'fingerprint': item['fingerprint'],
                                    'project_file': item['project_file']})
    checked = gx.file_model_run(manifest, recipe, p['project'], recipe_name=recipe_name, log='\n'.join(LOG),
                                dry_run=True)
    warnings = [w.get('code') for row in checked.rows for w in row.get('warnings') or []]
    if checked.refused or [w for w in warnings if w not in options['accept_warnings']]:
        sys.stdout.write(json.dumps({**summary, 'filed': False, 'refused': checked.refused, 'warnings': warnings},
                                    indent=2, default=str) + '\n')
        return
    result = gx.file_model_run(manifest, recipe, p['project'], recipe_name=recipe_name, log='\n'.join(LOG))
    sys.stdout.write(json.dumps({**summary, 'filed': True, 'run': result.id, 'write_id': result.write_id,
                                 'rows': result.rows}, indent=2, default=str) + '\n')


if __name__ == '__main__':
    main(sys.argv)
