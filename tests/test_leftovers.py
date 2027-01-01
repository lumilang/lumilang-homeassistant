"""No old read form is left: a `{"$": key}` in a read slot, `{"expr": ...}`, a compare or pick object, a text list.

The language reads a value as a string (`"{key}"`, `"{level > 5 ? 'lit' : ''}"`). `$` stays only where a control writes
back or a binding names a key, and a form with `min`, `max` or `ease` stays as the engine left it. This scans every
document the integration can produce and every source, test and fixture file, and names each leftover by file and line.
The positions below are the whole list of what may stay; it may only shrink."""

from __future__ import annotations

import ast
import gzip
import json
from pathlib import Path
from typing import Any

import pytest

from .documents import documents

ROOT = Path(__file__).resolve().parent.parent
WRITE_BACK = {"value", "checked", "src", "selected", "each", "emit", "change"}  # `$` names the key a control writes
KEPT = {"min", "max", "ease"}  # a form carrying one stays as written (the bindings plan replaces them)
COMPARE = {"eq", "ne", "gt", "lt", "ge", "le"}
# (file, why): old forms that may stay although no position above allows them. Remove an entry when its code goes.
ALLOWED: list[tuple[str, str]] = [
    ("tests/test_assistant_document.py", "attacks written in the old forms: the gate reads them too"),
    (
        "tests/fixtures/designs_v1.json",
        "designs as the release wrote them; tests/test_from_0_4_11.py holds that load takes them to value strings",
    ),
    (
        "tests/fixtures/designs_v2.json",
        "designs as the release wrote them; tests/test_from_0_4_11.py holds that load takes them to value strings",
    ),
    (
        "tests/fixtures/xml_pairs.json.gz",
        "display-fleet's own examples as its migrator left them: a compare or pick under `checked` or `src`",
    ),
    (
        "tests/test_legacy.py",
        "the old forms the refusal of a document is held against",
    ),
    (
        "tests/test_from_0_4_11.py",
        "the old forms the load of a saved design is held against",
    ),
    (
        "tests/fixtures/ha_lib_tile.json",
        "ha@2.0.0 as published, the loader's sample of a library it must still take apart; not the pinned one",
    ),
]


def _old(keys: list[Any]) -> bool:
    ks = [k for k in keys if isinstance(k, str)]
    return len(ks) == len(keys) and ("$" in ks) != ("expr" in ks) and "type" not in ks


def _positioned(keys: list[Any], key: str | None, parent: str | None) -> bool:
    """Whether an old form with `keys` under `key` (in a dict under `parent`) is where one may stay."""
    return (
        ("$" in keys and key in WRITE_BACK and not set(keys) & (COMPARE | {"then", "else"}))
        or (parent == "binding" and keys == ["$"])
        or bool(set(keys) & KEPT)
    )


def _json_leftovers(v: Any, path: str = "", key: str | None = None, parent: str | None = None) -> list[str]:
    out: list[str] = []
    if isinstance(v, dict):
        if _old(list(v)) and not _positioned(list(v), key, parent):
            out.append(path or "/")
        for k, x in v.items():
            out += _json_leftovers(x, f"{path}/{k}", k, key)
    elif isinstance(v, list):
        for i, x in enumerate(v):
            out += _json_leftovers(x, f"{path}/{i}", key, parent)
    return out


def _source_leftovers(path: Path) -> list[tuple[int, str]]:
    """(line, text) of each old-form dict literal in a Python file, and each `x["$"] = ...` / `x["expr"] = ...`."""
    tree = ast.parse(path.read_text("utf-8"))
    found: list[tuple[int, str]] = []

    def const(n: ast.AST) -> Any:
        return n.value if isinstance(n, ast.Constant) else None

    def visit(n: ast.AST, key: str | None, parent: str | None) -> None:
        if isinstance(n, ast.Dict):
            keys = [const(k) if k is not None else None for k in n.keys]
            if _old([k for k in keys if k is not None]) and None not in keys and not _positioned(keys, key, parent):
                found.append((n.lineno, ast.unparse(n)[:90]))
            for k, v in zip(n.keys, n.values, strict=True):
                visit(v, const(k) if k is not None else key, key)
            return
        if isinstance(n, ast.DictComp):
            visit(n.value, None, key)
            return
        if isinstance(n, ast.Compare) and isinstance(n.left, ast.Subscript) and isinstance(const(n.left.slice), str):
            for c in n.comparators:  # `node["src"] == {...}`: the form sits under that key
                visit(c, const(n.left.slice), None)
            return
        if isinstance(n, ast.Assign) and any(
            isinstance(t, ast.Subscript) and const(t.slice) in ("$", "expr") for t in n.targets
        ):
            found.append((n.lineno, ast.unparse(n)[:90]))
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Subscript):
            visit(n.value, const(n.targets[0].slice), None)
            return
        carry = isinstance(
            n, (ast.List, ast.Tuple, ast.Set, ast.IfExp, ast.BoolOp, ast.BinOp, ast.Starred, ast.ListComp)
        )
        for child in ast.iter_child_nodes(n):
            visit(child, key if carry else None, parent if carry else None)

    visit(tree, None, None)
    return found


def _allowed(rel: str) -> bool:
    return any(rel == file or rel.startswith(file + "/") for file, _ in ALLOWED)


def _holds_leftover(path: Path) -> bool:
    if path.is_dir():
        return any(_holds_leftover(p) for p in sorted(path.rglob("*")) if p.is_file())
    if path.suffix == ".py":
        return bool(_source_leftovers(path))
    try:
        raw = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
        return bool(_json_leftovers(json.loads(raw)))
    except ValueError:
        return False


def test_the_allowed_list_names_files_that_still_need_it() -> None:
    """An entry whose file holds no old form is deleted, so the list only shrinks."""
    for file, why in ALLOWED:
        assert why and _holds_leftover(ROOT / file), f"{file} holds no old form: delete its entry"


def test_no_source_or_test_builds_an_old_form() -> None:
    bad = []
    files = [
        *(ROOT / "custom_components/lumilang").glob("*.py"),
        *(ROOT / "tests").rglob("*.py"),
        *(ROOT / "scripts").glob("*.py"),
    ]
    for path in sorted(files):
        rel = str(path.relative_to(ROOT))
        if _allowed(rel) or path.name == "test_leftovers.py":
            continue
        bad += [f"{rel}:{line}: {text}" for line, text in _source_leftovers(path)]
    assert not bad, "old read forms:\n" + "\n".join(bad)


def test_no_fixture_holds_an_old_form() -> None:
    bad = []
    files = [
        *(ROOT / "tests").rglob("*.json.gz"),
        *(ROOT / "tests").rglob("*.json"),
        *(ROOT / "custom_components").rglob("*.json"),
        *(ROOT / "schema").glob("*.json"),
    ]
    for path in sorted(files):
        rel = str(path.relative_to(ROOT))
        if _allowed(rel):
            continue
        try:
            raw = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
            doc = json.loads(raw)
        except ValueError:
            continue
        bad += [f"{rel}: {where}" for where in _json_leftovers(doc)]
    assert not bad, "old read forms:\n" + "\n".join(bad[:40])


@pytest.fixture(scope="module")
def corpus() -> dict[str, dict]:
    return documents()


@pytest.mark.documents
def test_no_document_the_integration_builds_holds_an_old_form(corpus) -> None:
    """Every fixture design on every board, one tile of every kind, the alert and identify layers, the starters."""
    bad = [f"{label}: {where}" for label, doc in corpus.items() for where in _json_leftovers(doc)]
    assert not bad, f"{len(bad)} old read forms, such as:\n" + "\n".join(bad[:20])
