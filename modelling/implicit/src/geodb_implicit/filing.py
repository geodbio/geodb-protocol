"""Filing a model as geoDB keeps it: one mesh layer (kind ``solid``) per unit,
each with its run (manifest, recipe, log), the input snapshot and the table of
the contacts the model gets wrong, exactly as the guide teaches ("Filing the
run"). Nothing is written before the user's yes.

    outputs = unit_outputs(model, grid, solids)
    plan = prepare(gx, project, folder, outputs, snapshot_files, table_path)   # dry runs; nothing written
    # show plan["would_write"], plan["warnings"] and every check; after the user's yes:
    upload_inputs(...); filed = file(gx, project, folder, outputs, manifests, ...)

A new version of a unit's solid is an ``update`` of its layer (same name,
same id: links and saved views keep showing it), never a second layer.
"""

import csv
import hashlib
import io
import json
import os
import platform
import re

from .glb import MAX_MESH_BYTES, MAX_TRIANGLES, write_glb

#: A plain categorical palette (no brand colours), by unit position.
PALETTE = [(230, 159, 0), (86, 180, 233), (0, 158, 115), (240, 228, 66), (0, 114, 178), (213, 94, 0),
           (204, 121, 167), (153, 153, 153), (117, 112, 179), (102, 166, 30)]
CAVEAT = ("Interpolated geological solids for visualisation, from logged contacts, measured orientations and the "
          "project's faults (LoopStructural). Not a mineral resource estimate; no tonnage or grade is claimed. "
          "Least squares: the checks give the share of logged contacts on the right side and list the ones it "
          "gets wrong.")


def slug(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_") or "unit"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def environment(packages):
    """The interpreter and the INSTALLED version of each named package."""
    from importlib import metadata
    found = {}
    for name in packages:
        try:
            found[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            found[name] = "not installed"
    return {"python": platform.python_version(), "platform": platform.system(), "packages": found}


def unit_outputs(model, solids, colours=None):
    """``{unit: {file, glb, sha256, triangles, volume, color, closed, under_caps}}``
    for each unit that has a solid."""
    out, names = {}, set()
    for i, unit in enumerate(model.order):
        solid = solids.get(unit)
        if not solid:
            continue
        stem = slug(unit)
        if stem in names:                 # two units whose names slug alike keep apart files
            stem = f"{stem}_{i + 1}"
        names.add(stem)
        color = list((colours or {}).get(unit) or PALETTE[i % len(PALETTE)])
        data = write_glb(solid["vertices"], solid["faces"], color, generator="geodb-implicit")
        out[unit] = {"file": f"{stem}_solid.glb", "glb": data, "sha256": sha256(data),
                     "triangles": len(solid["faces"]), "volume": float(solid["volume"]), "color": color,
                     "closed": bool(solid["closed"]),
                     "under_caps": len(data) <= MAX_MESH_BYTES and len(solid["faces"]) <= MAX_TRIANGLES}
    return out


def table_csv(rows):
    """A list of dicts as CSV bytes (the columns of the first row)."""
    buffer = io.StringIO()
    if rows:
        writer = csv.DictWriter(buffer, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    else:
        buffer.write("none\n")
    return buffer.getvalue().encode("utf-8")


def disclosure(model, data, unit, engine_choice):
    """What a reviewer needs, as it was done (the contract's disclosure),
    with the decision log."""
    stated = [f.name for f in model.faults if f.source == "stated"]
    surface = [f.name for f in model.faults if f.source.startswith("not stated")]
    given = [f.name for f in model.faults if f.source == "given by the user"]
    decisions = [{"choice": engine_choice["choice"], "alternatives": list(engine_choice["alternatives"]),
                  "reason": engine_choice["reason"], "effect": "the engine every unit's solid comes from"}]
    decisions += [dict(d) for d in model.decisions]
    if len(decisions) > 50:                    # the contract's cap: the rest are named, never dropped unsaid
        rest = decisions[49:]
        decisions = decisions[:49] + [{
            "choice": f"{len(rest)} further decisions, listed in the run log",
            "reason": "the manifest takes at most 50 decisions",
            "effect": "; ".join(d["choice"] for d in rest)[:1000]}]
    offsets = {f.name for f in model.faults if f.used}
    not_applied = [(a, b) for (a, b) in (model.sides or {}) if a not in offsets and b in offsets]
    return {
        "domain": f'the unit "{unit}" of the stratigraphic order {" > ".join(model.order)}, as logged',
        "sample_population": (f"{len(model.contacts_used)} conformable contacts and {model.orientations_used} "
                              f"bedding planes; {sum(f.locations for f in model.faults)} fault locations and "
                              f"{sum(f.orientations for f in model.faults)} fault orientations"),
        "compositing": "none (contacts are the logged interval ends)",
        "capping": "none applied (no grades are used)",
        "metal_removed": "none (no grades are used)",
        "declustering": "none",
        "transform": "none (a stratigraphic field of the contacts, not of grades)",
        "below_detection": "not applicable (no assay values are used)",
        "assumptions": [
            "the units form one conformable sequence in the order the user gave",
            "unit thicknesses as in the decisions (measured from whole intercepts unless the user gave them)",
            "the bedding planes are parallel to the contacts",
            ("fault displacements as the project states them: " + ", ".join(stated)) if stated else
            "no fault displacement is stated on the project",
        ] + ([f"displacement given by the user for {', '.join(given)}"] if given else []),
        "limitations": [
            "interpolated solids for visualisation, not a mineral resource estimate",
            "least squares: not every logged contact is honoured (the checks list the ones it gets wrong)",
            "away from the drilling the units are carried on by the field to the model box",
            "the ground surface is interpolated between the collars",
        ] + ([(f"no displacement stated for {', '.join(surface)}: modelled as a surface with no offset, so units "
               "are not offset across it")] if surface else [])
        + ([f"recorded but not applied: {b} abuts {a} ({a} has no stated displacement), so {b} offsets the units "
            "on both sides of it" for a, b in not_applied] if not_applied else []),
        "decisions": decisions,
    }


def manifest(*, model, data, unit, output, checks, snapshots, recipe_name, recipe_text, parameters, env, made_by,
             engine_choice, table=None, replaces=None, title=None, extra_outputs=None, kind="solid"):
    """The run's manifest for one unit's solid (kind ``solid``).
    ``snapshots``: ``[{file, sha256, fingerprint, project_file?}]`` in the
    order of ``data.pulls``; ``table``: ``{file, sha256, project_file?}``.
    An ensemble ``output`` (``members``) gives its default member as the
    ``mesh`` and every other member as a ``member`` output (their
    ``project_file`` filled in by :func:`file` once uploaded);
    ``extra_outputs``: further ``{role, file, sha256, project_file?}`` (the
    realisations, the draws). ``kind="block_model"``: ``output`` is the block
    file (role ``block_model``)."""
    if kind == "block_model":
        outputs = [{"file": output["file"], "sha256": output["sha256"], "role": "block_model"}]
    else:
        default = _default_member(output)
        outputs = [{"file": default["file"], "sha256": default["sha256"], "role": "mesh",
                    "frame": "project_local_grid", "up": "Z", "length_unit": data.length_unit}]
        for member in output.get("members") or []:
            if member["name"] != default["name"]:
                outputs.append({"role": "member", "file": member["file"], "sha256": member["sha256"],
                                "name": member["name"]})
    for extra in extra_outputs or []:
        outputs.append({k: v for k, v in extra.items() if v is not None})
    if table:
        outputs.append({"role": "table", **{k: v for k, v in table.items() if k in ("file", "sha256", "project_file")
                                            and v is not None}})
    for index, item in enumerate(snapshots):
        entry = {"file": item["file"], "sha256": item["sha256"], "role": "snapshot", "input": index,
                 "fingerprint": item["fingerprint"]}
        if item.get("project_file"):
            entry["project_file"] = item["project_file"]
        elif not item.get("project_file"):
            continue                      # a snapshot output must name its project file: offline runs keep it local
        outputs.append(entry)
    return {
        "manifest_version": 1,
        "kind": kind,
        "title": title or output.get("layer_name") or layer_name(unit),
        "made_by": made_by,
        "replaces": replaces,
        "inputs": [dict(p) for p in data.pulls],
        "parameters": parameters,
        "recipe": {"file": recipe_name, "sha256": sha256(recipe_text.encode("utf-8")),
                   "entry": f"uv run {recipe_name} parameters.json"},
        "environment": env,
        "outputs": outputs,
        "checks": checks,
        "disclosure": disclosure(model, data, unit, engine_choice),
        "caveats": CAVEAT,
    }


def layer_name(unit):
    return f"{unit} (faulted model)"


def ensemble_layer_name(unit):
    return f"{unit} (ensemble)"


def _default_member(output):
    """The member drawn by default (the output itself when it is one mesh)."""
    members = output.get("members") or []
    if not members:
        return output
    return next((m for m in members if m["name"] == output.get("default_member")), members[0])


def _files(output):
    """Every mesh file an output files (each member's, or its own)."""
    return output.get("members") or [output]


def ensemble_outputs(shells, order, colours=None, preferred="P50"):
    """``{unit: output}`` for :func:`geodb_implicit.ensemble.shells`: each unit's
    distinct member meshes (two levels that give the same cells are ONE member,
    named for both, e.g. "P90 = P50"), its default member (the one holding
    ``preferred``), the notes, and a ``sha256`` over all its members. A unit
    with one distinct mesh files as one mesh (``members`` empty) and says so."""
    out, stems = {}, set()
    for i, unit in enumerate(order):
        found = shells.get(unit)
        if not found:
            continue
        stem = slug(unit)
        if stem in stems:                 # two units whose names slug alike keep apart files
            stem = f"{stem}_{i + 1}"
        stems.add(stem)
        color = list((colours or {}).get(unit) or PALETTE[i % len(PALETTE)])
        by_hash, names = {}, {}
        for name, solid in found["members"].items():
            data = write_glb(solid["vertices"], solid["faces"], color, generator="geodb-implicit ensemble")
            digest = sha256(data)
            names.setdefault(digest, []).append(name)
            by_hash.setdefault(digest, (data, solid))
        members = []
        for digest, (data, solid) in by_hash.items():
            label = " = ".join(names[digest])
            members.append({"name": label, "levels": list(names[digest]),
                            "file": f"{stem}_{slug(label)}_ensemble.glb", "glb": data, "sha256": digest,
                            "triangles": len(solid["faces"]), "volume": float(solid["volume"]),
                            "closed": bool(solid["closed"]),
                            "under_caps": len(data) <= MAX_MESH_BYTES and len(solid["faces"]) <= MAX_TRIANGLES})
        notes = list(found.get("notes") or [])
        default = next((m["name"] for m in members if preferred in m["levels"]), members[0]["name"])
        if len(members) == 1:
            only = members[0]
            if len(only["levels"]) == len(found["members"]) and not found.get("notes"):
                notes.append(f"every level gives the same {unit} ({only['name']}): one mesh, no spread for this "
                             "unit")
            else:
                notes.append(f"only {only['name']} of {unit} has cells: one mesh (the levels with none are "
                             "listed above)")
            out[unit] = {**{k: only[k] for k in ("file", "glb", "sha256", "triangles", "volume", "closed",
                                                 "under_caps")},
                         "members": [], "member_names": [only["name"]], "default_member": None, "color": color,
                         "notes": notes, "layer_name": ensemble_layer_name(unit)}
            continue
        whole = sha256("".join(sorted(f"{m['name']}:{m['sha256']}" for m in members)).encode("utf-8"))
        out[unit] = {"members": members, "default_member": default, "sha256": whole, "color": color, "notes": notes,
                     "layer_name": ensemble_layer_name(unit),
                     "under_caps": all(m["under_caps"] for m in members),
                     "closed": all(m["closed"] for m in members)}
    return out


def existing_layers(gx, project):
    """``{name: [id, ...]}`` of the project's live mesh layers (``mesh-layers/``)."""
    out, offset = {}, 0
    while True:
        page = gx._get("/mesh-layers/", params={"project": project, "limit": 500, "offset": offset})
        layers = page.get("mesh_layers") or []
        for layer in layers:
            out.setdefault(layer.get("name"), []).append(layer.get("id"))
        if not page.get("next") or not layers:
            return out
        offset += len(layers)


def layer_plan(gx, project, outputs, state_file=None):
    """What filing each unit will do: ``{unit: {"name", "layer": id or None,
    "ambiguous": [ids]}}``; ``layer`` None = a new layer, else the next version
    of that layer. A name several live layers carry is ``ambiguous`` and is
    never guessed. A unit whose SAME mesh an earlier confirmed run already
    filed (kept in ``state_file``) keeps the plan it was filed under."""
    done = _load(state_file).get("filed", {})
    layers = existing_layers(gx, project)
    plan = {}
    for unit, output in outputs.items():
        if done.get(unit, {}).get("sha256") == output["sha256"]:
            plan[unit] = done[unit]["planned"]
            continue
        name = output.get("layer_name") or layer_name(unit)
        ids = layers.get(name) or []
        plan[unit] = {"name": name, "layer": ids[0] if len(ids) == 1 else None,
                      "ambiguous": sorted(ids) if len(ids) > 1 else []}
    return plan


def confirm_token(project, outputs, parameters, plan=None):
    """The token a confirmed run must carry: the meshes, the settings AND the
    plan shown (which layers are made, which are versioned), so a layer made or
    renamed in between changes the token."""
    text = json.dumps({"project": project, "meshes": sorted(o["sha256"] for o in outputs.values()),
                       "parameters": parameters, "plan": plan}, sort_keys=True, default=str)
    return sha256(text.encode("utf-8"))[:16]


def _load(state_file):
    if state_file and os.path.exists(state_file):
        with open(state_file, encoding="utf-8") as handle:
            return json.load(handle)
    return {}


def _save(state_file, state):
    if state_file:
        with open(state_file, "w", encoding="utf-8") as handle:
            json.dump(state, handle, indent=2)


def _upload(gx, project, path, category, state, dry_run=False):
    """Upload once (keyed by project and content hash in ``state``).
    Answers (file id or None, the client's result or None)."""
    with open(path, "rb") as handle:
        digest = sha256(handle.read())
    key = f"{project}:{digest}"
    if not dry_run and key in state:
        return state[key], None
    result = gx.upload_project_file(path, project, category, dry_run=dry_run)
    if dry_run:
        return None, result
    if not result.ok or not result.id:
        refused = result.refused[0] if result.refused else {}
        raise RuntimeError(f"upload of {os.path.basename(path)} refused: {refused.get('reason_code')}: "
                           f"{refused.get('remedy') or refused.get('detail')}")
    state[key] = result.id
    return result.id, result


#: Warnings that are an outcome to report, never a reason to stop: on a project that
#: requires approval, a rebuild of an existing object AND a new object are kept
#: PROPOSED (not drawn) until a person approves them (geoDB's governed versions,
#: modelling Phase 8; the reads say the rule as ``governance.require_approval``).
EXPECTED_WARNINGS = frozenset({"version_proposed"})


def _warnings(result):
    out = []
    for row in getattr(result, "rows", None) or []:
        for warning in row.get("warnings") or []:
            out.append(warning.get("code") if isinstance(warning, dict) else str(warning))
    for warning in (getattr(result, "body", None) or {}).get("warnings") or []:
        out.append(warning.get("code") if isinstance(warning, dict) else str(warning))
    return out


def prepare(gx, project, folder, outputs, snapshot_files, table_path, plan=None):
    """The server's dry run of every upload; NOTHING is written. Answers
    ``{would_write, refused, warnings}`` to show the user before their yes."""
    answers, would = [], []
    for unit, output in outputs.items():
        for mesh in _files(output):
            _, result = _upload(gx, project, os.path.join(folder, mesh["file"]), "3D", {}, dry_run=True)
            answers.append(result)
            would.append(f"project file {mesh['file']} ({len(mesh['glb']):,} bytes, {mesh['triangles']:,} "
                         f"triangles): the solid of {unit}" + (f", member {mesh['name']}" if mesh is not output
                                                               else ""))
    for name in snapshot_files:
        _, result = _upload(gx, project, os.path.join(folder, "snapshot", name), "OT", {}, dry_run=True)
        answers.append(result)
    would.append(f"{len(snapshot_files)} input snapshot files (Parquet)")
    for path in ([table_path] if isinstance(table_path, str) else list(table_path or [])):
        _, result = _upload(gx, project, path, "OT", {}, dry_run=True)
        answers.append(result)
        would.append(f"project file {os.path.basename(path)}" + (" (the contacts the model gets wrong)"
                                                                if path.endswith("contacts_wrong.csv") else ""))
    plan = plan or layer_plan(gx, project, outputs)
    ambiguous = []
    for unit in outputs:
        step = plan[unit]
        if step["ambiguous"]:
            ambiguous.append({"reason_code": "ambiguous_match",
                              "detail": f'{len(step["ambiguous"])} live mesh layers are named "{step["name"]}" '
                                        f'(ids {step["ambiguous"]}): rename or retract all but one, or ask the user '
                                        "which is this model's; nothing is guessed"})
        members = outputs[unit].get("members") or []
        what = (f" ({len(members)} members: {', '.join(m['name'] for m in members)}, one drawn at a time)"
                if members else "")
        would.append((f'the next version of mesh layer {step["layer"]} "{step["name"]}"' if step["layer"]
                      else f'a new mesh layer "{step["name"]}"') + what)
    would.append("each layer with its run (manifest, recipe, log); each layer write is dry-run first and stops "
                 "the run if it warns")
    refused = [r for a in answers if a is not None for r in a.refused] + ambiguous
    return {"would_write": would, "refused": refused, "plan": plan,
            "warnings": sorted({w for a in answers if a is not None for w in _warnings(a)})}


def upload_inputs(gx, project, folder, snapshot_items, table_path, state_file=None):
    """Upload the snapshot files and the wrong-contacts table once (after the
    user's yes); ``snapshot_items`` gain ``project_file``. Answers the
    table's project file id."""
    state = _load(state_file)
    for item in snapshot_items:
        item["project_file"], _ = _upload(gx, project, os.path.join(folder, "snapshot", item["file"]), "OT", state)
        _save(state_file, state)
    table_id = None
    if isinstance(table_path, str) or table_path is None:
        if table_path:
            table_id, _ = _upload(gx, project, table_path, "OT", state)
    else:
        table_id = {}
        for path in table_path:
            table_id[os.path.basename(path)], _ = _upload(gx, project, path, "OT", state)
            _save(state_file, state)
    _save(state_file, state)
    return table_id


def file(gx, project, folder, outputs, manifests, *, recipe_name, recipe_text, log_text, method, token, plan,
         state_file=None, accept_warnings=()):
    """Upload and file every unit's solid (after the user's yes), as ``plan``
    says (the plan the confirm token was made over: a new layer, or the next
    version of one layer; never re-read here). Every layer write is dry-run
    first; a refusal or a warning not in ``accept_warnings`` stops before ANY
    layer is written. Each live write carries an idempotency key made from the
    token and the unit, so a retry after a cut-off cannot file twice; a unit
    already filed under this token (``state_file``) is not sent again; a
    refused live write stops the run and says what was filed before it.
    ``manifests``: ``{unit: manifest}``."""
    state = _load(state_file)
    done = state.setdefault("filed", {})
    ambiguous = {u: plan[u]["ambiguous"] for u in outputs if plan[u]["ambiguous"]}
    if ambiguous:
        return {"filed": False, "stopped": {u: {"refused": [{"reason_code": "ambiguous_match", "layers": ids}]}
                                            for u, ids in ambiguous.items()}}
    bodies = {}
    for unit, output in outputs.items():
        if done.get(unit, {}).get("sha256") == output["sha256"]:
            continue                      # this very mesh was filed by an earlier, cut-off run of this token
        ids = {}
        for mesh in _files(output):
            ids[mesh["file"]], _ = _upload(gx, project, os.path.join(folder, mesh["file"]), "3D", state)
            _save(state_file, state)
        default = _default_member(output)
        file_id = ids[default["file"]]
        step = plan[unit]
        if step["layer"]:
            manifests[unit]["replaces"] = step["layer"]
        for entry in manifests[unit]["outputs"]:
            if entry.get("role") == "member" and entry.get("file") in ids:
                entry["project_file"] = ids[entry["file"]]
        run = {"manifest": manifests[unit], "recipe": recipe_text, "recipe_name": recipe_name, "log": log_text}
        members = output.get("members") or []
        listed = [{"name": m["name"], "project_file": ids[m["file"]]} for m in members]
        if step["layer"]:
            record, intent = {"id": step["layer"], "project_file": file_id, "method": method, "run": run}, "update"
            if "members" in output:          # an ensemble object: the new list, or [] for one mesh again
                record["members"] = listed
                if listed:
                    record.pop("project_file")
                    record["default_member"] = output["default_member"]
        else:
            record, intent = {"project": project, "project_file": file_id, "name": step["name"], "method": method,
                              "run": run}, "create"
            if listed:
                record.update({"members": listed, "default_member": output["default_member"]})
        bodies[unit] = (record, intent)
    stopped = {}
    for unit, (record, intent) in bodies.items():
        checked = gx.write("MeshLayer", [record], intent, project=project, dry_run=True)
        if checked.refused:
            stopped[unit] = {"refused": [{"reason_code": r.get("reason_code"), "remedy": r.get("remedy"),
                                          "detail": r.get("detail")} for r in checked.refused]}
            continue
        warnings = [w for w in _warnings(checked) if w not in accept_warnings and w not in EXPECTED_WARNINGS]
        if warnings:
            stopped[unit] = {"warnings": warnings}
    if stopped:
        return {"filed": False, "stopped": stopped, "layers": dict(done)}
    for unit, (record, intent) in bodies.items():
        key = sha256(f"geodb-implicit:{token}:{unit}".encode())[:32]
        result = gx.write("MeshLayer", [record], intent, project=project, idempotency_key=key)
        row = result.rows[0] if result.rows else {}
        if result.refused or not result.ok:
            refused = result.refused or [row]
            return {"filed": False, "layers": dict(done),
                    "stopped": {unit: {"refused": [{"reason_code": r.get("reason_code"), "remedy": r.get("remedy"),
                                                    "detail": r.get("detail")} for r in refused]}},
                    "note": "the units under layers were filed before this refusal; the rest were not"}
        warned = _warnings(result)
        done[unit] = {"layer": row.get("id") or (row.get("result") or {}).get("id"), "status": row.get("status"),
                      "proposed": "version_proposed" in warned,
                      "write_id": result.write_id, "url": (row.get("result") or {}).get("url"),
                      "warnings": warned, "planned": plan[unit], "sha256": outputs[unit]["sha256"]}
        _save(state_file, state)
    return {"filed": True, "layers": {u: {k: v for k, v in done[u].items() if k not in ("planned", "sha256")}
                                      for u in outputs if u in done}}


# --------------------------------------------------------------------------- #
# A block model (an ensemble's per-block probabilities)                        #
# --------------------------------------------------------------------------- #
def existing_block_models(gx, project):
    """``{name: [id, ...]}`` of the project's live block models (``block-models/``)."""
    out, offset = {}, 0
    while True:
        page = gx._get("/block-models/", params={"project": project, "limit": 500, "offset": offset})
        rows = page.get("block_models") or []
        for row in rows:
            out.setdefault(row.get("name"), []).append(row.get("id"))
        if not page.get("next") or not rows:
            return out
        offset += len(rows)


def block_model_plan(gx, project, name):
    """``{"name", "layer": id or None, "ambiguous": [ids]}``: a new block model,
    or the next version of the one live block model of that name."""
    ids = existing_block_models(gx, project).get(name) or []
    return {"name": name, "layer": ids[0] if len(ids) == 1 else None,
            "ambiguous": sorted(ids) if len(ids) > 1 else []}


def file_block_model(gx, project, path, manifest, *, plan, method, read_options, recipe_name, recipe_text, log_text,
                     token, state_file=None, accept_warnings=()):
    """Upload the block file and file it as a ``BlockModel`` with its run
    (kind ``block_model``), after the user's yes: a new block model, or the
    next version of the one ``plan`` names. Dry-run first; a refusal or a
    warning not in ``accept_warnings`` stops before it is written."""
    if plan["ambiguous"]:
        return {"filed": False,
                "stopped": {"refused": [{"reason_code": "ambiguous_match", "layers": plan["ambiguous"]}]}}
    state = _load(state_file)
    file_id, _ = _upload(gx, project, path, "3D", state)
    _save(state_file, state)
    if plan["layer"]:
        manifest["replaces"] = plan["layer"]
    for entry in manifest["outputs"]:
        if entry.get("role") == "block_model":
            entry["project_file"] = file_id
    run = {"manifest": manifest, "recipe": recipe_text, "recipe_name": recipe_name, "log": log_text}
    if plan["layer"]:
        record, intent = {"id": plan["layer"], "project_file": file_id, "method": method, "run": run,
                          **read_options}, "update"
    else:
        record, intent = {"project": project, "project_file": file_id, "name": plan["name"], "method": method,
                          "run": run, **read_options}, "create"
    checked = gx.write("BlockModel", [record], intent, project=project, dry_run=True)
    if checked.refused:
        return {"filed": False, "stopped": {"refused": [{"reason_code": r.get("reason_code"), "remedy": r.get("remedy"),
                                                         "detail": r.get("detail")} for r in checked.refused]}}
    warnings = [w for w in _warnings(checked) if w not in accept_warnings and w not in EXPECTED_WARNINGS]
    if warnings:
        return {"filed": False, "stopped": {"warnings": warnings}}
    key = sha256(f"geodb-implicit:{token}:block-model".encode())[:32]
    result = gx.write("BlockModel", [record], intent, project=project, idempotency_key=key)
    row = result.rows[0] if result.rows else {}
    if result.refused or not result.ok:
        refused = result.refused or [row]
        return {"filed": False, "stopped": {"refused": [{"reason_code": r.get("reason_code"), "remedy": r.get("remedy"),
                                                         "detail": r.get("detail")} for r in refused]}}
    warned = _warnings(result)
    return {"filed": True, "layer": row.get("id") or (row.get("result") or {}).get("id"), "status": row.get("status"),
            "proposed": "version_proposed" in warned, "write_id": result.write_id,
            "url": (row.get("result") or {}).get("url"), "warnings": warned}
