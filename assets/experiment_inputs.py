"""Derive reproducible random seeds when constructing a comparison experiment.

Copy this file into the model project if used. Record the generator and its
version, and save the realized inputs from the model's actual input path.
"""

import hashlib
import json


def _label(value):
    # A surrogate pair and a single Unicode scalar serialize to the same ASCII
    # JSON escapes. Reject the malformed spelling instead of silently aliasing it.
    return (isinstance(value, str) and bool(value) and value == value.strip()
            and not any("\ud800" <= char <= "\udfff" for char in value))


def input_seed(master, *, pool, source, unit):
    """Return a 128-bit integer for a named input and experimental unit.

    pool names the set of draws that may be shared. Use distinct pools for
    fitted and held-out inputs, and reuse a pool across paired methods.
    source names the stochastic mechanism. unit is an ordered tuple/list of
    integer or string identifiers for its realized replicate.
    """
    if type(master) is not int or master < 0:
        raise ValueError("master must be a nonnegative integer")
    if not _label(pool) or not _label(source):
        raise ValueError("pool and source must be valid nonempty Unicode names without surrounding whitespace")
    if not isinstance(unit, (tuple, list)) or not unit:
        raise ValueError("unit must be a nonempty sequence of identifiers")
    if any(type(item) is not int and (type(item) is not str or not _label(item)) for item in unit):
        raise ValueError("unit identifiers must be integers or valid names without surrounding whitespace")
    key = json.dumps([master, pool, source, list(unit)], ensure_ascii=True,
                     separators=(",", ":")).encode("ascii")
    digest = hashlib.blake2b(key, digest_size=16, person=b"zm-input-v1").digest()
    return int.from_bytes(digest, "big")
