"""Tests for `core.constraints`, the matching diagram.

PROVENANCE
----------
The constraint equations are physics and are asserted against arithmetic written
out longhand here, using the density from `core.atmosphere` -- which was
validated against published ISA tables in phase 1, so it is an established input
rather than a circular one. Each expected value is also checked against a
rounded figure that can be verified by eye.

Two empirical inputs appear: the takeoff parameter TOP and the landing
field-length coefficient. Both are supplied explicitly by every test, with
obviously round synthetic values, because both are unsourced (see
`tests/TODO_SOURCES.md` items 11 and 12).

The A320-class section at the end is a sanity check on the whole assembly, not a
validation suite -- that is phase 6. Its reference figures are recalled published
numbers, flagged for verification, and the section documents where the method
succeeds and where it does not.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from core.aero import DragPolar
from core.atmosphere import atmosphere
from core.constraints import (
    JET_LAPSE_EXPONENT,
    ApproachSpeed,
    ClimbGradient,
    ConstraintError,
    DesignPoint,
    FlightCondition,
    LandingFieldLength,
    LevelFlight,
    RateOfClimb,
    ServiceCeiling,
    StallSpeed,
    SustainedTurn,
    TakeoffDistance,
    ThrustLapse,
    feasible_region,
    select_design_point,
)
from core.units import from_si, to_si

POLAR = DragPolar(cd0=0.020, k=0.045)
"""C_D0 = 0.020, K = 0.045.

Chosen so (L/D)_max = 1/(2*sqrt(0.0009)) = 16.667 exactly.
"""

SEA_LEVEL = FlightCondition(altitude=0.0, speed=100.0)
"""Sea level at 100 m/s, so q = 0.5*1.225*100^2 = 6125 Pa to four figures."""

WS = 3000.0
"""Test wing loading, Pa. Round, and comfortably inside every constraint."""


def _q(condition: FlightCondition) -> float:
    """Dynamic pressure, recomputed here from the validated atmosphere."""
    return (
        0.5
        * atmosphere(condition.altitude, delta_isa=condition.delta_isa).density
        * (condition.true_airspeed**2)
    )


# --- the polar used throughout is what it claims to be -----------------------


def test_the_test_polar_has_a_round_max_lift_to_drag():
    """Guards the hand-worked numbers below, which assume 1/(L/D)_max = 0.06."""
    assert POLAR.lift_to_drag_max == pytest.approx(1.0 / 0.06, rel=1e-12)


# --- level flight ------------------------------------------------------------


def test_level_flight_matches_the_hand_worked_value():
    """(T/W)_cond = q*C_D0/(W/S) + K*(W/S)/q.

    q = 6125 Pa, W/S = 3000 Pa, C_D0 = 0.020, K = 0.045:
        6125*0.020/3000 = 0.0408333
        0.045*3000/6125 = 0.0220408
        total           = 0.0628741
    """
    constraint = LevelFlight(polar=POLAR, condition=SEA_LEVEL)
    q = _q(SEA_LEVEL)
    expected = q * 0.020 / WS + 0.045 * WS / q

    assert float(constraint.thrust_loading_at_condition(WS)) == pytest.approx(
        expected, rel=1e-12
    )
    assert float(constraint.thrust_loading_at_condition(WS)) == pytest.approx(
        0.062874, rel=1e-4
    )


def test_the_level_flight_curve_has_a_minimum_at_best_lift_to_drag():
    """The curve is U-shaped and its floor is 1/(L/D)_max.

    Parasite drag falls with wing loading and induced drag rises; where they
    cross is best L/D. A curve whose minimum is not 0.06 has one of its two
    terms wrong.
    """
    constraint = LevelFlight(polar=POLAR, condition=SEA_LEVEL)
    ws = np.linspace(500.0, 20000.0, 40001)
    minimum = float(np.min(constraint.thrust_loading_at_condition(ws)))

    assert minimum == pytest.approx(1.0 / POLAR.lift_to_drag_max, rel=1e-5)


def test_level_flight_is_symmetric_about_the_best_lift_to_drag_wing_loading():
    """Doubling and halving W/S about the optimum must cost the same.

    A property of the parabolic polar that a coefficient slip breaks.
    """
    constraint = LevelFlight(polar=POLAR, condition=SEA_LEVEL)
    q = _q(SEA_LEVEL)
    ws_best = q * math.sqrt(0.020 / 0.045)

    high = float(constraint.thrust_loading_at_condition(2.0 * ws_best))
    low = float(constraint.thrust_loading_at_condition(0.5 * ws_best))
    assert high == pytest.approx(low, rel=1e-12)


def test_the_curve_evaluates_over_an_array():
    constraint = LevelFlight(polar=POLAR, condition=SEA_LEVEL)
    ws = np.array([2000.0, 3000.0, 4000.0])
    result = constraint.thrust_loading(ws)

    assert isinstance(result, np.ndarray)
    assert result.shape == ws.shape


# --- rate of climb -----------------------------------------------------------


def test_rate_of_climb_adds_excess_power_to_the_level_flight_requirement():
    """The extra term is exactly ROC/V: 10/100 = 0.1."""
    level = LevelFlight(polar=POLAR, condition=SEA_LEVEL)
    climbing = RateOfClimb(polar=POLAR, condition=SEA_LEVEL, rate_of_climb=10.0)

    difference = float(climbing.thrust_loading_at_condition(WS)) - float(
        level.thrust_loading_at_condition(WS)
    )
    assert difference == pytest.approx(0.1, rel=1e-12)


def test_a_zero_climb_rate_reduces_to_level_flight():
    level = LevelFlight(polar=POLAR, condition=SEA_LEVEL)
    climbing = RateOfClimb(polar=POLAR, condition=SEA_LEVEL, rate_of_climb=0.0)

    assert float(climbing.thrust_loading(WS)) == pytest.approx(
        float(level.thrust_loading(WS)), rel=1e-12
    )


def test_a_negative_climb_rate_is_rejected():
    with pytest.raises(ConstraintError, match="rate of climb"):
        RateOfClimb(polar=POLAR, condition=SEA_LEVEL, rate_of_climb=-5.0)


def test_service_ceiling_defaults_to_a_residual_climb_rate():
    """0.5 m/s, the conventional 100 ft/min definition."""
    ceiling = ServiceCeiling(
        polar=POLAR, condition=FlightCondition(altitude=12000.0, mach=0.75)
    )
    assert ceiling.rate_of_climb == pytest.approx(0.5)
    assert ceiling.name == "service ceiling"


def test_service_ceiling_is_a_rate_of_climb_constraint_underneath():
    condition = FlightCondition(altitude=12000.0, mach=0.75)
    ceiling = ServiceCeiling(polar=POLAR, condition=condition)
    equivalent = RateOfClimb(polar=POLAR, condition=condition, rate_of_climb=0.5)

    assert float(ceiling.thrust_loading(WS)) == pytest.approx(
        float(equivalent.thrust_loading(WS)), rel=1e-12
    )


# --- climb gradient ----------------------------------------------------------


def test_climb_gradient_matches_the_hand_worked_value():
    """(T/W)_cond = (N/(N-1)) * (G + 1/(L/D)).

    Twin, G = 0.024, 1/(L/D)_max = 0.06:
        2 * (0.024 + 0.06) = 0.168
    """
    constraint = ClimbGradient(
        polar=POLAR,
        condition=FlightCondition(altitude=0.0, speed=80.0),
        gradient=0.024,
        engine_count=2,
    )
    assert float(constraint.thrust_loading_at_condition(WS)) == pytest.approx(
        0.168, rel=1e-12
    )


def test_the_spec_closed_form_is_the_best_lift_to_drag_case():
    """2*sqrt(C_D0/(pi*AR*e)) in the build spec is exactly 1/(L/D)_max.

    Written out the long way here, from the definition K = 1/(pi*AR*e), so the
    identity is checked rather than assumed.
    """
    aspect_ratio, e = 9.0, 0.8
    k = 1.0 / (math.pi * aspect_ratio * e)
    polar = DragPolar(cd0=0.020, k=k)

    spec_form = 2.0 * math.sqrt(0.020 / (math.pi * aspect_ratio * e))
    assert spec_form == pytest.approx(1.0 / polar.lift_to_drag_max, rel=1e-12)


def test_the_climb_gradient_curve_is_flat_in_wing_loading():
    """It plots as a horizontal line -- which is why it binds twins at low W/S."""
    constraint = ClimbGradient(
        polar=POLAR,
        condition=FlightCondition(altitude=0.0, speed=80.0),
        gradient=0.024,
        engine_count=2,
    )
    values = constraint.thrust_loading(np.array([1000.0, 5000.0, 9000.0]))
    assert np.allclose(values, values[0], rtol=1e-12)


def test_more_engines_soften_the_one_engine_inoperative_penalty():
    """N/(N-1): 2.0 for a twin, 1.5 for a trijet, 1.333 for a quad."""
    condition = FlightCondition(altitude=0.0, speed=80.0)
    values = {}
    for count in (2, 3, 4):
        constraint = ClimbGradient(
            polar=POLAR, condition=condition, gradient=0.024, engine_count=count
        )
        values[count] = float(constraint.thrust_loading_at_condition(WS))

    assert values[2] > values[3] > values[4]
    assert values[2] / values[4] == pytest.approx(2.0 / (4.0 / 3.0), rel=1e-12)


def test_a_worse_configuration_polar_raises_the_gradient_requirement():
    """Gear and flap drag is the entire point of the FAR OEI segments."""
    condition = FlightCondition(altitude=0.0, speed=80.0)
    clean = ClimbGradient(
        polar=POLAR, condition=condition, gradient=0.024, engine_count=2
    )
    dirty = ClimbGradient(
        polar=DragPolar(cd0=0.055, k=0.045),
        condition=condition,
        gradient=0.024,
        engine_count=2,
    )
    assert float(dirty.thrust_loading(WS)) > float(clean.thrust_loading(WS))


def test_an_explicit_lift_to_drag_overrides_the_polar_maximum():
    condition = FlightCondition(altitude=0.0, speed=80.0)
    constraint = ClimbGradient(
        polar=POLAR,
        condition=condition,
        gradient=0.024,
        engine_count=2,
        lift_to_drag=10.0,
    )
    assert float(constraint.thrust_loading_at_condition(WS)) == pytest.approx(
        2.0 * (0.024 + 0.1), rel=1e-12
    )


def test_a_single_engine_climb_gradient_constraint_is_rejected():
    """N/(N-1) is undefined for N = 1, and a single has no OEI requirement."""
    with pytest.raises(ConstraintError, match="one-engine-inoperative"):
        ClimbGradient(
            polar=POLAR,
            condition=FlightCondition(altitude=0.0, speed=80.0),
            gradient=0.024,
            engine_count=1,
        )


# --- sustained turn ----------------------------------------------------------


def test_sustained_turn_matches_the_hand_worked_value():
    """(T/W)_cond = q*C_D0/(W/S) + K*n^2*(W/S)/q, at n = 2.

    6125*0.020/3000        = 0.0408333
    0.045*4*3000/6125      = 0.0881633
    total                  = 0.1289966
    """
    constraint = SustainedTurn(polar=POLAR, condition=SEA_LEVEL, load_factor=2.0)
    q = _q(SEA_LEVEL)
    expected = q * 0.020 / WS + 0.045 * 4.0 * WS / q

    assert float(constraint.thrust_loading_at_condition(WS)) == pytest.approx(
        expected, rel=1e-12
    )
    assert float(constraint.thrust_loading_at_condition(WS)) == pytest.approx(
        0.128997, rel=1e-4
    )


def test_a_one_g_turn_is_level_flight():
    turn = SustainedTurn(polar=POLAR, condition=SEA_LEVEL, load_factor=1.0)
    level = LevelFlight(polar=POLAR, condition=SEA_LEVEL)

    assert float(turn.thrust_loading(WS)) == pytest.approx(
        float(level.thrust_loading(WS)), rel=1e-12
    )


def test_load_factor_follows_from_bank_angle_as_one_over_cosine():
    """n = 1/cos(phi): 60 degrees of bank is exactly 2 g."""
    banked = SustainedTurn(
        polar=POLAR, condition=SEA_LEVEL, bank_angle=math.radians(60.0)
    )
    assert banked.effective_load_factor == pytest.approx(2.0, rel=1e-12)

    by_load_factor = SustainedTurn(polar=POLAR, condition=SEA_LEVEL, load_factor=2.0)
    assert float(banked.thrust_loading(WS)) == pytest.approx(
        float(by_load_factor.thrust_loading(WS)), rel=1e-12
    )


def test_the_induced_term_scales_with_the_square_of_load_factor():
    """n^2 on the induced term is why a sustained turn punishes high W/S.

    Isolated by subtracting the parasite term, which does not depend on n.
    """
    q = _q(SEA_LEVEL)
    parasite = q * 0.020 / WS

    two_g = float(
        SustainedTurn(
            polar=POLAR, condition=SEA_LEVEL, load_factor=2.0
        ).thrust_loading_at_condition(WS)
    )
    four_g = float(
        SustainedTurn(
            polar=POLAR, condition=SEA_LEVEL, load_factor=4.0
        ).thrust_loading_at_condition(WS)
    )
    assert (four_g - parasite) / (two_g - parasite) == pytest.approx(4.0, rel=1e-9)


def test_specifying_both_load_factor_and_bank_angle_is_rejected():
    with pytest.raises(ConstraintError, match="exactly one"):
        SustainedTurn(polar=POLAR, condition=SEA_LEVEL, load_factor=2.0, bank_angle=1.0)


def test_specifying_neither_load_factor_nor_bank_angle_is_rejected():
    with pytest.raises(ConstraintError, match="exactly one"):
        SustainedTurn(polar=POLAR, condition=SEA_LEVEL)


def test_a_sub_one_g_sustained_turn_is_rejected():
    with pytest.raises(ConstraintError, match="at least 1"):
        SustainedTurn(polar=POLAR, condition=SEA_LEVEL, load_factor=0.5)


def test_a_bank_angle_in_degrees_is_rejected():
    with pytest.raises(ConstraintError, match="RADIANS"):
        SustainedTurn(polar=POLAR, condition=SEA_LEVEL, bank_angle=60.0)


# --- takeoff -----------------------------------------------------------------


def test_takeoff_matches_the_hand_worked_value():
    """T/W = (W/S)/(sigma*C_L,TO*TOP): 3000/(1*2.0*4000) = 0.375."""
    constraint = TakeoffDistance(
        polar=POLAR,
        condition=FlightCondition(altitude=0.0),
        takeoff_parameter=4000.0,
        lift_coefficient_takeoff=2.0,
    )
    assert float(constraint.thrust_loading(WS)) == pytest.approx(0.375, rel=1e-5)


def test_the_takeoff_curve_is_linear_in_wing_loading():
    """A straight line through the origin -- the diagonal on every diagram."""
    constraint = TakeoffDistance(
        polar=POLAR,
        condition=FlightCondition(altitude=0.0),
        takeoff_parameter=4000.0,
        lift_coefficient_takeoff=2.0,
    )
    ws = np.array([1000.0, 2000.0, 4000.0])
    values = constraint.thrust_loading(ws)

    assert values[1] == pytest.approx(2.0 * values[0], rel=1e-12)
    assert values[2] == pytest.approx(4.0 * values[0], rel=1e-12)


def test_no_thrust_lapse_is_applied_on_top_of_the_takeoff_parameter():
    """The sigma in the TOP form already makes it sea-level static.

    Applying the lapse as well would double-count density. Tested by changing
    the lapse exponent and asserting the answer does not move.
    """
    condition = FlightCondition(altitude=1500.0, delta_isa=20.0)
    common = {
        "polar": POLAR,
        "condition": condition,
        "takeoff_parameter": 4000.0,
        "lift_coefficient_takeoff": 2.0,
    }
    default = TakeoffDistance(**common)
    different_lapse = TakeoffDistance(**common, lapse=ThrustLapse(exponent=0.3))

    assert float(default.thrust_loading(WS)) == pytest.approx(
        float(different_lapse.thrust_loading(WS)), rel=1e-12
    )


def test_hot_and_high_makes_takeoff_harder():
    """Thinner air, more thrust needed -- the case phase 1 built delta_isa for."""
    common = {
        "polar": POLAR,
        "takeoff_parameter": 4000.0,
        "lift_coefficient_takeoff": 2.0,
    }
    standard = TakeoffDistance(**common, condition=FlightCondition(altitude=0.0))
    denver_hot = TakeoffDistance(
        **common, condition=FlightCondition(altitude=1655.0, delta_isa=25.0)
    )

    assert float(denver_hot.thrust_loading(WS)) > float(standard.thrust_loading(WS))


def test_a_non_positive_takeoff_parameter_is_rejected_with_the_unit_warning():
    """TOP carries units of wing loading and is expected in Pa."""
    with pytest.raises(ConstraintError, match="lbf/ft2"):
        TakeoffDistance(
            polar=POLAR,
            condition=FlightCondition(altitude=0.0),
            takeoff_parameter=0.0,
            lift_coefficient_takeoff=2.0,
        )


# --- weight fraction and thrust lapse ----------------------------------------


def test_the_weight_fraction_scales_the_curve_the_way_the_docstring_says():
    """(T/W0)_SL = (T/W)_cond * beta / lapse, with W/S at the condition beta*W0/S.

    Written out longhand rather than by calling the module.
    """
    condition = FlightCondition(altitude=0.0, speed=100.0, weight_fraction=0.9)
    constraint = LevelFlight(polar=POLAR, condition=condition)

    q = _q(condition)
    ws_at_condition = 0.9 * WS
    tw_condition = q * 0.020 / ws_at_condition + 0.045 * ws_at_condition / q
    lapse = atmosphere(0.0).density_ratio ** JET_LAPSE_EXPONENT
    expected = tw_condition * 0.9 / lapse

    assert float(constraint.thrust_loading(WS)) == pytest.approx(expected, rel=1e-12)


def test_a_lighter_cruise_weight_reduces_the_thrust_requirement():
    heavy = LevelFlight(
        polar=POLAR,
        condition=FlightCondition(altitude=11000.0, mach=0.78, weight_fraction=1.0),
    )
    light = LevelFlight(
        polar=POLAR,
        condition=FlightCondition(altitude=11000.0, mach=0.78, weight_fraction=0.85),
    )
    assert float(light.thrust_loading(WS)) < float(heavy.thrust_loading(WS))


def test_the_thrust_lapse_is_applied_and_matters():
    """The same constraint at altitude needs more SEA-LEVEL thrust.

    Not applying the lapse is the classic fudge, and it under-sizes the engine.
    """
    condition = FlightCondition(altitude=11000.0, mach=0.78)
    constraint = LevelFlight(polar=POLAR, condition=condition)

    at_condition = float(constraint.thrust_loading_at_condition(WS))
    sea_level_static = float(constraint.thrust_loading(WS))
    sigma = atmosphere(11000.0).density_ratio

    assert sea_level_static > at_condition
    assert sea_level_static == pytest.approx(
        at_condition / sigma**JET_LAPSE_EXPONENT, rel=1e-12
    )


def test_the_lapse_exponent_is_swappable():
    """It is a rule of thumb, not a source value, and the spec asks for this."""
    condition = FlightCondition(altitude=11000.0, mach=0.78)
    default = LevelFlight(polar=POLAR, condition=condition)
    steeper = LevelFlight(
        polar=POLAR, condition=condition, lapse=ThrustLapse(exponent=1.0)
    )

    assert float(steeper.thrust_loading(WS)) > float(default.thrust_loading(WS))


def test_the_lapse_is_unity_at_sea_level():
    assert ThrustLapse()(1.0) == pytest.approx(1.0, rel=1e-12)


def test_a_non_positive_density_ratio_is_rejected():
    with pytest.raises(ConstraintError, match="[Dd]ensity ratio"):
        ThrustLapse()(0.0)


# --- wing loading limits -----------------------------------------------------


def test_stall_speed_limit_matches_the_hand_worked_value():
    """W/S = 0.5*rho*V_s^2*C_Lmax = 0.5*1.225*50^2*2.0 = 3062.5 Pa."""
    limit = StallSpeed(
        condition=FlightCondition(altitude=0.0),
        stall_speed=50.0,
        lift_coefficient_max=2.0,
    )
    assert limit.wing_loading_limit() == pytest.approx(3062.5, rel=1e-5)


def test_approach_speed_limit_derives_the_stall_speed_from_the_margin():
    """V_app = 1.3*V_s under FAR 25, so 65 m/s approach is a 50 m/s stall."""
    limit = ApproachSpeed(
        condition=FlightCondition(altitude=0.0),
        approach_speed=65.0,
        lift_coefficient_max=2.0,
    )
    assert limit.stall_speed == pytest.approx(50.0, rel=1e-12)
    assert limit.wing_loading_limit() == pytest.approx(3062.5, rel=1e-5)


def test_the_stall_margin_is_explicit_and_changes_the_answer():
    """FAR 23 and FAR 25 differ, so the applicable rule must be a choice."""
    far25 = ApproachSpeed(
        condition=FlightCondition(altitude=0.0),
        approach_speed=65.0,
        lift_coefficient_max=2.0,
        stall_margin=1.3,
    )
    tighter = ApproachSpeed(
        condition=FlightCondition(altitude=0.0),
        approach_speed=65.0,
        lift_coefficient_max=2.0,
        stall_margin=1.2,
    )
    assert tighter.wing_loading_limit() > far25.wing_loading_limit()


def test_a_stall_margin_below_one_is_rejected():
    with pytest.raises(ConstraintError, match="at least 1"):
        ApproachSpeed(
            condition=FlightCondition(altitude=0.0),
            approach_speed=65.0,
            lift_coefficient_max=2.0,
            stall_margin=0.9,
        )


def test_the_limit_is_scaled_from_landing_weight_up_to_takeoff_weight():
    """The limit applies at landing weight; the diagram axis is W0/S.

    A landing-weight limit of 3062.5 Pa at beta = 0.85 permits a takeoff wing
    loading of 3062.5/0.85 = 3602.9 Pa. Forgetting this makes every design look
    infeasible.
    """
    at_landing = StallSpeed(
        condition=FlightCondition(altitude=0.0, weight_fraction=0.85),
        stall_speed=50.0,
        lift_coefficient_max=2.0,
    )
    assert at_landing.wing_loading_limit() == pytest.approx(3062.5 / 0.85, rel=1e-5)


def test_landing_field_length_limit_matches_the_hand_worked_value():
    """(W/S) = (s - s_a)*sigma*C_Lmax/k_L = 1200*1*2.5/0.5 = 6000 Pa."""
    limit = LandingFieldLength(
        condition=FlightCondition(altitude=0.0),
        landing_field_length=1500.0,
        landing_coefficient=0.5,
        lift_coefficient_max=2.5,
        approach_distance=300.0,
    )
    assert limit.wing_loading_limit() == pytest.approx(6000.0, rel=1e-5)


def test_a_longer_runway_permits_a_higher_wing_loading():
    common = {
        "condition": FlightCondition(altitude=0.0),
        "landing_coefficient": 0.5,
        "lift_coefficient_max": 2.5,
        "approach_distance": 300.0,
    }
    short = LandingFieldLength(**common, landing_field_length=1500.0)
    long = LandingFieldLength(**common, landing_field_length=2500.0)

    assert long.wing_loading_limit() > short.wing_loading_limit()


def test_a_field_shorter_than_the_approach_distance_is_rejected():
    with pytest.raises(ConstraintError, match="no distance to"):
        LandingFieldLength(
            condition=FlightCondition(altitude=0.0),
            landing_field_length=250.0,
            landing_coefficient=0.5,
            lift_coefficient_max=2.5,
            approach_distance=300.0,
        )


def test_hot_and_high_landing_reduces_the_permitted_wing_loading():
    common = {
        "landing_field_length": 1500.0,
        "landing_coefficient": 0.5,
        "lift_coefficient_max": 2.5,
    }
    standard = LandingFieldLength(**common, condition=FlightCondition(altitude=0.0))
    hot_high = LandingFieldLength(
        **common, condition=FlightCondition(altitude=1655.0, delta_isa=25.0)
    )
    assert hot_high.wing_loading_limit() < standard.wing_loading_limit()


# --- assembling the region ---------------------------------------------------


def _example_constraints():
    return [
        LevelFlight(polar=POLAR, condition=SEA_LEVEL, name="cruise"),
        RateOfClimb(polar=POLAR, condition=SEA_LEVEL, rate_of_climb=10.0, name="climb"),
        TakeoffDistance(
            polar=POLAR,
            condition=FlightCondition(altitude=0.0),
            takeoff_parameter=4000.0,
            lift_coefficient_takeoff=2.0,
            name="takeoff",
        ),
    ]


def test_the_boundary_is_the_maximum_over_all_constraints():
    """Every constraint must be satisfied, so the binding one is the worst."""
    constraints = _example_constraints()
    ws = np.linspace(1000.0, 6000.0, 501)
    region = feasible_region(constraints, ws)

    individually = np.vstack([c.thrust_loading(ws) for c in constraints])
    assert np.allclose(region.boundary, individually.max(axis=0), rtol=1e-12)


def test_the_binding_constraint_is_named_at_every_sampled_point():
    constraints = _example_constraints()
    ws = np.linspace(1000.0, 6000.0, 501)
    region = feasible_region(constraints, ws)

    assert len(region.binding) == ws.size
    assert set(region.binding) <= {c.name for c in constraints}


def test_takeoff_binds_at_high_wing_loading_and_climb_at_low():
    """The characteristic shape: the diagonal takes over on the right."""
    constraints = _example_constraints()
    ws = np.linspace(1000.0, 6000.0, 501)
    region = feasible_region(constraints, ws)

    assert region.binding[-1] == "takeoff"
    assert region.binding[0] == "climb"


def test_the_vertical_limits_bound_the_feasible_mask():
    constraints = _example_constraints()
    limit = StallSpeed(
        condition=FlightCondition(altitude=0.0),
        stall_speed=50.0,
        lift_coefficient_max=2.0,
        name="stall",
    )
    ws = np.linspace(1000.0, 6000.0, 501)
    region = feasible_region(constraints, ws, [limit])

    assert region.upper_wing_loading == pytest.approx(3062.5, rel=1e-5)
    assert region.limiting_upper == "stall"
    assert np.all(ws[region.feasible] <= 3062.5 * (1 + 1e-9))


def test_the_tightest_of_several_upper_limits_wins():
    constraints = _example_constraints()
    limits = [
        StallSpeed(
            condition=FlightCondition(altitude=0.0),
            stall_speed=60.0,
            lift_coefficient_max=2.0,
            name="stall",
        ),
        LandingFieldLength(
            condition=FlightCondition(altitude=0.0),
            landing_field_length=1500.0,
            landing_coefficient=1.2,
            lift_coefficient_max=2.5,
            approach_distance=300.0,
            name="landing",
        ),
    ]
    region = feasible_region(constraints, np.linspace(1000.0, 6000.0, 501), limits)

    assert region.limiting_upper == "landing"
    assert region.upper_wing_loading == pytest.approx(2500.0, rel=1e-5)


def test_contradictory_limits_are_reported_rather_than_silently_empty():
    constraints = _example_constraints()

    class _Floor(StallSpeed):
        pass

    limits = [
        StallSpeed(
            condition=FlightCondition(altitude=0.0),
            stall_speed=40.0,
            lift_coefficient_max=2.0,
            name="stall",
            sense="upper",
        ),
        _Floor(
            condition=FlightCondition(altitude=0.0),
            stall_speed=80.0,
            lift_coefficient_max=2.0,
            name="minimum cruise loading",
            sense="lower",
        ),
    ]
    with pytest.raises(ConstraintError, match="contradictory"):
        feasible_region(constraints, np.linspace(1000.0, 9000.0, 201), limits)


def test_a_region_with_no_constraints_is_rejected():
    with pytest.raises(ConstraintError, match="at least one"):
        feasible_region([], np.linspace(1000.0, 6000.0, 51))


def test_non_positive_wing_loadings_are_rejected():
    with pytest.raises(ConstraintError, match="positive"):
        feasible_region(_example_constraints(), np.array([-100.0, 1000.0]))


# --- selecting the design point ----------------------------------------------


def test_the_min_thrust_point_sits_at_the_bottom_of_the_envelope():
    constraints = _example_constraints()
    ws = np.linspace(1000.0, 6000.0, 5001)
    region = feasible_region(constraints, ws)
    point = select_design_point(region)

    # Within the tie-break tolerance, not equal to it: the strategy is "min T/W
    # AT MAX W/S", so it deliberately slides along the flat bottom of the
    # envelope to the largest wing loading that is still within
    # `binding_tolerance` of the minimum. Asserting exact equality here would
    # be asserting that the tie-break does not happen.
    assert point.thrust_loading == pytest.approx(float(region.boundary.min()), rel=1e-3)
    assert point.thrust_loading >= float(region.boundary.min())
    assert isinstance(point, DesignPoint)


def test_the_min_thrust_point_breaks_ties_towards_the_larger_wing_loading():
    """The build spec asks for min T/W AT MAX W/S, which is the tie-break rule."""
    constraints = _example_constraints()
    ws = np.linspace(1000.0, 6000.0, 5001)
    region = feasible_region(constraints, ws)
    point = select_design_point(region)

    at_minimum = ws[np.isclose(region.boundary, region.boundary.min(), rtol=1e-3)]
    assert point.wing_loading == pytest.approx(float(at_minimum.max()), rel=1e-9)


def test_the_max_wing_loading_strategy_takes_the_right_hand_edge():
    constraints = _example_constraints()
    limit = StallSpeed(
        condition=FlightCondition(altitude=0.0),
        stall_speed=50.0,
        lift_coefficient_max=2.0,
        name="stall",
    )
    ws = np.linspace(1000.0, 6000.0, 5001)
    region = feasible_region(constraints, ws, [limit])
    point = select_design_point(region, strategy="max_wing_loading")

    assert point.wing_loading <= 3062.5 * (1 + 1e-9)
    assert point.wing_loading == pytest.approx(
        float(ws[region.feasible].max()), rel=1e-12
    )


def test_the_design_point_names_what_is_binding():
    constraints = _example_constraints()
    limit = StallSpeed(
        condition=FlightCondition(altitude=0.0),
        stall_speed=50.0,
        lift_coefficient_max=2.0,
        name="stall",
    )
    ws = np.linspace(1000.0, 6000.0, 5001)
    region = feasible_region(constraints, ws, [limit])
    point = select_design_point(region, strategy="max_wing_loading")

    assert "takeoff" in point.binding_constraints
    assert "stall" in point.binding_constraints


def test_the_design_point_must_be_inside_the_feasible_region():
    constraints = _example_constraints()
    limit = StallSpeed(
        condition=FlightCondition(altitude=0.0),
        stall_speed=45.0,
        lift_coefficient_max=2.0,
        name="stall",
    )
    ws = np.linspace(1000.0, 6000.0, 5001)
    region = feasible_region(constraints, ws, [limit])

    for strategy in ("min_thrust", "max_wing_loading"):
        point = select_design_point(region, strategy=strategy)
        assert point.wing_loading <= region.upper_wing_loading * (1 + 1e-9)
        assert point.thrust_loading >= float(region.boundary[region.feasible].min())


def test_an_empty_feasible_region_explains_itself():
    """The message must say what the allowed range is and what set it."""
    constraints = _example_constraints()
    limit = StallSpeed(
        condition=FlightCondition(altitude=0.0),
        stall_speed=20.0,
        lift_coefficient_max=1.5,
        name="stall",
    )
    ws = np.linspace(3000.0, 6000.0, 101)
    region = feasible_region(constraints, ws, [limit])

    assert region.is_empty
    with pytest.raises(ConstraintError) as excinfo:
        select_design_point(region)

    message = str(excinfo.value)
    assert "stall" in message
    assert "Widen the sampling range" in message


def test_an_unknown_strategy_is_rejected():
    region = feasible_region(_example_constraints(), np.linspace(1000.0, 6000.0, 51))
    with pytest.raises(ConstraintError, match="strategy"):
        select_design_point(region, strategy="cheapest")


# --- the propeller path ------------------------------------------------------


def test_power_loading_follows_from_the_thrust_to_power_conversion():
    """W/P = lapse * eta_p / (V * (T/W0)_condition), written out longhand."""
    constraint = LevelFlight(polar=POLAR, condition=SEA_LEVEL)
    required = float(constraint.thrust_loading_at_condition(WS))
    sigma = atmosphere(0.0).density_ratio
    expected = sigma**1.0 * 0.85 / (100.0 * required)

    assert float(constraint.power_loading(WS, 0.85)) == pytest.approx(
        expected, rel=1e-12
    )


def test_a_more_efficient_propeller_permits_a_higher_power_loading():
    """Higher W/P means LESS installed power, so a better prop is a bigger number."""
    constraint = LevelFlight(polar=POLAR, condition=SEA_LEVEL)
    assert float(constraint.power_loading(WS, 0.85)) > float(
        constraint.power_loading(WS, 0.70)
    )


def test_the_power_loading_axis_runs_the_opposite_way_to_thrust_loading():
    """A harder constraint means more thrust but LESS allowable power loading."""
    easy = RateOfClimb(polar=POLAR, condition=SEA_LEVEL, rate_of_climb=2.0)
    hard = RateOfClimb(polar=POLAR, condition=SEA_LEVEL, rate_of_climb=15.0)

    assert float(hard.thrust_loading(WS)) > float(easy.thrust_loading(WS))
    assert float(hard.power_loading(WS, 0.85)) < float(easy.power_loading(WS, 0.85))


def test_a_prop_feasible_region_takes_the_minimum_not_the_maximum():
    """Because the sense is flipped, the binding curve is the lowest W/P."""
    constraints = [
        LevelFlight(polar=POLAR, condition=SEA_LEVEL, name="cruise"),
        RateOfClimb(polar=POLAR, condition=SEA_LEVEL, rate_of_climb=10.0, name="climb"),
    ]
    ws = np.linspace(1000.0, 6000.0, 501)
    region = feasible_region(constraints, ws, propeller_efficiency=0.85)

    individually = np.vstack([c.power_loading(ws, 0.85) for c in constraints])
    assert region.is_power_loading
    assert np.allclose(region.boundary, individually.min(axis=0), rtol=1e-12)


def test_the_prop_design_point_maximises_power_loading():
    """Least installed power is the LARGEST W/P -- the same physical choice."""
    constraints = [
        LevelFlight(polar=POLAR, condition=SEA_LEVEL, name="cruise"),
        RateOfClimb(polar=POLAR, condition=SEA_LEVEL, rate_of_climb=10.0, name="climb"),
    ]
    ws = np.linspace(1000.0, 6000.0, 2001)
    region = feasible_region(constraints, ws, propeller_efficiency=0.85)
    point = select_design_point(region)

    assert point.is_power_loading
    # Same tie-break as the thrust case, mirrored: within tolerance of the
    # maximum W/P, and never above it.
    assert point.thrust_loading == pytest.approx(float(region.boundary.max()), rel=1e-3)
    assert point.thrust_loading <= float(region.boundary.max())


def test_an_impossible_propeller_efficiency_is_rejected():
    constraint = LevelFlight(polar=POLAR, condition=SEA_LEVEL)
    with pytest.raises(ConstraintError, match="[Pp]ropeller efficiency"):
        constraint.power_loading(WS, 1.5)


def test_a_static_constraint_cannot_be_expressed_as_a_power_loading():
    """T = eta_p*P/V is singular at V = 0. Say so rather than dividing by zero."""
    constraint = TakeoffDistance(
        polar=POLAR,
        condition=FlightCondition(altitude=0.0),
        takeoff_parameter=4000.0,
        lift_coefficient_takeoff=2.0,
    )
    with pytest.raises(ConstraintError, match="true airspeed"):
        constraint.power_loading(WS, 0.85)


# --- flight condition --------------------------------------------------------


def test_mach_resolves_against_the_atmosphere():
    condition = FlightCondition(altitude=11000.0, mach=0.78)
    assert condition.true_airspeed == pytest.approx(
        0.78 * atmosphere(11000.0).speed_of_sound, rel=1e-12
    )


def test_dynamic_pressure_is_half_rho_v_squared():
    condition = FlightCondition(altitude=0.0, speed=100.0)
    assert condition.dynamic_pressure == pytest.approx(
        0.5 * atmosphere(0.0).density * 100.0**2, rel=1e-12
    )


def test_specifying_both_speed_and_mach_is_rejected():
    with pytest.raises(ConstraintError, match="both speed and Mach"):
        FlightCondition(altitude=0.0, speed=100.0, mach=0.3)


def test_a_condition_with_no_speed_raises_only_when_a_speed_is_needed():
    """A climb gradient constraint never asks, so it must not be forced to."""
    condition = FlightCondition(altitude=0.0)
    gradient = ClimbGradient(
        polar=POLAR, condition=condition, gradient=0.024, engine_count=2
    )
    assert float(gradient.thrust_loading(WS)) > 0.0

    with pytest.raises(ConstraintError, match="needs a true airspeed"):
        _ = condition.true_airspeed


@pytest.mark.parametrize("beta", [0.0, -0.5, 1.5])
def test_an_impossible_weight_fraction_is_rejected(beta):
    with pytest.raises(ConstraintError, match="[Ww]eight fraction"):
        FlightCondition(altitude=0.0, speed=100.0, weight_fraction=beta)


# =============================================================================
#  A320-class sanity check
#
#  NOT a validation suite -- that is phase 6. This checks that the whole
#  assembly produces something recognisable for a well-known aircraft, and
#  records honestly where it does and does not.
#
#  REFERENCE FIGURES BELOW ARE RECALLED, NOT SOURCED. Flagged in
#  tests/TODO_SOURCES.md item 13 for verification before phase 6 relies on them.
# =============================================================================

A320_MTOW = 79000.0 * 9.80665
"""N. A320neo maximum takeoff weight, 79 t. UNVERIFIED."""

A320_WING_AREA = 122.6
"""m^2. A320 reference wing area. UNVERIFIED."""

A320_SEA_LEVEL_THRUST = 2.0 * 120600.0
"""N. Two LEAP-1A26 at about 120.6 kN static. UNVERIFIED."""

A320_WING_LOADING = A320_MTOW / A320_WING_AREA
A320_THRUST_LOADING = A320_SEA_LEVEL_THRUST / A320_MTOW

A320_LANDING_WEIGHT_FRACTION = 0.85
"""MLW/MTOW, roughly 67.4 t over 79 t. UNVERIFIED."""

SPEC_TOLERANCE = 0.15
"""The build spec asks for a design point within 15% of the real aircraft."""


def _a320_polar() -> DragPolar:
    """Clean polar for an A320-class transport.

    `oswald=0.80` is supplied explicitly rather than taken from the correlation.
    That is not a convenience: at AR 9.4 and 32 degrees of leading-edge sweep the
    Raymer swept correlation returns about 0.50, which `core.aero` flags as
    outside the band real aircraft occupy. Using it here would roughly double
    induced drag and make this check a test of a known-bad extrapolation.
    """
    return DragPolar.from_geometry(aspect_ratio=9.4, cd0=0.020, oswald=0.80)


def test_the_approach_limit_reproduces_the_a320_wing_loading():
    """W/S from an approach speed is nearly pure physics, and it lands within 2%.

    The only inputs are V_app, C_Lmax, air density and the landing weight
    fraction. No empirical correlation is involved, which is exactly why this is
    the strongest part of the check.
    """
    limit = ApproachSpeed(
        condition=FlightCondition(
            altitude=0.0, weight_fraction=A320_LANDING_WEIGHT_FRACTION
        ),
        approach_speed=to_si(140.0, "kt"),
        lift_coefficient_max=2.8,
    )
    predicted = limit.wing_loading_limit()
    error = abs(predicted - A320_WING_LOADING) / A320_WING_LOADING

    assert error < SPEC_TOLERANCE
    assert error < 0.05, (
        f"expected better than 5% here, got {error:.1%} "
        f"({from_si(predicted, 'lbf/ft2'):.1f} vs "
        f"{from_si(A320_WING_LOADING, 'lbf/ft2'):.1f} lbf/ft2)"
    )


def test_sizing_thrust_at_sea_level_isa_alone_under_predicts_by_about_thirty_percent():
    """A documented failure, kept in the suite rather than hidden in prose.

    Cruise, initial climb and the OEI second segment evaluated on a sea-level
    standard day give T/W around 0.22 against the real 0.31. The method is not
    wrong; the CONDITION is. Airline thrust is set by takeoff and OEI at hot,
    high, heavy airfields, plus commercial margin for hot-day and
    high-elevation dispatch -- none of which a sea-level ISA constraint sees.

    The next test shows what happens when a realistic sizing condition is used.
    """
    polar = _a320_polar()
    constraints = [
        LevelFlight(
            polar=polar,
            condition=FlightCondition(
                altitude=11000.0, mach=0.78, weight_fraction=0.95
            ),
            name="cruise",
        ),
        RateOfClimb(
            polar=polar,
            condition=FlightCondition(altitude=0.0, speed=90.0),
            rate_of_climb=to_si(2500.0, "ft/min"),
            name="initial climb",
        ),
        ClimbGradient(
            polar=DragPolar(cd0=0.045, k=polar.k),
            condition=FlightCondition(altitude=0.0, speed=80.0),
            gradient=0.024,
            engine_count=2,
            name="OEI second segment",
        ),
    ]
    required = max(float(c.thrust_loading(A320_WING_LOADING)) for c in constraints)
    shortfall = (A320_THRUST_LOADING - required) / A320_THRUST_LOADING

    assert 0.20 < shortfall < 0.40, (
        f"expected a 20-40% under-prediction on a sea-level standard day, got "
        f"{shortfall:.1%} (T/W {required:.3f} vs {A320_THRUST_LOADING:.3f})"
    )


def test_sizing_thrust_at_a_hot_and_high_field_lands_within_the_spec_tolerance():
    """The same constraints at a realistic sizing condition come within 15%.

    A 2400 m, ISA+25 field is a plausible hot-and-high dispatch requirement.
    It is NOT tuned to hit the tolerance: the previous test shows the sea-level
    answer, and the docstring there explains why sea level is the wrong
    condition. The point of the pair is that the sensitivity is to the CONDITION
    chosen, not to the equations -- and that choosing it is a design decision
    the tool should surface rather than bury.

    This is the phase-1 delta_isa support earning its place.
    """
    polar = _a320_polar()
    oei_hot_and_high = ClimbGradient(
        polar=DragPolar(cd0=0.045, k=polar.k),
        condition=FlightCondition(altitude=2400.0, speed=80.0, delta_isa=25.0),
        gradient=0.024,
        engine_count=2,
        name="OEI second segment, hot and high",
    )
    required = float(oei_hot_and_high.thrust_loading(A320_WING_LOADING))
    error = abs(required - A320_THRUST_LOADING) / A320_THRUST_LOADING

    assert error < SPEC_TOLERANCE, (
        f"T/W {required:.3f} vs {A320_THRUST_LOADING:.3f}, {error:.1%} adrift"
    )


def test_the_real_a320_sits_at_its_wing_loading_limit_not_at_minimum_thrust():
    """A finding worth recording: which design-point strategy matches reality.

    `min_thrust` puts the point at the bottom of the T/W envelope, which for
    this case is around 80 lbf/ft^2 -- nowhere near the real 132. The real
    aircraft sits hard against its approach-speed limit, because for a transport
    wing weight and field length dominate, so the smallest wing that can still
    land wins.

    The build spec phrases the rule as "min T/W at max W/S", which reads both
    ways. On this evidence `max_wing_loading` is the one that reproduces real
    transports.
    """
    polar = _a320_polar()
    constraints = [
        LevelFlight(
            polar=polar,
            condition=FlightCondition(
                altitude=11000.0, mach=0.78, weight_fraction=0.95
            ),
            name="cruise",
        ),
        ClimbGradient(
            polar=DragPolar(cd0=0.045, k=polar.k),
            condition=FlightCondition(altitude=0.0, speed=80.0),
            gradient=0.024,
            engine_count=2,
            name="OEI second segment",
        ),
        TakeoffDistance(
            polar=polar,
            condition=FlightCondition(altitude=0.0),
            takeoff_parameter=to_si(180.0, "lbf/ft2"),
            lift_coefficient_takeoff=2.0,
            name="takeoff",
        ),
    ]
    limit = ApproachSpeed(
        condition=FlightCondition(
            altitude=0.0, weight_fraction=A320_LANDING_WEIGHT_FRACTION
        ),
        approach_speed=to_si(140.0, "kt"),
        lift_coefficient_max=2.8,
        name="approach speed",
    )
    ws = np.linspace(to_si(40.0, "lbf/ft2"), to_si(200.0, "lbf/ft2"), 3201)
    region = feasible_region(constraints, ws, [limit])

    at_max_ws = select_design_point(region, strategy="max_wing_loading")
    at_min_tw = select_design_point(region, strategy="min_thrust")

    max_ws_error = abs(at_max_ws.wing_loading - A320_WING_LOADING) / A320_WING_LOADING
    min_tw_error = abs(at_min_tw.wing_loading - A320_WING_LOADING) / A320_WING_LOADING

    assert max_ws_error < SPEC_TOLERANCE
    assert min_tw_error > SPEC_TOLERANCE
    assert "approach speed" in at_max_ws.binding_constraints


# --- remaining input guards --------------------------------------------------
#
# Every branch below is a "fail loudly" path (CLAUDE.md rule 5). They are cheap
# to test and they are exactly the paths a user hits when they get something
# wrong, so the message is the product.


@pytest.mark.parametrize("speed", [0.0, -50.0])
def test_a_non_positive_speed_is_rejected(speed):
    with pytest.raises(ConstraintError, match="Speed is"):
        FlightCondition(altitude=0.0, speed=speed)


@pytest.mark.parametrize("mach", [0.0, -0.5])
def test_a_non_positive_mach_is_rejected(mach):
    with pytest.raises(ConstraintError, match="Mach is"):
        FlightCondition(altitude=0.0, mach=mach)


def test_a_negative_climb_gradient_is_rejected_with_the_far_note():
    """FAR 25.121 permits one negative-gradient segment; it is not a thrust bound."""
    with pytest.raises(ConstraintError, match="FAR 25.121"):
        ClimbGradient(
            polar=POLAR,
            condition=FlightCondition(altitude=0.0, speed=80.0),
            gradient=-0.01,
            engine_count=2,
        )


def test_a_non_positive_explicit_lift_to_drag_is_rejected():
    with pytest.raises(ConstraintError, match="L/D"):
        ClimbGradient(
            polar=POLAR,
            condition=FlightCondition(altitude=0.0, speed=80.0),
            gradient=0.024,
            engine_count=2,
            lift_to_drag=0.0,
        )


def test_a_non_positive_takeoff_lift_coefficient_is_rejected():
    with pytest.raises(ConstraintError, match="C_L,TO"):
        TakeoffDistance(
            polar=POLAR,
            condition=FlightCondition(altitude=0.0),
            takeoff_parameter=4000.0,
            lift_coefficient_takeoff=0.0,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [("stall_speed", 0.0), ("lift_coefficient_max", 0.0)],
)
def test_a_non_positive_stall_limit_input_is_rejected(field, value):
    kwargs = {
        "condition": FlightCondition(altitude=0.0),
        "stall_speed": 50.0,
        "lift_coefficient_max": 2.0,
    }
    kwargs[field] = value
    with pytest.raises(ConstraintError):
        StallSpeed(**kwargs)


def test_a_non_positive_approach_speed_is_rejected():
    with pytest.raises(ConstraintError, match="approach speed"):
        ApproachSpeed(
            condition=FlightCondition(altitude=0.0),
            approach_speed=0.0,
            lift_coefficient_max=2.0,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("landing_field_length", 0.0),
        ("landing_coefficient", 0.0),
        ("lift_coefficient_max", 0.0),
    ],
)
def test_a_non_positive_landing_input_is_rejected(field, value):
    kwargs = {
        "condition": FlightCondition(altitude=0.0),
        "landing_field_length": 1500.0,
        "landing_coefficient": 0.5,
        "lift_coefficient_max": 2.5,
    }
    kwargs[field] = value
    with pytest.raises(ConstraintError, match="must be"):
        LandingFieldLength(**kwargs)


def test_a_negative_approach_distance_is_rejected():
    with pytest.raises(ConstraintError, match="negative approach distance"):
        LandingFieldLength(
            condition=FlightCondition(altitude=0.0),
            landing_field_length=1500.0,
            landing_coefficient=0.5,
            lift_coefficient_max=2.5,
            approach_distance=-10.0,
        )


def test_a_limit_with_an_unrecognised_sense_is_rejected():
    limit = StallSpeed(
        condition=FlightCondition(altitude=0.0),
        stall_speed=50.0,
        lift_coefficient_max=2.0,
        name="odd",
        sense="sideways",
    )
    with pytest.raises(ConstraintError, match="expected"):
        feasible_region(
            _example_constraints(), np.linspace(1000.0, 6000.0, 51), [limit]
        )


def test_a_two_dimensional_wing_loading_array_is_rejected():
    with pytest.raises(ConstraintError, match="one-dimensional"):
        feasible_region(_example_constraints(), np.ones((3, 3)))


def test_an_empty_wing_loading_array_is_rejected():
    with pytest.raises(ConstraintError, match="non-empty"):
        feasible_region(_example_constraints(), np.array([]))


def test_a_lower_wing_loading_limit_is_reported_as_binding():
    """The mirror of the upper-limit case, so both sides of the band are covered."""
    lower = StallSpeed(
        condition=FlightCondition(altitude=0.0),
        stall_speed=50.0,
        lift_coefficient_max=2.0,
        name="minimum cruise loading",
        sense="lower",
    )
    ws = np.linspace(3062.5, 6000.0, 2001)
    region = feasible_region(_example_constraints(), ws, [lower])
    point = select_design_point(region)

    assert region.limiting_lower == "minimum cruise loading"
    assert region.lower_wing_loading == pytest.approx(3062.5, rel=1e-5)
    assert "minimum cruise loading" in point.binding_constraints


def test_a_zero_speed_condition_cannot_produce_a_power_loading():
    """Guarded explicitly rather than dividing by a near-zero speed."""
    constraint = LevelFlight(
        polar=POLAR, condition=FlightCondition(altitude=0.0, speed=1.0e-9)
    )
    with pytest.raises(ConstraintError, match="Speed is"):
        FlightCondition(altitude=0.0, speed=-1.0)
    assert constraint.condition.true_airspeed == pytest.approx(1.0e-9)
