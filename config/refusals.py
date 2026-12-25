"""What the site does with a send that it will not take, and the pages it then shows.

Django's own views for these pages read the form of the request again, to make a safety code
(CSRF) that our pages do not use. When the form is the problem, that breaks them too, and the
visitor gets a page that is not ours. So these never look at the request.
"""

import socket
from contextlib import suppress
from threading import Timer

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
#: For this many seconds and no longer. gunicorn itself waits for ever, and a sender with a letter
#: now and then would keep one of its threads.
SECONDS_TO_THROW_AWAY = 20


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
    # Only gunicorn hands its connection over. The development server serves nobody else.
    connection = request.environ.get("gunicorn.socket")
    time_is_up = Timer(SECONDS_TO_THROW_AWAY, _hear_no_more, [connection])
    time_is_up.daemon = True
    if connection:
        time_is_up.start()
    try:
        while request.read(A_PIECE):
            pass
    except UnreadablePostError:
        # They went away meanwhile, or the time was up.
        pass
    finally:
        time_is_up.cancel()


def _hear_no_more(connection):
    """Ends the wait for the rest of a send. The answer can still go out."""
    with suppress(OSError):
        connection.shutdown(socket.SHUT_RD)


def whole_sends_only(app):
    """Puts a guard between the server and the app (config/wsgi.py): what a visitor sent is read to
    its end or not at all.

    When a phone loses its signal in the middle, gunicorn only says that no more comes, and Django
    takes what came as all of it. An amount of 5000 that was cut behind its 50 would be saved as 50.
    """

    def guarded(environ, start_response):
        environ["wsgi.input"] = _WholeSend(environ["wsgi.input"])
        return app(environ, start_response)

    return guarded


class _WholeSend:
    """Django never asks it for more than the send said it would hold. So less is a send that was
    cut, and an error of its connection, which Django knows: nothing of the form counts then."""

    def __init__(self, stream):
        self._stream = stream
        # Django wants it to be there. Nothing of ours reads a send line by line.
        self.readline = stream.readline

    def read(self, size):
        came = self._stream.read(size)
        if len(came) < size:
            raise OSError("The send was cut before its end.")
        return came


def _page(status):
    return HttpResponse(render_to_string(f"{status}.html"), status=status)


def bad_request(request, exception):
    return _page(400)


def not_found(request, exception):
    return _page(404)


def server_error(request):
    return _page(500)
