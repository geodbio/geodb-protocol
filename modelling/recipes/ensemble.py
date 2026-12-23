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
"""Reference recipe: a GEOMETRIC ENSEMBLE of a faulted, multi-unit model.
"How sure can we be about where the faults put each unit?" Built on the
``geodb-implicit`` package (LoopStructural underneath).

    pull the project's structural-model inputs (as recipes/faulted_model.py)
    -> the plan: each fault's displacement is drawn ONLY within its stated
       range (displacement_min .. displacement_max on the feature) or a range
       the user gives; its dip only within its stated dip range (dip_min ..
       dip_max on the feature, geodb-implicit 0.2.1) or a range the user gives;
       contact positions only within a tolerance the user gives. A fault with no range is HELD
       FIXED in every realisation and the run says so: no spread is invented.
       With nothing to vary the recipe stops and says so.
    -> N realisations from one seed, on one box and one grid, each checked
       against the LOGGED contacts (right side, fault-trace misfit,
       displacement used vs stated, the volume partition)
    -> per cell: the probability of each unit, the normalised entropy (0 =
       every realisation agrees, 1 = least), the most likely unit
    -> per unit ONE mesh layer whose members are its P90 / P50 / P10 shells
       (the cells where the unit lies in at least 90 / 50 / 10 percent of the
       realisations; P50 drawn by default, one member at a time), and ONE
       block model of prob_<unit>, entropy and most_likely, each with its run;
       the realisations and every draw as Parquet run files

Filing again makes the NEXT version of each object (same name, same id). geoDB
makes an AI rebuild current at once with a change report and keeps the old
version (anyone with edit rights can revert it); where the project requires
approval it lands PROPOSED instead, and this recipe reports it as waiting for
a person, never as drawn.

    export GEODB_SESSION_KEY=...        # or GEODB_TOKEN for a key of your own
    uv run ensemble.py parameters.json

Nothing is written before the user says yes: a run builds and checks, keeps
what it would file in the working folder, sends the server's DRY RUN of each
upload, prints what would be written, every check and a token, and stops.
After the user's yes run it again with ``--confirm <token>`` (the seed makes
the rebuild identical). ``"dry_run": true`` builds and checks with nothing
sent. Offline from a snapshot: ``--inputs ./snapshot/``.


A fault whose modelled surface misses its mapped trace points or logged
intercepts beyond tolerance (geodb-implicit 0.2.1: the median, the 90th
percentile and the worst point, each within its own tolerance) stops the
filing: the dry run lists its worst points, so the person can tell a bad model
from a bad input (a hand-mapped trace is often well off the drilling). Fix it
and build again, or file it only with the PERSON's reason for that fault,
asked in plain words and quoted as they said it, in ``fit_accepted``
({"F1": "<their words>"}); it is recorded as a decision, "Reason given by the
person: ...". Never write that reason yourself.
parameters.json, at least: {"project": 123, "order": [...youngest first, the
basement last]} (ASK the user: geoDB stores no order). The ranges are the
user's: ``displacement_ranges`` {fault: [low, high]}, ``dip_ranges`` {fault:
[low, high]} in degrees, ``contact_tolerance`` (along the hole). Also
``realisations`` (default 20), ``seed`` (default 1; recorded), and the single
model's settings (``set``, ``thicknesses``, ``displacements``,
``bedding_types``, ``value_sources``, ``padding``, ``nelements``, ``cell``).
The result is interpolated solids and probabilities for visualisation, not a
resource estimate.
"""
import copy
import hashlib
import json
import os
import re
import sys
import time

RECIPE_VERSION = '1.2'

DEFAULTS = {
    'project': None,              # the project id (required)
    'order': None,                # the units, youngest first, the basement last (required: ask the user)
    'family': 'lithology',
    'set': None,
    'units': None,
    'thicknesses': None,
    'displacements': None,        # {fault: displacement} the user states for a fault the project gives none
    'bedding_types': ['BD'],
    'value_sources': None,
    'padding': None,
    'nelements': None,            # the support (default: the engine picker's)
    'cell': None,                 # the output grid's cell (default: about 200,000 cells)
    'colours': None,
    'realisations': 20,           # N
    'seed': 1,                    # the ensemble's seed (each realisation's own seed is in the draws file)
    'displacement_ranges': None,  # {fault: [low, high]} the user states (else the project's stated range, if any)
    'dip_ranges': None,           # {fault: [low, high]} degrees, the user's (wins over a range the feature states)
    'contact_tolerance': None,    # along the hole, the user's
    'block_model': True,          # file the per-block probabilities as a block model
    'fit_accepted': None,         # {fault: reason}: the PERSON's own words for filing a fault whose fit fails (ask them; never the AI's)
    'made_by': None,
    'dry_run': False,
}
SNAPSHOT = 'snapshot'
STATE = 'uploaded.json'
BLOCK_FILE = 'probability.parquet'
BLOCK_NAME = 'Unit probability (ensemble)'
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


def ensemble_decisions(result, n, seed):
    """The plan's decisions, the ensemble's own, then the single build's
    (without its per-realisation fault lines: those are in the draws file)."""
    from geodb_implicit.ensemble import LEVEL_WORDS
    own = [{'choice': f'{n} realisations from seed {seed}, on one model box and one grid',
            'alternatives': ['more realisations (a steadier probability, more time)'],
            'reason': 'the number and seed the parameters give; each realisation\'s own seed is kept',
            'effect': f'{len(result.built)} built; probabilities are shares of the built realisations. '
                      + LEVEL_WORDS}]
    single = [d for d in result.first_model.decisions
              if not re.match(r'fault \S+: (displacement|modelled)', d['choice'])]
    return result.spread.decisions + own + single


def main(argv):
    from geodb_implicit import build, checks, engines, ensemble, filing, inputs
    from geodb_implicit.build import ModelInputError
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
    if isinstance(p['seed'], bool) or not isinstance(p['seed'], int):
        raise SystemExit('Set "seed" to a whole number: the confirmed re-run must rebuild the very ensemble the user '
                         'was shown.')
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

    choice = engines.pick(data, box=build.model_box(data, 0.0))
    say(f'engine: {choice["engine"]}: {choice["reason"]}')
    if choice['engine'] != 'LoopStructural FDI':
        raise SystemExit(f'These data want {choice["engine"]} ({choice["reason"]}): a geometric ensemble of faults '
                         'needs a structural model. Nothing was built.')
    try:
        spread = ensemble.plan(data, displacement_ranges=p['displacement_ranges'], dip_ranges=p['dip_ranges'],
                               contact_tolerance=p['contact_tolerance'], displacements=p['displacements'])
    except ModelInputError as error:
        raise SystemExit(f'{error} Nothing was built.') from None
    for decision in spread.decisions:
        say(f'plan: {decision["choice"]}')
    started = time.perf_counter()

    def progress(r):
        say(f'realisation {r.index} (seed {r.seed}): '
            + (f'built in {r.seconds:.1f} s, build peak {r.peak_memory_mb:.0f} MB traced; '
               + '; '.join(f'{d["what"]} {d["value"]:.2f}' for d in r.draws) if r.error is None else
               f'NOT built: {r.error}'))
    try:
        result = ensemble.run(data, p['order'], spread, n=p['realisations'], seed=p['seed'],
                              nelements=p['nelements'] or choice['nelements'], cell=p['cell'],
                              build_options={'thicknesses': p['thicknesses'], 'displacements': p['displacements'],
                                             'bedding_types': tuple(p['bedding_types']),
                                             'value_sources': p['value_sources'], 'padding': p['padding']},
                              progress=progress)
    except ModelInputError as error:
        raise SystemExit(f'{error} Nothing was built.') from None
    seconds = [r.seconds for r in result.built]
    say(f'ensemble: {len(result.built)} of {len(result.realisations)} built in {time.perf_counter() - started:.0f} s '
        f'(per realisation median {sorted(seconds)[len(seconds) // 2]:.1f} s); grid {result.grid.shape}, cell '
        f'{result.grid.cell:g}')

    shells = ensemble.shells(result)
    outputs = filing.ensemble_outputs(shells, result.order, p['colours'])
    found = ensemble.summary_checks(result, outputs)
    found.append(environment_check(env))
    found.append({'name': 'frame_and_units', 'pass': True,
                  'detail': f'meshes in the project local grid, Z up, in {data.length_unit}; the block model in the '
                            'project\'s base coordinate system'})
    for check in found:
        say(f'check {check["name"]}: {"pass" if check["pass"] else "FAIL"}: {check["detail"]}')
    for unit, output in outputs.items():
        for note in output['notes']:
            say(f'{unit}: {note}')

    folder = os.path.join(os.path.dirname(os.path.abspath(offline.rstrip('/'))), 'rerun') if offline else '.'
    os.makedirs(folder, exist_ok=True)
    for output in outputs.values():
        for mesh in output['members'] or [output]:
            with open(os.path.join(folder, mesh['file']), 'wb') as handle:
                handle.write(mesh['glb'])
    run_paths = []
    for name, blob in ensemble.run_files(result).items():
        path = os.path.join(folder, name)
        with open(path, 'wb') as handle:
            handle.write(blob)
        run_paths.append(path)
    block, read_options = (ensemble.block_table(result, data.frame) if p['block_model'] else (None, None))
    block_path = None
    if block is not None:
        block_path = os.path.join(folder, BLOCK_FILE)
        with open(block_path, 'wb') as handle:
            handle.write(ensemble.parquet_bytes(block))
    elif p['block_model']:
        say('block model: not made: the project frame gives no base coordinate system to place blocks in')
    snapshots = []
    if not offline:
        for item, name, blob in inputs.write_snapshot(data, os.path.join(folder, SNAPSHOT)):
            snapshots.append({'file': name, 'sha256': hashlib.sha256(blob).hexdigest(),
                              'fingerprint': item['fingerprint']})

    def digest(path):
        with open(path, 'rb') as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    extras = [{'role': 'table', 'file': os.path.basename(path), 'sha256': digest(path)} for path in run_paths]
    made_by = p['made_by'] or f'geoDB reference ensemble recipe {RECIPE_VERSION} (geodb-implicit)'
    model = copy.copy(result.first_model)          # the first realisation, its decisions the ensemble's
    model.decisions = ensemble_decisions(result, p['realisations'], result.seed)
    fit_summary = getattr(ensemble, 'fit_summary', None)
    gated = fit_gate(checks, fit_summary(result)[1] if fit_summary else [], p['fit_accepted'])
    if gated:
        model.decisions = model.decisions + gated['decisions']
    fixed = result.spread.fixed()

    def disclose(manifest):
        manifest['disclosure']['assumptions'].append(
            'only stated ranges are sampled: ' + '; '.join(f'{f.name} displacement {f.displacement_from}, dip '
                                                            f'{f.dip_from}' for f in result.spread.faults))
        if fixed:
            manifest['disclosure']['limitations'].append(
                f'held fixed in every realisation (no range stated): {", ".join(fixed)}; the spread says nothing '
                'about them')
        manifest['disclosure']['limitations'].append(
            'the probabilities are shares of a finite number of realisations, not a calibrated probability of the '
            'geology')
        manifest['caveats'] = (filing.CAVEAT + ' An ensemble: ' + ensemble.LEVEL_WORDS + '.')[:2000]
        return manifest

    def manifests():
        out = {}
        for unit, output in outputs.items():
            out[unit] = disclose(filing.manifest(
                model=model, data=data, unit=unit, output=output, checks=found, snapshots=snapshots,
                recipe_name=recipe_name, recipe_text=recipe, parameters=p, env=env, made_by=made_by,
                engine_choice=choice, extra_outputs=extras))
        return out

    def block_manifest():
        return disclose(filing.manifest(
            model=model, data=data, unit='every unit', output={'file': BLOCK_FILE, 'sha256': digest(block_path)},
            checks=found, snapshots=snapshots, recipe_name=recipe_name, recipe_text=recipe, parameters=p, env=env,
            made_by=made_by, engine_choice=choice, extra_outputs=extras, kind='block_model', title=BLOCK_NAME))

    summary = {
        'realisations': {'asked': p['realisations'], 'built': len(result.built), 'seed': result.seed,
                         'failed': [{'index': r.index, 'error': r.error} for r in result.failed]},
        'held_fixed': {f.name: {'displacement': f.displacement_from, 'dip': f.dip_from}
                       for f in result.spread.faults if f.name in fixed},
        'sampled': {f.name: {'displacement': f.displacement, 'dip': f.dip} for f in result.spread.faults
                    if f.name not in fixed},
        'units': {u: {'members': [{'name': m['name'], 'volume': round(m['volume'])} for m in o['members']]
                      or o.get('member_names'), 'default_member': o['default_member'], 'notes': o['notes']}
                  for u, o in outputs.items()},
        'block_model': None if block is None else {'blocks': len(block), 'columns': list(block.columns)},
        'checks': found, 'levels': ensemble.LEVEL_WORDS,
    }
    if gated and gated['undecided']:
        summary['fault_fit_undecided'] = fit_refusal(gated)
    with open(os.path.join(folder, 'manifests.json'), 'w', encoding='utf-8') as handle:
        json.dump(manifests(), handle, indent=2, default=str)
    with open(os.path.join(folder, 'run_log.txt'), 'w', encoding='utf-8') as handle:
        handle.write('\n'.join(LOG) + '\n')
    if offline or p['dry_run']:
        sys.stdout.write(json.dumps({**summary, 'filed': False, 'offline': bool(offline), 'wrote': folder},
                                    indent=2, default=str) + '\n')
        return

    plan = filing.layer_plan(gx, p['project'], outputs, STATE)
    block_plan = filing.block_model_plan(gx, p['project'], BLOCK_NAME) if block_path else None
    token_outputs = dict(outputs)
    if block_path:
        token_outputs['__block_model__'] = {'sha256': digest(block_path)}
    token = filing.confirm_token(p['project'], token_outputs, p, {'layers': plan, 'block_model': block_plan})
    if not options['confirm']:
        shown = filing.prepare(gx, p['project'], folder, outputs, [s['file'] for s in snapshots],
                               run_paths + ([block_path] if block_path else []), plan)
        if block_plan:
            shown['would_write'].append(
                (f'the next version of block model {block_plan["layer"]} "{BLOCK_NAME}"' if block_plan['layer']
                 else f'a new block model "{BLOCK_NAME}"') + f' ({len(block):,} blocks: prob_<unit>, entropy, '
                'most_likely)')
            if block_plan['ambiguous']:
                shown['refused'].append({'reason_code': 'ambiguous_match',
                                         'detail': f'several live block models are named "{BLOCK_NAME}" (ids '
                                                   f'{block_plan["ambiguous"]}): nothing is guessed'})
        if gated and gated['undecided']:
            shown['refused'].append(fit_refusal(gated))
        shown['would_write'].append('a rebuild of an existing object becomes its current version at once, with a '
                                    'change report and the old version kept (revert in geoDB 3D); where the project '
                                    'requires approval it waits as PROPOSED until a person approves it')
        sys.stdout.write(json.dumps({**summary, 'filed': False, **shown, 'confirm_token': token,
                                     'next': f'show the user; after their yes: uv run {recipe_name} '
                                             f'{args[0] if args else "parameters.json"} --confirm {token}'},
                                    indent=2, default=str) + '\n')
        return
    if options['confirm'] != token:
        raise SystemExit('The ensemble or what filing it would do differs from what was shown (the data, the '
                         'settings or the project\'s objects changed): run it again without --confirm and show '
                         'the user the new result. Nothing was filed.')
    pins_gate(env, options)
    if gated and gated['undecided']:
        raise SystemExit('Nothing uploaded, nothing filed: ' + fit_refusal(gated)['detail'])
    ids = filing.upload_inputs(gx, p['project'], folder, snapshots, run_paths, STATE)
    for extra in extras:
        extra['project_file'] = ids.get(extra['file'])
    method = (f'Geometric ensemble (geodb-implicit, LoopStructural FDI): {len(result.built)} realisations from seed '
              f'{result.seed}; ' + '; '.join(d['choice'] for d in result.spread.decisions)[:600]
              + f'. Members: {ensemble.LEVEL_WORDS}.')
    filed = filing.file(gx, p['project'], folder, outputs, manifests(), recipe_name=recipe_name, recipe_text=recipe,
                        log_text='\n'.join(LOG), method=method, token=token, plan=plan, state_file=STATE,
                        accept_warnings=options['accept_warnings'])
    blocks = None
    if filed.get('filed') and block_path:
        blocks = filing.file_block_model(gx, p['project'], block_path, block_manifest(), plan=block_plan,
                                         method=method, read_options=read_options, recipe_name=recipe_name,
                                         recipe_text=recipe, log_text='\n'.join(LOG), token=token, state_file=STATE,
                                         accept_warnings=options['accept_warnings'])
    layers = filed.get('layers') or {}
    proposed = [u for u, row in layers.items() if row.get('proposed')]
    current = [u for u in layers if u not in proposed]
    if blocks and blocks.get('filed'):
        (proposed if blocks.get('proposed') else current).append(BLOCK_NAME)
    stopped = {**(filed.get('stopped') or {}), **({BLOCK_NAME: blocks['stopped']} if blocks and blocks.get('stopped')
                                                  else {})}
    parts = []
    if current:
        parts.append(f'drawn now (the current version; a rebuild keeps the previous one, which anyone with edit '
                     f'rights can revert to in geoDB 3D): {", ".join(current)}')
    if proposed:
        parts.append(f'PROPOSED, not drawn yet: {", ".join(proposed)}. This project requires a person with edit '
                     'rights to approve a model an AI files (new or rebuilt) in geoDB 3D; tell the user it is waiting for '
                     'them')
    if stopped:
        parts.append(f'NOT filed: {", ".join(stopped)} (see "stopped": a refusal, or a warning the user has not '
                     'accepted; nothing was guessed)')
    if not parts:
        parts.append('nothing was filed')
    note = '; '.join(parts)
    sys.stdout.write(json.dumps({**summary, **filed, 'block_model_filed': blocks, 'governance': note},
                                indent=2, default=str) + '\n')


if __name__ == '__main__':
    main(sys.argv)
