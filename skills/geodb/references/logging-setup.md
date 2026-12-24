# "Logging setup: how pick lists read, the logging page's name, pick lists and entries"

What a project's logging setup decides (whether every pick list reads as the code or as code and description, the logging page's own name, its tabs, named pick lists of the lookup lists and which one each place offers), how a lookup list entry is renamed, described, coloured or retired, and who may change each.

### What the logging setup decides

- **How pick lists read.** One project setting: every dropdown that offers a
  list (the built-in lookup lists, the project's own fields and tables, web
  forms, filters and the logging page) shows the entry's code alone, or the
  code and its description ("bx - breccia"). Records always store the code,
  and typing in a dropdown also finds descriptions.
- **The logging page's name.** A project may call the logging page by its own
  name (for example "Core Log"); blank keeps the standard name.
- **Tabs.** The logging page's tab order, the hidden tabs, the tab names and
  the tab that opens first.
- **Display switches.** A few parts of the logging page can be turned off
  for the project: the Type column on the Samples tab, the other unit shown
  beside depths, and the mineral and percentage block on the veins tab's
  entry form. Each is shown unless the project turns it off; it is stored as
  its key in the hidden-tabs list. Turning one off changes only what the page
  shows: nothing already logged is removed or blanked.
- **Split geotech.** One project switch replaces the single RQD tab with two
  tabs, Core Recovery and Rock Mass, each logged at its own depth.
- **On the phone.** For each field of a logging tab, where the phone app draws
  it: in the form, under More details, or not at all. Until the project
  chooses, a short common set is in the form, the rest is under More details,
  and a column hidden on the web is hidden on the phone. Depths and required
  fields are always in the form. It changes the phone only: the web logging
  page, exports and stored records stay as they are. A phone takes a change
  the next time it checks for one.

All of these are set on the Tables & Logging Setup page (its tab strip and
its options card), the one place for them; the project settings page links
there.
- **Pick lists.** A lookup list (lithology, formation, alteration, mineral,
  mineral assemblage, texture, vein type, structure type) may have named pick
  lists, each a part of the list ("Core logging", "Surface mapping"). An
  entry may belong to several. Each place that offers the list (a table's
  column, field notes, point samples) offers its whole list, or one pick list
  chosen for it. A pick list never changes a record: a record that holds an
  entry outside it keeps that entry, and it stays valid.

Column order, names and visibility are each table's column configuration,
not this setup.

### Lookup list entries

An entry is renamed, given a description or a colour, or retired (kept on
every record that holds it, no longer offered for new entry). A rename
reaches every record that holds the entry at once; a name another entry of
the list already holds, in any letter case, is refused, and a change of
letter case alone is allowed. Tell the user how many records follow a rename
before making it.

### Who may change them

The settings need the permission to manage the project's settings; changing
an entry needs the permission to manage the project's lookup lists.

### Changing them through the API

On the records endpoint the logging setup is a settings model grant-context
lists under `writes.settings_models`, with the intent update only: one per
project, named by the project. Entries ride the same update as `entries`.
Read the describe contract first, dry-run (a rename's dry run counts the
records that follow it), tell the user what will change, and send it after
their yes. Every write can be undone. The setup in force, and one lookup
list's entries with their pick lists, are read at `logging-setup/`. With
`tab` it lists one logging tab's fields and where the phone shows each now:
read that before changing any, and send only the fields that change (a blank
puts a field back to the default).
