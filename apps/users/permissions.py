"""What each role may do with users (docs/rules/roles.md).

Each permission names its roles one by one, so a role added later starts with none of
them (ROLE-5).
"""

from apps.users.models import Role

PERMISSIONS = {
    # How a person signs in: with their email and a code sent to it. Every other role
    # signs in with a code from an Owner (SIGN-2).
    "sign_in_by_email": {Role.OWNER},
    # ROLE-38: add a user, change their name or role, turn one off or on.
    "manage_users": {Role.OWNER},
    # ROLE-41: make a sign-in code for a person.
    "make_sign_in_code": {Role.OWNER},
    # ROLE-47: what the papers print about the business.
    "edit_business_details": {Role.OWNER},
}
