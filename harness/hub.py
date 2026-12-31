"""A throwaway store hub for the store e2e: lumilang-fleet-api with IDP=stub on a fresh, migrated Postgres.

Nothing here knows a real identity provider or a real secret: sign-in is the hub's own stub form (any name, any
email; the hub refuses it under NODE_ENV=production), the cookie and service tokens are random per run, and the
database is a new cluster in the run's work directory. The personas get fixed user ids before the hub starts, so
STORE_OPEN_ACCOUNTS and DEV_OFFICIAL_OWNER can name them.

    FFA_DIR=<server checkout> python harness/hub.py serve     # until Ctrl-C
"""

from __future__ import annotations

from dataclasses import dataclass, field
import glob
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import subprocess
import tempfile
import time
from typing import IO
from urllib.error import URLError
from urllib.request import urlopen

FFA_REPO = "https://github.com/lumilang/private-server.git"


@dataclass(frozen=True)
class Persona:
    key: str
    id: str
    name: str
    email: str

    @property
    def subject(self) -> str:
        return f"stub:{self.email}"  # what the stub provider signs this email in as (lumilang-fleet-api src/app.ts)


PERSONAS = {
    p.key: p
    for p in (
        Persona("anna", "e2e0a000-0000-4000-8000-00000000a001", "Anna E2E", "anna@example.test"),
        Persona("ben", "e2e0a000-0000-4000-8000-00000000b002", "Ben E2E", "ben@example.test"),
        Persona("olive", "e2e0a000-0000-4000-8000-00000000c003", "Olive Official", "olive@example.test"),
    )
}


def pg_bin() -> Path:
    """$PG_BIN, else the newest /usr/lib/postgresql/<n>/bin (Debian, Ubuntu, GitHub's runners), else $PATH."""
    if env := os.environ.get("PG_BIN"):
        return Path(env)
    found = sorted(glob.glob("/usr/lib/postgresql/*/bin/initdb"), key=lambda p: int(p.split("/")[4]))
    if found:
        return Path(found[-1]).parent
    if which := shutil.which("initdb"):
        return Path(which).parent
    raise SystemExit("no initdb: install PostgreSQL (apt install postgresql) or set PG_BIN")


def free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@dataclass
class Hub:
    ffa_dir: Path
    port: int = 18080
    pg_port: int = 0
    node: str = field(default_factory=lambda: os.environ.get("NODE_BIN", "node"))
    workdir: Path | None = None
    procs: list[subprocess.Popen] = field(default_factory=list)
    logfile: IO | None = None
    service_token: str = field(default="", repr=False)
    env: dict[str, str] = field(default_factory=dict, repr=False)
    extra_env: dict[str, str] = field(
        default_factory=dict
    )  # more of the hub's settings (STUDIO_URL for the studio story)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"  # a loopback http origin is the only http PUBLIC_URL the hub takes

    @property
    def database_url(self) -> str:
        return f"postgres://e2e@127.0.0.1:{self.pg_port}/hub"

    def up(self) -> Hub:
        self.workdir = Path(tempfile.mkdtemp(prefix="dfha-hub-"))
        self.logfile = (self.workdir / "hub.log").open("w")
        self.pg_port = self.pg_port or free_port()
        try:
            self._check_source()
            self._postgres_up()
            self._run([self.node, "src/db/cli.ts", "migrate"], cwd=self.ffa_dir / "store")
            self._seed_personas()
            self._hub_up()
        except BaseException as err:
            err.add_note(self.log()[-4000:])
            self.down()
            raise
        return self

    def _check_source(self) -> None:
        if not (self.ffa_dir / "src" / "main.ts").is_file():
            raise SystemExit(f"{self.ffa_dir} is not a server checkout (set FFA_DIR)")
        found = subprocess.run([self.node, "--version"], capture_output=True, text=True, check=True).stdout.strip()
        if int(found.lstrip("v").split(".")[0]) < 24:
            raise SystemExit(f"{self.node} is {found}; the hub runs its TypeScript on node 24 or newer (NODE_BIN)")
        if not (self.ffa_dir / "node_modules").is_dir():
            self._run(["npm", "ci", "--omit=dev", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=self.ffa_dir)

    def _as_db_owner(self) -> list[str]:
        """initdb and postgres refuse root: as root (a lab), they run as the `postgres` user."""
        return ["runuser", "-u", "postgres", "--"] if os.geteuid() == 0 else []

    def _postgres_up(self) -> None:
        assert self.workdir is not None
        data, bindir = self.workdir / "pg", pg_bin()
        data.mkdir()
        if os.geteuid() == 0:
            shutil.chown(self.workdir, "postgres")
            shutil.chown(data, "postgres")
        pre = self._as_db_owner()
        self._run(
            [*pre, str(bindir / "initdb"), "-D", str(data), "-U", "e2e", "--auth=trust", "-E", "UTF8", "--no-sync"]
        )
        opts = ["listen_addresses=127.0.0.1", f"port={self.pg_port}", f"unix_socket_directories={data}", "fsync=off"]
        self.procs.append(
            subprocess.Popen(
                [*pre, str(bindir / "postgres"), "-D", str(data), *(a for o in opts for a in ("-c", o))],
                stdout=self.logfile,
                stderr=subprocess.STDOUT,
            )
        )
        deadline = time.monotonic() + 30
        while subprocess.run(
            [str(bindir / "pg_isready"), "-q", "-h", "127.0.0.1", "-p", str(self.pg_port), "-U", "e2e"]
        ).returncode:
            if time.monotonic() > deadline or self.procs[-1].poll() is not None:
                raise SystemExit("postgres did not start")
            time.sleep(0.2)
        self._run([str(bindir / "createdb"), "-h", "127.0.0.1", "-p", str(self.pg_port), "-U", "e2e", "hub"])
        self.psql_cmd = [str(bindir / "psql"), "-X", "-q", "-v", "ON_ERROR_STOP=1", self.database_url]

    def psql(self, sql: str) -> str:
        """SQL against the hub's own throwaway database (evidence and the persona seed only)."""
        return subprocess.run([*self.psql_cmd, "-At", "-c", sql], capture_output=True, text=True, check=True).stdout

    def _seed_personas(self) -> None:
        rows = ",".join(f"('{p.id}')" for p in PERSONAS.values())
        links = ",".join(f"('stub', '{p.subject}', '{p.id}')" for p in PERSONAS.values())
        self.psql(
            f"insert into users (id) values {rows}; insert into identities (provider, subject, user_id) values {links};"
        )

    def _hub_up(self) -> None:
        self.service_token = secrets.token_urlsafe(32)
        ids = [PERSONAS[k].id for k in ("anna", "ben", "olive")]
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": os.environ.get("HOME", "/tmp"),
            "NODE_ENV": "development",  # IDP=stub is refused under production
            "HOST": "127.0.0.1",
            "PORT": str(self.port),
            "PUBLIC_URL": self.url,
            "RETURN_TO_ALLOW": f"{self.url}/",
            "IDP": "stub",
            "COOKIE_SECRET": secrets.token_urlsafe(32),
            "DATABASE_URL": self.database_url,
            "MCP_SERVICE_TOKEN": self.service_token,  # the fixture author's writes (store/DESIGN.md 3.4) and the relay
            "STORE_CHANNEL": "dev",
            "STORE_COMMUNITY": "on",  # shared designs have their pages; the server's default is off
            "STORE_OPEN_ACCOUNTS": ",".join(ids),  # the personas may release beyond private (CLD-66, dev store only)
            "DEV_OFFICIAL_OWNER": PERSONAS["olive"].id,  # her unlisted items are the listed collection
            "OBJECT_STORE": "fs",  # photos of shared designs (HA-281)
            "OBJECT_STORE_DIR": str(self.workdir / "photos"),
            **self.extra_env,
        }
        self.procs.append(
            subprocess.Popen(
                [self.node, "src/main.ts"],
                cwd=self.ffa_dir,
                env=self.env,
                stdout=self.logfile,
                stderr=subprocess.STDOUT,
            )
        )
        deadline = time.monotonic() + 60
        while True:
            try:
                with urlopen(f"{self.url}/.well-known/openid-configuration", timeout=5) as r:
                    if json.load(r).get("issuer", "").rstrip("/") == self.url:
                        return
            except (URLError, OSError, ValueError):
                pass
            if time.monotonic() > deadline or self.procs[-1].poll() is not None:
                raise SystemExit("the hub did not start")
            time.sleep(0.3)

    def _run(self, cmd: list[str], cwd: Path | None = None) -> None:
        env = {**os.environ, "DATABASE_URL": self.database_url} if self.pg_port else None
        out = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
        if self.logfile:
            self.logfile.write(f"$ {' '.join(cmd)}\n{out.stdout}{out.stderr}")
            self.logfile.flush()
        if out.returncode:
            raise SystemExit(f"{' '.join(cmd[:3])}: exit {out.returncode}: {(out.stderr or out.stdout)[-800:]}")

    def log(self) -> str:
        return (self.workdir / "hub.log").read_text() if self.workdir and (self.workdir / "hub.log").exists() else ""

    def down(self, keep: Path | None = None) -> None:
        """Stop the hub, then Postgres, and delete the cluster; `keep`: copy the log there first."""
        for p in reversed(self.procs):
            p.send_signal(signal.SIGTERM if p is self.procs[-1] else signal.SIGINT)  # SIGINT: postgres's fast shutdown
            try:
                p.wait(30)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        self.procs.clear()
        if self.logfile:
            self.logfile.close()
            self.logfile = None
        if keep and self.workdir and (self.workdir / "hub.log").exists():
            shutil.copy(self.workdir / "hub.log", keep / "hub.log")
        if self.workdir:
            shutil.rmtree(self.workdir, ignore_errors=True)
            self.workdir = None


def checkout(ref: str, into: Path) -> Path:
    """lumilang/private-server at `ref`; GITHUB_TOKEN (private repo) goes in git's environment, not its command line."""
    env = dict(os.environ)
    if token := os.environ.get("GITHUB_TOKEN"):
        env |= {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader"}
        env["GIT_CONFIG_VALUE_0"] = f"Authorization: Bearer {token}"
    url = os.environ.get("FFA_REPO", FFA_REPO)
    subprocess.run(["git", "clone", "-q", "--filter=blob:none", url, str(into)], check=True, env=env)
    subprocess.run(["git", "-C", str(into), "checkout", "-q", ref], check=True)
    return into


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=("serve",))
    ap.add_argument("--port", type=int, default=18080)
    a = ap.parse_args()
    hub = Hub(Path(os.environ.get("FFA_DIR", "../private-server")).resolve(), a.port).up()
    print(f"hub at {hub.url} (IDP=stub), database {hub.database_url}, personas: {', '.join(PERSONAS)}")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        signal.pause()
    except KeyboardInterrupt:
        pass
    finally:
        hub.down()


if __name__ == "__main__":
    main()
