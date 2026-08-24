"""Tests for `core.units`, the SI <-> Imperial boundary converter.

PROVENANCE
----------
Conversion factors are asserted against the values published in NIST Special
Publication 811 (2008), Appendix B, or re-derived here from the exact defining
constants of the units involved. Re-derivation is deliberate: writing
`0.45359237 * 9.80665 / (745.6998715822702 * 3600)` in the test and the
composed expression in the module means an error has to be made twice, in two
different forms, to slip through.

The unit tests that matter most are the ones asserting that a WRONG conversion
raises. A converter that silently turns pounds-mass into newtons is worse than
no converter at all.
"""

from __future__ import annotations

import pytest

from core.exceptions import UnitError
from core.units import (
    QUANTITIES,
    convert,
    from_si,
    quantity_of,
    si_unit_for,
    to_si,
    units_for,
)

# Exact defining values, written out independently of core.units.
FT = 0.3048  # international foot, m [NIST811 B.8]
LBM = 0.45359237  # avoirdupois pound, kg [NIST811 B.8]
G0 = 9.80665  # standard gravity, m/s^2 [USSA76]
LBF = LBM * G0  # = 4.4482216152605 N
HP = 550.0 * FT * LBF  # = 745.6998715822702 W


# --- length ------------------------------------------------------------------


def test_foot_is_exactly_0_3048_m():
    """[NIST811 B.8] The international foot is defined as 0.3048 m exactly."""
    assert to_si(1.0, "ft") == pytest.approx(0.3048, rel=1.0e-15)


def test_nautical_mile_is_exactly_1852_m():
    """[NIST811 B.8] Defined exactly; do not confuse with the statute mile."""
    assert to_si(1.0, "nmi") == pytest.approx(1852.0, rel=1.0e-15)


def test_statute_mile_and_nautical_mile_are_different():
    """A range quoted in the wrong mile is a 15% error in W0. Guard it."""
    assert to_si(1.0, "mi") == pytest.approx(1609.344, rel=1.0e-15)
    assert to_si(1.0, "nmi") != pytest.approx(to_si(1.0, "mi"), rel=1.0e-3)


def test_metres_to_feet_matches_the_published_reciprocal():
    """1 m = 3.280839895... ft [NIST811 B.9]"""
    assert from_si(1.0, "ft") == pytest.approx(3.280839895013123, rel=1.0e-14)


def test_typical_cruise_altitude_converts_correctly():
    """FL350 = 35000 ft = 10668 m exactly (35000 * 0.3048)."""
    assert convert(35000.0, "ft", "m") == pytest.approx(10668.0, rel=1.0e-12)


# --- mass and force ----------------------------------------------------------


def test_pound_mass_is_exactly_0_45359237_kg():
    """[NIST811 B.8]"""
    assert to_si(1.0, "lbm") == pytest.approx(LBM, rel=1.0e-15)


def test_pound_force_is_pound_mass_times_standard_gravity():
    """1 lbf = 4.4482216152605 N, exact. [NIST811 B.8]"""
    assert to_si(1.0, "lbf") == pytest.approx(4.4482216152605, rel=1.0e-14)


def test_slug_matches_the_published_value():
    """1 slug = 1 lbf*s^2/ft = 14.5939029372... kg [NIST811 B.8]"""
    assert to_si(1.0, "slug") == pytest.approx(14.593902937206364, rel=1.0e-13)


def test_ambiguous_lb_is_rejected_with_a_useful_message():
    """The most dangerous unit in aircraft design is 'lb'.

    Imperial aircraft weights are pounds-FORCE; Imperial fuel flows are often
    pounds-MASS. Silently picking one is how a 9.8x error gets into a sizing
    loop. The registry refuses to guess.
    """
    with pytest.raises(UnitError, match="lbf.*weight.*lbm.*mass"):
        to_si(1.0, "lb")


def test_mass_cannot_be_converted_to_force():
    """kg and N are different quantities; converting between them needs a g.

    Where that g0 belongs is a modelling decision, not a unit conversion, so
    the converter refuses rather than assuming standard gravity.
    """
    with pytest.raises(UnitError, match="different physical quantities"):
        convert(1.0, "kg", "N")


# --- speed -------------------------------------------------------------------


def test_knot_is_one_nautical_mile_per_hour():
    assert to_si(1.0, "kt") == pytest.approx(1852.0 / 3600.0, rel=1.0e-15)


def test_approach_speed_conversion():
    """140 kt = 72.0222... m/s. Hand-computed: 140 * 1852 / 3600."""
    assert convert(140.0, "kt", "m/s") == pytest.approx(140.0 * 1852.0 / 3600.0)


def test_rate_of_climb_in_feet_per_minute():
    """A 2500 ft/min climb is 12.7 m/s exactly (2500 * 0.3048 / 60)."""
    assert convert(2500.0, "ft/min", "m/s") == pytest.approx(12.7, rel=1.0e-12)


# --- area, pressure, wing loading -------------------------------------------


def test_square_foot_is_the_square_of_the_foot():
    assert to_si(1.0, "ft2") == pytest.approx(FT * FT, rel=1.0e-15)
    assert to_si(1.0, "ft2") == pytest.approx(0.09290304, rel=1.0e-15)


def test_wing_loading_in_psf_converts_to_pascals():
    """1 lbf/ft2 = 47.880258980... Pa [NIST811 B.8]

    Wing loading is the x-axis of the entire constraint diagram, and it is
    quoted in lb/ft2 in most of the literature. Getting this wrong tilts every
    curve at once.
    """
    assert to_si(1.0, "lbf/ft2") == pytest.approx(47.88025898033584, rel=1.0e-13)


def test_a320_class_wing_loading_round_trips():
    """~600 kg/m^2 is about 122.9 lbf/ft2. Checked as a round trip, not a value."""
    ws_pa = 600.0 * G0  # 600 kg/m^2 expressed as a weight loading, N/m^2
    ws_psf = from_si(ws_pa, "lbf/ft2")
    assert to_si(ws_psf, "lbf/ft2") == pytest.approx(ws_pa, rel=1.0e-12)
    assert ws_psf == pytest.approx(122.9, rel=1.0e-3)


def test_psi_is_144_psf():
    assert to_si(1.0, "lbf/in2") == pytest.approx(144.0 * to_si(1.0, "lbf/ft2"))


def test_sea_level_pressure_in_hectopascals():
    assert convert(101325.0, "Pa", "hPa") == pytest.approx(1013.25, rel=1.0e-14)


# --- power -------------------------------------------------------------------


def test_mechanical_horsepower_matches_the_published_value():
    """1 hp = 745.6998715822702 W, being 550 ft*lbf/s exactly. [NIST811 B.8]"""
    assert to_si(1.0, "hp") == pytest.approx(745.6998715822702, rel=1.0e-14)


def test_shaft_horsepower_is_the_same_unit_as_horsepower():
    assert to_si(1.0, "shp") == pytest.approx(to_si(1.0, "hp"), rel=1.0e-15)


def test_metric_horsepower_is_not_mechanical_horsepower():
    """PS = 735.49875 W. About 1.4% smaller than hp -- worth catching."""
    assert to_si(1.0, "PS") == pytest.approx(735.49875, rel=1.0e-15)
    ratio = to_si(1.0, "hp") / to_si(1.0, "PS")
    assert ratio == pytest.approx(1.0139, rel=1.0e-3)


# --- TSFC --------------------------------------------------------------------


def test_tsfc_in_lbm_per_lbf_hour_is_just_per_hour():
    """TSFC quoted as lb/(lbf*hr) is already weight-specific, so no g0 appears.

    0.5 lb/(lbf*hr) = 0.5/3600 = 1.38889e-4 1/s. Hand-computed.
    """
    assert to_si(0.5, "lbm/(lbf.hr)") == pytest.approx(0.5 / 3600.0, rel=1.0e-14)


def test_mass_based_tsfc_picks_up_a_factor_of_g0():
    """Datasheet TSFC in kg/(N*s) is MASS-specific; the Breguet form is
    WEIGHT-specific. The conversion is exactly multiplication by g0.

    This is the single most common unit error in preliminary sizing.
    """
    assert to_si(1.0, "kg/(N.s)") == pytest.approx(G0, rel=1.0e-15)


def test_typical_turbofan_tsfc_conversions_agree():
    """A cruise TSFC of 0.55 lb/(lbf*hr) is about 15.6 mg/(N*s).

    Both figures are common ways of quoting the same engine. They must land on
    the same SI value; the cross-check is done here rather than trusting either
    entry in isolation.
    """
    weight_based = to_si(0.55, "lbm/(lbf.hr)")
    mass_based_equivalent = 0.55 / 3600.0 / G0 * 1.0e6  # -> mg/(N*s)

    assert mass_based_equivalent == pytest.approx(15.58, rel=1.0e-3)
    assert to_si(mass_based_equivalent, "mg/(N.s)") == pytest.approx(
        weight_based, rel=1.0e-12
    )


def test_grams_per_kilonewton_second_equals_milligrams_per_newton_second():
    assert to_si(1.0, "g/(kN.s)") == pytest.approx(to_si(1.0, "mg/(N.s)"), rel=1e-15)


def test_tsfc_has_units_of_inverse_time():
    """Dimensional sanity: the SI base for TSFC is 1/s."""
    assert si_unit_for("tsfc") == "1/s"


# --- BSFC --------------------------------------------------------------------


def test_bsfc_in_lbm_per_hp_hour_matches_first_principles():
    """1 lb/(hp*hr) = LBM * g0 / (HP * 3600) 1/m, re-derived independently here.

    Works out to 1.65698e-6 1/m. The prop branch of the Breguet equation wants
    C_bhp in 1/m so that exp(-R*C/(eta*L/D)) is dimensionless with R in metres.
    """
    expected = LBM * G0 / (HP * 3600.0)
    assert to_si(1.0, "lbm/(hp.hr)") == pytest.approx(expected, rel=1.0e-14)
    assert to_si(1.0, "lbm/(hp.hr)") == pytest.approx(1.656975e-6, rel=1.0e-5)


def test_typical_piston_bsfc_conversion():
    """0.4 lb/(hp*hr) is a representative piston-engine cruise BSFC.

    In SI that is about 6.63e-7 1/m -- a number with no intuition attached to
    it, which is exactly why it needs a test rather than a code review.
    """
    assert to_si(0.4, "lbm/(hp.hr)") == pytest.approx(
        0.4 * LBM * G0 / (HP * 3600.0), rel=1.0e-14
    )


def test_bsfc_mass_based_si_picks_up_g0():
    assert to_si(1.0, "kg/(W.s)") == pytest.approx(G0, rel=1.0e-15)


def test_bsfc_per_kilowatt_hour_is_consistent_with_per_watt_second():
    """250 g/(kW*hr) is a typical modern turboprop figure."""
    a = to_si(250.0, "g/(kW.hr)")
    b = to_si(0.250, "kg/(kW.hr)")
    assert a == pytest.approx(b, rel=1.0e-14)


def test_bsfc_has_units_of_inverse_length():
    assert si_unit_for("bsfc") == "1/m"


# --- temperature: the affine family -----------------------------------------


def test_absolute_temperature_conversions():
    assert to_si(15.0, "degC") == pytest.approx(288.15, rel=1.0e-14)
    assert to_si(59.0, "degF") == pytest.approx(288.15, rel=1.0e-12)
    assert to_si(518.67, "degR") == pytest.approx(288.15, rel=1.0e-12)


def test_freezing_and_boiling_points():
    assert convert(0.0, "degC", "degF") == pytest.approx(32.0, abs=1.0e-10)
    assert convert(100.0, "degC", "degF") == pytest.approx(212.0, abs=1.0e-10)
    assert convert(-40.0, "degC", "degF") == pytest.approx(-40.0, abs=1.0e-10)


def test_absolute_zero():
    assert convert(0.0, "K", "degC") == pytest.approx(-273.15, abs=1.0e-10)


def test_temperature_difference_carries_no_offset():
    """ISA+27 degF is ISA+15 K, not ISA+270 K.

    delta_isa is a DIFFERENCE. Applying the absolute-temperature offset to it
    is a whole-model-invalidating bug, so the two live in separate quantity
    families and cannot be interchanged.
    """
    assert to_si(27.0, "delta_degF") == pytest.approx(15.0, rel=1.0e-14)
    assert to_si(15.0, "delta_degC") == pytest.approx(15.0, rel=1.0e-15)


def test_absolute_and_difference_temperatures_cannot_be_interchanged():
    with pytest.raises(UnitError, match="different physical quantities"):
        convert(15.0, "degC", "delta_degC")


def test_a_temperature_difference_of_zero_stays_zero():
    """The tell-tale for a misapplied offset."""
    for unit in ("delta_K", "delta_degC", "delta_degF", "delta_degR"):
        assert to_si(0.0, unit) == pytest.approx(0.0, abs=1.0e-15)


# --- density -----------------------------------------------------------------


def test_sea_level_density_in_slugs_per_cubic_foot():
    """rho0 = 1.225 kg/m^3 = 0.0023769 slug/ft3, the value in every US text."""
    assert from_si(1.225, "slug/ft3") == pytest.approx(0.0023769, rel=1.0e-4)


def test_density_round_trips():
    assert to_si(from_si(1.225, "lbm/ft3"), "lbm/ft3") == pytest.approx(
        1.225, rel=1.0e-13
    )


# --- registry behaviour ------------------------------------------------------


def test_every_unit_round_trips_through_si():
    """to_si and from_si must be exact inverses for every registered unit."""
    for quantity in QUANTITIES:
        for unit in units_for(quantity):
            value = 7.25
            assert from_si(to_si(value, unit), unit) == pytest.approx(
                value, rel=1.0e-12
            ), f"round trip failed for {unit}"


def test_si_base_unit_is_the_identity_for_its_quantity():
    for quantity in QUANTITIES:
        base = si_unit_for(quantity)
        if quantity == "temperature":
            continue  # K is the base but the family is affine; covered above
        assert to_si(3.0, base) == pytest.approx(3.0, rel=1.0e-15)


def test_converting_a_unit_to_itself_is_the_identity():
    for quantity in QUANTITIES:
        for unit in units_for(quantity):
            assert convert(42.0, unit, unit) == pytest.approx(42.0, rel=1.0e-12)


def test_quantity_lookup():
    assert quantity_of("ft") == "length"
    assert quantity_of("lbf") == "force"
    assert quantity_of("lbm") == "mass"
    assert quantity_of("lbm/(hp.hr)") == "bsfc"
    assert quantity_of("delta_degF") == "temperature_difference"


def test_unknown_unit_raises_and_suggests_alternatives():
    with pytest.raises(UnitError, match="Unknown unit"):
        to_si(1.0, "furlong")


def test_unknown_unit_message_offers_near_matches():
    with pytest.raises(UnitError, match="Did you mean"):
        to_si(1.0, "KG")


def test_unknown_unit_raises_from_every_entry_point():
    """to_si, from_si and convert must all reject an unknown unit identically.

    Three separate lookups, so three separate chances for one to fall through.
    """
    with pytest.raises(UnitError, match="Unknown unit"):
        to_si(1.0, "smoot")
    with pytest.raises(UnitError, match="Unknown unit"):
        from_si(1.0, "smoot")
    with pytest.raises(UnitError, match="Unknown unit"):
        convert(1.0, "smoot", "m")
    with pytest.raises(UnitError, match="Unknown unit"):
        convert(1.0, "m", "smoot")
    with pytest.raises(UnitError, match="Unknown unit"):
        quantity_of("smoot")


def test_unknown_quantity_raises():
    with pytest.raises(UnitError, match="Known quantities"):
        units_for("luminosity")


def test_the_brief_required_quantities_are_all_present():
    """Phase 1 asked for length, mass, force, speed, area, power and TSFC/BSFC.

    Temperature, pressure and density are also registered, because
    core.atmosphere returns those three and a boundary converter that cannot
    convert them is not a boundary.
    """
    required = {
        "length",
        "mass",
        "force",
        "speed",
        "area",
        "power",
        "tsfc",
        "bsfc",
    }
    assert required <= set(QUANTITIES)


def test_no_unit_name_is_registered_under_two_quantities():
    """The flat namespace is what lets convert() infer the quantity safely."""
    seen: dict[str, str] = {}
    for quantity in QUANTITIES:
        for unit in units_for(quantity):
            assert unit not in seen, f"{unit} registered twice"
            seen[unit] = quantity


# --- integration with the atmosphere module ---------------------------------


def test_atmosphere_output_converts_cleanly_at_the_boundary():
    """The point of the module: SI in core, Imperial only at the edge.

    FL350 on a standard day, expressed the way a US-textbook worked example
    would state it.
    """
    from core.atmosphere import atmosphere

    altitude_m = convert(35000.0, "ft", "m")
    state = atmosphere(altitude_m)

    density_slug_ft3 = from_si(state.density, "slug/ft3")
    speed_of_sound_kt = from_si(state.speed_of_sound, "kt")

    # Standard-day FL350: rho ~ 7.38e-4 slug/ft3, a ~ 576 kt.
    # Both are widely quoted flight-planning figures, to 3 s.f.
    assert density_slug_ft3 == pytest.approx(7.38e-4, rel=5.0e-3)
    assert speed_of_sound_kt == pytest.approx(576.0, rel=5.0e-3)
