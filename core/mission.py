"""Mission segments and the fuel-fraction chain.

A mission is an ordered list of segment objects the user can reorder and edit,
not a hardcoded profile. That is the decision that turns this from a homework
script into a tool: every real sizing study starts by arguing about the mission.

Units
-----
SI throughout (CLAUDE.md rule 3):
    range, endurance     m, s
    speed                m/s
    weight               N          (a force -- see the note below)
    TSFC                 1/s        weight-specific: fuel weight flow / thrust
    BSFC                 1/m        weight-specific: fuel weight flow / power
Use `core.units` to get from lb/(lbf*hr) or lb/(hp*hr) into those.

Weights are FORCES, in newtons. Not masses. The sizing equations are ratios so
the distinction cancels almost everywhere, but "almost" is the problem: the
weight-specific SFC forms below have g0 baked into them, and mixing a mass in
would put the error somewhere it is very hard to see. `core.units` refuses to
convert kg to N for the same reason.

How the chain works
-------------------
Each segment maps an incoming weight to an outgoing one. Most do it by a
fraction (fuel burned), but `PayloadDrop` subtracts an absolute weight, so the
mission is walked in absolute weights rather than multiplied out as pure
fractions. For a mission with no drop the two are identical, and
`test_mission.py` asserts that they agree.

Walking absolute weights also means `Mission.evaluate` needs a takeoff weight to
work from. That is not a problem: the W0 loop in `core.weights` is already
iterating, so it simply re-evaluates the mission each pass. For a drop-free
mission the result is W0-independent and the loop converges just as fast.

Empirical content
-----------------
There is none in this module, deliberately. The Breguet forms are physics. The
historical fractions for warmup, takeoff, climb, descent and landing are
regression values from a source table, so they are *supplied* to the segments
rather than hardcoded here -- see `core.database`, where they are stubbed until
they can be typed in from the book (CLAUDE.md rule 2).
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, replace
from enum import StrEnum

from core.atmosphere import atmosphere
from core.exceptions import MissionSpecificationError

__all__ = [
    "Propulsion",
    "SizingContext",
    "Segment",
    "SegmentOutcome",
    "Warmup",
    "Takeoff",
    "Climb",
    "Cruise",
    "Dash",
    "Loiter",
    "Reserve",
    "PayloadDrop",
    "Descent",
    "Land",
    "Mission",
    "MissionResult",
    "SegmentRecord",
    "TRAPPED_FUEL_ALLOWANCE",
]


TRAPPED_FUEL_ALLOWANCE = 1.06
"""Multiplier on burned fuel to cover trapped and unusable fuel, plus reserve.

    W_f/W_0 = 1.06 * (1 - W_x/W_0)

Raymer, Aircraft Design: A Conceptual Approach, Eq. 3.11. The 6% covers fuel
that cannot be pumped out of the tanks and a small allowance beyond the mission.

This is a default, not a law: it is exposed as a parameter on `Mission` so a
design with a different reserve policy can override it, and so the sensitivity
of W0 to it can be studied.
"""


class Propulsion(StrEnum):
    """Which Breguet form applies."""

    JET = "jet"
    """Thrust-producing. Fuel flow scales with thrust, so TSFC [1/s] is used."""

    PROP = "prop"
    """Shaft-power-producing. Fuel flow scales with power, so BSFC [1/m] is used."""


@dataclass(frozen=True)
class SizingContext:
    """Aircraft-level parameters that segments fall back on.

    Segments may override any of these individually -- cruise and loiter rarely
    run at the same specific fuel consumption, and never at the same L/D -- so
    everything here is optional. A segment that needs a value neither it nor the
    context supplies raises `MissionSpecificationError` naming itself.

    Attributes
    ----------
    propulsion:
        Selects the jet or prop form of the Breguet equations.
    tsfc:
        Thrust specific fuel consumption, 1/s, weight-specific.
    bsfc:
        Brake specific fuel consumption, 1/m, weight-specific.
    propeller_efficiency:
        eta_p, dimensionless. Prop only.
    delta_isa:
        ISA temperature deviation, K, used when a segment specifies its speed as
        a Mach number at an altitude rather than directly.

    """

    propulsion: Propulsion
    tsfc: float | None = None
    bsfc: float | None = None
    propeller_efficiency: float | None = None
    delta_isa: float = 0.0

    @property
    def is_jet(self) -> bool:
        """True when the jet form of the Breguet equations applies."""
        return self.propulsion is Propulsion.JET


@dataclass(frozen=True)
class SegmentOutcome:
    """What one segment did to the aircraft weight.

    `fuel_burned` and `payload_dropped` are kept apart because they are
    physically different and because the fuel fraction must not count a dropped
    store as fuel. They always satisfy
    ``weight_in - weight_out == fuel_burned + payload_dropped``.
    """

    weight_out: float
    fuel_burned: float
    payload_dropped: float = 0.0


class Segment(ABC):
    """One leg of a mission.

    Subclasses implement `weight_fraction`, or override `apply` when the segment
    changes weight by something other than burning fuel.
    """

    label: str

    @abstractmethod
    def weight_fraction(self, state: SizingContext) -> float:
        """Return W_out/W_in for this segment, given aircraft-level parameters.

        Always in (0, 1] for a fuel-burning segment. A value outside that range
        means the segment is mis-specified, and `Mission.evaluate` says so.
        """

    def apply(self, weight_in: float, state: SizingContext) -> SegmentOutcome:
        """Map an incoming weight to an outgoing one.

        The default implementation multiplies by `weight_fraction` and books the
        difference as fuel. `PayloadDrop` overrides it.
        """
        fraction = self.weight_fraction(state)
        weight_out = weight_in * fraction
        return SegmentOutcome(
            weight_out=weight_out,
            fuel_burned=weight_in - weight_out,
        )

    @property
    def is_reserve(self) -> bool:
        """True if fuel burned here is reserve rather than trip fuel."""
        return False


# --- historical-fraction segments --------------------------------------------


@dataclass(frozen=True, kw_only=True)
class HistoricalFractionSegment(Segment):
    """A segment whose weight fraction is read straight from a regression table.

    Warmup, takeoff, climb, descent and landing are too short and too varied to
    integrate usefully at the conceptual stage; every text supplies a single
    historical fraction instead.

    The fraction is a constructor argument, NOT a default baked into this class.
    Those numbers are empirical and belong in `core.database` with their source
    (CLAUDE.md rule 2). Making the caller pass one means an unsourced value
    cannot creep in by being the path of least resistance.
    """

    fraction: float
    label: str = "segment"

    def __post_init__(self) -> None:
        """Reject a fraction that is not a plausible weight ratio."""
        if not 0.0 < self.fraction <= 1.0:
            raise MissionSpecificationError(
                f"Segment {self.label!r} has weight fraction {self.fraction}, "
                "which is not in (0, 1]. A weight fraction is W_out/W_in: "
                "0.97 means 3% of the weight was burned as fuel."
            )

    def weight_fraction(self, state: SizingContext) -> float:
        """Return the tabulated fraction. Independent of aircraft parameters."""
        return self.fraction


@dataclass(frozen=True, kw_only=True)
class Warmup(HistoricalFractionSegment):
    """Engine start, warm-up and taxi."""

    label: str = "warmup"


@dataclass(frozen=True, kw_only=True)
class Takeoff(HistoricalFractionSegment):
    """Takeoff roll and initial climb-out."""

    label: str = "takeoff"


@dataclass(frozen=True, kw_only=True)
class Climb(HistoricalFractionSegment):
    """Climb and accelerate to cruise conditions."""

    label: str = "climb"


@dataclass(frozen=True, kw_only=True)
class Descent(HistoricalFractionSegment):
    """Descent to the approach."""

    label: str = "descent"


@dataclass(frozen=True, kw_only=True)
class Land(HistoricalFractionSegment):
    """Approach, landing and taxi in."""

    label: str = "landing"


# --- Breguet segments --------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class _BreguetSegment(Segment):
    """Shared plumbing for segments that integrate the Breguet equation.

    Holds the optional per-segment overrides and the speed specification.
    Speed may be given directly as `speed` [m/s], or as a Mach number at an
    altitude, in which case it is resolved against `core.atmosphere`.
    """

    lift_to_drag: float
    speed: float | None = None
    mach: float | None = None
    altitude: float | None = None
    tsfc: float | None = None
    bsfc: float | None = None
    propeller_efficiency: float | None = None
    label: str = "breguet"

    def __post_init__(self) -> None:
        """Reject an impossible L/D or a contradictory speed specification."""
        if self.lift_to_drag <= 0.0:
            raise MissionSpecificationError(
                f"Segment {self.label!r} has L/D = {self.lift_to_drag}, which "
                "must be positive."
            )
        if self.speed is not None and self.mach is not None:
            raise MissionSpecificationError(
                f"Segment {self.label!r} specifies both speed and Mach number. "
                "Give one or the other, not both."
            )
        if self.mach is not None and self.altitude is None:
            raise MissionSpecificationError(
                f"Segment {self.label!r} specifies a Mach number but no "
                "altitude. Mach is meaningless without one: the speed of sound "
                "falls by 14% between sea level and the tropopause."
            )

    def resolve_speed(self, state: SizingContext) -> float:
        """True airspeed [m/s] for this segment.

        Raises
        ------
        MissionSpecificationError
            If the segment needs a speed and neither form was supplied.

        """
        if self.speed is not None:
            return self.speed
        if self.mach is not None and self.altitude is not None:
            return (
                self.mach
                * atmosphere(self.altitude, delta_isa=state.delta_isa).speed_of_sound
            )
        raise MissionSpecificationError(
            f"Segment {self.label!r} needs a true airspeed. Set `speed` in m/s, "
            "or set `mach` together with `altitude` in metres."
        )

    def resolve_tsfc(self, state: SizingContext) -> float:
        """Thrust specific fuel consumption [1/s] for this segment."""
        return _require(
            self.tsfc,
            state.tsfc,
            what="a thrust specific fuel consumption (`tsfc`, in 1/s)",
            label=self.label,
        )

    def resolve_bsfc(self, state: SizingContext) -> float:
        """Brake specific fuel consumption [1/m] for this segment."""
        return _require(
            self.bsfc,
            state.bsfc,
            what="a brake specific fuel consumption (`bsfc`, in 1/m)",
            label=self.label,
        )

    def resolve_propeller_efficiency(self, state: SizingContext) -> float:
        """Propeller efficiency eta_p [-] for this segment."""
        eta = _require(
            self.propeller_efficiency,
            state.propeller_efficiency,
            what="a propeller efficiency (`propeller_efficiency`)",
            label=self.label,
        )
        if not 0.0 < eta <= 1.0:
            raise MissionSpecificationError(
                f"Segment {self.label!r} has propeller efficiency {eta}, which "
                "must be in (0, 1]. Typical cruise values are 0.8 to 0.85."
            )
        return eta


@dataclass(frozen=True, kw_only=True)
class Cruise(_BreguetSegment):
    """Steady cruise over a given range.

    Jet form  [Raymer Eq. 3.6]:
        W_out/W_in = exp( -R * C / (V * L/D) )
    Prop form [Raymer Eq. 3.7]:
        W_out/W_in = exp( -R * C_bhp / (eta_p * L/D) )

    Note the prop form has no V in it. That is not an omission: BSFC in the
    weight-specific 1/m form already carries the per-distance dimension, which
    is exactly why `core.units` keeps TSFC and BSFC in different quantity
    families. Getting this wrong is the classic way the prop branch breaks.
    """

    range: float
    label: str = "cruise"

    def __post_init__(self) -> None:
        """Validate the inherited fields, then the range."""
        super().__post_init__()
        if self.range < 0.0:
            raise MissionSpecificationError(
                f"Segment {self.label!r} has a negative range ({self.range} m)."
            )

    def weight_fraction(self, state: SizingContext) -> float:
        """Return W_out/W_in from the Breguet range equation."""
        if state.is_jet:
            exponent = (
                -self.range
                * self.resolve_tsfc(state)
                / (self.resolve_speed(state) * self.lift_to_drag)
            )
        else:
            exponent = (
                -self.range
                * self.resolve_bsfc(state)
                / (self.resolve_propeller_efficiency(state) * self.lift_to_drag)
            )
        return math.exp(exponent)


@dataclass(frozen=True, kw_only=True)
class Dash(Cruise):
    """A high-speed leg.

    Structurally identical to `Cruise` -- it is a separate class so a mission
    breakdown reads correctly and so the UI can style it differently. The
    difference in practice is the numbers: a dash runs at low L/D and high SFC,
    which the caller supplies per-segment.
    """

    label: str = "dash"


@dataclass(frozen=True, kw_only=True)
class Loiter(_BreguetSegment):
    """Hold for a given endurance.

    Jet form  [Raymer Eq. 3.8]:
        W_out/W_in = exp( -E * C / (L/D) )
    Prop form [Raymer Eq. 3.9]:
        W_out/W_in = exp( -E * C_bhp * V / (eta_p * L/D) )

    The prop form DOES need V, and the jet form does not -- exactly the reverse
    of cruise. Both follow from the dimensions of the two SFC definitions, and
    both are tested independently.
    """

    endurance: float
    label: str = "loiter"

    def __post_init__(self) -> None:
        """Validate the inherited fields, then the endurance."""
        super().__post_init__()
        if self.endurance < 0.0:
            raise MissionSpecificationError(
                f"Segment {self.label!r} has a negative endurance ({self.endurance} s)."
            )

    def weight_fraction(self, state: SizingContext) -> float:
        """Return W_out/W_in from the Breguet endurance equation."""
        if state.is_jet:
            exponent = -self.endurance * self.resolve_tsfc(state) / self.lift_to_drag
        else:
            exponent = (
                -self.endurance
                * self.resolve_bsfc(state)
                * self.resolve_speed(state)
                / (self.resolve_propeller_efficiency(state) * self.lift_to_drag)
            )
        return math.exp(exponent)


@dataclass(frozen=True, kw_only=True)
class Reserve(Loiter):
    """A hold flown as reserve rather than as part of the trip.

    Physically a loiter -- FAR reserves are specified as a hold time, typically
    30 or 45 minutes. Tagged separately so `MissionResult` can report trip fuel
    and reserve fuel apart, which is what a fuel-policy discussion needs.
    """

    label: str = "reserve"

    @property
    def is_reserve(self) -> bool:
        """Fuel burned here is reserve, not trip fuel."""
        return True


# --- non-fuel segments -------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class PayloadDrop(Segment):
    """Release stores. Weight falls with no fuel burned.

    This is the segment that stops a mission being a product of fractions, and
    it is why `Mission.evaluate` walks absolute weights. An ASW or strike
    profile that drops half its payload at the far end of the outbound leg sizes
    very differently from one that carries it home, and a pure-fraction model
    cannot express the difference at all.
    """

    weight: float
    label: str = "payload drop"

    def __post_init__(self) -> None:
        """Reject a negative drop."""
        if self.weight < 0.0:
            raise MissionSpecificationError(
                f"Segment {self.label!r} drops {self.weight} N. To ADD weight "
                "mid-mission, model it as a separate mission phase."
            )

    def weight_fraction(self, state: SizingContext) -> float:
        """Not meaningful for a drop: the ratio depends on the current weight.

        Raises
        ------
        MissionSpecificationError
            Always. Use `apply`, which is what `Mission.evaluate` calls.

        """
        raise MissionSpecificationError(
            f"Segment {self.label!r} removes an absolute weight, so it has no "
            "fixed weight fraction. Evaluate it through Mission.evaluate(), "
            "which walks absolute weights."
        )

    def apply(self, weight_in: float, state: SizingContext) -> SegmentOutcome:
        """Subtract the dropped weight, booking nothing as fuel."""
        if self.weight > weight_in:
            raise MissionSpecificationError(
                f"Segment {self.label!r} drops {self.weight:,.0f} N but the "
                f"aircraft weighs only {weight_in:,.0f} N at that point in the "
                "mission. Check the drop weight and the segment order."
            )
        return SegmentOutcome(
            weight_out=weight_in - self.weight,
            fuel_burned=0.0,
            payload_dropped=self.weight,
        )


# --- the mission -------------------------------------------------------------


@dataclass(frozen=True)
class SegmentRecord:
    """One row of the per-segment breakdown."""

    label: str
    weight_in: float
    weight_out: float
    fuel_burned: float
    payload_dropped: float
    is_reserve: bool

    @property
    def weight_fraction(self) -> float:
        """W_out/W_in actually realised over this segment."""
        return self.weight_out / self.weight_in


@dataclass(frozen=True)
class MissionResult:
    """The outcome of flying a mission at a particular takeoff weight."""

    takeoff_weight: float
    """W0 the mission was evaluated at, N."""

    final_weight: float
    """Weight at the end of the last segment, N."""

    segments: tuple[SegmentRecord, ...]
    """Per-segment breakdown, in flight order."""

    trip_fuel: float
    """Fuel burned by non-reserve segments, N."""

    reserve_fuel: float
    """Fuel burned by segments tagged as reserve, N."""

    payload_dropped: float
    """Total weight released mid-mission, N."""

    trapped_fuel_allowance: float
    """The multiplier applied to burned fuel to get `fuel_weight`."""

    @property
    def burned_fuel(self) -> float:
        """Trip plus reserve fuel, N. Excludes the trapped-fuel allowance."""
        return self.trip_fuel + self.reserve_fuel

    @property
    def fuel_weight(self) -> float:
        """Fuel that must be carried, N, including the trapped allowance."""
        return self.trapped_fuel_allowance * self.burned_fuel

    @property
    def fuel_fraction(self) -> float:
        """W_f/W_0, the quantity the sizing loop needs."""
        return self.fuel_weight / self.takeoff_weight

    @property
    def mission_weight_fraction(self) -> float:
        """W_x/W_0, the product of the segment fractions.

        For a mission with no payload drop this is `final_weight/takeoff_weight`
        and `fuel_fraction` reduces to the familiar 1.06*(1 - W_x/W_0). With a
        drop the two part company, and `fuel_fraction` is the one to trust.
        """
        product = 1.0
        for record in self.segments:
            product *= record.weight_fraction
        return product


@dataclass(frozen=True)
class Mission:
    """An ordered list of segments, flown from takeoff weight to landing.

    Attributes
    ----------
    segments:
        In flight order. Reorderable and editable by the caller; nothing here
        assumes a particular profile.
    trapped_fuel_allowance:
        Multiplier on burned fuel to cover trapped and unusable fuel. Defaults
        to `TRAPPED_FUEL_ALLOWANCE`.

    """

    segments: tuple[Segment, ...] = field(default_factory=tuple)
    trapped_fuel_allowance: float = TRAPPED_FUEL_ALLOWANCE

    def __post_init__(self) -> None:
        """Normalise the segment list and reject a nonsensical allowance."""
        object.__setattr__(self, "segments", tuple(self.segments))
        if self.trapped_fuel_allowance < 1.0:
            raise MissionSpecificationError(
                f"trapped_fuel_allowance is {self.trapped_fuel_allowance}, "
                "which is below 1.0. It is a multiplier on burned fuel and "
                "cannot be less than unity -- the aircraft must at minimum "
                "carry the fuel it burns."
            )

    def with_segments(self, segments: tuple[Segment, ...]) -> Mission:
        """Return a copy with a different segment list. The mission is immutable."""
        return replace(self, segments=tuple(segments))

    def evaluate(self, takeoff_weight: float, state: SizingContext) -> MissionResult:
        """Fly the mission at a given takeoff weight.

        Parameters
        ----------
        takeoff_weight:
            W0 in newtons.
        state:
            Aircraft-level parameters the segments fall back on.

        Returns
        -------
        MissionResult

        Raises
        ------
        MissionSpecificationError
            If the mission is empty, a segment is under-specified, or a segment
            returns a weight fraction outside (0, 1].

        """
        if not self.segments:
            raise MissionSpecificationError(
                "Mission has no segments. A mission needs at least one segment "
                "to burn fuel over."
            )
        if takeoff_weight <= 0.0:
            raise MissionSpecificationError(
                f"Takeoff weight is {takeoff_weight} N, which must be positive."
            )

        records: list[SegmentRecord] = []
        weight = takeoff_weight
        trip_fuel = 0.0
        reserve_fuel = 0.0
        dropped = 0.0

        for index, segment in enumerate(self.segments):
            outcome = segment.apply(weight, state)
            _check_outcome(segment, index, weight, outcome)

            records.append(
                SegmentRecord(
                    label=segment.label,
                    weight_in=weight,
                    weight_out=outcome.weight_out,
                    fuel_burned=outcome.fuel_burned,
                    payload_dropped=outcome.payload_dropped,
                    is_reserve=segment.is_reserve,
                )
            )
            if segment.is_reserve:
                reserve_fuel += outcome.fuel_burned
            else:
                trip_fuel += outcome.fuel_burned
            dropped += outcome.payload_dropped
            weight = outcome.weight_out

        return MissionResult(
            takeoff_weight=takeoff_weight,
            final_weight=weight,
            segments=tuple(records),
            trip_fuel=trip_fuel,
            reserve_fuel=reserve_fuel,
            payload_dropped=dropped,
            trapped_fuel_allowance=self.trapped_fuel_allowance,
        )


# --- internals ---------------------------------------------------------------


def _require(
    override: float | None,
    fallback: float | None,
    *,
    what: str,
    label: str,
) -> float:
    """Return the segment override, else the context default, else raise."""
    if override is not None:
        return override
    if fallback is not None:
        return fallback
    raise MissionSpecificationError(
        f"Segment {label!r} needs {what}. Set it on the segment, or set it on "
        "the SizingContext to apply to every segment that does not override it."
    )


def _check_outcome(
    segment: Segment,
    index: int,
    weight_in: float,
    outcome: SegmentOutcome,
) -> None:
    """Fail loudly on a physically impossible segment outcome (CLAUDE.md rule 5)."""
    if not math.isfinite(outcome.weight_out):
        raise MissionSpecificationError(
            f"Segment {index} ({segment.label!r}) produced a non-finite weight. "
            "Check its specific fuel consumption and L/D for zeros."
        )
    if outcome.weight_out <= 0.0:
        raise MissionSpecificationError(
            f"Segment {index} ({segment.label!r}) burns the aircraft down to "
            f"{outcome.weight_out:,.1f} N from {weight_in:,.1f} N. The segment "
            "is longer than the aircraft can fly, or its SFC or L/D is wrong."
        )
    if outcome.weight_out > weight_in:
        raise MissionSpecificationError(
            f"Segment {index} ({segment.label!r}) ends heavier than it started "
            f"({outcome.weight_out:,.1f} N from {weight_in:,.1f} N). Weight "
            "fractions must be in (0, 1]."
        )
