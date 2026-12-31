from __future__ import division
import pytest

from preshed.counter import PreshCounter


def test_count():
    counter = PreshCounter()
    assert counter[12] == 0
    counter.inc(12, 1)
    assert counter[12] == 1
    counter.inc(14, 10)
    counter.inc(9, 10)
    counter.inc(12, 4)
    assert counter[12] == 5
    assert counter[14] == 10
    assert counter[9] == 10


def test_unsmooth_prob():
    counter = PreshCounter()
    assert counter.prob(12) == 0.0
    counter.inc(12, 1)
    assert counter.prob(12) == 1.0
    counter.inc(14, 10)
    assert counter.prob(14) == 10 / 11
    assert counter.prob(12) == 1.0 / 11

def test_smooth_prob():
    p = PreshCounter()
    # 1 10
    # 2 6
    # 3 4
    # 5 2
    # 8 1
    for i in range(10):
        p.inc(100-i, 1) # 10 items of freq 1
    for i in range(6):
        p.inc(90 - i, 2) # 6 items of freq 2
    for i in range(4):
        p.inc(80 - i, 3) # 4 items of freq 3
    for i in range(2):
        p.inc(70 - i, 5) # 2 items of freq 5
    for i in range(1):
        p.inc(60 - i, 8) # 1 item of freq 8

    assert p.total == (10 * 1) + (6 * 2) + (4 * 3) + (2 * 5) + (1 * 8)

    assert p.prob(100) == 1.0 / p.total
    assert p.prob(200) == 0.0
    assert p.prob(60) == 8.0 / p.total

    p.smooth()

    assert p.smoother(1) < 1.0
    assert p.smoother(8) < 8.0
    assert p.prob(1000) < p.prob(100)

    for event, count in reversed(sorted(p, key=lambda it: it[1])):
        assert p.smoother(count) < count


@pytest.mark.parametrize(
    "count_counts,expected",
    [
        ({1: 10, 2: 6}, {1: 1.2, 2: 2.225092}),
        (
            {1: 120, 2: 40, 3: 24, 4: 13, 5: 15, 6: 5},
            {
                1: 0.666590, 2: 1.577589, 3: 2.535222,
                4: 3.510388, 5: 4.494059, 6: 5.482502,
            },
        ),
        (
            {1: 120, 2: 40, 3: 24, 6: 9},
            {1: 0.465496, 2: 1.278713, 3: 2.184207, 6: 5.061721},
        ),
    ],
)
def test_smoothed_counts(count_counts, expected):
    # Expected values from a plain Python version of simple Good-Turing
    # (Gale and Sampson, 1995). count_counts maps r to the number of keys seen
    # r times.
    counter = PreshCounter()
    key = 2
    for r, n_r in count_counts.items():
        for _ in range(n_r):
            counter.inc(key, r)
            key += 1
    counter.smooth()
    for r, r_star in expected.items():
        assert counter.smoother(r) == pytest.approx(r_star, abs=1e-5)


import os
def test_large_freqs():
    if 'TEST_FILE_LOC' in os.environ:
        loc = os.environ['TEST_FILE_LOC']
    else:
        return None
    counts = PreshCounter()
    for i, line in enumerate(open(loc)):
        line = line.strip()
        if not line:
            continue
        freq = int(line.split()[0])
        counts.inc(i+1, freq)
    oov = i+2
    assert counts.prob(oov) == 0.0
    assert counts.prob(1) < 0.1
    counts.smooth()
    assert counts.prob(oov) > 0
    assert counts.prob(oov) < counts.prob(i)


def test_iter_yields_negative_counts():
    counter = PreshCounter()
    counter.inc(5, 3)
    counter.inc(5, -10)
    counter.inc(6, 2)
    assert counter[5] == -7
    assert sorted(counter) == [(5, -7), (6, 2)]
