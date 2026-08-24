"""Tests for `core.mission`.

PROVENANCE
----------
There are no empirical constants in `core.mission`, so there is nothing here to
cite a table for. The Breguet forms are physics, and they are tested three ways,
none of which is "compare against what the code produced":

1. Hand-worked exponents. The arithmetic is arranged so the exponent is an exact
   simple fraction (-1/7, -0.03) that can be checked by eye.
2. Structural invariance. Each form must be blind to the variables it does not
   contain -- a prop cruise fraction that changes when the speed changes has a
   stray V in it. These catch the classic prop-branch unit error.
3. Cross-consistency between the four forms. A cruise of range R at speed V
   takes time R/V, so the cruise fraction MUST equal the loiter fraction at that
   endurance, for both jet and prop. Deriving one form wrongly breaks this even
   if the wrong form looks plausible on its own.

Test 3 is the strongest of the three: the jet and prop, cruise and loiter forms
have different variables in different places, and only the correct four satisfy
it simultaneously.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pytest

from core.atmosphere import atmosphere
from core.exceptions import MissionSpecificationError
from core.mission import (
    TRAPPED_FUEL_ALLOWANCE,
    Climb,
    Cruise,
    Dash,
    Descent,
    Land,
    Loiter,
    Mission,
    PayloadDrop,
    Propulsion,
    Reserve,
    Segment,
    SizingContext,
    Takeoff,
    Warmup,
)

JET = SizingContext(propulsion=Propulsion.JET, tsfc=1.5e-4)
"""A jet at 1.5e-4 1/s, which is about 0.54 lb/(lbf*hr) -- a plausible turbofan."""

PROP = SizingContext(
    propulsion=Propulsion.PROP,
    bsfc=1.6e-6,
    propeller_efficiency=0.8,
)
"""A prop at 1.6e-6 1/m, which is about 0.97 lb/(hp*hr), and eta_p = 0.8."""


# --- jet cruise --------------------------------------------------------------


def test_jet_cruise_matches_the_hand_worked_exponent():
    """W_out/W_in = exp(-R*C/(V*L/D)).

    R = 1e6 m, C = 1.5e-4 1/s, V = 250 m/s, L/D = 16:
        exponent = -(1e6 * 1.5e-4) / (250 * 16) = -150/4000 = -0.0375
    """
    segment = Cruise(range=1.0e6, speed=250.0, lift_to_drag=16.0)

    assert segment.weight_fraction(JET) == pytest.approx(math.exp(-0.0375), rel=1e-12)
    assert segment.weight_fraction(JET) == pytest.approx(0.96319, rel=1e-5)


def test_jet_cruise_fraction_is_unchanged_when_range_and_sfc_trade_off():
    """Only the product R*C enters, so doubling one and halving the other is a no-op."""
    a = Cruise(range=1.0e6, speed=250.0, lift_to_drag=16.0, tsfc=1.5e-4)
    b = Cruise(range=2.0e6, speed=250.0, lift_to_drag=16.0, tsfc=0.75e-4)

    assert a.weight_fraction(JET) == pytest.approx(b.weight_fraction(JET), rel=1e-12)


def test_doubling_jet_cruise_range_squares_the_weight_fraction():
    """exp(-2x) = exp(-x)^2. Catches a range that has been applied linearly."""
    short = Cruise(range=1.0e6, speed=250.0, lift_to_drag=16.0)
    long = Cruise(range=2.0e6, speed=250.0, lift_to_drag=16.0)

    assert long.weight_fraction(JET) == pytest.approx(
        short.weight_fraction(JET) ** 2, rel=1e-12
    )


def test_jet_cruise_needs_a_speed():
    """The jet cruise form contains V, so omitting it must fail loudly."""
    segment = Cruise(range=1.0e6, lift_to_drag=16.0)
    with pytest.raises(MissionSpecificationError, match="true airspeed"):
        segment.weight_fraction(JET)


# --- prop cruise: the branch that breaks -------------------------------------


def test_prop_cruise_matches_the_hand_worked_exponent():
    """W_out/W_in = exp(-R*C_bhp/(eta_p * L/D)). No V.

    R = 1e6 m, C_bhp = 1.6e-6 1/m, eta_p = 0.8, L/D = 14:
        exponent = -(1e6 * 1.6e-6) / (0.8 * 14) = -1.6/11.2 = -1/7
    """
    segment = Cruise(range=1.0e6, lift_to_drag=14.0)

    assert segment.weight_fraction(PROP) == pytest.approx(
        math.exp(-1.0 / 7.0), rel=1e-12
    )
    assert segment.weight_fraction(PROP) == pytest.approx(0.866878, rel=1e-6)


def test_prop_cruise_is_blind_to_speed():
    """BSFC in 1/m already carries the per-distance dimension.

    If a V has crept into the prop cruise form -- by copying the jet form and
    swapping the SFC -- this test fails. It is the single most valuable
    assertion in the file.
    """
    slow = Cruise(range=1.0e6, speed=80.0, lift_to_drag=14.0)
    fast = Cruise(range=1.0e6, speed=200.0, lift_to_drag=14.0)
    unspecified = Cruise(range=1.0e6, lift_to_drag=14.0)

    assert slow.weight_fraction(PROP) == pytest.approx(
        fast.weight_fraction(PROP), rel=1e-12
    )
    assert slow.weight_fraction(PROP) == pytest.approx(
        unspecified.weight_fraction(PROP), rel=1e-12
    )


def test_prop_cruise_needs_a_propeller_efficiency():
    context = SizingContext(propulsion=Propulsion.PROP, bsfc=1.6e-6)
    segment = Cruise(range=1.0e6, lift_to_drag=14.0)

    with pytest.raises(MissionSpecificationError, match="propeller efficiency"):
        segment.weight_fraction(context)


def test_prop_cruise_needs_a_bsfc_not_a_tsfc():
    """A prop context carrying only a TSFC is a units error, and must not work."""
    context = SizingContext(
        propulsion=Propulsion.PROP, tsfc=1.5e-4, propeller_efficiency=0.8
    )
    segment = Cruise(range=1.0e6, lift_to_drag=14.0)

    with pytest.raises(MissionSpecificationError, match="brake specific"):
        segment.weight_fraction(context)


def test_implausible_propeller_efficiency_is_rejected():
    segment = Cruise(range=1.0e6, lift_to_drag=14.0, propeller_efficiency=1.4)
    with pytest.raises(MissionSpecificationError, match="must be in"):
        segment.weight_fraction(PROP)


# --- loiter ------------------------------------------------------------------


def test_jet_loiter_matches_the_hand_worked_exponent():
    """W_out/W_in = exp(-E*C/(L/D)). No V.

    E = 3600 s, C = 1.5e-4 1/s, L/D = 18:
        exponent = -(3600 * 1.5e-4) / 18 = -0.54/18 = -0.03
    """
    segment = Loiter(endurance=3600.0, lift_to_drag=18.0)

    assert segment.weight_fraction(JET) == pytest.approx(math.exp(-0.03), rel=1e-12)
    assert segment.weight_fraction(JET) == pytest.approx(0.970446, rel=1e-6)


def test_jet_loiter_is_blind_to_speed():
    """The jet endurance form has no V -- holding slower does not save fuel here."""
    slow = Loiter(endurance=3600.0, speed=100.0, lift_to_drag=18.0)
    fast = Loiter(endurance=3600.0, speed=250.0, lift_to_drag=18.0)

    assert slow.weight_fraction(JET) == pytest.approx(
        fast.weight_fraction(JET), rel=1e-12
    )


def test_prop_loiter_matches_the_hand_worked_exponent():
    """W_out/W_in = exp(-E*C_bhp*V/(eta_p * L/D)). This one DOES need V.

    E = 3600 s, C_bhp = 1.6e-6 1/m, V = 100 m/s, eta_p = 0.8, L/D = 14:
        exponent = -(3600 * 1.6e-6 * 100) / (0.8 * 14) = -0.576/11.2
    """
    segment = Loiter(endurance=3600.0, speed=100.0, lift_to_drag=14.0)
    expected_exponent = -(3600.0 * 1.6e-6 * 100.0) / (0.8 * 14.0)

    assert segment.weight_fraction(PROP) == pytest.approx(
        math.exp(expected_exponent), rel=1e-12
    )


def test_prop_loiter_does_depend_on_speed():
    """Exactly the reverse of prop cruise. Both follow from the SFC dimensions.

    A prop holding slower burns less fuel per hour, which is why loiter speed is
    a design variable for a patrol aircraft and cruise speed is not, for fuel.
    """
    slow = Loiter(endurance=3600.0, speed=80.0, lift_to_drag=14.0)
    fast = Loiter(endurance=3600.0, speed=200.0, lift_to_drag=14.0)

    assert slow.weight_fraction(PROP) > fast.weight_fraction(PROP)


def test_prop_loiter_needs_a_speed():
    segment = Loiter(endurance=3600.0, lift_to_drag=14.0)
    with pytest.raises(MissionSpecificationError, match="true airspeed"):
        segment.weight_fraction(PROP)


# --- the cross-consistency check ---------------------------------------------


@pytest.mark.parametrize("context", [JET, PROP], ids=["jet", "prop"])
def test_cruise_of_range_r_equals_loiter_for_time_r_over_v(context):
    """A cruise at V over R takes R/V seconds and must burn identically.

    All four Breguet forms are pinned by this simultaneously:

        jet cruise   exp(-R*C/(V*L/D))       ==  jet loiter   exp(-E*C/(L/D))
        prop cruise  exp(-R*C/(eta*L/D))     ==  prop loiter  exp(-E*C*V/(eta*L/D))

    with E = R/V. Substituting shows both identities collapse to the same
    expression -- but only if all four forms are right. Get any single one wrong
    and this fails for that propulsion type.
    """
    speed = 200.0
    range_m = 1.5e6
    endurance_s = range_m / speed
    lift_to_drag = 15.0

    cruise = Cruise(range=range_m, speed=speed, lift_to_drag=lift_to_drag)
    loiter = Loiter(endurance=endurance_s, speed=speed, lift_to_drag=lift_to_drag)

    assert cruise.weight_fraction(context) == pytest.approx(
        loiter.weight_fraction(context), rel=1e-12
    )


# --- speed from Mach number --------------------------------------------------


def test_mach_and_altitude_resolve_through_the_atmosphere_model():
    """M0.78 at 11 km must give 0.78 * the speed of sound there."""
    segment = Cruise(range=1.0e6, mach=0.78, altitude=11000.0, lift_to_drag=16.0)
    expected_speed = 0.78 * atmosphere(11000.0).speed_of_sound

    assert segment.resolve_speed(JET) == pytest.approx(expected_speed, rel=1e-12)
    assert segment.resolve_speed(JET) == pytest.approx(0.78 * 295.07, rel=1e-4)


def test_the_same_mach_is_a_slower_true_airspeed_lower_down():
    """The speed of sound falls with temperature, so M0.78 is slower at altitude."""
    high = Cruise(range=1.0e6, mach=0.78, altitude=11000.0, lift_to_drag=16.0)
    low = Cruise(range=1.0e6, mach=0.78, altitude=0.0, lift_to_drag=16.0)

    assert high.resolve_speed(JET) < low.resolve_speed(JET)


def test_mach_resolution_respects_the_isa_deviation():
    """A hot day raises the speed of sound, so the same Mach is a faster TAS."""
    hot = SizingContext(propulsion=Propulsion.JET, tsfc=1.5e-4, delta_isa=20.0)
    segment = Cruise(range=1.0e6, mach=0.78, altitude=5000.0, lift_to_drag=16.0)

    assert segment.resolve_speed(hot) > segment.resolve_speed(JET)


def test_specifying_both_speed_and_mach_is_rejected():
    with pytest.raises(MissionSpecificationError, match="both speed and Mach"):
        Cruise(range=1.0e6, speed=230.0, mach=0.78, lift_to_drag=16.0)


def test_mach_without_altitude_is_rejected():
    with pytest.raises(MissionSpecificationError, match="no\n?\\s*altitude|altitude"):
        Cruise(range=1.0e6, mach=0.78, lift_to_drag=16.0)


# --- historical-fraction segments --------------------------------------------


def test_historical_fraction_segments_return_their_fraction_unchanged():
    """They are table lookups: no dependence on aircraft parameters at all."""
    for segment in (
        Warmup(fraction=0.97),
        Takeoff(fraction=0.985),
        Climb(fraction=0.98),
        Descent(fraction=0.99),
        Land(fraction=0.995),
    ):
        assert segment.weight_fraction(JET) == segment.fraction
        assert segment.weight_fraction(PROP) == segment.fraction


def test_historical_fraction_segments_carry_distinct_labels():
    """The breakdown has to be readable, so each phase names itself."""
    labels = {
        Warmup(fraction=0.97).label,
        Takeoff(fraction=0.985).label,
        Climb(fraction=0.98).label,
        Descent(fraction=0.99).label,
        Land(fraction=0.995).label,
    }
    assert len(labels) == 5


@pytest.mark.parametrize("bad", [0.0, -0.1, 1.5])
def test_an_impossible_historical_fraction_is_rejected_at_construction(bad):
    with pytest.raises(MissionSpecificationError, match="not in"):
        Climb(fraction=bad)


def test_the_module_ships_no_default_historical_fractions():
    """CLAUDE.md rule 2: an unsourced empirical value must not be the easy path.

    `fraction` is a required argument precisely so nobody can write `Climb()`
    and silently pick up a number nobody checked.
    """
    with pytest.raises(TypeError):
        Climb()  # type: ignore[call-arg]


# --- the mission chain -------------------------------------------------------


def _simple_jet_mission() -> Mission:
    return Mission(
        segments=(
            Warmup(fraction=0.97),
            Takeoff(fraction=0.985),
            Climb(fraction=0.98),
            Cruise(range=2.0e6, speed=230.0, lift_to_drag=16.0),
            Loiter(endurance=1800.0, lift_to_drag=18.0),
            Descent(fraction=0.99),
            Land(fraction=0.995),
        )
    )


def test_mission_weight_fraction_is_the_product_of_the_segment_fractions():
    mission = _simple_jet_mission()
    result = mission.evaluate(1.0e6, JET)

    expected = 1.0
    for segment in mission.segments:
        expected *= segment.weight_fraction(JET)

    assert result.mission_weight_fraction == pytest.approx(expected, rel=1e-12)


def test_final_weight_equals_takeoff_weight_times_the_mission_fraction():
    """True only for a drop-free mission -- which is the point of the next test."""
    result = _simple_jet_mission().evaluate(1.0e6, JET)
    assert result.final_weight == pytest.approx(
        1.0e6 * result.mission_weight_fraction, rel=1e-12
    )


def test_fuel_fraction_reduces_to_the_textbook_form_without_a_drop():
    """W_f/W_0 = 1.06 * (1 - W_x/W_0) when nothing is dropped.

    The implementation computes 1.06 * (fuel burned)/W0 instead, which is the
    more general statement. This asserts the two agree where the textbook form
    is valid, so the generalisation has not changed the drop-free answer.
    """
    result = _simple_jet_mission().evaluate(1.0e6, JET)
    textbook = TRAPPED_FUEL_ALLOWANCE * (1.0 - result.mission_weight_fraction)

    assert result.fuel_fraction == pytest.approx(textbook, rel=1e-12)


def test_fuel_fraction_is_independent_of_takeoff_weight_without_a_drop():
    """A pure-fraction mission scales, so the W0 loop sees a constant here."""
    mission = _simple_jet_mission()
    small = mission.evaluate(1.0e5, JET).fuel_fraction
    large = mission.evaluate(1.0e7, JET).fuel_fraction

    assert small == pytest.approx(large, rel=1e-12)


def test_every_segment_record_closes_its_own_weight_balance():
    """weight_in - weight_out == fuel_burned + payload_dropped, per segment."""
    result = _simple_jet_mission().evaluate(1.0e6, JET)
    for record in result.segments:
        assert record.weight_in - record.weight_out == pytest.approx(
            record.fuel_burned + record.payload_dropped, rel=1e-12, abs=1e-9
        )


def test_the_breakdown_is_contiguous():
    """Each segment must start where the previous one ended."""
    result = _simple_jet_mission().evaluate(1.0e6, JET)
    assert result.segments[0].weight_in == pytest.approx(1.0e6)
    for previous, current in zip(result.segments, result.segments[1:], strict=False):
        assert current.weight_in == pytest.approx(previous.weight_out, rel=1e-12)
    assert result.segments[-1].weight_out == pytest.approx(result.final_weight)


def test_segments_are_flown_in_the_order_given():
    """Reordering must change the answer -- otherwise the list is decorative."""
    forward = Mission(
        segments=(
            Cruise(range=2.0e6, speed=230.0, lift_to_drag=16.0),
            PayloadDrop(weight=5.0e4),
            Cruise(range=2.0e6, speed=230.0, lift_to_drag=16.0),
        )
    )
    dropped_first = Mission(
        segments=(
            PayloadDrop(weight=5.0e4),
            Cruise(range=2.0e6, speed=230.0, lift_to_drag=16.0),
            Cruise(range=2.0e6, speed=230.0, lift_to_drag=16.0),
        )
    )

    assert forward.evaluate(1.0e6, JET).final_weight != pytest.approx(
        dropped_first.evaluate(1.0e6, JET).final_weight, rel=1e-6
    )


def test_with_segments_returns_a_new_mission_and_leaves_the_original_alone():
    original = _simple_jet_mission()
    shortened = original.with_segments(original.segments[:3])

    assert len(original.segments) == 7
    assert len(shortened.segments) == 3


# --- payload drop ------------------------------------------------------------


def test_a_payload_drop_removes_weight_without_burning_fuel():
    mission = Mission(segments=(PayloadDrop(weight=2.5e5),))
    result = mission.evaluate(1.0e6, JET)

    assert result.final_weight == pytest.approx(7.5e5, rel=1e-12)
    assert result.burned_fuel == pytest.approx(0.0, abs=1e-9)
    assert result.payload_dropped == pytest.approx(2.5e5, rel=1e-12)
    assert result.fuel_fraction == pytest.approx(0.0, abs=1e-12)


def test_a_dropped_store_is_not_counted_as_fuel():
    """The whole reason the chain walks absolute weights.

    A pure-fraction model would book the drop as burned fuel and size the tanks
    for it. Here `mission_weight_fraction` still falls, but `fuel_fraction`
    counts only what was actually burned.
    """
    mission = Mission(
        segments=(
            Cruise(range=2.0e6, speed=230.0, lift_to_drag=16.0),
            PayloadDrop(weight=1.0e5),
            Cruise(range=2.0e6, speed=230.0, lift_to_drag=16.0),
        )
    )
    result = mission.evaluate(1.0e6, JET)

    naive = TRAPPED_FUEL_ALLOWANCE * (1.0 - result.mission_weight_fraction)
    assert result.fuel_fraction < naive
    assert result.burned_fuel == pytest.approx(
        1.0e6 - result.final_weight - 1.0e5, rel=1e-9
    )


def test_fuel_fraction_depends_on_takeoff_weight_once_a_drop_is_present():
    """A drop is an absolute weight, so it does not scale with W0.

    This is why `Mission.evaluate` takes a W0 at all, and why the sizing loop
    re-evaluates the mission each pass instead of caching a fuel fraction.
    """
    mission = Mission(
        segments=(
            Cruise(range=2.0e6, speed=230.0, lift_to_drag=16.0),
            PayloadDrop(weight=1.0e5),
            Cruise(range=2.0e6, speed=230.0, lift_to_drag=16.0),
        )
    )

    assert mission.evaluate(5.0e5, JET).fuel_fraction != pytest.approx(
        mission.evaluate(5.0e6, JET).fuel_fraction, rel=1e-6
    )


def test_dropping_more_than_the_aircraft_weighs_is_rejected():
    mission = Mission(segments=(PayloadDrop(weight=2.0e6),))
    with pytest.raises(MissionSpecificationError, match="weighs only"):
        mission.evaluate(1.0e6, JET)


def test_a_negative_payload_drop_is_rejected():
    with pytest.raises(MissionSpecificationError, match="To ADD weight"):
        PayloadDrop(weight=-100.0)


def test_payload_drop_has_no_meaningful_weight_fraction():
    with pytest.raises(MissionSpecificationError, match="absolute weight"):
        PayloadDrop(weight=1000.0).weight_fraction(JET)


# --- reserve accounting ------------------------------------------------------


def test_reserve_fuel_is_reported_separately_from_trip_fuel():
    mission = Mission(
        segments=(
            Cruise(range=2.0e6, speed=230.0, lift_to_drag=16.0),
            Reserve(endurance=2700.0, lift_to_drag=18.0),
        )
    )
    result = mission.evaluate(1.0e6, JET)

    assert result.trip_fuel > 0.0
    assert result.reserve_fuel > 0.0
    assert result.burned_fuel == pytest.approx(
        result.trip_fuel + result.reserve_fuel, rel=1e-12
    )


def test_a_reserve_is_physically_a_loiter():
    """Same equation, different accounting. FAR reserves are hold times."""
    reserve = Reserve(endurance=2700.0, lift_to_drag=18.0)
    loiter = Loiter(endurance=2700.0, lift_to_drag=18.0)

    assert reserve.weight_fraction(JET) == pytest.approx(
        loiter.weight_fraction(JET), rel=1e-12
    )
    assert reserve.is_reserve
    assert not loiter.is_reserve


def test_a_dash_is_a_cruise_with_a_different_label():
    dash = Dash(range=5.0e5, speed=300.0, lift_to_drag=9.0)
    cruise = Cruise(range=5.0e5, speed=300.0, lift_to_drag=9.0)

    assert dash.weight_fraction(JET) == pytest.approx(
        cruise.weight_fraction(JET), rel=1e-12
    )
    assert dash.label != cruise.label


# --- trapped fuel allowance --------------------------------------------------


def test_the_trapped_fuel_allowance_is_applied_once():
    mission = _simple_jet_mission()
    result = mission.evaluate(1.0e6, JET)

    assert result.fuel_weight == pytest.approx(
        TRAPPED_FUEL_ALLOWANCE * result.burned_fuel, rel=1e-12
    )


def test_the_trapped_fuel_allowance_can_be_overridden():
    """It is a default, not a law -- W0 sensitivity to it is worth studying."""
    segments = _simple_jet_mission().segments
    standard = Mission(segments=segments).evaluate(1.0e6, JET)
    generous = Mission(segments=segments, trapped_fuel_allowance=1.15).evaluate(
        1.0e6, JET
    )

    assert generous.fuel_fraction > standard.fuel_fraction
    assert generous.fuel_fraction / standard.fuel_fraction == pytest.approx(
        1.15 / TRAPPED_FUEL_ALLOWANCE, rel=1e-12
    )


def test_an_allowance_below_one_is_rejected():
    """The aircraft must at minimum carry the fuel it burns."""
    with pytest.raises(MissionSpecificationError, match="below 1.0"):
        Mission(segments=(Climb(fraction=0.98),), trapped_fuel_allowance=0.9)


# --- failing loudly ----------------------------------------------------------


def test_an_empty_mission_is_rejected():
    with pytest.raises(MissionSpecificationError, match="no segments"):
        Mission().evaluate(1.0e6, JET)


def test_a_non_positive_takeoff_weight_is_rejected():
    with pytest.raises(MissionSpecificationError, match="must be positive"):
        _simple_jet_mission().evaluate(0.0, JET)


def test_a_range_that_underflows_the_exponential_is_rejected():
    """An absurd range drives exp() to exactly 0.0, which must not pass through.

    A zero-weight aircraft is the kind of value that would propagate into the
    sizing loop and produce a division by zero several modules away from the
    mistake, so it is caught where it is made.
    """
    mission = Mission(segments=(Cruise(range=1.0e10, speed=230.0, lift_to_drag=2.0),))
    with pytest.raises(MissionSpecificationError, match="burns the aircraft down"):
        mission.evaluate(1.0e6, JET)


def test_a_merely_extreme_segment_is_left_for_the_sizing_loop_to_reject():
    """Deliberately NOT caught here: 99.99% burned is absurd but not ill-defined.

    `core.mission` guards against values that are not numbers -- non-finite,
    zero, or weight gain. Judging whether a fuel fraction is achievable is the
    sizing loop's job, and it does it properly: a fuel fraction above 1 makes
    the W0 denominator negative and raises `DesignInfeasibleError` with a
    message about the design rather than about arithmetic.

    Picking an arbitrary "implausibly small" threshold here would duplicate that
    check in a worse place and could reject a legitimate extreme design.
    """
    mission = Mission(segments=(Cruise(range=5.0e7, speed=230.0, lift_to_drag=2.0),))
    result = mission.evaluate(1.0e6, JET)

    assert 0.0 < result.final_weight < 1.0
    assert result.fuel_fraction > 1.0  # the sizing loop will reject this


def test_a_negative_range_is_rejected():
    with pytest.raises(MissionSpecificationError, match="negative range"):
        Cruise(range=-1.0, speed=230.0, lift_to_drag=16.0)


def test_a_negative_endurance_is_rejected():
    with pytest.raises(MissionSpecificationError, match="negative endurance"):
        Loiter(endurance=-1.0, lift_to_drag=16.0)


@pytest.mark.parametrize("bad", [0.0, -5.0])
def test_a_non_positive_lift_to_drag_is_rejected(bad):
    with pytest.raises(MissionSpecificationError, match="must be positive"):
        Cruise(range=1.0e6, speed=230.0, lift_to_drag=bad)


def test_a_missing_tsfc_names_the_offending_segment():
    """Error messages have to say which segment, or a long mission is a hunt."""
    bare = SizingContext(propulsion=Propulsion.JET)
    segment = Cruise(range=1.0e6, speed=230.0, lift_to_drag=16.0, label="outbound")

    with pytest.raises(MissionSpecificationError, match="outbound"):
        segment.weight_fraction(bare)


# --- per-segment overrides ---------------------------------------------------


def test_a_segment_override_beats_the_context_default():
    """Cruise and loiter rarely run at the same SFC, so overrides must win."""
    thirsty = Cruise(range=1.0e6, speed=250.0, lift_to_drag=16.0, tsfc=3.0e-4)
    default = Cruise(range=1.0e6, speed=250.0, lift_to_drag=16.0)

    assert thirsty.weight_fraction(JET) < default.weight_fraction(JET)


def test_a_context_with_no_defaults_works_if_every_segment_overrides():
    bare = SizingContext(propulsion=Propulsion.PROP)
    mission = Mission(
        segments=(
            Cruise(
                range=1.0e6,
                lift_to_drag=14.0,
                bsfc=1.6e-6,
                propeller_efficiency=0.8,
            ),
        )
    )
    assert mission.evaluate(1.0e6, bare).fuel_fraction > 0.0


# --- the outcome guards, exercised with a deliberately broken segment --------
#
# These branches cannot be reached through the public segment classes, which
# validate their own inputs. They exist to catch a future segment type that does
# not -- so they are tested with a segment written specifically to misbehave.


@dataclass(frozen=True)
class _BrokenSegment(Segment):
    """A segment that returns whatever it is told to. For guard testing only."""

    returned_fraction: float
    label: str = "broken"

    def weight_fraction(self, state: SizingContext) -> float:
        return self.returned_fraction


def test_a_segment_returning_a_non_finite_fraction_is_caught():
    mission = Mission(segments=(_BrokenSegment(returned_fraction=math.nan),))
    with pytest.raises(MissionSpecificationError, match="non-finite weight"):
        mission.evaluate(1.0e6, JET)


def test_a_segment_that_gains_weight_is_caught():
    """A fraction above 1 means the aircraft landed heavier than it took off."""
    mission = Mission(segments=(_BrokenSegment(returned_fraction=1.2),))
    with pytest.raises(MissionSpecificationError, match="ends heavier"):
        mission.evaluate(1.0e6, JET)


def test_a_segment_returning_exactly_zero_is_caught():
    mission = Mission(segments=(_BrokenSegment(returned_fraction=0.0),))
    with pytest.raises(MissionSpecificationError, match="burns the aircraft down"):
        mission.evaluate(1.0e6, JET)


def test_the_guard_names_the_segment_index_and_label():
    """In a ten-segment mission, "a segment failed" is not actionable."""
    mission = Mission(
        segments=(
            Climb(fraction=0.98),
            _BrokenSegment(returned_fraction=2.0, label="suspect leg"),
        )
    )
    with pytest.raises(MissionSpecificationError, match=r"Segment 1 \('suspect leg'\)"):
        mission.evaluate(1.0e6, JET)
