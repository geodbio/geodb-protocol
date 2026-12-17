# Assay range configurations: colouring and compositing one element's values

What a range configuration controls (colours and sizes on maps, sections and 3D; optional compositing), who may change it, and what removing it does.

### What a range configuration controls

A range configuration colours one element's values on maps, cross-sections
and the 3D viewer: a list of value ranges, each with a colour, a marker size
and a label, plus a colour for values outside every range. It reads values
through one set of merge settings (so units and the duplicate-assay rule are
set there), and it can composite samples to a fixed length first. Ranges in
one configuration may not overlap. Its id is also how a merged or composited
sample read names the configuration to apply.

Each range's **size** is how big its values are drawn: the width of the disk on a
drill trace in 3D, and the marker or line width on maps. It is a whole number from
1 to 50, not a length (on maps it is pixels; in 3D each step is 0.2 of the project
grid's length unit of disk width: 0.2 m, or 0.2 ft on a feet grid). Giving higher ranges bigger sizes makes the high grades stand out; equal
sizes draw every disk alike. A map layer can override sizes for itself, and the 3D
viewer's own radius setting scales every disk in one view without changing the
configuration. Only active configurations are
drawn; when one element has several, the 3D view uses the first by name, while a
map layer names its own.

### Who may change it

Creating a configuration needs the permission to add data; changing or
removing one needs the permission to edit all data, or to have created it.

### What removing it does

A removed configuration goes to the Trash with its ranges and comes back
whole with a restore. Removing one range from a configuration also keeps that
range restorable.

### Changing it through the API

The model is `AssayRangeConfiguration` on the records endpoint, with the
intents create, update, retract and restore; read its describe contract first.
Its ranges are its `ranges` — the same key a read returns them under: on a
create a list; on an update each carries an `action` (add, change or remove),
and change or remove name the range by its `id`, so a read range can be sent
back with an action. Run every change as a dry run first, tell the user what it will change,
and send it for real only after they agree. Every write can be undone.
