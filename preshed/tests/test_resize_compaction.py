"""Adding and removing keys must not grow the table without bound."""
import random

from preshed.maps import PreshMap


def _keys(rng, n):
    # 0 and 1 are the empty and deleted markers; every other 64-bit key is valid.
    return [rng.randrange(2, 2**64) for _ in range(n)]


def _churn(table, rng, cycles, per_cycle):
    for _ in range(cycles):
        keys = _keys(rng, per_cycle)
        for key in keys:
            table[key] = 1
        for key in keys:
            table.pop(key)


def test_churn_without_live_keys_keeps_the_size():
    rng = random.Random(0)
    table = PreshMap()
    _churn(table, rng, cycles=4000, per_cycle=100)
    # 400,000 keys came and went; before the fix the map held about that many cells.
    assert table.capacity <= 1024


def test_churn_beside_live_keys_keeps_the_size_and_the_keys():
    rng = random.Random(1)
    table = PreshMap()
    live = _keys(rng, 50_000)
    for i, key in enumerate(live):
        table[key] = i + 1
    start = table.capacity
    _churn(table, rng, cycles=4000, per_cycle=100)
    assert table.capacity <= start * 2
    assert all(table[key] == i + 1 for i, key in enumerate(live))


def test_growth_still_doubles():
    rng = random.Random(2)
    table = PreshMap()
    keys = _keys(rng, 100_000)
    for key in keys:
        table[key] = 1
    assert len(table) == 100_000
    assert table.capacity >= 100_000 / 0.6
    assert all(table[key] == 1 for key in keys)


def test_removed_keys_stay_removed_after_a_compacting_resize():
    rng = random.Random(3)
    table = PreshMap()
    kept = _keys(rng, 50)
    for key in kept:
        table[key] = 7
    gone = _keys(rng, 5000)
    for key in gone:
        table[key] = 1
    for key in gone:
        table.pop(key)
    _churn(table, rng, cycles=200, per_cycle=100)  # forces resizes
    assert all(table[key] is None for key in gone)
    assert all(table[key] == 7 for key in kept)
