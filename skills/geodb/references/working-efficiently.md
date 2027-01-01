# Working efficiently: large reads and imports

Read counts first, reference records whole and data records only filtered; check a load with its dry run (one dataset for several record types), never with an export; a worked lab-certificate load and a field (portable) XRF export.

### Reading efficiently: counts first, references whole, data filtered

A project can hold millions of rows and a page holds at most a few thousand,
so read what answers the question, never a copy of the database.

1. **Counts first.** `record-counts/?project=<id>` answers in one small read
   how many records of each type the project holds (`counts`: `live`, plus
   `in_trash` for a key that acts as a person), which tables are company-wide
   (`company_wide`) and what this key cannot read (`not_readable`). A type at
   0 needs no overlap check; a large one is never paged whole.
2. **Reference records: read them whole.** They are small and every data
   record names them: `laboratories/`, `methods/` (each with its `elements`:
   `element`, `units`, `detection_limit`), `certificates/` (`result_count` is
   how many values a job holds, `alt_certificate_numbers` the other numbers it
   goes by), `standards/`, and the sets and choice lists
   `records/describe/<Model>/` names. Add `include_trashed=true` (a key that
   acts as a person) to see the Trash too: such a row carries `in_trash: true`
   and a `trash` object: the removal that put it there (`audit_batch_id`),
   what that removal took, the `restore` request that brings it back, and
   `restore_record`, the request that brings back that record alone.
3. **Data records: read them filtered,** never whole: `name=` (several names,
   comma-separated) on the sample and collar lists, on `assays/` and
   `assay-results/` (by sample name) and on every reference list; `bhid=`
   (several holes, comma-separated) on drill samples and every downhole list;
   `certificate=` on `assays/`; `set=` on interval and sample lists. In a
   project with several sampling sets a drill-sample read needs `set=<id>` or
   `set=all`, even by name. A QC sample's `name=` also finds the lab's bare id
   (geoDB stores a laboratory QC name decorated with its job). `compact=1`
   gives flat rows where a list takes it; a page holds 100 rows unless you ask,
   500 at most (2,000 on `assay-results/` and on lean `drill-samples/` pages).
   `fields=` (comma-separated, named as a row you already read names them;
   `id` is always kept) on `drill-samples/` (also with `shape=modelling`) and
   the downhole lists sends only the columns you need, so a page is smaller
   and a column left out, such as the merged `values`, is not computed.
4. **A whole-table export is for ANALYSING the whole table** (statistics, a
   model, a chart over everything): one file (the client's `export()`, or
   `export_link`), never page after page. Never export a table to check an
   import: the write's dry run answers that.

### Writing many records: the dry run decides

- **The dry run is the authority.** It matches every row against what is
  stored (identity, the Trash, the sample each lab value belongs to, lab QC
  names included, the method's units and detection limits) and answers what
  the write would do. Never rebuild the project in your sandbox to predict
  that, and never export a table to check an import.
- **First pass: the framework, not the data.** Before any data row, check that
  the parents exist and agree: laboratories, methods with their elements,
  units and detection limits, certificates, standards, the set. Read data
  records only to settle one specific doubt, by name (a dozen names, never the
  table).
- **Several record types that depend on one another go as ONE dataset**
  (`"model": "Dataset"` on the records endpoint; `records/describe/Dataset/`
  is its contract): upload one CSV per record type, rehearse them together (a
  parent in one file exists when its children are checked), then write after
  the user's yes, under one Undo. ONE file per record type and set (an
  original logging and its relog are two members, each naming its `set`):
  when the rows of one type mix new records with ones already stored (values
  to add to a loaded job beside new jobs), send that file with `"intent": "upsert"` (a create
  skips what exists). Section `assay-load` of this topic walks through one.
- **Order:** parents first. `records/describe/<Model>/` gives `land_order`
  (`parents`, `order`); a dataset orders its files itself.
- **Report the Trash as it is.** A row that meets a trashed record with the
  same identity warns `record_in_trash`: writing it makes a second record
  beside the trashed one. A row whose parent is only in the Trash is refused
  `parent_trashed`, naming the parent. Either way tell the user and ask
  whether to restore it; never restore it, or re-create it, unasked. To
  restore: the record's `trash` (an `include_trashed=true` read, or the
  refusal's parent) holds the `restore` request; dry run it, show the user
  every record it brings back (a restore returns the whole removal, which may
  hold other records), then send it after their yes. A record removed without
  a batch record has no such request: the web Trash restores it. When the user
  says the rows are new records (a reload after an Undo), send
  `"acknowledge": ["new_records_beside_trash"]`: the write says it once.
- **Show the user the answer, not your own tally:** the counts, every
  exception and warning, `before_writing`; then wait for their yes.

### What the dry run checks for realism

Beyond the contract (types, choices, required fields), the dry run judges
whether the data is believable. Each check is a registered code with its
remedy; a refusal stops the row, a warning lands it and says why. Pass every
one to the user. The list, from the server's own registry:

- `crs_implausible` (refused): The coordinates look like degrees of latitude/longitude but the epsg is a projected system in metres or feet, so they would sit near that grid's origin (ruling R-6).
- `duplicate_in_batch` (refused): An earlier row of the same request has the same identifying fields; the first one is kept.
- `duplicate_stored_key` (refused): Two or more stored records share this row's identifying fields (`offending.ids` names them), so the row was not matched to any of them: it is never written onto one copy at random.
- `interval_invalid` (refused): The interval is impossible: a depth is negative, or depth_from is not less than depth_to (zero length or upside down).
- `interval_overlap` (refused): The interval overlaps another interval of the SAME set in the same hole; within one set intervals may not overlap (never raised for alteration, veins or mineralization, whose rows overlap by design: one mineral / vein type / assemblage per row).
- `other_certificate_row` (refused): The sample name already has an assay row from ANOTHER certificate; this row would merge its values onto that row.
- `beyond_total_depth` (warning): The interval runs past its hole's recorded total depth; the detail names the hole, its total depth and the depth.
- `certificate_date_implausible` (warning): The certificate's analysis date is in the future, or out of order with the same laboratory's job numbers (a later job number dated earlier than most of the lab's other jobs) — "possible day/month swap" when swapping the day and month puts it in order.
- `crs_implausible` (warning): The coordinates look like degrees but the epsg is a projected system, and the writer acknowledged it ("acknowledge": ["crs_implausible"]).
- `date_in_future` (warning): A date is more than a year in the future (ruling R-v4-2).
- `depth_units_implausible` (warning): Depths run past the hole's total depth — the mislabeled-units signature (feet under a metres header).
- `duplicate_parent_other_hole` (warning): The field duplicate was saved, but its parent sample is in a different hole from the hole the duplicate sits in (its inserted-after sample, its own hole, or the samples numbered next to it).
- `other_certificate_merge` (warning): Acknowledged ("other_certificate_row"): this certificate's values land on a sample row another certificate holds, as one sample on two certificates.
- `rerun_kept` (warning): This certificate's value met a stored value of the same sample, method and element from ANOTHER certificate: a lab re-run.
- `survey_dogleg` (warning): The survey station bends the hole more than 20° per 30 m from its nearest station (ruling R-v4-2) — usually a typo, or magnetic and grid azimuths mixed.
- `weight_not_physical` (warning): The sample's dry weight is not above its wet weight.

### Worked example: loading laboratory certificates

**Who parses.** You do, in your own sandbox: geoDB keeps no parser for each
laboratory's report formats on this surface. Read each report (a spreadsheet
export, a CSV, a PDF) into long-form rows: one per sample, element and method,
the value as the lab reported it (below detection is `-1`, its limit kept on
the method: guide topic `assay-values`), its units and its certificate. Guide
topic `assays` (its section on lab file layouts) lists the layout traps: metadata
columns, lab duplicates, over-limit and re-run columns, limits in another
unit, status codes, dates. If the
user would rather not, geoDB's own assistant on the web reads certificates
itself.

1. **The framework, in a handful of reads.**
   - `certificates/?project=<id>&name=<job>,<job>`: which jobs are loaded
     already (`result_count`, `alt_certificate_numbers`). Read assays only for
     a job already loaded: `assays/?project=<id>&certificate=<job>`.
   - `methods/?project=<id>`: each method's elements, units and detection
     limits, against the reports (a different unit or a missing limit is the
     user's call; a trace element reported in percent belongs in ppm: guide
     topic `assay-values`, its section on trace results).
   - `laboratories/` and `standards/` (the reference materials the QC rows
     name), each with `include_trashed=true`.
   - A job billed to another client or project (the report's header says):
     spot-check a dozen of its sample names
     (`drill-samples/?project=<id>&set=all&name=<a>,<b>`, then `point-samples/`
     and `qc-samples/` the same way); if none is in this project, ask the user
     before loading it.
2. **One CSV per record type,** its header the fields
   `records/describe/<Model>/` lists: `Laboratory`, `Method` (one row per
   method and element, with `units` and `detection_limit`), `Certificate`,
   `Standard` and `QCSample` when they are new, and `Assay` (one row per
   value, each certificate's rows together). Upload each as a document (a
   multipart POST to `documents/`: `project`, `document` = the CSV file,
   `category` `OT`) and keep each id.
3. **Rehearse:** POST to the records endpoint `{"model": "Dataset", "intent":
   "create", "project": <id>, "dry_run": true, "dataset": {"members":
   [{"document": <id>, "model": "Method"}, …]}}`, with `qc_mapping` (per
   certificate) when assay rows carry lab QC: a list, one entry per
   certificate, each marker named as its rows name it with its kind (the
   rows' `qc_type`: STD, BLK or DUP), runs and a duplicate's parent;
   `records/describe/Assay/` gives the shape and an example. A laboratory
   reuses its blank and standard names on every job: list them under each
   certificate. Up to 5,000 rows (and 8 MiB of files) answer
   at once; a larger dataset answers 202 with a `dataset.poll` path (absolute,
   on this host): GET it after its `Retry-After` seconds until `status` is
   `done` (the answer is its `result`). **At every poll, tell the user where
   it is** from its `progress`: file `member` of `members` (`model`), and
   `rows_done` of `rows_total`, as one short line or a progress bar. A load
   that is working must never look frozen, and you must never go quiet while
   one runs.
   **Over about 50,000 values, load in pieces:** split the certificates into
   pieces of up to about 50,000 values (each certificate whole, in one piece),
   and dry run, show and write each piece in turn, telling the user which
   piece of how many is running. A piece takes minutes; one huge dataset holds
   the project for far longer, and a problem in it stops everything. Each
   piece is its own write with its own `write_id` and its own undo (newest
   first): tell the user an undo takes back one piece, not the whole load.
   Records every piece shares (laboratories, methods) go in the first piece; a
   later piece that repeats them gets "unchanged".
4. **Show the user the answer.** Per file: the counts, and `exceptions` and
   `warnings` by code with each row's file `line`. For the Assay file, its
   `assay` block: values `linked` to samples by kind (drill, point, QC),
   certificates with something to decide (values already loaded, replaced or
   withheld), `unit_mismatches`, `missing_detection_limits` (by method and
   element), `waiting_for_sample` (values whose sample is not in geoDB yet),
   `other_certificate_rows` (samples whose record another certificate holds:
   rows refused `other_certificate_row`, with the evidence). Those, and a
   `sample_name_ambiguous` warning, mean a sample number may be reused: ask
   the user re-assay or reused number before any acknowledgement. Then
   `before_writing`; the full list is `detail.download`. Nothing is written
   yet. **Fix refused rows first:** a refused QC row usually leaves its batch
   short, so its certificate's `qc_mapping` no longer matches and every value
   of that certificate is refused `qc_mapping_mismatch`. Read the other
   refusals first (`detail.download` has every message in full); fixing the
   one bad cell usually clears the whole certificate.
5. **After the user's yes,** send the answer's `write` body exactly as it
   came. Each file commits in turn, re-checked against what was approved; a
   file that would land differently stops the write, and the answer names
   what landed and what did not (`stopped`; `rehearse_rest` rehearses the
   rest). One `write_id` undoes the whole dataset (a large one's undo answers
   202 like the load, and its handle's "dry_run" says whether that job is the
   dry run or the real undo: when "dry_run" is true, nothing was undone),
   and `records/writes/<write_id>/changes/` lists what it changed: check every
   `updated` record before you report the load. Then read
   `assays-waiting/?project=<id>`: the results still waiting for their
   samples, by certificate (a misspelt name, or a sample file not loaded).
6. **Attach each certificate's PDF** to its certificate: a document upload
   with `attach_to` `{"model": "Certificate", "id": <id>}`.

**With geodb-client 0.3.5 or later:** `record_counts(project)`;
`plan = validate_dataset(project, {"Method": methods_df, "Certificate":
certs_df, "Assay": assays_df})` uploads the files and rehearses;
`plan.summary()` is the text to show; `done = plan.write()` after the yes;
`done.undo()`; after a stop, `done.rehearse_rest()`; and
`upload_document(path, project, attach_to={"model": "Certificate", "id":
<id>})`. With an older client, make the HTTP calls above from your code with
the session key.

### Worked example: a field (portable) XRF export

**Recognise it.** A hand-held analyser's export is one READING per row: a
reading number, the mode, the count time, often the instrument serial and the
operator, then per element a value column and a paired error column (`±`,
`Err`, `2σ`), with `<LOD` where the element was not detected. It is not a
laboratory certificate: loaded as one it reads as laboratory data. Parse it
in your own sandbox and load it as ONE dataset (the steps above):

1. **The session is a certificate** with `source_type` `field_xrf`: one per
   instrument, day and operator, its name carrying all three (so loading the
   same export again finds it instead of making a second), its date the day.
   Name the instrument on it (`instrument`: an existing `FieldInstrument` by
   name or serial number; add one first with its make, model and serial when
   the company has none for this gun), with its mode / calibration and its
   operator (the Certificate describe names those columns).
2. **A method per instrument and mode** (a soil mode and a mining mode on one
   gun are two methods), one row per element with its units: read ppm or %
   from each column header. A method needs a laboratory: ask the user which
   record to file the instrument under (an existing one, or a new one for the
   field crew).
3. **The readings are drill samples at one depth** (`depth_from` equal to
   `depth_to`; a scan along core keeps its interval, `depth_from` below
   `depth_to`) in a sample set of kind `field_xrf`: the member's `set` is
   `{"name": <name>, "create": true, "kind": "field_xrf"}` the first time,
   then just its name. Name each reading `<hole>-XRF-<reading_no>` from the gun's
   own reading number, so repeat shots at one depth stay distinct. The same
   reading sent again (same name, hole and depth) is skipped as already
   loaded; a name repeated in the file, the same name at another depth, or a
   name another sample or session already holds is refused. When the file
   does not say which hole and depth a reading belongs to, ask; never infer it.
4. **Reference materials and blanks shot on the gun** are QC samples (the
   reference material in `standard`), their values in the same session.
5. **The values** are `Assay` rows under the session; send `<LOD` as it is
   (stored below detection).
6. **Keep everything the gun recorded, by default.** Every element's error
   column and the reading's own details (reading number, date and time, count
   time, mode, operator, instrument serial) are stored on each reading as
   custom columns of drill samples: never ask whether to keep or drop them,
   never recommend dropping any. Put them in the plan the user approves ("the
   errors and reading details are kept on each reading"); that yes covers one
   `records/` write of a `CustomFieldSchema` for `DrillSample` before the
   dataset (`create` with the columns as its `fields`, or `update` adding them
   when `custom-field-schemas/` lists one; type decimal for the errors and the
   count time, text for the rest; keys that say what they hold, such as
   "cu_err_ppm" and "reading_no"). Each reading row then carries those columns
   under their keys. The reading number goes in its own column as well as in
   the name.

With the client: `validate_dataset(project, {"Method": methods_df,
"Certificate": certs_df, "DrillSample": {"data": readings_df, "set":
{"name": "<name>", "create": True, "kind": "field_xrf"}}, "Assay":
assays_df})`. Say what you loaded as field XRF, and that reads return it
beside laboratory values, labelled (guide topic `geochem`).
