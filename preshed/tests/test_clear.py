"""Removing keys: missing keys, len() and reuse of the freed cells."""
import random
import subprocess
import sys
import textwrap

import pytest

from ..maps import PreshMap
from .map_helpers import get_after_clear


def _run_with_timeout(code, timeout=60):
    # A bug here makes probing loop forever in C, which can't be interrupted,
    # so run the check in a child process and fail if it doesn't finish.
    try:
        subprocess.run(
            [sys.executable, "-c", textwrap.dedent(code)], check=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        pytest.fail("timed out: probing for a missing key looped forever")


def test_removing_missing_keys_does_not_hang():
    _run_with_timeout(
        """
        from preshed.maps import PreshMap
        table = PreshMap(8)
        table[2] = 1
        for key in range(100, 200):
            assert table.pop(key) is None
            del table[key + 1000]
        assert table[999] is None
        assert table[2] == 1
        assert table.capacity == 8
        assert len(table) == 1
        """
    )


def test_pop_missing_key_returns_default():
    table = PreshMap()
    table[5] = 7
    assert table.pop(6, "default") == "default"
    assert table.pop(5, "default") == 7
    assert table.pop(5, "default") == "default"


def test_len_after_removing_all_keys():
    rng = random.Random(0)
    table = PreshMap()
    keys = [rng.randrange(2, 2**64) for _ in range(10_000)]
    for key in keys:
        table[key] = 1
    assert len(table) == 10_000
    rng.shuffle(keys)
    for key in keys:
        table.pop(key)
    assert len(table) == 0
    assert list(table.items()) == []


def test_len_counts_marker_keys():
    table = PreshMap()
    table[0] = 1
    table[1] = 2
    table[2] = 3
    assert len(table) == 3
    assert sorted(table.items()) == [(0, 1), (1, 2), (2, 3)]
    del table[0]
    del table[1]
    assert len(table) == 1


@pytest.mark.parametrize("seed", range(50))
def test_matches_dict_with_missing_keys(seed):
    rng = random.Random(seed)
    table = PreshMap(rng.choice([1, 8, 64]))
    expected = {}
    space = rng.choice([4, 32, 500])
    for _ in range(3000):
        key = rng.randrange(space) if rng.random() < 0.9 else rng.randrange(2**64)
        op = rng.random()
        if op < 0.45:
            table[key] = expected[key] = rng.randrange(1, 100)
        elif op < 0.8:
            assert table.pop(key) == expected.pop(key, None)
        else:
            assert table[key] == expected.get(key)
        # len() can count deleted cells in the middle of a probe run, but
        # never fewer than the live keys.
        assert len(table) >= len(expected)
    assert dict(table.items()) == expected
    for key in list(expected):
        table.pop(key)
    assert len(table) == 0


# 0 and 1 are EMPTY_KEY and DELETED_KEY, which are stored outside the cells.
KEYS = [0, 1, 2, 2**64 - 1]


@pytest.mark.parametrize("key", KEYS)
def test_map_get_after_clear(key):
    assert get_after_clear(key, 99) == 0


@pytest.mark.parametrize("key", KEYS)
def test_del_then_lookup(key):
    table = PreshMap()
    table[key] = 99
    del table[key]
    assert key not in table
    assert table[key] is None
    table[key] = 100
    assert table[key] == 100
