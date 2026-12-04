<a href="https://explosion.ai"><img src="https://explosion.ai/assets/img/logo.svg" width="125" height="125" align="right" /></a>

# preshed: Cython Hash Table for Pre-Hashed Keys

Simple but high performance Cython hash table mapping pre-randomized keys to
`void*` values. Inspired by
[Jeff Preshing](http://preshing.com/20130107/this-hash-table-is-faster-than-a-judy-array/).
preshed also provides a Bloom filter and a frequency counter built on the same
table. It's used by [spaCy](https://spacy.io) and [Thinc](https://thinc.ai).

[![tests](https://github.com/explosion/preshed/actions/workflows/tests.yml/badge.svg)](https://github.com/explosion/preshed/actions/workflows/tests.yml)
[![pypi Version](https://img.shields.io/pypi/v/preshed.svg?style=flat-square&logo=pypi&logoColor=white)](https://pypi.python.org/pypi/preshed)
[![conda Version](https://img.shields.io/conda/vn/conda-forge/preshed.svg?style=flat-square&logo=conda-forge&logoColor=white)](https://anaconda.org/conda-forge/preshed)
[![Python wheels](https://img.shields.io/badge/wheels-%E2%9C%93-4c1.svg?longCache=true&style=flat-square&logo=python&logoColor=white)](https://pypi.org/project/preshed/#files)

## Installation

```bash
pip install preshed --only-binary preshed
```

Or with conda:

```bash
conda install -c conda-forge preshed
```

## Contents

- [Keys and values](#keys-and-values)
- [Thread safety](#thread-safety)
- [`PreshMap`](#preshmap): hash map from `uint64` keys to `uint64` values
- [`BloomFilter`](#bloomfilter): probabilistic set of `uint64` keys
- [`PreshCounter`](#preshcounter): counts of `uint64` keys, with Good-Turing
  smoothing
- [Cython API](#cython-api): the classes' C-level methods and the low-level
  struct functions

## Keys and values

preshed doesn't hash your keys: they must already be hashes, such as the 64-bit
output of [murmurhash](https://github.com/explosion/murmurhash). The map picks a
key's slot from its low bits, so keys that aren't well distributed (for example
small consecutive integers, or multiples of a power of two) work but cluster,
making the table slower.

Any 64-bit unsigned integer can be a key, including 0 and 1. The table uses 0
and 1 internally to mark empty and deleted slots, so those two keys are stored
separately, but this is invisible through the API.

From Python, values are unsigned 64-bit integers (`0` to `2**64 - 1`). From
Cython, they're `void*` pointers.

## Thread safety

| API | Thread-safe? |
| --- | --- |
| `PreshMap` and `BloomFilter` from Python | Yes, on both the GIL-enabled build and the free-threaded build of Python 3.14 and newer. Each call takes a lock on the object. |
| `PreshCounter` | No. Provide your own synchronization. |
| The Cython API (`map_*`, `bloom_*`, `PreshMap.get`/`set`, `BloomFilter.contains`, `PreshMapArray`) | No. If you use it from several threads, or expose it to Python, provide your own synchronization (for example a lock or a critical section on the owning object). |

## PreshMap

```python
from preshed.maps import PreshMap

table = PreshMap()
table[42] = 7
assert table[42] == 7
assert table[43] is None
assert table.pop(42) == 7
assert 42 not in table
```

A hash map from `uint64` keys to `uint64` values, using open addressing with
linear probing. The table doubles when its slots are 60% used. Removed keys
leave a marker in their slot until the next resize, which drops them; if most
of the used slots are such markers, that resize keeps the same size instead of
doubling, so a map whose keys keep being added and removed doesn't grow
without bound.

#### `PreshMap(initial_size=8)`

Create an empty map.

| Argument | Type | Description |
| --- | --- | --- |
| `initial_size` | `int` | Number of slots to allocate. Rounded up to a power of two; `0` means `8`. The map grows as needed, so this only saves resizes when you know roughly how many keys you'll add. |

#### `PreshMap.capacity`

The number of slots in the table (read-only). Always a power of two.

#### `table[key]`

Return the value for `key`, or `None` if `key` isn't in the map. Doesn't raise
`KeyError`. A stored value of `0` is returned as `0`; use `key in table` if you
need to tell a missing key from a value of `0` in the low-level API.

#### `table[key] = value`

Set the value for `key`, adding it if needed. `value` must be an integer from
`0` to `2**64 - 1`; anything else raises `OverflowError` or `TypeError`.

#### `del table[key]`

Remove `key`. Doesn't raise if `key` isn't in the map.

#### `PreshMap.pop(key, default=None)`

Remove `key` and return its value, or return `default` if `key` isn't in the
map.

#### `key in table`

Return whether `key` is in the map.

#### `len(table)`

The number of keys in the map. Removed keys can still be counted until the next
resize when their slot is in the middle of a run of used slots (other keys'
probes may need to pass over it). The count is never lower than the number of
keys, and a map whose keys have all been removed has length 0.

#### `PreshMap.items()`, `PreshMap.keys()`, `PreshMap.values()`, `iter(table)`

Generators over `(key, value)` pairs, keys and values. The order is the order
of the slots, so it's effectively arbitrary; keys 0 and 1, if set, come last.
Removing keys while iterating is safe. Don't add keys while iterating: adding
can resize the table, which moves keys between slots, so the iteration could
skip or repeat keys.

## BloomFilter

```python
from preshed.bloom import BloomFilter

bloom = BloomFilter.from_error_rate(10_000, error_rate=1e-4)
bloom.add(42)
assert 42 in bloom
data = bloom.to_bytes()
copy = BloomFilter().from_bytes(data)
assert 42 in copy
```

A Bloom filter over `uint64` keys: `key in bloom` is always `True` for keys
you've added, and `True` for other keys with a small probability (a false
positive). Keys can't be removed. Keys are hashed with MurmurHash3, so unlike
`PreshMap`, they don't need to be pre-hashed.

#### `BloomFilter(size=1024, hash_funcs=23, seed=0)`

Create an empty filter. Raises `ValueError` if `size` is 0.

| Argument | Type | Description |
| --- | --- | --- |
| `size` | `int` | Number of bits in the filter. Rounded up to a multiple of 8. The filter uses only 8 of the 64 bits in each word of its bitfield, so it takes `size` bytes of memory. Changing the layout would break saved filters. |
| `hash_funcs` | `int` | Number of hash functions, that is, bits set per key. |
| `seed` | `int` | Stored and serialized with the filter, but not currently used: hashing always uses seed 0. Changing that would change which bits existing filters use, so saved filters would stop matching. |

#### `BloomFilter.from_error_rate(members, error_rate=1e-4)`

Class method: create a filter sized for `members` keys with a false-positive
rate of about `error_rate`. Raises `ValueError` if `members` isn't positive or
`error_rate` isn't between 0 and 1. Uses at least one hash function.

#### `preshed.bloom.calculate_size_and_hash_count(members, error_rate)`

Return the `(size, hash_funcs)` pair that `from_error_rate` uses, with the same
validation.

#### `BloomFilter.add(key)`

Add `key` (an integer from `0` to `2**64 - 1`).

#### `key in bloom`

Return `True` if `key` may have been added, and `False` if it definitely
wasn't.

#### `BloomFilter.to_bytes()`

Serialize the filter: three little-endian `uint64` values (the number of hash
functions, the bitfield length in bytes, and the seed), followed by the
bitfield. The values are in native byte order, which is little-endian on
every platform preshed publishes wheels for.

#### `BloomFilter.from_bytes(data)`

Replace the filter's contents with the filter serialized in `data`, and return
the filter. Raises `ValueError`, leaving the filter unchanged, if `data` isn't
a valid serialized filter (too short, or its length doesn't match the bitfield
length it contains).

#### Pickling

`BloomFilter` objects can be pickled; this uses `to_bytes` and `from_bytes`.

## PreshCounter

```python
from preshed.counter import PreshCounter

counter = PreshCounter()
counter.inc(42, 1)
counter.inc(42, 2)
assert counter[42] == 3
assert counter.total == 3
assert counter.prob(42) == 1.0
```

Counts occurrences of `uint64` keys, using the same hash table as `PreshMap`.
Counts are signed 64-bit integers. Not thread-safe.

#### `PreshCounter(initial_size=8)`

Create an empty counter. `initial_size` is the number of slots to allocate. It
must be a power of two greater than 0, or the constructor raises
`AssertionError`.

#### `PreshCounter.inc(key, inc)`

Add `inc` (which may be negative) to the count for `key`, and return the new
count. Also adds `inc` to `total`.

#### `counter[key]`

Return the count for `key`, or `0` if it has never been incremented.

#### `iter(counter)`

Iterate over `(key, count)` pairs, in arbitrary order.

#### `len(counter)` and `PreshCounter.length`

The number of slots in the table, **not** the number of keys. To count the
keys, use `sum(1 for _ in counter)`.

#### `PreshCounter.total`

The sum of all increments (read-only).

#### `PreshCounter.prob(key)`

Return the probability of `key`: its count divided by `total`, or, after
`smooth()`, its Good-Turing smoothed probability. Returns `0` for a key that
was never counted if the counter isn't smoothed.

#### `PreshCounter.smooth()`

Fit simple Good-Turing smoothing (Gale and Sampson's method) to the current
counts and use it in `prob()`. The fit needs some keys that were counted
exactly once and some exactly twice; otherwise it raises `AssertionError`.
Counting more keys afterwards doesn't refit the smoother: call `smooth()`
again.

#### `PreshCounter.smoother`

The fitted `GaleSmoother`, or `None` before `smooth()` is called. Calling it
with a count `r` returns the smoothed count `r*`; its `total` attribute is the
smoothed total that `prob()` divides by.

## Cython API

Each module has a `.pxd` file, so Cython extensions can `cimport` the classes,
their C-level methods, and the structs and functions they're built on. None of
this is thread-safe (see [Thread safety](#thread-safety)).

```cython
from preshed.maps cimport PreshMap, map_get, map_set, map_clear, key_t

cdef PreshMap table = PreshMap()
table.set(42, <void*>some_pointer)

cdef void* value
with nogil:
    value = map_get(table.c_map, 42)
```

### `preshed.maps`

#### Types

| Name | Description |
| --- | --- |
| `key_t` | `uint64_t`, the key type. |
| `Cell` | A slot: `key_t key`, `void* value`. |
| `Result` | Returned by `map_get_unless_missing`: `int found`, `void* value`. |
| `MapStruct` | A table: `Cell* cells`, `key_t length` (number of slots, a power of two), `key_t filled` (used slots, including removed-key markers), and the values for keys 0 and 1 (`value_for_empty_key`, `is_empty_key_set`, `value_for_del_key`, `is_del_key_set`). Treat the fields as read-only. |

#### Functions

| Function | Description |
| --- | --- |
| `void map_init(Pool mem, MapStruct* map_, size_t length) except *` | Initialize an empty table with `length` slots, allocated from `mem`. `length` must be a power of two greater than 0. |
| `void map_set(Pool mem, MapStruct* map_, key_t key, void* value) except *` | Set the value for `key`. May resize the table, allocating from `mem`, so it needs the GIL and can raise `MemoryError`. A resize invalidates pointers into `map_.cells`. |
| `void* map_get(const MapStruct* map_, key_t key) noexcept nogil` | Return the value for `key`, or `NULL` if it isn't in the table. A stored `NULL` looks the same as a missing key; use `map_get_unless_missing` to tell them apart. |
| `Result map_get_unless_missing(const MapStruct* map_, key_t key) noexcept nogil` | Look up `key`: `found` is 1 if it's in the table, and `value` is its value. |
| `void* map_clear(MapStruct* map_, key_t key) noexcept nogil` | Remove `key` and return its value, or `NULL` if it wasn't in the table (the table is unchanged). |
| `void map_bulk_get(const MapStruct* map_, const key_t* keys, void** values, int n) noexcept nogil` | Look up `n` keys, writing each value (or `NULL`) to `values`. |
| `bint map_iter(const MapStruct* map_, int* i, key_t* key, void** value) noexcept nogil` | Iterate over the table. Start with `i` at 0 and call repeatedly; each call that returns true sets `key` and `value` to the next entry. Returns false when there are no more. Keys 0 and 1, if set, come last. Removing keys while iterating is safe; adding them isn't, because a resize moves keys between slots. |

#### `cdef class PreshMap`

| Member | Description |
| --- | --- |
| `MapStruct* c_map` | The underlying table, for use with the functions above. |
| `Pool mem` | The memory pool that owns the table. Pass it to `map_set`. |
| `void* get(key_t key) noexcept nogil` | Same as `map_get(self.c_map, key)`. |
| `void set(key_t key, void* value) except *` | Same as `map_set(self.mem, self.c_map, key, value)`. |

#### `cdef class PreshMapArray`

A fixed number of independent tables, allocated together. Cython only.

| Member | Description |
| --- | --- |
| `PreshMapArray(size_t length, size_t initial_size=8)` | Create `length` empty tables with `initial_size` slots each (a power of two). |
| `MapStruct* maps` | The tables. |
| `size_t length` | The number of tables. |
| `void* get(size_t i, key_t key) noexcept nogil` | Look up `key` in table `i`. No bounds check on `i`. |
| `void set(size_t i, key_t key, void* value) except *` | Set `key` in table `i`. No bounds check on `i`. |

### `preshed.bloom`

| Name | Description |
| --- | --- |
| `BloomStruct` | A filter: `key_t* bitfield`, `key_t hcount` (number of hash functions), `key_t length` (bitfield length in bytes, and the number of bits used), `uint32_t seed`. |
| `void bloom_init(Pool mem, BloomStruct* bloom, key_t hcount, key_t length, uint32_t seed) except *` | Initialize an empty filter, allocating from `mem`. `length` is rounded up to a multiple of 8; raises `ValueError` if it's 0. |
| `void bloom_add(BloomStruct* bloom, key_t item) noexcept nogil` | Add `item`. |
| `bint bloom_contains(const BloomStruct* bloom, key_t item) noexcept nogil` | Return whether `item` may have been added. |
| `BloomFilter.c_bloom`, `BloomFilter.mem` | The filter's struct and memory pool. |
| `bint BloomFilter.contains(key_t item) noexcept nogil` | Same as `bloom_contains(self.c_bloom, item)`. |

### `preshed.counter`

| Name | Description |
| --- | --- |
| `count_t` | `int64_t`, the count type. |
| `PreshCounter.c_map`, `PreshCounter.mem` | The underlying table (counts are stored as the `void*` values) and its memory pool. |
| `int PreshCounter.inc(key_t key, count_t inc) except -1` | `cpdef` version of `inc`, callable without Python overhead from Cython. |
| `PreshCounter.total` | `count_t`, the sum of all increments. |

## License

MIT. See [LICENSE](LICENSE).
