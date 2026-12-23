"""Two saves at the same moment, for the tests of our locks."""

import threading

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
