#!/usr/bin/env python3
"""What this integration imports and calls from Home Assistant, checked against the Home Assistant that is installed.

    python scripts/ha_signatures.py [--json]      # run with the interpreter of the Home Assistant to check

For every `from homeassistant... import name` in custom_components/lumilang it reads that module's source (nothing is
imported, so a missing dependency hides nothing) and looks for the name; for every call of such a name, or of
`alias.function(...)` where the alias is an imported homeassistant module, it reads the function's signature and reports
each keyword the call passes that the function does not take. Run it with each Home Assistant release the integration
claims (hacs.json's minimum up to the newest) and compare: a line in one release only is a call to code that release
does not have. Method calls on objects (`hass.config_entries.x(...)`) are not seen. Version handling in the integration
asks what the installed function takes (`draft._ask`), never which release it is.  @req HA-117
"""

from __future__ import annotations

import ast
import functools
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "lumilang"
Source = tuple[ast.Module, Path]


@functools.cache
def source_of(module: str) -> Source | None:
    """The parsed source of a homeassistant module (a package's __init__), found without importing it."""
    root = Path(importlib.util.find_spec("homeassistant").submodule_search_locations[0])  # type: ignore[union-attr]
    base = root.joinpath(*module.split(".")[1:])
    for path in (base / "__init__.py", base.with_suffix(".py")):
        if path.is_file():
            return ast.parse(path.read_text("utf-8")), path
    return None


def bodies(tree: ast.AST):
    """Statements at the top of a module, and inside the `if` and `try` blocks that sit there."""
    for node in getattr(tree, "body", []):
        yield node
        if isinstance(node, (ast.If, ast.Try)):
            for block in (
                node.body,
                *([node.orelse] if node.orelse else []),
                *[h.body for h in getattr(node, "handlers", [])],
            ):
                yield from bodies(ast.Module(body=block, type_ignores=[]))


def find(module: str, name: str, seen: tuple[str, ...] = ()) -> ast.AST | str | None:
    """`name` as `module` defines it: its def or class, "other" for any other binding, a submodule's name, or None.
    A name a package gets from a sibling file (`from .task import x`) is followed there."""
    if (module, name) in seen or (src := source_of(module)) is None:
        return None
    tree, path = src
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    for node in bodies(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name:
            return node
        if isinstance(node, ast.TypeAlias) and node.name.id == name:
            return "other"
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and name in {
            t.id for t in (node.targets if isinstance(node, ast.Assign) else [node.target]) if isinstance(t, ast.Name)
        }:
            return "other"
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if (alias.asname or alias.name) == name:
                    base = (
                        ".".join(package.split(".")[: len(package.split(".")) - node.level + 1]) if node.level else ""
                    )
                    target = (
                        f"{base}.{node.module}" if node.level and node.module else base if node.level else node.module
                    )
                    return find(target, alias.name, (*seen, (module, name))) or "other"
    if path.name == "__init__.py" and source_of(f"{module}.{name}") is not None:  # a package's module
        return "module"
    return None


def takes(func: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str] | None:
    """The keywords `func` takes; None when it takes any (**kwargs)."""
    a = func.args
    return None if a.kwarg else {x.arg for x in [*a.posonlyargs, *a.args, *a.kwonlyargs]}


def report() -> dict[str, list[str]]:
    missing: set[str] = set()
    bad: set[str] = set()
    for path in sorted(ROOT.rglob("*.py")):
        tree = ast.parse(path.read_text("utf-8"))
        names: dict[str, tuple[str, ast.AST | str, str]] = {}  # local name -> (module, what it is, own name)
        rel = path.relative_to(ROOT.parent.parent)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.split(".")[0] == "homeassistant"
                and not node.level
            ):
                if source_of(node.module) is None:
                    missing.add(f"{rel}:{node.lineno} module {node.module}: not there")
                    continue
                for alias in node.names:
                    if (found := find(node.module, alias.name)) is None:
                        missing.add(f"{rel}:{node.lineno} {node.module}.{alias.name}: not there")
                    else:
                        names[alias.asname or alias.name] = (node.module, found, alias.name)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.keywords:
                continue
            func, target = node.func, None
            if isinstance(func, ast.Name):
                target = names.get(func.id, (None, None, None))[1]
            elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                module, kind, own = names.get(func.value.id, (None, None, None))
                if kind == "module" and module:
                    target = find(f"{module}.{own}", func.attr)
            if isinstance(target, ast.ClassDef):
                target = next((n for n in target.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"), None)
            if not isinstance(target, (ast.FunctionDef, ast.AsyncFunctionDef)) or (params := takes(target)) is None:
                continue
            for k in node.keywords:
                if k.arg is not None and k.arg not in params:
                    bad.add(f"{rel}:{node.lineno} {target.name}({k.arg}=...): not a parameter")
    return {"missing": sorted(missing), "bad_keywords": sorted(bad)}


if __name__ == "__main__":
    out = report()
    if "--json" in sys.argv:
        print(json.dumps(out, indent=1))
    else:
        for kind, lines in out.items():
            print(f"{kind}: {len(lines)}")
            for line in lines:
                print("  " + line)
