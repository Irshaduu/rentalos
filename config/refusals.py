"""What the site does with a send that it will not take, and the pages it then shows.

Django's own views for these pages read the form of the request again, to make a safety code
(CSRF) that our pages do not use. When the form is the problem, that breaks them too, and the
visitor gets a page that is not ours. So these never look at the request.
"""

from django.http import HttpResponse, UnreadablePostError
from django.template.loader import render_to_string

from apps.core.pictures import MAX_FILE_BYTES

#: The most that one send may hold. The biggest thing anybody sends is a photo, and the rest of its
#: form is small. So a photo a little over its own limit still gets the words beside its box.
MAX_SEND_BYTES = MAX_FILE_BYTES + 2 * 1024 * 1024

#: A bigger send up to this, like a phone's biggest photos, is read to its end and thrown away. The
#: server closes the connection on a send that nobody read, and then the person gets no answer.
MAX_THROWN_AWAY = 30 * 1024 * 1024
A_PIECE = 64 * 1024


class SendLimitMiddleware:
    """Refuses a send that is too big before any of it is kept. Without this, anybody, signed in or
    not, could fill the server's disk: Django writes a whole file there first, and only then asks
    who sent it.

    It goes by the length that the send names. Django reads no further than that, and takes a send
    that names none as empty.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        length = _length_of(request)
        if length <= MAX_SEND_BYTES:
            return self.get_response(request)
        if length <= MAX_THROWN_AWAY:
            _throw_away(request)
        return _page(413)


def _length_of(request):
    try:
        return int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        return 0


def _throw_away(request):
    try:
        while request.read(A_PIECE):
            pass
    except UnreadablePostError:
        # They went away meanwhile.
        pass


def _page(status):
    return HttpResponse(render_to_string(f"{status}.html"), status=status)


def bad_request(request, exception):
    return _page(400)


def not_found(request, exception):
    return _page(404)


def server_error(request):
    return _page(500)
