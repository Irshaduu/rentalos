# The image every server runs (ADR-0026): the app, the same Python and packages as on the laptop and
# in CI, and what draws the papers. CI builds it, starts it and asks it (.github/workflows/ci.yml).
#
# The host hands every environment variable to the build too. So no secret is ever named here with
# ARG: it would stay readable in the image.

# Both versions are held to .python-version and to CI by tests/test_server_files.py. uv is held to
# the digest of its image too, so nothing else can ever stand behind that version. Python is not:
# its makers build the same version again with Debian's security fixes, and each release takes them.
FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv

FROM python:3.14.10-slim-trixie

# Pango draws the PDFs. The Noto fonts are for a name the paper's own font has no letters for, like
# one in Malayalam (ADR-0023).
RUN apt-get update \
    && apt-get install --yes --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-noto-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# The C library keeps a store of memory for almost each thread, and the app has many
# (gunicorn.conf.py). With two stores in all, papers and big photos at one moment need about 100 MB
# less of the plan's 512 (ADR-0026).
ENV PATH="/app/.venv/bin:$PATH" \
    MALLOC_ARENA_MAX=2 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1 \
    UV_PYTHON_DOWNLOADS=never

# The packages before the code, so a change of the code alone does not fetch them again.
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev

# "uv run", as the README and the runbook write every command, takes these packages as they are. Without this it
# first tries to add the developer's own, and the user below may change nothing here.
ENV UV_NO_SYNC=1

COPY . .

# Never the settings of a developer's machine, whatever runs in here.
ENV DJANGO_SETTINGS_MODULE=config.settings.production

# The settings do not start without these. Made up, and in this one command only.
RUN ALLOWED_HOSTS=build DJANGO_SECRET_KEY=build DB_NAME=build DB_USER=build DB_PASSWORD=build \
    python manage.py collectstatic --noinput

# The app runs as a user who may change nothing in it. The host opens its Shell page only where this
# user has a shell and a folder .ssh that nobody else reads, and the runbook needs that page
# (docs/RUNBOOK.md).
RUN useradd --system --create-home --shell /bin/bash app \
    && install --directory --owner=app --mode=700 /home/app/.ssh
USER app

CMD ["gunicorn"]
