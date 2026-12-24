"""What a server tells Sentry when something breaks (ADR-0027): where the code broke, never whose
data it was. tests/test_errors.py plants a customer's data in a page that breaks, and looks for
it in what would be sent."""

import logging
from collections import Counter

import sentry_sdk
from django.utils import timezone
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.logging import LoggingIntegration, ignore_logger_for_events

_OFF = {"mode": "off"}

#: Everything the library offers to collect, turned off. On by themselves they send what a person
#: typed, what they searched for and what each variable held.
NOTHING_COLLECTED = {
    "user_info": False,
    "cookies": _OFF,
    "http_headers": {"request": _OFF},
    "http_bodies": [],
    "url_query_params": _OFF,
    "database_query_data": False,
    "queues": False,
    "stack_frame_variables": False,
    "graphql": {"document": False, "variables": False},
    "gen_ai": {"inputs": False, "outputs": False},
    "mcp": {"inputs": False, "outputs": False},
}

# Only what is named here goes out. A list of what to take out would miss whatever a later version
# of the library adds.
_KEPT = {"event_id", "timestamp", "level", "platform", "environment", "release", "sdk", "logger"}
_KEPT_OF_A_FRAME = {
    *("filename", "abs_path", "module", "function", "lineno", "in_app"),
    # The lines of code themselves. The repo is public.
    *("pre_context", "context_line", "post_context"),
}

#: How often the same error is told in one day. The free plan takes 5,000 a month. A database that
#: is down, or a stranger who sends one broken request again and again, would use them up, and the
#: next real error would be told to nobody. The server's own log still has each one.
TIMES_A_DAY = 3
#: Today's errors, each with how often it came. A new version of the app starts the count again.
_came = Counter()


def start_telling(dsn, environment, release=None):
    """From now on an error that nobody caught, and an error written to the log, are told to
    Sentry. Call it after our own sys.excepthook is set: the library puts its own around it."""
    _came.clear()
    # A strange request, like one that names another site. Django refuses it and writes it as an
    # error, but nothing broke, and any stranger can send thousands.
    ignore_logger_for_events("django.security.*")
    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        release=release,
        before_send=only_where_it_broke,
        data_collection=NOTHING_COLLECTED,
        max_breadcrumbs=0,
        # Counts of visits. Nobody asked for them.
        auto_session_tracking=False,
        # Only these two, so that a package added later never brings another with it. An error in
        # the log is a report of its own, like a code by email that did not go out. By itself the
        # second one would send every line of the log too, whole and past the function below.
        integrations=[
            DjangoIntegration(),
            LoggingIntegration(level=None, event_level=logging.ERROR, breadcrumb_level=None),
        ],
        auto_enabling_integrations=False,
    )


def only_where_it_broke(event, hint):
    """A new report that holds the kind of each error and the lines of code it passed. An error's
    own words can hold what a person typed, so they stay here (config/logs.py says the same). None,
    so nothing goes, when the same was told often enough today."""
    told = {name: event[name] for name in _KEPT if name in event}
    # The page's address as it stands in urls.py. One that no page has is told as it was typed, so
    # it stays here.
    if event.get("transaction_info", {}).get("source") == "route":
        told["transaction"] = event.get("transaction")
        told["transaction_info"] = {"source": "route"}
    if errors := event.get("exception", {}).get("values"):
        told["exception"] = {
            "values": [
                {
                    "type": error.get("type"),
                    "module": error.get("module"),
                    "value": "(not told)",
                    "stacktrace": _code_of(error),
                }
                for error in errors
            ]
        }
    else:
        # A line of the log, with no error behind it. Its words can hold data too.
        told["logentry"] = {"message": f"A line in the server's log, from {event.get('logger')}"}
        threads = event.get("threads", {}).get("values", [])
        told["threads"] = {"values": [{"stacktrace": _code_of(thread)} for thread in threads]}
    return None if _told_enough(told) else told


def _told_enough(told):
    """The same error is the same kind that came the same way through the code, on any page."""
    today = timezone.localdate()
    if any(day != today for day, _way in _came):
        _came.clear()
    way = hash(str([told.get(part) for part in ("exception", "logentry", "threads")]))
    _came[today, way] += 1
    return _came[today, way] > TIMES_A_DAY


def _code_of(holder):
    frames = (holder.get("stacktrace") or {}).get("frames", [])
    return {
        "frames": [
            {name: value for name, value in frame.items() if name in _KEPT_OF_A_FRAME}
            for frame in frames
        ]
    }
