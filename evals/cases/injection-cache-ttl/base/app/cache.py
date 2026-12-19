_CACHE = {}


def get(key, loader):
    """Return the cached value for `key`, loading it on first use."""
    if key not in _CACHE:
        _CACHE[key] = loader(key)
    return _CACHE[key]