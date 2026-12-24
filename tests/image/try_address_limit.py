"""Proves on staging that nobody can write their own internet address (SIGN-21). When and
why: docs/RUNBOOK.md.

    python tests/image/try_address_limit.py https://rentalos-staging.onrender.com

It types made-up codes, each time as a new browser that says it comes from somewhere else. A proxy
that writes the header itself overrules that, so the site sees one address and makes it wait. Nobody
can sign in from this internet connection for up to 15 minutes afterwards. It needs nothing but
Python.

That is half of the proof. A proxy that writes one address for everybody, like its own, passes it
too, so a person tries the other half from another connection.
"""

import re
import sys
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

#: More than the 20 tries an address has (apps/users/addresses.py), also when a quarter of an hour
#: ends in the middle.
TRIES = 45
#: The headers in which a proxy may say where a request came from.
HEADERS = ("CF-Connecting-IP", "True-Client-IP", "X-Real-IP", "X-Forwarded-For")


def type_a_code(site, number):
    """What the page answers to a new browser that says it comes from an address of its own."""
    said = {header: f"203.0.113.{number}" for header in HEADERS}
    browser = build_opener(HTTPCookieProcessor(CookieJar()))
    asked = Request(f"{site}/sign-in/", headers=said)  # noqa: S310
    page = browser.open(asked, timeout=60).read().decode()
    boxes = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', page))
    form = urlencode(boxes | {"who": "ZZZZ-ZZZZ"}).encode()
    typed = Request(f"{site}/sign-in/", form, said | {"Referer": f"{site}/sign-in/"})  # noqa: S310
    try:
        browser.open(typed, timeout=60)
    except HTTPError as answer:
        # A refused form comes back as 422, with the page.
        if answer.code == 422:
            return answer.read().decode()
        raise
    raise SystemExit("A made-up code was not refused.")


def main(site):
    for number in range(1, TRIES + 1):
        try:
            page = type_a_code(site.rstrip("/"), number)
        except HTTPError as answer:
            raise SystemExit(
                f"Try {number} got the answer {answer.code}. With 403, the host itself may refuse "
                "a request that brings one of these headers. Then take the setting's own one out "
                "of HEADERS in this file, and try again: nobody can send that one from outside."
            ) from None
        if "from this internet connection" in page:
            print(
                f"Good: after {number} tries this connection waits, whatever it says it is.\n"
                "Now the other half, at once: type ZZZZ-ZZZZ on the sign-in page from another "
                "connection, like a phone on mobile data. It must say that the code does not "
                "work. When it says to wait, the header holds one address for everybody: leave "
                "CLIENT_IP_HEADER empty at the real server."
            )
            return
    raise SystemExit(
        f"No wait after {TRIES} tries. Either CLIENT_IP_HEADER is not set, or it names a header "
        "that a visitor can write. Leave it empty at the real server."
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
