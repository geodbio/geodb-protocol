# Views: showing the user their data in 3D, and handing them the link

What a 3D view is (targets, angle, layers, colour), how to frame "the holes with the new assays" by ids instead of coordinates, a link versus a saved view, and what to tell the user when the scene is still building.

### What a view is

A **view** is what the 3D viewer shows when it opens: the **targets** it is about,
what it does with them (**highlight** them, **isolate** them so only they draw, or
**hide** them), the camera **angle**, which **layers** are on, and what the assays
are **coloured** by. A view is described in words and ids; the viewer does the
drawing. Looking at a view never changes the project's data, its colour ranges or
anyone else's screen.

A view opens in the user's own browser, on the project it names, with the user's
own login. A link to a view grants nothing: a teammate who opens it sees the same
view; someone who cannot see the project sees the normal refusal page and nothing
about what the view was about.

### Targets: name what the view is about, by id

Targets are ids from what you have already read, never a place on the ground:

- a list of drill holes;
- a **certificate**: the holes whose samples it assayed. "The holes with the new
  assays" is the certificate that just came back;
- a **submittal**: the holes of the samples sent in that batch;
- a **logging set** (lithology, alteration, a sampling pass…): the holes logged in
  that pass. "The new logging" is its set, or the list of holes just logged. A
  logging-set target also **draws** that set (next section);
- a **grid filter**: the same filter the user would type on the drill-hole or
  sample grid (a hole-name pattern, a grade range on an element).

A target that is not in the project, was deleted, or never existed gets the same
answer, and it is left out of the view. Check the ids against your own reads and
tell the user what was left out.

### Which logging set the drilling draws

A project can keep several logging sets per kind of interval (a first logging and
a relog, two sampling passes). The viewer draws ONE set per kind: lithology,
alteration, the sampling pass the assays come from, and custom intervals. With no
choice it draws the project's export set (Project Settings), else the default set.
A project whose default set is empty and whose logging sits in another set draws
grey traces with no lithology: that is the set, not the rendering.

Choose the set in the view, never by changing the project's export set (that
moves every export and every connected tool too): a logging-set target draws its
set and frames its holes; to keep the whole project in view and only choose what
draws, name the set as a **set to draw** instead. One per kind; a choice is part
of the view, so a saved view keeps it. In the viewer the user switches it from the
part's style menu, which lists each set with its interval count and says when the
drawn set is empty and which sets hold rows.

### Angle, not coordinates

The camera frames the targets by itself. Name only the angle: **plan** (looking
straight down, north up), **ne30** · **nw30** · **se30** · **sw30** (looking north-east,
north-west, south-east or south-west, 30° down), **section-n** or **section-e** (level,
looking north or east). "Looking north-east" is ne30, which is also the default view,
so a link that looks north-east names no angle at all. An azimuth (the direction the
camera looks toward, degrees clockwise from grid north) and a plunge (degrees below
horizontal) work too. Never compute a camera position.

### Colour and layers

Colour the assays by an element and the viewer draws them with the project's own
colour range configuration for that element (topic `assay-ranges`): each range's
colour AND its size, which in 3D is the width of the disk drawn on the trace. So
"make the high grades bigger than the low" or "change the colours" is a change to
that configuration's ranges: it changes maps, sections and 3D for everyone on the
project (a map layer with its own size overrides keeps them), so dry run it and get
the user's yes. "Make every disk bigger" in one view needs no write: the viewer's
assay radius setting (Radius, times the size) scales them all. When one element has
several active configurations, the 3D view uses the first by name. A project without
a colour range for that element keeps the default colours; say so, and that a colour
range is set up on the assay colour ranges page. Layers
are switched on or off by name (drilling, terrain, point samples, land holdings,
water, cross sections, structures, surfaces, block models) and the drilling's own parts (traces,
collars, assays, lithology, alteration, custom intervals, pads, planned holes).
Surfaces are the project's mesh layers (grade shells, uploaded meshes): the project's
3D opens with them on when one is enabled, and they usually sit under the terrain,
so turn the terrain down or off to see them.

### Downhole tracks: data drawn on the holes, side by side

Any downhole data the project holds can be drawn ON the holes as tracks: RQD and
recovery, spectral mineral abundance, assays, veins, mineralization, lithology,
alteration, custom drill tables, and from the shift reports penetration rate,
drilling problems, bits, casing and how each depth was drilled. First read what
the holes can show: each source and field with its rows, depth span, value range
or categories, and the names a list parameter takes (`choices`). Then YOU choose: which tracks, which
classes make "clay" (sum the spectral `geounits` you judge to be clays; geoDB has
no fixed group, and quartz or calcite never are), the ramp and the range. A view
carries them as `tracks`: a list of `{"source", "field", "label", "display":
{"mode", "layout", "ramp", "range"}}` (plus the list parameter a field
`requires`), or `{"arrangement": "parallel" | "single", "items": [...]}`.
`mode`: `paint` colours the hole itself (one track), `sleeve` sits beside it
(`layout` ribbon or tube; several side by side), `radius` thickens it (one
track), `markers` show events at their depth. A track the project cannot draw is
refused naming what exists. Shift-report sources never appear in a published
view. Say which classes you summed and why.

`GET /api/v2/downhole-tracks/?project=<id>` is that read (`holes` narrows it to
named holes); `tracks` on `projects/{id}/view-link/` or in a saved view's `view`
draws your choice.

### A link, or a saved view

A **link** describes a view without saving anything: hand it to the user and it
opens on that view. A **saved view** is a named view of the project with a short
link of its own: every member who can see the project finds it in the viewer's
Views list. Save one when the user asks to keep or share a view; a saved view can
be removed (to the Trash) and brought back.

### When the scene is still building

Terrain starts by itself once per project: when its first drilled (not planned)
holes with a position are imported, by a person who holds the Manage Elevation
right on the project. Later loads never start it again. After that, a person with
that right opening the 3D view in their own browser fetches terrain when the
project has none, and drill holes with surveys are traced then too. Reading a link
never starts either; an AI connection starts any other terrain fetch only with the
Project write `fetch_terrain` (dry run first, guide topic projects). The answer
says what is still building ("traces are building for 15 holes", "terrain is
still building"). Pass that on to the user: the view opens anyway and fills in
when the traces and terrain land, usually within minutes.

A project with **no elevation model** says so in `notices`, and `notice_details`
gives the same notice with a `reason_code` and a `remedy`:
`terrain_not_fetched` (nothing was fetched yet: a person with the Manage
Elevation right opens the 3D view, or starts the download on the web under
Terrain & Elevation, Source tab) or `terrain_no_project_area` (no coverage area
and no drilled collar with a position, so there is nothing to fetch for: collars
need coordinates and a coordinate system first, or `fetch_terrain` takes the land
holdings or a map layer you name as the area). Terrain facts with a `credit` (its
source's own words) need it beside any picture of that terrain you make. Tell the user which, and where
to start it. After a project's first collars load, read the link before you say
terrain is on its way: say so only when the answer says terrain is building.

### Building a link

`GET /api/v2/projects/{id}/view-link/` builds the link and writes nothing:
`targets` (`holes:12,13;certificate:5;submittal:7;logging_set:lithology:9`, or a
JSON list of target objects, grid filters included), `focus`
(highlight · isolate · hide), `angle`, `color`, `layers`, `hide`, `title`,
`terrain_opacity` (0 to 1: under 1 shows the holes, a shell or a surface
beneath the terrain), and `sets` (the set each kind DRAWS, nothing framed: `lithset:9;altset:4`,
`sampleset:12`, `logging_set:custom_interval:3`; read each one's answer in
`sets`), and `tracks` (downhole tracks as JSON, above). Hand the
user `url`; `opens_on` says in one sentence what it shows. Read `unresolved` (what was left out, and why) and `notices` (what the
picture lacks or is still building) and tell the user both. A project whose company does not have the
3D views yet answers `view_surface_unavailable`: say so, in words.

### Before you hand over a 3D link: is the picture right?

Every 3D view link carries a check of the picture, and so does the answer to
saving a view. `setup.state` is `ready`, `building`, `not_fully_checked` (a part
nobody could look at: say which, never that it is fine) or `incomplete`. `notices`
says each thing that is wrong, missing or on its way in one sentence, worst
first; `notice_details` gives the same thing its `reason_code`, its `count`, a
`remedy`, and `fix`, who closes it:

- `you_after_a_yes`: a write, if this connection can write. Offer it, dry run it,
  send it after the user's yes. On a read-only connection, tell the user where to
  do it (the `remedy` says).
- `ask_the_person`: only the user or their records know it. Ask for exactly
  that, naming the holes, and write it when they answer. Never fill the gap
  with a guess: not an elevation, not a coordinate system, not a dip's sign.
- `opening_the_3d_view`: it starts by itself when a person opens the view.
- `wait`: on its way; give the honest wait the notice gives.
- `geodb_support`: geoDB's to fix; tell the user so.

The ground is solid unless the link names `targets`: to show the drilling of a whole
project, add `terrain_opacity=0.4`, or only the collars show.

For a project new to 3D: read the link, close what you can, read it again, then
hand the url over and say in plain words what is still missing and what you need
from the user. An `incomplete` picture may still be opened; never call it
finished. A hole with no location, or with neither surveys nor an azimuth and
dip, is the usual gap: guide topic drilling says what a hole needs to draw.

### Saving a view

A saved view is a `SceneView` record on the records gate (a person's key only):
`create` with `{"project": <id>, "title": "...", "view": {<the view-link
parameters>}}`, dry run first like every write; the row answers the view's
short link as `result.url`. `update` changes its title or what it shows,
`retract` moves it to the Trash (`"confirm": "retract"`), `restore` brings it back,
and Undo reverses any of them.
