"""Tiles made from data: tile_kinds.json says what each kind draws, reads and does; the editor reads the same file
(frontend/src/model/kinds.ts). A kind is a list of steps; each whose `if` holds adds to the tile.  @req HA-313"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from . import tiles
from .values import literal, tenths

DATA = json.loads((Path(__file__).parent / "tile_kinds.json").read_text("utf-8"))
_NAME = re.compile(r"<<([^<>]+)>>")


class _Maker:
    def __init__(self, b: tiles.Build) -> None:
        e = b.entity
        self.b, self.out = b, tiles.Tile({"id": b.tid, "name": b.name, "icon": b.icon})
        own = DATA["domains"].get(e.domain, {})
        lit = tiles.TOGGLE_DOMAINS.get(e.domain, ("on", "turn_on", "turn_off"))
        words = {**b.state_labels, **{k: b.texts[k] for k in ("unavailable", "unknown")}}
        self.labels = b.labels(e.domain, None) | e.state_names
        self.values: dict[str, Any] = {
            "id": e.entity_id,
            "tid": b.tid,
            "name": b.name,
            "domain": e.domain,
            "unit": b.temp_unit,
            "step": (step := e.attributes.get("target_temp_step") or (1 if b.temp_unit == "°F" else 0.5)),
            "digits": 0 if float(step).is_integer() else 1,
            "narrow": int(b.width_mm < tiles.CARD_ENDS_MM),
            "press": tiles.BUTTON_DOMAINS.get(e.domain, "turn_on"),
            "ask": b.texts["unlock_ask"].format(name=b.name),
            # A fan's speeds: a dragged level goes to the nearest, not to 1 % of a three-speed fan.
            "snap": snap if 1 < (snap := e.attributes.get("percentage_step") or 1) < 100 else 1,
            "tones": {s: tiles.TONES.index(t) + 1 for s, t in tiles.TONE.get(e.domain, {}).items()},
            "words": {"entity_id": e.entity_id, "as": "string", "map": words, "default": b.texts["not_found"]},
            **dict(zip(("lit", "on", "off"), lit, strict=True)),
            **own,
        }
        self.values |= self.fill(DATA["defaults"])
        if "modes" in own:
            modes = [str(m) for m in self.fill(own["modes"]) or []]
            if b.card and e.domain == "climate":  # the same places on every card
                modes.sort(key=lambda m: tiles.MODE_ORDER.index(m) if m in tiles.MODE_ORDER else len(modes) + 9)
            self.values["modes"] = modes[: tiles.MAX_OPTIONS]
        self.facts = {
            "wide": b.wide,
            "2x2": b.size == "2x2",
            "card": b.card,
            "alone": b.page,
            "readonly": b.tap == "none",
            "own": isinstance(b.tap, list),
            "taps": b.tap != "none",
            "numeric": tiles._numeric(e),
            "leveled": tiles._leveled(e),
            "spans": e.attributes.get("max", 100) > e.attributes.get("min", 0),
            "toned": e.domain in tiles.TONE,
            "trend": b.wide and tiles._numeric(e) and tiles._range(b) is not None,
        }

    def value(self, name: str) -> Any:
        """What `<<name>>` stands for: an attribute (`a.x|default`), a text, an option of the tile, a number's text."""
        what, _, arg = name.partition(" ")
        if what in ("number", "missing", "said", "percent"):
            return getattr(self, what)(self.b.key(arg))
        if what == "shown":
            return f"{{{{ {tiles._num(self.b, f"state_attr('{self.b.entity.entity_id}', '{arg}')")} }}}}"
        if what == "places":
            return {x: i for i, x in enumerate(self.values[arg])}
        path, _, default = name.partition("|")
        group, _, key = path.partition(".")
        where = {"a": self.b.entity.attributes, "t": self.b.texts, "o": self.b.opts}.get(group)
        if where is None:
            found = self.values.get(group)
            return found[int(key)] if key else found
        found = where.get(key)
        return json.loads(default) if found is None and default else found

    def percent(self, key: str) -> str:
        return self.b.texts["percent"].replace("{n}", f"{{round({key})}}")

    def number(self, key: str) -> str:
        """`key` at the decimals its device is shown with, or its own; a million and more in the next unit."""
        attrs, mark = self.b.entity.attributes, self.b.texts["decimal"]
        if "tenths" in self.values:
            return tenths(key, mark, 0.1) if mark != "." else f"{{round({key} * 10) / 10}}"
        digits = attrs.get("display_precision")
        if self.b.entity.domain in ("number", "input_number"):  # as Home Assistant writes them: 30 for a step of 1
            digits = tiles.step_decimals(attrs.get("step", 1))
        plain = f"{{{key}}}" if digits is None else tenths(key, mark, 10**-digits)
        unit = attrs.get("unit_of_measurement")
        if unit == "%":
            return self.b.texts["percent"].replace("{n}", plain)
        if unit not in DATA["mega"]:
            return plain
        return f"{{abs({key}) >= 1000000 ? '{{fixed({key} / 1000000, 3)}}' : '{plain}'}}"

    def missing(self, key: str) -> str:
        """The unit, or the word for why there is no value."""
        unit, texts = self.b.entity.attributes.get("unit_of_measurement") or "", self.b.texts
        said = f"'{'' if unit == '%' else literal(unit)}'"
        if unit in DATA["mega"]:
            said = f"abs({key}) >= 1000000 ? '{DATA['mega'][unit]}' : {said}"
        return f"{{{key} == 'unavailable' ? '{texts['unavailable']}' : {key} == 'unknown' ? '{texts['unknown']}' : {said}}}"

    def said(self, key: str) -> str:
        """Both in one text."""
        unit = self.missing(key)
        gone = f"{key} == 'unavailable' || {key} == 'unknown'"
        return f"{{{gone} ? '{unit}' : '{self.number(key)} {unit.rsplit(' : ', 1)[1][1:-2] if unit.count('?') == 2 else unit}'}}"

    def holds(self, words: str) -> bool:
        return all(any(self.fact(w) for w in word.split("|")) for word in words.split())

    def fact(self, word: str) -> bool:
        if word.startswith("!"):
            return not self.fact(word[1:])
        if word in self.facts:
            return self.facts[word]
        test = DATA["facts"][word]
        if "all" in test:
            return self.holds(test["all"])
        if "is" in test and self.b.entity.domain not in test["is"]:
            return False
        if "bit" in test and not tiles._supports(self.b.entity, test["bit"]):
            return "unsaid" in test and "supported_features" not in self.b.entity.attributes
        if "part" in test and not tiles._part(self.b, test["part"]):
            return False
        if "attr" in test or "opt" in test:
            key = test.get("attr") or test["opt"]
            has = self.values.get(key, self.b.entity.attributes.get(key)) if "attr" in test else self.b.opts.get(key)
            if "least" in test:
                return len(has or []) >= test["least"]
            return has is not None and ("any" not in test or any(x in test["any"] for x in tiles._listed(has)))
        return True

    def fill(self, v: Any) -> Any:
        if isinstance(v, dict):
            return {self.fill(k): self.fill(x) for k, x in v.items()}
        if isinstance(v, list):
            return [self.fill(x) for x in v]
        if not isinstance(v, str):
            return v
        if whole := _NAME.fullmatch(v):
            return self.value(whole[1])
        return _NAME.sub(lambda m: tiles._js(x) if isinstance(x := self.value(m[1]), float) else str(x), v)

    def each(self, step: dict[str, Any], into: list[dict[str, Any]]) -> None:
        for i, it in enumerate(self.fill(step["each"])):
            self.values |= {"i": i, "it": it, "word": self.labels.get(it, str(it)) if not isinstance(it, list) else ""}
            if not self.holds(self.fill(step.get("if", ""))):
                continue
            into.append(self.fill(step["node"]))
            self.add("actions", self.fill(step.get("do", {})))

    def add(self, what: str, more: dict[str, Any]) -> None:
        getattr(self.out, what).update({self.b.key(k): x for k, x in more.items()})

    def steps(self, name: str) -> None:
        for step in tiles._listed(DATA[name]):
            self.step(step)

    def step(self, step: dict[str, Any]) -> None:
        if not self.holds(step.get("if", "")):
            return
        t = self.out
        self.values |= self.fill(step.get("set", {}))
        for name in step.get("with", []):
            self.steps(name)
        t.rows = step.get("rows", t.rows)
        if "page" in step:
            t.node = self.fill(step["page"])
        elif "node" in step:
            t.node |= self.fill(step["node"])
        self.add("bindings", self.fill(step.get("bind", {})))
        self.add("actions", self.fill(step.get("do", {})))
        self.add("state", self.fill(step.get("state", {})))
        if "layer" in step:
            t.layers.append(self.fill(step["layer"]))
        if "root" in step:
            t.layers[-1]["root"] |= step["root"]
        if "body" in step:
            t.layers[-1]["root"]["children"].append(self.fill(step["body"]))
        if "keys" in step:
            self.each(step["keys"], t.layers[-1]["root"]["children"][-1]["children"])
        if "row" in step:
            self.each(step["row"], row := [])
            t.node["children"].append({"type": "row", "width": "fill", "gap": "1.5mm", "children": row})
        e = self.b.entity
        source = {"history": e.entity_id, "unit": e.attributes.get("unit_of_measurement") or ""}
        source["decimal"] = self.b.texts["decimal"]
        self.add("bindings", {p: {**source, "part": p, "default": step["empty"]} for p in step.get("parts", [])})


def build(kind: str, b: tiles.Build, span: int = 1) -> tiles.Tile:
    maker = _Maker(b)
    maker.steps(kind)
    if b.card:  # Home Assistant's own dialog takes the sheet's place: a card is too low for one
        maker.out.layers = []
    return maker.out
