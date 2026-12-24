#!/usr/bin/env bash
# Brings one copy back into an empty database:
#
#   bash restore.sh ~/rentalos-2027-01-15T203000Z.dump.age ~/rentalos-key.txt
#
# PGHOST, PGPORT, PGDATABASE, PGUSER and PGPASSWORD say where, as for psql. It needs age, and
# PostgreSQL's own tools in the version of the database. It never writes into a database that holds
# anything, and it brings back everything or nothing.
set -euo pipefail

if [ $# -ne 2 ] || [ -z "${PGDATABASE:-}" ]; then
    echo "Usage: PGDATABASE=<an empty database> bash restore.sh <copy> <file with the private key>" >&2
    exit 2
fi

there="SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'"
# On a line of its own, so a database that cannot be asked stops here, with psql's own words.
tables=$(psql --no-psqlrc --tuples-only --no-align --command "$there")
if [ "$tables" != 0 ]; then
    echo "The database $PGDATABASE is not empty, so nothing was changed." >&2
    exit 1
fi

# Straight from one to the other, so the opened copy never lies on a disk.
age --decrypt --identity "$2" "$1" |
    pg_restore --dbname="$PGDATABASE" --no-owner --no-privileges --single-transaction --exit-on-error

echo "Restored into $PGDATABASE."
