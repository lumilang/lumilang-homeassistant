"""builder_pairwise.py [--seed N]: the builder matrix, every pair of two axes' values at least once.

Greedy: each round tries 400 random cases seeded with one uncovered pair and keeps the one covering most pairs. Seed 1
gives 46 cases (the lower bound is 45, layouts times glasses); every fourth runs at phone width with touch.
"""

from __future__ import annotations

import itertools
import json
import random
import sys

AXES = {
    "layout": ["grid", "scroll", "carousel", "hero", "list", "split", "sections", "bedside", "focus"],
    "board": ["esp32_2432s024", "dlc35010r", "square480", "esp32_8048s070c", "amoled_143"],
    "pages": [1, 2, 3],
    "mix": ["lights", "mixed", "sensors", "big", "actions"],
    "theme": ["ha", "ha_light", "ha_dark", "panel", "custom"],
    "lang": ["en", "de"],
}


def cases(seed: int = 1) -> list[dict]:
    chance = random.Random(seed)
    axes = list(AXES)
    pairs = list(itertools.combinations(axes, 2))
    uncovered = {
        (first, one, second, other) for first, second in pairs for one in AXES[first] for other in AXES[second]
    }
    out: list[dict] = []
    while uncovered:
        best, best_gain = None, -1
        left = sorted(uncovered, key=str)
        for _ in range(400):
            candidate = {axis: chance.choice(AXES[axis]) for axis in axes}
            first, one, second, other = chance.choice(left)  # every round makes progress
            candidate[first], candidate[second] = one, other
            gain = sum((a, candidate[a], b, candidate[b]) in uncovered for a, b in pairs)
            if gain > best_gain:
                best, best_gain = candidate, gain
        assert best is not None
        for a, b in pairs:
            uncovered.discard((a, best[a], b, best[b]))
        out.append(best)
    for number, case in enumerate(out, 1):
        case["case"] = f"c{number:02d}"
        case["phone"] = number % 4 == 0
    return out


if __name__ == "__main__":
    seed = int(sys.argv[sys.argv.index("--seed") + 1]) if "--seed" in sys.argv else 1
    made = cases(seed)
    json.dump(made, sys.stdout, indent=1)
    print(f"\n{len(made)} cases", file=sys.stderr)
