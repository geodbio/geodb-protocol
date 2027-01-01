# Assay values: below detection, over range, and laboratory statuses

How a below-detection result is stored (the `-1` sentinel) and why it is never a grade, where detection limits live, what over-range values and lab statuses mean, when a substitute has already been applied, how to spot a unit error, and why trace results are stored in ppm rather than percent.

### Below detection is a state, not a number

A laboratory's "less than the detection limit" result is stored as the
numeric sentinel `-1`, whichever way the lab wrote it (`<0.005`, a negative
number, BDL, ND, "not detected") and through every door: not NULL, and not 0.
"N.D." or "N/D" is the exception: it can also mean "not determined", so it is
never stored until the user says which the laboratory meant. It means the lab
measured less than the method can resolve, so there is no measured value.
Report it as "below detection", with the detection limit when one is known;
never as a grade, never as zero, never as a negative number, and never
averaged in with real results.

### Where a detection limit comes from

A below-detection value's threshold is resolved in two tiers. Most methods
have a FIXED limit per element, on the method's per-element row (`element`,
`detection_limit`, `upper_limit`, `units`), never on the assay row.
A FLOATING-limit method (`is_floating_dl`, e.g. photon assay) reports the
lab's "<X" threshold per sample instead, in the sample's
`detection_limit_per_sample`. So the limit is the per-sample value for a
floating-limit method's results, else the method's per-element limit (a
limit a laboratory wrote in a "<x" is not stored per value: it is the
method's, and an import says when a reported limit was kept nowhere); a read
that carries
`detection_limit` beside each value has already resolved this. Only when
neither exists is the magnitude unknown: say so rather than guessing one.

A missing detection limit is a conversation, not a guess. When a merged read,
an export or the assay-results read names (method, element) pairs under
`no_detection_limit`, those below-detection results have no limit on file:
exports and intercept tables write them as 0 (they look like real zeros) while
sample reads, composites, 3D and maps leave them out. Tell the user which
pairs, and offer to set each limit on its method once they give you the
laboratory's figure. Never invent one.

### Over range is a floor, not a measurement

A result above the method's upper limit (`>10000`) is stored as that number
with `above_det_limit` set. The true value is AT LEAST that much: report it as
"over range (at least …)", and treat any average that includes it as a lower
bound.

### Laboratory statuses are not missing results

A cell reading insufficient sample, listed-not-received or not analysed is a
laboratory STATUS, not a measurement and not a gap: there is no value. The
first two are recorded on the assay as a status code; "not analysed" has no
status code, so it is counted (in the import's report) but never stamped on
the row. Never report those samples as missing results, and never fill them.

### Substitution is a project setting, applied once

The stored value of a below-detection result is always the sentinel, and a
raw (unmerged) read returns it as such. Merged grade tables and exports apply
the merge settings' one below-detection rule, the same for every element: a
fraction of the detection limit (half by default; a custom fraction when the
settings name one), the full detection limit, zero, or excluded (the value is
left out, blank). When a below-detection result has no limit at all (neither
a per-sample nor a per-element one), exports and intercept tables write it as
0 (a stand-in, not a measurement) while sample reads, composites, 3D and maps
leave it out; the answer names those method and element pairs. So a value you
read from a merged table or an export has ALREADY
been substituted, and is never substituted again. When you compute statistics
from raw values, use the project's substitute rather than dropping
below-detection samples (dropping them biases the low tail), unless the user
asks to exclude them, and say which you did.

### Read a value against its method before trusting its unit

A unit error does not look like an error: it moves every value by an exact
factor and leaves a tidy table. As units, 1 ppm = 1 g/t = 1000 ppb (so a
value in ppb is a thousand times the same value in ppm) and 1 % = 10 000 ppm.
Before any statistic, read
each element's values beside its method's detection limit and upper limit
(the method's per-element row, in the method's units) and beside the range
that element plausibly takes in rock:

- **The ppb-labelled-ppm signature:** values about a thousand times the
  element's usual range, whose smallest detected values sit near a thousand
  times the method's detection limit, with nothing between the limit and
  there (gold in ordinary drill core reading tens to thousands of "ppm").
  That is a ppb result stored under a ppm label.
- **The reverse, ppm stored as ppb:** most values at or below the detection
  limit and grades a thousand times too low for the rock.
- **Detected values below the method's own detection limit** (or, for a
  floating-limit method, below the sample's own limit): the limit or the unit
  is wrong for those rows.
- **One element on two methods disagreeing by about a thousand times** over
  the same samples: one of the two carries the wrong unit.
- **A percentage above 100, or ppm above a million:** physically impossible;
  a unit or decimal error.

When you see one, REPORT it: the element, the method, how many values, and
the evidence (the ratio to the detection limit, the range you expected).
Never rescale, relabel or drop the values yourself, and never compute a
statistic over the suspect rows as if they were right. The fix belongs to
the user (correct the method's unit, or re-import), because a unit corrected
in one answer is still wrong in every export and every other reader.

### Trace results belong in ppm, not percent

geoDB keeps an assay value to 4 decimals. A trace result the laboratory
reports in percent loses digits there: 0.00479 % is stored as 0.0048, and
0.00012 % as 0.0001. In ppm the digits stay: percent times 10 000, so
0.00479 % is 47.9 ppm. Ore-grade percent results stay in percent.

A unit belongs to the method and element, never to one value: each method
holds one unit per element, and every value under that pair is read in it. A
row that states another unit is refused, never converted; a row that states
none is taken to be in the method's unit. So, before loading:

1. **Read the method's units** for those elements. Already in ppm: convert
   the results (times 10 000) and load them.
2. **Not in geoDB yet, or in percent with no results stored in any project:**
   tell the user the certificate says percent, that ppm is an exact
   conversion which keeps the digits, and get their yes before changing a unit the certificate
   states. Then set the element to ppm on the method first, with its
   detection and upper limits converted too, and load the converted results.
   A below-detection result converts by its limit (`<0.001` % is `<10` ppm);
   a `-1` is a flag and is never multiplied.
3. **In percent with results stored:** never change that unit to fit the new
   results. It converts nothing, so every stored result would read 10 000
   times too low. Ask the user: keep percent and accept the rounding, or
   load these results under a separate method that reports the element in ppm.

Never mix units under one method and element. Merged tables and exports can
show either unit whichever one is stored.

### Correcting stored values

Change a stored value only when the user asks, after a dry run they have
seen. One value is an update naming the record (by its id or its name) and
the value's `element` (a water result's `parameter`; its `method` too when
the record holds that element by two methods), with the new `value`, or on
a method or standard its `detection_limit`, `upper_limit`, `std_dev_1sd` and
so on. Only what you send changes, and Undo puts it back. Renaming an assay
by its id moves its results to the sample of the new name, or unlinks it
when no sample has that name; tell the user which, as the dry run says.

A unit error is ONE correction over every value it touches, not one change
per sample: an update naming the `certificate`, the `element` and the
values' true `unit`, and no sample. It converts nothing by itself. When only
those values carry the unit label, the label moves and the numbers stay.
When other certificates share the label, it is refused, naming them, and the
user chooses: convert these numbers into the stored unit (an explicit
acknowledgement the refusal names), or change the method's own unit, which
relabels every value that method carries. The dry run shows how many values
change, before and after for a few of them, and which QAQC verdicts the
change reaches; those verdicts are not changed. A value a stored record does
not hold yet (a new element on a stored sample) is added by sending its row
again as an upsert; Undo removes exactly the values that write added.
