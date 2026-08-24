"""Explicit SI <-> Imperial boundary converter.

Per CLAUDE.md rule 3, `core/` works internally in SI and conversion happens only
at the boundary. This module IS that boundary. Nothing else in `core/` should
contain a numeric conversion factor.

Design
------
One flat registry keyed by unit name. Every unit name is globally unique, so
`convert(1.0, "ft", "m")` can infer the quantity and, more importantly,
`convert(1.0, "ft", "kg")` raises rather than silently producing a number.
That asymmetry is the whole point: the failure mode this module exists to
prevent is a plausible-looking wrong answer.

Conversions are stored as the factor that takes a value TO SI. Temperature is
the one affine family and is stored as (scale, offset) with SI = x*scale + offset.

Exactness
---------
Factors marked "exact" are definitions, not measurements, and are written to
full precision. The international foot (0.3048 m), avoirdupois pound
(0.45359237 kg), nautical mile (1852 m) and standard gravity (9.80665 m/s^2)
are all exact by definition, so everything derived from them is exact too.

Sources
-------
[NIST811]  NIST Special Publication 811 (2008), Appendix B: conversion factors.
[USSA76]   U.S. Standard Atmosphere 1976, for g0 = 9.80665 m/s^2 exactly.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.constants import G0
from core.exceptions import UnitError

__all__ = [
    "convert",
    "to_si",
    "from_si",
    "si_unit_for",
    "quantity_of",
    "units_for",
    "QUANTITIES",
]


# --- exact defining factors --------------------------------------------------

_FT = 0.3048
"""International foot, m. Exact by definition. [NIST811 B.8]"""

_IN = 0.0254
"""International inch, m. Exact by definition. [NIST811 B.8]"""

_LBM = 0.45359237
"""Avoirdupois pound, kg. Exact by definition. [NIST811 B.8]"""

_LBF = _LBM * G0
"""Pound-force, N = 4.4482216152605. Exact (lbm x standard gravity). [NIST811 B.8]"""

_FT2 = _FT * _FT
"""Square foot, m^2 = 0.09290304. Exact."""

_HP = 550.0 * _FT * _LBF
"""Mechanical horsepower, W = 745.6998715822702. Exact (550 ft*lbf/s). [NIST811 B.8]

NOTE this is the *mechanical* horsepower used for piston and turboprop shaft
power. Metric horsepower (PS, 735.49875 W) is a different unit and is listed
separately; mixing them is a ~1.4% error in installed power.
"""


@dataclass(frozen=True)
class _Unit:
    """One entry in the registry: how to get from this unit to SI."""

    quantity: str
    scale: float
    offset: float = 0.0

    def to_si(self, value: float) -> float:
        return value * self.scale + self.offset

    def from_si(self, value: float) -> float:
        return (value - self.offset) / self.scale


# --- the registry ------------------------------------------------------------
#
# The first unit listed for each quantity is its SI base unit.

_REGISTRY: dict[str, _Unit] = {}


def _add(quantity: str, name: str, scale: float, offset: float = 0.0) -> None:
    if name in _REGISTRY:
        raise AssertionError(f"duplicate unit name in registry: {name!r}")
    _REGISTRY[name] = _Unit(quantity, scale, offset)


# length -- SI base: m
_add("length", "m", 1.0)
_add("length", "km", 1000.0)
_add("length", "cm", 0.01)
_add("length", "mm", 0.001)
_add("length", "ft", _FT)
_add("length", "in", _IN)
_add("length", "nmi", 1852.0)  # exact by definition [NIST811 B.8]
_add("length", "mi", 5280.0 * _FT)  # statute mile, exact = 1609.344 m

# mass -- SI base: kg
_add("mass", "kg", 1.0)
_add("mass", "g", 0.001)
_add("mass", "tonne", 1000.0)
_add("mass", "lbm", _LBM)
_add("mass", "slug", _LBF / _FT)  # lbf*s^2/ft = 14.593902937206...

# force -- SI base: N
# Aircraft "weights" in Imperial practice are pounds-FORCE. `lb` is deliberately
# NOT registered anywhere: it is ambiguous between lbm and lbf, and letting it
# resolve silently is exactly the bug this module exists to prevent.
_add("force", "N", 1.0)
_add("force", "kN", 1000.0)
_add("force", "lbf", _LBF)
_add("force", "kgf", G0)

# speed -- SI base: m/s
_add("speed", "m/s", 1.0)
_add("speed", "km/h", 1000.0 / 3600.0)
_add("speed", "kt", 1852.0 / 3600.0)  # knot = 1 nmi/h, exact = 0.5144444...
_add("speed", "ft/s", _FT)
_add("speed", "ft/min", _FT / 60.0)  # rate of climb in the Imperial world
_add("speed", "mph", 5280.0 * _FT / 3600.0)

# area -- SI base: m^2
_add("area", "m2", 1.0)
_add("area", "ft2", _FT2)
_add("area", "in2", _IN * _IN)

# power -- SI base: W
_add("power", "W", 1.0)
_add("power", "kW", 1000.0)
_add("power", "MW", 1.0e6)
_add("power", "hp", _HP)
_add("power", "shp", _HP)  # shaft horsepower: same unit, different intent
_add("power", "PS", 735.49875)  # metric horsepower, exact by definition

# pressure / wing loading -- SI base: Pa
# Wing loading W/S is a force per unit area, i.e. a pressure. Registering it as
# one means `convert(ws, "lbf/ft2", "Pa")` just works and cannot be confused
# with a mass loading.
_add("pressure", "Pa", 1.0)
_add("pressure", "kPa", 1000.0)
_add("pressure", "hPa", 100.0)
_add("pressure", "bar", 1.0e5)
_add("pressure", "atm", 101325.0)
_add("pressure", "lbf/ft2", _LBF / _FT2)  # psf = 47.880258980335840
_add("pressure", "lbf/in2", _LBF / (_IN * _IN))  # psi = 6894.757293168361
_add("pressure", "inHg", 3386.389)  # conventional inch of mercury at 0 degC

# density -- SI base: kg/m^3
_add("density", "kg/m3", 1.0)
_add("density", "slug/ft3", (_LBF / _FT) / (_FT2 * _FT))
_add("density", "lbm/ft3", _LBM / (_FT2 * _FT))

# absolute temperature -- SI base: K (the one affine family)
_add("temperature", "K", 1.0)
_add("temperature", "degC", 1.0, 273.15)
_add("temperature", "degF", 5.0 / 9.0, 459.67 * 5.0 / 9.0)
_add("temperature", "degR", 5.0 / 9.0)

# temperature DIFFERENCE -- SI base: K, no offset.
# delta_isa is a difference, so "ISA+27 degF" converts with 5/9 and NO offset.
# Keeping these as separate unit names makes it impossible to apply the wrong one.
_add("temperature_difference", "delta_K", 1.0)
_add("temperature_difference", "delta_degC", 1.0)
_add("temperature_difference", "delta_degF", 5.0 / 9.0)
_add("temperature_difference", "delta_degR", 5.0 / 9.0)

# thrust specific fuel consumption -- SI base: 1/s
#
# TSFC here is WEIGHT-specific: (fuel weight flow) / thrust, which has units of
# 1/time. That is the form the Breguet range equation wants:
#     W_i+1/W_i = exp(-R*C / (V * L/D))     with R [m], V [m/s], C [1/s]
# Mass-based figures (kg/(N*s), the SI datasheet convention) are converted by
# multiplying by g0 -- that factor is the single most common unit error in
# preliminary sizing, so it lives here and nowhere else.
_add("tsfc", "1/s", 1.0)
_add("tsfc", "1/hr", 1.0 / 3600.0)
_add("tsfc", "lbm/(lbf.hr)", 1.0 / 3600.0)  # weight-based already: lbf/(lbf*hr)
_add("tsfc", "kg/(N.s)", G0)
_add("tsfc", "kg/(N.hr)", G0 / 3600.0)
_add("tsfc", "mg/(N.s)", G0 * 1.0e-6)
_add("tsfc", "g/(kN.s)", G0 * 1.0e-6)  # numerically identical to mg/(N.s)
_add("tsfc", "kg/(kgf.hr)", 1.0 / 3600.0)  # weight-based, metric datasheets

# brake specific fuel consumption -- SI base: 1/m
#
# BSFC here is WEIGHT-specific per unit shaft energy: (fuel weight flow)/power,
# units of 1/length. That is the form the propeller Breguet equation wants:
#     W_i+1/W_i = exp(-R*C_bhp / (eta_p * L/D))   with R [m], C_bhp [1/m]
# Same g0 caveat as TSFC. The prop branch is where unit handling most often
# breaks, so both the mass-based and weight-based entries are spelled out.
_add("bsfc", "1/m", 1.0)
_add("bsfc", "lbm/(hp.hr)", _LBM * G0 / (_HP * 3600.0))  # = 1.656916...e-6
_add("bsfc", "kg/(W.s)", G0)
_add("bsfc", "kg/(kW.hr)", G0 / (1000.0 * 3600.0))
_add("bsfc", "g/(kW.hr)", G0 / (1000.0 * 3600.0) * 1.0e-3)


QUANTITIES: tuple[str, ...] = tuple(
    dict.fromkeys(unit.quantity for unit in _REGISTRY.values())
)
"""Every quantity family this module knows about, in registration order."""


# --- public API --------------------------------------------------------------


def quantity_of(unit: str) -> str:
    """Return the quantity family a unit belongs to, e.g. ``"ft" -> "length"``.

    Raises
    ------
    UnitError
        If the unit is not in the registry.

    """
    try:
        return _REGISTRY[unit].quantity
    except KeyError:
        raise UnitError(_unknown_unit_message(unit)) from None


def units_for(quantity: str) -> tuple[str, ...]:
    """Return every registered unit name for a quantity family."""
    names = tuple(n for n, u in _REGISTRY.items() if u.quantity == quantity)
    if not names:
        raise UnitError(
            f"Unknown quantity {quantity!r}. Known quantities: " + ", ".join(QUANTITIES)
        )
    return names


def si_unit_for(quantity: str) -> str:
    """Return the SI base unit name for a quantity family, e.g. ``"length" -> "m"``."""
    return units_for(quantity)[0]


def to_si(value: Any, unit: str) -> Any:
    """Convert ``value`` expressed in ``unit`` into this module's SI base unit.

    Works on scalars and on anything that supports arithmetic elementwise
    (numpy arrays included).

    Examples
    --------
    >>> round(to_si(1.0, "ft"), 4)
    0.3048
    >>> round(to_si(0.5, "lbm/(lbf.hr)"), 9)  # TSFC -> 1/s
    0.000138889

    """
    try:
        entry = _REGISTRY[unit]
    except KeyError:
        raise UnitError(_unknown_unit_message(unit)) from None
    return entry.to_si(value)


def from_si(value: Any, unit: str) -> Any:
    """Convert ``value``, given in the SI base unit, into ``unit``.

    Examples
    --------
    >>> round(from_si(1.0, "ft"), 6)
    3.28084

    """
    try:
        entry = _REGISTRY[unit]
    except KeyError:
        raise UnitError(_unknown_unit_message(unit)) from None
    return entry.from_si(value)


def convert(value: Any, from_unit: str, to_unit: str) -> Any:
    """Convert ``value`` from one unit to another within the same quantity.

    Raises
    ------
    UnitError
        If either unit is unknown, or if the two units belong to different
        quantity families. Cross-quantity conversion is never silently
        permitted -- a wrong number that looks right is worse than a traceback.

    Examples
    --------
    >>> round(convert(100.0, "lbf/ft2", "Pa"), 3)
    4788.026
    >>> round(convert(250.0, "kt", "m/s"), 4)
    128.6111

    """
    try:
        src = _REGISTRY[from_unit]
        dst = _REGISTRY[to_unit]
    except KeyError as exc:
        raise UnitError(_unknown_unit_message(exc.args[0])) from None

    if src.quantity != dst.quantity:
        raise UnitError(
            f"Cannot convert {from_unit!r} ({src.quantity}) to {to_unit!r} "
            f"({dst.quantity}): different physical quantities. If you meant a "
            "temperature difference rather than an absolute temperature, use "
            "the delta_* units."
        )
    return dst.from_si(src.to_si(value))


def _unknown_unit_message(unit: object) -> str:
    """Build a message that lists plausible alternatives rather than just failing."""
    text = str(unit)
    lowered = text.lower()
    suggestions = [name for name in _REGISTRY if lowered in name.lower()]
    hint = ""
    if text in {"lb", "lbs", "pound", "pounds"}:
        hint = (
            " Note that 'lb' is deliberately not registered: use 'lbf' for a "
            "weight or thrust and 'lbm' for a mass."
        )
    elif suggestions:
        hint = " Did you mean: " + ", ".join(sorted(suggestions)[:6]) + "?"
    return f"Unknown unit {text!r}.{hint}"
