"""Makes the nightly copy, locks it, sends it to a bucket, brings it back into an empty database and
compares every row (deploy/backup/, ADR-0026). A backup that was never restored is no backup. CI
runs it after try_image.py, which leaves a made-up business in the database:

    python3 tests/image/try_backup.py

It needs what that one needs, the image "rentalos-backup" beside it, and PostgreSQL in a container
named "postgres". The bucket is one on this machine, and each key is made here and thrown away.
"""

import os
import re
import subprocess
import tempfile
from pathlib import Path

from try_image import docker_run, hold, run, services

IMAGE = "rentalos-backup"
BUCKET = "rentalos-bucket"
COPIES = "/tmp/bucket/copies"  # noqa: S108
RESTORED = "rentalos_restored"
#: A made-up value for each variable that the host or a person gives (render.yaml).
MADE_UP = {
    "PGHOST": "localhost",
    "PGPORT": os.environ["DB_PORT"],
    "PGDATABASE": os.environ["DB_NAME"],
    "PGUSER": os.environ["DB_USER"],
    "PGPASSWORD": os.environ["DB_PASSWORD"],
    "BACKUP_BUCKET": "copies",
    "RCLONE_S3_ENDPOINT": "http://127.0.0.1:9000",
    "RCLONE_S3_ACCESS_KEY_ID": "only-for-ci",
    "RCLONE_S3_SECRET_ACCESS_KEY": "only-for-ci-only-for-ci",
}


def psql(database, question):
    asked = ("--no-psqlrc", "--tuples-only", "--no-align", "--command", question)
    return run("docker", "exec", "postgres", "psql", "-U", MADE_UP["PGUSER"], database, *asked)


def is_empty(database):
    return not psql(database, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'").strip()


def in_the_bucket():
    return run("docker", "exec", BUCKET, "ls", COPIES).split()


def make_a_copy(**changes):
    """Runs the job as the host does, with the variables of render.yaml and no other."""
    job = services()["rentalos-backup"]
    return subprocess.run(  # noqa: S603
        docker_run(job, "--rm", image=IMAGE),
        env=os.environ | MADE_UP | changes,
        capture_output=True,
        text=True,
    )


def bring_back(copy, key, database):
    """Runs the script a person runs, with the two files and the name of an empty database."""
    files = [f"--volume={file}:/files/{file.name}:ro" for file in (copy, key)]
    names = [f"--env={name}" for name in ("PGHOST", "PGPORT", "PGUSER", "PGPASSWORD")]
    return subprocess.run(  # noqa: S603
        [
            *("docker", "run", "--rm", "--network=host", *files, *names),
            *(f"--env=PGDATABASE={database}", IMAGE),
            *("restore.sh", f"/files/{copy.name}", f"/files/{key.name}"),
        ],
        env=os.environ | MADE_UP,
        capture_output=True,
        text=True,
    )


def make_a_key(folder, name):
    """A file with a private key, and its public one."""
    told = run("docker", "run", "--rm", IMAGE, "age-keygen", stderr=subprocess.DEVNULL)
    file = folder / name
    file.write_text(told, encoding="utf-8")
    # The container reads it as another user.
    file.chmod(0o644)
    return file, re.search(r"^# public key: (age1\w+)$", told, re.MULTILINE)[1]


def rows_of(database):
    """Every table with how many rows it has, and one sign for all that stands in them."""
    tables = psql(
        database,
        "SELECT quote_ident(tablename) FROM pg_tables WHERE schemaname = 'public' ORDER BY 1",
    ).split()
    each = " UNION ALL ".join(
        f"SELECT '{table}', count(*), md5(coalesce(string_agg(md5(t::text), '' "  # noqa: S608
        f"ORDER BY md5(t::text)), '')) FROM {table} t"
        for table in tables
    )
    lines = (line.split("|") for line in psql(database, each).splitlines())
    return {table: (int(rows), sign) for table, rows, sign in lines}


def shape_of(database):
    """The tables, the rules they hold and the counters. Two things differ in every restore, and
    mean nothing: a random word in two lines, and where PostgreSQL writes the kind of a text and its
    brackets in a rule."""
    dump = ("pg_dump", "-U", MADE_UP["PGUSER"], "--schema-only", "--no-owner", "--no-privileges")
    lines = run("docker", "exec", "postgres", *dump, database).splitlines()
    counters = psql(database, "SELECT sequencename, last_value FROM pg_sequences ORDER BY 1")
    plain = [re.sub(r"::(character varying|text)(\[\])?|[()]", "", line) for line in lines]
    return [line for line in plain if not re.match(r"\\(un)?restrict ", line)], counters


def main():
    folder = Path(tempfile.mkdtemp())
    # The container reads the files in it as another user.
    folder.chmod(0o755)
    key, MADE_UP["BACKUP_RECIPIENT"] = make_a_key(folder, "key.txt")
    other_key, _public = make_a_key(folder, "other.txt")
    login = f"{MADE_UP['RCLONE_S3_ACCESS_KEY_ID']},{MADE_UP['RCLONE_S3_SECRET_ACCESS_KEY']}"
    serve = f"mkdir -p {COPIES} && rclone serve s3 --addr 127.0.0.1:9000 --auth-key {login} "
    run(
        *("docker", "run", "--detach", "--network=host", f"--name={BUCKET}", IMAGE),
        *("bash", "-c", serve + str(Path(COPIES).parent)),
    )

    print("A copy is made, locked and sent")
    made = make_a_copy()
    print(made.stdout, made.stderr)
    hold(made.returncode == 0, "the job ends well")
    [name] = in_the_bucket()
    hold(name in made.stdout, f"{name} is in the bucket")
    copy = folder / name
    with copy.open("wb") as file:
        subprocess.run(
            ["docker", "exec", BUCKET, "cat", f"{COPIES}/{name}"], stdout=file, check=True
        )
    copy.chmod(0o644)
    sent = copy.read_bytes()
    hold(sent.startswith(b"age-encryption.org/v1\n"), "it left locked")
    hold(b"PGDMP" not in sent, "and nothing in it says what it is")

    print("It comes back into an empty database")
    run("docker", "exec", "postgres", "createdb", "-U", MADE_UP["PGUSER"], RESTORED)
    wrong = bring_back(copy, other_key, RESTORED)
    hold(wrong.returncode != 0 and is_empty(RESTORED), "another key opens nothing")
    back = bring_back(copy, key, RESTORED)
    print(back.stdout, back.stderr)
    hold(back.returncode == 0, "the right one does")
    before, after = rows_of(MADE_UP["PGDATABASE"]), rows_of(RESTORED)
    for table in ("customers_customer", "bookings_booking", "stock_item", "users_user"):
        hold(before[table][0] > 0, f"{table} has rows to compare: {before[table][0]}")
    hold(before == after, f"every row of {len(before)} tables is the same")
    hold(shape_of(MADE_UP["PGDATABASE"]) == shape_of(RESTORED), "and so are the tables themselves")
    os.environ["DB_NAME"] = RESTORED
    web = services()["rentalos"]
    run(*docker_run(web, "--rm", command="python manage.py migrate --check"))
    hold(True, "the app finds its database complete")

    print("What goes wrong is said, and harms nothing")
    again = bring_back(copy, key, RESTORED)
    hold(again.returncode != 0 and "is not empty" in again.stderr, "a full database is refused")
    hold(rows_of(RESTORED) == after, "and stays as it was")
    nowhere = bring_back(copy, key, "not_there")
    print(nowhere.stderr)
    said = '"not_there" does not exist' in nowhere.stderr and "not empty" not in nowhere.stderr
    hold(nowhere.returncode != 0 and said, "a database that is not there is not called full")
    for changed, said in (
        ({"PGPASSWORD": "wrong"}, "password authentication failed"),
        ({"RCLONE_S3_SECRET_ACCESS_KEY": "wrong"}, "Forbidden"),
        ({"BACKUP_RECIPIENT": ""}, "Set BACKUP_RECIPIENT"),
        ({"BACKUP_RECIPIENT": "none"}, "recipient"),
    ):
        failed = make_a_copy(**changed)
        print(failed.stderr)
        hold(failed.returncode != 0 and said in failed.stderr, f"{[*changed]}: the job fails")
    hold(in_the_bucket() == [name], "and the first copy is still the only one")


if __name__ == "__main__":
    main()
