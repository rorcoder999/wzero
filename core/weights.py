"""Takeoff gross weight convergence -- the W0 the whole suite is named for.

The classic fixed-point iteration:

    W0 = (W_crew + W_payload) / (1 - W_f/W_0 - W_e/W_0)
    W_e/W_0 = a * W0^C * K_vs

`W_f/W_0` comes from `core.mission`; `a` and `C` come from a regression table in
`core.database`. This module owns the loop, the convergence criteria, and the
guards.

Units
-----
SI (CLAUDE.md rule 3). Weights are FORCES in newtons throughout.

The one exception, and it is a real one: the empty-weight correlation is
dimensionally inhomogeneous. `W0^C` with a fractional C means `a` carries units,
and its numerical value depends on whether W0 is in pounds or newtons. There is
no way to make that unit-agnostic, so `EmptyWeightCorrelation` records which
unit its `a` was fitted in and converts internally through `core.units`. That is
a deliberate, documented, single-point exception to "conversion happens only at
the boundary" -- the alternative is silently applying a pounds-fitted
coefficient to a value in newtons, which is a factor of 4.45^C error.

Why the loop needs the mission, not just a fuel fraction
--------------------------------------------------------
`Mission.evaluate` takes a takeoff weight, because a payload drop changes weight
by an absolute amount rather than a fraction. So the fuel fraction is re-derived
each pass. For a drop-free mission it comes out identical every time and costs
nothing; for a mission with a drop it is the only correct way to do it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from core.exceptions import ConvergenceError, DesignInfeasibleError
from core.mission import Mission, MissionResult, SizingContext
from core.units import convert
from core.validity import Severity, ValidityWarning, WarningCollector, range_check

__all__ = [
    "EmptyWeightCorrelation",
    "WeightResult",
    "converge_takeoff_weight",
    "K_VARIABLE_SWEEP",
    "K_FIXED_SWEEP",
    "COMPOSITE_STRUCTURE_FACTOR",
    "DEFAULT_TOLERANCE",
    "DEFAULT_MAX_ITERATIONS",
]


K_FIXED_SWEEP = 1.0
"""K_vs for a fixed-geometry wing. Raymer, Aircraft Design, Eq. 3.9 discussion."""

K_VARIABLE_SWEEP = 1.04
"""K_vs for a variable-sweep wing: 4% heavier structure for the pivot and carry-through.

Raymer, Aircraft Design, Eq. 3.9 discussion.
"""

COMPOSITE_STRUCTURE_FACTOR = 0.95
"""Multiplier on the empty-weight fraction for a composite primary structure.

Raymer, Aircraft Design, Ch. 3. Applied on top of K_vs. Conservative: it is a
conceptual-stage allowance, not a structural result, and the correlation it
modifies was fitted almost entirely to metal aircraft -- so a composite design
carries a validity warning as well as this factor.
"""

DEFAULT_TOLERANCE = 0.005
"""Convergence tolerance on relative change in W0. 0.5%, per the build spec.

Tighter than the accuracy of the correlations by a wide margin, which is the
point: the iteration should not be what limits the answer.
"""

DEFAULT_MAX_ITERATIONS = 100
"""Iteration cap before `ConvergenceError`. The loop normally takes 5 to 15."""

_MAX_PLAUSIBLE_W0 = 1.0e10
"""Sanity ceiling, N. About 1e9 kg -- a thousand times the heaviest aircraft flown.

Anything past this is a runaway, not a design.
"""

_PLAUSIBLE_EMPTY_FRACTION = (0.15, 0.90)
"""Band of We/W0 seen across real aircraft, from sailplanes to heavy transports.

Outside it, the correlation is being asked something it cannot answer. Used only
to raise a warning, never to clamp a value.
"""


@dataclass(frozen=True)
class EmptyWeightCorrelation:
    """The empty-weight fraction regression, We/W0 = a * W0^C * K_vs * f_material.

    Attributes
    ----------
    a:
        Regression coefficient. CARRIES UNITS -- see `reference_unit`.
    c:
        Regression exponent, dimensionless. Negative for every real class:
        bigger aircraft are structurally more efficient.
    reference_unit:
        The unit W0 must be expressed in for this `a` to be correct, as a
        `core.units` force unit name -- "lbf" for a table fitted in pounds,
        "N" for one fitted in newtons. There is no default: guessing this is
        precisely the error the field exists to prevent.
    k_vs:
        Variable-sweep factor. `K_FIXED_SWEEP` or `K_VARIABLE_SWEEP`.
    material_factor:
        Structural material allowance, e.g. `COMPOSITE_STRUCTURE_FACTOR`.
    valid_w0_range:
        ``(low, high)`` in newtons, the span of W0 the regression was fitted
        over. ``None`` means the range is not known, which produces no warning
        -- not knowing a bound is not evidence of being inside it.
    source:
        Table, edition and page (CLAUDE.md rule 2).
    label:
        Human-readable class name, used in messages.

    """

    a: float
    c: float
    reference_unit: str
    k_vs: float = K_FIXED_SWEEP
    material_factor: float = 1.0
    valid_w0_range: tuple[float, float] | None = None
    source: str = ""
    label: str = "unnamed class"

    def fraction(self, takeoff_weight: float) -> float:
        """Empty weight fraction We/W0 at a given W0 [N].

        Parameters
        ----------
        takeoff_weight:
            W0 in newtons. Converted internally to `reference_unit` before the
            power law is applied -- see the module docstring for why that
            conversion lives here rather than at the boundary.

        Returns
        -------
        float
            We/W0, dimensionless.

        """
        if takeoff_weight <= 0.0:
            raise DesignInfeasibleError(
                f"Empty weight fraction requested at W0 = {takeoff_weight} N. "
                "W0 must be positive."
            )
        w0_in_fitted_units = convert(takeoff_weight, "N", self.reference_unit)
        return self.a * w0_in_fitted_units**self.c * self.k_vs * self.material_factor

    def warnings_for(self, takeoff_weight: float) -> list[ValidityWarning]:
        """Validity warnings raised by evaluating this correlation at W0 [N]."""
        found: list[ValidityWarning] = []

        out_of_range = range_check(
            takeoff_weight,
            self.valid_w0_range,
            code="w0_outside_class_range",
            quantity=f"W0 for the {self.label} class",
            units="N",
            source=self.source,
        )
        if out_of_range is not None:
            found.append(out_of_range)

        fraction = self.fraction(takeoff_weight)
        low, high = _PLAUSIBLE_EMPTY_FRACTION
        if not low <= fraction <= high:
            found.append(
                ValidityWarning(
                    code="empty_weight_fraction_implausible",
                    message=(
                        f"Empty weight fraction came out at {fraction:.3f}, "
                        f"outside the {low:.2f}-{high:.2f} band spanned by real "
                        "aircraft. Check the class coefficients and the units "
                        f"of `a` (this correlation expects W0 in "
                        f"{self.reference_unit})."
                    ),
                    severity=Severity.SEVERE,
                    source=self.source,
                )
            )

        if self.material_factor != 1.0:
            found.append(
                ValidityWarning(
                    code="material_factor_applied",
                    message=(
                        f"A material factor of {self.material_factor} has been "
                        "applied. The underlying regression was fitted almost "
                        "entirely to metal aircraft, so this is an allowance "
                        "rather than a result."
                    ),
                    severity=Severity.INFO,
                    source=self.source,
                )
            )

        return found


@dataclass(frozen=True)
class WeightResult:
    """A converged (or reported-failed) sizing result."""

    takeoff_weight: float
    """W0, N."""

    empty_weight: float
    """We, N."""

    fuel_weight: float
    """Wf, N, including the trapped-fuel allowance."""

    fixed_weight: float
    """W_crew + W_payload, N -- the part that does not scale with W0."""

    empty_weight_fraction: float
    """We/W0."""

    fuel_weight_fraction: float
    """Wf/W0."""

    iterations: int
    """Fixed-point iterations taken to reach the tolerance."""

    history: tuple[float, ...]
    """Every W0 iterate, in order, starting from the initial guess."""

    mission: MissionResult
    """The mission as flown at the converged W0."""

    warnings: tuple[ValidityWarning, ...]
    """Validity warnings, for the UI panel."""

    tolerance: float
    """The convergence tolerance this result was produced at.

    Recorded because it sets how exactly the weight budget closes -- see
    `closure_residual`. A result is only as self-consistent as the loop that
    produced it, and the UI should not imply otherwise.
    """

    @property
    def payload_and_crew_fraction(self) -> float:
        """(W_crew + W_payload)/W0. The three fractions sum to 1."""
        return self.fixed_weight / self.takeoff_weight

    @property
    def closure_residual(self) -> float:
        """How far the three weight fractions are from summing to 1.

        Zero only in the limit. The loop stops when W0 stops moving by more than
        `tolerance`, and at that point the fractions are re-evaluated at the
        final W0 while W0 itself was computed from the previous iterate -- so
        the budget closes to within roughly the convergence tolerance, not to
        machine precision.

        Worth surfacing rather than hiding: it is the honest measure of how
        converged an answer is, and it is what to watch if the loop ever turns
        stiff (a high fuel fraction does exactly that).
        """
        total = (
            self.empty_weight_fraction
            + self.fuel_weight_fraction
            + self.payload_and_crew_fraction
        )
        return abs(total - 1.0)

    def check_closure(self, tolerance: float | None = None) -> bool:
        """True if the three weight fractions sum to 1 within `tolerance`.

        Parameters
        ----------
        tolerance:
            Defaults to the convergence tolerance the result was produced at,
            which is the only value that is meaningful without further
            argument. Passing a fixed absolute tolerance here -- as an earlier
            version of this method defaulted to -- reports False for every
            normally-converged result, because a run to the default 0.5% closes
            its budget to about 1e-4, not to 1e-9.

        """
        limit = self.tolerance if tolerance is None else tolerance
        return self.closure_residual <= limit


def converge_takeoff_weight(
    *,
    fixed_weight: float,
    mission: Mission,
    correlation: EmptyWeightCorrelation,
    state: SizingContext,
    tolerance: float = DEFAULT_TOLERANCE,
    max_iterations: int = DEFAULT_MAX_ITERATIONS,
    initial_guess: float | None = None,
) -> WeightResult:
    """Converge takeoff gross weight by fixed-point iteration.

    Parameters
    ----------
    fixed_weight:
        W_crew + W_payload in newtons: everything that does not scale with W0.
        Payload that is dropped mid-mission still counts here -- it has to be
        carried off the runway.
    mission:
        Re-evaluated at each iterate, so payload drops size correctly.
    correlation:
        The empty-weight regression for this aircraft class.
    state:
        Aircraft-level propulsion parameters for the mission segments.
    tolerance:
        Convergence criterion on |dW0|/W0. Default 0.5%.
    max_iterations:
        Cap before `ConvergenceError`.
    initial_guess:
        W0 to start from, N. Defaults to four times `fixed_weight`. The
        iteration is a contraction over the whole plausible range, so this
        matters for speed and not for the answer -- `test_weights.py` asserts
        that across four orders of magnitude.

    Returns
    -------
    WeightResult

    Raises
    ------
    DesignInfeasibleError
        If no positive W0 satisfies the equation -- the payload is too heavy
        for the class, or the mission too demanding, so the denominator
        ``1 - Wf/W0 - We/W0`` never becomes positive.
    ConvergenceError
        If the iteration is still moving by more than `tolerance` after
        `max_iterations`. Carries the iterate history.

    """
    _validate_inputs(fixed_weight, tolerance, max_iterations)

    guess = initial_guess if initial_guess is not None else 4.0 * fixed_weight
    if guess <= 0.0:
        raise DesignInfeasibleError(
            f"Initial guess for W0 is {guess} N, which must be positive."
        )

    guess = _find_feasible_start(guess, fixed_weight, mission, correlation, state)

    history: list[float] = [guess]
    w0 = guess

    for iteration in range(1, max_iterations + 1):
        mission_result = mission.evaluate(w0, state)
        fuel_fraction = mission_result.fuel_fraction
        empty_fraction = correlation.fraction(w0)
        denominator = 1.0 - fuel_fraction - empty_fraction

        if denominator <= 0.0:
            raise DesignInfeasibleError(
                _infeasible_message(
                    w0, fuel_fraction, empty_fraction, fixed_weight, correlation
                )
            )

        w0_next = fixed_weight / denominator

        if not math.isfinite(w0_next):
            raise ConvergenceError(
                "W0 iteration produced a non-finite value. The denominator "
                f"1 - Wf/W0 - We/W0 was {denominator:.6g} at W0 = {w0:,.0f} N.",
                history,
            )
        if w0_next > _MAX_PLAUSIBLE_W0:
            raise DesignInfeasibleError(
                f"W0 ran away to {w0_next:.3g} N on iteration {iteration}, past "
                f"the {_MAX_PLAUSIBLE_W0:.0g} N sanity ceiling. The empty weight "
                "and fuel fractions together are approaching 1, so no finite "
                "aircraft closes this mission."
            )

        history.append(w0_next)
        converged = abs(w0_next - w0) / w0 < tolerance
        w0 = w0_next

        if converged:
            return _build_result(
                w0=w0,
                fixed_weight=fixed_weight,
                mission=mission,
                correlation=correlation,
                state=state,
                iterations=iteration,
                history=history,
                tolerance=tolerance,
            )

    raise ConvergenceError(
        f"W0 did not converge to within {tolerance:.3%} after {max_iterations} "
        f"iterations. Last three iterates: "
        + ", ".join(f"{value:,.0f} N" for value in history[-3:])
        + ". If they are oscillating, the empty-weight exponent and the mission "
        "are fighting each other; if they are still climbing, the design is "
        "close to infeasible.",
        history,
    )


# --- internals ---------------------------------------------------------------


def _validate_inputs(
    fixed_weight: float, tolerance: float, max_iterations: int
) -> None:
    """Reject inputs that cannot produce a meaningful answer."""
    if fixed_weight <= 0.0:
        raise DesignInfeasibleError(
            f"Crew plus payload weight is {fixed_weight} N. It must be "
            "positive: with nothing to carry, the sizing equation has only the "
            "trivial solution W0 = 0."
        )
    if not 0.0 < tolerance < 1.0:
        raise DesignInfeasibleError(
            f"Convergence tolerance is {tolerance}, which must be in (0, 1). "
            "It is a relative change in W0, so 0.005 means 0.5%."
        )
    if max_iterations < 1:
        raise DesignInfeasibleError(
            f"max_iterations is {max_iterations}, which must be at least 1."
        )


def _find_feasible_start(
    guess: float,
    fixed_weight: float,
    mission: Mission,
    correlation: EmptyWeightCorrelation,
    state: SizingContext,
) -> float:
    """Move the initial guess up until the denominator is positive.

    The empty-weight exponent C is negative for every real class, so We/W0 falls
    as W0 rises while the fuel fraction stays roughly flat. The denominator is
    therefore increasing in W0, and if a starting guess is too small it can sit
    in the region where the denominator is negative even though the design is
    perfectly feasible.

    Doubling upward from there finds the feasible region if one exists. Failing
    without this step would report a sound design as impossible purely because
    of where the guess landed.
    """
    w0 = guess
    for _ in range(60):  # 2^60 spans any plausible range from any plausible start
        fuel_fraction = mission.evaluate(w0, state).fuel_fraction
        denominator = 1.0 - fuel_fraction - correlation.fraction(w0)
        if denominator > 0.0:
            return w0
        w0 *= 2.0
        if w0 > _MAX_PLAUSIBLE_W0:
            break

    fuel_fraction = mission.evaluate(guess, state).fuel_fraction
    raise DesignInfeasibleError(
        _infeasible_message(
            guess,
            fuel_fraction,
            correlation.fraction(guess),
            fixed_weight,
            correlation,
        )
    )


def _infeasible_message(
    w0: float,
    fuel_fraction: float,
    empty_fraction: float,
    fixed_weight: float,
    correlation: EmptyWeightCorrelation,
) -> str:
    """Explain a non-positive denominator in terms the user can act on."""
    return (
        f"No aircraft of the {correlation.label} class closes this mission. At "
        f"W0 = {w0:,.0f} N the empty weight fraction is {empty_fraction:.3f} and "
        f"the fuel fraction is {fuel_fraction:.3f}, leaving "
        f"{1.0 - fuel_fraction - empty_fraction:+.3f} of W0 for the "
        f"{fixed_weight:,.0f} N of crew and payload -- structure and fuel have "
        "already consumed the whole aircraft.\n"
        "Reduce the payload, shorten the mission, improve L/D or SFC, or pick a "
        "class with a lighter empty-weight fraction."
    )


def _build_result(
    *,
    w0: float,
    fixed_weight: float,
    mission: Mission,
    correlation: EmptyWeightCorrelation,
    state: SizingContext,
    iterations: int,
    history: list[float],
    tolerance: float,
) -> WeightResult:
    """Assemble the converged result and collect its validity warnings."""
    mission_result = mission.evaluate(w0, state)
    fuel_fraction = mission_result.fuel_fraction
    empty_fraction = correlation.fraction(w0)

    collector = WarningCollector()
    collector.extend(correlation.warnings_for(w0))

    if fuel_fraction > 0.5:
        collector.add(
            ValidityWarning(
                code="high_fuel_fraction",
                message=(
                    f"Fuel is {fuel_fraction:.1%} of takeoff weight. Above about "
                    "50% the Breguet range equation is being pushed hard and "
                    "small errors in L/D or SFC move W0 a long way -- the "
                    "sizing loop becomes stiff."
                ),
                severity=Severity.CAUTION,
                source="Sensitivity of the fixed-point iteration, not a "
                "published bound.",
            )
        )

    return WeightResult(
        takeoff_weight=w0,
        empty_weight=empty_fraction * w0,
        fuel_weight=fuel_fraction * w0,
        fixed_weight=fixed_weight,
        empty_weight_fraction=empty_fraction,
        fuel_weight_fraction=fuel_fraction,
        iterations=iterations,
        history=tuple(history),
        mission=mission_result,
        warnings=collector.as_tuple(),
        tolerance=tolerance,
    )
