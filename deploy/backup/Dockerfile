# The image of the nightly copy (ADR-0026): what makes one, locks it and sends it away, and what
# brings one back. CI makes a copy with it and restores it (tests/image/try_backup.py).

# rclone from its makers: Debian's own is years older. By its digest, like uv in the other
# Dockerfile, and PostgreSQL by its name alone, for the same reason as Python there.
FROM ghcr.io/rclone/rclone:1.76.1@sha256:62dae32d3bf7a5d665b6bdb184ae8a154f94a4ef3481de0172d9f25768166134 AS rclone

# pg_dump must never be older than the database it reads. tests/test_server_files.py holds this to
# render.yaml.
FROM postgres:18.7-trixie

RUN apt-get update \
    && apt-get install --yes --no-install-recommends age ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=rclone /usr/local/bin/rclone /usr/local/bin/rclone
COPY --chmod=755 backup.sh restore.sh /usr/local/bin/

# Not the script that starts a database.
ENTRYPOINT []
USER postgres
CMD ["backup.sh"]
