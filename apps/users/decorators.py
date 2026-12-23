"""The mark of a page: what it needs (ADR-0020)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class PageMark:
    """The permission a page needs, or that every member may open it."""

    permission: str | None = None
    every_member: bool = False


def page(permission=None, *, every_member=False):
    """Marks a page with the permission it needs, like @page("users.manage_users"), or
    says that every member may open it: @page(every_member=True), like the start page.

    Every page has this one mark, written first above its view. It only marks the view:
    the middleware reads it (apps/users/middleware.py), and refuses a page with no mark
    to everyone. A public page, like the sign-in page, keeps Django's own
    @login_not_required instead.
    """
    if (permission is None) != every_member:
        raise TypeError("A page names one permission, or says every_member=True.")
    mark = PageMark(permission, every_member)

    def decorator(view_func):
        view_func.page_mark = mark
        return view_func

    return decorator


def kept_by_the_browser(view_func):
    """Marks the one kind of answer a signed-in person's browser may keep, for a year: an item's
    photo (ADR-0022). Its address must change when what it shows does, and it must show nothing
    private. NoStoreMiddleware reads the mark, and a test lists every view that has it."""
    view_func.kept_by_the_browser = True
    return view_func
