# "Metal equivalents: price decks and the equivalent grade every surface shows"

What a metal-equivalent price deck holds (the target element and units, one priced term per element with price, recovery and payability), why the project default deck is the equivalent column every surface shows, who may change decks, and what removing one does.

### What a price deck holds

A metal-equivalent price deck turns several metals into one equivalent
grade of a target element (for example gold equivalent). It names the
target element and the units the equivalent is shown in, and one priced
term per contributing element: its price and price units, its metallurgical
recovery and its payability (100 percent by default), with a note of where
the price came from and the date the prices were struck. Each element's
contribution is its grade times price times recovery times payability,
expressed in the target element. A term without a stated recovery cannot be
rendered until it has one: a missing recovery is never assumed.

### The default deck is the equivalent everyone sees

A project can hold several decks; one is the project default, and its
equivalent is the column every surface shows (tables, maps, exports). Its
grades come from combined assay values, under the merge settings the deck
names or else the project's default merge settings. Making another deck the
default changes that column everywhere. A deck is a commercial assumption:
quote its prices, recoveries and date with any equivalent grade.

### Who may change them

Creating, changing or removing a deck needs the permission to manage the
project's settings. A removed deck goes to the Trash with its terms and can
be restored.

### Changing them through the API

On the records endpoint a deck is a settings model grant-context lists under
`writes.settings_models`, with the intents create, update, retract and
restore; its priced elements are its `terms`, each with an `action` (add,
change or remove) on an update, named by its id or element. Read its
describe contract first, dry-run, tell the user what changes, and send it
after their yes. Every write can be undone. Decks are read at
`metal-equivalents/`.

Met tests are the records model `MetTest` (create, upsert by
`external_id`, retract, restore; describe it first). Read them at
`met-tests/` and the summary at `met-test-recoveries/`, which also lists
the company's route codes. A deck takes a route with `process_route` (and
`ore_type`) on an update, and an element's route recoveries with
`route_recoveries` on its term change: a stated `recovery_pct`, or the
adopt-from-met-tests flag its describe contract names, which takes the
summary mean. Dry-run it, show the user the figures and the tests behind
them, and send it after their yes.

### Where metallurgical test results go

Bottle roll, column leach, flotation, gravity, intensive and diagnostic
leach results have their own defined table, the met tests: one record per
test, never a custom table. A test names its material (drill samples or
point samples by name, drill intervals of existing holes, or a bulk sample
described in words), its test type, the process route it represents (heap
leach, CIL / CIP, flotation, gravity, other, or a route the company added),
an optional ore type, the crush or grind size with its unit, the duration,
the lab and its report, and the date. Per element it holds the head, tail
and calculated head grades in a stated unit (a grade is never stored without
its unit; g/t is the same as ppm, and opt is troy ounces per short ton) and
the recovery in percent; per reagent, the consumption in kilograms per tonne.
Anything else the user records goes in the table's own custom columns. The
web page is Met tests, and its recovery summary shows the mean, count and
range of recoveries per route, ore type and element.

### Recovery by process route

A deck can value the rock under one process route (and optionally one ore
type). Each priced element then carries its recovery for that route, and the
deck uses those figures instead of the element's own recovery; an element
with no recovery for the deck's route is "recovery not stated" and the deck
blanks until someone states it. A deck with no route behaves exactly as
before. A route recovery is typed by the user, or adopted from the met test
summary: adopting copies the summary's mean for that route, ore type and
element into the deck, with a note naming the tests. Adopting is always an
explicit change the user confirms; nothing copies test results into a deck
on its own.
