"""What each role may do in the godown (docs/rules/roles.md, Godown).

Each permission names its roles one by one, so a role added later starts with none of
them (ROLE-5).
"""

from apps.users.models import Role

PERMISSIONS = {
    # The timetable.
    "see_godown": {Role.OWNER, Role.GODOWN_MANAGER},
    # ROLE-26: the Loading Sheet and the delivery list.
    "print_papers": {Role.OWNER, Role.GODOWN_MANAGER},
    # ROLE-27: with what was really loaded; and undo it.
    "mark_out": {Role.OWNER, Role.GODOWN_MANAGER},
    # ROLE-28
    "check_return": {Role.OWNER, Role.GODOWN_MANAGER},
    # ROLE-29: missing pieces, whole or broken, or charged ones as found; and undo it.
    "mark_came_back": {Role.OWNER, Role.GODOWN_MANAGER},
    # ROLE-30: a borrowed item; and undo it.
    "give_back": {Role.OWNER, Role.GODOWN_MANAGER},
    # ROLE-31: the Missing & Damage bill.
    "send_damage_bill": {Role.OWNER, Role.ACCOUNTANT, Role.OFFICE_STAFF},
    # ROLE-48
    "set_borrowed_price": {Role.OWNER, Role.ACCOUNTANT},
}
