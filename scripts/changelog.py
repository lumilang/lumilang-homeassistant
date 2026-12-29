#!/usr/bin/env python3
"""The changelog is written one small file per pull request and put together when a version is released.

Every pull request with a change a person can see adds `changelog.d/<slug>.<kind>.md`; nobody edits CHANGELOG.md
in a pull request, so two pull requests never write the same lines. <kind> is one of
    action-required  changed  added  deprecated  removed  fixed  security  none
The file holds the entry as it will read, a bullet (`- ...`, a longer one continues on lines indented by two spaces) or
several; `none` holds one line saying why the change shows nothing to a person (a test, a CI step, a refactor).

    python3 scripts/changelog.py check [--base REF]   # in CI: a visible change has its file, files well formed
    python3 scripts/changelog.py render               # the Unreleased section, as the release will write it
    python3 scripts/changelog.py release VERSION [--date YYYY-MM-DD]
                                                      # the release pull request: files -> CHANGELOG.md, files removed
    python3 scripts/changelog.py check --release      # on a tag: manifest.json's version has a section, none left
    python3 scripts/changelog.py adopt --source REF --base REF --slug NAME
                                                      # a branch's CHANGELOG.md lines -> files (take_main_in.sh)

@req HA-98
"""

from __future__ import annotations

import argparse
import datetime
import difflib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FRAGMENTS = "changelog.d"
KINDS = (
    "action-required",
    "changed",
    "added",
    "deprecated",
    "removed",
    "fixed",
    "security",
)  # the order a release lists
HEADINGS = {"action-required": "Action required", **{k: k.capitalize() for k in KINDS[1:]}}
# What a person meets: the integration, the editor's source, the blueprints. A change under these needs its file.
VISIBLE = ("custom_components/", "frontend/src/", "blueprints/")
NAME = re.compile(r"^[a-z0-9][a-z0-9-]*\.(" + "|".join((*KINDS, "none")) + r")\.md$")
POINTER = "Changes not yet released are one file each in [changelog.d](changelog.d); a release writes them here."


def fragments(root: Path = ROOT) -> list[Path]:
    folder = root / FRAGMENTS
    return sorted(p for p in folder.glob("*") if p.is_file() and p.name != "README.md") if folder.is_dir() else []


def faults(path: Path) -> list[str]:
    """What is wrong with one file: its name, and that the text is bullets (or one line of reason for `none`)."""
    name = path.name
    if not NAME.match(name):
        return [
            f"{FRAGMENTS}/{name}: the name is <slug>.<{'|'.join((*KINDS, 'none'))}>.md, the slug lower case with dashes"
        ]
    lines = path.read_text("utf-8").rstrip("\n").split("\n")
    if not lines or not lines[0].strip():
        return [f"{FRAGMENTS}/{name}: empty"]
    if name.endswith(".none.md"):
        return [] if len(lines) == 1 else [f"{FRAGMENTS}/{name}: one line, the reason nothing shows"]
    out = []
    if not lines[0].startswith("- "):
        out.append(f"{FRAGMENTS}/{name}: starts with `- `, as a CHANGELOG bullet does")
    for number, line in enumerate(lines[1:], 2):
        if line and not line.startswith(("- ", "  ")):
            out.append(f"{FRAGMENTS}/{name}:{number}: a line that continues an entry is indented by two spaces")
    return out


def entries(root: Path = ROOT) -> dict[str, list[str]]:
    """kind -> the text of its files, in file name order."""
    found: dict[str, list[str]] = {}
    for path in fragments(root):
        slug_kind = path.name.removesuffix(".md").rsplit(".", 1)
        if len(slug_kind) == 2 and slug_kind[1] in KINDS:
            found.setdefault(slug_kind[1], []).append(path.read_text("utf-8").rstrip("\n"))
    return found


def section(heading: str, found: dict[str, list[str]]) -> str:
    parts = [heading, ""]
    for kind in KINDS:
        if kind in found:
            parts += [f"### {HEADINGS[kind]}", *found[kind], ""]
    return "\n".join(parts)


def git(*args: str, root: Path = ROOT) -> str:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout


def release(version: str, date: str, root: Path = ROOT) -> int:
    found = entries(root)
    if not found:
        raise SystemExit(f"no file in {FRAGMENTS}/ to release (a kind `none` entry is not part of a release)")
    log = root / "CHANGELOG.md"
    text = log.read_text("utf-8")
    if re.search(rf"^## {re.escape(version)} ", text, re.M):
        raise SystemExit(f"CHANGELOG.md already has a section for {version}")
    stub = re.search(r"^## Unreleased\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if stub and stub.group(1).strip():
        raise SystemExit(
            "CHANGELOG.md's Unreleased holds lines: move them into changelog.d/ first (changelog.py adopt)"
        )
    new = section(f"## {version} — {date}", found)
    first = re.search(r"^## ", text, re.M)
    head, rest = (text[: first.start()], text[first.start() :]) if first else (text.rstrip("\n") + "\n\n", "")
    rest = re.sub(r"^## Unreleased\n+(?=## )", "", rest, count=1)  # a stub left from before the files
    log.write_text(head + new + "\n" + rest, "utf-8")
    for path in fragments(root):
        path.unlink()
    print(f"CHANGELOG.md: {version} from {sum(len(v) for v in found.values())} files; {FRAGMENTS}/ emptied")
    return 0


def adopt(source: str, base: str, slug: str, root: Path = ROOT) -> int:
    """A branch written before the files: its lines under `## Unreleased` become `changelog.d/<slug>.<kind>.md`.

    `source` is the branch's commit and `base` the commit it started from (the merge base with main); a line outside
    Unreleased is named and left, for a person to place."""
    old = git("show", f"{base}:CHANGELOG.md", root=root).splitlines()
    new = git("show", f"{source}:CHANGELOG.md", root=root).splitlines()
    added = {
        j
        for tag, _, _, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
        if tag in ("insert", "replace")
        for j in range(j1, j2)
    }
    blank = False
    release, kind, found, left = "", "", {}, []
    for number, line in enumerate(new):
        if line.startswith("## "):
            release, kind, blank = line[3:].strip(), "", False
        elif line.startswith("### "):
            kind = next((k for k, h in HEADINGS.items() if h == line[4:].strip()), "")
        elif number in added and not line.strip():
            blank = True
        elif number in added:
            if release == "Unreleased" and kind:
                if blank and line.startswith("  ") and found.get(kind):  # a paragraph break inside one entry
                    found[kind].append("")
                found.setdefault(kind, []).append(line)
                blank = False
            else:
                left.append(line)
    for kind, lines in found.items():
        (root / FRAGMENTS).mkdir(exist_ok=True)
        (root / FRAGMENTS / f"{slug}.{kind}.md").write_text("\n".join(lines) + "\n", "utf-8")
    print(
        f"{sum(map(len, found.values()))} line(s) moved to {FRAGMENTS}/{slug}.<kind>.md ({', '.join(found) or 'none'})"
    )
    for line in left:
        print(f"not under Unreleased, left for you to place: {line[:100]}")
    return 0


def check_release(root: Path = ROOT) -> int:
    version = json.loads((root / "custom_components/lumilang/manifest.json").read_text("utf-8"))["version"]
    bad = []
    if not re.search(rf"^## {re.escape(version)} ", (root / "CHANGELOG.md").read_text("utf-8"), re.M):
        bad.append(
            f"CHANGELOG.md has no section for {version}, the version manifest.json holds: scripts/changelog.py release"
        )
    bad += [f"{FRAGMENTS}/{p.name} is not in a release yet" for p in fragments(root)]
    print("\n".join(bad) or f"CHANGELOG.md has {version}, and {FRAGMENTS}/ is empty")
    return 1 if bad else 0


def check(base: str, root: Path = ROOT) -> int:
    bad = [f for path in fragments(root) for f in faults(path)]
    merge_base = git("merge-base", base, "HEAD", root=root).strip()
    changed = [
        line.split("\t")
        for line in git("diff", "--name-status", "--no-renames", f"{merge_base}...HEAD", root=root).splitlines()
    ]
    visible = [p for _, p in changed if p.startswith(VISIBLE)]
    added = [
        p for status, p in changed if status == "A" and p.startswith(f"{FRAGMENTS}/") and not p.endswith("README.md")
    ]
    removed = [p for status, p in changed if status == "D" and p.startswith(f"{FRAGMENTS}/")]
    bumped = any(p == "custom_components/lumilang/manifest.json" for _, p in changed)
    # the release pull request removes the files it writes into CHANGELOG.md, or (the first one) bumps the version beside it
    released = bool(removed) or (bumped and any(p == "CHANGELOG.md" for _, p in changed))
    if any(p == "CHANGELOG.md" for _, p in changed) and not released:
        bad.append(f"CHANGELOG.md is written by the release from {FRAGMENTS}/; add a file there instead of editing it")
    if visible and not added and not released:
        bad.append(
            f"{visible[0]} changes what a person sees ({len(visible)} files), and the pull request adds "
            f"no {FRAGMENTS}/<slug>.<kind>.md: "
            f"write the entry there, or <slug>.none.md with the reason nothing shows (scripts/changelog.py)"
        )
    print(
        "\n".join(bad)
        or f"{len(added)} changelog file(s) added, {len(visible)} visible file(s) changed, "
        f"all {len(fragments(root))} files well formed"
    )
    return 1 if bad else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("check")
    one.add_argument("--base", default="origin/main")
    one.add_argument("--release", action="store_true")
    commands.add_parser("render")
    two = commands.add_parser("release")
    two.add_argument("version")
    two.add_argument("--date", default=datetime.date.today().isoformat())
    three = commands.add_parser("adopt")
    three.add_argument("--source", required=True)
    three.add_argument("--base", required=True)
    three.add_argument("--slug", required=True)
    arguments = parser.parse_args()
    if arguments.command == "render":
        print(section("## Unreleased", entries()))
        return 0
    if arguments.command == "release":
        return release(arguments.version, arguments.date)
    if arguments.command == "adopt":
        return adopt(arguments.source, arguments.base, arguments.slug)
    return check_release() if arguments.release else check(arguments.base)


if __name__ == "__main__":
    sys.exit(main())
