# Drilling: the programme, drill intercepts, and sampling passes

Daily shift reports, rigs and contractors; how drill intercepts are chosen and length-weighted (never a grade cutoff); why a hole can carry two samples over one interval.

**DSR = Daily Shift Report** — ONE row per rig per shift, or per crew with no rig
(a support crew, a standby day: `drill` and `contractor` may be null) (`DailyShiftReport`).
NOT "Drill Site Record", NOT permitting, NOT a LandHolding. The subsystem:
- `DrillingContractor` — a drilling company hired by this operator (company-scoped).
- `Drill` — one rig asset of a contractor (`rig_number`, `drill_type`; company-scoped).
- `DailyShiftReport` — the DSR: project, drill, contractor, `shift_date`, `shift`
  (day/night), hole (`hole_id` text + optional `hole_collar` link), crew
  (`driller_name` / `helper_name` / `supervisor_name`), `start_depth_m` /
  `end_depth_m`, `status` (draft/submitted/approved).
- `DSRActivity` — line items inside a DSR: `activity_type` (drill/trip/casing/
  survey/maintenance/standby/move/safety/other; project-custom types via
  `activity_type_custom`), `duration_hours`, `depth_from_m`/`depth_to_m`, notes.
- `Consumable` + `DSRConsumableUsage` — the project catalog of materials + the
  per-DSR usage rows (`quantity`).
A "cutsheet" in the drilling-management sense is the RC cutsheet document — a
different thing from an import file that happens to be called a cutsheet.

- DSRs are created RIG-SIDE: a driller fills the shift form on the drilling web
  pages, or a photo of the paper form is scanned into a DRAFT DSR from the
  import page. **There is NO contract→DSR path.** A drilling CONTRACT governs
  the engagement — it maps to a DrillingContractor + Drill setup and, for its
  prices, a rate schedule — never to DSR rows.
- **Contractor isolation is a real permission boundary.** Drill-only users are
  scoped to ONE DrillingContractor and the server scopes every drilling read to
  it. Never offer a cross-contractor comparison to a contractor-scoped user —
  a read that comes back narrower than expected is the isolation working, not
  missing data.

Meters drilled = end depth − start depth per DSR; depths may be empty. A
negative meters value is a data-entry flag worth surfacing, not clipping.

### What a drill hole needs to draw correctly in 3D

Check a file for these before you load it, and ask for what it lacks then: the
gap is a question now and a broken picture later.
- **Where:** easting and northing (or longitude and latitude) AND the coordinate
  system they are in. A file that does not state it is asked about, never guessed.
- **How high:** the collar elevation, with its unit. A hole with none stands on
  the project's terrain, flagged as such; an elevation of 0 is drawn at sea level,
  so never load a missing elevation as 0.
- **How deep:** the total depth. A hole with none draws only its collar.
- **Which way:** downhole surveys, or the collar's azimuth and dip for a straight
  hole. With neither, only the collar draws.
- **The dip's sign:** geoDB draws a negative dip down. A file whose dips are all
  positive usually means "down" and has to be loaded with the sign reversed: ask,
  because underground holes are really drilled up.
- **The azimuth's north:** grid, true or magnetic. They can differ by many degrees.
- **The depth unit:** state feet or metres. Feet loaded as metres draw a hole 3.28
  times too long.

Merged grade reads return `depth_from` / `depth_to` / the hole name / one column
per element. Below-detection values in a MERGED read are **ALREADY substituted**
per the project's Assay Merge Settings (half the detection limit by default) —
do NOT substitute them again, and do not treat the substituted value as a real
measurement.

**Choosing boundaries is THE JUDGEMENT CALL, and never a grade cutoff.**
Real intercepts routinely OPEN AND CLOSE BELOW their own internal average and
swallow internal waste: a validated intercept can open on a sample barely above
its own average, close on one below it, and carry a below-detection sample in
the middle. **No threshold reproduces that.** A cutoff produces a
fluent table that is wrong in a way the reader cannot see — and these tables
go into public disclosure. Look at more than one scale: the broad envelope AND
the tight high-grade cores inside it; one scale alone reliably misses the other.
PROPOSE boundaries and say why you drew each one; the geologist rules. If the
user gives you boundaries, use theirs exactly.

**Length-weight with one tested implementation — never hand-rolled
arithmetic**, which gets a different answer every session. **ALWAYS read the
coverage and say so when it is below 1.0** — it is how you tell a real
intercept from a little assay stretched across a long span. Coverage ABOVE 1.0
means overlapping sample support; say that too, do not round it to "100%".

**The conventional nested shape.** Whole-hole row first, then `incl.`
(a sub-range of its parent) and `and` (a further separate interval in the same
hole), re-weighted over the narrower span. Report every element the user asked
for — dropping silver from a silver-bearing table is a silent omission, not a
simplification.

**Reading intercepts without re-deriving them.** geoDB serves the two halves
of an intercept table as reads, so your numbers match the ones geoDB reports:
(1) a hole's merged grades for ONE sampling pass — the project's export pass
unless you name another — with below-detection values already substituted
per the project's merge settings; (2) length-weighted intervals over the
boundaries you send, each with its coverage, in the nested order you give
(the hole row, then `incl.` / `and`). **There is no cutoff parameter, and a
request that names one is refused**: read the grades, propose boundaries the
way a geologist draws them, say why, and let the geologist rule. Report every
element asked for, state coverage below 1.0, and never call downhole length
true width.

**Where a depth is in space.** A hole's desurveyed trace (from its collar and
survey stations, minimum curvature by default) and the position at any depth
down it are served by geoDB in LABELLED frames: the project's local grid
(offsets from its origin, possibly rotated, in the grid's own unit), the
grid's base coordinate system, and WGS84 (elevation in metres) — never the
hole's own `epsg`. Each read names which numbers are in which frame; never
plot one frame against another. Interval records carry local-grid positions
at their from/to depths, with WGS84 copies. Read these instead of desurveying
yourself;
a hole with no survey stations has no trace to read, and you say so rather
than assuming it is vertical.

⛔ Do NOT convert grade units in prose (g/t ↔ oz/ton) — an arithmetic slip in a
press-release sentence is the same class of error as a hand-rolled composite.
⛔ Do NOT state true widths unless the user gives you the zone orientation:
downhole length is not true width, and dip alone does not determine it.

A drill structure's `alpha` and `angle_to_ca` (angle to core axis) are ONE
measurement: the two columns hold the same value, so either one filled, or both,
says nothing about whether the structure is oriented. Orientation is read from
`beta` (the rotation around the core axis) and the `confidence` code (0 no
orientation, 1 solid line, 2 inferred line), never from which angle column is
filled. Do not map `alpha` and `angle_to_ca` as two different angles.

A drill structure is identified by its hole, its depth and its feature type, so
a vein and a fault logged at one depth are two records. The feature type is the
project's structure list entry: its code or its name both name it ("FLT" and
"Fault" are one type). A row sent WITHOUT the feature type matches the one
structure at that hole and depth; when several are logged there it is refused,
naming their types: ask the user which one. A new structure needs its type.

A sampling PASS is one physical sampling of a hole. A second pass over the same
ground is normal cost-control design: Au on every 5-ft bag (gold is nuggety) AND a
48-element ICP suite on 10-ft composites of the pulps (that signal varies slowly, and
it halves the bill). Both are REAL samples — their own lab IDs, their own certificates,
often a different lab a week later. A composite is NOT a duplicate, NOT QC, and NEVER
derivable from its members (the average of two Au values is not an ICP result). ⛔ Never
"clean up" a second pass by deleting rows — that destroys assay values. Every drill
sample belongs to exactly one pass (the project's `default` pass unless told
otherwise); a pass carries a kind — primary / composite / metallurgical (bulk) /
resample (re-split) / historic / other / field XRF (`field_xrf`: hand-held XRF
point readings, which belong in a pass of this kind and are refused anywhere else;
a zero-length row loaded into another pass is flagged; never the default).

**THE RULE, one sentence:** within one pass, in one hole, intervals must not overlap
(1 mm); across passes anything goes; sample NAMES stay unique per project regardless
(a lab ID names one physical bag).

**Three reads — say which one the user is looking at:**

| Surface | Reads |
|---|---|
| ONE sequence — Leapfrog / the ODBC interval table, the 3D viewer + grade shells, map drill traces, compositing / intercept tables, Quick Log start-depth auto-fill | ONE pass: the project's EXPORT pass (Project settings → Data Export & ODBC → "Drill Sample Set"), else the default pass — NEVER passes merged. A 3D or map drill layer can pick a different pass of its own. |
| Listers — the DrillSample grid (its "Pass" column), CSV/XLSX (a `sample_set` column), the Quick Log roster (badged), the API list, strip-log sample tracks (a pass filter) | EVERY pass, named. |
| Putting EXISTING rows into a pass | a staff-reviewed PROPOSAL, never a direct write. |

So "my ODBC table has fewer rows than the grid" is these two reads disagreeing ON
PURPOSE: the table serves the export pass, the grid lists every pass. Which pass is
"primary" for export is the CUSTOMER's call — offer the settings page, never pick it
for them silently. Length-weighting refuses overlapping input, so scope to ONE pass
before compositing.

**A table of samples with their assays takes the export pass**, unless the user asks
for another pass or for every pass; say which passes you left out. The list reads
return every pass, so a density or metallurgical pass read into an assay table looks
like samples with missing results.

**Specific gravity is calculated, never stored.** A drill sample's specific gravity
comes from its `dry_weight` and `wet_weight` (dry / (dry - wet)) whenever it is read.
To record it, send the two weights. A value on its own cannot be kept, even when the
project has a custom field of that name, so say that instead of offering to save it.
A density measurement on a short piece of core is a very short interval in its own
pass, which keeps it clear of the assay intervals.

**A blank grade is not no recovery.** A sample with no assay may be collected and not
yet sent, or at the lab. Read its lab status, and ask the user before you mark, flag or
code any row as no recovery: only they know which intervals recovered nothing.

The export pass is set in ONE place: **Project settings → Data Export & ODBC →
"Drill Sample Set"**, the customer's own choice (it decides what Leapfrog, the 3D
viewer, the map and every composite READ). It is NOT on Assay Merge Settings: that
page governs how assay VALUES merge, not which sampling pass exports. When a user
says *"just pick the primary one"*, describe what each pass holds so the choice is
easy, and send them to that setting.

A drill-sample import that would overlap the target pass — or re-use an existing
interval under a NEW name (a re-split? a re-import with renamed IDs?) — is refused
as a QUESTION with nothing written: counts per hole, the conflict classes, sample
pairs. The passing paths: a NEW pass (named, with its kind — a guessed kind is a
wrong label forever), an EXISTING non-default pass, or fix the file. An unknown pass
name is refused, never created silently. Ask the user what the pass IS before naming
it. ⛔ Never answer the ask by dropping rows into the default pass.

**Renaming a drill hole.** A hole named wrong is corrected in place: logging, samples
and assays point at the hole by id, so they follow it. ⛔ Never delete it and create it
again under the right name; that risks splitting its logging across two records. The
web page: open the hole from the Name or ID column of the drill collars table, then
**Edit Collar Data**. Say what a rename reaches: a field phone takes the new name at
its next download, but one holding unsynced edits under the old name can re-create the
old hole when it uploads, so crews sync first; tools outside geoDB that hold the old
name read it as a new hole. A name another hole holds, the Trash included, is refused:
ask which hole is right.

Through the records gate: `update` on `DrillCollar` with the hole's `id` and the new
`name` (dry run, the user's yes, the write; Undo puts the old name back). The result
carries a `hole_rename_effects` warning: say it. Only a hole renames this way; every
other record's identifying fields stay `rekey_refused`.

**Moving EXISTING rows into their own pass** ("put my composites in a Composites
pass") is a staff-run PROPOSAL: a dry run sweeps the default pass for rows that
CONTAIN ≥2 others in the same hole, reports each with the NAME convention that matched
(joined ids, a range, a stripped suffix …), writes a CSV a human reads, and only then
applies — with a snapshot and a revert. It proposes, never classifies silently; a
name pattern is never proof, and containers with NO naming signal (`geometry_only`)
are EXCLUDED — a single container spanning hundreds of metres over dozens of rows is a
logging error, not a composite. ⛔ Never invent a threshold for "this looks like a composite".

**"My validator says thousands of overlaps."** Before calling it a data error, ask whether the
project's composites still sit in the DEFAULT pass — overlaps are counted PER PASS, so
an unclassified composite pass reads as thousands of containment pairs; once the
composites move, the residual is a handful of exact duplicates, which ARE a data
question.

**New catalog values need the user's yes.** A logged row that names a
lithology, alteration, vein type or other catalog value the project does not
have yet is refused, naming the value: ask the user whether it is a new
entry or a misspelling of one the project has. Only once they say it is new,
send the same rows with `"acknowledge": ["create_catalog_entries"]` (the
entries are created with the write, and Undo removes them with it).

**Drilling operations: common tables first, custom columns next, custom tables
last.** geoDB has defined tables for a drill programme; use them before
anything else, because they are indexed, rolled up and priced:
- `DailyShiftReport` — one record per rig per shift: date, shift, rig,
  contractor, hole, depths, metres drilled and recovered, crew, `core_size`,
  `activities` (hours by type, including reaming and conditioning), consumables,
  and three line lists: `bits` (a bit or reamer by serial number, metres cut),
  `casing` (size, from, to, left or pulled) and `events` (stuck or lost rods,
  caving, lost circulation, breakdown, other; depth, hours lost). A shift is
  time, not an interval: no hole, no depth or zero metres is normal.
- `HoleSegment` — a hole's method and size by depth (an RC pre-collar, then a
  diamond tail at HQ, then NQ), on planned and drilled holes alike.
- `RateSchedule` — a contractor's rates from a start date: per metre (by depth
  band, method, core size), per hour (by activity, standby apart), per rig-day,
  lump sum. Rates only: no invoices, payments or bank details.
- `DrillBit` — the company's bits and reamers by serial number.

A contractor's daily export maps onto shift reports: one sheet row per rig per
shift becomes one record with `external_id` = the contractor's own shift
number; each "<activity> hrs" column becomes an `activities` entry; bit,
casing and incident columns become the line lists; a column with no field goes
to `extra`, or to a custom column once the project adds one (Tables & Logging
Setup) because the user wants it searchable. Only a log that fits none of these
tables becomes a custom table. Dry-run first and tell the user what the write
adds to the rig, contractor, bit and activity lists.

Productivity and cost are COMPUTED, never stored: read `drilling-operations/`
(grouped by rig, contractor, hole, core size, method or month; a rig-day is one
calendar date on one rig). With `costs=true` (only for people who may see the
project's rates) it prices shifts with the schedule in force and lists which
rate lines matched and which work found no rate, or two equally specific rates:
that work is NOT priced. Quote cost per metre together with the unpriced work;
never fill a gap with a rate of your own.
