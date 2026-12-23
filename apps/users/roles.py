"""What each role may do: the one list that every app adds to (ADR-0020).

The roles are fixed in the code (Role, in models.py). Each app lists its permissions in
its own permissions.py, each with the roles that have it, and adds them here from its
AppConfig.ready(). A page asks Django's has_perm, and a template asks perms; our backend
answers both from this list (backends.py).
"""

from apps.users.models import Role

#: Each permission, as "app.name", with the roles that have it.
PERMISSIONS: dict[str, frozenset[str]] = {}

#: Django's own words for its model permissions in the admin. Ours never start with
#: them, so the two kinds never mix.
DJANGO_WORDS = ("add_", "change_", "delete_", "view_")


def add_permissions(app_label, permissions):
    """Adds an app's permissions: each name, with the roles that have it.

    An unknown role, or a permission that no role has, is refused.
    """
    for name, roles in permissions.items():
        if name.startswith(DJANGO_WORDS):
            raise ValueError(f"{name!r} starts with one of Django's own words {DJANGO_WORDS}.")
        if not roles:
            raise ValueError(f"No role has {name!r}: name at least one.")
        PERMISSIONS[f"{app_label}.{name}"] = frozenset(Role(role).value for role in roles)


def permissions_of(role):
    """Every permission this role has, as "app.name"."""
    return {name for name, roles in PERMISSIONS.items() if role in roles}
