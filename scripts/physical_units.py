"""Finite unit vocabulary for parameter conversion and arithmetic derivations.

Only explicitly listed symbols and their documented spellings are recognized.
Scales and calculations use rational numbers until the final numeric result.
"""
from __future__ import annotations

import math
import re
from fractions import Fraction

from check_records import finite


PER_TIME_DIMENSIONS = {"dimensionless": "frequency", "length": "speed", "angle": "angular_velocity"}

# Powers of voltage, current, time, length, angle and count. Keeping the last
# two distinct prevents an implicit conversion of Hz to rad/s or 1 to count.
_POWERS = {
    "dimensionless":       (0,  0,  0,  0, 0, 0),
    "count":               (0,  0,  0,  0, 0, 1),
    "time":                (0,  0,  1,  0, 0, 0),
    "frequency":           (0,  0, -1,  0, 0, 0),
    "length":              (0,  0,  0,  1, 0, 0),
    "area":                (0,  0,  0,  2, 0, 0),
    "volume":              (0,  0,  0,  3, 0, 0),
    "speed":               (0,  0, -1,  1, 0, 0),
    "angle":               (0,  0,  0,  0, 1, 0),
    "angular_velocity":    (0,  0, -1,  0, 1, 0),
    "voltage":             (1,  0,  0,  0, 0, 0),
    "current":             (0,  1,  0,  0, 0, 0),
    "resistance":          (1, -1,  0,  0, 0, 0),
    "conductance":        (-1,  1,  0,  0, 0, 0),
    "capacitance":        (-1,  1,  1,  0, 0, 0),
    "resistivity":         (1, -1,  0,  1, 0, 0),
    "specific_resistance": (1, -1,  0,  2, 0, 0),
    "conductivity":       (-1,  1,  0, -1, 0, 0),
    "conductance_density": (-1,  1,  0, -2, 0, 0),
    "capacitance_density": (-1,  1,  1, -2, 0, 0),
    "current_density":     (0,  1,  0, -2, 0, 0),
    "count_per_area":      (0,  0,  0, -2, 0, 1),
    "count_per_volume":    (0,  0,  0, -3, 0, 1),
}


def _catalog():
    prefixes = {"": 0, "G": 9, "M": 6, "k": 3, "c": -2, "m": -3, "u": -6, "n": -9, "p": -12}
    table = {"1": ("dimensionless", Fraction(1)), "count": ("count", Fraction(1)),
             "rad": ("angle", Fraction(1)), "deg": ("angle", Fraction(str(math.pi)) / 180)}
    for symbol, kind, allowed in (
        ("s", "time", "mu"), ("Hz", "frequency", "k"), ("m", "length", "cmun"),
        ("V", "voltage", "mu"), ("A", "current", "munp"), ("S", "conductance", "munp"),
        ("F", "capacitance", "munp"), ("Ω", "resistance", "mkMG"),
    ):
        for prefix in ("", *allowed):
            table[prefix + symbol] = (kind, Fraction(10) ** prefixes[prefix])
    base = table.copy()
    for symbol, (kind, scale) in base.items():
        if kind == "time":
            table[symbol + "^-1"] = ("frequency", 1 / scale)
            for top, (quantity, factor) in base.items():
                if quantity in PER_TIME_DIMENSIONS:
                    table[top + "/" + symbol] = (PER_TIME_DIMENSIONS[quantity], factor / scale)
        if kind == "length":
            area = symbol + "^2"
            table[area] = ("area", scale ** 2)
            table[symbol + "^3"] = ("volume", scale ** 3)
            table["count/" + area] = ("count_per_area", scale ** -2)
            table["count/" + symbol + "^3"] = ("count_per_volume", scale ** -3)
            for top, (quantity, factor) in base.items():
                if quantity in {"capacitance", "current", "conductance"}:
                    table[top + "/" + area] = (quantity + "_density", factor / scale ** 2)
                if quantity == "conductance":
                    table[top + "/" + symbol] = ("conductivity", factor / scale)
                if quantity == "resistance":
                    table[top + "*" + symbol] = ("resistivity", factor * scale)
                    table[top + "*" + area] = ("specific_resistance", factor * scale ** 2)
    return table


_EXACT = _catalog()
UNITS = {name: (kind, float(scale)) for name, (kind, scale) in _EXACT.items()}


def unit_name(value):
    """Preserve direct-adoption labels, including case and compound notation."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected an explicit nonempty unit")
    return value.strip().replace("µ", "u").replace("μ", "u").replace("Ω", "Ω")


def _key(value):
    name = unit_name(value)
    if name in _EXACT:
        return name
    name = name.replace("°", "deg").replace("⁻¹", "^-1")
    name = name.replace("²", "^2").replace("³", "^3").replace("m2", "m^2").replace("m3", "m^3")
    name = name.replace("Ohm", "Ω").replace("ohm", "Ω").replace("·", "*").replace("⋅", "*")
    # Whitespace cannot turn separate symbols (e.g. m S) into an SI prefix.
    name = re.sub(r"[ \t]*([*/])[ \t]*", r"\1", name)
    return re.sub(r"Ω[ \t]+", "Ω*", name)


def unit_scale(unit):
    """Return (quantity kind, SI factor) for a known unit, None otherwise."""
    return UNITS.get(_key(unit))


def _magnitude(value, kind):
    if not finite(value):
        raise ValueError(f"Expected finite number, got {value!r}")
    # For a large integral float the shortest decimal spelling can differ
    # from its actual integer value. Counts must retain that exact integer.
    exact = Fraction(value) if kind == "count" else Fraction(str(value))
    if kind == "count" and (exact < 0 or exact.denominator != 1):
        raise ValueError(f"Expected a nonnegative integer count, got {value!r}")
    return exact


def _result(exact, kind, description):
    if kind == "count" and (exact < 0 or exact.denominator != 1):
        raise ValueError(f"Expected a nonnegative integer count in {description}")
    try:
        value = int(exact) if kind == "count" else float(exact)
    except OverflowError:
        raise ValueError(f"Result outside numeric range: {description}") from None
    if not finite(value) or value == 0 and exact != 0:
        raise ValueError(f"Result outside numeric range: {description}")
    return value


def convert(value, source_unit, target_unit):
    source, target = _EXACT.get(_key(source_unit)), _EXACT.get(_key(target_unit))
    if source is None or target is None:
        raise ValueError(f"Unsupported conversion: {source_unit} -> {target_unit}")
    if source[0] != target[0]:
        raise ValueError(f"Incompatible dimensions or quantity kinds: {source_unit} -> {target_unit}")
    ratio = source[1] / target[1]

    def converted(item):
        if isinstance(item, list):
            return [converted(element) for element in item]
        return _result(_magnitude(item, source[0]) * ratio, target[0], f"{item} {source_unit} -> {target_unit}")

    return converted(value)


def arithmetic_result(operation, numbers, identity):
    """Arithmetic only, also used by existing joint designs with explicit scale factors."""
    if operation == "product":
        return math.prod(numbers)
    if operation == "sum":
        return sum(numbers)
    if operation == "ratio" and len(numbers) == 2:
        if numbers[1] == 0:
            raise ValueError(f"Zero denominator in arithmetic derivation: {identity}")
        return numbers[0] / numbers[1]
    raise ValueError(f"Unsupported arithmetic derivation: {identity}. Use a recorded project check.")


def derived_value(operation, numbers, units, result_unit, identity):
    """Recompute a scalar in result_unit, independently of the configured value."""
    if not numbers or len(numbers) != len(units):
        raise ValueError(f"Missing derivation operands or units: {identity}")
    labels = [unit_name(unit) for unit in units]
    # Legacy symbolic volumes cancel only in this exact density × volume pair.
    # They have no known size and cannot be converted to a physical volume.
    if (operation == "product" and len(labels) == 2 and set(labels) == {"count/volume_unit", "volume_unit"}
            and unit_name(result_unit) == "count"):
        product = math.prod(_magnitude(n, None) for n in numbers)
        return _result(product, "count", identity)

    target = _EXACT.get(_key(result_unit))
    operands = [_EXACT.get(_key(label)) for label in labels]
    expression = f"{identity} {operation}({', '.join(labels)}) -> {result_unit}"
    if target is None or None in operands:
        raise ValueError(f"Unsupported derivation units: {expression}. Use a recorded project check.")
    magnitudes = [_magnitude(n, kind) * scale for n, (kind, scale) in zip(numbers, operands)]
    value = arithmetic_result(operation, magnitudes, identity)
    if operation == "sum":
        compatible = all(kind == target[0] for kind, _ in operands)
    else:
        powers = [_POWERS[kind] for kind, _ in operands]
        if operation == "ratio":
            powers[1] = tuple(-exponent for exponent in powers[1])
        compatible = tuple(map(sum, zip(*powers))) == _POWERS[target[0]]
    if not compatible:
        raise ValueError(f"Incompatible dimensions or quantity kinds: {expression}")
    return _result(value / target[1], target[0], expression)
