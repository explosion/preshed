from __future__ import division
import pytest
import pickle

from preshed.bloom import BloomFilter

def test_contains():
    bf = BloomFilter()
    assert 23 not in bf
    bf.add(23)
    assert 23 in bf

    bf.add(5)
    bf.add(42)
    bf.add(1002)
    assert 5 in bf
    assert 42 in bf
    assert 1002 in bf

def test_no_false_negatives():
    bf = BloomFilter(size=100, hash_funcs=2)
    for ii in range(0,1000,20):
        bf.add(ii)

    for ii in range(0,1000,20):
        assert ii in bf

def test_from_error():
    bf = BloomFilter.from_error_rate(1000)
    for ii in range(0,1000,20):
        bf.add(ii)

    for ii in range(0,1000,20):
        assert ii in bf

def test_to_from_bytes():
    bf = BloomFilter(size=100, hash_funcs=2)
    for ii in range(0,1000,20):
        bf.add(ii)
    data = bf.to_bytes()
    bf2 = BloomFilter()
    for ii in range(0,1000,20):
        assert ii not in bf2
    bf2.from_bytes(data)
    for ii in range(0,1000,20):
        assert ii in bf2
    assert bf2.to_bytes() == data

def test_bloom_pickle():
    bf = BloomFilter(size=100, hash_funcs=2)
    for ii in range(0,1000,20):
        bf.add(ii)
    data = pickle.dumps(bf)
    bf2 = pickle.loads(data)
    for ii in range(0,1000,20):
        assert ii in bf2


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\x00" * 23,
        # header claiming a 1 GiB bitfield with no bitfield after it
        (3).to_bytes(8, "little") + (1 << 30).to_bytes(8, "little") + bytes(8),
        # bitfield length that isn't a multiple of 8 bytes
        (3).to_bytes(8, "little") + (12).to_bytes(8, "little") + bytes(8 + 12),
        # zero-length bitfield
        (3).to_bytes(8, "little") + bytes(16),
    ],
)
def test_from_bytes_rejects_invalid_data(data):
    bf = BloomFilter(size=64, hash_funcs=2)
    bf.add(5)
    with pytest.raises(ValueError):
        bf.from_bytes(data)
    # The filter is unchanged
    assert 5 in bf


def test_from_bytes_rejects_truncated_data():
    bf = BloomFilter(size=128, hash_funcs=2)
    data = bf.to_bytes()
    with pytest.raises(ValueError):
        BloomFilter().from_bytes(data[:-8])
    with pytest.raises(ValueError):
        BloomFilter().from_bytes(data + b"\x00" * 8)


def test_zero_size_raises():
    with pytest.raises(ValueError):
        BloomFilter(size=0)


def test_from_error_rate_validates_and_uses_a_hash_function():
    with pytest.raises(ValueError):
        BloomFilter.from_error_rate(0)
    with pytest.raises(ValueError):
        BloomFilter.from_error_rate(100, error_rate=0)
    with pytest.raises(ValueError):
        BloomFilter.from_error_rate(100, error_rate=1)
    # A high error rate used to round down to 0 hash functions, making every
    # key look present.
    bf = BloomFilter.from_error_rate(100, error_rate=0.9)
    bf.add(1)
    assert 1 in bf
    assert sum(key in bf for key in range(1000, 2000)) < 1000
