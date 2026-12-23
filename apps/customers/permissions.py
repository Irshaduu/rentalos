"""What each role may do with the customers (docs/rules/roles.md, Estimates and bookings).

Each permission names its roles one by one, so a role added later starts with none of
them (ROLE-5).
"""

from apps.users.models import Role

PERMISSIONS = {
    # ROLE-44
    "see_customers": {Role.OWNER, Role.ACCOUNTANT, Role.OFFICE_STAFF},
    # ROLE-19
    "save_customer": {Role.OWNER, Role.OFFICE_STAFF},
}
