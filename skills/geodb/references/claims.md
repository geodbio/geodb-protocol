# Mining claims: corners, block layout, and stake status

What a claim's corner monuments are, why a lode-claim block is shaped the way it is, and why a crew's stake status is not the claim's approval or legal status.

Each claim's corners are marked by **location monuments (LMs)**: the physical
posts or markers a staker sets, and the reference points a filing map cites.

Lode claims are packed as rectangles wound clockwise; a block follows the
source ground and the packing rules.

A crew's STAKE workflow status on a corner post (Planned / Assigned / Staked /
Skipped) is a different object from a claim's layout, its approval status and
its legal status: changing it never touches the layout or the approval.

A claim is filed with BLM when its `blm_filed` box is ticked OR it carries a
BLM `serial_number` (BLM issues a serial only once a claim is filed); the tick
is optional and often left blank, so never report a claim as unfiled, or as
having no serial, from `blm_filed` alone.

### Reading a claim's stakes

`claim-stakes/` lists the posts of a project's claims: one row per physical
post, its `claim_links` naming every claim it serves with the corner number it
holds there (`claim-stakes/by-claim/<land-holding id>/` for one claim). The
PLANNED position is `target_easting` / `target_northing` in `target_epsg`; the
STAKED position, when one was recorded, is `latitude` / `longitude` in `epsg`
(a staked stake without one was staked before positions were recorded). To
hand the user one consolidated file of corners and monuments, read the stakes
and the claims (`landholdings/`) and build it yourself, and say which claims it
leaves out and why, dropped claims and claims with no posts alike.

**What a stake record can confirm.** A stake row says what geoDB records, not
what was built on the ground or what a filing says. In Idaho and New Mexico the
location monument IS Corner 1: a claim has no separate monument record, so
comparing its Corner 1 post with a notice monument type can never disagree, and
each claim having one Corner 1 is a database rule. `Staked` with no position is
a recorded status, not a field reading. Asked to confirm a monument, a corner
or a position, say what geoDB records and what that record rests on (a claim's
`notes` may name its source). Say "confirmed" only for what you checked against
an independent source you read, such as the location notice. If you read none,
say so and offer that check.

**Compass names on an angled claim.** A corner name such as "NE corner", in a
notice or a note, belongs to the claim's own layout. On a block turned away
from north the named corner may not lie north-east of the claim's centre, and
with a long axis near NW-SE no corner does. Before reporting a conflict, read
the names in the claim's own frame: treat its long axis as east-west or
north-south and see whether each name lands on the same corner across the
block. Report only what still disagrees, as a question for the location notice.

### Landing a claim's stakes

Landing stakes is a claim-manager task, from the person's own connection: it
needs the Contracting Manager role (or a company owner or manager) PLUS the
right to add data on the project. In order:

1. Land the claims (`LandHolding`, each with its `state`).
2. Create the group's package (a `ClaimPackage` create): ONE package
   per group of claims staked together, i.e. per lead file or staking batch,
   never one per stake. It lands as a Draft.
3. Land the group's posts as `ClaimStake` rows, each naming that package in
   `claim_package` (its name or CP-number): one row per physical post, so a
   corner shared by four claims is ONE stake naming all four in
   `land_holdings` (`"AB 12:2, AB 13:1"`: claim name, then the corner number).

A new block goes as ONE dataset (several files rehearsed together): a
`LandHolding`, a `ClaimPackage` (intent `create`; columns `name`,
`description`, `land_holdings`) and a `ClaimStake` member land in that order,
with one dry run, one yes and one Undo. The members land one at a time, not all
or nothing: when a later one cannot land, the ones before it already have, and
the answer says `stopped`, naming each. It also carries the dry run of what is
left: send that, then the write after a new yes, to finish the block under the
same write. One Undo removes all of it, finished or not. The same rows also land as three writes in
this order.

- **Which corner is Corner 1**, in this order of authority: the location
  notice's description, then the claim map, then the first vertex of the
  claim's polygon. Say which you used for each claim; the vertex order is the
  weakest, so flag it.
- **Idaho and New Mexico**: the location monument IS Corner 1, a corner (WP)
  stake, never a separate LM stake (refused). Elsewhere an LM is its own
  stake with no corner number.
- **Positions**: the planned position always (the original numbers and their
  `target_epsg`); the staked position only when you know it, e.g. read from GPS
  tracks of the staking day. Never copy the planned position into the staked
  one.
- **Status**: Planned, or Staked with its `date_staked` (a historical post
  staked without a recorded position lands Staked; the planned position
  stands). Later changes: see the next section; choosing a crew's staker is
  the web's.
- A stake is identified by its name WITHIN its package: a name already in
  that package is skipped, never a second stake, while another group's
  package may reuse it ("WP 1" in two packages is two stakes). A corner
  already held by any stake, in any package, is refused.
- **The dry run says what geoDB understood.** Each claim row answers
  `result.claim` (holding type and kind, acres, state, PLSS division, live BLM
  claims its outline meets) and each stake row `result.stake` (its claims and
  corners, its WGS84 planned position). Show them, and every warning (a lode
  over 600 x 1500 ft, a corner stake far from its claim's corner, claims
  still short of corners), to the user before their yes.

### After the stakes land

A landed stake is never re-sent as a `ClaimStake` to change it. Its workflow
changes through `ClaimStakeStatus` (intent `update`), one record per existing
stake, named by `id` or by `sequence_number` with `claim_package`:

- **Status** Planned / Assigned / Staked / Skipped. Planned releases the
  assignee (any crew can pick it up); Assigned keeps the staker already
  assigned on the web and is refused for a stake nobody is assigned to.
- **A staked position** (`latitude` + `longitude`, with `epsg` when
  projected). Filling one onto a stake
  that has none needs no reason and means Staked. A different position on a
  stake that already has one is a MOVE and needs a `reason`.
- **When and by whom it was staked** (`date_staked`, `staked_by`), with or
  without a position: the day the work happened. A row that stakes a stake
  without a date is dated today, so ask for the date of past work first. On a
  stake already Staked, either one corrects what is stored and needs a
  `reason` (both go on the location notice; the old ones are kept). A future
  date is refused.
- **Reopening a Staked stake** needs a `reason`. Nothing is erased: the
  closed staking round keeps its date, staker, position and photos.
- The status note (`status_notes`) and links to the project's own photos
  (`photo_ids`, additive).

Ask the user for every reason; never invent one. One refused row refuses the
whole request. A status change is not undoable: to reverse one, send the
opposite change. To move a stake, or a whole package with its stakes, to the
Trash use `retract` with `"confirm": "retract"`; bring it back with `restore`
and that write's `audit_batch_id` (or its Undo). All of it needs the same
claim-manager right as landing; the Trash also needs the right to edit all
data.
