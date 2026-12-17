# "QC configuration: blank limits, duplicate limits, excluded elements and approval"

The project's QC judging settings beside its protocol: per-element blank warning limits, per-element duplicate RPD limits, the elements left out of pass rates, and whether results wait for a QAQC review before anything serves them; who may change each, and what a change does.

### What the QC configuration controls

Beside its protocol, every project has one set of QC judging settings:

- **Blank warning limits**, per element (optionally per method, in the units
  of that element's results): a blank above its limit fails. A limit is
  either set by hand or derived from the blank material's background
  (background times a multiplier, five by default); changing the background
  or multiplier re-derives a derived limit, while a hand-set limit changes
  only when a new limit is given. With no limit for an element, a blank the
  laboratory reported below detection passes (it is clean), while a blank
  with a detected value cannot be judged: its verdict is unknown, which is
  missing configuration, not a clean blank.
- **Duplicate RPD limits**, per element, replacing the default relative
  difference a duplicate pair may show.
- **Elements left out of pass rates**: their QC results are still recorded
  and shown, but do not count towards a certificate's pass rate and get no
  verdict row, so a multi-element CRM with every element left out has no verdict
  at all (the verdict read says so). That is the project's own setting, not a
  fault. It is also the answer when someone asks to judge only certain elements.
- **Results wait for QAQC approval**: when on, a certificate's results are
  held back from reads, maps and connected tools until a person has reviewed
  the certificate. Exports and the ODBC tables follow the merge settings' QAQC
  export mode instead: exclude (the held-back results stay out), include with
  status (every result, with a column saying its QC status) or include all
  (every result, no status column) — so an export can carry results still
  awaiting review.

### Who may change it

Each part needs the permission of its area, as on the web: blank warning
limits need the QAQC approval permission; duplicate limits and excluded
elements need the permission to run QAQC; whether results wait for approval
needs the permission to manage the project's settings.

### What a change does

Every one of these settings moves verdicts or what is served: a new or
changed blank limit re-judges blanks, an excluded element changes pass
rates, and turning approval on holds back results that were being served.
The change is shown before it is made, with the certificates already
reviewed that it reaches; review decisions are never changed by it. A
removed blank limit is kept in the Trash and can be put back.

### Changing it through the API

On the records endpoint the QC configuration is a settings model
grant-context lists under `writes.settings_models`, with the intent update
only: one per project, named by the project. Blank warning limits are its
parts, each with an `action` (add, change or remove) and named by its id or
element. Read its describe contract first. The dry run answers `verdicts`
and a `confirm` value: show the user both and send the update with that
`confirm` only after their yes. Every write can be undone. The settings in
force are read at `qc-configuration/`.

When blank readings come back `unknown` because no limit is set (the verdict
read's `blank_limits` counts them, per element), ASK the user for their limits
— an element, its units, the limit — and write what they say. Never pick a
number yourself. You may OFFER a common convention as their choice, e.g. a
multiple of each method's detection limit (the QAQC protocol's
`blank_dl_multiple`); it becomes a rule only when they choose it.

### QC types

A QC type is the label a QC sample carries: a name and a category (a blank,
a standard or a duplicate, each inserted by the operator or by the
laboratory). A duplicate type also names the stage it splits at: field (at
the rig or site), coarse (after crushing) or pulp (after pulverising). The
stage sets how far a duplicate pair may differ (pulp pairs are held tighter
than field and coarse pairs) and splits the duplicate charts. A check assay
of pulps sent to a second laboratory is an operator duplicate split at the
pulp. QC types belong to the company: every project of it shares them.
Adding one needs the permission to create data on a project of the company;
changing one needs the permission to edit all data in the company (or having
created it); moving one to the Trash needs the permission to manage settings.
A trashed type leaves the pickers; the QC samples that carry it keep their
rows. Before a change, say the category and stage you chose and why, and ask
only when the user's words leave them open.

### Changing QC types through the API

On the records endpoint a QC type is the config model `QCType`
(grant-context lists it under `writes.config_models`), with the intents
create, update, retract and restore. A record names any project of the
company (the type lands in that company) and, on create, a name and a
category; the split stage only on a duplicate category. Read its describe
contract first. Retract
needs `confirm` set to retract after the user's yes; its dry run counts the QC
samples that carry the type. Every write can be undone, but undoing the one
that added a type moves it to the Trash: once QC samples carry it, that needs
the permission to manage settings, as a retract does. The company's types
are read at `qc-types/`.
