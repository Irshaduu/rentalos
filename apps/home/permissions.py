"""What each role may do on the pages that look across every part (docs/rules/roles.md).

Each permission names its roles one by one, so a role added later starts with none of
them (ROLE-5).
"""

from apps.users.models import Role

PERMISSIONS = {
    # ROLE-43: what is available on a day.
    "see_availability": {Role.OWNER, Role.OFFICE_STAFF, Role.GODOWN_MANAGER},
}
