"""Incremental differ updates must always yield a *valid* diff.

Meld's incremental update does not re-minimise, so it may differ from a fresh
diff; what must hold is that unchanged regions really are equal.
"""
import random

import pytest

from qmeld.model import ComparisonModel


def assert_valid(model: ComparisonModel):
    n = model.num_panes
    pairs = [(0, 1)] if n == 2 else [(0, 1), (2, 1)]
    for a, b in pairs:
        la, lb = model.lines[a], model.lines[b]
        pa = pb = 0
        for c in model.chunks(a, b):
            # Equal run before the chunk.
            assert c.start_a - pa == c.start_b - pb, (c, pa, pb)
            assert la[pa : c.start_a] == lb[pb : c.start_b], (c, la, lb)
            assert c.end_a >= c.start_a and c.end_b >= c.start_b
            pa, pb = c.end_a, c.end_b
        assert len(la) - pa == len(lb) - pb
        assert la[pa:] == lb[pb:]


def random_edit(rng, lines):
    first = rng.randrange(len(lines))
    old_count = rng.choice([1, 1, 1, 2, 3])
    old_count = min(old_count, len(lines) - first)
    new_count = rng.choice([1, 1, 1, 2, 3, 4])
    new = [f"n{rng.randrange(6)}" for _ in range(new_count)]
    return first, old_count, new


@pytest.mark.parametrize("panes", [2, 3])
def test_random_edits_stay_valid(panes):
    rng = random.Random(1234 + panes)
    for _ in range(300):
        base = [f"l{rng.randrange(6)}" for _ in range(rng.randrange(1, 14))]
        texts = []
        for _p in range(panes):
            ls = list(base)
            for _ in range(rng.randrange(3)):
                f, o, n = random_edit(rng, ls)
                ls[f : f + o] = n
            texts.append("\n".join(ls))
        model = ComparisonModel(texts)
        assert_valid(model)
        for _ in range(8):
            pane = rng.randrange(panes)
            first, old, new = random_edit(rng, model.lines[pane])
            model.apply_edit(pane, first, old, new)
            assert_valid(model)
