"""Tries the image a server runs (Dockerfile), as the host will run it: with the commands and the
variables of render.yaml, and the memory of its plan. CI runs it, because the laptop has no Docker
(ADR-0004, ADR-0026):

    python3 tests/image/try_image.py

It needs Docker, an image named "rentalos", an empty PostgreSQL 18 on this machine, and yq, which
reads render.yaml. A made-up value for each variable that a person or the host gives stands in the
environment. Everything it makes is made up.
"""

import json
import re
import shlex
import socket
import subprocess
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import quote, urlencode

HERE = Path(__file__).parent
IMAGE = "rentalos"
WEB = "rentalos-web"
HOST = "rentalos.example"
#: The memory of the plan in render.yaml, 0.5c-512mb.
MEMORY = "512m"
#: How much more memory of its own the site may hold after 100 more papers, in MB. It was at most 5
#: when this was measured, and 45 while each paper kept some of it.
MAY_GROW = 15
#: Asked for on a page, to see that no log keeps it.
SEARCHED = "9000000001"
#: What a stranger tries to write into the log as a line of its own.
FORGED = "GET /made-up-line/ 200"
#: The Owner of the made-up business (the command "demo").
OWNER = "ramesh@example.com"


def run(*command, **options):
    """What the command printed. It stops here when the command fails."""
    done = subprocess.run(command, stdout=subprocess.PIPE, text=True, encoding="utf-8", **options)
    if done.returncode:
        raise SystemExit(f"{shlex.join(command)}\n{done.stdout}\nended with {done.returncode}")
    return done.stdout


def services():
    told = json.loads(run("yq", "--output-format=json", ".", "render.yaml"))
    return {service["name"]: service for service in told["services"]}


def docker_run(service, *options, command="", image=IMAGE):
    """The arguments that start one service with its own variables and no other. When only the name
    is given, Docker takes the value from this environment."""
    names = [
        "--env=" + one["key"] + (f"={one['value']}" if "value" in one else "")
        for one in service["envVars"]
    ]
    limits = ["--network=host", f"--memory={MEMORY}", f"--memory-swap={MEMORY}"]
    return ["docker", "run", *options, *limits, *names, image, *shlex.split(command)]


class Visitor:
    """A browser, as the host's proxy hands its requests on: over plain http, with the header that
    says the person came over https."""

    def __init__(self, proto="https"):
        self.proto = proto
        self.cookies = {}

    def ask(self, method, address, form=None):
        headers = {"Host": HOST, "X-Forwarded-Proto": self.proto}
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{name}={value}" for name, value in self.cookies.items())
        if form is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            headers["Origin"] = f"https://{HOST}"
        connection = HTTPConnection("127.0.0.1", 10000, timeout=60)
        connection.request(method, address, form and urlencode(form), headers)
        answer = connection.getresponse()
        answer.body = answer.read()
        for cookie in answer.headers.get_all("Set-Cookie", []):
            name, value = cookie.split(";")[0].split("=", 1)
            self.cookies[name] = value
        return answer


def expect(answer, status):
    if answer.status != status:
        raise SystemExit(f"Expected {status}, got {answer.status}: {answer.body[:2000]!r}")
    return answer


def hold(true, words):
    if not true:
        raise SystemExit(f"Not so: {words}")
    print(f"  {words}")


def wait_until_it_answers():
    for _ in range(60):
        try:
            return expect(Visitor("http").ask("GET", "/health/"), 200)
        except OSError:
            time.sleep(1)
    raise SystemExit("The site did not start.")


def fonts_in(pdf):
    """The names of the fonts inside a PDF. They stand in its packed parts."""
    parts = [pdf]
    for packed in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.DOTALL):
        try:
            parts.append(zlib.decompress(packed))
        except zlib.error:
            continue
    found = re.findall(rb"/BaseFont\s*/([^\s/>]+)", b"\n".join(parts))
    return {name.decode().split("+")[-1] for name in found}


def ask_beside_slow_senders():
    """A few forms that stop in the middle hold a thread of the app each. The others get their
    answer all the same, and a form that ends there counts for nothing (config/refusals.py)."""
    form = f"csrfmiddlewaretoken={'a' * 32}&who=ZZZZ-ZZZZ".encode()
    senders = []
    for _number in range(8):
        sender = HTTPConnection("127.0.0.1", 10000, timeout=60)
        sender.putrequest("POST", "/sign-in/", skip_host=True)
        for name, value in {
            "Host": HOST,
            "X-Forwarded-Proto": "https",
            "Origin": f"https://{HOST}",
            "Cookie": f"csrftoken={'a' * 32}",
            "Content-Type": "application/x-www-form-urlencoded",
            "Content-Length": str(len(form) + 1),
        }.items():
            sender.putheader(name, value)
        sender.endheaders(form)
        senders.append(sender)
    began = time.monotonic()
    expect(Visitor("http").ask("GET", "/health/"), 200)
    hold(time.monotonic() - began < 5, "slow senders keep nobody else waiting")
    for sender in senders:
        sender.sock.shutdown(socket.SHUT_WR)
        expect(sender.getresponse(), 403)
        sender.close()
    print("  a form that was cut on its way is not taken")


def ask_as_a_visitor():
    page = expect(Visitor().ask("GET", f"/sign-in/?q={SEARCHED}"), 200)
    hold(page.headers["Strict-Transport-Security"], "a page tells the browser to keep to https")
    hold("script-src 'self'" in page.headers["Content-Security-Policy"], "and its strict policy")
    moved = expect(Visitor("http").ask("GET", "/sign-in/"), 301)
    hold(moved.headers["Location"] == f"https://{HOST}/sign-in/", "plain http goes on to https")
    expect(Visitor().ask("GET", "/admin/login/"), 404)
    print("  the admin has no page")
    expect(Visitor().ask("GET", f"/nope%0A{quote(FORGED)}"), 404)

    # More than one send may hold (config/refusals.py). The visitor still gets an answer.
    expect(Visitor().ask("POST", "/sign-in/", {"who": "x" * 20_000_000}), 413)
    print("  a send that is too big is refused")
    ask_beside_slow_senders()

    files = set(re.findall(r'"(/static/[^"#]+)', page.body.decode()))
    hold(files, "the page has its files")
    for file in files:
        hold(re.search(r"\.[0-9a-f]{12}\.\w+$", file), f"{file} has a hash in its name")
        kept = expect(Visitor().ask("GET", file), 200).headers["Cache-Control"]
        hold("immutable" in kept, "and is kept for good")


def sign_in(codes):
    """The Office Staff, with the code that the demo printed."""
    visitor = Visitor()
    page = expect(visitor.ask("GET", "/sign-in/"), 200).body.decode()
    boxes = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', page))
    code = re.search(r"^ +Office Staff +(\S+)", codes, re.MULTILINE)[1]
    expect(visitor.ask("POST", "/sign-in/", boxes | {"who": code}), 302)
    hold("sessionid" in visitor.cookies, "a person signs in with a code")
    return visitor


def own_memory():
    """The memory of the site itself, in MB, without the files that the system can let go."""
    told = run("docker", "exec", WEB, "cat", "/sys/fs/cgroup/memory.stat")
    return int(re.search(r"^anon (\d+)$", told, re.MULTILINE)[1]) / 1_000_000


def make_papers(visitor, paper, how_many):
    """From four phones at a time, so several threads of the app make them."""
    with ThreadPoolExecutor(4) as phones:
        for answer in phones.map(lambda _: visitor.ask("GET", paper), range(how_many)):
            expect(answer, 200)


def make_many_papers(visitor, paper):
    """A paper gives its memory back. A site that keeps a little of each one looks healthy for
    weeks, and then the host stops it in the middle of work (ADR-0023)."""
    # The first ones fill what the site keeps for all of them, like the fonts.
    make_papers(visitor, paper, 50)
    before = own_memory()
    make_papers(visitor, paper, 100)
    after = own_memory()
    print(f"  the site's own memory: {before:.0f} MB, and {after:.0f} after 100 more papers")
    hold(after - before < MAY_GROW, "a paper gives its memory back")


def cut_the_database(web, visitor):
    """Every connection of the site to its database ends, as when the host restarts the database.
    The next pages open all the same."""
    ends = (
        "from django.db import connection\n"
        "connection.cursor().execute('SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
        " WHERE usename = current_user AND pid <> pg_backend_pid()')"
    )
    command = f"python manage.py shell --verbosity 0 --command {shlex.quote(ends)}"
    run(*docker_run(web, "--rm", command=command))
    for _ in range(20):
        expect(visitor.ask("GET", "/bookings/"), 200)
    print("  the site comes back by itself when its database was restarted")


def main():
    on_render = services()
    web, cleanup = on_render["rentalos"], on_render["rentalos-cleanup"]
    staging = on_render["rentalos-staging"]

    print("The database is made ready")
    run(*docker_run(web, "--rm", command=web["preDeployCommand"]))
    asked = "sh -c 'getent passwd app; stat --format=%U-%a /home/app/.ssh'"
    told = run(*docker_run(web, "--rm", command=asked)).split()
    hold(told[0].endswith(":/bin/bash") and told[1] == "app-700", "the host can open its shell")
    # As the runbook says it, for a person at the server: with "uv run".
    demo = "uv run python manage.py demo --staging"
    refused = subprocess.run(docker_run(web, "--rm", command=demo), capture_output=True, text=True)
    said = refused.returncode and "does not say that it is staging" in refused.stderr
    hold(said, "the real server refuses the made-up business")
    codes = run(*docker_run(staging, "--rm", command=demo))
    by_phone = f"uv run python manage.py sign_in_code {OWNER}"
    told = run(*docker_run(web, "--rm", command=by_phone))
    hold(told.startswith("Code "), "an Owner whom no email reaches gets a code by phone")
    script = shlex.quote((HERE / "make_estimate.py").read_text(encoding="utf-8"))
    in_shell = f"python manage.py shell --verbosity 0 --command {script}"
    paper = run(*docker_run(web, "--rm", command=in_shell))

    print("The site starts")
    run(*docker_run(web, "--detach", f"--name={WEB}"))
    wait_until_it_answers()
    print("  the health check answers over plain http")
    ask_as_a_visitor()

    print("One paper is made")
    visitor = sign_in(codes)
    began = time.monotonic()
    pdf = expect(visitor.ask("GET", paper.strip()), 200).body
    print(f"  the first PDF took {time.monotonic() - began:.1f} seconds")
    hold(pdf.startswith(b"%PDF-"), "it is a PDF")
    fonts = fonts_in(pdf)
    hold(any("Bill" in name for name in fonts), f"with the paper's own font: {sorted(fonts)}")
    hold(
        any("Noto" in name and "Malayalam" in name for name in fonts),
        "and a font with Malayalam letters for the customer's name",
    )

    print("Many papers are made")
    make_many_papers(visitor, paper.strip())
    print(run("docker", "stats", "--no-stream", "--format", "  memory now: {{.MemUsage}}", WEB))
    cut_the_database(web, visitor)

    print("The nightly clean-up")
    run(*docker_run(cleanup, "--rm", command=cleanup["dockerCommand"]))
    expect(visitor.ask("GET", "/bookings/"), 200)
    print("  it runs, and leaves a session that still counts")

    print("The site stops")
    run("docker", "stop", "--time=60", WEB)
    log = run("docker", "logs", WEB, stderr=subprocess.STDOUT)
    print(log)
    hold("GET /sign-in/ 200" in log, "the log says which pages were asked for")
    hold(SEARCHED not in log, "and never what was searched for")
    lines = [line for line in log.splitlines() if line.startswith("GET /nope")]
    hold(len(lines) == 1 and "%0A" in lines[0], "an address with a line break stays one line")
    hold(not re.search(f"^{FORGED}", log, re.MULTILINE), "and nobody writes a line of their own")
    hold("Traceback" not in log and "ERROR" not in log, "nothing went wrong meanwhile")
    ended = run("docker", "inspect", "--format={{.State.ExitCode}}", WEB).strip()
    hold(ended == "0", "it stopped by itself, with nothing cut off")


if __name__ == "__main__":
    main()
