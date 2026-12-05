# cython: infer_types=True
# cython: cdivision=True
#
cimport cython


DEF EMPTY_KEY = 0
DEF DELETED_KEY = 1


cdef class PreshMap:
    """Hash map that assumes keys come pre-hashed. Maps uint64_t --> uint64_t.
    Uses open addressing with linear probing.

    Usage
        map = PreshMap() # Create a table
        map = PreshMap(initial_size=1024) # Create with initial size (efficiency)
        map[key] = value # Set a value to a key
        value = map[key] # Get a value given a key
        for key, value in map.items(): # Iterate over items
        len(map) # Get number of inserted keys
    """
    def __init__(self, size_t initial_size=8):
        # Size must be power of two
        if initial_size == 0:
            initial_size = 8
        if initial_size & (initial_size - 1) != 0:
            power = 1
            while power < initial_size:
                power *= 2
            initial_size = power
        self.mem = Pool()
        self.c_map = <MapStruct*>self.mem.alloc(1, sizeof(MapStruct))
        map_init(self.mem, self.c_map, initial_size)

    property capacity:
        def __get__(self):
            cdef key_t length
            with cython.critical_section(self):
                # This might be atomic on some architectures
                # but not everywhere, so needs a lock
                length = self.c_map.length
            return length

    def items(self):
        cdef key_t key
        cdef void* value
        cdef int i = 0
        while True:
            with cython.critical_section(self):
                it = map_iter(self.c_map, &i, &key, &value)
            if it:
                yield key, <size_t>value
            else:
                break

    def keys(self):
        for key, _ in self.items():
            yield key

    def values(self):
        for _, value in self.items():
            yield value

    def pop(self, key_t key, default=None):
        cdef Result result
        with cython.critical_section(self):
            result = map_get_unless_missing(self.c_map, key)
            map_clear(self.c_map, key)
        if result.found:
            return <size_t>result.value
        else:
            return default

    # Mapping-protocol methods take `object` and convert explicitly: Cython 3.3
    # turns a C-integer-typed __getitem__/__setitem__/__delitem__ into the
    # sequence slots, which go through Py_ssize_t and reject keys >= 2**63.
    def __getitem__(self, object key_obj):
        cdef key_t key = key_obj
        cdef Result result
        with cython.critical_section(self):
            result = map_get_unless_missing(self.c_map, key)
        if result.found:
            return <size_t>result.value
        else:
            return None

    def __setitem__(self, object key_obj, size_t value):
        cdef key_t key = key_obj
        with cython.critical_section(self):
            map_set(self.mem, self.c_map, key, <void*>value)

    def __delitem__(self, object key_obj):
        cdef key_t key = key_obj
        with cython.critical_section(self):
            map_clear(self.c_map, key)

    def __len__(self):
        cdef key_t filled
        with cython.critical_section(self):
            # Keys 0 and 1 are the empty and deleted markers, so they're
            # stored outside the table and aren't counted in "filled".
            filled = (
                self.c_map.filled
                + self.c_map.is_empty_key_set
                + self.c_map.is_del_key_set
            )
        return filled

    def __contains__(self, object key_obj):
        cdef key_t key = key_obj
        cdef Result result
        with cython.critical_section(self):
            result = map_get_unless_missing(self.c_map, key)
        return True if result.found else False

    def __iter__(self):
        for key in self.keys():
            yield key

    # thread-unsafe low-level API
    cdef inline void* get(self, key_t key) noexcept nogil:
        return map_get(self.c_map, key)

    cdef void set(self, key_t key, void* value) except *:
        map_set(self.mem, self.c_map, key, <void*>value)


cdef class PreshMapArray:
    """An array of hash tables that assume keys come pre-hashed.  Each table
    uses open addressing with linear probing.
    """
    def __init__(self, size_t length, size_t initial_size=8):
        self.mem = Pool()
        self.length = length
        self.maps = <MapStruct*>self.mem.alloc(length, sizeof(MapStruct))
        for i in range(length):
            map_init(self.mem, &self.maps[i], initial_size)

    cdef inline void* get(self, size_t i, key_t key) noexcept nogil:
        return map_get(&self.maps[i], key)

    cdef void set(self, size_t i, key_t key, void* value) except *:
        map_set(self.mem, &self.maps[i], key, <void*>value)


cdef void map_init(Pool mem, MapStruct* map_, size_t length) except *:
    map_.length = length
    map_.filled = 0
    map_.cells = <Cell*>mem.alloc(length, sizeof(Cell))


cdef void map_set(Pool mem, MapStruct* map_, key_t key, void* value) except *:
    cdef Cell* cell
    cdef size_t moved_from
    if key == EMPTY_KEY:
        map_.value_for_empty_key = value
        map_.is_empty_key_set = True
    elif key == DELETED_KEY:
        map_.value_for_del_key = value
        map_.is_del_key_set = True
    else:
        moved_from = map_.length
        cell = _find_cell_for_insertion(map_.cells, map_.length, key, &moved_from)
        if cell.key == EMPTY_KEY:
            map_.filled += 1
        cell.key = key
        cell.value = value
        if moved_from != map_.length:
            # The key moved into an earlier deleted cell, leaving its old cell
            # deleted. Clear that up only now that the key is in its new cell:
            # the backward walk stops there instead of emptying cells on the
            # key's probe path.
            _clear_deleted_run(map_, moved_from)
        if (map_.filled + 1) * 5 >= (map_.length * 3):
            _resize(mem, map_)


cdef void* map_get(const MapStruct* map_, const key_t key) noexcept nogil:
    if key == EMPTY_KEY:
        return map_.value_for_empty_key if map_.is_empty_key_set else NULL
    elif key == DELETED_KEY:
        return map_.value_for_del_key if map_.is_del_key_set else NULL
    cdef Cell* cell = _find_cell(map_.cells, map_.length, key)
    return cell.value


cdef Result map_get_unless_missing(const MapStruct* map_, const key_t key) noexcept nogil:
    cdef Result result
    cdef Cell* cell
    result.found = 0
    result.value = NULL
    if key == EMPTY_KEY:
        if map_.is_empty_key_set:
            result.found = 1
            result.value = map_.value_for_empty_key
    elif key == DELETED_KEY:
        if map_.is_del_key_set:
            result.found = 1
            result.value = map_.value_for_del_key
    else:
        cell = _find_cell(map_.cells, map_.length, key)
        if cell.key == key:
            result.found = 1
            result.value = cell.value
    return result


cdef void* map_clear(MapStruct* map_, const key_t key) noexcept nogil:
    if key == EMPTY_KEY:
        value = map_.value_for_empty_key if map_.is_empty_key_set else NULL
        map_.is_empty_key_set = False
        return value
    elif key == DELETED_KEY:
        value = map_.value_for_del_key if map_.is_del_key_set else NULL
        map_.is_del_key_set = False
        return value
    else:
        cell = _find_cell(map_.cells, map_.length, key)
        if cell.key != key:
            # The key isn't in the table and _find_cell stopped at an empty
            # cell. Leave it empty: marking it deleted would use up an empty
            # cell without counting it in "filled", and once none were left,
            # probing for a missing key would loop forever.
            return NULL
        value = cell.value
        cell.key = DELETED_KEY
        # A deleted cell normally stays counted in "filled": probes must pass
        # over it, so it isn't free the way an empty cell is, and inserting
        # into it later doesn't increment "filled". But a deleted cell followed
        # by an empty one is on no probe path that needs it, so we can make it
        # empty again, along with any deleted cells directly before it.
        _clear_deleted_run(map_, <size_t>(cell - map_.cells))
        return value


cdef inline void _clear_deleted_run(MapStruct* map_, size_t i) noexcept nogil:
    # Linear probing stops at the first empty cell, so a deleted cell directly
    # before an empty one is never passed over to reach a live key. Turn it
    # back into an empty cell and repeat backwards. The run always ends: the
    # table always has an empty cell, and the loop stops at any live key.
    cdef size_t mask = map_.length - 1
    if map_.cells[(i + 1) & mask].key != EMPTY_KEY:
        return
    while map_.cells[i].key == DELETED_KEY:
        map_.cells[i].key = EMPTY_KEY
        # map_get returns the value of the empty cell a probe stops at, so
        # empty cells must hold NULL.
        map_.cells[i].value = NULL
        map_.filled -= 1
        i = (i - 1) & mask


cdef void* map_bulk_get(const MapStruct* map_, const key_t* keys, void** values,
                        int n) noexcept nogil:
    cdef int i
    for i in range(n):
        values[i] = map_get(map_, keys[i])


cdef bint map_iter(const MapStruct* map_, int* i, key_t* key, void** value) noexcept nogil:
    '''Iterate over the filled items, setting the current place in i, and the
    key and value.  Return False when iteration finishes.
    '''
    cdef const Cell* cell
    while i[0] < map_.length:
        cell = &map_.cells[i[0]]
        i[0] += 1
        if cell[0].key != EMPTY_KEY and cell[0].key != DELETED_KEY:
            key[0] = cell[0].key
            value[0] = cell[0].value
            return True
    # Remember to check for cells keyed by the special empty and deleted keys
    if i[0] == map_.length:
        i[0] += 1
        if map_.is_empty_key_set:
            key[0] = EMPTY_KEY
            value[0] = map_.value_for_empty_key
            return True
    if i[0] == map_.length + 1:
        i[0] += 1
        if map_.is_del_key_set:
            key[0] = DELETED_KEY
            value[0] = map_.value_for_del_key
            return True
    return False


@cython.cdivision
cdef inline Cell* _find_cell(Cell* cells, const key_t size, const key_t key) noexcept nogil:
    # Modulo for powers-of-two via bitwise &
    cdef key_t i = (key & (size - 1))
    while cells[i].key != EMPTY_KEY and cells[i].key != key:
        i = (i + 1) & (size - 1)
    return &cells[i]


@cython.cdivision
cdef inline Cell* _find_cell_for_insertion(Cell* cells, const key_t size, const key_t key,
                                           size_t* moved_from) noexcept nogil:
    """Find the correct cell to insert a value, which could be a previously
    deleted cell. If we cross a deleted cell and the key is in the table, we
    mark the later cell as deleted, set moved_from to its index, and return
    the earlier one. Otherwise moved_from is left unchanged."""
    cdef Cell* deleted = NULL
    # Modulo for powers-of-two via bitwise &
    cdef key_t i = (key & (size - 1))
    while cells[i].key != EMPTY_KEY and cells[i].key != key:
        if cells[i].key == DELETED_KEY:
            deleted = &cells[i]
        i = (i + 1) & (size - 1)
    if deleted is not NULL:
        if cells[i].key == key:
            # We need to ensure we don't end up with the key in the table twice.
            # If we're using a deleted cell and we also have the key, we mark
            # the later cell as deleted.
            cells[i].key = DELETED_KEY
            moved_from[0] = i
        return deleted
    return &cells[i]


cdef void _resize(Pool mem, MapStruct* map_) except *:
    cdef Cell* old_cells = map_.cells
    cdef size_t old_size = map_.length
    # Deleted cells count toward map_.filled, so a map whose keys are added and
    # removed again reaches the resize threshold with few live keys. Doubling
    # then would grow the table with every key it has ever held. When live keys
    # fill under 30% of the cells, rehash at the same size instead: the rehash
    # drops the deleted cells, and the map keeps room until the 60% threshold.
    cdef size_t live = 0
    cdef size_t j
    for j in range(old_size):
        if old_cells[j].key != EMPTY_KEY and old_cells[j].key != DELETED_KEY:
            live += 1
    cdef size_t new_size = old_size if live * 10 < old_size * 3 else old_size * 2

    map_.length = new_size
    map_.filled = 0
    map_.cells = <Cell*>mem.alloc(new_size, sizeof(Cell))
    
    cdef size_t i
    cdef size_t slot
    for i in range(old_size):
        if old_cells[i].key != EMPTY_KEY and old_cells[i].key != DELETED_KEY:
            map_set(mem, map_, old_cells[i].key, old_cells[i].value)
    mem.free(old_cells)
