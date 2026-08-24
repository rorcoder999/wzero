"""Tests for `core.aero`, the drag polar.

PROVENANCE
----------
The two Oswald correlations are published closed forms, not table lookups, and
were confirmed against two independent secondary sources (see
`tests/TODO_SOURCES.md` item 9, which flags them for confirmation against a
primary copy):

    straight  e = 1.78*(1 - 0.045*AR^0.68) - 0.64
    swept     e = 4.61*(1 - 0.045*AR^0.68)*(cos Lambda_LE)^0.15 - 3.1

They are asserted against arithmetic written out longhand here rather than
against the module's own composition, so a transposed coefficient has to be made
twice to slip through.

Everything else is algebra, tested by its identities: (L/D)_max derived two ways,
the C_L that achieves it, and the parabolic form itself.
"""

from __future__ import annotations

import math

import pytest

from core.aero import (
    SWEPT_CORRELATION_THRESHOLD,
    TYPICAL_OSWALD_BAND,
    AeroSpecificationError,
    DragPolar,
    induced_drag_factor,
    oswald_efficiency,
    oswald_efficiency_straight,
    oswald_efficiency_swept,
    parasite_drag_coefficient,
)
from core.validity import Severity

# --- parasite drag -----------------------------------------------------------


def test_parasite_drag_is_the_product_of_cfe_and_wetted_area_ratio():
    """C_D0 = C_fe * S_wet/S_ref. Hand-worked: 0.0030 * 6.0 = 0.0180."""
    assert parasite_drag_coefficient(0.0030, 6.0) == pytest.approx(0.0180, rel=1e-12)


def test_parasite_drag_scales_linearly_with_wetted_area():
    """Doubling the wetted area doubles the parasite drag. No hidden exponent."""
    assert parasite_drag_coefficient(0.0035, 8.0) == pytest.approx(
        2.0 * parasite_drag_coefficient(0.0035, 4.0), rel=1e-12
    )


@pytest.mark.parametrize("cfe", [0.0, -0.003])
def test_a_non_positive_skin_friction_is_rejected(cfe):
    with pytest.raises(AeroSpecificationError, match="skin friction"):
        parasite_drag_coefficient(cfe, 6.0)


def test_a_non_positive_wetted_area_ratio_is_rejected():
    with pytest.raises(AeroSpecificationError, match="etted area"):
        parasite_drag_coefficient(0.003, 0.0)


# --- induced drag factor -----------------------------------------------------


def test_induced_drag_factor_is_one_over_pi_ar_e():
    """K = 1/(pi*AR*e), written out longhand here."""
    assert induced_drag_factor(9.0, 0.8) == pytest.approx(
        1.0 / (math.pi * 9.0 * 0.8), rel=1e-12
    )


def test_an_elliptical_wing_has_the_lowest_possible_k_for_its_aspect_ratio():
    """e = 1 is the elliptical limit; anything less costs induced drag."""
    elliptical = induced_drag_factor(9.0, 1.0)
    real = induced_drag_factor(9.0, 0.8)
    assert real > elliptical
    assert real / elliptical == pytest.approx(1.0 / 0.8, rel=1e-12)


def test_higher_aspect_ratio_reduces_induced_drag_at_fixed_e():
    assert induced_drag_factor(18.0, 0.8) < induced_drag_factor(9.0, 0.8)


@pytest.mark.parametrize("e", [0.0, -0.5, 1.2])
def test_an_impossible_oswald_efficiency_is_rejected(e):
    """e > 1 would beat an elliptical lift distribution; e <= 0 is meaningless.

    The e > 1 case matters in practice: it is what an over-extrapolated
    correlation produces, and it must not be allowed to silently reduce induced
    drag below the physical floor.
    """
    with pytest.raises(AeroSpecificationError, match="Oswald"):
        induced_drag_factor(9.0, e)


# --- the Oswald correlations -------------------------------------------------


def test_straight_correlation_matches_the_published_form():
    """e = 1.78*(1 - 0.045*AR^0.68) - 0.64, at AR = 9."""
    expected = 1.78 * (1.0 - 0.045 * 9.0**0.68) - 0.64
    assert oswald_efficiency_straight(9.0) == pytest.approx(expected, rel=1e-12)
    assert oswald_efficiency_straight(9.0) == pytest.approx(0.7831, rel=1e-3)


def test_swept_correlation_matches_the_published_form():
    """e = 4.61*(1 - 0.045*AR^0.68)*(cos L)^0.15 - 3.1, at AR = 8, L = 35 deg."""
    sweep = math.radians(35.0)
    expected = 4.61 * (1.0 - 0.045 * 8.0**0.68) * math.cos(sweep) ** 0.15 - 3.1
    assert oswald_efficiency_swept(8.0, sweep) == pytest.approx(expected, rel=1e-12)


def test_oswald_falls_with_aspect_ratio_in_both_correlations():
    """The published behaviour, and a tempting thing to "fix" with a sign error.

    A high-AR wing carries more lift near the tips, where these fits charge it
    more. It is not a mistake that e goes DOWN as AR goes up.
    """
    assert oswald_efficiency_straight(12.0) < oswald_efficiency_straight(6.0)
    sweep = math.radians(40.0)
    assert oswald_efficiency_swept(12.0, sweep) < oswald_efficiency_swept(6.0, sweep)


def test_sweeping_a_wing_reduces_its_oswald_efficiency():
    assert oswald_efficiency_swept(8.0, math.radians(45.0)) < oswald_efficiency_swept(
        8.0, math.radians(31.0)
    )


def test_the_dispatcher_uses_the_straight_form_below_thirty_degrees():
    value, _ = oswald_efficiency(9.0, math.radians(20.0))
    assert value == pytest.approx(oswald_efficiency_straight(9.0), rel=1e-12)


def test_the_dispatcher_uses_the_swept_form_above_thirty_degrees():
    sweep = math.radians(40.0)
    value, _ = oswald_efficiency(9.0, sweep)
    assert value == pytest.approx(oswald_efficiency_swept(9.0, sweep), rel=1e-12)


def test_the_threshold_is_thirty_degrees_of_leading_edge_sweep():
    assert SWEPT_CORRELATION_THRESHOLD == pytest.approx(math.radians(30.0))


def test_an_unswept_wing_takes_the_straight_form():
    value, _ = oswald_efficiency(9.0)
    assert value == pytest.approx(oswald_efficiency_straight(9.0), rel=1e-12)


def test_angles_are_radians_and_a_degree_value_is_rejected():
    """Passing 35 (meaning degrees) is out of range in radians. Fail, do not guess."""
    with pytest.raises(AeroSpecificationError, match="RADIANS"):
        oswald_efficiency_swept(9.0, 35.0)


@pytest.mark.parametrize("ar", [0.0, -3.0])
def test_a_non_positive_aspect_ratio_is_rejected_everywhere(ar):
    with pytest.raises(AeroSpecificationError, match="[Aa]spect ratio"):
        oswald_efficiency_straight(ar)
    with pytest.raises(AeroSpecificationError, match="[Aa]spect ratio"):
        oswald_efficiency_swept(ar, math.radians(35.0))


# --- the documented weakness of the correlation pair -------------------------


def test_the_two_correlations_disagree_where_they_meet():
    """They are separate regressions, not a continuous piecewise function.

    At AR = 9 the straight form gives about 0.78 and the swept form about 0.51
    -- a 35% step at the boundary. This is a property of the published pair, and
    the module warns about it rather than smoothing it over. If a future edit
    "fixes" the discontinuity, this test should be the thing that objects.
    """
    at_threshold = SWEPT_CORRELATION_THRESHOLD
    straight = oswald_efficiency_straight(9.0)
    swept = oswald_efficiency_swept(9.0, at_threshold)

    assert straight > 0.75
    assert swept < 0.55
    assert abs(straight - swept) / straight > 0.25


def test_a_wing_near_the_threshold_is_warned_about():
    _, warnings = oswald_efficiency(9.0, math.radians(28.0))
    codes = {w.code for w in warnings}
    assert "oswald_correlation_discontinuity" in codes


def test_the_discontinuity_warning_quotes_both_values():
    """A user needs to see the size of the step, not just be told it exists."""
    _, warnings = oswald_efficiency(9.0, math.radians(31.0))
    message = next(
        w.message for w in warnings if w.code == "oswald_correlation_discontinuity"
    )
    assert "0.5" in message and "0.78" in message


def test_a_wing_well_away_from_the_threshold_gets_no_discontinuity_warning():
    _, warnings = oswald_efficiency(9.0, math.radians(5.0))
    codes = {w.code for w in warnings}
    assert "oswald_correlation_discontinuity" not in codes


def test_a_moderately_swept_transport_is_flagged_as_out_of_band():
    """AR ~ 9, LE sweep ~ 32 deg is where jet transports live, and the swept
    correlation returns about 0.50 there against a real figure nearer 0.80.

    This is the single most important warning in the module: the correlation is
    least trustworthy exactly where it would most often be used.
    """
    value, warnings = oswald_efficiency(9.4, math.radians(32.0))
    codes = {w.code for w in warnings}

    assert value < 0.6
    assert "oswald_outside_typical_band" in codes
    assert any(
        w.severity is Severity.SEVERE
        for w in warnings
        if w.code == "oswald_outside_typical_band"
    )


def test_the_out_of_band_warning_tells_the_user_what_to_do():
    _, warnings = oswald_efficiency(9.4, math.radians(32.0))
    message = next(
        w.message for w in warnings if w.code == "oswald_outside_typical_band"
    )
    assert "oswald=" in message


def test_a_value_inside_the_typical_band_produces_no_band_warning():
    low, high = TYPICAL_OSWALD_BAND
    value, warnings = oswald_efficiency(9.0)
    assert low <= value <= high
    assert "oswald_outside_typical_band" not in {w.code for w in warnings}


def test_a_nonphysical_correlation_result_is_flagged_severely():
    """At high enough AR the swept form goes negative. Say so, loudly."""
    value, warnings = oswald_efficiency(25.0, math.radians(45.0))
    assert value <= 0.0
    codes = {w.code for w in warnings}
    assert "oswald_correlation_nonphysical" in codes


# --- the polar itself --------------------------------------------------------


def test_the_polar_is_parabolic():
    """C_D = C_D0 + K*C_L^2, checked at three points."""
    polar = DragPolar(cd0=0.020, k=0.045)
    for cl in (0.0, 0.5, 1.2):
        assert polar.drag_coefficient(cl) == pytest.approx(
            0.020 + 0.045 * cl**2, rel=1e-12
        )


def test_zero_lift_drag_is_recovered_at_zero_lift():
    polar = DragPolar(cd0=0.020, k=0.045)
    assert polar.drag_coefficient(0.0) == pytest.approx(0.020, rel=1e-12)


def test_max_lift_to_drag_matches_the_closed_form():
    """(L/D)_max = 1/(2*sqrt(C_D0*K)), written out longhand here."""
    polar = DragPolar(cd0=0.020, k=0.045)
    assert polar.lift_to_drag_max == pytest.approx(
        1.0 / (2.0 * math.sqrt(0.020 * 0.045)), rel=1e-12
    )


def test_max_lift_to_drag_is_actually_the_maximum_of_the_curve():
    """Derived a second way: sample L/D and confirm nothing beats the closed form.

    Catches a factor-of-two slip in the analytic expression, which a purely
    algebraic test would not.
    """
    polar = DragPolar(cd0=0.020, k=0.045)
    sampled = max(polar.lift_to_drag(cl) for cl in [0.001 * i for i in range(1, 3000)])
    assert sampled == pytest.approx(polar.lift_to_drag_max, rel=1e-4)
    assert sampled <= polar.lift_to_drag_max * (1.0 + 1e-9)


def test_best_lift_to_drag_occurs_where_induced_drag_equals_parasite_drag():
    """The physical content of C_L = sqrt(C_D0/K)."""
    polar = DragPolar(cd0=0.020, k=0.045)
    cl = polar.lift_coefficient_at_max_lift_to_drag

    assert cl == pytest.approx(math.sqrt(0.020 / 0.045), rel=1e-12)
    assert polar.k * cl**2 == pytest.approx(polar.cd0, rel=1e-12)


def test_prop_endurance_lift_coefficient_is_higher_than_best_lift_to_drag():
    """C_L = sqrt(3*C_D0/K) maximises C_L^1.5/C_D: minimum power, not minimum drag.

    Higher C_L means lower speed, which is why a prop patrol aircraft loiters
    slower than it cruises. `core.mission` sizes prop loiter on speed, so this
    is the number that feeds it.
    """
    polar = DragPolar(cd0=0.020, k=0.045)
    endurance_cl = polar.lift_coefficient_at_max_endurance_prop

    assert endurance_cl == pytest.approx(math.sqrt(3.0 * 0.020 / 0.045), rel=1e-12)
    assert endurance_cl == pytest.approx(
        math.sqrt(3.0) * polar.lift_coefficient_at_max_lift_to_drag, rel=1e-12
    )


def test_prop_endurance_lift_coefficient_maximises_cl32_over_cd():
    """Derived a second way, by sampling."""
    polar = DragPolar(cd0=0.020, k=0.045)

    def endurance_parameter(cl: float) -> float:
        return cl**1.5 / polar.drag_coefficient(cl)

    best = max((endurance_parameter(0.001 * i), 0.001 * i) for i in range(1, 4000))
    assert best[1] == pytest.approx(
        polar.lift_coefficient_at_max_endurance_prop, rel=1e-2
    )


def test_oswald_efficiency_can_be_recovered_from_k_and_aspect_ratio():
    polar = DragPolar(cd0=0.020, k=induced_drag_factor(9.0, 0.82))
    assert polar.oswald_efficiency_implied(9.0) == pytest.approx(0.82, rel=1e-12)


@pytest.mark.parametrize(("cd0", "k"), [(0.0, 0.045), (-0.01, 0.045), (0.02, 0.0)])
def test_an_impossible_polar_is_rejected(cd0, k):
    with pytest.raises(AeroSpecificationError):
        DragPolar(cd0=cd0, k=k)


# --- construction from geometry, and the override hooks ----------------------


def test_from_geometry_composes_the_two_estimates():
    polar = DragPolar.from_geometry(
        aspect_ratio=9.0,
        equivalent_skin_friction=0.0030,
        wetted_area_ratio=6.0,
    )
    expected_e = oswald_efficiency_straight(9.0)

    assert polar.cd0 == pytest.approx(0.0180, rel=1e-12)
    assert polar.k == pytest.approx(induced_drag_factor(9.0, expected_e), rel=1e-12)


def test_cd0_can_be_overridden_without_supplying_cfe():
    """The hook a component drag buildup will use later."""
    polar = DragPolar.from_geometry(aspect_ratio=9.0, cd0=0.0215)
    assert polar.cd0 == pytest.approx(0.0215, rel=1e-12)


def test_oswald_can_be_overridden_and_suppresses_the_correlation_warnings():
    """The recommended path for a swept transport, per the module docstring."""
    polar = DragPolar.from_geometry(
        aspect_ratio=9.4, cd0=0.020, sweep_leading_edge=math.radians(32.0), oswald=0.80
    )
    assert polar.oswald_efficiency_implied(9.4) == pytest.approx(0.80, rel=1e-12)
    assert polar.warnings == ()


def test_correlation_warnings_propagate_into_the_polar():
    polar = DragPolar.from_geometry(
        aspect_ratio=9.4,
        cd0=0.020,
        sweep_leading_edge=math.radians(32.0),
    )
    assert "oswald_outside_typical_band" in {w.code for w in polar.warnings}


def test_from_geometry_without_cd0_or_cfe_is_rejected_with_a_useful_message():
    with pytest.raises(AeroSpecificationError, match="core.database"):
        DragPolar.from_geometry(aspect_ratio=9.0)


def test_an_overridden_oswald_outside_the_physical_range_is_rejected():
    with pytest.raises(AeroSpecificationError, match="must be"):
        DragPolar.from_geometry(aspect_ratio=9.0, cd0=0.02, oswald=1.4)


def test_an_overridden_cd0_that_is_not_positive_is_rejected():
    with pytest.raises(AeroSpecificationError, match="C_D0"):
        DragPolar.from_geometry(aspect_ratio=9.0, cd0=0.0)


# --- traceability ------------------------------------------------------------


def test_the_polar_records_how_it_was_built():
    """CLAUDE.md: every result traceable to the equation that produced it."""
    polar = DragPolar.from_geometry(
        aspect_ratio=9.0, equivalent_skin_friction=0.0030, wetted_area_ratio=6.0
    )
    assert "C_fe*S_wet/S_ref" in polar.provenance
    assert "1/(pi*AR*e)" in polar.provenance
    assert "Raymer" in polar.provenance


def test_an_overridden_polar_says_the_values_were_supplied():
    polar = DragPolar.from_geometry(aspect_ratio=9.0, cd0=0.0215, oswald=0.80)
    assert polar.provenance.count("supplied directly") == 2
