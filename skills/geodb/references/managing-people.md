# Managing people: who is on a project and what they may do

Read a project's people and every permission, then add or invite someone, set their role, tick or untick single permissions, and take them off, as the web's Users & roles page does. Making someone a company manager, or letting a manager make purchases, is the person's own click on a one-time link. Never change the user's own access.

### Reading who is on a project

- `members/?project=<id>`: the company's owner and managers (they hold every
  permission on every project), the project's members with their role, the
  permissions stored for each (`capabilities`) and what those give
  (`effective_capabilities`: some permissions bring others with them), and the
  invitations not accepted yet. `can_manage` says whether the user may change
  them. People are named by name and a masked email (`email_hint`); a person
  who manages the project's people also gets the full `email`, as on the web.
  Match the user's words to the name, and ask when two people could fit.
- `member-capabilities/`: every permission a member can be given (`name`,
  `label`, what it grants, what it `implies`) and every role template (`slug`,
  `label`, its permissions). Use the names from this read, never your own.
- `your_invitations` (in the members read): the user's own invitations waiting
  for an answer.

### Changing people

Who may: a project admin (Manage Project Settings on that project), a company
manager or the company owner. A person grants only permissions they hold
themselves (`grant_not_held` names the rest). Every write is a dry run first
and waits for the user's yes.

- **Add or invite** (`ProjectMember` create: `project`, `email`, and `role` (a
  template's slug or label) and/or `capabilities`). They get an invitation to
  accept; someone without an account gets their permissions when they sign up.
- **Change a member** (`ProjectMember` update, by `id` or `project` + `email`):
  `role` applies a template, `capabilities` replaces every permission, `grant`
  / `revoke` tick or untick single ones, keeping the rest.
- **Take someone off** (`ProjectMember` retract, `"confirm": "retract"`); a
  pending invitation is withdrawn the same way.
- **Company managers** (`CompanyManager`): making someone a manager, or turning
  `can_make_purchases` on, never happens from a request. The dry run answers
  `people_approval_required` with a one-time link in `offending.approval.url`:
  give it to the user, say nothing changes until they approve it there, and
  read `approvals/<id>/` for what became of it. Turning purchasing off and
  removing a manager need no click.
- **The user's own invitations** (`Invitation` update: `id`, `kind` project or
  company, `decision` accept or decline).
- **A report writer** holds `report_write`: they write and sign only the report
  sections allocated to them. Grant it like any permission; once they have
  accepted, the report's manager allocates their sections (`ReportSignatory`
  create: `section`, `person`).

Never change the user's own role, permissions or membership
(`own_role_change_refused`: they do that on the web, or another manager does),
and never leave a project or company with nobody who can manage its people
(`last_manager_refused`). Project member changes are undoable
(`{"intent": "undo", "write_id": ...}`); a removed manager or purchasing right
comes back only through a new approval link.
