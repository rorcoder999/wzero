"""Aircraft-class coefficient tables.

EVERY VALUE IN THIS MODULE IS EMPIRICAL, and every one of them is currently a
stub. CLAUDE.md rule 2: a plausible invented coefficient is worse than a missing
one, because it produces a confident wrong answer instead of an error.

So each entry raises `MissingCoefficientError` naming the exact table it must be
read from. Fill them in from a physical copy of the book, keep the citation in
the entry, and the tests in `tests/test_raymer_example.py` will start passing.

What is needed, precisely
-------------------------
See `tests/TODO_SOURCES.md` for the full list with a place to write each value.
In short:

  Table 3.1  empty-weight fraction coefficients `a` and `C` per class, PLUS the
             unit `a` is fitted in (the book prints both metric and English
             columns and they are NOT interchangeable -- see
             `EmptyWeightCorrelation.reference_unit`)
  Table 3.2  historical mission weight fractions for warmup/takeoff, climb,
             descent and landing
  Table 3.3  typical TSFC and BSFC, and propeller efficiency, per engine type

Table 6.3 (fuselage length) and Table 6.4 (tail volume coefficients) are phase-4
work and are not stubbed here yet.

Structure, not values
---------------------
The shape of this module is deliberate and is already exercised by the tests:
the accessor functions, the `AircraftClass` enum and the way a correlation is
assembled are all testable without a single coefficient being known. Only the
numbers are missing.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from core.exceptions import MissingCoefficientError
from core.mission import Propulsion
from core.units import convert
from core.weights import (
    COMPOSITE_STRUCTURE_FACTOR,
    K_FIXED_SWEEP,
    K_VARIABLE_SWEEP,
    EmptyWeightCorrelation,
)

__all__ = [
    "AircraftClass",
    "MissionFractionKind",
    "empty_weight_correlation",
    "historical_fraction",
    "typical_sfc",
    "missing_coefficients",
    "AircraftClassSpec",
    "AirframeType",
    "equivalent_skin_friction",
    "FuselageLengthSpec",
    "TailVolumeSpec",
    "fuselage_length",
    "tail_volume_coefficients",
]


class AircraftClass(StrEnum):
    """The aircraft classes the empty-weight regression is tabulated by.

    These labels follow the row headings of Raymer, Aircraft Design: A
    Conceptual Approach, Table 3.1. VERIFY THE ROW LIST against your copy when
    you enter the coefficients -- the labels here are descriptive names rather
    than sourced values, and the row set has changed between editions.
    """

    SAILPLANE_UNPOWERED = "sailplane, unpowered"
    SAILPLANE_POWERED = "sailplane, powered"
    HOMEBUILT_METAL_WOOD = "homebuilt, metal/wood"
    HOMEBUILT_COMPOSITE = "homebuilt, composite"
    GA_SINGLE_ENGINE = "general aviation, single engine"
    GA_TWIN_ENGINE = "general aviation, twin engine"
    AGRICULTURAL = "agricultural aircraft"
    TWIN_TURBOPROP = "twin turboprop"
    FLYING_BOAT = "flying boat"
    JET_TRAINER = "jet trainer"
    JET_FIGHTER = "jet fighter"
    MILITARY_CARGO_BOMBER = "military cargo/bomber"
    JET_TRANSPORT = "jet transport"

    @property
    def propulsion(self) -> Propulsion:
        """Which Breguet form this class normally uses.

        A convenience for building a default `SizingContext`, not a constraint:
        a caller is free to size a turboprop freighter under a jet context if
        that is what they mean. Structural, not empirical -- no source needed.
        """
        prop_classes = {
            AircraftClass.SAILPLANE_POWERED,
            AircraftClass.HOMEBUILT_METAL_WOOD,
            AircraftClass.HOMEBUILT_COMPOSITE,
            AircraftClass.GA_SINGLE_ENGINE,
            AircraftClass.GA_TWIN_ENGINE,
            AircraftClass.AGRICULTURAL,
            AircraftClass.TWIN_TURBOPROP,
        }
        return Propulsion.PROP if self in prop_classes else Propulsion.JET


class MissionFractionKind(StrEnum):
    """The mission phases covered by historical weight fractions."""

    WARMUP_AND_TAKEOFF = "warmup and takeoff"
    CLIMB = "climb"
    DESCENT = "descent"
    LANDING = "landing"


@dataclass(frozen=True)
class AircraftClassSpec:
    """One row of the empty-weight table, once it has been entered.

    Attributes
    ----------
    a, c:
        The regression coefficients. `None` while the row is a stub.
    reference_unit:
        The `core.units` force unit that `a` was fitted in -- "lbf" for the
        English column of the table, "N" for a metric column expressed as a
        force. `None` while the row is a stub.

        This field exists because it is the single most dangerous thing to get
        wrong in this file. Applying an English-column `a` to a W0 in newtons is
        a factor of 4.448^C error: silent, plausible-looking, and roughly 20%
        for a typical C of -0.1.
    valid_w0_range:
        ``(low, high)`` in newtons over which the regression was fitted, if the
        book states one. `None` if unknown -- which produces no warning, since
        not knowing a bound is not evidence of being inside it.
    source:
        Book, edition, table and page.

    """

    a: float | None = None
    c: float | None = None
    reference_unit: str | None = None
    valid_w0_range: tuple[float, float] | None = None
    source: str = ""

    @property
    def is_populated(self) -> bool:
        """True once the coefficients have been entered from the source table."""
        return self.a is not None and self.c is not None and bool(self.reference_unit)


# --- Table 3.1: empty-weight fraction coefficients ---------------------------
#
# TO FILL IN: replace each AircraftClassSpec() with the values from
#   Raymer, Aircraft Design: A Conceptual Approach, <edition> ed., Table 3.1,
#   p.<page>
# recording the edition and page in `source`, and being explicit about
# `reference_unit`. Example of a completed row:
#
#   AircraftClass.JET_TRANSPORT: AircraftClassSpec(
#       a=0.00,                 # <- from the table
#       c=0.00,                 # <- from the table
#       reference_unit="lbf",   # <- which column you read
#       source="Raymer, Aircraft Design 6th ed., Table 3.1, p.XX",
#   ),

_EMPTY_WEIGHT_TABLE: dict[AircraftClass, AircraftClassSpec] = {
    member: AircraftClassSpec() for member in AircraftClass
}


# --- Table 3.2: historical mission weight fractions --------------------------
#
# TO FILL IN from Raymer Table 3.2. These are W_out/W_in for phases too short to
# integrate: a value near 0.97 means 3% of the weight burned in that phase.

_HISTORICAL_FRACTIONS: dict[MissionFractionKind, float | None] = {
    kind: None for kind in MissionFractionKind
}

_HISTORICAL_FRACTIONS_SOURCE = "Raymer, Aircraft Design, Table 3.2 -- NOT YET ENTERED"


# --- Table 3.3: typical specific fuel consumption ----------------------------
#
# TO FILL IN from Raymer Table 3.3. Record the units the book prints, and
# convert through `core.units` rather than by hand:
#   jets  are usually printed in lb/(lbf*hr) -> core.units "lbm/(lbf.hr)"
#   props are usually printed in lb/(hp*hr)  -> core.units "lbm/(hp.hr)"


@dataclass(frozen=True)
class SfcSpec:
    """Typical cruise and loiter SFC for an engine type, in SI.

    `cruise` and `loiter` are in 1/s for jets and 1/m for props, i.e. already
    through `core.units`. `propeller_efficiency` is None for jets.
    """

    cruise: float | None = None
    loiter: float | None = None
    propeller_efficiency: float | None = None
    source: str = ""

    @property
    def is_populated(self) -> bool:
        """True once the values have been entered."""
        return self.cruise is not None and self.loiter is not None


class EngineType(StrEnum):
    """Engine types the SFC table is indexed by."""

    PURE_TURBOJET = "pure turbojet"
    LOW_BYPASS_TURBOFAN = "low-bypass turbofan"
    HIGH_BYPASS_TURBOFAN = "high-bypass turbofan"
    PISTON_PROP_FIXED_PITCH = "piston-prop, fixed pitch"
    PISTON_PROP_VARIABLE_PITCH = "piston-prop, variable pitch"
    TURBOPROP = "turboprop"


_SFC_TABLE: dict[EngineType, SfcSpec] = {member: SfcSpec() for member in EngineType}


# --- Table 12.3: equivalent skin friction coefficients -----------------------
#
# TO FILL IN from Raymer Table 12.3. C_fe is dimensionless, so unlike Table 3.1
# there is no unit trap here -- but it is still an empirical regression and is
# still stubbed. Typical published values sit between 0.003 and 0.006.


class AirframeType(StrEnum):
    """Airframe categories the equivalent skin friction table is indexed by.

    Descriptive labels, not sourced values -- verify the row list against your
    copy when you enter the coefficients.
    """

    BOMBER_CIVIL_TRANSPORT = "bomber / civil transport"
    MILITARY_CARGO_HIGH_BYPASS = "military cargo, high bypass"
    AIR_FORCE_FIGHTER = "air force fighter"
    NAVY_FIGHTER = "navy fighter"
    CLEAN_SUPERSONIC_CRUISE = "clean supersonic cruise aircraft"
    LIGHT_AIRCRAFT_SINGLE = "light aircraft, single engine"
    LIGHT_AIRCRAFT_TWIN = "light aircraft, twin engine"
    PROP_SEAPLANE = "prop seaplane"
    JET_SEAPLANE = "jet seaplane"


_SKIN_FRICTION_TABLE: dict[AirframeType, float | None] = {
    member: None for member in AirframeType
}


# --- Table 6.3: fuselage length correlation ----------------------------------
#
# TO FILL IN from Raymer Table 6.3.  L_fuselage = a * W0^C
#
# DOUBLY UNIT-CARRYING, and worse than Table 3.1. Because C is fractional, `a`
# depends BOTH on the unit W0 is expressed in AND on the unit the resulting
# length comes out in. The book prints metric and English variants; reading one
# column and assuming the other is a silent error of several metres.


@dataclass(frozen=True)
class FuselageLengthSpec:
    """One row of the fuselage length table, once entered.

    Attributes
    ----------
    a, c:
        Coefficients in L = a * W0^C. `None` while stubbed.
    weight_unit:
        The `core.units` FORCE unit W0 must be in -- "lbf" or "N".
    length_unit:
        The `core.units` LENGTH unit the result comes out in -- "ft" or "m".
    source:
        Book, edition, table and page.

    """

    a: float | None = None
    c: float | None = None
    weight_unit: str | None = None
    length_unit: str | None = None
    source: str = ""

    @property
    def is_populated(self) -> bool:
        """True once every field needed to evaluate the correlation is set."""
        return (
            self.a is not None
            and self.c is not None
            and bool(self.weight_unit)
            and bool(self.length_unit)
        )


_FUSELAGE_LENGTH_TABLE: dict[AircraftClass, FuselageLengthSpec] = {
    member: FuselageLengthSpec() for member in AircraftClass
}


# --- Table 6.4: tail volume coefficients -------------------------------------
#
# TO FILL IN from Raymer Table 6.4. Both are dimensionless, so no unit trap.


@dataclass(frozen=True)
class TailVolumeSpec:
    """Horizontal and vertical tail volume coefficients for a class."""

    horizontal: float | None = None
    vertical: float | None = None
    source: str = ""

    @property
    def is_populated(self) -> bool:
        """True once both coefficients have been entered."""
        return self.horizontal is not None and self.vertical is not None


_TAIL_VOLUME_TABLE: dict[AircraftClass, TailVolumeSpec] = {
    member: TailVolumeSpec() for member in AircraftClass
}


# --- accessors ---------------------------------------------------------------


def empty_weight_correlation(
    aircraft_class: AircraftClass,
    *,
    variable_sweep: bool = False,
    composite_structure: bool = False,
) -> EmptyWeightCorrelation:
    """Build the empty-weight correlation for an aircraft class.

    Parameters
    ----------
    aircraft_class:
        Row of Table 3.1 to use.
    variable_sweep:
        Applies `K_VARIABLE_SWEEP` (1.04) instead of `K_FIXED_SWEEP`.
    composite_structure:
        Applies `COMPOSITE_STRUCTURE_FACTOR` (0.95) on top of K_vs, and causes
        the result to carry a validity warning.

    Returns
    -------
    EmptyWeightCorrelation

    Raises
    ------
    MissingCoefficientError
        Always, at present: no row of Table 3.1 has been entered yet. The
        message names the class and the table.

    """
    spec = _EMPTY_WEIGHT_TABLE[aircraft_class]
    if not spec.is_populated:
        raise MissingCoefficientError(
            f"Empty-weight coefficients for the {aircraft_class.value!r} class "
            "have not been entered yet.\n"
            "Needed: `a`, `C`, and the unit `a` is fitted in ('lbf' for the "
            "English column, 'N' for a metric force column), from Raymer, "
            "Aircraft Design: A Conceptual Approach, Table 3.1.\n"
            "Enter them in core/database.py::_EMPTY_WEIGHT_TABLE. "
            "See tests/TODO_SOURCES.md item 4 for the full worksheet."
        )

    assert spec.a is not None and spec.c is not None  # narrowed by is_populated
    assert spec.reference_unit is not None
    return EmptyWeightCorrelation(
        a=spec.a,
        c=spec.c,
        reference_unit=spec.reference_unit,
        k_vs=K_VARIABLE_SWEEP if variable_sweep else K_FIXED_SWEEP,
        material_factor=COMPOSITE_STRUCTURE_FACTOR if composite_structure else 1.0,
        valid_w0_range=spec.valid_w0_range,
        source=spec.source,
        label=aircraft_class.value,
    )


def historical_fraction(kind: MissionFractionKind) -> float:
    """Return the historical weight fraction for a short mission phase.

    Raises
    ------
    MissingCoefficientError
        Always, at present. Table 3.2 has not been entered.

    """
    value = _HISTORICAL_FRACTIONS[kind]
    if value is None:
        raise MissingCoefficientError(
            f"The historical weight fraction for {kind.value!r} has not been "
            "entered yet.\n"
            "Needed: W_out/W_in for warmup+takeoff, climb, descent and landing, "
            "from Raymer, Aircraft Design, Table 3.2.\n"
            "Enter them in core/database.py::_HISTORICAL_FRACTIONS. "
            "See tests/TODO_SOURCES.md item 5.\n"
            "Until then, pass the fraction explicitly to the segment: "
            "Climb(fraction=0.98) -- core.mission has no defaults precisely so "
            "an unsourced value cannot slip in unnoticed."
        )
    return value


def typical_sfc(engine: EngineType) -> SfcSpec:
    """Return typical cruise and loiter SFC for an engine type, in SI.

    Raises
    ------
    MissingCoefficientError
        Always, at present. Table 3.3 has not been entered.

    """
    spec = _SFC_TABLE[engine]
    if not spec.is_populated:
        raise MissingCoefficientError(
            f"Typical SFC values for {engine.value!r} have not been entered "
            "yet.\n"
            "Needed: cruise and loiter SFC (and propeller efficiency for the "
            "prop types) from Raymer, Aircraft Design, Table 3.3.\n"
            "The book prints jets in lb/(lbf*hr) and props in lb/(hp*hr); "
            "convert with core.units to_si(value, 'lbm/(lbf.hr)') or "
            "to_si(value, 'lbm/(hp.hr)') rather than by hand.\n"
            "Enter them in core/database.py::_SFC_TABLE. "
            "See tests/TODO_SOURCES.md item 6."
        )
    return spec


def equivalent_skin_friction(airframe: AirframeType) -> float:
    """Return C_fe for an airframe type, dimensionless.

    Feeds `core.aero.parasite_drag_coefficient`:  C_D0 = C_fe * S_wet/S_ref.

    Raises
    ------
    MissingCoefficientError
        Always, at present. Table 12.3 has not been entered.

    """
    value = _SKIN_FRICTION_TABLE[airframe]
    if value is None:
        raise MissingCoefficientError(
            f"The equivalent skin friction coefficient for {airframe.value!r} "
            "has not been entered yet.\n"
            "Needed: C_fe (dimensionless) from Raymer, Aircraft Design, "
            "Table 12.3.\n"
            "Enter it in core/database.py::_SKIN_FRICTION_TABLE. "
            "See tests/TODO_SOURCES.md item 10.\n"
            "Until then, pass C_D0 directly: "
            "DragPolar.from_geometry(aspect_ratio=..., cd0=...)."
        )
    return value


def fuselage_length(aircraft_class: AircraftClass, takeoff_weight: float) -> float:
    """Fuselage length in METRES from the class correlation L = a * W0^C.

    Parameters
    ----------
    aircraft_class:
        Row of Table 6.3.
    takeoff_weight:
        W0 in NEWTONS. Converted internally to whatever unit the row was fitted
        in, then the resulting length is converted back to metres -- the same
        deliberate, documented exception to the SI-only rule that
        `core.weights.EmptyWeightCorrelation` makes, and for the same reason.

    Raises
    ------
    MissingCoefficientError
        Always, at present. Table 6.3 has not been entered.

    """
    spec = _FUSELAGE_LENGTH_TABLE[aircraft_class]
    if not spec.is_populated:
        raise MissingCoefficientError(
            f"Fuselage length coefficients for the {aircraft_class.value!r} "
            "class have not been entered yet.\n"
            "Needed: `a` and `C` in L = a*W0^C, PLUS the weight unit W0 must be "
            "in AND the length unit the answer comes out in, from Raymer, "
            "Aircraft Design, Table 6.3. Because C is fractional, `a` depends "
            "on both.\n"
            "Enter them in core/database.py::_FUSELAGE_LENGTH_TABLE. "
            "See tests/TODO_SOURCES.md item 16.\n"
            "Until then, pass the length directly: "
            "core.geometry.fuselage_geometry(length=..., fineness_ratio=...)."
        )

    assert spec.a is not None and spec.c is not None
    assert spec.weight_unit is not None and spec.length_unit is not None
    w0 = convert(takeoff_weight, "N", spec.weight_unit)
    return convert(spec.a * w0**spec.c, spec.length_unit, "m")


def tail_volume_coefficients(aircraft_class: AircraftClass) -> TailVolumeSpec:
    """Horizontal and vertical tail volume coefficients for a class.

    Raises
    ------
    MissingCoefficientError
        Always, at present. Table 6.4 has not been entered.

    """
    spec = _TAIL_VOLUME_TABLE[aircraft_class]
    if not spec.is_populated:
        raise MissingCoefficientError(
            f"Tail volume coefficients for the {aircraft_class.value!r} class "
            "have not been entered yet.\n"
            "Needed: c_HT and c_VT (both dimensionless) from Raymer, Aircraft "
            "Design, Table 6.4.\n"
            "Enter them in core/database.py::_TAIL_VOLUME_TABLE. "
            "See tests/TODO_SOURCES.md item 16.\n"
            "Until then, pass them directly to "
            "core.geometry.horizontal_tail(volume_coefficient=...) and "
            "vertical_tail(volume_coefficient=...)."
        )
    return spec


def missing_coefficients() -> dict[str, list[str]]:
    """Report every table entry still awaiting a value.

    Used by `tests/test_database.py` to keep this docstring honest, and by the
    phase-6 UI to show the user exactly what is unavailable and why, instead of
    letting a feature fail mysteriously.

    Returns
    -------
    dict
        Table name -> list of entries still empty. An empty dict means every
        coefficient has been entered.

    """
    outstanding: dict[str, list[str]] = {}

    empty_rows = [
        member.value
        for member, spec in _EMPTY_WEIGHT_TABLE.items()
        if not spec.is_populated
    ]
    if empty_rows:
        outstanding["Raymer Table 3.1 (empty-weight coefficients)"] = empty_rows

    empty_fractions = [
        kind.value for kind, value in _HISTORICAL_FRACTIONS.items() if value is None
    ]
    if empty_fractions:
        outstanding["Raymer Table 3.2 (historical mission fractions)"] = empty_fractions

    empty_sfc = [
        member.value for member, spec in _SFC_TABLE.items() if not spec.is_populated
    ]
    if empty_sfc:
        outstanding["Raymer Table 3.3 (typical SFC)"] = empty_sfc

    empty_cfe = [
        member.value for member, value in _SKIN_FRICTION_TABLE.items() if value is None
    ]
    if empty_cfe:
        outstanding["Raymer Table 12.3 (equivalent skin friction)"] = empty_cfe

    empty_fuselage = [
        member.value
        for member, spec in _FUSELAGE_LENGTH_TABLE.items()
        if not spec.is_populated
    ]
    if empty_fuselage:
        outstanding["Raymer Table 6.3 (fuselage length)"] = empty_fuselage

    empty_tail = [
        member.value
        for member, spec in _TAIL_VOLUME_TABLE.items()
        if not spec.is_populated
    ]
    if empty_tail:
        outstanding["Raymer Table 6.4 (tail volume coefficients)"] = empty_tail

    return outstanding
