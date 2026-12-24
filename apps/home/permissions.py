"""What each role may do on the pages that look across every part (docs/rules/roles.md).

Each permission names its roles one by one, so a role added later starts with none of
them (ROLE-5). Home itself, its days and its events open to every role, and hold no money.
"""

from apps.users.models import Role

PERMISSIONS = {
    # ROLE-43: the page Availability.
    "see_availability": {Role.OWNER, Role.OFFICE_STAFF, Role.GODOWN_MANAGER},
    # HOME-3 and HOME-6: Home's calendar and its days hold the events. For a role without it, whose
    # work is in the godown, they hold the loads that go out or come back.
    "see_events_by_day": {Role.OWNER, Role.ACCOUNTANT, Role.OFFICE_STAFF},
    # HOME-4 and HOME-6: a past day says which loads were due on it and are still open.
    "see_late_loads": {Role.OWNER, Role.GODOWN_MANAGER},
    # ROLE-39: what needs the Owner, and the month in money.
    "see_overview": {Role.OWNER},
}
