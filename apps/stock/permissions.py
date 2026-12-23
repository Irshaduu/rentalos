"""What each role may do with the stock (docs/rules/roles.md, Stock).

Each permission names its roles one by one, so a role added later starts with none of
them (ROLE-5).
"""

from apps.users.models import Role

PERMISSIONS = {
    # The list and an item's box. Every role has them today.
    "see_stock": {Role.OWNER, Role.ACCOUNTANT, Role.OFFICE_STAFF, Role.GODOWN_MANAGER},
    # ROLE-12
    "see_purchase_price": {Role.OWNER, Role.ACCOUNTANT},
    # ROLE-13: with its first rent and its first count.
    "new_item": {Role.OWNER, Role.OFFICE_STAFF, Role.GODOWN_MANAGER},
    # ROLE-14: an item's name, category or photo.
    "edit_item": {Role.OWNER, Role.OFFICE_STAFF, Role.GODOWN_MANAGER},
    # ROLE-15: the rent of a saved item.
    "set_rent": {Role.OWNER, Role.ACCOUNTANT},
    # ROLE-16
    "set_purchase_price": {Role.OWNER, Role.ACCOUNTANT},
    # ROLE-17: the count of a saved item.
    "count_pieces": {Role.OWNER, Role.GODOWN_MANAGER},
}
