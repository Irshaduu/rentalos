"""Tries on staging whether somebody who sends very slowly can stop the site for everybody. When and
why: docs/RUNBOOK.md.

    python tests/image/try_slow_senders.py https://rentalos-staging.onrender.com

It begins to send more forms at once than the app has threads, each with one letter every two
seconds, and asks the health check meanwhile. A host that keeps a form until it is whole gives the
app nothing to wait for. It takes half a minute, saves nothing, and needs nothing but Python. Never
at the real server while people work: when the answer is bad, they wait too.
"""

import socket
import ssl
import sys
import time
from contextlib import suppress
from urllib.parse import urlsplit
from urllib.request import urlopen

#: More than the threads in gunicorn.conf.py.
SENDERS = 24
#: How long it goes on, and how long the health check may take meanwhile.
SECONDS = 30
PATIENCE = 10


def begin_a_form(site):
    """A connection with a form that has only begun. Its safety code (CSRF) is right, or the app
    would answer without reading it. Anyone can make one."""
    place = urlsplit(site)
    port = place.port or (443 if place.scheme == "https" else 80)
    connection = socket.create_connection((place.hostname, port), timeout=PATIENCE)
    if place.scheme == "https":
        connection = ssl.create_default_context().wrap_socket(
            connection, server_hostname=place.hostname
        )
    lines = [
        "POST /sign-in/ HTTP/1.1",
        f"Host: {place.netloc}",
        f"Origin: {site}",
        f"Cookie: csrftoken={'a' * 32}",
        "Content-Type: application/x-www-form-urlencoded",
        "Content-Length: 1000",
        "",
        "who=",
    ]
    connection.sendall("\r\n".join(lines).encode())
    return connection


def answers(site):
    """Whether the health check answers in time."""
    try:
        with urlopen(f"{site}/health/", timeout=PATIENCE) as answer:  # noqa: S310
            return answer.status == 200
    except OSError:
        return False


def main(site, seconds=SECONDS):
    site = site.rstrip("/")
    if not answers(site):
        raise SystemExit("The site does not answer at all. Look at that first.")
    senders = []
    try:
        # One that finds no room is one too few, which the end of this looks at.
        with suppress(OSError):
            for _number in range(SENDERS):
                senders.append(begin_a_form(site))
        ends = time.monotonic() + seconds
        while time.monotonic() < ends:
            time.sleep(min(2, seconds))
            for sender in senders:
                # One that the host closed holds nobody up.
                with suppress(OSError):
                    sender.sendall(b"a")
            if not answers(site):
                raise SystemExit(
                    f"The site stopped: with {len(senders)} slow senders it gave no answer in "
                    f"{PATIENCE} seconds. The host hands a form on while it is still coming."
                )
    finally:
        for sender in senders:
            sender.close()
    if len(senders) < SENDERS:
        raise SystemExit(f"Only {len(senders)} of {SENDERS} could begin, so this proves nothing.")
    print(f"Good: the site answered all the time, with {SENDERS} slow senders.")


if __name__ == "__main__":
    main(*sys.argv[1:])
