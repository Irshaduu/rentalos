"""What each role may do with the estimates and the bookings (docs/rules/roles.md, Estimates and
bookings).

Each permission names its roles one by one, so a role added later starts with none of
them (ROLE-5).
"""

from apps.users.models import Role

PERMISSIONS = {
    # One estimate or booking. Every role has it today.
    "open_booking": {Role.OWNER, Role.ACCOUNTANT, Role.OFFICE_STAFF, Role.GODOWN_MANAGER},
    # ROLE-44: the list of them.
    "see_bookings": {Role.OWNER, Role.ACCOUNTANT, Role.OFFICE_STAFF},
    # ROLE-18: the rent, and later the charges, the payments and the balance.
    "see_money": {Role.OWNER, Role.ACCOUNTANT, Role.OFFICE_STAFF},
    # ROLE-20, with its follow-ups. ROLE-24 too: a borrowed item is typed on the same form.
    "save_estimate": {Role.OWNER, Role.OFFICE_STAFF},
    # ROLE-21
    "make_booking": {Role.OWNER, Role.OFFICE_STAFF},
    # ROLE-22
    "edit_booking": {Role.OWNER, Role.OFFICE_STAFF},
    # ROLE-23
    "cancel_booking": {Role.OWNER, Role.OFFICE_STAFF},
    # ROLE-25
    "send_estimate": {Role.OWNER, Role.OFFICE_STAFF},
    # ROLE-45: of a load that is Out.
    "give_time_back": {Role.OWNER, Role.OFFICE_STAFF, Role.GODOWN_MANAGER},
    # ROLE-46
    "save_map_link": {Role.OWNER, Role.OFFICE_STAFF, Role.GODOWN_MANAGER},
}
