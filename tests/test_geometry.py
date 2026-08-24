"""Tests for `core.geometry`.

PROVENANCE
----------
The planform relations are exact geometry for a straight-tapered wing, not
correlations, so they are tested three ways: against arithmetic written out
longhand, against limiting cases with known closed forms (a rectangular wing has
MAC = chord and Y_MAC = b/4; a delta has MAC = 2/3 c_root), and by integrating
the definitions numerically.

That last one matters most. MAC and Y_MAC are *defined* by integrals over the
span:

    MAC   = (2/S) * integral(c(y)^2 dy)
    Y_MAC = (2/S) * integral(y*c(y) dy)

Reproducing the closed forms by quadrature checks the algebra against the
definition rather than against itself.

The Korn technology factors (0.87 and 0.95) were confirmed against two
independent secondary sources; see `tests/TODO_SOURCES.md` item 15.
"""

from __future__ import annotations

import math

import pytest

from core.geometry import (
    KORN_NACA_6_SERIES,
    KORN_SUPERCRITICAL,
    GeometryError,
    drag_divergence_mach,
    fuselage_geometry,
    horizontal_tail,
    landing_gear_bounds,
    overturn_angle,
    sweep_at_chord_fraction,
    sweep_for_drag_divergence,
    vertical_tail,
    wing_planform,
)


def _integrate_planform(span: float, root: float, taper: float, samples: int = 200001):
    """MAC and Y_MAC by quadrature, straight from their defining integrals.

    Simpson's rule over the semi-span. Shares no algebra with `wing_planform`.
    """
    semi = 0.5 * span
    step = semi / (samples - 1)
    area_sum = chord_sq_sum = moment_sum = 0.0
    for i in range(samples):
        y = i * step
        chord = root * (1.0 - (1.0 - taper) * (y / semi))
        weight = 1.0 if i in (0, samples - 1) else (4.0 if i % 2 else 2.0)
        area_sum += weight * chord
        chord_sq_sum += weight * chord**2
        moment_sum += weight * y * chord
    factor = step / 3.0
    area = 2.0 * factor * area_sum
    return (
        2.0 * factor * chord_sq_sum / area,
        2.0 * factor * moment_sum / area,
    )


# --- wing planform -----------------------------------------------------------


def test_span_follows_from_area_and_aspect_ratio():
    """b = sqrt(AR*S): AR 9, S 100 -> b = 30 exactly."""
    wing = wing_planform(area=100.0, aspect_ratio=9.0, taper_ratio=0.4)
    assert wing.span == pytest.approx(30.0, rel=1e-12)


def test_span_scales_as_the_square_root_of_area():
    """Quadrupling the area at fixed AR doubles the span."""
    small = wing_planform(area=100.0, aspect_ratio=9.0, taper_ratio=0.4)
    large = wing_planform(area=400.0, aspect_ratio=9.0, taper_ratio=0.4)
    assert large.span == pytest.approx(2.0 * small.span, rel=1e-12)


def test_the_chords_reproduce_the_wing_area():
    """A trapezoid check: S = b * (c_root + c_tip)/2. Closes the geometry."""
    wing = wing_planform(area=122.6, aspect_ratio=9.4, taper_ratio=0.24)
    assert wing.span * 0.5 * (wing.root_chord + wing.tip_chord) == pytest.approx(
        wing.area, rel=1e-12
    )


def test_taper_ratio_is_the_tip_over_root_chord():
    wing = wing_planform(area=122.6, aspect_ratio=9.4, taper_ratio=0.24)
    assert wing.tip_chord / wing.root_chord == pytest.approx(0.24, rel=1e-12)


def test_a_rectangular_wing_has_mac_equal_to_its_chord():
    """lambda = 1 is the limiting case with an obvious answer."""
    wing = wing_planform(area=100.0, aspect_ratio=10.0, taper_ratio=1.0)
    assert wing.mean_aerodynamic_chord == pytest.approx(wing.root_chord, rel=1e-12)
    assert wing.tip_chord == pytest.approx(wing.root_chord, rel=1e-12)


def test_a_rectangular_wing_has_its_mac_at_quarter_span():
    """Y_MAC = b/4 for constant chord, from (b/6)*(1+2)/(1+1)."""
    wing = wing_planform(area=100.0, aspect_ratio=10.0, taper_ratio=1.0)
    assert wing.y_mac == pytest.approx(wing.span / 4.0, rel=1e-12)


def test_a_sharp_delta_has_mac_two_thirds_of_the_root_chord():
    """The other limiting case: lambda -> 0 gives MAC = (2/3)*c_root."""
    wing = wing_planform(area=100.0, aspect_ratio=3.0, taper_ratio=1e-9)
    assert wing.mean_aerodynamic_chord == pytest.approx(
        (2.0 / 3.0) * wing.root_chord, rel=1e-6
    )
    assert wing.y_mac == pytest.approx(wing.span / 6.0, rel=1e-6)


@pytest.mark.parametrize("taper", [0.2, 0.35, 0.5, 0.8, 1.0])
def test_mac_and_y_mac_match_their_defining_integrals(taper):
    """The strongest planform test: quadrature against the closed forms.

    MAC and Y_MAC are defined by integrals over the span. Reproducing them by
    Simpson's rule checks the algebra against the definition, not against
    itself.
    """
    wing = wing_planform(area=120.0, aspect_ratio=9.0, taper_ratio=taper)
    mac, y_mac = _integrate_planform(wing.span, wing.root_chord, taper)

    assert wing.mean_aerodynamic_chord == pytest.approx(mac, rel=1e-6)
    assert wing.y_mac == pytest.approx(y_mac, rel=1e-6)


def test_the_mac_lies_between_the_tip_and_root_chords():
    wing = wing_planform(area=120.0, aspect_ratio=9.0, taper_ratio=0.3)
    assert wing.tip_chord < wing.mean_aerodynamic_chord < wing.root_chord


def test_the_mac_station_lies_inside_the_semi_span():
    wing = wing_planform(area=120.0, aspect_ratio=9.0, taper_ratio=0.3)
    assert 0.0 < wing.y_mac < wing.semi_span


def test_more_taper_moves_the_mac_inboard():
    """A sharply tapered wing carries its area near the root."""
    gentle = wing_planform(area=120.0, aspect_ratio=9.0, taper_ratio=0.8)
    sharp = wing_planform(area=120.0, aspect_ratio=9.0, taper_ratio=0.2)
    assert sharp.y_mac < gentle.y_mac


# --- sweep conversion --------------------------------------------------------


def test_leading_edge_sweep_exceeds_quarter_chord_sweep_on_a_tapered_wing():
    """Because the chord shrinks outboard, the leading edge sweeps back harder.

    Getting this backwards feeds the wrong angle to the Oswald correlation in
    `core.aero`, which wants LEADING EDGE sweep.
    """
    wing = wing_planform(
        area=122.6,
        aspect_ratio=9.4,
        taper_ratio=0.24,
        sweep_quarter_chord=math.radians(25.0),
    )
    assert wing.sweep_leading_edge > wing.sweep_quarter_chord
    assert wing.sweep_trailing_edge < wing.sweep_quarter_chord


def test_the_sweep_conversion_matches_the_planform_identity():
    """tan(L_n) = tan(L_c/4) - (4/AR)*(n - 0.25)*(1-lambda)/(1+lambda).

    Written out longhand for the leading edge.
    """
    ar, taper, quarter = 9.4, 0.24, math.radians(25.0)
    shape = (1.0 - taper) / (1.0 + taper)
    expected = math.atan(math.tan(quarter) + (1.0 / ar) * shape)

    assert sweep_at_chord_fraction(quarter, ar, taper, 0.0) == pytest.approx(
        expected, rel=1e-12
    )


def test_a_rectangular_wing_has_the_same_sweep_at_every_chord_fraction():
    """With no taper there is nothing to shear, so all three angles coincide."""
    wing = wing_planform(
        area=100.0,
        aspect_ratio=10.0,
        taper_ratio=1.0,
        sweep_quarter_chord=math.radians(15.0),
    )
    assert wing.sweep_leading_edge == pytest.approx(wing.sweep_quarter_chord, rel=1e-12)
    assert wing.sweep_trailing_edge == pytest.approx(
        wing.sweep_quarter_chord, rel=1e-12
    )


def test_the_conversion_is_the_identity_at_the_quarter_chord():
    quarter = math.radians(30.0)
    assert sweep_at_chord_fraction(quarter, 8.0, 0.3, 0.25) == pytest.approx(
        quarter, rel=1e-12
    )


def test_the_mac_leading_edge_position_follows_the_leading_edge_sweep():
    """x_LE_MAC = Y_MAC * tan(sweep_LE). Sets the datum for the tail arms."""
    wing = wing_planform(
        area=122.6,
        aspect_ratio=9.4,
        taper_ratio=0.24,
        sweep_quarter_chord=math.radians(25.0),
    )
    assert wing.x_leading_edge_mac == pytest.approx(
        wing.y_mac * math.tan(wing.sweep_leading_edge), rel=1e-12
    )


def test_zero_quarter_chord_sweep_does_not_mean_zero_leading_edge_sweep():
    """A tapered wing at zero c/4 sweep still has a swept-back leading edge.

    "Unswept" is ambiguous and this is where it bites: the MAC leading edge sits
    a quarter of a metre aft of the root on this wing even though the quarter
    chord is dead straight. Anything that assumes x_LE_MAC = 0 for an "unswept"
    wing -- a three-view, a tail arm, a CG datum -- is wrong by that much.
    """
    wing = wing_planform(area=100.0, aspect_ratio=9.0, taper_ratio=0.5)

    assert wing.sweep_quarter_chord == 0.0
    assert wing.sweep_leading_edge > 0.0
    assert wing.x_leading_edge_mac > 0.0
    assert wing.x_leading_edge_mac == pytest.approx(
        wing.y_mac * math.tan(wing.sweep_leading_edge), rel=1e-12
    )


def test_a_wing_with_no_leading_edge_sweep_has_its_mac_leading_edge_at_the_root():
    """The case that really does give x_LE_MAC = 0, for contrast with the above.

    It needs slight FORWARD quarter-chord sweep to straighten the leading edge
    of a tapered wing.
    """
    aspect_ratio, taper = 9.0, 0.5
    shape = (1.0 - taper) / (1.0 + taper)
    quarter_for_straight_leading_edge = math.atan(-(1.0 / aspect_ratio) * shape)

    wing = wing_planform(
        area=100.0,
        aspect_ratio=aspect_ratio,
        taper_ratio=taper,
        sweep_quarter_chord=quarter_for_straight_leading_edge,
    )

    assert wing.sweep_quarter_chord < 0.0
    assert wing.sweep_leading_edge == pytest.approx(0.0, abs=1e-12)
    assert wing.x_leading_edge_mac == pytest.approx(0.0, abs=1e-12)


# --- Korn equation -----------------------------------------------------------


def test_the_korn_equation_matches_the_published_form():
    """M_dd = k/cos(L) - (t/c)/cos^2(L) - C_L/(10 cos^3(L)), longhand at 30 deg."""
    sweep = math.radians(30.0)
    cosine = math.cos(sweep)
    expected = 0.87 / cosine - 0.11 / cosine**2 - 0.5 / (10.0 * cosine**3)

    assert drag_divergence_mach(
        sweep_quarter_chord=sweep, thickness_ratio=0.11, lift_coefficient=0.5
    ) == pytest.approx(expected, rel=1e-12)


def test_an_unswept_wing_reduces_to_the_bare_airfoil_form():
    """cos(0) = 1, so M_dd = kappa - t/c - C_L/10 = 0.87 - 0.11 - 0.05 = 0.71."""
    assert drag_divergence_mach(
        sweep_quarter_chord=0.0, thickness_ratio=0.11, lift_coefficient=0.5
    ) == pytest.approx(0.71, rel=1e-12)


def test_a_supercritical_section_buys_exactly_the_technology_factor_difference():
    """At zero sweep the two factors differ by 0.08 in M_dd, by construction."""
    common = {
        "sweep_quarter_chord": 0.0,
        "thickness_ratio": 0.11,
        "lift_coefficient": 0.5,
    }
    difference = drag_divergence_mach(
        **common, technology_factor=KORN_SUPERCRITICAL
    ) - drag_divergence_mach(**common, technology_factor=KORN_NACA_6_SERIES)
    assert difference == pytest.approx(KORN_SUPERCRITICAL - KORN_NACA_6_SERIES)


def test_a_thinner_wing_raises_the_drag_divergence_mach():
    common = {"sweep_quarter_chord": math.radians(25.0), "lift_coefficient": 0.5}
    assert drag_divergence_mach(**common, thickness_ratio=0.09) > drag_divergence_mach(
        **common, thickness_ratio=0.13
    )


def test_cruising_at_a_higher_lift_coefficient_lowers_the_drag_divergence_mach():
    common = {"sweep_quarter_chord": math.radians(25.0), "thickness_ratio": 0.11}
    assert drag_divergence_mach(**common, lift_coefficient=0.3) > drag_divergence_mach(
        **common, lift_coefficient=0.7
    )


def test_the_drag_divergence_mach_is_not_monotonic_in_sweep():
    """The finding that a plain bisection inversion got wrong.

    M_dd rises, peaks, and falls away steeply: past the peak the (t/c)/cos^2 and
    C_L/cos^3 penalties outgrow the kappa/cos benefit. For t/c = 0.11 and
    C_L = 0.5 the peak is near 58 degrees, and by 70 degrees M_dd is BELOW its
    unswept value.

    A solver that assumes monotonicity tests the far end, finds it short, and
    reports an achievable design as impossible. This test exists so that
    assumption cannot come back.
    """
    common = {"thickness_ratio": 0.11, "lift_coefficient": 0.5}
    unswept = drag_divergence_mach(sweep_quarter_chord=0.0, **common)
    mid = drag_divergence_mach(sweep_quarter_chord=math.radians(55.0), **common)
    extreme = drag_divergence_mach(sweep_quarter_chord=math.radians(70.0), **common)

    assert mid > unswept
    assert extreme < unswept


# --- inverting Korn ----------------------------------------------------------


@pytest.mark.parametrize("target", [0.72, 0.78, 0.82, 0.88])
def test_the_inversion_round_trips(target):
    """The sweep returned must reproduce the target M_dd exactly."""
    sweep = sweep_for_drag_divergence(
        target_mach=target, thickness_ratio=0.11, lift_coefficient=0.5
    )
    assert drag_divergence_mach(
        sweep_quarter_chord=sweep, thickness_ratio=0.11, lift_coefficient=0.5
    ) == pytest.approx(target, rel=1e-9)


def test_a_target_already_met_unswept_returns_zero_sweep():
    """No point sweeping a wing that is already fast enough. Straight is lighter."""
    assert (
        sweep_for_drag_divergence(
            target_mach=0.60, thickness_ratio=0.11, lift_coefficient=0.5
        )
        == 0.0
    )


def test_the_inversion_returns_the_least_sweep_that_works():
    """The curve has two roots; the near one is the one worth having.

    The far-side root meets the same M_dd with far more sweep and far more
    structural weight. Checked by confirming no smaller sweep also reaches the
    target.
    """
    sweep = sweep_for_drag_divergence(
        target_mach=0.82, thickness_ratio=0.11, lift_coefficient=0.5
    )
    just_below = drag_divergence_mach(
        sweep_quarter_chord=sweep * 0.98,
        thickness_ratio=0.11,
        lift_coefficient=0.5,
    )
    assert just_below < 0.82
    assert sweep < math.radians(50.0)


def test_a_thicker_wing_needs_more_sweep_for_the_same_mach():
    """The t/c against sweep trade the build spec asks to make visible."""
    thin = sweep_for_drag_divergence(
        target_mach=0.80, thickness_ratio=0.10, lift_coefficient=0.5
    )
    thick = sweep_for_drag_divergence(
        target_mach=0.80, thickness_ratio=0.14, lift_coefficient=0.5
    )
    assert thick > thin


def test_a_supercritical_section_needs_less_sweep():
    common = {
        "target_mach": 0.82,
        "thickness_ratio": 0.11,
        "lift_coefficient": 0.5,
    }
    conventional = sweep_for_drag_divergence(
        **common, technology_factor=KORN_NACA_6_SERIES
    )
    supercritical = sweep_for_drag_divergence(
        **common, technology_factor=KORN_SUPERCRITICAL
    )
    assert supercritical < conventional


def test_an_unreachable_target_reports_the_best_achievable_and_where():
    """A useful failure: the peak value AND the sweep it occurs at.

    "Impossible" is not actionable; "the best any sweep gives is 0.90 at 58
    degrees" tells the user how far short they are and what to trade.
    """
    with pytest.raises(GeometryError) as excinfo:
        sweep_for_drag_divergence(
            target_mach=1.05, thickness_ratio=0.14, lift_coefficient=0.6
        )

    message = str(excinfo.value)
    assert "The best any sweep achieves is" in message
    assert "degrees" in message
    assert "supercritical" in message


def test_a_non_positive_target_mach_is_rejected():
    with pytest.raises(GeometryError, match="must be positive"):
        sweep_for_drag_divergence(
            target_mach=0.0, thickness_ratio=0.11, lift_coefficient=0.5
        )


@pytest.mark.parametrize("thickness", [0.0, 1.0, -0.1])
def test_an_impossible_thickness_ratio_is_rejected(thickness):
    with pytest.raises(GeometryError, match="[Tt]hickness ratio"):
        drag_divergence_mach(
            sweep_quarter_chord=0.0,
            thickness_ratio=thickness,
            lift_coefficient=0.5,
        )


def test_a_sweep_in_degrees_is_rejected():
    with pytest.raises(GeometryError, match="RADIANS"):
        drag_divergence_mach(
            sweep_quarter_chord=30.0, thickness_ratio=0.11, lift_coefficient=0.5
        )


# --- fuselage ----------------------------------------------------------------


def test_fuselage_diameter_follows_from_length_and_fineness_ratio():
    fuselage = fuselage_geometry(length=37.57, fineness_ratio=9.4)
    assert fuselage.diameter == pytest.approx(37.57 / 9.4, rel=1e-12)


def test_a_higher_fineness_ratio_gives_a_slimmer_fuselage():
    slim = fuselage_geometry(length=30.0, fineness_ratio=12.0)
    fat = fuselage_geometry(length=30.0, fineness_ratio=6.0)
    assert slim.diameter < fat.diameter


@pytest.mark.parametrize(
    ("length", "fineness"), [(0.0, 9.0), (-1.0, 9.0), (30.0, 0.0), (30.0, -2.0)]
)
def test_impossible_fuselage_inputs_are_rejected(length, fineness):
    with pytest.raises(GeometryError):
        fuselage_geometry(length=length, fineness_ratio=fineness)


# --- tail surfaces -----------------------------------------------------------


def test_horizontal_tail_area_uses_the_wing_mac():
    """S_HT = c_HT * MAC * S / L_HT, longhand.

    Pitch scales with chord, which is why the MAC and not the span appears.
    """
    wing = wing_planform(area=122.6, aspect_ratio=9.4, taper_ratio=0.24)
    tail = horizontal_tail(wing=wing, volume_coefficient=1.0, arm=16.9)
    expected = 1.0 * wing.mean_aerodynamic_chord * wing.area / 16.9

    assert tail.area == pytest.approx(expected, rel=1e-12)


def test_vertical_tail_area_uses_the_wing_span():
    """S_VT = c_VT * b * S / L_VT. Yaw scales with span, not chord.

    Swapping the two is silent and large -- for this wing the span is eight
    times the MAC.
    """
    wing = wing_planform(area=122.6, aspect_ratio=9.4, taper_ratio=0.24)
    fin = vertical_tail(wing=wing, volume_coefficient=0.09, arm=16.9)
    expected = 0.09 * wing.span * wing.area / 16.9

    assert fin.area == pytest.approx(expected, rel=1e-12)


def test_the_two_tails_use_genuinely_different_reference_lengths():
    """Guards the MAC/span swap directly rather than by inspection."""
    wing = wing_planform(area=122.6, aspect_ratio=9.4, taper_ratio=0.24)
    tail = horizontal_tail(wing=wing, volume_coefficient=0.5, arm=16.9)
    fin = vertical_tail(wing=wing, volume_coefficient=0.5, arm=16.9)

    assert fin.area / tail.area == pytest.approx(
        wing.span / wing.mean_aerodynamic_chord, rel=1e-12
    )


def test_a_longer_tail_arm_needs_less_tail_area():
    """The lever-arm trade: a longer fuselage buys a smaller tail."""
    wing = wing_planform(area=122.6, aspect_ratio=9.4, taper_ratio=0.24)
    short = horizontal_tail(wing=wing, volume_coefficient=1.0, arm=12.0)
    long = horizontal_tail(wing=wing, volume_coefficient=1.0, arm=20.0)
    assert long.area < short.area


def test_the_tail_planform_closes_on_its_own_area():
    wing = wing_planform(area=122.6, aspect_ratio=9.4, taper_ratio=0.24)
    tail = horizontal_tail(
        wing=wing, volume_coefficient=1.0, arm=16.9, aspect_ratio=4.0, taper_ratio=0.4
    )
    assert tail.span * 0.5 * (tail.root_chord + tail.tip_chord) == pytest.approx(
        tail.area, rel=1e-12
    )
    assert tail.span**2 / tail.area == pytest.approx(4.0, rel=1e-12)


def test_the_tail_records_the_coefficient_it_was_sized_with():
    """Traceability: the UI has to be able to show where the area came from."""
    wing = wing_planform(area=122.6, aspect_ratio=9.4, taper_ratio=0.24)
    tail = horizontal_tail(wing=wing, volume_coefficient=1.05, arm=16.9)
    assert tail.volume_coefficient == 1.05
    assert tail.arm == 16.9


@pytest.mark.parametrize("sizer", [horizontal_tail, vertical_tail])
@pytest.mark.parametrize(("coefficient", "arm"), [(0.0, 16.9), (1.0, 0.0)])
def test_impossible_tail_inputs_are_rejected(sizer, coefficient, arm):
    wing = wing_planform(area=122.6, aspect_ratio=9.4, taper_ratio=0.24)
    with pytest.raises(GeometryError):
        sizer(wing=wing, volume_coefficient=coefficient, arm=arm)


def test_a_missing_tail_coefficient_points_at_the_table():
    wing = wing_planform(area=122.6, aspect_ratio=9.4, taper_ratio=0.24)
    with pytest.raises(GeometryError, match="Table 6.4"):
        horizontal_tail(wing=wing, volume_coefficient=0.0, arm=16.9)


# --- landing gear ------------------------------------------------------------


def test_the_tipback_margin_is_the_cg_height_times_the_tangent():
    """x_main - x_cg >= h_cg * tan(tipback). At h = 3 m and 15 deg, 0.804 m."""
    bounds = landing_gear_bounds(
        centre_of_gravity=18.0,
        centre_of_gravity_height=3.0,
        tipback_angle_limit=math.radians(15.0),
        overturn_angle_limit=math.radians(63.0),
    )
    assert bounds.main_gear_aft_of_cg_minimum == pytest.approx(
        3.0 * math.tan(math.radians(15.0)), rel=1e-12
    )
    assert bounds.main_gear_position_minimum == pytest.approx(
        18.0 + 3.0 * math.tan(math.radians(15.0)), rel=1e-12
    )


def test_a_taller_aircraft_needs_its_main_gear_further_aft():
    common = {
        "centre_of_gravity": 18.0,
        "tipback_angle_limit": math.radians(15.0),
        "overturn_angle_limit": math.radians(63.0),
    }
    low = landing_gear_bounds(**common, centre_of_gravity_height=2.0)
    high = landing_gear_bounds(**common, centre_of_gravity_height=4.0)
    assert high.main_gear_position_minimum > low.main_gear_position_minimum


def test_the_gear_limits_are_required_arguments():
    """Empirical guidelines, so no defaults (CLAUDE.md rule 2)."""
    with pytest.raises(TypeError):
        landing_gear_bounds(  # type: ignore[call-arg]
            centre_of_gravity=18.0, centre_of_gravity_height=3.0
        )


@pytest.mark.parametrize("angle", [0.0, math.pi / 2, -0.1])
def test_an_impossible_tipback_limit_is_rejected(angle):
    with pytest.raises(GeometryError, match="[Tt]ipback"):
        landing_gear_bounds(
            centre_of_gravity=18.0,
            centre_of_gravity_height=3.0,
            tipback_angle_limit=angle,
            overturn_angle_limit=math.radians(63.0),
        )


def test_a_tipback_limit_in_degrees_is_rejected():
    with pytest.raises(GeometryError, match="RADIANS"):
        landing_gear_bounds(
            centre_of_gravity=18.0,
            centre_of_gravity_height=3.0,
            tipback_angle_limit=15.0,
            overturn_angle_limit=math.radians(63.0),
        )


def test_a_wider_track_reduces_the_overturn_angle():
    """The direction that matters: a narrow track is what fails the criterion."""
    common = {
        "centre_of_gravity": 18.0,
        "centre_of_gravity_height": 3.0,
        "nose_gear_position": 6.0,
        "main_gear_position": 19.0,
    }
    narrow = overturn_angle(**common, track=4.0)
    wide = overturn_angle(**common, track=9.0)
    assert wide < narrow


def test_a_taller_aircraft_has_a_larger_overturn_angle():
    common = {
        "centre_of_gravity": 18.0,
        "nose_gear_position": 6.0,
        "main_gear_position": 19.0,
        "track": 7.6,
    }
    assert overturn_angle(**common, centre_of_gravity_height=4.5) > overturn_angle(
        **common, centre_of_gravity_height=2.5
    )


def test_a_transport_like_layout_sits_inside_the_usual_limit():
    """A plausible narrow-body layout should pass a 63 degree criterion.

    A sanity check on the CONVENTION, not on the 63 degrees itself -- if the
    formula were inverted, a normal aircraft would fail. See TODO_SOURCES 17.
    """
    angle = overturn_angle(
        centre_of_gravity=18.0,
        centre_of_gravity_height=3.0,
        nose_gear_position=6.0,
        main_gear_position=19.0,
        track=7.6,
    )
    assert math.degrees(angle) < 63.0


def test_an_absurdly_narrow_track_fails_the_usual_limit():
    """The other half of the convention check."""
    angle = overturn_angle(
        centre_of_gravity=18.0,
        centre_of_gravity_height=3.0,
        nose_gear_position=6.0,
        main_gear_position=19.0,
        track=1.2,
    )
    assert math.degrees(angle) > 63.0


def test_the_overturn_formula_matches_its_documented_derivation():
    """d = (x_cg - x_nose)*(t/2)/hypot(wheelbase, t/2); psi = atan(h/d)."""
    x_cg, h, x_nose, x_main, track = 18.0, 3.0, 6.0, 19.0, 7.6
    half_track = 0.5 * track
    distance = (x_cg - x_nose) * half_track / math.hypot(x_main - x_nose, half_track)
    expected = math.atan(h / distance)

    assert overturn_angle(
        centre_of_gravity=x_cg,
        centre_of_gravity_height=h,
        nose_gear_position=x_nose,
        main_gear_position=x_main,
        track=track,
    ) == pytest.approx(expected, rel=1e-12)


def test_a_cg_outside_the_wheelbase_is_rejected():
    with pytest.raises(GeometryError, match="not between"):
        overturn_angle(
            centre_of_gravity=25.0,
            centre_of_gravity_height=3.0,
            nose_gear_position=6.0,
            main_gear_position=19.0,
            track=7.6,
        )


def test_main_gear_ahead_of_the_nose_gear_is_rejected():
    with pytest.raises(GeometryError, match="not aft of"):
        overturn_angle(
            centre_of_gravity=10.0,
            centre_of_gravity_height=3.0,
            nose_gear_position=19.0,
            main_gear_position=6.0,
            track=7.6,
        )


@pytest.mark.parametrize(("track", "height"), [(0.0, 3.0), (7.6, 0.0)])
def test_non_positive_overturn_inputs_are_rejected(track, height):
    with pytest.raises(GeometryError, match="must be positive"):
        overturn_angle(
            centre_of_gravity=18.0,
            centre_of_gravity_height=height,
            nose_gear_position=6.0,
            main_gear_position=19.0,
            track=track,
        )


# --- planform input guards ---------------------------------------------------


@pytest.mark.parametrize(
    ("area", "aspect_ratio", "taper"),
    [
        (0.0, 9.0, 0.4),
        (-10.0, 9.0, 0.4),
        (100.0, 0.0, 0.4),
        (100.0, -9.0, 0.4),
        (100.0, 9.0, 0.0),
        (100.0, 9.0, 1.5),
        (100.0, 9.0, -0.2),
    ],
)
def test_impossible_planform_inputs_are_rejected(area, aspect_ratio, taper):
    with pytest.raises(GeometryError):
        wing_planform(area=area, aspect_ratio=aspect_ratio, taper_ratio=taper)


def test_a_quarter_chord_sweep_in_degrees_is_rejected():
    with pytest.raises(GeometryError, match="RADIANS"):
        wing_planform(
            area=100.0, aspect_ratio=9.0, taper_ratio=0.4, sweep_quarter_chord=25.0
        )


def test_an_inverse_taper_wing_is_rejected_with_an_explanation():
    with pytest.raises(GeometryError, match="inverse-taper"):
        sweep_at_chord_fraction(0.0, 9.0, 1.4, 0.0)
