"""Tests for `core.weights`, the W0 convergence loop.

PROVENANCE
----------
Every coefficient in this file is SYNTHETIC and is labelled as such. None of it
came from Raymer Table 3.1, and none of it should ever be copied into
`core/database.py` -- see `tests/TODO_SOURCES.md` item 4 for the real values,
which are still outstanding.

Synthetic coefficients are the right tool here because what is under test is the
ITERATION, not the regression. Choosing a=1.0 and C=-0.1 makes the empty weight
fraction exactly 10^-0.5 at 100000 lbf, which is checkable by eye, and choosing
C=0 collapses the whole fixed point to a closed-form expression that can be
solved on paper. Neither is possible with the real coefficients.

The convergence tests are non-circular in the way that matters: the answer is
found a second time by bisection on the residual, which shares no code with the
fixed-point loop.
"""

from __future__ import annotations

import math

import pytest

from core.exceptions import (
    ConvergenceError,
    DesignInfeasibleError,
    MissionSpecificationError,
)
from core.mission import (
    Climb,
    Cruise,
    Land,
    Loiter,
    Mission,
    PayloadDrop,
    Propulsion,
    SizingContext,
    Takeoff,
    Warmup,
)
from core.units import convert
from core.validity import Severity
from core.weights import (
    COMPOSITE_STRUCTURE_FACTOR,
    K_VARIABLE_SWEEP,
    EmptyWeightCorrelation,
    converge_takeoff_weight,
)

JET = SizingContext(propulsion=Propulsion.JET, tsfc=1.5e-4)

# --- SYNTHETIC correlations. NOT from any table. Do not copy into database.py.

FLAT = EmptyWeightCorrelation(
    a=0.5,
    c=0.0,
    reference_unit="N",
    label="synthetic flat",
    source="SYNTHETIC -- constructed so the fixed point has a closed form.",
)
"""C = 0, so We/W0 = 0.5 regardless of size. Makes the fixed point solvable exactly."""

SLOPED = EmptyWeightCorrelation(
    a=1.0,
    c=-0.1,
    reference_unit="lbf",
    label="synthetic sloped",
    source="SYNTHETIC -- round numbers, chosen for legibility not realism.",
)
"""a=1, C=-0.1 in pounds. We/W0 = (W0 in lbf)^-0.1, so exactly 10^-0.5 at 1e5 lbf."""


def _short_mission() -> Mission:
    """A drop-free mission, so its fuel fraction is independent of W0."""
    return Mission(
        segments=(
            Warmup(fraction=0.98),
            Takeoff(fraction=0.99),
            Climb(fraction=0.98),
            Cruise(range=1.5e6, speed=230.0, lift_to_drag=16.0),
            Loiter(endurance=1800.0, lift_to_drag=18.0),
            Land(fraction=0.995),
        )
    )


def _solve_by_bisection(
    fixed_weight: float,
    mission: Mission,
    correlation: EmptyWeightCorrelation,
    state: SizingContext,
    bracket: tuple[float, float] = (1.0e3, 1.0e12),
) -> float:
    """Find W0 independently of the fixed-point loop, by bisecting the residual.

    residual(W0) = W0 * (1 - Wf/W0 - We/W0) - (W_crew + W_payload)

    Shares no code with `converge_takeoff_weight` beyond the mission and the
    correlation themselves, so agreement between the two is real corroboration
    rather than a tautology.
    """

    def residual(w0: float) -> float:
        fuel_fraction = mission.evaluate(w0, state).fuel_fraction
        empty_fraction = correlation.fraction(w0)
        return w0 * (1.0 - fuel_fraction - empty_fraction) - fixed_weight

    low, high = bracket
    if residual(low) * residual(high) > 0.0:
        raise AssertionError("bisection bracket does not contain a sign change")

    for _ in range(300):
        mid = math.sqrt(low * high)  # geometric bisection: W0 spans decades
        if residual(low) * residual(mid) <= 0.0:
            high = mid
        else:
            low = mid
    return math.sqrt(low * high)


# --- the empty-weight correlation itself -------------------------------------


def test_empty_weight_fraction_is_the_power_law():
    """We/W0 = a * W0^C, with W0 in the unit the coefficient was fitted in.

    a=1, C=-0.1, W0 = 100000 lbf gives exactly 10^-0.5 = 0.3162277...
    """
    w0_newtons = convert(1.0e5, "lbf", "N")
    assert SLOPED.fraction(w0_newtons) == pytest.approx(10.0**-0.5, rel=1e-12)


def test_a_flat_correlation_is_size_independent():
    for w0 in (1.0e4, 1.0e6, 1.0e8):
        assert FLAT.fraction(w0) == pytest.approx(0.5, rel=1e-12)


def test_a_negative_exponent_makes_bigger_aircraft_structurally_more_efficient():
    """The physical content of C < 0, and the reason the iteration converges."""
    small = SLOPED.fraction(1.0e5)
    large = SLOPED.fraction(1.0e8)
    assert large < small


def test_the_reference_unit_is_not_decorative():
    """The same a and C in pounds and in newtons give different answers.

    W0^C with fractional C means `a` carries units. Applying a pounds-fitted
    coefficient to newtons is a factor of 4.448^C error -- about 20% at C=-0.1.
    Silent, plausible-looking, and exactly what `reference_unit` exists to stop.
    """
    in_pounds = EmptyWeightCorrelation(a=1.0, c=-0.1, reference_unit="lbf")
    in_newtons = EmptyWeightCorrelation(a=1.0, c=-0.1, reference_unit="N")
    w0 = 5.0e5

    assert in_pounds.fraction(w0) != pytest.approx(in_newtons.fraction(w0), rel=1e-3)
    assert in_pounds.fraction(w0) / in_newtons.fraction(w0) == pytest.approx(
        convert(1.0, "N", "lbf") ** -0.1, rel=1e-12
    )


def test_variable_sweep_costs_four_percent_of_empty_weight():
    plain = EmptyWeightCorrelation(a=1.0, c=-0.1, reference_unit="lbf")
    swing = EmptyWeightCorrelation(
        a=1.0, c=-0.1, reference_unit="lbf", k_vs=K_VARIABLE_SWEEP
    )
    w0 = 5.0e5

    assert swing.fraction(w0) / plain.fraction(w0) == pytest.approx(1.04, rel=1e-12)


def test_composite_structure_saves_five_percent_of_empty_weight():
    plain = EmptyWeightCorrelation(a=1.0, c=-0.1, reference_unit="lbf")
    composite = EmptyWeightCorrelation(
        a=1.0,
        c=-0.1,
        reference_unit="lbf",
        material_factor=COMPOSITE_STRUCTURE_FACTOR,
    )
    w0 = 5.0e5

    assert composite.fraction(w0) / plain.fraction(w0) == pytest.approx(0.95, rel=1e-12)


def test_empty_weight_fraction_at_non_positive_w0_raises():
    with pytest.raises(DesignInfeasibleError, match="must be positive"):
        SLOPED.fraction(0.0)


# --- convergence, checked against a closed form ------------------------------


def test_converges_to_the_closed_form_solution_when_the_exponent_is_zero():
    """With C=0 the fixed point is algebraic, so the answer is known exactly.

        W0 = (W_crew + W_payload) / (1 - Wf/W0 - 0.5)

    and Wf/W0 is W0-independent for a drop-free mission, so this is not
    circular: the fuel fraction is evaluated once and the arithmetic done by
    hand here.
    """
    mission = _short_mission()
    fixed_weight = 2.0e4
    fuel_fraction = mission.evaluate(1.0, JET).fuel_fraction
    expected = fixed_weight / (1.0 - fuel_fraction - 0.5)

    result = converge_takeoff_weight(
        fixed_weight=fixed_weight,
        mission=mission,
        correlation=FLAT,
        state=JET,
        tolerance=1.0e-12,
        max_iterations=200,
    )

    assert result.takeoff_weight == pytest.approx(expected, rel=1e-9)


def test_converges_to_the_same_answer_as_an_independent_bisection():
    """The sloped case has no closed form, so it is solved a second way.

    Bisection on the residual shares no code with the fixed-point loop.
    """
    mission = _short_mission()
    fixed_weight = 5.0e4

    iterated = converge_takeoff_weight(
        fixed_weight=fixed_weight,
        mission=mission,
        correlation=SLOPED,
        state=JET,
        tolerance=1.0e-12,
        max_iterations=200,
    )
    bisected = _solve_by_bisection(fixed_weight, mission, SLOPED, JET)

    assert iterated.takeoff_weight == pytest.approx(bisected, rel=1e-6)


def test_the_converged_result_satisfies_the_sizing_equation():
    """Substitute the answer back in. The residual must vanish."""
    result = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,
        state=JET,
        tolerance=1.0e-12,
    )
    denominator = 1.0 - result.fuel_weight_fraction - result.empty_weight_fraction

    assert result.fixed_weight / denominator == pytest.approx(
        result.takeoff_weight, rel=1e-9
    )


def test_the_three_weight_fractions_sum_to_one():
    """Empty + fuel + (crew and payload) is the whole aircraft, by definition."""
    result = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,
        state=JET,
        tolerance=1.0e-12,
    )

    assert result.check_closure()
    assert result.empty_weight + result.fuel_weight + result.fixed_weight == (
        pytest.approx(result.takeoff_weight, rel=1e-9)
    )


def test_absolute_weights_agree_with_their_fractions():
    result = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,
        state=JET,
    )

    assert result.empty_weight == pytest.approx(
        result.empty_weight_fraction * result.takeoff_weight, rel=1e-12
    )
    assert result.fuel_weight == pytest.approx(
        result.fuel_weight_fraction * result.takeoff_weight, rel=1e-12
    )


# --- robustness of the iteration ---------------------------------------------


@pytest.mark.parametrize("guess", [1.0e3, 1.0e5, 1.0e7, 1.0e9])
def test_the_answer_does_not_depend_on_the_initial_guess(guess):
    """The iteration is a contraction, so the starting point affects only speed.

    Spanning six orders of magnitude, including guesses far below and far above
    the answer. A guess that lands in the region where the denominator is
    negative must be recovered from, not reported as an infeasible design.
    """
    reference = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,
        state=JET,
        tolerance=1.0e-12,
        max_iterations=500,
    )
    from_guess = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,
        state=JET,
        tolerance=1.0e-12,
        max_iterations=500,
        initial_guess=guess,
    )

    assert from_guess.takeoff_weight == pytest.approx(
        reference.takeoff_weight, rel=1e-6
    )


def test_convergence_takes_a_sane_number_of_iterations():
    """A well-posed case should take single figures, not dozens.

    Guards against a change that makes the loop technically correct but
    numerically sluggish -- which in a Pyodide UI is felt directly.
    """
    result = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,
        state=JET,
    )
    assert result.iterations <= 15


def test_the_iteration_history_is_recorded_and_ends_at_the_answer():
    result = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,
        state=JET,
    )

    assert len(result.history) == result.iterations + 1
    assert result.history[-1] == pytest.approx(result.takeoff_weight, rel=1e-12)


def test_a_tighter_tolerance_gives_a_more_converged_answer():
    loose = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,
        state=JET,
        tolerance=0.05,
    )
    tight = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,
        state=JET,
        tolerance=1.0e-12,
        max_iterations=500,
    )

    assert tight.iterations > loose.iterations
    assert tight.takeoff_weight == pytest.approx(loose.takeoff_weight, rel=0.05)


# --- payload drops couple the mission to W0 ----------------------------------


def test_a_payload_drop_sizes_differently_from_carrying_it_home():
    """The reason `Mission.evaluate` takes a W0 at all.

    Same payload off the runway, same total range; one profile drops the stores
    at the far end. Dropping them must give a lighter aircraft, and the loop has
    to re-evaluate the mission each pass to see it.
    """
    outbound = Cruise(range=1.0e6, speed=230.0, lift_to_drag=16.0)
    inbound = Cruise(range=1.0e6, speed=230.0, lift_to_drag=16.0)
    drop_weight = 1.0e4

    carries_home = Mission(segments=(outbound, inbound))
    drops_stores = Mission(
        segments=(outbound, PayloadDrop(weight=drop_weight), inbound)
    )

    heavy = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=carries_home,
        correlation=SLOPED,
        state=JET,
        tolerance=1e-12,
    )
    light = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=drops_stores,
        correlation=SLOPED,
        state=JET,
        tolerance=1e-12,
    )

    assert light.takeoff_weight < heavy.takeoff_weight


def test_a_mission_with_a_drop_still_converges_against_bisection():
    """The W0-dependent case, checked the independent way."""
    mission = Mission(
        segments=(
            Cruise(range=1.0e6, speed=230.0, lift_to_drag=16.0),
            PayloadDrop(weight=1.0e4),
            Cruise(range=1.0e6, speed=230.0, lift_to_drag=16.0),
        )
    )
    fixed_weight = 5.0e4

    iterated = converge_takeoff_weight(
        fixed_weight=fixed_weight,
        mission=mission,
        correlation=SLOPED,
        state=JET,
        tolerance=1.0e-12,
        max_iterations=200,
    )
    # The bracket has to start above the drop weight: below it the mission is
    # not merely a bad guess but genuinely undefined, and core.mission says so.
    bisected = _solve_by_bisection(
        fixed_weight, mission, SLOPED, JET, bracket=(6.0e4, 1.0e12)
    )

    assert iterated.takeoff_weight == pytest.approx(bisected, rel=1e-6)


# --- failing loudly ----------------------------------------------------------


def test_a_payload_too_heavy_for_the_class_is_reported_as_infeasible():
    """The denominator never becomes positive, so no aircraft closes the mission.

    An empty weight fraction of 0.9 leaves 0.1 of W0 for everything else, and
    the mission wants more than that in fuel alone. The error must talk about
    the design, not about arithmetic (the build spec calls this out explicitly:
    a readable error, not a NaN).
    """
    heavy_structure = EmptyWeightCorrelation(
        a=0.9,
        c=0.0,
        reference_unit="N",
        label="synthetic brick",
        source="SYNTHETIC",
    )

    with pytest.raises(DesignInfeasibleError) as excinfo:
        converge_takeoff_weight(
            fixed_weight=5.0e4,
            mission=_short_mission(),
            correlation=heavy_structure,
            state=JET,
        )

    message = str(excinfo.value)
    assert "synthetic brick" in message
    assert "empty weight fraction" in message
    assert "fuel fraction" in message
    assert "Reduce the payload" in message


def test_the_infeasible_message_quotes_the_actual_fractions():
    """A user cannot act on "infeasible"; they can act on "0.90 and 0.14"."""
    heavy_structure = EmptyWeightCorrelation(
        a=0.9, c=0.0, reference_unit="N", label="synthetic brick"
    )
    with pytest.raises(DesignInfeasibleError, match=r"0\.9\d\d"):
        converge_takeoff_weight(
            fixed_weight=5.0e4,
            mission=_short_mission(),
            correlation=heavy_structure,
            state=JET,
        )


def test_a_mission_needing_more_fuel_than_the_aircraft_weighs_is_infeasible():
    """Fuel fraction above 1 -- caught here rather than in core.mission."""
    absurd = Mission(segments=(Cruise(range=5.0e7, speed=230.0, lift_to_drag=2.0),))

    with pytest.raises(DesignInfeasibleError):
        converge_takeoff_weight(
            fixed_weight=5.0e4,
            mission=absurd,
            correlation=SLOPED,
            state=JET,
        )


def test_hitting_the_iteration_cap_raises_with_the_history_attached():
    """The history is what makes a non-convergence debuggable."""
    with pytest.raises(ConvergenceError) as excinfo:
        converge_takeoff_weight(
            fixed_weight=5.0e4,
            mission=_short_mission(),
            correlation=SLOPED,
            state=JET,
            tolerance=1.0e-15,
            max_iterations=2,
        )

    assert len(excinfo.value.history) >= 2
    assert all(math.isfinite(value) for value in excinfo.value.history)
    assert "did not converge" in str(excinfo.value)


def test_the_convergence_error_shows_the_last_few_iterates():
    with pytest.raises(ConvergenceError, match=r"Last three iterates"):
        converge_takeoff_weight(
            fixed_weight=5.0e4,
            mission=_short_mission(),
            correlation=SLOPED,
            state=JET,
            tolerance=1.0e-15,
            max_iterations=3,
        )


@pytest.mark.parametrize("bad", [0.0, -1.0e4])
def test_a_non_positive_fixed_weight_is_rejected(bad):
    with pytest.raises(DesignInfeasibleError, match="must be\n?\\s*positive"):
        converge_takeoff_weight(
            fixed_weight=bad,
            mission=_short_mission(),
            correlation=SLOPED,
            state=JET,
        )


@pytest.mark.parametrize("bad", [0.0, 1.0, -0.1, 2.0])
def test_a_nonsensical_tolerance_is_rejected(bad):
    with pytest.raises(DesignInfeasibleError, match="tolerance"):
        converge_takeoff_weight(
            fixed_weight=5.0e4,
            mission=_short_mission(),
            correlation=SLOPED,
            state=JET,
            tolerance=bad,
        )


def test_a_zero_iteration_cap_is_rejected():
    with pytest.raises(DesignInfeasibleError, match="max_iterations"):
        converge_takeoff_weight(
            fixed_weight=5.0e4,
            mission=_short_mission(),
            correlation=SLOPED,
            state=JET,
            max_iterations=0,
        )


def test_a_non_positive_initial_guess_is_rejected():
    with pytest.raises(DesignInfeasibleError, match="Initial guess"):
        converge_takeoff_weight(
            fixed_weight=5.0e4,
            mission=_short_mission(),
            correlation=SLOPED,
            state=JET,
            initial_guess=-1.0,
        )


def test_an_underspecified_mission_surfaces_the_mission_error():
    """The sizing loop must not swallow a mission problem into a numeric one."""
    bare = SizingContext(propulsion=Propulsion.JET)

    with pytest.raises(MissionSpecificationError):
        converge_takeoff_weight(
            fixed_weight=5.0e4,
            mission=_short_mission(),
            correlation=SLOPED,
            state=bare,
        )


# --- validity warnings -------------------------------------------------------


def test_a_w0_outside_the_fitted_range_produces_a_warning():
    """CLAUDE.md: extrapolating a historical regression must be visible."""
    narrow = EmptyWeightCorrelation(
        a=1.0,
        c=-0.1,
        reference_unit="lbf",
        valid_w0_range=(1.0e6, 2.0e6),
        label="synthetic narrow",
        source="SYNTHETIC",
    )
    result = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=narrow,
        state=JET,
    )

    codes = {warning.code for warning in result.warnings}
    assert "w0_outside_class_range" in codes


def test_no_warning_is_raised_inside_the_fitted_range():
    result_range = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,
        state=JET,
    ).takeoff_weight

    wide = EmptyWeightCorrelation(
        a=1.0,
        c=-0.1,
        reference_unit="lbf",
        valid_w0_range=(result_range * 0.5, result_range * 2.0),
        label="synthetic wide",
    )
    result = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=wide,
        state=JET,
    )

    codes = {warning.code for warning in result.warnings}
    assert "w0_outside_class_range" not in codes


def test_an_unknown_fitted_range_produces_no_warning():
    """Not knowing a bound is not evidence of being outside it."""
    result = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,  # valid_w0_range is None
        state=JET,
    )
    codes = {warning.code for warning in result.warnings}
    assert "w0_outside_class_range" not in codes


def test_a_composite_structure_is_flagged_as_an_allowance():
    composite = EmptyWeightCorrelation(
        a=1.0,
        c=-0.1,
        reference_unit="lbf",
        material_factor=COMPOSITE_STRUCTURE_FACTOR,
        label="synthetic composite",
    )
    result = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=composite,
        state=JET,
    )

    codes = {warning.code for warning in result.warnings}
    assert "material_factor_applied" in codes


def test_an_implausible_empty_weight_fraction_is_flagged_as_severe():
    """The symptom of a coefficient entered in the wrong units.

    An `a` fitted in pounds applied to newtons, or a sign error in C, lands
    We/W0 well outside anything real. That is worth shouting about, because the
    number that comes out still looks like an aircraft.
    """
    wrong = EmptyWeightCorrelation(
        a=0.05, c=0.0, reference_unit="N", label="synthetic featherweight"
    )
    warnings = wrong.warnings_for(5.0e5)

    severe = [w for w in warnings if w.severity is Severity.SEVERE]
    assert severe
    assert any("outside" in w.message for w in severe)
    assert any(
        "reference_unit" in w.message or "expects W0 in" in w.message for w in severe
    )


def test_warnings_render_readably():
    warning = EmptyWeightCorrelation(
        a=0.05, c=0.0, reference_unit="N", label="synthetic"
    ).warnings_for(5.0e5)[0]

    assert str(warning).startswith("[")
    assert warning.message in str(warning)


# --- the runaway and high-fuel-fraction guards -------------------------------


def _single_leg(range_m: float) -> Mission:
    return Mission(segments=(Cruise(range=range_m, speed=230.0, lift_to_drag=16.0),))


def test_a_high_fuel_fraction_is_flagged_as_making_the_loop_stiff():
    """Above about half the takeoff weight in fuel, small input errors move W0 a lot.

    Not an error -- long-range aircraft really do run there -- but the answer has
    become sensitive and the user should be told.
    """
    thirsty = _single_leg(1.8e7)
    light_structure = EmptyWeightCorrelation(
        a=0.2, c=0.0, reference_unit="N", label="synthetic light"
    )

    result = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=thirsty,
        correlation=light_structure,
        state=JET,
    )

    assert result.fuel_weight_fraction > 0.5
    codes = {warning.code for warning in result.warnings}
    assert "high_fuel_fraction" in codes


def test_no_stiffness_warning_at_a_modest_fuel_fraction():
    result = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,
        state=JET,
    )
    assert result.fuel_weight_fraction < 0.5
    codes = {warning.code for warning in result.warnings}
    assert "high_fuel_fraction" not in codes


def test_a_vanishing_denominator_hits_the_sanity_ceiling():
    """The backstop for a denominator that is positive but negligible.

    Structure and fuel leaving one part in ten million of W0 for the payload is
    not infeasible in the strict sense -- the algebra has a solution -- but the
    solution is 5e10 N, which is not an aircraft. Without the ceiling this walks
    off into inf and then NaN several modules downstream.

    `a` is derived from the mission rather than hardcoded, so the test stays
    valid if the Breguet constants in this file ever change.
    """
    mission = _single_leg(1.8e7)
    fuel_fraction = mission.evaluate(1.0, JET).fuel_fraction
    knife_edge = EmptyWeightCorrelation(
        a=1.0 - fuel_fraction - 1.0e-7,
        c=0.0,
        reference_unit="N",
        label="synthetic knife-edge",
        source="SYNTHETIC -- derived to leave a 1e-7 denominator.",
    )

    with pytest.raises(DesignInfeasibleError, match="sanity ceiling"):
        converge_takeoff_weight(
            fixed_weight=5.0e4,
            mission=mission,
            correlation=knife_edge,
            state=JET,
        )


def test_the_ceiling_message_explains_what_ran_away():
    mission = _single_leg(1.8e7)
    fuel_fraction = mission.evaluate(1.0, JET).fuel_fraction
    knife_edge = EmptyWeightCorrelation(
        a=1.0 - fuel_fraction - 1.0e-7, c=0.0, reference_unit="N", label="synthetic"
    )

    with pytest.raises(DesignInfeasibleError) as excinfo:
        converge_takeoff_weight(
            fixed_weight=5.0e4,
            mission=mission,
            correlation=knife_edge,
            state=JET,
        )

    message = str(excinfo.value)
    assert "no finite aircraft" in message
    assert "approaching 1" in message


# --- closure at realistic tolerances -----------------------------------------
#
# These exist because an end-to-end smoke run reported `check_closure() == False`
# on a perfectly good result. The earlier tests all ran at tolerance=1e-12 and so
# never exercised the default path. The budget closes to about the convergence
# tolerance, not to machine precision, and the API now says so.


@pytest.mark.parametrize("tolerance", [0.005, 1.0e-4, 1.0e-8, 1.0e-12])
def test_the_weight_budget_closes_to_the_convergence_tolerance(tolerance):
    """We + Wf + payload = W0, to about the tolerance the loop stopped at.

    Exact closure is a limit, not a property of a stopped iteration: W0 is
    computed from the previous iterate while the fractions are re-evaluated at
    the final one.
    """
    result = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,
        state=JET,
        tolerance=tolerance,
        max_iterations=500,
    )

    assert result.closure_residual <= tolerance
    assert result.check_closure()


def test_check_closure_defaults_to_the_tolerance_the_result_was_produced_at():
    """The regression this section was written for.

    A run at the default 0.5% closes its budget to about 1e-4. A hardcoded 1e-9
    default reported that as a failure, which is both wrong and alarming.
    """
    result = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,
        state=JET,
    )

    assert result.tolerance == pytest.approx(0.005)
    assert result.check_closure()
    assert not result.check_closure(tolerance=1.0e-12)


def test_a_tighter_tolerance_closes_the_budget_more_exactly():
    loose = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,
        state=JET,
        tolerance=0.005,
    )
    tight = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=_short_mission(),
        correlation=SLOPED,
        state=JET,
        tolerance=1.0e-12,
        max_iterations=500,
    )

    assert tight.closure_residual < loose.closure_residual


def test_closure_holds_with_a_payload_drop_too():
    """A drop does not break the identity: dropped stores are still carried off
    the runway, so they stay in `fixed_weight`.
    """
    mission = Mission(
        segments=(
            Cruise(range=1.0e6, speed=230.0, lift_to_drag=16.0),
            PayloadDrop(weight=1.0e4),
            Cruise(range=1.0e6, speed=230.0, lift_to_drag=16.0),
        )
    )
    result = converge_takeoff_weight(
        fixed_weight=5.0e4,
        mission=mission,
        correlation=SLOPED,
        state=JET,
    )

    assert result.check_closure()
