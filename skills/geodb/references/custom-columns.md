# Custom columns: a project's own fields on its records

What a custom column is, where its values live, who may add, change or remove one, and why removing a column keeps its values.

### What a custom column is

A project can add its own fields to a record type (drill collars, samples,
lithology intervals, point samples, …) beyond the built-in ones: a permit
number, a core-box id, a "vein style" choice list. Each record type has at most
one set of custom columns per project (a **schema**), and each column has a
key (`field_name`: lowercase letters, digits and `_`), a label, a type (text,
number for whole numbers only, decimal, date, yes/no, choice, **multichoice**
(pick several from the list), link, or **calculated** from other columns), and
optional rules (required, default, minimum / maximum, the allowed choices). A
point-sample column may apply to some sample types only.

A column may carry a **unit** (`unit`: "g", "%", "ppm"). It is a label shown
after the column's name ("Wet Wt (g)"); values are stored as entered and never
converted. A logging sheet's "Wet Wt (g)" is the label `Wet Wt` with the unit
`g`.

A record's value for a column is stored on the record itself under the
column's key, so reading the record returns it beside the built-in fields. A
multichoice value is a list of the chosen values. Sent as text, the values are
separated by `;` ("Pyrite; Galena"); each must be one of the column's choices
(a value that is not is refused, and the list is never widened by a write).
ODBC and the exports give a multichoice value as one text cell, its values
separated by `; `.

### A custom column on assays: the sample or the result?

An assay record holds one sample's laboratory results, and a custom column on
assays holds ONE value per sample record: the sample's results on every
certificate share it. Many values people want to tag assays with describe the
SAMPLE itself: a zone, a domain, a rock or lithology code, a sampling program.
Those belong on the sample record (a drill sample, or a point sample for a
surface sample), where the sample's other properties live and where every
later result for that sample will find them.

So before adding a custom column to assays, or filling one, ask the user
which it is: a property of the sample (suggest a custom column on drill
samples or point samples instead) or something about this laboratory result
(keep it on the assay). The user's choice wins; an assay custom column is
fully supported. To tag stored assays, send each sample's name with the
column's value; the results do not need to be sent again. Naming a
certificate as well only checks that the sample has results on it: the value
belongs to the sample and shows on every certificate it has results on.

### Who may change them

Adding, changing, reordering or removing columns is a project setting: it
needs the project-settings permission (owners, managers and project admins
hold it). Anyone who may add records may fill the columns in.

### What removing a column does

Removing a column takes it off forms, tables, exports and every read, the
API's included. **The values already stored on records are kept** (hidden, not
erased), so restoring the column (or undoing the removal) brings it back
exactly as it was, values included. A column that holds values
cannot be renamed (the values are stored under its key); changing its type
converts the stored values where it can and keeps the rest as they are, and
dropping a choice that records use leaves those records' value in place (or
moves them to a choice you name). Both of those rewrite stored values, so ask
the user first.

Every export carries every live custom column, empty where a record has no
value, and never a removed one.

### Changing custom columns through the API

The model is `CustomFieldSchema` on the records endpoint, with the intents
create, update, retract and restore; read its describe contract first. A
schema is the parent and its columns are its `fields`. On an update each
column carries an `action` (add, change, remove, or restore to bring one
removed column back with its values) and is named by its `field_name` or its
`id`; `order` lists every column once, in the new order. Run every change as
a dry run first, tell the user what it will do, and send it for real only
after they agree. Every write can be undone, but an undo reverses the whole
write: to take back only part of one, send a new update instead.

### Custom drill tables: a downhole table of the project's own

A custom drill table (`CustomIntervalType` on the records endpoint) is a
downhole log the built-in families do not cover: ONE main column, either a
list of values (categorical: an oxidation state, a weathering grade) or a
number with a unit (numeric: a density, a wavelength), plus any extra columns,
which are custom columns scoped to that table alone. A table logs INTERVAL
rows (from / to) or POINT rows (one depth). Its rows may sit in logging sets
of its own (a set belongs to one table, or to none). Every live, active table
is its own ODBC table `ci_<code>` and its own export (POST exports/ with
model `drill_custom_intervals` and `custom_table` = its code or id); the mixed
`drill_custom_intervals` table keeps every table's rows for older readers.

A custom drill table is ONLY for a log no built-in drill table covers
(lithology, alteration, mineralization, veins, structures, RQD and
recovery, samples, QC samples). Before making one, read the project's rows in the
built-in tables: logging that already lives there is where new logging of
the same kind goes, and a column a built-in table lacks is a custom column
on that record type, not a new table. A wide sheet with a column group per
mineral or per vein type maps onto the built-in tables: one alteration row
per alteration mineral, one vein row per vein type, and ONE mineralization
row per interval listing every mineral with its percent (the guide topic
logging-templates shows how).

Setting one up: read the describe contract of `CustomIntervalType`, send the create
as a dry run, show the user the table it would make (name, main column,
depths, values, columns, sets, Quick Log tab) and send it for real only after
their yes; then load rows into it as `DrillCustomInterval` records naming the
table (`type`). Renaming keeps the code, so the ODBC table and the Quick Log
tab keep their names. The main column's mode and the depth mode are fixed once
the table holds rows (`config_locked`): a new shape is a new table. A value
rows still carry is never removed, and a table live rows still use is never
retracted (`record_in_use`). Every write has its Undo.

A table's column takes `visible` false to be hidden from its grid, Quick Log
tab, row form, export and ODBC table (never a required one); its label is
its `display_name` and its place the `order`. A table's own logging sets are
made with it (`sets`), and one may be named as its `default_set` in the same
record. To rebuild a customer's whole logging template, see the guide topic
logging-templates.

**Formula columns.** A value worked out from other columns of the same row is
a formula, never typed. A table's extra column can be a calculated column, and
a numeric table's main column can be a formula too: it is worked out on every
write and stored, so every read, export and ODBC table returns the same
number. A formula uses the row's other columns, the interval length, numbers,
the four arithmetic operations and parentheses, rounding to a number of
decimals (half away from zero), the absolute value, the largest or smallest of
several values, the first value that is not blank, and a condition; a missing
input or a division by zero leaves the value blank, never 0. A formula may use
another formula column of the same table, never in a circle. Example: a
specific gravity table with a dry weight and an underwater weight works out
dry / (dry - underwater), rounded to two decimals and blank unless the
underwater weight is the lower, so 2398.9 g and 1517.2 g give 2.72. Log the
inputs, never the result: a row that sends a different value for a formula
column is refused, naming the columns to send. Turning a formula on over
stored rows works them out again: the dry run counts the typed values it would
replace or clear, a confirmation applies them, and Undo puts them back.

**A table with no depth** (`depth_mode` "table") holds rows that are not down
a hole: cost or cut-off scenarios, a rig schedule, a rate list, anything the
project keeps as its own rows. Its rows send no depth; a hole (`bhid`), a date
(`date_collected`), a `sample` and a drilling `contractor` (each by name) are
optional references. It has no natural key, so a row is matched on its `id`,
its `uuid` or the `external_id` it was first sent with (send the same
`external_id` again to update it). It is never a Quick Log tab and is not drawn
on the strip log or in 3D; it is its own ODBC table `ci_<code>` and export
like any table. Order of choice: a built-in table first (check the project's
existing rows and the drilling records before anything else), then custom
columns on a built-in table, and a custom table only for what no built-in
table covers; a table with no depth only when the rows truly have no depth.
