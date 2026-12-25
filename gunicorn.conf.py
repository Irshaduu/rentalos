"""How gunicorn serves the app on a server (ADR-0026). gunicorn reads this file by itself."""

import os
from urllib.parse import quote

from gunicorn.glogging import Logger

wsgi_app = "config.wsgi"

# Where the host's proxy asks. Render names the port in PORT, and says 10000 when it does not.
bind = f"0.0.0.0:{os.environ.get('PORT', '10000')}"

# One process, for the 512 MB of the smallest plan. Its memory holds the sign-in tries of each
# internet address (SIGN-21): two processes would allow twice as many.
workers = 1
worker_class = "gthread"
# Many threads, because most of them only wait: for the database, or for a slow phone to send its
# form. A waiting one costs little, and with only a few, a few slow senders would stop the site for
# everybody. What needs much memory is done one at a time however many there are: a PDF (ADR-0023)
# and reading a photo (ADR-0022).
threads = 16

# The proxy keeps its connections open and uses them again. Closed after gunicorn's own 2 seconds,
# one could end just as the proxy sends the next request on it.
keepalive = 75

# The process says that it is alive in a file. In memory, a slow disk never makes it look dead.
worker_tmp_dir = "/dev/shm"  # noqa: S108

# One line for each request: how, which page, the answer and the time. Never the whole address: what
# was searched for stands in it, like a customer's phone number (ADR-0027).
accesslog = "-"
access_log_format = "%(m)s %(U)s %(s)s %(M)sms"


class OneLineEach(Logger):
    """Writes a page's address with its signs still in code. gunicorn itself turns %0A back into a
    new line, so a stranger could write whole lines of their own into the log."""

    def atoms(self, resp, req, environ, request_time):
        atoms = super().atoms(resp, req, environ, request_time)
        return atoms | {"U": quote(environ["PATH_INFO"].encode("latin-1"))}


logger_class = OneLineEach

# Nobody asks a server for its state over a file of its own.
control_socket_disable = True
