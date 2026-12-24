# Projects: creating one, its coordinate system, its states, and the Trash

Which company a new project belongs to (always ask), setting up the project's coordinate system, what the Drilling, Field and Holding plans and a Frozen hold each stop, and why deleting a project is reversible.

A project belongs to exactly one **company**, and a person may belong to
several. The company decides who sees the project, what it costs and whose
records it can share (laboratories, methods, standards). **Never pick the
company for the user**, even when only one is offered: ask which company, and
say the company again when you show what the project will be. Creating a
project can raise what the company pays, so only the company's owner, a
company manager with purchase authority, or geoDB staff may create one; a
member without it is told the fix (the owner turns on purchasing for them).

A project's **coordinate system** is its working frame: a **projected** CRS
(a UTM zone or a State Plane, in metres or feet), optionally with a local
origin and a rotation. It is what drill traces are computed in, and every
point record's project-frame copy (`crs_easting`/`crs_northing`) is derived in
it on read. Degrees are not a frame: a geographic CRS (EPSG:4326) can be the
project's *reference* CRS but never its working frame. Setting it never
changes a record's own numbers (its native coordinate and `epsg` stay exactly
as entered). Changing a frame that is already set re-derives every
project-frame copy and recomputes every drill trace, so it is a decision for
the user, made once and on purpose. A project with no coordinate system
cannot compute traces or positions down a hole; the remedy is to set one,
never to guess positions.

A **mine grid** is a local grid (often historic, often in feet) with its own
conversion into a projected CRS. The usual conversion is a **scaled Helmert**:
a pivot point in grid coordinates, a rotation about it (clockwise or
counter-clockwise), one scale (ground-to-grid included), and where the pivot
lands in the projected CRS, plus a vertical offset from grid Z to the real
elevation. Each length has its own unit (international feet, US survey feet or
metres), so ask for every unit and the rotation's direction; never assume them
and never fold a unit into the scale (a pure scale is close to 1). Entering the
parameters re-places every record stored in grid coordinates (`epsg` 0) from
its own grid X and Y; those stored numbers never change. When the project
holds surveyed control points, the dry run checks the parameters against them
(each point's miss and the RMS): a large miss means a parameter, unit or
direction is wrong, so show it to the user before writing. On a mine grid,
collar and survey **azimuths are grid north** (holes are traced in the grid):
convert a map (e.g. UTM) azimuth by the grid's rotation before sending it
(subtract a clockwise rotation, add a counterclockwise one; a true azimuth
also differs from map north by the projection's convergence), and ask when a
file does not say which north it uses.

A project is on one of three **plans**, or on a hold. **Drilling**: everything
works. **Field**: everything except holes or intervals deeper than 100 ft of
hole length (assays and QAQC for samples that already exist are accepted).
**Holding**: keeps the project and its claims records up to date; it can be read,
exported and its claims maintained, but no geology data is added, edited or
deleted (imports, logging, field sync and connected-AI writes are refused), and no
claim is plotted or a plotted claim changed.
**Who each plan is for:** holes over 100 ft belong on Drilling; Field is for
surface work and shallow holes; Holding is for a project where work has stopped. Never suggest moving a project down while work on it continues.
**Frozen**: a hold geoDB applies; sealed, nobody can open, read or export it
until it is lifted. A company on a single-price plan (not per-project) is
offered only **Drilling** and **Frozen**: never offer it Field or Holding. A
plan can change what the company pays: moving up is charged
at once for the rest of the billing cycle, and when it starts a commitment its
confirm names the date the commitment ends; moving down takes effect when the
billing cycle ends, or when such a commitment ends if that is later (access and
billing stay on the higher plan until then). Moving up, and creating a project on a plan, is
approved by the company's billing people: in geoDB on the plan page, from a
connected AI on a one-time link that shows the price first.

**Deleting a project is reversible.** It moves to the Trash with everything
in it and can be restored for the retention window; nothing is purged by an
AI. Before a deletion, say what goes with it (every record in the project)
and that it can be restored.

**Managing projects from outside geoDB** goes through the same records
endpoint as every write, with the model Project, one project per request:
create, update (its name or description), set the coordinate system, set the
state, retract (to the Trash) and restore. Read its contract first. Every one
is a dry run first: the dry run returns what will change and a confirm value;
show the user what will change, wait for their yes, then send the same request
for real with that confirm value. A create that names no company is refused
and lists the companies the person may use: ask the user which one, every
time, even when only one is listed, and name the company again when you show
the dry run. A create may carry the coordinate system (`crs`): it is applied in
the same write, so one Undo takes back both. Setting the coordinate system names
the frame as `base_epsg` (a projected EPSG code), with `origin_x`, `origin_y`
and `rotation_degrees` when the user has them; `projects/<id>/coordinate-system/`
reads it back as `base_epsg` (and `crs_epsg`). A mine grid is entered with
`set_mine_grid` instead, from its stated parameters (its contract lists them);
`projects/<id>/coordinate-system/` reads it back as the `mine_grid` frame.
Changing a coordinate system that
is already set also needs the
user's explicit acknowledgement (change_project_crs). A change that raises
what the company pays is never yours to make: its dry run is refused
`approval_required` with a one-time link, and the person approves it there
(the Writing chapter has the whole flow). Every write returns its Undo handle and
the project's web address; say both when you report it.

**Fetching a project's terrain** (its elevation model, with the satellite and
topographic imagery draped on it) is the Project intent `fetch_terrain`, naming
the project's `id`. The first import of drilled holes with a position starts one by itself
when the person loading them holds the right below; it counts as one of the day's
fetches, so read the 3D link before asking for another. The dry run states the area (WGS84), the source and how it
was chosen, and an estimated size; after the user's yes, the write queues the
same download the Terrain & Elevation page starts and answers `status_read`,
the elevation record to read until it is COMPLETED (usually minutes). It needs
the Manage Elevation right on the project, one terrain job runs per project at
a time, a named `data_source` may be no finer than the automatic choice for the
area (`estimated_size.largest_allowed`), and it is not undoable. The area is the
project's coverage area, else its drilled collars, else its land holdings; to
fetch over other ground, name a map layer in `vector_layer` (its id or name).
`sources_covering_the_area` lists what can be fetched there. Tell the user which
kind the source is: **bare earth** is the ground, a **surface model** follows
treetops, so collars can plot below it. In Canada the automatic choice is bare
earth (lidar where it was flown, else MRDEM, which is modelled where it was not:
never call it surveyed). Heights stay in the datum the source states
(`vertical_datum`); a source with a `credit` needs that credit wherever its
terrain is shown outside geoDB. A finished fetch REPLACES the project's active
terrain, an uploaded survey too: the dry run's `replaces_active` names it, so
tell the user and let them decide.
