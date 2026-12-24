"""What each role may do with the money of a booking (docs/rules/roles.md, Accounts). Who sees it is
`bookings.see_money`.

Each permission names its roles one by one, so a role added later starts with none of
them (ROLE-5).
"""

from apps.users.models import Role

PERMISSIONS = {
    # ROLE-32. Also the page of the final bill, where they are typed.
    "save_charges": {Role.OWNER, Role.ACCOUNTANT},
    # ROLE-33: with the round-off.
    "give_discount": {Role.OWNER, Role.ACCOUNTANT},
    # ROLE-34
    "make_final_bill": {Role.OWNER, Role.ACCOUNTANT},
    # ROLE-35
    "send_final_bill": {Role.OWNER, Role.ACCOUNTANT},
    # ROLE-42
    "cancel_final_bill": {Role.OWNER, Role.ACCOUNTANT},
    # ROLE-36
    "record_payment": {Role.OWNER, Role.ACCOUNTANT},
    # ROLE-37
    "correct_payment": {Role.OWNER, Role.ACCOUNTANT},
}
