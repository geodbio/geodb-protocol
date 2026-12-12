"""Pull a project's structural-model inputs into engine tables, and keep them.

One read, ``GET /api/v2/structural-model-inputs/`` (geodb-client
``structural_model_inputs``), paged over holes and joined by the client, gives
every table a structural modeller takes, in the project's local grid. This
module turns the answer into pandas tables (:class:`Inputs`), records each
table as one manifest input with its fingerprint (the model-run contract's
rule), and writes / reads the snapshot that lets anyone re-run a model
offline.

Nothing here invents data: a fault property the project does not state stays
missing (``fault_properties.not_stated`` says why), and a measurement tied to
no feature stays untied.
"""

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

import pandas as pd

READ = "structural-model-inputs/"
#: The tables of the read this package uses, in the order they are recorded.
TABLES = ("contacts", "contact_orientations", "lineations", "fault_locations", "fault_orientations",
          "fault_properties", "fault_edges", "folds", "unconformities", "open_ends")
SNAPSHOT_INDEX = "inputs.json"


@dataclass
class Inputs:
    """The engine tables of one pull (or one snapshot)."""
    project: int
    frame: dict
    tables: dict                       # name -> DataFrame
    rows: dict                         # name -> list of row dicts (what the fingerprint and snapshot keep)
    filters: dict
    pulls: list = field(default_factory=list)   # manifest ``inputs`` entries, one per table
    pulled_at: str = ""

    def table(self, name):
        return self.tables.get(name, pd.DataFrame())

    @property
    def length_unit(self):
        unit = str(self.frame.get("xy_unit") or "m").lower()
        return "feet" if unit.startswith("f") else "metres" if unit.startswith("m") else unit

    def faults(self):
        """Fault names with a location or an orientation (the faults a model can build)."""
        names = []
        for name in ("fault_locations", "fault_orientations"):
            table = self.table(name)
            if len(table) and "fault_name" in table:
                names += [n for n in table["fault_name"].dropna().unique() if n not in names]
        return names

    def counts(self):
        return {name: int(len(self.rows.get(name, []))) for name in TABLES}


# --------------------------------------------------------------------------- #
# The fingerprint rule (as the model-run contract states it)                   #
# --------------------------------------------------------------------------- #
def row_texts(rows, fields):
    """Each row reduced to ``fields``, written as JSON with sorted keys, no
    whitespace and non-ASCII escaped; the texts sorted."""
    return sorted(json.dumps({k: row.get(k) for k in fields}, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=True) for row in rows)


def fingerprint_of_texts(texts):
    return hashlib.sha256(("[" + ",".join(texts) + "]").encode("utf-8")).hexdigest()


def fingerprint(rows, fields):
    return fingerprint_of_texts(row_texts(rows, fields))


def _fields(rows):
    keys = set()
    for row in rows:
        keys.update(row)
    return sorted(keys)


# --------------------------------------------------------------------------- #
# From the read's answer                                                       #
# --------------------------------------------------------------------------- #
def _folds(rows):
    """The read repeats a fold on every page of holes, each with that page's
    lines and planes: one row per fold, its lines and planes joined (by id)."""
    merged = {}
    for row in rows or []:
        key = row.get("id", row.get("name"))
        one = merged.setdefault(key, {**row, "lines": [], "planes": []})
        for part in ("lines", "planes"):
            seen = {item.get("id") for item in one[part]}
            one[part] += [item for item in row.get(part) or [] if item.get("id") not in seen]
    for one in merged.values():
        for part in ("lines", "planes"):
            one[part] = sorted(one[part], key=lambda item: (str(item.get("hole")), item.get("depth") or 0,
                                                            item.get("id") or 0))
    return list(merged.values())


def _unique(rows, key):
    out, seen = [], set()
    for row in rows or []:
        k = key(row)
        if k in seen:
            continue
        seen.add(k)
        out.append(row)
    return out


def from_answer(answer, filters, pulled_at=None):
    """:class:`Inputs` from one (joined) answer of the read."""
    tables = answer.get("tables") or {}
    rows = {name: list(tables.get(name) or []) for name in TABLES if name != "open_ends"}
    rows["folds"] = _folds(rows.get("folds"))
    # Project-level tables come with each page: keep each row once.
    for name in ("fault_properties", "fault_edges", "unconformities"):
        rows[name] = _unique(rows.get(name), lambda r: json.dumps(r, sort_keys=True, default=str))
    rows["open_ends"] = list(((answer.get("contacts_source") or {}).get("open_ends")) or [])
    pulled_at = pulled_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    project = (answer.get("project") or {}).get("id")
    return _assemble(project, answer.get("frame") or {}, rows, filters, pulled_at)


def _canonical(items):
    """Rows in one order on every path (a pull and its snapshot): sorted by
    their JSON text. The engine's least squares is solved iteratively, so the
    row order must not change between a run and its re-run."""
    return sorted(items, key=lambda row: json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                                                    default=str))


def _assemble(project, frame, rows, filters, pulled_at):
    rows = {name: _canonical(items) for name, items in rows.items()}
    frames = {}
    for name, items in rows.items():
        frames[name] = pd.DataFrame(items) if items else pd.DataFrame()
    pulls = []
    for name in TABLES:
        items = rows.get(name, [])
        fields = _fields(items)
        pulls.append({"what": f"structural model inputs: {name.replace('_', ' ')}", "read": READ,
                      "filters": {**filters, "table": name}, "fields": fields, "rows": len(items),
                      "fingerprint": fingerprint(items, fields), "pulled_at": pulled_at})
    frame_fields = sorted(frame)
    pulls.append({"what": "the model frame (local grid)", "read": READ, "filters": dict(filters),
                  "fields": frame_fields, "rows": 1, "fingerprint": fingerprint([frame], frame_fields),
                  "pulled_at": pulled_at})
    return Inputs(project=project, frame=frame, tables=frames, rows=rows, filters=dict(filters), pulls=pulls,
                  pulled_at=pulled_at)


def pull(gx, project, *, family="lithology", set=None, units=None, holes=None, table=None):
    """Read the project's structural-model inputs (every page of holes) with
    geodb-client ``gx`` and return :class:`Inputs`. ``family`` / ``set`` /
    ``units`` / ``holes`` / ``table`` are the read's own filters."""
    filters = {"project": project, "family": family}
    for key, value in (("set", set), ("units", units), ("holes", holes), ("table", table)):
        if value is not None:
            filters[key] = value
    answer = gx.structural_model_inputs(project, family=family, set=set, units=units, holes=holes, table=table)
    return from_answer(answer, filters)


# --------------------------------------------------------------------------- #
# The snapshot: one Parquet file per table (the contract's snapshot form)       #
# --------------------------------------------------------------------------- #
def write_snapshot(data, folder):
    """Write each pull as ``<folder>/<n>-<what>.parquet`` (one text column
    ``row``, each row as the fingerprint rule writes it) and the index
    ``inputs.json``. Returns ``[(pull entry, file name, bytes)]``."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    os.makedirs(folder, exist_ok=True)
    out, index = [], []
    sources = [data.rows.get(name, []) for name in TABLES] + [[data.frame]]
    for n, (item, rows) in enumerate(zip(data.pulls, sources, strict=True)):
        texts = row_texts(rows, item["fields"])
        slug = re.sub(r"[^a-z0-9]+", "-", item["what"].lower()).strip("-")[:48] or "pull"
        name = f"{n}-{slug}.parquet"
        path = os.path.join(folder, name)
        pq.write_table(pa.table({"row": pa.array(texts, type=pa.string())}), path, compression="zstd")
        with open(path, "rb") as handle:
            out.append((item, name, handle.read()))
        index.append({**item, "snapshot": name})
    with open(os.path.join(folder, SNAPSHOT_INDEX), "w", encoding="utf-8") as handle:
        json.dump({"project": data.project, "filters": data.filters, "pulled_at": data.pulled_at,
                   "inputs": index}, handle, indent=2)
    return out


class SnapshotMismatch(ValueError):
    """A snapshot file does not give the fingerprint its run recorded."""


def read_snapshot(folder, check_against=None):
    """:class:`Inputs` from a snapshot folder. Every file must give the
    fingerprint its index records (and, with ``check_against`` = a filed
    manifest's ``inputs``, the one the filed run recorded), else
    :class:`SnapshotMismatch` and nothing is built."""
    import pyarrow.parquet as pq
    with open(os.path.join(folder, SNAPSHOT_INDEX), encoding="utf-8") as handle:
        index = json.load(handle)
    items = index["inputs"]
    recorded = {i["what"]: i.get("fingerprint") for i in (check_against or [])}
    loaded = []
    for item in items:
        texts = sorted(pq.read_table(os.path.join(folder, item["snapshot"])).column("row").to_pylist())
        found = fingerprint_of_texts(texts)
        if found != item.get("fingerprint"):
            raise SnapshotMismatch(f"{item['snapshot']} gives fingerprint {found}, its index records "
                                   f"{item.get('fingerprint')}: not the data the run used. Nothing was built.")
        if check_against is not None and recorded.get(item["what"]) != found:
            raise SnapshotMismatch(f"{item['snapshot']} ({item['what']}) is not the data the filed run recorded. "
                                   "Nothing was built.")
        loaded.append([json.loads(t) for t in texts])
    rows = {name: loaded[n] for n, name in enumerate(TABLES)}
    frame = loaded[len(TABLES)][0] if len(loaded) > len(TABLES) and loaded[len(TABLES)] else {}
    data = _assemble(index.get("project"), frame, rows, index.get("filters") or {}, index.get("pulled_at") or "")
    # The rows came back sorted by their text; the fingerprints are order-free, so they match.
    return data
