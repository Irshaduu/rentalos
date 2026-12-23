# 0020: Roles: each app lists its permissions, and every page asks for one

**Status:** Proposed (2026-11-29). Accepted when it is built.

## Context

- The rules: `docs/rules/roles.md`. Four roles, fixed in the code
  (ROLE-1). A role belongs to a person's membership, never to the user
  (ROLE-2). A page, a menu item, a form or a template asks for a
  permission, never for a role (ROLE-6). Who has which permission is
  written once, in the code (ROLE-7). A menu item shows only to the roles
  its page lets in (ROLE-8). Every page is tested for every role, with the
  answers typed by hand (ROLE-11).
- ADR-0014 passes the business by hand to every query, and left two things
  to this step: how a request finds its business, and how a business is set
  up with its first Owner.
- Django's own way to ask is `user.has_perm("app.name")`, and `perms` in
  templates. Django asks each backend in `AUTHENTICATION_BACKENDS`. Its
  `ModelBackend` reads permissions from database tables, given to a user or
  to the user's groups, and a group belongs to a user, not to a membership.
  An active superuser gets yes for every permission, before any backend is
  asked.
- The developer's earlier project compared three ways, chose the second,
  and built and tested it on Django 6.1:
  - **A. Django's groups and database permissions:** all Django's own, but
    the role would live twice, in the membership and in the user's groups,
    and the two can drift. A group belongs to the user, so it breaks for a
    person in two businesses. Every change needs a data migration, and the
    admin invites a business to make its own roles, which ROLE-1 forbids.
  - **B. Each app lists its permissions in the code, and our backend
    answers `has_perm` from those lists:** one home for each fact, reviewed
    in a pull request and the same on every server; Django's own words for
    asking, which every Django developer knows; no query.
  - **C. Our own check function and template tag:** no surprise for a
    superuser, but a second way to ask, which other Django developers would
    not know, and more code of our own.
- The earlier project also has modules: which parts a business has. Their
  switches are a SaaS feature, and SaaS features wait (ADR-0012).

## Decision

Option B, adapted from the earlier project, without its modules.

- **The roles stay fixed in the code:** `Role` in `apps/users/models.py`:
  Owner, Accountant, Office Staff and Godown Manager.
- **A membership is a user's place in a business:** its branch and its
  role (`Membership`, built on `BranchModel`). One per user for now. It is
  turned off, never deleted, and keeps when the person was last here
  (SIGN-39). A person in a second branch or business comes
  when one exists.
- **Each app lists its permissions** in its own `permissions.py`: each
  name, and the roles that have it, with the Owner named one by one like
  every other role (ROLE-4, ROLE-5). The app's `ready()` adds its list to
  the full list in `apps/users/roles.py`, so `users` never imports an app
  above it (ADR-0007). A name never starts with Django's own `add_`,
  `change_`, `delete_` or `view_`.
- **Our backend answers `has_perm`** for a member from the full list: yes
  when the member's role has the permission, and no for a name the list
  does not know. Django's own `has_perm` and `perms` then work unchanged.
  The developer, in the Django admin, keeps Django's own answer from the
  database.
- **The middleware** (`apps/users/middleware.py`) reads the person's
  membership once per request, with its business and branch, and keeps it
  on the request, so asking for a permission costs no query. A view passes
  that business, and its branch, by hand to every selector and service
  (ADR-0014). A person whose membership is turned off is signed out
  (SIGN-33). The developer, who has no membership, is refused every page of
  a business.
- **The page mark:** every view carries one mark, `@page`, naming the
  permission it needs (`apps/users/decorators.py`). It only marks the view.
  The same middleware reads it: a person without that permission gets "Not
  open to your role" (ROLE-10). A page with no mark is refused to everyone.
  A page that every member may open, like the start page or Sign out, says
  so in its mark. A public page, like the sign-in page, keeps Django's own
  `@login_not_required`.
- **No page checks a role by its name** (ROLE-6). Templates ask `perms`;
  views and forms ask `has_perm`. A test reads every view, form and
  template, and fails when one compares a role.
- **The menu:** each role's tabs, its More tab and its sidebar are written
  once, beside the roles, in `apps/users/menu.py` (how they look:
  `docs/DESIGN.md`). Each row names its page by the page's address name,
  as text, never an import. It shows only when that page's own mark lets
  the person in, through the same check as the page (ROLE-8).
- **The permission matrix,** `tests/test_permissions.py`, walks every
  address of the project by itself, so a new page with no row fails. Each
  row types the expected answer for a visitor who is signed out, each of
  the four roles, a person who is turned off, the developer and a
  superuser. The answers are never read from the permission lists
  (ROLE-11). A page that shows a record is also asked for a record of
  another business, and must answer Not found. The Django admin and the
  health check are not pages of the app; the test lists them, with why.
- **A business is set up by a command for the developer,** in `users`,
  because it makes the first Owner: the business, its first branch and
  godown, and the first Owner with their email. Business records are never
  in the Django admin (`CONTRIBUTING.md`).

## Consequences

- A new role is a new value of `Role`, its line in each app's permission
  list, and its own menu. No page changes.
- "Who may do this?" has one answer for each app, in its `permissions.py`,
  and the matrix proves it page by page, with answers typed by hand.
- Every new page needs its mark and its matrix row in the same pull
  request, or a test fails.
- `has_perm` says yes to a superuser everywhere. This is safe only because
  a superuser is never a member, and every page of a business asks for the
  membership first. The matrix asks every page as a superuser too.
- `apps/users/menu.py` names pages of every app by their address names, so
  each part adds its own rows there when its pages are built.
- Moving a permission to another role, like ROLE-41 to the Accountant, is
  one line in one list, with its matrix rows changed in the same pull
  request.
