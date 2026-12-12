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
import uuid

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
    out = {}
    for i, unit in enumerate(model.order):
        solid = solids.get(unit)
        if not solid:
            continue
        color = list((colours or {}).get(unit) or PALETTE[i % len(PALETTE)])
        data = write_glb(solid["vertices"], solid["faces"], color, generator="geodb-implicit")
        out[unit] = {"file": f"{slug(unit)}_solid.glb", "glb": data, "sha256": sha256(data),
                     "triangles": int(len(solid["faces"])), "volume": float(solid["volume"]), "color": color,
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
        ] + ([f"no displacement stated for {', '.join(surface)}: modelled as a surface with no offset, so units "
              "are not offset across it"] if surface else []),
        "decisions": decisions[:50],
    }


def manifest(*, model, data, unit, output, checks, snapshots, recipe_name, recipe_text, parameters, env, made_by,
             engine_choice, table=None, replaces=None, title=None):
    """The run's manifest for one unit's solid (kind ``solid``).
    ``snapshots``: ``[{file, sha256, fingerprint, project_file?}]`` in the
    order of ``data.pulls``; ``table``: ``{file, sha256, project_file?}``."""
    outputs = [{"file": output["file"], "sha256": output["sha256"], "role": "mesh", "frame": "project_local_grid",
                "up": "Z", "length_unit": data.length_unit}]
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
        "kind": "solid",
        "title": title or layer_name(unit),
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


def existing_layers(gx, project):
    """``{name: id}`` of the project's live mesh layers (``mesh-layers/``)."""
    out, offset = {}, 0
    while True:
        page = gx._get("/mesh-layers/", params={"project": project, "limit": 500, "offset": offset})
        layers = page.get("mesh_layers") or []
        for layer in layers:
            out.setdefault(layer.get("name"), layer.get("id"))
        if not page.get("next") or not layers:
            return out
        offset += len(layers)


def confirm_token(project, outputs, parameters):
    """The token a confirmed run must carry: the meshes and settings shown."""
    text = json.dumps({"project": project, "meshes": sorted(o["sha256"] for o in outputs.values()),
                       "parameters": parameters}, sort_keys=True, default=str)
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


def _warnings(result):
    out = []
    for row in getattr(result, "rows", None) or []:
        for warning in row.get("warnings") or []:
            out.append(warning.get("code") if isinstance(warning, dict) else str(warning))
    for warning in (getattr(result, "body", None) or {}).get("warnings") or []:
        out.append(warning.get("code") if isinstance(warning, dict) else str(warning))
    return out


def prepare(gx, project, folder, outputs, snapshot_files, table_path):
    """The server's dry run of every upload; NOTHING is written. Answers
    ``{would_write, refused, warnings}`` to show the user before their yes."""
    answers, would = [], []
    for unit, output in outputs.items():
        _, result = _upload(gx, project, os.path.join(folder, output["file"]), "3D", {}, dry_run=True)
        answers.append(result)
        would.append(f"project file {output['file']} ({len(output['glb']):,} bytes, {output['triangles']:,} "
                     f"triangles): the solid of {unit}")
    for name in snapshot_files:
        _, result = _upload(gx, project, os.path.join(folder, "snapshot", name), "OT", {}, dry_run=True)
        answers.append(result)
    would.append(f"{len(snapshot_files)} input snapshot files (Parquet)")
    if table_path:
        _, result = _upload(gx, project, table_path, "OT", {}, dry_run=True)
        answers.append(result)
        would.append(f"project file {os.path.basename(table_path)} (the contacts the model gets wrong)")
    layers = existing_layers(gx, project)
    for unit in outputs:
        name = layer_name(unit)
        would.append(f'the next version of mesh layer {layers[name]} "{name}"' if name in layers
                      else f'a new mesh layer "{name}"')
    would.append("each layer with its run (manifest, recipe, log); each layer write is dry-run first and stops "
                 "the run if it warns")
    refused = [r for a in answers if a is not None for r in a.refused]
    return {"would_write": would, "refused": refused,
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
    if table_path:
        table_id, _ = _upload(gx, project, table_path, "OT", state)
    _save(state_file, state)
    return table_id


def file(gx, project, folder, outputs, manifests, *, recipe_name, recipe_text, log_text, method, state_file=None,
         accept_warnings=()):
    """Upload and file every unit's solid (after the user's yes). Every layer
    write is dry-run first; a refusal or a warning not in ``accept_warnings``
    stops before ANY layer is written (uploads are kept in ``state_file`` and
    never sent twice). ``manifests``: ``{unit: manifest}``."""
    state = _load(state_file)
    layers = existing_layers(gx, project)
    bodies = {}
    for unit, output in outputs.items():
        file_id, _ = _upload(gx, project, os.path.join(folder, output["file"]), "3D", state)
        _save(state_file, state)
        name = layer_name(unit)
        if name in layers:
            manifests[unit]["replaces"] = layers[name]
        run = {"manifest": manifests[unit], "recipe": recipe_text, "recipe_name": recipe_name, "log": log_text}
        if name in layers:
            record, intent = {"id": layers[name], "project_file": file_id, "method": method, "run": run}, "update"
        else:
            record, intent = {"project": project, "project_file": file_id, "name": name, "method": method,
                              "run": run}, "create"
        bodies[unit] = (record, intent)
    stopped = {}
    for unit, (record, intent) in bodies.items():
        checked = gx.write("MeshLayer", [record], intent, project=project, dry_run=True)
        if checked.refused:
            stopped[unit] = {"refused": [{"reason_code": r.get("reason_code"), "remedy": r.get("remedy"),
                                          "detail": r.get("detail")} for r in checked.refused]}
            continue
        warnings = [w for w in _warnings(checked) if w not in accept_warnings]
        if warnings:
            stopped[unit] = {"warnings": warnings}
    if stopped:
        return {"filed": False, "stopped": stopped}
    filed = {}
    for unit, (record, intent) in bodies.items():
        result = gx.write("MeshLayer", [record], intent, project=project, idempotency_key=str(uuid.uuid4()))
        row = result.rows[0] if result.rows else {}
        filed[unit] = {"layer": row.get("id") or (row.get("result") or {}).get("id"), "status": row.get("status"),
                       "write_id": result.write_id, "url": (row.get("result") or {}).get("url"),
                       "warnings": _warnings(result)}
    return {"filed": True, "layers": filed}
