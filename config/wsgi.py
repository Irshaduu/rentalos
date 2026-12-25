"""The entry point for a WSGI server, such as gunicorn on the host.

It points to the production settings, so a server that is not told otherwise never runs with a
developer's settings.
"""

import os

from django.core.wsgi import get_wsgi_application

from config.refusals import whole_sends_only

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")

application = whole_sends_only(get_wsgi_application())
