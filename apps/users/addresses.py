"""The limit on sign-in tries for each internet address (SIGN-21). It stands beside the limit of
each browser, which anyone can start again by clearing their cookies."""

import logging
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address, ip_network

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

logger = logging.getLogger(__name__)

#: Far more than one browser gets, because an office, or many phones of one mobile network, can
#: share an address.
TRIES = 20
#: Counted by the clock: from 2:00 to 2:15, then from 2:15 to 2:30.
TIME = timedelta(minutes=15)


def count_try(request):
    """One wrong code of 8 letters, or one code asked for by email. Kept in memory, so no address of
    a person is ever saved, and a new version of the app starts the count again."""
    if key := _key(request):
        # Kept longer than it counts, so it never goes away between these two lines.
        cache.add(key, 0, 2 * TIME.total_seconds())
        # Two at one moment are two: this adds under a lock.
        cache.incr(key)


def tries_end_at(request):
    """When this address may try again. None when it may now."""
    key = _key(request)
    if key is None or cache.get(key, 0) < TRIES:
        return None
    return datetime.fromtimestamp((_part() + 1) * TIME.total_seconds(), UTC)


def _part():
    """Which quarter of an hour it is now."""
    return int(timezone.now().timestamp() // TIME.total_seconds())


def _key(request):
    address = _address_of(request)
    return address and f"sign-in-tries:{address}:{_part()}"


def _address_of(request):
    """The address the request came from, as the host's proxy says it. The server itself sees only
    the proxy. None while no setting names the proxy's header, or when it holds no address: with one
    count for everybody, a stranger could keep all of them out."""
    header = settings.CLIENT_IP_HEADER
    if not header:
        return None
    try:
        address = ip_address(request.headers.get(header, "").strip())
    except ValueError:
        logger.warning("%s holds no address, so sign-in has no limit for each address.", header)
        return None
    if address.version == 6:
        # One home or phone has a whole block of these, and may take another one for each try.
        return address.ipv4_mapped or ip_network((address, 64), strict=False)
    return address
