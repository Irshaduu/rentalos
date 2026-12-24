#!/usr/bin/env bash
# One copy of the whole database, kept outside the host (ADR-0026). The host runs it each night
# (render.yaml), and sends a notice when it fails.
#
# The copy is locked with age before it leaves. The server holds only the public key, which can lock
# and never open: a stolen server opens no copy, and a lost private key means that nobody ever can.
# So the private key is kept in two places, and never at the host.
set -euo pipefail
umask 077

for name in PGHOST PGDATABASE PGUSER PGPASSWORD BACKUP_RECIPIENT BACKUP_BUCKET \
    RCLONE_S3_PROVIDER RCLONE_S3_ENDPOINT RCLONE_S3_ACCESS_KEY_ID RCLONE_S3_SECRET_ACCESS_KEY; do
    if [ -z "${!name:-}" ]; then
        echo "Set $name (render.yaml). No copy was made." >&2
        exit 1
    fi
done

folder=$(mktemp --directory)
trap 'rm -rf "$folder"' EXIT
# The time is in the name, in UTC, so no copy ever takes the place of another one.
name="rentalos-$(date --utc +%Y-%m-%dT%H%M%SZ).dump.age"

pg_dump --format=custom --no-owner --no-privileges --file="$folder/dump"
# Reads all of it once more, so a copy that nobody could restore is never sent.
pg_restore --file=/dev/null "$folder/dump"
age --recipient "$BACKUP_RECIPIENT" --output "$folder/$name" "$folder/dump"
# It compares what arrived with what it sent. The settings of the bucket come from RCLONE_S3_*.
rclone --config "" copyto --immutable "$folder/$name" ":s3:$BACKUP_BUCKET/$name"

echo "Kept $name, $(stat --format=%s "$folder/$name") bytes."
