"""What each role may do with the money of a booking (docs/rules/roles.md, Accounts). Who sees it is
`bookings.see_money`.

Each permission names its roles one by one, so a role added later starts with none of
them (ROLE-5).
"""

from apps.users.models import Role

PERMISSIONS = {
    # ROLE-36
    "record_payment": {Role.OWNER, Role.ACCOUNTANT},
    # ROLE-37
    "correct_payment": {Role.OWNER, Role.ACCOUNTANT},
}
