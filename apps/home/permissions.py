"""What each role may do on the pages that look across every part (docs/rules/roles.md).

Each permission names its roles one by one, so a role added later starts with none of
them (ROLE-5). Home itself, its days and its events open to every role, and hold no money.
"""

from apps.users.models import Role

PERMISSIONS = {
    # ROLE-43: what is available on a day.
    "see_availability": {Role.OWNER, Role.OFFICE_STAFF, Role.GODOWN_MANAGER},
    # HOME-3 and HOME-6: Home's calendar and its days hold the events. For a role without it, whose
    # work is in the godown, they hold the loads that go out or come back.
    "see_events_by_day": {Role.OWNER, Role.ACCOUNTANT, Role.OFFICE_STAFF},
    # HOME-6: with the events of a day, each load that was due back then and is not here yet.
    "see_late_loads": {Role.OWNER},
}
