"""Tests for the Tier-2 validation harness.

These test the HARNESS, not the accuracy. Asserting that the MQ-9 comes out at
3.68 would freeze in today's reference data and turn a diagnostic into a
regression test of its own inputs -- the opposite of what the suite is for.

What is worth pinning down:

* the C_Lmax inversion is correct, checked by round-tripping it through
  `core.constraints` rather than by comparing to a stored number
* the report is honest about what is blocked and what is unverified
* the check is sensitive enough to catch the class of error it caught on the
  MQ-9 row, which is the whole justification for framing it backwards
"""

from __future__ import annotations

import math

import pytest

from core.constraints import ApproachSpeed, FlightCondition
from validation.aircraft import REFERENCE_AIRCRAFT, Reference, by_key
from validation.run import evaluate, implied_clmax, report, thrust_floor

# --- the reference data ------------------------------------------------------


def test_every_aircraft_from_the_build_spec_is_present():
    """GA single, twin turboprop, jet transport, long-range, UAV."""
    keys = {aircraft.key for aircraft in REFERENCE_AIRCRAFT}
    assert keys == {"c172s", "atr72", "a320neo", "g650", "mq9"}


def test_the_five_roles_span_the_classes_the_spec_asked_for():
    roles = " ".join(a.role for a in REFERENCE_AIRCRAFT).lower()
    for expected in ("ga single", "turboprop", "jet transport", "long range", "uav"):
        assert expected in roles


@pytest.mark.parametrize("aircraft", REFERENCE_AIRCRAFT, ids=lambda a: a.key)
def test_every_reference_figure_carries_a_source(aircraft):
    """CLAUDE.md rule 2, applied to the reference data as well as the method.

    A validation suite is only as good as what it validates against.
    """
    for name in (
        "maximum_takeoff_weight",
        "wing_area",
        "span",
        "stall_or_approach_speed",
        "landing_weight_fraction",
    ):
        reference = getattr(aircraft, name)
        assert reference.source, f"{aircraft.key}.{name} has no source"
        assert len(reference.source) > 20, f"{aircraft.key}.{name} source is thin"


@pytest.mark.parametrize("aircraft", REFERENCE_AIRCRAFT, ids=lambda a: a.key)
def test_unverified_figures_say_so_in_their_source(aircraft):
    for name in aircraft.unverified_fields():
        reference = getattr(aircraft, name)
        assert "UNVERIFIED" in reference.source or "DERIVED" in reference.source


@pytest.mark.parametrize("aircraft", REFERENCE_AIRCRAFT, ids=lambda a: a.key)
def test_every_reference_figure_is_physically_positive(aircraft):
    assert aircraft.maximum_takeoff_weight.value > 0
    assert aircraft.wing_area.value > 0
    assert aircraft.span.value > 0
    assert aircraft.stall_or_approach_speed.value > 0
    assert 0.0 < aircraft.landing_weight_fraction.value <= 1.0


@pytest.mark.parametrize("aircraft", REFERENCE_AIRCRAFT, ids=lambda a: a.key)
def test_aspect_ratio_is_consistent_with_span_and_area(aircraft):
    """AR = b^2/S. Catches a unit slip in either of the two inputs."""
    assert aircraft.aspect_ratio == pytest.approx(
        aircraft.span.value**2 / aircraft.wing_area.value, rel=1e-12
    )
    assert 5.0 < aircraft.aspect_ratio < 40.0, (
        f"{aircraft.key} has AR {aircraft.aspect_ratio:.1f}, which is outside "
        "anything that flies -- check the span and wing area"
    )


def test_the_uav_sits_outside_the_fitted_range_of_the_correlations():
    """It is in the set precisely to break them.

    CLAUDE.md names AR > 25 as a validity guard; at 20 the Reaper is close
    enough to that edge, and far enough above every other aircraft here, to be
    the row that should misbehave once Table 3.1 is entered.
    """
    reaper = by_key("mq9")
    others = [a.aspect_ratio for a in REFERENCE_AIRCRAFT if a.key != "mq9"]

    assert reaper.aspect_ratio > 18.0
    assert reaper.aspect_ratio > 1.6 * max(others)


def test_only_the_jets_report_a_thrust_loading():
    for aircraft in REFERENCE_AIRCRAFT:
        if aircraft.propulsion == "jet":
            assert aircraft.thrust_loading is not None
            assert 0.15 < aircraft.thrust_loading < 0.6
        else:
            assert aircraft.thrust_loading is None


def test_an_unknown_key_lists_the_ones_that_exist():
    with pytest.raises(KeyError, match="a320neo"):
        by_key("concorde")


# --- the C_Lmax inversion ----------------------------------------------------


@pytest.mark.parametrize("aircraft", REFERENCE_AIRCRAFT, ids=lambda a: a.key)
def test_the_implied_clmax_round_trips_through_the_constraint(aircraft):
    """The strongest harness test: feed the derived C_Lmax back in.

    `implied_clmax` inverts `core.constraints.ApproachSpeed`. Putting the answer
    back through the forward calculation must reproduce the published wing
    loading exactly -- if it does not, the inversion is wrong, and no amount of
    plausible-looking output would reveal that.
    """
    clmax = implied_clmax(aircraft)
    forward = ApproachSpeed(
        condition=FlightCondition(
            altitude=0.0, weight_fraction=aircraft.landing_weight_fraction.value
        ),
        approach_speed=aircraft.stall_or_approach_speed.value,
        lift_coefficient_max=clmax,
        stall_margin=1.0 if aircraft.speed_is_stall else 1.3,
    )
    assert forward.wing_loading_limit() == pytest.approx(
        aircraft.wing_loading, rel=1e-9
    )


def test_the_implied_clmax_scales_as_the_inverse_square_of_speed():
    """C_Lmax goes as 1/V^2, which is why a few knots moves the ATR verdict.

    Checked by constructing a copy with the approach speed doubled.
    """
    import dataclasses

    aircraft = by_key("atr72")
    faster = dataclasses.replace(
        aircraft,
        stall_or_approach_speed=Reference(
            2.0 * aircraft.stall_or_approach_speed.value, "test fixture"
        ),
    )
    assert implied_clmax(faster) == pytest.approx(
        implied_clmax(aircraft) / 4.0, rel=1e-9
    )


def test_a_stall_speed_and_an_approach_speed_are_treated_differently():
    """The 1.3 margin applies to approach speeds only.

    Applying it to the 172's Vs0 -- which is already a stall speed -- would
    understate its implied C_Lmax by a factor of 1.69.
    """
    import dataclasses

    aircraft = by_key("c172s")
    assert aircraft.speed_is_stall
    as_approach = dataclasses.replace(aircraft, speed_is_stall=False)

    assert implied_clmax(as_approach) == pytest.approx(
        implied_clmax(aircraft) * 1.3**2, rel=1e-9
    )


def test_the_implied_clmax_is_computed_not_read_from_the_band():
    """The band is a judgement, not an input. Widening it must change nothing."""
    import dataclasses

    aircraft = by_key("g650")
    widened = dataclasses.replace(aircraft, expected_clmax_band=(0.1, 9.0))

    assert implied_clmax(widened) == pytest.approx(implied_clmax(aircraft))
    assert evaluate(widened).implied_clmax == pytest.approx(
        evaluate(aircraft).implied_clmax
    )


# --- the diagnostic actually catches bad data --------------------------------


def test_a_badly_wrong_wing_area_produces_an_impossible_clmax():
    """The MQ-9 case, reproduced deliberately.

    This is the justification for framing the check as an inversion. A wing area
    wrong by a factor of two shows up as a C_Lmax no wing can reach, which is
    unmistakable -- where a percentage-error table would have reported it as
    "40% off" and invited a shrug.
    """
    import dataclasses

    aircraft = by_key("mq9")
    wrong = dataclasses.replace(
        aircraft,
        wing_area=Reference(aircraft.wing_area.value / 1.74, "deliberately wrong"),
    )
    assert implied_clmax(wrong) > 5.0
    assert evaluate(wrong).clmax_verdict == "ABOVE BAND"


def test_the_verdict_reports_which_side_of_the_band_it_fell():
    """ "Outside the band" is not actionable; which side it fell on is."""
    import dataclasses

    aircraft = by_key("c172s")
    low = dataclasses.replace(aircraft, expected_clmax_band=(5.0, 6.0))
    high = dataclasses.replace(aircraft, expected_clmax_band=(0.1, 0.2))

    assert evaluate(low).clmax_verdict == "below band"
    assert evaluate(high).clmax_verdict == "ABOVE BAND"
    assert evaluate(aircraft).clmax_verdict == "plausible"


# --- the thrust floor --------------------------------------------------------


def test_only_jets_get_a_thrust_floor():
    """Props are sized on power and are not comparable on this axis."""
    for aircraft in REFERENCE_AIRCRAFT:
        floor = thrust_floor(aircraft)
        assert (floor is None) == (aircraft.propulsion != "jet")


@pytest.mark.parametrize("key", ["a320neo", "g650"])
def test_the_floor_is_below_the_published_thrust(key):
    """It is a lower bound, and both real aircraft must clear it.

    If a real aircraft came out BELOW the floor, the constraint set would be
    demanding thrust the aircraft demonstrably does not have, and something in
    the method would be wrong.
    """
    aircraft = by_key(key)
    floor = thrust_floor(aircraft)
    assert floor is not None
    assert 0.0 < floor < aircraft.thrust_loading


def test_the_floor_omits_the_takeoff_constraint_deliberately():
    """Its parameter is unsourced, so including it would be a guess.

    Asserted by consequence: a floor that included a takeoff diagonal at a
    plausible TOP would exceed the published thrust for the A320, which is
    exactly the phase-3 finding. Keeping it out is what makes this a bound.
    """
    aircraft = by_key("a320neo")
    floor = thrust_floor(aircraft)
    assert floor is not None
    margin = (aircraft.thrust_loading - floor) / aircraft.thrust_loading
    assert 0.15 < margin < 0.5, (
        "the floor should sit well below the published thrust; a margin outside "
        "this range means the constraint set or the reference data has changed"
    )


# --- the report --------------------------------------------------------------


def test_every_aircraft_evaluates_without_raising():
    for aircraft in REFERENCE_AIRCRAFT:
        row = evaluate(aircraft)
        assert math.isfinite(row.implied_clmax)
        assert row.wing_loading_pa > 0.0


def test_w0_is_reported_as_blocked_while_table_3_1_is_stubbed():
    """The suite must not quietly omit the check it exists to make.

    When Table 3.1 is entered this test should be updated to assert the
    opposite -- that is the signal the suite has become what it was meant to be.
    """
    for aircraft in REFERENCE_AIRCRAFT:
        assert evaluate(aircraft).w0_status == "BLOCKED: Table 3.1"


def test_the_report_renders_in_both_formats():
    rows = [evaluate(a) for a in REFERENCE_AIRCRAFT]
    plain = report(rows)
    markdown = report(rows, markdown=True)

    for aircraft in REFERENCE_AIRCRAFT:
        assert aircraft.name in plain
        assert aircraft.name in markdown
    assert markdown.count("|") > plain.count("|")
    assert "---|" in markdown


def test_the_report_surfaces_the_unverified_count():
    """A row resting on unverified data has to be visibly weaker evidence."""
    rows = [evaluate(a) for a in REFERENCE_AIRCRAFT]
    assert sum(row.unverified for row in rows) > 0
    assert any(row.unverified > 0 for row in rows)
    assert by_key("c172s").unverified_fields() != by_key("a320neo").unverified_fields()


def test_the_best_documented_aircraft_is_the_cessna():
    """It is the row worth quoting, and that should stay true.

    Its MTOW, wing area, span and Vs0 all come from the POH, and Vs0 is quoted
    at MTOW so the landing weight fraction is exact rather than assumed.
    """
    cessna = by_key("c172s")
    assert len(cessna.unverified_fields()) <= 1
    assert cessna.landing_weight_fraction.value == 1.0
    assert cessna.landing_weight_fraction.verified
