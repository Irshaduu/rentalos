"""Two saves at the same moment, for the tests of our locks."""

import threading
import time

from django.db import connection


def at_once(*calls):
    """Starts each call at the same moment, each in its own thread with its own database
    connection, and answers with what each one gave back, or the error it raised.

    Each connection needs a real commit, so the test is marked
    django_db(transaction=True). Which call comes first is left to chance.
    """
    start = threading.Barrier(len(calls))
    answers = [None] * len(calls)

    def run(place, call):
        # Opened first, so the time it takes never spreads the calls out.
        connection.ensure_connection()
        start.wait()
        try:
            answers[place] = call()
        except Exception as error:
            answers[place] = error
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=pair) for pair in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return answers


def wait_for_a_lock():
    """Waits until another connection to this database waits for a lock."""
    waiting = """
        SELECT count(*) FROM pg_stat_activity
        WHERE datname = current_database() AND wait_event_type = 'Lock'
    """
    with connection.cursor() as cursor:
        for _look in range(500):
            # Inside a transaction, PostgreSQL shows what it saw at the first look.
            cursor.execute("SELECT pg_stat_clear_snapshot()")
            cursor.execute(waiting)
            if cursor.fetchone()[0]:
                return
            time.sleep(0.01)
    raise AssertionError("Nobody came to wait for the lock.")
