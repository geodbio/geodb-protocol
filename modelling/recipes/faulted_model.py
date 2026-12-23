#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "geodb-implicit==0.2.1",
#     "geodb-client==0.3.15",
#     "LoopStructural==1.12.0",
#     "numpy==2.5.5",
#     "pandas==3.1.2",
#     "scipy==1.18.1",
#     "scikit-image==0.26.0",
#     "pyarrow==26.0.1",
# ]
# ///
"""Reference recipe: a faulted, multi-unit geological model, one solid per
unit, filed with its run. Built on the ``geodb-implicit`` package
(LoopStructural underneath); every step is one of its building blocks.

For a layered sequence logged down the holes, cut by faults and folded:

    pull the project's structural-model inputs (contacts of one logging set,
         bedding planes, fault traces and intercepts, fault properties and
         relations, fold-axis lines), every page of holes
    -> the engine picker (ENGINES.md as code) says which engine and why
    -> LoopStructural: the faults first (displacement ONLY as the project
       states it or the user gives it; a fault with none is a surface with no
       offset, said so), then the stratigraphy in the user's order
    -> one grid, every cell in exactly one unit (a partition: no overlap, no
       gap), cut at the ground between the collars; one closed solid per unit
    -> the checks: contacts on the right side per fault block, fault-trace
       misfit, displacement used vs stated, the volume partition, the fold
       axis, and the list of every contact the model gets wrong
    -> per unit, one .glb in the project's local grid, Z up -> upload -> a
       MeshLayer (kind solid) with its run; the wrong-contacts table and the
       input snapshot uploaded once and named by every run

It is re-runnable as written: every setting from the parameters, every input
from the API pulls it makes, the key from the environment.

    export GEODB_SESSION_KEY=...        # or GEODB_TOKEN for a key of your own
    uv run faulted_model.py parameters.json

Nothing is written before the user says yes. A run first builds and checks,
keeps what it would file in the working folder, sends the server's DRY RUN
of each upload, prints what would be written, every check and a token, and
stops. Show the user; after their yes run it again with ``--confirm <token>``:
it rebuilds, refuses if the result differs from the one shown, uploads, dry
runs each layer write and files them. If a layer's dry run warns it stops
again; after the user accepts, add ``--accept-warnings <codes>`` (nothing is
uploaded twice). ``"dry_run": true`` builds and checks with nothing sent.

Offline, with no key (an audit package's snapshot):

    uv run faulted_model.py parameters.json --inputs ./snapshot/ [--check-against manifest.json]


A fault whose modelled surface misses its mapped trace points or logged
intercepts beyond tolerance (geodb-implicit 0.2.1: the median, the 90th
percentile and the worst point, each within its own tolerance) stops the
filing: the dry run lists its worst points, so the person can tell a bad model
from a bad input (a hand-mapped trace is often well off the drilling). Fix it
and build again, or file it only with the PERSON's reason for that fault,
asked in plain words and quoted as they said it, in ``fit_accepted``
({"F1": "<their words>"}); it is recorded as a decision, "Reason given by the
person: ...". Never write that reason yourself.
parameters.json, at least: {"project": 123, "order": ["youngest", ..., "basement"]}.
geoDB stores no stratigraphic order: ASK the user for it. Also ``set`` (the
logging set of the units), ``thicknesses`` / ``displacements`` (only what the
user states; a displacement the user gives is logged as their decision),
``bedding_types`` (the feature type codes that are bedding, default BD).
The result is interpolated solids for visualisation, not a resource estimate.
"""
import hashlib
import json
import os
import re
import sys

RECIPE_VERSION = '1.2'

DEFAULTS = {
    'project': None,            # the project id (required)
    'order': None,              # the units, youngest first, the basement last (required: ask the user)
    'family': 'lithology',      # the logging family the units are in
    'set': None,                # its logging set, when the project has several
    'units': None,              # only these units (default: every unit logged)
    'thicknesses': None,        # {unit: true thickness} the user states (default: measured from whole intercepts)
    'displacements': None,      # {fault: displacement} the user states for a fault the project gives none
    'bedding_types': ['BD'],    # the drill-structure type codes that are bedding
    'value_sources': None,      # ["as_logged"] to leave out planes derived from core angles
    'padding': None,            # grid units around the data (default 5% of its extent)
    'nelements': None,          # the interpolation support (default: the engine picker's)
    'cell': None,               # the output grid's cell (default: about 200,000 cells)
    'colours': None,            # {unit: [r, g, b]}
    'fit_accepted': None,         # {fault: reason}: the PERSON's own words for filing a fault whose fit fails (ask them; never the AI's)
    'made_by': None,
    'dry_run': False,
}
SNAPSHOT = 'snapshot'
STATE = 'uploaded.json'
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


def fit_gate(module, fit_table, accepted):
    """The fault-fit gate (geodb-implicit 0.2.1, workspace-22 ruling 2026-12-21): a
    fault whose modelled surface misses its trace points and intercepts beyond
    tolerance is filed only with the PERSON's reason for it (``fit_accepted``:
    asked in plain words, quoted as they said it, NEVER written by the AI on
    its own), recorded as a decision "Reason given by the person: ...".
    ``{undecided, worst, decisions}``, or None on a package without the gate
    (0.2.0: the check is shown, not gated, and the run log says so)."""
    gate = getattr(module, 'fault_fit_gate', None)
    if gate is None:
        say('fault fit gate: not in this geodb-implicit (0.2.1 adds it): the fault check is shown, not gated')
        return None
    return gate(fit_table, accepted or {})


def fit_refusal(gated):
    """The dry run's refusal for faults over tolerance with no reason given."""
    return {'reason_code': 'fault_fit_undecided',
            'detail': ('modelled faults miss their trace points or intercepts beyond tolerance: '
                       + '; '.join(f'{f} (worst: ' + ', '.join(
                           f"{w.get('hole') or ('trace ' + str(w.get('trace')) + ' point ' + str(w.get('point')))}"
                           + (f" at {w['depth']}" if w.get('hole') else '') + f" {w['distance']}"
                           for w in gated['worst'].get(f, [])) + ')' for f in gated['undecided'])
                       + '. Show the user these points: a bad model or a bad input (a mapped trace is often '
                         'well off the drilling). Fix it and build again, or file only with the person\'s own '
                         'reason per fault, quoted, in "fit_accepted".'),
            'faults': gated['undecided'], 'worst': gated['worst']}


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


def main(argv):
    from geodb_implicit import build, checks, engines, filing, inputs, partition
    args, options = arguments(argv)
    p = dict(DEFAULTS)
    if args:
        with open(args[0], encoding='utf-8') as handle:
            given = json.load(handle)
        unknown = sorted(set(given) - set(DEFAULTS))
        if unknown:
            raise SystemExit(f'Unknown parameters: {", ".join(unknown)}')
        p.update(given)
    missing = [k for k in ('project', 'order') if not p[k]]
    if missing:
        raise SystemExit(f'Set {", ".join(missing)} in the parameters file (the order is the user\'s: ask them).')
    with open(os.path.abspath(__file__), encoding='utf-8') as handle:
        recipe = handle.read()
    recipe_name = os.path.basename(__file__)
    env = filing.environment(pinned())
    say(f'recipe {recipe_name} {RECIPE_VERSION}, sha256 {hashlib.sha256(recipe.encode()).hexdigest()}; python '
        f'{env["python"]}; ' + ', '.join(f'{k} {v}' for k, v in sorted(env['packages'].items())))

    offline = options['inputs']
    gx = None
    if offline:
        recorded = None
        if options['check_against']:
            with open(options['check_against'], encoding='utf-8') as handle:
                recorded = json.load(handle).get('inputs')
        data = inputs.read_snapshot(offline, check_against=recorded)
        say(f'offline: the pulls read from the snapshot {offline}')
    else:
        gx = client()
        data = inputs.pull(gx, p['project'], family=p['family'], set=p['set'], units=p['units'])
        say(f'online: pulled {inputs.READ} for project {p["project"]}')
    for item in data.pulls:
        say(f'pull {item["what"]}: {item["rows"]} rows, fingerprint {item["fingerprint"]}')

    span = build.model_box(data, 0.0)
    choice = engines.pick(data, box=span)
    say(f'engine: {choice["engine"]}: {choice["reason"]}')
    if choice['engine'] != 'LoopStructural FDI':
        raise SystemExit(f'These data want {choice["engine"]} ({choice["reason"]}): use {choice["recipe"]}. '
                         'Nothing was built.')
    try:
        model = build.build(data, p['order'], thicknesses=p['thicknesses'], displacements=p['displacements'],
                            bedding_types=tuple(p['bedding_types']), value_sources=p['value_sources'],
                            padding=p['padding'], nelements=p['nelements'] or choice['nelements'])
    except build.ModelInputError as error:
        raise SystemExit(f'{error} Nothing was built.') from None
    say(f'built in {model.seconds:.1f} s, peak {model.peak_memory_mb:.0f} MB traced, {model.nelements:,} elements')
    for decision in model.decisions:
        say(f'decision: {decision["choice"]} ({decision["reason"]})')
    grid = partition.label_grid(model, p['cell'])
    solids = partition.unit_solids(grid)
    found, tables = checks.run_all(model, grid, data, solids)
    gated = fit_gate(checks, tables.get('fault_trace_misfit') or [], p['fit_accepted'])
    if gated:
        model.decisions.extend(gated['decisions'])
    found.append(environment_check(env))
    outputs = filing.unit_outputs(model, solids, p['colours'])
    found.append({'name': 'size_under_the_caps', 'pass': all(o['under_caps'] for o in outputs.values()),
                  'detail': '; '.join(f'{u} {len(o["glb"]):,} bytes, {o["triangles"]:,} triangles'
                                      for u, o in outputs.items())})
    found.append({'name': 'closed_solids', 'pass': all(o['closed'] for o in outputs.values()),
                  'detail': 'every edge of every unit\'s solid is shared by exactly two triangles'
                  if all(o['closed'] for o in outputs.values()) else
                  'not closed: ' + ', '.join(u for u, o in outputs.items() if not o['closed'])})
    found.append({'name': 'frame_and_units', 'pass': True,
                  'detail': f'vertices in the project local grid, Z up, in {data.length_unit}'})
    for check in found:
        say(f'check {check["name"]}: {"pass" if check["pass"] else "FAIL"}: {check["detail"]}')

    folder = os.path.join(os.path.dirname(os.path.abspath(offline.rstrip('/'))), 'rerun') if offline else '.'
    os.makedirs(folder, exist_ok=True)
    for output in outputs.values():
        with open(os.path.join(folder, output['file']), 'wb') as handle:
            handle.write(output['glb'])
    table_path = os.path.join(folder, 'contacts_wrong.csv')
    with open(table_path, 'wb') as handle:
        handle.write(filing.table_csv(tables['contacts_wrong']))
    snapshots = []
    if not offline:
        for item, name, blob in inputs.write_snapshot(data, os.path.join(folder, SNAPSHOT)):
            snapshots.append({'file': name, 'sha256': hashlib.sha256(blob).hexdigest(),
                              'fingerprint': item['fingerprint']})
    with open(table_path, 'rb') as handle:
        table = {'file': 'contacts_wrong.csv', 'sha256': hashlib.sha256(handle.read()).hexdigest()}
    made_by = p['made_by'] or f'geoDB reference faulted-model recipe {RECIPE_VERSION} (geodb-implicit)'

    def manifests():
        return {u: filing.manifest(model=model, data=data, unit=u, output=o, checks=found, snapshots=snapshots,
                                   recipe_name=recipe_name, recipe_text=recipe, parameters=p, env=env,
                                   made_by=made_by, engine_choice=choice, table=table)
                for u, o in outputs.items()}
    summary = {'units': {u: {'volume': round(o['volume']), 'triangles': o['triangles'], 'sha256': o['sha256']}
                         for u, o in outputs.items()},
               'checks': found, 'contacts_wrong': tables['contacts_wrong'][:20],
               'contacts_wrong_count': len(tables['contacts_wrong']),
               'faults': tables['displacements'], 'decisions': [d['choice'] for d in model.decisions]}
    if gated and gated['undecided']:
        summary['fault_fit_undecided'] = fit_refusal(gated)
    with open(os.path.join(folder, 'manifests.json'), 'w', encoding='utf-8') as handle:
        json.dump(manifests(), handle, indent=2, default=str)
    with open(os.path.join(folder, 'run_log.txt'), 'w', encoding='utf-8') as handle:
        handle.write('\n'.join(LOG) + '\n')

    if offline:
        result = {**summary, 'filed': False, 'offline': True, 'wrote': folder}
        if options['check_against']:
            with open(options['check_against'], encoding='utf-8') as handle:
                filed = json.load(handle)
            stated = next((o['sha256'] for o in filed.get('outputs', []) if o.get('role') == 'mesh'), None)
            result['matches_filed_run'] = stated in {o['sha256'] for o in outputs.values()}
        sys.stdout.write(json.dumps(result, indent=2, default=str) + '\n')
        return
    if p['dry_run']:
        sys.stdout.write(json.dumps({**summary, 'filed': False, 'wrote': folder}, indent=2, default=str) + '\n')
        return

    # What filing will do (a new layer, or the next version of one) is part of
    # what the user says yes to: the token binds it.
    plan = filing.layer_plan(gx, p['project'], outputs, STATE)
    token = filing.confirm_token(p['project'], outputs, p, plan)
    if not options['confirm']:
        shown = filing.prepare(gx, p['project'], folder, outputs, [s['file'] for s in snapshots], table_path, plan)
        if gated and gated['undecided']:
            shown['refused'].append(fit_refusal(gated))
        sys.stdout.write(json.dumps({**summary, 'filed': False, **shown, 'confirm_token': token,
                                     'next': f'show the user; after their yes: uv run {recipe_name} '
                                             f'{args[0] if args else "parameters.json"} --confirm {token}'},
                                    indent=2, default=str) + '\n')
        return
    if options['confirm'] != token:
        raise SystemExit('The model or what filing it would do differs from what was shown (the data, the '
                         'settings or the project\'s mesh layers changed): run it again without --confirm and show '
                         'the user the new result. Nothing was filed.')
    pins_gate(env, options)
    if gated and gated['undecided']:
        raise SystemExit('Nothing uploaded, nothing filed: ' + fit_refusal(gated)['detail'])
    table['project_file'] = filing.upload_inputs(gx, p['project'], folder, snapshots, table_path, STATE)
    method = (f'LoopStructural FDI (geodb-implicit) of {len(model.contacts_used)} logged contacts, '
              f'{model.orientations_used} bedding planes and {len(model.faults)} faults; one unit of '
              f'{" > ".join(model.order)} per layer.')
    result = filing.file(gx, p['project'], folder, outputs, manifests(), recipe_name=recipe_name, recipe_text=recipe,
                         log_text='\n'.join(LOG), method=method, token=token, plan=plan, state_file=STATE,
                         accept_warnings=options['accept_warnings'])
    sys.stdout.write(json.dumps({**summary, **result}, indent=2, default=str) + '\n')


if __name__ == '__main__':
    main(sys.argv)
