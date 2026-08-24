"""Constraint analysis: the T/W vs W/S matching diagram.

One class per constraint, each returning either a curve of thrust loading
against wing loading, or a vertical wing-loading limit. `feasible_region`
intersects them; `select_design_point` picks a point and names what is binding.

Units
-----
SI (CLAUDE.md rule 3). Weights are FORCES in newtons, so:
    wing loading W/S      Pa   (N/m^2)
    thrust loading T/W    -
    power loading W/P     s/m  (N/W)
    speeds                m/s
    distances             m
    angles                rad
Convert at the boundary with `core.units`: "lbf/ft2" for wing loading, "lbf/hp"
is deliberately absent -- power loading is exposed in SI only, because the
Imperial figure is quoted inconsistently across sources.

Everything is sea-level static
------------------------------
Every curve returns **sea-level static** T/W referenced to **takeoff weight
W0**, so all of them can be plotted on one axis and compared. Getting there
takes two corrections that are usually fudged:

1. **Weight fraction.** A cruise constraint applies at some fraction beta of W0.
   The wing loading at that condition is beta*(W0/S), and a thrust-to-weight
   there of (T/W)_cond corresponds to (T/W)_cond * beta at W0.

2. **Thrust lapse.** An engine at altitude and speed does not make its static
   sea-level thrust. The required installed thrust is the required thrust at
   the condition divided by the lapse.

So:  (T/W0)_SL-static = (T/W)_condition * beta / lapse

Label the plot axis "sea-level static T/W" and it is unambiguous.

Propeller aircraft
------------------
Props are sized on power, not thrust. Every constraint here also exposes
`power_loading`, converting through T = eta_p * P / V, and the resulting W/P
axis runs the OTHER WAY: a higher W/P means LESS installed power, so the
feasible region is *below* a power-loading curve where it is *above* a thrust
one. `feasible_region` handles the flip; do not try to plot both on one axis.

Empirical content
-----------------
Two constants in this module carry units and cannot be defaulted:

  * the takeoff parameter TOP, which has units of pressure
  * the landing field-length coefficient, which has units of length/pressure

Both come from charts and regressions, both are quoted in English units in the
literature, and both are therefore required arguments with no default. See
`core.database` and `tests/TODO_SOURCES.md`.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from core.aero import DragPolar
from core.atmosphere import AtmosphereState, atmosphere
from core.exceptions import WZeroError

__all__ = [
    "ConstraintError",
    "FlightCondition",
    "ThrustLapse",
    "JET_LAPSE_EXPONENT",
    "TURBOPROP_POWER_LAPSE_EXPONENT",
    "Constraint",
    "WingLoadingLimit",
    "LevelFlight",
    "RateOfClimb",
    "ServiceCeiling",
    "ClimbGradient",
    "SustainedTurn",
    "TakeoffDistance",
    "StallSpeed",
    "ApproachSpeed",
    "LandingFieldLength",
    "FeasibleRegion",
    "DesignPoint",
    "feasible_region",
    "select_design_point",
]


class ConstraintError(WZeroError):
    """A constraint is under-specified, or the feasible region is empty."""


JET_LAPSE_EXPONENT = 0.7
"""Thrust lapse exponent for a subsonic turbofan: T/T_SL ~ sigma^0.7.

Stated in the build spec. A rule of thumb, not a source value -- real lapse
depends on bypass ratio and Mach and is properly taken from an engine deck. It
is exposed as a parameter on `ThrustLapse` precisely so it can be swapped.
"""

TURBOPROP_POWER_LAPSE_EXPONENT = 1.0
"""Shaft-power lapse exponent for a turboprop: P/P_SL ~ sigma.

Stated in the build spec. Power falls roughly with density for a turboshaft.
"""

_MIN_SPEED = 1.0e-6
"""Below this the T = eta_p*P/V conversion blows up. Guarded, not clamped."""


@dataclass(frozen=True, kw_only=True)
class FlightCondition:
    """Where and how fast a constraint is evaluated, and at what weight.

    Attributes
    ----------
    altitude:
        Geopotential altitude, m.
    delta_isa:
        ISA temperature deviation, K. Hot-and-high takeoff cases live here.
    speed:
        True airspeed, m/s. Give this or `mach`, not both.
    mach:
        Mach number, resolved against the atmosphere at `altitude`.
    weight_fraction:
        beta = W/W0 at this point in the mission. 1.0 at takeoff; a cruise
        constraint is typically evaluated somewhere around 0.95 to 0.85, and
        which value is used moves the cruise curve directly.

    """

    altitude: float = 0.0
    delta_isa: float = 0.0
    speed: float | None = None
    mach: float | None = None
    weight_fraction: float = 1.0

    def __post_init__(self) -> None:
        """Reject a contradictory or impossible condition."""
        if self.speed is not None and self.mach is not None:
            raise ConstraintError(
                "FlightCondition specifies both speed and Mach number. Give "
                "one or the other."
            )
        if self.speed is not None and self.speed <= 0.0:
            raise ConstraintError(f"Speed is {self.speed} m/s, which must be positive.")
        if self.mach is not None and self.mach <= 0.0:
            raise ConstraintError(f"Mach is {self.mach}, which must be positive.")
        if not 0.0 < self.weight_fraction <= 1.0:
            raise ConstraintError(
                f"Weight fraction is {self.weight_fraction}, which must be in "
                "(0, 1]. It is W/W0 at the point in the mission where this "
                "constraint applies."
            )

    @property
    def atmosphere(self) -> AtmosphereState:
        """The atmosphere at this altitude and ISA deviation."""
        return atmosphere(self.altitude, delta_isa=self.delta_isa)

    @property
    def true_airspeed(self) -> float:
        """True airspeed, m/s.

        Raises
        ------
        ConstraintError
            If neither a speed nor a Mach number was given. Constraints that do
            not need a speed (a climb gradient, say) never call this.

        """
        if self.speed is not None:
            return self.speed
        if self.mach is not None:
            return self.mach * self.atmosphere.speed_of_sound
        raise ConstraintError(
            "This constraint needs a true airspeed. Set `speed` in m/s, or "
            "`mach`, on its FlightCondition."
        )

    @property
    def dynamic_pressure(self) -> float:
        """Q = 0.5*rho*V^2, Pa."""
        return 0.5 * self.atmosphere.density * self.true_airspeed**2

    @property
    def density_ratio(self) -> float:
        """Sigma = rho/1.225."""
        return self.atmosphere.density_ratio


@dataclass(frozen=True, kw_only=True)
class ThrustLapse:
    """How installed thrust (or shaft power) falls with density.

        T/T_SL = sigma ** exponent

    Attributes
    ----------
    exponent:
        `JET_LAPSE_EXPONENT` (0.7) for a subsonic turbofan,
        `TURBOPROP_POWER_LAPSE_EXPONENT` (1.0) for turboprop shaft power.
        Swappable because both are rules of thumb, not source values.

    """

    exponent: float = JET_LAPSE_EXPONENT

    def __call__(self, density_ratio: float) -> float:
        """Thrust (or power) available, as a fraction of the sea-level static value."""
        if density_ratio <= 0.0:
            raise ConstraintError(
                f"Density ratio is {density_ratio}, which must be positive."
            )
        return density_ratio**self.exponent


# --- the constraint protocol -------------------------------------------------


class Constraint(ABC):
    """A curve on the matching diagram: T/W required as a function of W/S.

    Subclasses implement `thrust_loading_at_condition`, which returns the
    required thrust at the flight condition divided by W0. The two conversions
    that get everything onto one axis -- weight fraction and thrust lapse --
    then happen once, here, rather than being re-derived (and mis-derived) per
    constraint.
    """

    name: str
    polar: DragPolar
    condition: FlightCondition
    lapse: ThrustLapse

    @abstractmethod
    def thrust_loading_at_condition(self, wing_loading: Any) -> Any:
        """Required thrust at the flight condition, divided by W0.

        Parameters
        ----------
        wing_loading:
            W0/S in Pa. Scalar or array.

        Returns
        -------
        Required T/W0 at the condition, i.e. (T/W)_condition * beta.

        """

    def thrust_loading(self, wing_loading: Any) -> Any:
        """Sea-level static T/W at W0 required to satisfy this constraint.

        Parameters
        ----------
        wing_loading:
            W0/S in Pa. Scalar or array.

        """
        lapse = self.lapse(self.condition.density_ratio)
        return self.thrust_loading_at_condition(wing_loading) / lapse

    def power_loading(
        self,
        wing_loading: Any,
        propeller_efficiency: float,
        power_lapse: ThrustLapse | None = None,
    ) -> Any:
        """Sea-level static W/P at W0 allowed by this constraint, in N/W.

        From T = eta_p * P / V:

            P_required = T_required * V / eta_p
            W0/P_SL    = lapse_power * eta_p / (V * (T_required/W0))

        Note the sense: a LARGER W/P means LESS installed power, so a
        power-loading curve is an upper bound where the corresponding thrust
        curve is a lower bound. `feasible_region` accounts for that.
        """
        if not 0.0 < propeller_efficiency <= 1.0:
            raise ConstraintError(
                f"Propeller efficiency is {propeller_efficiency}, which must be "
                "in (0, 1]."
            )
        speed = self.condition.true_airspeed
        if speed < _MIN_SPEED:
            raise ConstraintError(
                f"Constraint {self.name!r} has a true airspeed of {speed} m/s. "
                "The thrust-to-power conversion T = eta_p*P/V is singular at "
                "zero speed, so a static condition cannot be expressed as a "
                "power loading this way."
            )
        lapse = (power_lapse or ThrustLapse(exponent=TURBOPROP_POWER_LAPSE_EXPONENT))(
            self.condition.density_ratio
        )
        required = np.asarray(
            self.thrust_loading_at_condition(wing_loading), dtype=float
        )
        if np.any(required <= 0.0):
            raise ConstraintError(
                f"Constraint {self.name!r} requires non-positive thrust, which "
                "cannot be expressed as a power loading. This usually means the "
                "wing loading range extends below where the constraint applies."
            )
        return lapse * propeller_efficiency / (speed * required)


class WingLoadingLimit(ABC):
    """A vertical line on the matching diagram: a bound on W/S.

    `sense` is "upper" for a limit the design must stay below (stall, landing)
    and "lower" for one it must stay above.
    """

    name: str
    sense: str = "upper"

    @abstractmethod
    def wing_loading_limit(self) -> float:
        """The bounding W0/S, in Pa."""


# --- curve constraints -------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class LevelFlight(Constraint):
    """Steady level flight at a given speed and altitude: cruise, or max speed.

        (T/W)_cond = q*C_D0/(W/S) + K*(W/S)/q

    with W/S evaluated at the condition. This is the constraint that sets
    installed thrust for a transport, and the one most sensitive to the weight
    fraction it is evaluated at.
    """

    polar: DragPolar
    condition: FlightCondition
    lapse: ThrustLapse = field(default_factory=ThrustLapse)
    name: str = "cruise"

    def thrust_loading_at_condition(self, wing_loading: Any) -> Any:
        """Required T/W0 at the condition."""
        ws0 = np.asarray(wing_loading, dtype=float)
        beta = self.condition.weight_fraction
        q = self.condition.dynamic_pressure
        ws = beta * ws0
        tw_condition = q * self.polar.cd0 / ws + self.polar.k * ws / q
        return tw_condition * beta


@dataclass(frozen=True, kw_only=True)
class RateOfClimb(Constraint):
    """Climb at a specified rate.

        (T/W)_cond = ROC/V + q*C_D0/(W/S) + K*(W/S)/q

    The ROC/V term is the excess power needed to gain height; the rest is the
    drag of level flight at the same condition. Small-angle: lift is taken as
    weight, which is good to under 1% for climb angles below about 8 degrees.
    """

    polar: DragPolar
    condition: FlightCondition
    rate_of_climb: float
    lapse: ThrustLapse = field(default_factory=ThrustLapse)
    name: str = "rate of climb"

    def __post_init__(self) -> None:
        """Reject a negative climb rate."""
        if self.rate_of_climb < 0.0:
            raise ConstraintError(
                f"Constraint {self.name!r} has a rate of climb of "
                f"{self.rate_of_climb} m/s. To model a descent, use a level "
                "flight constraint -- a negative excess power requirement is "
                "not a constraint on installed thrust."
            )

    def thrust_loading_at_condition(self, wing_loading: Any) -> Any:
        """Required T/W0 at the condition."""
        ws0 = np.asarray(wing_loading, dtype=float)
        beta = self.condition.weight_fraction
        q = self.condition.dynamic_pressure
        speed = self.condition.true_airspeed
        ws = beta * ws0
        tw_condition = (
            self.rate_of_climb / speed + q * self.polar.cd0 / ws + self.polar.k * ws / q
        )
        return tw_condition * beta


@dataclass(frozen=True, kw_only=True)
class ServiceCeiling(RateOfClimb):
    """Service ceiling: the altitude at which climb rate falls to a small value.

    Physically identical to `RateOfClimb`; it is a separate class so the
    binding-constraint report reads correctly, and so the conventional 0.5 m/s
    (100 ft/min) residual climb rate is the default rather than something the
    caller has to remember.
    """

    rate_of_climb: float = 0.5
    name: str = "service ceiling"


@dataclass(frozen=True, kw_only=True)
class ClimbGradient(Constraint):
    """A climb gradient requirement, typically one-engine-inoperative.

        (T/W)_cond = (N/(N-1)) * (G + 1/(L/D))

    The N/(N-1) factor scales the surviving engines up to cover the failed one.
    G is the required gradient (climb angle, small-angle, so height gained over
    distance flown). 1/(L/D) is the drag the thrust must also overcome.

    Independent of wing loading, so this plots as a horizontal line -- which is
    exactly why it so often ends up binding a twin at low W/S.

    The FAR 25.111/25.121 segments each specify a gradient, a configuration and
    a speed. Model each as its own instance with its own `polar`: gear and flap
    drag is the whole point of those cases, and a clean-configuration polar will
    make an OEI segment look satisfiable when it is not.
    """

    polar: DragPolar
    condition: FlightCondition
    gradient: float
    engine_count: int
    lift_to_drag: float | None = None
    lapse: ThrustLapse = field(default_factory=ThrustLapse)
    name: str = "climb gradient (OEI)"

    def __post_init__(self) -> None:
        """Reject an engine count or gradient that cannot be modelled."""
        if self.engine_count < 2:
            raise ConstraintError(
                f"Constraint {self.name!r} has {self.engine_count} engines. The "
                "N/(N-1) one-engine-inoperative factor is undefined for a "
                "single-engine aircraft, which has no OEI climb requirement to "
                "meet -- it has a forced landing."
            )
        if self.gradient < 0.0:
            raise ConstraintError(
                f"Constraint {self.name!r} has a negative climb gradient "
                f"({self.gradient}). FAR 25.121 does allow a negative gradient "
                "for one segment; if that is what you mean, model it as a "
                "level-flight constraint instead, since it puts no lower bound "
                "on thrust."
            )
        if self.lift_to_drag is not None and self.lift_to_drag <= 0.0:
            raise ConstraintError(
                f"Constraint {self.name!r} has L/D = {self.lift_to_drag}, which "
                "must be positive."
            )

    @property
    def effective_lift_to_drag(self) -> float:
        """L/D used, defaulting to the maximum for the configuration polar.

        The closed form in the build spec, ``2*sqrt(C_D0/(pi*AR*e))``, is
        exactly ``1/(L/D)_max`` -- it assumes the segment is flown at best L/D.
        Real FAR segments are flown at a specified speed in a specified
        configuration and are usually worse than that, so an explicit value can
        be supplied.
        """
        return (
            self.lift_to_drag
            if self.lift_to_drag is not None
            else self.polar.lift_to_drag_max
        )

    def thrust_loading_at_condition(self, wing_loading: Any) -> Any:
        """Required T/W0 at the condition. Independent of wing loading."""
        ws0 = np.asarray(wing_loading, dtype=float)
        beta = self.condition.weight_fraction
        engine_out_factor = self.engine_count / (self.engine_count - 1)
        tw_condition = engine_out_factor * (
            self.gradient + 1.0 / self.effective_lift_to_drag
        )
        return np.full_like(ws0, tw_condition * beta)


@dataclass(frozen=True, kw_only=True)
class SustainedTurn(Constraint):
    """A sustained (thrust-limited) turn at a given load factor.

        (T/W)_cond = q*C_D0/(W/S) + K*n^2*(W/S)/q

    with n = 1/cos(bank). The n^2 on the induced term is the whole story: a
    sustained turn punishes high wing loading far harder than level flight does,
    which is why fighters carry low wing loading and transports do not.
    """

    polar: DragPolar
    condition: FlightCondition
    load_factor: float | None = None
    bank_angle: float | None = None
    lapse: ThrustLapse = field(default_factory=ThrustLapse)
    name: str = "sustained turn"

    def __post_init__(self) -> None:
        """Resolve and validate the load factor."""
        if (self.load_factor is None) == (self.bank_angle is None):
            raise ConstraintError(
                f"Constraint {self.name!r} needs exactly one of `load_factor` "
                "or `bank_angle` (in radians)."
            )
        if self.bank_angle is not None and not 0.0 <= self.bank_angle < math.pi / 2:
            raise ConstraintError(
                f"Constraint {self.name!r} has a bank angle of "
                f"{math.degrees(self.bank_angle):.1f} degrees, which must be in "
                "[0, 90). Angles are in RADIANS; use math.radians()."
            )
        if self.load_factor is not None and self.load_factor < 1.0:
            raise ConstraintError(
                f"Constraint {self.name!r} has a load factor of "
                f"{self.load_factor}, which must be at least 1. A sustained "
                "level turn cannot be flown below 1 g."
            )

    @property
    def effective_load_factor(self) -> float:
        """n, from the load factor or the bank angle: n = 1/cos(phi)."""
        if self.load_factor is not None:
            return self.load_factor
        assert self.bank_angle is not None  # narrowed by __post_init__
        return 1.0 / math.cos(self.bank_angle)

    def thrust_loading_at_condition(self, wing_loading: Any) -> Any:
        """Required T/W0 at the condition."""
        ws0 = np.asarray(wing_loading, dtype=float)
        beta = self.condition.weight_fraction
        q = self.condition.dynamic_pressure
        n = self.effective_load_factor
        ws = beta * ws0
        tw_condition = q * self.polar.cd0 / ws + self.polar.k * n**2 * ws / q
        return tw_condition * beta


@dataclass(frozen=True, kw_only=True)
class TakeoffDistance(Constraint):
    """Takeoff field length, via the takeoff parameter.

        T/W = (W/S) / (sigma * C_L,TO * TOP)

    TOP is read off a balanced-field-length chart for the required field length.

    Two things to be careful about, both of which this class handles explicitly:

    * **TOP carries units.** It has the dimensions of a wing loading. The
      literature quotes it in lb/ft^2; this class wants Pa. Convert with
      ``core.units.to_si(value, "lbf/ft2")`` rather than by hand.
    * **No lapse is applied on top.** The sigma in the denominator already puts
      this in sea-level static terms, so `thrust_loading` returns the expression
      above unchanged. Applying a lapse as well would double-count density.
    """

    polar: DragPolar
    condition: FlightCondition
    takeoff_parameter: float
    lift_coefficient_takeoff: float
    lapse: ThrustLapse = field(default_factory=ThrustLapse)
    name: str = "takeoff distance"

    def __post_init__(self) -> None:
        """Reject a non-positive TOP or takeoff C_L."""
        if self.takeoff_parameter <= 0.0:
            raise ConstraintError(
                f"Constraint {self.name!r} has TOP = {self.takeoff_parameter}, "
                "which must be positive. TOP has units of WING LOADING and is "
                "expected in Pa here; the literature quotes it in lb/ft^2, so "
                'convert with core.units.to_si(value, "lbf/ft2").'
            )
        if self.lift_coefficient_takeoff <= 0.0:
            raise ConstraintError(
                f"Constraint {self.name!r} has C_L,TO = "
                f"{self.lift_coefficient_takeoff}, which must be positive."
            )

    def thrust_loading(self, wing_loading: Any) -> Any:
        """Sea-level static T/W required. The TOP form is already SL-static."""
        ws0 = np.asarray(wing_loading, dtype=float)
        beta = self.condition.weight_fraction
        return (beta * ws0) / (
            self.condition.density_ratio
            * self.lift_coefficient_takeoff
            * self.takeoff_parameter
        )

    def thrust_loading_at_condition(self, wing_loading: Any) -> Any:
        """Reconstructed for the power-loading conversion.

        `thrust_loading` is the primitive for this constraint, so this undoes
        the lapse rather than the other way round -- keeping the base-class
        `power_loading` correct without special-casing it.
        """
        lapse = self.lapse(self.condition.density_ratio)
        return self.thrust_loading(wing_loading) * lapse


# --- wing-loading limits -----------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class StallSpeed(WingLoadingLimit):
    """Maximum wing loading set by a stall speed.

        W/S = 0.5 * rho * V_stall^2 * C_Lmax

    evaluated at the stall condition and scaled to W0 by the weight fraction.
    """

    condition: FlightCondition
    stall_speed: float
    lift_coefficient_max: float
    name: str = "stall speed"
    sense: str = "upper"

    def __post_init__(self) -> None:
        """Reject a non-positive stall speed or C_Lmax."""
        if self.stall_speed <= 0.0:
            raise ConstraintError(
                f"Limit {self.name!r} has a stall speed of {self.stall_speed} "
                "m/s, which must be positive."
            )
        if self.lift_coefficient_max <= 0.0:
            raise ConstraintError(
                f"Limit {self.name!r} has C_Lmax = {self.lift_coefficient_max}, "
                "which must be positive."
            )

    def wing_loading_limit(self) -> float:
        """The bounding W0/S, in Pa."""
        density = self.condition.atmosphere.density
        ws_at_condition = (
            0.5 * density * self.stall_speed**2 * self.lift_coefficient_max
        )
        return ws_at_condition / self.condition.weight_fraction


@dataclass(frozen=True, kw_only=True)
class ApproachSpeed(StallSpeed):
    """Maximum wing loading set by an approach speed.

    Approach speed is flown at a margin above stall -- 1.3 V_s under FAR 25,
    1.3 V_s0 under FAR 23. The margin is a required argument rather than a
    default so the applicable rule is an explicit choice.
    """

    approach_speed: float
    stall_margin: float = 1.3
    stall_speed: float = 0.0  # derived in __post_init__ from the two above
    name: str = "approach speed"

    def __post_init__(self) -> None:
        """Derive the stall speed from the approach speed and margin."""
        if self.approach_speed <= 0.0:
            raise ConstraintError(
                f"Limit {self.name!r} has an approach speed of "
                f"{self.approach_speed} m/s, which must be positive."
            )
        if self.stall_margin < 1.0:
            raise ConstraintError(
                f"Limit {self.name!r} has a stall margin of {self.stall_margin}, "
                "which must be at least 1. It is the ratio of approach speed to "
                "stall speed -- 1.3 under FAR 25."
            )
        object.__setattr__(self, "stall_speed", self.approach_speed / self.stall_margin)
        super().__post_init__()


@dataclass(frozen=True, kw_only=True)
class LandingFieldLength(WingLoadingLimit):
    """Maximum wing loading set by a landing field length.

        s_landing = k_L * (W/S) / (sigma * C_Lmax) + s_approach

    rearranged for the limiting wing loading, evaluated at landing weight and
    scaled to W0.

    `landing_coefficient` (k_L) carries units of length per unit pressure and is
    quoted in the literature in ft/(lb/ft^2). Required, with no default, for the
    same reason the empty-weight coefficient records its unit: applying an
    English-fitted value to SI is a silent factor-of-93 error. Convert with
    ``core.units``:

        k_L_si = to_si(k_L_english, "ft") / to_si(1.0, "lbf/ft2")
    """

    condition: FlightCondition
    landing_field_length: float
    landing_coefficient: float
    lift_coefficient_max: float
    approach_distance: float = 0.0
    name: str = "landing field length"
    sense: str = "upper"

    def __post_init__(self) -> None:
        """Reject inputs that cannot produce a positive limit."""
        for label, value in (
            ("landing field length", self.landing_field_length),
            ("landing coefficient", self.landing_coefficient),
            ("C_Lmax", self.lift_coefficient_max),
        ):
            if value <= 0.0:
                raise ConstraintError(
                    f"Limit {self.name!r} has {label} = {value}, which must be "
                    "positive."
                )
        if self.approach_distance < 0.0:
            raise ConstraintError(
                f"Limit {self.name!r} has a negative approach distance "
                f"({self.approach_distance} m)."
            )
        if self.approach_distance >= self.landing_field_length:
            raise ConstraintError(
                f"Limit {self.name!r} has an approach distance of "
                f"{self.approach_distance:,.0f} m inside a field length of "
                f"{self.landing_field_length:,.0f} m, leaving no distance to "
                "stop in."
            )

    def wing_loading_limit(self) -> float:
        """The bounding W0/S, in Pa."""
        usable = self.landing_field_length - self.approach_distance
        ws_at_landing = (
            usable
            * self.condition.density_ratio
            * self.lift_coefficient_max
            / self.landing_coefficient
        )
        return ws_at_landing / self.condition.weight_fraction


# --- assembling the diagram --------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class FeasibleRegion:
    """The intersection of every constraint, sampled over a wing-loading range.

    Attributes
    ----------
    wing_loadings:
        The W0/S values sampled, Pa.
    boundary:
        The binding thrust loading at each W/S: the maximum over all curve
        constraints. For a prop diagram this is a power loading and the sense
        is reversed -- see `is_power_loading`.
    feasible:
        Boolean mask: which sampled W/S values are inside the vertical limits.
    binding:
        Name of the constraint setting `boundary` at each W/S.
    lower_wing_loading, upper_wing_loading:
        The vertical bounds, Pa.
    limiting_lower, limiting_upper:
        Which limit set each bound, or None.
    is_power_loading:
        True for a prop diagram, where the feasible side of `boundary` is below
        rather than above.

    """

    wing_loadings: np.ndarray
    boundary: np.ndarray
    feasible: np.ndarray
    binding: tuple[str, ...]
    lower_wing_loading: float
    upper_wing_loading: float
    limiting_lower: str | None
    limiting_upper: str | None
    is_power_loading: bool = False

    @property
    def is_empty(self) -> bool:
        """True if no sampled wing loading satisfies every limit."""
        return not bool(np.any(self.feasible))


@dataclass(frozen=True, kw_only=True)
class DesignPoint:
    """A selected point on the matching diagram."""

    wing_loading: float
    """W0/S, Pa."""

    thrust_loading: float
    """Sea-level static T/W at W0, or W/P in N/W for a prop diagram."""

    binding_constraints: tuple[str, ...]
    """Every constraint active at this point, within the reporting tolerance."""

    strategy: str
    """How the point was chosen."""

    is_power_loading: bool = False
    """True if `thrust_loading` is really a power loading."""


def feasible_region(
    constraints: list[Constraint],
    wing_loadings: Any,
    limits: list[WingLoadingLimit] | None = None,
    *,
    propeller_efficiency: float | None = None,
    power_lapse: ThrustLapse | None = None,
) -> FeasibleRegion:
    """Intersect the constraints over a range of wing loadings.

    Parameters
    ----------
    constraints:
        Curve constraints. At least one is required.
    wing_loadings:
        W0/S values to sample, Pa. Array-like, increasing.
    limits:
        Vertical wing-loading limits.
    propeller_efficiency:
        Supply this to build a POWER-loading diagram instead of a thrust one.
        The sense of the boundary flips: feasible is below, not above.
    power_lapse:
        Shaft-power lapse for the prop case. Defaults to sigma^1.0.

    Returns
    -------
    FeasibleRegion

    """
    if not constraints:
        raise ConstraintError(
            "feasible_region needs at least one curve constraint. Vertical "
            "limits alone bound W/S but say nothing about installed thrust."
        )

    ws = np.asarray(wing_loadings, dtype=float)
    if ws.ndim != 1 or ws.size == 0:
        raise ConstraintError(
            "wing_loadings must be a non-empty one-dimensional array of W0/S "
            "values in Pa."
        )
    if np.any(ws <= 0.0):
        raise ConstraintError("Wing loadings must all be positive.")

    is_power = propeller_efficiency is not None
    if is_power:
        assert propeller_efficiency is not None
        curves = np.vstack(
            [
                np.broadcast_to(
                    np.asarray(
                        c.power_loading(ws, propeller_efficiency, power_lapse),
                        dtype=float,
                    ),
                    ws.shape,
                )
                for c in constraints
            ]
        )
        # A larger W/P means less installed power, so the binding constraint is
        # the one demanding the SMALLEST allowable W/P.
        chosen = np.argmin(curves, axis=0)
        boundary = np.min(curves, axis=0)
    else:
        curves = np.vstack(
            [
                np.broadcast_to(np.asarray(c.thrust_loading(ws), dtype=float), ws.shape)
                for c in constraints
            ]
        )
        chosen = np.argmax(curves, axis=0)
        boundary = np.max(curves, axis=0)

    if not np.all(np.isfinite(boundary)):
        raise ConstraintError(
            "A constraint produced a non-finite value over the requested wing "
            "loading range. Check for a zero dynamic pressure or a zero C_D0."
        )

    lower = 0.0
    upper = math.inf
    limiting_lower: str | None = None
    limiting_upper: str | None = None

    for limit in limits or []:
        value = limit.wing_loading_limit()
        if limit.sense == "upper":
            if value < upper:
                upper, limiting_upper = value, limit.name
        elif limit.sense == "lower":
            if value > lower:
                lower, limiting_lower = value, limit.name
        else:
            raise ConstraintError(
                f"Limit {limit.name!r} has sense {limit.sense!r}; expected "
                '"upper" or "lower".'
            )

    if upper < lower:
        raise ConstraintError(
            f"The wing loading limits are contradictory: {limiting_lower!r} "
            f"requires at least {lower:,.0f} Pa while {limiting_upper!r} allows "
            f"at most {upper:,.0f} Pa. No wing satisfies both."
        )

    feasible = (ws >= lower) & (ws <= upper)

    return FeasibleRegion(
        wing_loadings=ws,
        boundary=boundary,
        feasible=feasible,
        binding=tuple(constraints[i].name for i in chosen),
        lower_wing_loading=lower,
        upper_wing_loading=upper,
        limiting_lower=limiting_lower,
        limiting_upper=limiting_upper,
        is_power_loading=is_power,
    )


def select_design_point(
    region: FeasibleRegion,
    *,
    strategy: str = "min_thrust",
    binding_tolerance: float = 1.0e-3,
) -> DesignPoint:
    """Choose a design point inside the feasible region.

    Parameters
    ----------
    region:
        From `feasible_region`.
    strategy:
        ``"min_thrust"`` (default) minimises installed thrust, breaking ties
        towards the largest wing loading -- the smallest wing that still meets
        the thrust minimum. This is the build spec's "min T/W at max W/S".

        ``"max_wing_loading"`` takes the largest feasible wing loading
        regardless of thrust: the smallest wing, and often the lighter aircraft
        even though it needs more thrust. Worth comparing against the default,
        because which one wins depends on whether wing weight or engine weight
        dominates the class -- and that is a judgement the tool should surface
        rather than make silently.

        For a power-loading diagram, ``"min_thrust"`` maximises W/P, which is
        the same physical choice: least installed power.
    binding_tolerance:
        Relative tolerance for reporting a constraint as binding at the chosen
        point. Several constraints meeting within 0.1% is the normal, and
        interesting, case.

    Returns
    -------
    DesignPoint

    """
    if region.is_empty:
        raise ConstraintError(
            "The feasible region is empty: no sampled wing loading satisfies "
            f"every limit. Allowed range is {region.lower_wing_loading:,.0f} to "
            f"{region.upper_wing_loading:,.0f} Pa "
            f"(set by {region.limiting_lower!r} and {region.limiting_upper!r}), "
            f"but the sampled range is {region.wing_loadings.min():,.0f} to "
            f"{region.wing_loadings.max():,.0f} Pa. Widen the sampling range, "
            "or relax a limit."
        )

    indices = np.flatnonzero(region.feasible)
    values = region.boundary[indices]

    if strategy == "min_thrust":
        # For a power diagram, "least installed power" is the LARGEST W/P.
        best = np.max(values) if region.is_power_loading else np.min(values)
        tied = indices[np.isclose(values, best, rtol=binding_tolerance)]
        index = int(tied[-1])  # tie-break towards the largest wing loading
    elif strategy == "max_wing_loading":
        index = int(indices[-1])
    else:
        raise ConstraintError(
            f"Unknown design point strategy {strategy!r}. Use 'min_thrust' or "
            "'max_wing_loading'."
        )

    chosen_value = float(region.boundary[index])
    binding = _binding_at(region, index, binding_tolerance)

    return DesignPoint(
        wing_loading=float(region.wing_loadings[index]),
        thrust_loading=chosen_value,
        binding_constraints=binding,
        strategy=strategy,
        is_power_loading=region.is_power_loading,
    )


def _binding_at(
    region: FeasibleRegion, index: int, tolerance: float
) -> tuple[str, ...]:
    """Names of the constraints active at a sampled index.

    Includes the vertical limit when the point sits on it, because "the design
    point is on the landing limit" is exactly the kind of thing that should be
    reported rather than left to be read off a plot.
    """
    names = [region.binding[index]]
    ws = float(region.wing_loadings[index])

    if region.limiting_upper is not None and math.isclose(
        ws, region.upper_wing_loading, rel_tol=tolerance
    ):
        names.append(region.limiting_upper)
    if region.limiting_lower is not None and math.isclose(
        ws, region.lower_wing_loading, rel_tol=tolerance
    ):
        names.append(region.limiting_lower)

    return tuple(dict.fromkeys(names))
