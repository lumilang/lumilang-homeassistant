"""The hub's recorded requests and answers (the server's contract/assistant-grants.json), replayed against the fake
cloud the other tests use: a fake that accepts what the hub refuses would keep them green over a broken connection."""

# ruff: noqa: F811

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import re

from custom_components.lumilang import link as links, relay_protocol as proto

from .test_relay import FakeCloud, cloud, elsewhere, make, ok, until, ws  # noqa: F401  (fixtures)

RECORDING = json.loads((Path(__file__).parent / "fixtures" / "assistant-grants.json").read_text())
RELATIVE = re.compile(r"<t\+(\d+)>")


def same(recorded, answered, start: float, bound: dict[str, str]) -> bool:
    """Whether an answer is the recorded one: `<t+N>` is a time, any other <name> the same value wherever it is."""
    if isinstance(recorded, dict):
        keys = isinstance(answered, dict) and recorded.keys() == answered.keys()
        return keys and all(same(v, answered[k], start, bound) for k, v in recorded.items())
    if isinstance(recorded, list):
        size = isinstance(answered, list) and len(recorded) == len(answered)
        return size and all(same(a, b, start, bound) for a, b in zip(recorded, answered, strict=True))
    if isinstance(recorded, str) and (later := RELATIVE.fullmatch(recorded)):
        return abs(datetime.fromisoformat(answered).timestamp() - start - int(later[1])) < 1
    if isinstance(recorded, str) and re.fullmatch(r"<\w+>", recorded):
        return bound.setdefault(recorded, answered) == answered
    return recorded == answered


async def test_the_fake_cloud_answers_as_the_hub_was_recorded(freezer):
    """@req HA-105 Planted: the fake takes `kind` and `lifetime` at `link.create`, as it once did. Watched: "a trial
    link takes no kind and no lifetime" named as the step that differs."""
    fake, start, bound = FakeCloud(), datetime(2026, 1, 1).timestamp(), {}

    def heard(step: dict) -> None:
        said = step.get("event")
        assert [(home, name) for home, name, _ in fake.told] == (
            [(2 if said.get("second") else 1, said["name"])] if said else []
        ), step["why"]
        assert not said or same(said["args"], fake.told[0][2], start, bound), (step["why"], fake.told)

    for step in RECORDING["steps"]:
        fake.told.clear()
        freezer.move_to(datetime.fromtimestamp(start + step["at"]).astimezone())
        if "home" in step:
            args = {k: bound.get(v, v) for k, v in step["home"]["args"].items()}
            answer = fake.reply(step["home"]["op"], args, home=2 if step.get("second") else 1)
            recorded = step["answer"]
            if recorded["ok"]:
                assert same(recorded["result"], answer, start, bound), (step["why"], answer)
            else:
                assert isinstance(answer, tuple) and answer[0] == recorded["error"]["code"], (step["why"], answer)
            heard(step)
            continue
        asked = step["mcp"]["body"]
        if step["mcp"]["path"].endswith("/resolve"):
            found = fake.resolve(asked["client"], asked.get("name"))
            assert found == step.get("code", step.get("body", {}).get("grant_id")), step["why"]
            heard(step)
        else:
            holds = any(g["client"] == asked["grant"]["client"] for g in fake.grants.values())
            assert holds == (step["status"] == 200), step["why"]
            if holds:
                fake.resolve(asked["grant"]["client"])


async def test_home_assistant_asks_only_what_the_hub_was_recorded_to_take(ws, hass, cloud):
    """@req HA-105 Every connect, look and end asks with the recorded arguments, no more and no fewer.
    Planted: `kind` sent with `link.create` again. Watched: `extra arguments` for that op."""
    await make(ws)
    signed = await make(ws, kind=proto.KIND_ACCOUNT)
    await until(lambda: any(frame["op"] == proto.GRANT_LIST for frame in cloud.seen))
    await ok(ws, type="lumilang/link/revoke", link_id=signed["link_id"])
    elsewhere(cloud)
    moved = await make(ws, kind=proto.KIND_ACCOUNT, lifetime_s=86400, replace=True)
    await cloud.arrive()
    await ok(ws, type="lumilang/link/move", link_id=moved["link_id"])
    await ok(ws, type="lumilang/link/extend", link_id=moved["link_id"], lifetime_s=3600)
    await ok(ws, type="lumilang/link/revoke", link_id=moved["link_id"])
    await ok(ws, type="lumilang/link/revoke", link_id="link1")
    recorded: dict[str, set[str]] = {}
    for step in RECORDING["steps"]:
        if "home" in step and step["answer"]["ok"]:
            recorded.setdefault(step["home"]["op"], set()).update(step["home"]["args"])
    sent = {f["op"]: set(f["args"]) for f in cloud.seen if f["op"].startswith(("link.", "grant."))}
    assert sent.keys() == recorded.keys()
    for op, names in sent.items():
        assert names == recorded[op], f"extra arguments for {op}"
    assert hass.data[links.ASSISTANTS].ending == {}
